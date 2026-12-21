"""Tests for the v4 Dual-Horizon Multi-Bagger & Stage-2 Tight-Base Ignition upgrade."""

from __future__ import annotations

import pickle
import re
import unittest
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from vn100.config import BASE_DIR, BOTTOM_STRONG_THRESHOLD, DATA_DIR, MODELS_PATH, UPTREND_STRONG_THRESHOLD
from vn100.data_fetcher import repair_ssi_unadjusted_islands
from vn100.independent_backtest import AuditConfig, _build_symbol_cache, _check_entry, _simulate_trade_path, prepare_scored_panel
from vn100.indicators import (
    attach_breadth_macro_events,
    attach_fundamentals_pit,
    compute_stock_technicals_and_flow,
)
from vn100.notifier import (
    format_mobile_alert_text,
    format_signal_label_vi,
    format_telegram_html,
    is_strong_signal_type,
)
from vn100.realtime_scanner import (
    _apply_live_microstructure_and_signals,
    _build_reasons_vi,
    merge_live_snapshot_onto_history,
)
from vn100.scoring_model import score_dataframe
from vn100.web_app import _SCAN_EXPORT_COLS, app


class _ConstantProbModel:
    """Deterministic classifier stub for isolated synthetic scoring tests."""

    def __init__(self, prob: float) -> None:
        self.prob = float(prob)

    def predict_proba(self, x: pd.DataFrame) -> np.ndarray:
        n = len(x)
        return np.column_stack([np.full(n, 1.0 - self.prob), np.full(n, self.prob)])


def _make_stub_bundle(prob_b: float = 0.70, prob_u: float = 0.60, prob_mb: float = 0.55) -> dict:
    return {
        "feature_cols": ["rsi_14", "drawdown_60d_pct"],
        "feature_cols_uptrend": ["rsi_14", "dist_ma20_pct"],
        "feature_cols_multibagger": ["pb_pit", "prior_atr_min_20d"],
        "lr_weight": 0.50,
        "mb_lr_weight": 0.50,
        "model_bottom_lr": _ConstantProbModel(prob_b),
        "model_bottom": _ConstantProbModel(prob_b),
        "model_uptrend_lr": _ConstantProbModel(prob_u),
        "model_uptrend": _ConstantProbModel(prob_u),
        "model_mb_uptrend_lr": _ConstantProbModel(prob_mb),
        "model_mb_uptrend": _ConstantProbModel(prob_mb),
        "model_mb_bottom_lr": _ConstantProbModel(prob_mb),
        "model_mb_bottom": _ConstantProbModel(prob_mb),
        "bottom_base_rate": 0.25,
        "uptrend_base_rate": 0.35,
        "mb_uptrend_base_rate": 0.20,
        "mb_bottom_base_rate": 0.20,
    }


def _make_base_synthetic_rows(n_rows: int = 3, start_date: str = "2025-03-10") -> pd.DataFrame:
    dates = pd.bdate_range(start_date, periods=n_rows)
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": ["SYN1"] * n_rows,
            "sector": ["Industrials"] * n_rows,
            "open": np.full(n_rows, 20_000.0),
            "high": np.full(n_rows, 21_000.0),
            "low": np.full(n_rows, 19_800.0),
            "close": np.full(n_rows, 20_800.0),
            "open_raw": np.full(n_rows, 20_000.0),
            "high_raw": np.full(n_rows, 21_000.0),
            "low_raw": np.full(n_rows, 19_800.0),
            "close_raw": np.full(n_rows, 20_800.0),
            "volume": np.full(n_rows, 4_000_000.0),  # ~83.2 bn VND/day ADTV
            "sma_20": np.full(n_rows, 18_500.0),
            "sma_50": np.full(n_rows, 17_800.0),
            "sma_200": np.full(n_rows, 17_000.0),
            "ema_10": np.full(n_rows, 19_500.0),
            "atr_14": np.full(n_rows, 400.0),
            "atr_14_pct": np.full(n_rows, 1.9),
            "prior_atr_min_20d": np.full(n_rows, 1.3),
            "prior_bb_squeeze_20d": np.full(n_rows, 0.12),
            "prior_bb_width_min_20d": np.full(n_rows, 4.5),
            "base_range_60d_pct": np.full(n_rows, 18.0),
            "ret_60d_prev5": np.full(n_rows, 8.0),
            "breakout_60d_pct": np.full(n_rows, 4.5),
            "breakout_120d_pct": np.full(n_rows, 6.0),
            "low_20d_prev": np.full(n_rows, 18_000.0),
            "high_20d_prev": np.full(n_rows, 19_900.0),
            "dist_ma20_pct": np.full(n_rows, 12.4),
            "dist_ma50_pct": np.full(n_rows, 16.8),
            "ma20_slope_5d": np.full(n_rows, 2.0),
            "ma50_slope_5d": np.full(n_rows, 1.1),
            "ret_1d": np.full(n_rows, 3.5),
            "ret_5d": np.full(n_rows, 10.5),
            "ret_20d": np.full(n_rows, 14.0),
            "ret_60d": np.full(n_rows, 16.0),
            "ret_120d": np.full(n_rows, 18.0),
            "close_pos_in_bar": np.full(n_rows, 0.85),
            "rsi_14": np.full(n_rows, 67.0),
            "rsi_7": np.full(n_rows, 70.0),
            "mfi_14": np.full(n_rows, 66.0),
            "cmf_20": np.full(n_rows, 0.22),
            "obv_slope_10d": np.full(n_rows, 0.55),
            "vol_ratio_20d": np.full(n_rows, 2.4),
            "vol_thrust_5d": np.full(n_rows, 3.1),
            "vol_dryup_5d_min": np.full(n_rows, 0.55),
            "pocket_pivot_flag": np.ones(n_rows),
            "pocket_pivots_10d": np.full(n_rows, 3.0),
            "macd_hist_pct": np.full(n_rows, 0.45),
            "plus_di_14": np.full(n_rows, 34.0),
            "minus_di_14": np.full(n_rows, 12.0),
            "adx_14": np.full(n_rows, 28.0),
            "bb_pct_b": np.full(n_rows, 0.92),
            "bb_width_pct_rank_252d": np.full(n_rows, 0.30),
            "pos_in_20d_range": np.full(n_rows, 0.90),
            "rs_20d_vs_vnindex": np.full(n_rows, 11.5),
            "rs_60d_vs_vnindex": np.full(n_rows, 13.0),
            "rs_120d_vs_vnindex": np.full(n_rows, 15.0),
            "drawdown_60d_pct": np.full(n_rows, -1.0),
            "drawdown_252d_pct": np.full(n_rows, -10.0),
            "drawdown_504d_pct": np.full(n_rows, -28.0),
            "floor_hits_5d": np.zeros(n_rows),
            "floor_hit_flag": np.zeros(n_rows),
            "ceiling_hit_flag": np.zeros(n_rows),
            "hammer_flag": np.zeros(n_rows),
            "bullish_engulfing_flag": np.zeros(n_rows),
            "rsi_bull_div_flag": np.zeros(n_rows),
            "obv_bull_div_flag": np.zeros(n_rows),
            "foreign_net_val_5d": np.full(n_rows, 25.0),
            "foreign_net_pct_liq_5d": np.full(n_rows, 2.0),
            "order_imbalance_pct": np.full(n_rows, 14.0),
            "pe_pit": np.full(n_rows, 14.0),
            "pb_pit": np.full(n_rows, 1.15),
            "pe_pct_rank_3y": np.full(n_rows, 0.20),
            "pb_pct_rank_3y": np.full(n_rows, 0.18),
            "pe_rel_sector": np.full(n_rows, 0.75),
            "pb_rel_sector": np.full(n_rows, 0.72),
            "roe_pct": np.full(n_rows, 14.0),
            "roa_pct": np.full(n_rows, 7.0),
            "ttm_profit": np.full(n_rows, 900e9),
            "q_profit": np.full(n_rows, 350e9),
            "is_profitable": np.ones(n_rows),
            "rev_yoy_pct": np.full(n_rows, 35.0),
            "profit_yoy_pct": np.full(n_rows, 90.0),
            "profit_qoq_pct": np.full(n_rows, 80.0),
            "profit_accel_pct": np.full(n_rows, 30.0),
            "mkt_pct_above_ma20": np.full(n_rows, 68.0),
            "mkt_pct_above_ma50": np.full(n_rows, 62.0),
            "mkt_pct_rsi_lt30": np.full(n_rows, 2.0),
            "vnindex_dist_ma20_pct": np.full(n_rows, 2.0),
            "vnindex_dist_ma50_pct": np.full(n_rows, 3.2),
            "vnindex_dist_ma200_pct": np.full(n_rows, 5.0),
            "vnindex_drawdown_60d_pct": np.full(n_rows, -1.5),
            "vnindex_ret_5d": np.full(n_rows, 1.8),
            "vnindex_ret_1d": np.full(n_rows, 0.6),
            "erp_pct": np.full(n_rows, 3.8),
            "sp500_ret_20d_pct": np.full(n_rows, 2.5),
            "positive_news_15d": np.ones(n_rows),
            "insider_buy_15d": np.zeros(n_rows),
            "dividend_event_15d": np.zeros(n_rows),
        }
    )


class TestMultibaggerUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        stocks_path = DATA_DIR / "daily_stocks.parquet"
        fund_path = DATA_DIR / "fundamentals.parquet"
        idx_path = DATA_DIR / "daily_indices.parquet"
        macro_path = DATA_DIR / "macro_daily.parquet"
        if not (stocks_path.exists() and MODELS_PATH.exists()):
            raise unittest.SkipTest("Run pipeline & analyze before running multibagger upgrade tests.")
        cls.stocks = pd.read_parquet(stocks_path)
        cls.fund = pd.read_parquet(fund_path)
        cls.indices = pd.read_parquet(idx_path)
        cls.macro = pd.read_parquet(macro_path)
        with open(MODELS_PATH, "rb") as f:
            cls.bundle = pickle.load(f)

    def test_01_zero_lookahead_new_features_and_ml_mb_prob(self) -> None:
        """Corrupting future bars (> t=350) must not alter new features or ml_multibagger_prob at t=350."""
        fpt = self.stocks[self.stocks["symbol"] == "FPT"].sort_values("date").head(600).copy().reset_index(drop=True)
        fpt_fund = self.fund[self.fund["symbol"] == "FPT"].copy()

        def _run(df_px: pd.DataFrame, df_fn: pd.DataFrame) -> pd.Series:
            t_df = compute_stock_technicals_and_flow(df_px)
            t_df = attach_fundamentals_pit(t_df, df_fn)
            t_df = attach_breadth_macro_events(t_df, self.indices, self.macro)
            return score_dataframe(t_df, bundle=self.bundle).iloc[350]

        base_row = _run(fpt, fpt_fund)

        cutoff_dt = pd.to_datetime(fpt.loc[350, "date"])
        fpt_corrupt = fpt.copy()
        fut_mask = pd.to_datetime(fpt_corrupt["date"]) > cutoff_dt
        for c in ("open", "high", "low", "close", "open_raw", "high_raw", "low_raw", "close_raw", "volume", "foreign_net_val"):
            if c in fpt_corrupt.columns:
                fpt_corrupt.loc[fut_mask, c] = fpt_corrupt.loc[fut_mask, c] * 8.0

        fund_corrupt = fpt_fund.copy()
        fut_f = pd.to_datetime(fund_corrupt["available_date"]) > cutoff_dt
        fund_corrupt.loc[fut_f, "ttm_profit"] = fund_corrupt.loc[fut_f, "ttm_profit"] * 0.05
        fund_corrupt.loc[fut_f, "q_profit"] = -500e9
        fund_corrupt.loc[fut_f, "roe_pct"] = 99.0

        corrupt_row = _run(fpt_corrupt, fund_corrupt)

        new_cols = [
            "high_504d", "drawdown_504d_pct", "high_60d_prev", "high_120d_prev",
            "breakout_60d_pct", "breakout_120d_pct", "prior_atr_min_20d",
            "prior_bb_squeeze_20d", "prior_bb_width_min_20d", "base_range_60d_pct",
            "ret_60d_prev5", "ret_120d", "vol_thrust_5d", "pocket_pivots_10d",
            "rs_120d_vs_vnindex", "bv_yield_pct", "turnaround_surge",
            "dd_stab_252_60", "dd_stab_504_60",
            "ml_bottom_prob", "ml_uptrend_prob", "ml_multibagger_prob",
            "bottom_score", "uptrend_score",
        ]
        for col in new_cols:
            v1, v2 = base_row[col], corrupt_row[col]
            if pd.isna(v1) and pd.isna(v2):
                continue
            self.assertAlmostEqual(float(v1), float(v2), places=6, msg=f"Look-ahead leak in {col}")
        self.assertEqual(base_row["action_signal"], corrupt_row["action_signal"])

    def test_02_stage2_tight_base_and_deep_coil_classify_strong_with_live_sync(self) -> None:
        """Stage-2 tight-base breakout, deep cyclical, and flat-coil setups must classify as STRONG."""
        self.assertIn("ml_multibagger_prob", _SCAN_EXPORT_COLS)
        bundle = _make_stub_bundle(prob_b=0.72, prob_u=0.58, prob_mb=0.55)

        # 1) Stage-2 tight-base breakout
        df_s2 = _make_base_synthetic_rows(n_rows=1, start_date="2025-03-10")
        scored_s2 = score_dataframe(df_s2, bundle=bundle)
        self.assertEqual(scored_s2.loc[0, "action_signal"], "UPTREND_STRONG")
        self.assertEqual(scored_s2.loc[0, "uptrend_tier"], "STRONG")
        self.assertGreaterEqual(float(scored_s2.loc[0, "uptrend_score"]), UPTREND_STRONG_THRESHOLD)
        # Convex trade plan widens target_1 beyond default 1.85R
        px = float(scored_s2.loc[0, "close_raw"])
        risk = px - float(scored_s2.loc[0, "stop_loss"])
        self.assertGreater(float(scored_s2.loc[0, "target_1"]), px + 2.5 * risk)

        # Live microstructure promotion of a borderline Stage-2 UPTREND_MEDIUM (70.5 -> 74.0)
        df_s2_live = scored_s2.copy()
        df_s2_live["uptrend_score"] = 70.5
        df_s2_live["action_signal"] = "UPTREND_MEDIUM"
        df_s2_live["uptrend_tier"] = "MEDIUM"
        df_s2_live["active_buy_pct"] = 70.0  # +4.0 micro_adj -> 74.5
        df_s2_live["_in_up_cooldown"] = False
        df_s2_live["_adtv_20d_bn"] = 80.0
        live_s2 = _apply_live_microstructure_and_signals(df_s2_live)
        self.assertEqual(live_s2.loc[0, "action_signal"], "UPTREND_STRONG")
        self.assertEqual(live_s2.loc[0, "uptrend_tier"], "STRONG")

        reasons_s2 = " | ".join(_build_reasons_vi(live_s2.iloc[0]))
        self.assertIn("Stage-2", reasons_s2)
        self.assertIn("QoQ", reasons_s2)
        self.assertIn("ML", reasons_s2)

        # 2) Deep cyclical turnaround (dd252 <= -40%, pb_pit <= 1.0, q_profit > 0, strong QoQ)
        df_cyc = _make_base_synthetic_rows(n_rows=1, start_date="2025-01-15")
        df_cyc["close"] = 9_250.0
        df_cyc["close_raw"] = 9_250.0
        df_cyc["sma_20"] = 9_300.0
        df_cyc["sma_50"] = 9_800.0
        df_cyc["sma_200"] = 11_500.0
        df_cyc["dist_ma20_pct"] = -0.5
        df_cyc["drawdown_252d_pct"] = -47.0
        df_cyc["drawdown_504d_pct"] = -52.0
        df_cyc["drawdown_60d_pct"] = -18.0
        df_cyc["atr_14_pct"] = 2.5
        df_cyc["rsi_14"] = 41.0
        df_cyc["mfi_14"] = 36.0
        df_cyc["bb_pct_b"] = 0.25
        df_cyc["pb_pit"] = 0.85
        df_cyc["pb_pct_rank_3y"] = 0.08
        df_cyc["pe_pct_rank_3y"] = 0.15
        df_cyc["low_20d_prev"] = 8_900.0
        df_cyc["ret_1d"] = 2.4
        df_cyc["close_pos_in_bar"] = 0.78
        df_cyc["profit_qoq_pct"] = 115.0
        df_cyc["profit_yoy_pct"] = 95.0
        scored_cyc = score_dataframe(df_cyc, bundle=bundle)
        self.assertEqual(scored_cyc.loc[0, "action_signal"], "BOTTOM_STRONG")
        self.assertGreaterEqual(float(scored_cyc.loc[0, "bottom_score"]), BOTTOM_STRONG_THRESHOLD)

        reasons_cyc = " | ".join(_build_reasons_vi(scored_cyc.iloc[0]))
        self.assertIn("Chu kỳ sâu P/B", reasons_cyc)

        # 3) Multi-year flat accumulation coil (dd504 <= -25%, dd252 <= -15%, dd60 in [-12, -3.5], atr <= 1.85)
        df_coil = df_cyc.copy()
        df_coil["close"] = 40_250.0
        df_coil["close_raw"] = 40_250.0
        df_coil["sma_20"] = 40_500.0
        df_coil["drawdown_504d_pct"] = -46.0
        df_coil["drawdown_252d_pct"] = -19.0
        df_coil["drawdown_60d_pct"] = -6.2
        df_coil["atr_14_pct"] = 1.05
        df_coil["rsi_14"] = 45.0
        df_coil["pb_pit"] = 1.15
        df_coil["cmf_20"] = 0.18
        df_coil["ret_1d"] = 1.2
        df_coil["close_pos_in_bar"] = 0.75
        scored_coil = score_dataframe(df_coil, bundle=bundle)
        self.assertEqual(scored_coil.loc[0, "action_signal"], "BOTTOM_STRONG")
        live_coil = _apply_live_microstructure_and_signals(scored_coil)
        self.assertEqual(live_coil.loc[0, "action_signal"], "BOTTOM_STRONG")
        reasons_coil = " | ".join(_build_reasons_vi(live_coil.iloc[0]))
        self.assertIn("Tích lũy phẳng đáy 2Y", reasons_coil)

    def test_03_value_traps_blocked_in_scoring_and_live_microstructure(self) -> None:
        """Value traps (q_profit <= 0) must stay blocked from STRONG even with high ML MB prob or live active buy."""
        bundle = _make_stub_bundle(prob_b=0.95, prob_u=0.95, prob_mb=0.95)
        df_trap = _make_base_synthetic_rows(n_rows=2, start_date="2025-04-01")
        df_trap["q_profit"] = -200e9
        df_trap["profit_yoy_pct"] = -120.0
        df_trap["profit_qoq_pct"] = -80.0
        # Row 1 mimics deep-cyclical bottom setup with q_profit < 0
        df_trap.loc[1, "close"] = 9_250.0
        df_trap.loc[1, "close_raw"] = 9_250.0
        df_trap.loc[1, "sma_20"] = 9_300.0
        df_trap.loc[1, "drawdown_252d_pct"] = -50.0
        df_trap.loc[1, "drawdown_60d_pct"] = -18.0
        df_trap.loc[1, "pb_pit"] = 0.65
        df_trap.loc[1, "rsi_14"] = 34.0

        scored = score_dataframe(df_trap, bundle=bundle)
        self.assertLessEqual(float(scored.loc[0, "uptrend_score"]), 58.0)
        self.assertLessEqual(float(scored.loc[1, "bottom_score"]), 58.0)
        self.assertFalse(scored["action_signal"].isin(["UPTREND_STRONG", "BOTTOM_STRONG"]).any())

        # Live +4 active_buy_pct must NOT lift q_loss above 58.0 or promote to STRONG
        scored_live = scored.copy()
        scored_live["active_buy_pct"] = 100.0
        scored_live["_in_up_cooldown"] = False
        scored_live["_adtv_20d_bn"] = 100.0
        live_adj = _apply_live_microstructure_and_signals(scored_live)
        self.assertLessEqual(float(live_adj.loc[0, "uptrend_score"]), 58.0)
        self.assertEqual(live_adj.loc[0, "action_signal"], "NEUTRAL")
        self.assertEqual(live_adj.loc[1, "action_signal"], "NEUTRAL")

    def test_04_live_45d_slice_parity_with_full_panel(self) -> None:
        """45-day live scanner slice (after 820-bar indicators) must match full-panel scoring on latest date."""
        sample_syms = sorted(self.stocks["symbol"].unique())[:12]
        sub = self.stocks[self.stocks["symbol"].isin(sample_syms)].copy()
        max_dt = pd.to_datetime(sub["date"]).max()
        hist_820 = (
            sub.sort_values(["symbol", "date"])
            .groupby("symbol", group_keys=False)
            .tail(820)
            .reset_index(drop=True)
        )
        # Simulate live snapshot matching latest historical day
        latest_day = hist_820[pd.to_datetime(hist_820["date"]) == max_dt].copy()
        latest_day["has_live_match"] = True
        latest_day["vol_projection_scale"] = 1.0
        latest_day["active_buy_pct"] = 50.0
        latest_day["bid_ask_ratio"] = 1.0
        latest_day["session"] = "AFTER_HOURS"
        combined = merge_live_snapshot_onto_history(hist_820, latest_day, trailing_sessions=820)

        recent_cutoff = pd.to_datetime(combined["date"]).max() - timedelta(days=45)
        idx_trimmed = self.indices[pd.to_datetime(self.indices["date"]) >= (recent_cutoff - timedelta(days=400))].reset_index(drop=True)
        macro_trimmed = self.macro[pd.to_datetime(self.macro["date"]) >= (recent_cutoff - timedelta(days=150))].reset_index(drop=True)

        fund_by_sym = {s: g for s, g in self.fund.groupby("symbol", sort=False)}
        empty_f = self.fund.iloc[0:0].copy()

        full_parts: list[pd.DataFrame] = []
        slice_parts: list[pd.DataFrame] = []
        for sym, grp in combined.groupby("symbol", sort=False):
            sp = compute_stock_technicals_and_flow(grp)
            sp = attach_fundamentals_pit(sp, fund_by_sym.get(sym, empty_f))
            full_parts.append(sp)
            slice_parts.append(sp[sp["date"] >= recent_cutoff])

        full_panel = attach_breadth_macro_events(pd.concat(full_parts, ignore_index=True), self.indices, self.macro)
        slice_panel = attach_breadth_macro_events(pd.concat(slice_parts, ignore_index=True), idx_trimmed, macro_trimmed)

        scored_full = score_dataframe(full_panel, self.bundle).groupby("symbol", as_index=False, sort=False).tail(1).sort_values("symbol").reset_index(drop=True)
        scored_slice = score_dataframe(slice_panel, self.bundle).groupby("symbol", as_index=False, sort=False).tail(1).sort_values("symbol").reset_index(drop=True)

        self.assertEqual(scored_full["symbol"].tolist(), scored_slice["symbol"].tolist())
        self.assertEqual(scored_full["action_signal"].tolist(), scored_slice["action_signal"].tolist())
        for col in ("bottom_score", "uptrend_score", "ml_bottom_prob", "ml_uptrend_prob", "ml_multibagger_prob"):
            np.testing.assert_allclose(
                scored_full[col].to_numpy(dtype=float),
                scored_slice[col].to_numpy(dtype=float),
                atol=1e-6,
                err_msg=f"45-day slice mismatch on {col}",
            )

    def test_05_oos_2025_multibagger_case_studies_and_zero_symbol_hardcoding(self) -> None:
        """Verify 2025 VIC/VHM/VIX/GEX earn STRONG signals before >=+80% runs with zero symbol hardcoding."""
        # 1) Verify zero ticker hardcoding anywhere in vn100/*.py
        src_dir = BASE_DIR / "vn100"
        ticker_pat = re.compile(r"""["'](VIC|VHM|VIX|GEX)["']""")
        for py_path in sorted(src_dir.glob("*.py")):
            txt = py_path.read_text(encoding="utf-8")
            self.assertIsNone(
                ticker_pat.search(txt),
                f"Hardcoded case-study ticker found in {py_path.name}",
            )

        # 2) Verify OOS 2025 STRONG triggers on rebuilt feature panel (using strictly <=2024-12-31 models)
        fp_path = DATA_DIR / "feature_panel_2020_2026.parquet"
        if not fp_path.exists():
            self.skipTest("feature_panel_2020_2026.parquet missing")
        panel = pd.read_parquet(fp_path)
        panel["date"] = pd.to_datetime(panel["date"])
        scored = score_dataframe(panel, self.bundle).sort_values(["symbol", "date"]).reset_index(drop=True)

        for sym in ("VIC", "VHM", "VIX", "GEX"):
            sub = scored[scored["symbol"] == sym].sort_values("date").reset_index(drop=True)
            o_arr = sub["open"].to_numpy(dtype=float)
            h_arr = sub["high"].to_numpy(dtype=float)
            m = len(sub)
            fwd126 = np.full(m, np.nan)
            for i in range(m - 2):
                ep = o_arr[i + 1]
                if np.isfinite(ep) and ep > 0:
                    fwd126[i] = (np.nanmax(h_arr[i + 1 : min(m, i + 127)]) / ep - 1.0) * 100.0
            sub["fwd_max_gain_126d"] = fwd126

            strong_2025 = sub[
                (sub["date"] >= pd.Timestamp("2025-01-01"))
                & (sub["date"] <= pd.Timestamp("2025-12-31"))
                & (sub["action_signal"].isin(["UPTREND_STRONG", "BOTTOM_STRONG"]))
                & (sub["fwd_max_gain_126d"] >= 80.0)
            ]
            self.assertGreaterEqual(
                len(strong_2025),
                1,
                f"Expected >=1 STRONG signal in 2025 for {sym} ahead of >=+80% 126D run",
            )

    def test_06_v5_data_repair_and_zero_valuation_cliffs(self) -> None:
        """Verify SSI unadjusted island repair and zero non-FS P/B valuation cliffs."""
        syn = pd.DataFrame(
            {
                "date": pd.bdate_range("2024-01-02", periods=5),
                "open": [20000.0, 20000.0, 40000.0, 20000.0, 20000.0],
                "high": [20500.0, 20500.0, 41000.0, 20500.0, 20500.0],
                "low": [19500.0, 19500.0, 39000.0, 19500.0, 19500.0],
                "close": [20000.0, 20000.0, 40000.0, 20000.0, 20000.0],
                "open_raw": [40000.0, 40000.0, 40000.0, 40000.0, 40000.0],
                "high_raw": [41000.0, 41000.0, 41000.0, 41000.0, 41000.0],
                "low_raw": [39000.0, 39000.0, 39000.0, 39000.0, 39000.0],
                "close_raw": [40000.0, 40000.0, 40000.0, 40000.0, 40000.0],
                "volume": [1000000.0] * 5,
            }
        )
        repaired, n_fixes = repair_ssi_unadjusted_islands(syn)
        self.assertGreaterEqual(n_fixes, 1)
        self.assertLess(float(repaired.loc[2, "close"]), 25000.0)

        for sym in ("FPT", "VHC"):
            px = self.stocks[self.stocks["symbol"] == sym].sort_values("date").copy()
            fn = self.fund[self.fund["symbol"] == sym].copy()
            if px.empty or fn.empty:
                continue
            tech = compute_stock_technicals_and_flow(px)
            pit = attach_fundamentals_pit(tech, fn)
            pb_ratio = (pit["pb_pit"] / pit["pb_pit"].shift(1)).abs()
            px_ratio = (pit["close_raw"] / pit["close_raw"].shift(1)).abs()
            cliffs = pit[(pb_ratio > 2.5) & (px_ratio.between(0.85, 1.15))]
            self.assertEqual(len(cliffs), 0, f"Unexpected P/B valuation cliff in {sym}")

    def test_07_v5_secular_fpt_and_take_profit_2025(self) -> None:
        """Verify multi-year secular UPTREND_STRONG on FPT (2020-2024) and TAKE_PROFIT in early Feb 2025."""
        fp_path = DATA_DIR / "feature_panel_2020_2026.parquet"
        if not fp_path.exists():
            self.skipTest("feature_panel_2020_2026.parquet missing")
        panel = pd.read_parquet(fp_path)
        panel["date"] = pd.to_datetime(panel["date"])
        fpt = panel[panel["symbol"] == "FPT"].sort_values("date").reset_index(drop=True)
        scored = score_dataframe(fpt, self.bundle)

        sec_is = scored[
            (scored["date"] >= pd.Timestamp("2020-01-01"))
            & (scored["date"] <= pd.Timestamp("2024-12-31"))
            & (scored["action_signal"] == "UPTREND_STRONG")
        ]
        self.assertGreaterEqual(len(sec_is), 5, "Expected >=5 UPTREND_STRONG signals on FPT in 2020-2024")
        self.assertTrue(bool(sec_is["is_secular_up"].any()), "Expected Path-3 is_secular_up on FPT 2020-2024")

        tp_feb25 = scored[
            (scored["date"] >= pd.Timestamp("2025-01-20"))
            & (scored["date"] <= pd.Timestamp("2025-02-28"))
            & (scored["action_signal"].str.startswith("TAKE_PROFIT_"))
        ]
        self.assertGreaterEqual(len(tp_feb25), 1, "Expected TAKE_PROFIT trigger on FPT in early Feb 2025")

    def test_08_v10_superwave_climax_and_portfolio_5p1(self) -> None:
        """Verify V10 signal exits (VIC climax, BSR super-wave >=+50%) & 5+1 Core/SW overflow priority."""
        fp_path = DATA_DIR / "feature_panel_2020_2026.parquet"
        if not fp_path.exists():
            self.skipTest("feature_panel_2020_2026.parquet missing")
        panel = pd.read_parquet(fp_path)
        panel["date"] = pd.to_datetime(panel["date"])
        vic = panel[panel["symbol"] == "VIC"].sort_values("date").reset_index(drop=True)
        sc_vic = prepare_scored_panel(score_dataframe(vic, self.bundle))
        sd_vic = _build_symbol_cache(sc_vic)["VIC"]
        cfg = AuditConfig(start_date="2025-01-01", end_date="2026-12-31")
        vic_strong = sc_vic[
            (sc_vic["date"] >= pd.Timestamp("2025-01-01"))
            & (sc_vic["date"] <= pd.Timestamp("2025-12-31"))
            & (sc_vic["action_signal"].isin(["UPTREND_STRONG", "BOTTOM_STRONG"]))
        ]
        self.assertTrue(len(vic_strong) >= 1, "Expected >=1 STRONG signal on VIC in 2025")
        rets: list[float] = []
        reasons: list[str] = []
        for dt in vic_strong["date"]:
            sig_idx = int(sd_vic.dates.searchsorted(pd.Timestamp(dt).to_datetime64()))
            allowed, _, entry_idx, entry_px = _check_entry(sd_vic, sig_idx, cfg)
            if allowed:
                tr = _simulate_trade_path(sd_vic, sig_idx, entry_idx, entry_px, cfg)
                rets.append(float(tr.get("net_ret_pct", 0.0)))
                reasons.append(str(tr.get("exit_reason", "")))
        self.assertTrue(rets, "Expected >=1 executed VIC V10 trade in 2025 OOS")
        self.assertGreater(max(rets), 25.0, f"Expected VIC 2025 Climax Peak >+25%, got {max(rets):.1f}%")
        self.assertIn("TP_SIG_CLIMAX_PEAK", reasons)

        # Verify V10 5+1 Core priority & 1-SW overflow reservation causally on full scored mini-universe (BSR included)
        bsr = panel[panel["symbol"] == "BSR"].sort_values("date").reset_index(drop=True)
        sc_bsr = prepare_scored_panel(score_dataframe(bsr, self.bundle))
        self.assertIn("is_superwave_up", sc_bsr.columns)
        self.assertIn("is_added_sw", sc_bsr.columns)
        bsr_sw = sc_bsr[(sc_bsr["date"] >= pd.Timestamp("2026-01-01")) & (sc_bsr["is_superwave_up"])]
        if len(bsr_sw) >= 1:
            bsr_added = sc_bsr[(sc_bsr["date"] >= pd.Timestamp("2026-01-01")) & (sc_bsr["is_added_sw"])]
            if len(bsr_added) >= 1:
                self.assertLessEqual(float(bsr_added["uptrend_score"].max()), 72.3001)

    def test_09_v5_notifier_webapp_and_live_take_profit(self) -> None:
        """Verify TAKE_PROFIT_STRONG rendering in notifier, web_app, and live microstructure."""
        from starlette.testclient import TestClient

        self.assertIn("take_profit_score", _SCAN_EXPORT_COLS)
        self.assertIn("take_profit_tier", _SCAN_EXPORT_COLS)
        self.assertEqual(format_signal_label_vi("TAKE_PROFIT_STRONG"), "Chốt lời Mạnh")
        self.assertEqual(format_signal_label_vi("TAKE_PROFIT_MEDIUM"), "Chốt lời TB")
        self.assertTrue(is_strong_signal_type("TAKE_PROFIT_STRONG"))

        tp_alert = [
            {
                "created_at": "2026-12-14 10:15:00 ICT",
                "trading_date": "2026-12-14",
                "symbol": "TEST_TP",
                "signal_type": "TAKE_PROFIT_STRONG",
                "price": 120000.0,
                "bottom_score": 30.0,
                "uptrend_score": 55.0,
                "buy_zone": "118,000 - 121,000",
                "stop_loss": 112000.0,
                "target_1": 135000.0,
                "reasons": "Phân phối Stage-3 sau sóng +95% 1Y; Dòng tiền rút CMF -0.18",
            }
        ]
        plain = format_mobile_alert_text(tp_alert)
        tg_html = format_telegram_html(tp_alert)
        self.assertIn("🔴 CHỐT LỜI / PHÂN PHỐI", plain)
        self.assertIn("TEST_TP [TAKE_PROFIT_STRONG]", plain)
        self.assertIn("🔴 CHỐT LỜI / PHÂN PHỐI", tg_html)
        self.assertIn("<code>TAKE_PROFIT_STRONG</code>", tg_html)

        df_tp = _make_base_synthetic_rows(n_rows=1, start_date="2025-02-05")
        df_tp["take_profit_tier"] = "STRONG"
        df_tp["take_profit_score"] = 78.0
        df_tp["uptrend_score"] = 55.0
        df_tp["bottom_score"] = 30.0
        df_tp["action_signal"] = "TAKE_PROFIT_STRONG"
        df_tp["runup_252d_pct"] = 95.0
        df_tp["cmf_20"] = -0.18
        df_tp["dist_days_20d"] = 5.0
        live_tp = _apply_live_microstructure_and_signals(df_tp)
        self.assertEqual(live_tp.loc[0, "action_signal"], "TAKE_PROFIT_STRONG")
        self.assertEqual(live_tp.loc[0, "take_profit_tier"], "STRONG")
        reasons_tp = " | ".join(_build_reasons_vi(live_tp.iloc[0]))
        self.assertIn("Phân phối Stage-3", reasons_tp)

        with TestClient(app) as client:
            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            for marker in ("TAKE_PROFIT_STRONG", "TAKE_PROFIT_MEDIUM", "FAMILY_TAKE_PROFIT", "sig-TAKE_PROFIT_STRONG"):
                self.assertIn(marker, r_home.text)
            self.assertIn(">Quét live</button>", r_home.text)
            self.assertNotIn("Quét Live SSI", r_home.text)
            self.assertIn("no-store", r_home.headers.get("cache-control", ""))
            r_sw = client.get("/sw.js")
            self.assertIn("vn100-radar-shell-v10", r_sw.text)
            self.assertIn("is_added_sw", _SCAN_EXPORT_COLS)
            self.assertIn("is_superwave_up", _SCAN_EXPORT_COLS)
            self.assertIn("⚡SW", r_home.text)
            self.assertIn("no-store", r_sw.headers.get("cache-control", ""))


if __name__ == "__main__":
    unittest.main()
