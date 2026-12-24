"""Unit tests for multi-source financial news ingestion, causal alignment, and model/UI integration."""

from __future__ import annotations

import pickle
import unittest
from datetime import timedelta

import numpy as np
import pandas as pd
from starlette.testclient import TestClient

from vn100.config import DATA_DIR, MODELS_PATH
from vn100.indicators import (
    attach_breadth_macro_events,
    attach_fundamentals_pit,
    compute_stock_technicals_and_flow,
)
from vn100.news_fetcher import (
    _extract_vn100_tickers,
    align_news_to_trade_date,
    score_headline_lexicon,
    summarize_live_rss_pulse,
    tag_financial_news,
)
from vn100.scoring_model import score_dataframe
from vn100.web_app import _SCAN_EXPORT_COLS, app


class TestNewsIntegration(unittest.TestCase):
    def test_01_causal_trade_date_alignment(self) -> None:
        """Articles after 14:45 ICT or on Sat/Sun must shift to the next weekday."""
        raw = pd.Series(
            [
                "2026-12-23 10:15:00",  # Wed morning -> Wed
                "2026-12-23 14:44:00",  # Wed just before close -> Wed
                "2026-12-23 14:45:00",  # Wed at/after close -> Thu
                "2026-12-25 16:30:00",  # Fri post-close -> Mon
                "2026-12-26 09:00:00",  # Sat -> Mon
                "2026-12-27 21:00:00",  # Sun -> Mon
            ]
        )
        aligned = align_news_to_trade_date(raw).dt.strftime("%Y-%m-%d").tolist()
        self.assertEqual(
            aligned,
            [
                "2026-12-23",
                "2026-12-23",
                "2026-12-24",
                "2026-12-28",
                "2026-12-28",
                "2026-12-28",
            ],
        )

    def test_02_ticker_extraction_filters_tphcm_and_vnd_noise(self) -> None:
        """TP.HCM and VND currency text must not false-match HCM/VND tickers."""
        vn100 = {"FPT", "PNJ", "TCB", "HCM", "VND", "MWG"}
        self.assertEqual(
            _extract_vn100_tickers("Bắt giam cựu Phó Chủ tịch phường Xuân Hòa, TP.HCM", vn100),
            [],
        )
        self.assertEqual(
            _extract_vn100_tickers("Tỷ giá USD/VND tăng mạnh, giải ngân 1.000 tỷ VND", vn100),
            [],
        )
        self.assertEqual(
            _extract_vn100_tickers("PNJ báo tin nóng; tự doanh mua cổ phiếu HCM và FPT", vn100),
            ["FPT", "HCM", "PNJ"],
        )

    def test_03_context_guarded_news_tags_and_lexicon(self) -> None:
        """Warrants, bond coupons, treasury sales, and loss-wiping must not false-trigger."""
        w_tags = tag_financial_news("CPNJ2004: Chấp thuận hủy niêm yết chứng quyền có bảo đảm")
        self.assertEqual(w_tags["is_legal_risk"], 0)

        coupon_tags = tag_financial_news("VIC: Thông báo lãi suất cho kỳ tính lãi 03 trái phiếu")
        self.assertEqual(coupon_tags["is_earnings_pos"], 0)

        sell_treas_tags = tag_financial_news("PNJ: CBTT bán cổ phiếu quỹ")
        self.assertEqual(sell_treas_tags["is_catalyst"], 0)
        self.assertEqual(sell_treas_tags["is_dilution_risk"], 1)

        wipe_loss_tags = tag_financial_news("HAGL chính thức xóa sạch lỗ lũy kế")
        self.assertEqual(wipe_loss_tags["is_earnings_neg"], 0)
        self.assertEqual(wipe_loss_tags["is_earnings_pos"], 1)

        drop_prof_tags = tag_financial_news("HSC báo lãi sụt giảm 48% trong quý 3")
        self.assertEqual(drop_prof_tags["is_earnings_neg"], 1)
        self.assertEqual(drop_prof_tags["is_earnings_pos"], 0)

        end_buy_tags = tag_financial_news("Chấm dứt chuỗi 5 tuần mua ròng liên tiếp")
        self.assertEqual(end_buy_tags["is_macro_tailwind"], 0)

        lbl_neg, sc_neg = score_headline_lexicon("UBCKNN xử phạt vi phạm hành chính và truy thu thuế")
        self.assertEqual(lbl_neg, "Negative")
        self.assertLess(sc_neg, 4.0)

        lbl_rescue, sc_rescue = score_headline_lexicon(
            "Chủ tịch DIG đã mua 10 triệu cp sau đợt giải chấp"
        )
        self.assertNotEqual(lbl_rescue, "Negative")
        self.assertGreater(sc_rescue, 4.0)

    def test_04_news_zero_lookahead_and_45d_slice_parity(self) -> None:
        """Corrupting future events must not leak into t; 45D slice must match full panel."""
        stocks_path = DATA_DIR / "daily_stocks.parquet"
        ev_path = DATA_DIR / "corporate_events.parquet"
        if not (stocks_path.exists() and ev_path.exists() and MODELS_PATH.exists()):
            self.skipTest("Data or model missing")

        syms = ["FPT", "VCB", "HPG", "MWG", "TCB"]
        px = pd.read_parquet(stocks_path, filters=[("symbol", "in", syms)])
        fund = pd.read_parquet(DATA_DIR / "fundamentals.parquet", filters=[("symbol", "in", syms)])
        idx = pd.read_parquet(DATA_DIR / "daily_indices.parquet")
        macro = pd.read_parquet(DATA_DIR / "macro_daily.parquet")
        ev = pd.read_parquet(ev_path, filters=[("symbol", "in", syms)])
        uni = pd.read_parquet(DATA_DIR / "universe_vn100.parquet")
        with open(MODELS_PATH, "rb") as f:
            bundle = pickle.load(f)

        # Zero lookahead check on FPT at bar 350
        fpt = px[px["symbol"] == "FPT"].sort_values("date").tail(450).reset_index(drop=True)
        cutoff = pd.to_datetime(fpt.loc[350, "date"])
        fpt_fn = fund[fund["symbol"] == "FPT"].copy()
        fpt_ev = ev[ev["symbol"] == "FPT"].copy()

        def _score_one(ev_df: pd.DataFrame) -> pd.Series:
            t_df = compute_stock_technicals_and_flow(fpt)
            t_df = attach_fundamentals_pit(t_df, fpt_fn)
            t_df = attach_breadth_macro_events(t_df, idx, macro, ev_df, uni)
            return score_dataframe(t_df, bundle=bundle).iloc[350]

        base_r = _score_one(fpt_ev)
        ev_corrupt = fpt_ev.copy()
        fut_mask = pd.to_datetime(ev_corrupt["trade_date"]) > cutoff
        ev_corrupt.loc[fut_mask, "sent_score"] = 0.5
        ev_corrupt.loc[fut_mask, "is_legal_risk"] = 1
        ev_corrupt.loc[fut_mask, "is_forced_sell"] = 1
        corr_r = _score_one(ev_corrupt)

        for col in (
            "news_sent_mean_15d", "news_sent_delta", "news_earn_net_20d",
            "news_legal_20d", "news_risk_any_20d", "mkt_news_sent_z60",
            "sec_news_sent_15d", "bottom_score", "uptrend_score",
        ):
            self.assertAlmostEqual(float(base_r[col]), float(corr_r[col]), places=6, msg=f"Leak in {col}")

        # 45D slice parity across 5 symbols
        max_dt = pd.to_datetime(px["date"]).max()
        recent_cutoff = max_dt - timedelta(days=45)
        full_parts, slice_parts = [], []
        for s, g in px.sort_values(["symbol", "date"]).groupby("symbol", sort=False):
            g_tail = g.tail(820).reset_index(drop=True)
            sp = attach_fundamentals_pit(compute_stock_technicals_and_flow(g_tail), fund[fund["symbol"] == s])
            full_parts.append(sp)
            slice_parts.append(sp[sp["date"] >= recent_cutoff])
        ev_trim = ev[pd.to_datetime(ev["trade_date"]) >= (recent_cutoff - timedelta(days=160))].reset_index(drop=True)
        idx_trim = idx[pd.to_datetime(idx["date"]) >= (recent_cutoff - timedelta(days=400))].reset_index(drop=True)
        mac_trim = macro[pd.to_datetime(macro["date"]) >= (recent_cutoff - timedelta(days=150))].reset_index(drop=True)

        p_full = attach_breadth_macro_events(pd.concat(full_parts, ignore_index=True), idx, macro, ev, uni)
        p_slice = attach_breadth_macro_events(pd.concat(slice_parts, ignore_index=True), idx_trim, mac_trim, ev_trim, uni)
        s_full = score_dataframe(p_full, bundle).groupby("symbol", as_index=False).tail(1).sort_values("symbol").reset_index(drop=True)
        s_slice = score_dataframe(p_slice, bundle).groupby("symbol", as_index=False).tail(1).sort_values("symbol").reset_index(drop=True)

        for col in (
            "news_sent_mean_15d", "news_sent_delta", "news_earn_net_20d",
            "news_risk_any_20d", "mkt_news_sent_z60", "sec_news_sent_15d",
            "bottom_score", "uptrend_score",
        ):
            np.testing.assert_allclose(
                s_full[col].to_numpy(dtype=float),
                s_slice[col].to_numpy(dtype=float),
                atol=1e-6,
                err_msg=f"45D slice news parity mismatch on {col}",
            )

    def test_05_news_pulse_and_api_endpoint(self) -> None:
        """Verify summarize_live_rss_pulse schema, _SCAN_EXPORT_COLS, and GET /api/news."""
        for col in ("news_sent_mean_15d", "news_risk_any_20d", "rss_headline", "rss_source", "rss_risk_flag"):
            self.assertIn(col, _SCAN_EXPORT_COLS)

        df_rss = pd.DataFrame(
            [
                {
                    "source_code": "cafef",
                    "source": "CafeF",
                    "pub_date": pd.Timestamp("2026-12-23 15:00:00"),
                    "title": "FPT báo lãi kỷ lục năm 2026",
                    "url": "https://cafef.vn/fpt.chn",
                    "symbols": "FPT",
                    "sentiment": "Positive",
                    "score": 8.0,
                    "is_legal_risk": 0,
                    "is_dilution_risk": 0,
                    "is_macro_stress": 0,
                    "is_macro_tailwind": 1,
                }
            ]
        )
        pulse = summarize_live_rss_pulse(df_rss, sources_ok=["cafef"])
        self.assertEqual(pulse["total_articles"], 1)
        self.assertIn("FPT", pulse["symbol_hits"])
        self.assertEqual(pulse["mood_label"], "Tích cực")

        with TestClient(app) as client:
            r = client.get("/api/news")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertIn("mood_label", body)
            self.assertIn("top_headlines", body)
            r_home = client.get("/")
            self.assertIn("news-pop-btn", r_home.text)
            self.assertIn("news-popover", r_home.text)

    def test_06_ml_source_whitelist_filters_noisy_macro_tags(self) -> None:
        """Noisy VNDirect macro wraps must not pollute ML rolling news features."""
        dates = pd.date_range("2024-01-01", periods=25, freq="B")
        panel = pd.DataFrame(
            {
                "symbol": ["FPT"] * len(dates),
                "date": dates,
                "close": 100.0,
                "sma_20": 98.0,
                "sma_50": 95.0,
                "sma_200": 90.0,
                "rsi_14": 55.0,
                "ret_1d": 0.5,
                "ret_20d": 2.0,
                "ret_60d": 5.0,
                "floor_hit_flag": 0.0,
                "ceiling_hit_flag": 0.0,
                "vol_ratio_20d": 1.0,
                "foreign_net_val_1d": 0.0,
                "foreign_net_val_5d": 0.0,
                "pe_pit": 15.0,
                "pb_pit": 3.0,
            }
        )
        ev = pd.DataFrame(
            [
                {"symbol": "FPT", "trade_date": dates[15], "source": "dtck", "sent_score": 8.0, "is_legal_risk": 0, "is_earnings_pos": 1},
                {"symbol": "FPT", "trade_date": dates[16], "source": "vnd_vneconomy", "sent_score": 1.0, "is_legal_risk": 1, "is_earnings_pos": 0},
                {"symbol": "FPT", "trade_date": dates[16], "source": "vnd_tapchicongthuong", "sent_score": 1.0, "is_legal_risk": 1, "is_earnings_pos": 0},
            ]
        )
        out = attach_breadth_macro_events(panel, pd.DataFrame(), pd.DataFrame(), ev, pd.DataFrame())
        last = out.iloc[-1]
        self.assertEqual(float(last["news_legal_20d"]), 0.0)
        self.assertEqual(float(last["news_earn_net_20d"]), 1.0)
        self.assertGreater(float(last["news_sent_mean_15d"]), 0.0)

        # Legacy fixtures without a 'source' column continue to work unchanged
        ev_legacy = ev.drop(columns=["source"]).iloc[[1]]
        out_leg = attach_breadth_macro_events(panel, pd.DataFrame(), pd.DataFrame(), ev_legacy, pd.DataFrame())
        self.assertEqual(float(out_leg.iloc[-1]["news_legal_20d"]), 1.0)


if __name__ == "__main__":
    unittest.main()
