"""Unit tests for independent HOSE T+2.5 backtest & audit engine."""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from vn100.independent_backtest import (
    AuditConfig,
    _build_symbol_cache,
    prepare_scored_panel,
    run_independent_audit,
    run_portfolio_simulation,
    run_signal_audit,
)
from vn100.indicators import attach_fundamentals_pit
from vn100.scoring_model import score_dataframe


class _ConstantProbModel:
    """Deterministic in-memory classifier stub so unit tests never touch models.pkl."""

    def __init__(self, prob: float = 0.90) -> None:
        self.prob = float(prob)

    def predict_proba(self, x: pd.DataFrame) -> np.ndarray:
        n = len(x)
        return np.column_stack([np.full(n, 1.0 - self.prob), np.full(n, self.prob)])


def _make_synthetic_panel(
    symbol: str = "TEST",
    sector: str = "Banks",
    n_bars: int = 12,
    start_date: str = "2025-01-02",
    base_price: float = 100.0,
    raw_multiplier: float = 1.0,
    signal_bar: int = 1,
    signal_type: str = "UPTREND_STRONG",
    score: float = 85.0,
) -> pd.DataFrame:
    dates = pd.bdate_range(start_date, periods=n_bars)
    close = np.full(n_bars, base_price, dtype=float)
    open_px = np.full(n_bars, base_price, dtype=float)
    high_px = np.full(n_bars, base_price * 1.01, dtype=float)
    low_px = np.full(n_bars, base_price * 0.99, dtype=float)

    df = pd.DataFrame({
        "date": dates,
        "symbol": symbol,
        "sector": sector,
        "open": open_px,
        "high": high_px,
        "low": low_px,
        "close": close,
        "open_raw": open_px * raw_multiplier,
        "high_raw": high_px * raw_multiplier,
        "low_raw": low_px * raw_multiplier,
        "close_raw": close * raw_multiplier,
        "ceiling_price": close * raw_multiplier * 1.07,
        "floor_price": close * raw_multiplier * 0.93,
        "volume": np.full(n_bars, 100_000_000.0 / max(1e-6, raw_multiplier)),
        "atr_14": np.full(n_bars, base_price * 0.02),
        "low_20d_prev": np.full(n_bars, base_price * 0.95),
        "ret_1d": np.zeros(n_bars, dtype=float),
        "vnindex_close": np.full(n_bars, 1250.0, dtype=float),
        "action_signal": ["NEUTRAL"] * n_bars,
        "uptrend_score": np.full(n_bars, 40.0, dtype=float),
        "bottom_score": np.full(n_bars, 40.0, dtype=float),
    })
    df.loc[signal_bar, "action_signal"] = signal_type
    if "UPTREND" in signal_type:
        df.loc[signal_bar, "uptrend_score"] = score
    else:
        df.loc[signal_bar, "bottom_score"] = score
    return df


class TestIndependentBacktest(unittest.TestCase):
    def test_a_ceiling_lockout_skip(self) -> None:
        """Ceiling-locked entry bar e=i+1 must be skipped (both ceiling_price and fallback paths)."""
        df = _make_synthetic_panel(n_bars=10, signal_bar=1, base_price=100.0)
        # Lock bar 2 (entry bar) at ceiling
        ceil_val = float(df.loc[2, "ceiling_price"])
        df.loc[2, "open_raw"] = ceil_val
        df.loc[2, "low_raw"] = ceil_val
        df.loc[2, "high_raw"] = ceil_val
        df.loc[2, "close_raw"] = ceil_val

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31")
        scored = prepare_scored_panel(df)
        cache = _build_symbol_cache(scored)
        audit, trades = run_signal_audit(cache, cfg, signal_types=("UPTREND_STRONG",))

        res = audit["UPTREND_STRONG"]
        self.assertEqual(res["raw_count"], 1)
        self.assertEqual(res["executed_trades"], 0)
        self.assertEqual(res["skipped_ceiling_pct"], 100.0)
        self.assertEqual(len(trades), 0)

        # Fallback path when ceiling_price <= 0: (ret_1d >= 6.6) & (high == low)
        df_fb = df.copy()
        df_fb["ceiling_price"] = 0.0
        df_fb.loc[2, ["open", "high", "low", "close"]] = 107.0
        df_fb.loc[2, "ret_1d"] = 7.0
        scored_fb = prepare_scored_panel(df_fb)
        audit_fb, _ = run_signal_audit(_build_symbol_cache(scored_fb), cfg, signal_types=("UPTREND_STRONG",))
        self.assertEqual(audit_fb["UPTREND_STRONG"]["skipped_ceiling_pct"], 100.0)
        self.assertEqual(audit_fb["UPTREND_STRONG"]["executed_trades"], 0)

    def test_b_floor_lockout_delayed_exit(self) -> None:
        """Floor-locked sessions on T+2.5 must block exit until first unlocked session."""
        df = _make_synthetic_panel(n_bars=12, signal_bar=1, base_price=100.0)
        # Entry on bar 2 at open=100.0. Initial stop ~ 96.0.
        # Bars 5 (e+3) and 6 (e+4) breach stop AND are floor-locked all session.
        for b in (5, 6):
            flr = float(df.loc[b, "floor_price"])
            df.loc[b, ["open", "high", "low", "close"]] = 90.0
            df.loc[b, ["open_raw", "high_raw", "low_raw", "close_raw"]] = flr

        # Bar 7 (e+5) unlocks at open=88.0 (< stop 96.0, well above floor_price 82.0)
        df.loc[7, ["open", "high", "low", "close"]] = [88.0, 91.0, 87.0, 89.0]
        df.loc[7, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [88.0, 91.0, 87.0, 89.0]
        df.loc[7, "floor_price"] = 82.0

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        scored = prepare_scored_panel(df)
        _, trades = run_signal_audit(_build_symbol_cache(scored), cfg, signal_types=("UPTREND_STRONG",))

        self.assertEqual(len(trades), 1)
        tr = trades[0]
        self.assertEqual(tr["floor_lock_days"], 2)
        self.assertEqual(tr["hold_bars"], 5)
        self.assertAlmostEqual(tr["exit_price"], 88.0, places=3)
        self.assertEqual(tr["exit_date"], df.loc[7, "date"].strftime("%Y-%m-%d"))

    def test_c_t25_gap_through_stop_at_open(self) -> None:
        """Stop breached during T+1/T+2 cannot fill; gap below stop at T+2.5 open exits at open."""
        df = _make_synthetic_panel(n_bars=10, signal_bar=1, base_price=100.0)
        # Entry at bar 2 open = 100.0; stop = 96.0.
        # Bars 3 (e+1) and 4 (e+2) crash to 82.0 (T+2.5 prevents exit)
        for b in (3, 4):
            df.loc[b, ["open", "high", "low", "close"]] = [85.0, 86.0, 80.0, 82.0]
            df.loc[b, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [85.0, 86.0, 80.0, 82.0]

        # Bar 5 (e+3 = earliest exit): gaps down to open=84.0 (< 96.0), NOT floor-locked
        df.loc[5, ["open", "high", "low", "close"]] = [84.0, 90.0, 83.0, 89.0]
        df.loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [84.0, 90.0, 83.0, 89.0]
        df.loc[5, "floor_price"] = 75.0

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        scored = prepare_scored_panel(df)
        _, trades = run_signal_audit(_build_symbol_cache(scored), cfg, signal_types=("UPTREND_STRONG",))

        self.assertEqual(len(trades), 1)
        tr = trades[0]
        self.assertEqual(tr["hold_bars"], 3)
        self.assertEqual(tr["exit_reason"], "STOP_LOSS_GAP")
        self.assertAlmostEqual(tr["exit_price"], 84.0, places=3)

    def test_d_zero_same_bar_close_leak_and_buy_zone_gap(self) -> None:
        """next_open must enter at open[t+1] (never close[t]) and respect buy_zone_high * 1.01."""
        df = _make_synthetic_panel(n_bars=10, signal_bar=1, base_price=100.0)
        # Signal bar 1 has close=100.0 (buy_zone_high = 101.5 -> limit = 102.515).
        # Next bar open = 102.0 (within buy zone, distinct from close[1]=100.0).
        df.loc[2, "open"] = 102.0
        df.loc[2, "high"] = 103.0
        df.loc[2, "low"] = 101.0
        df.loc[2, "open_raw"] = 102.0
        df.loc[2, "high_raw"] = 103.0
        df.loc[2, "low_raw"] = 101.0

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", respect_buy_zone=True)
        scored = prepare_scored_panel(df)
        _, trades = run_signal_audit(_build_symbol_cache(scored), cfg, signal_types=("UPTREND_STRONG",))

        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_date"], df.loc[2, "date"].strftime("%Y-%m-%d"))
        self.assertAlmostEqual(trades[0]["entry_price"], 102.0, places=3)

        # Now gap bar 2 open to 103.5 (> 101.5 * 1.01 = 102.515) -> must skip
        df_gap = df.copy()
        df_gap.loc[2, "open"] = 103.5
        df_gap.loc[2, "open_raw"] = 103.5
        scored_gap = prepare_scored_panel(df_gap)
        audit_gap, trades_gap = run_signal_audit(
            _build_symbol_cache(scored_gap), cfg, signal_types=("UPTREND_STRONG",)
        )
        self.assertEqual(audit_gap["UPTREND_STRONG"]["skipped_gap_pct"], 100.0)
        self.assertEqual(len(trades_gap), 0)

    def test_e_portfolio_max_positions_and_max_per_sector_caps(self) -> None:
        """Portfolio simulation must strictly enforce max_positions and max_per_sector."""
        frames = [
            _make_synthetic_panel("AAA", "Banks", n_bars=10, signal_bar=1, score=95.0),
            _make_synthetic_panel("BBB", "Banks", n_bars=10, signal_bar=1, score=92.0),
            _make_synthetic_panel("CCC", "Banks", n_bars=10, signal_bar=1, score=90.0),
            _make_synthetic_panel("DDD", "Banks", n_bars=10, signal_bar=1, score=88.0),
            _make_synthetic_panel("EEE", "Technology", n_bars=10, signal_bar=1, score=86.0),
            _make_synthetic_panel("FFF", "Technology", n_bars=10, signal_bar=1, score=84.0),
        ]
        panel = pd.concat(frames, ignore_index=True)

        cfg = AuditConfig(
            start_date="2025-01-01",
            end_date="2025-12-31",
            max_positions=3,
            max_per_sector=2,
            max_hold_bars=4,
        )
        scored = prepare_scored_panel(panel)
        cache = _build_symbol_cache(scored)
        port = run_portfolio_simulation(scored, cache, cfg)

        max_open = max(pt["open_positions"] for pt in port["equity_curve"])
        self.assertLessEqual(max_open, 3)
        self.assertEqual(max_open, 3)

        entered_syms = [t["symbol"] for t in port["trades"]]
        # Top 2 Banks (AAA, BBB) + top 1 Technology (EEE) selected out of 6 signals
        self.assertEqual(set(entered_syms), {"AAA", "BBB", "EEE"})
        bank_cnt = sum(1 for t in port["trades"] if t["sector"] == "Banks")
        self.assertLessEqual(bank_cnt, 2)

    def test_f_adjusted_price_basis_and_adverse_first_trailing(self) -> None:
        """Adjusted OHLC prevents split distortions; adverse-first intraday stop beats target."""
        # Raw prices are 2x adjusted prices (e.g., 2:1 split history)
        df = _make_synthetic_panel(n_bars=10, signal_bar=1, base_price=50.0, raw_multiplier=2.0)
        # Bar 5 has both low <= stop (48.0) and high >= target (54.0) -> adverse-first must hit STOP_LOSS
        df.loc[5, "low"] = 47.0
        df.loc[5, "high"] = 56.0
        df.loc[5, "low_raw"] = 94.0
        df.loc[5, "high_raw"] = 112.0

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        summary = run_independent_audit(panel=df, config=cfg, save=False, compare_baseline=False)
        sig = summary["signal_audit"]["UPTREND_STRONG"]
        self.assertEqual(sig["executed_trades"], 1)
        self.assertEqual(sig["win_rate_pct"], 0.0)
        self.assertIn("STOP_LOSS", sig["exit_reasons"])

    def test_g_causal_zero_lookahead_invariance(self) -> None:
        """Future bars (> t) must never leak into bar t features, entry price, or prior NAV."""
        df_a = _make_synthetic_panel("AAA", "Technology", n_bars=15, signal_bar=1, base_price=100.0, score=90.0)
        df_b = _make_synthetic_panel("BBB", "Banks", n_bars=15, signal_bar=2, base_price=50.0, signal_type="BOTTOM_STRONG", score=88.0)
        # AAA hits TAKE_PROFIT on bar 5 (e=2, T+2.5=5)
        df_a.loc[5, ["open", "high", "low", "close"]] = [109.0, 112.0, 108.5, 111.0]
        df_a.loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [109.0, 112.0, 108.5, 111.0]
        panel_base = pd.concat([df_a, df_b], ignore_index=True)

        # Mutate everything strictly after bar 6 (future bars 7..14)
        panel_mut = panel_base.copy()
        cutoff_date = pd.Timestamp(df_a.loc[6, "date"])
        fut_mask = pd.to_datetime(panel_mut["date"]) > cutoff_date
        for col in ("open", "high", "low", "close", "open_raw", "high_raw", "low_raw", "close_raw"):
            panel_mut.loc[fut_mask, col] = panel_mut.loc[fut_mask, col] * 0.45
        panel_mut.loc[fut_mask, "volume"] = 0.0
        panel_mut.loc[fut_mask, "action_signal"] = "UPTREND_STRONG"
        panel_mut.loc[fut_mask, "uptrend_score"] = 99.0

        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        scored_base = prepare_scored_panel(panel_base)
        scored_mut = prepare_scored_panel(panel_mut)

        causal_cols = [
            "_adtv_20d_bn",
            "_ceil_locked",
            "_floor_locked",
            "_plan_stop_adj",
            "_plan_target_adj",
            "_plan_trail_trigger_adj",
            "_plan_buy_zone_high_adj",
        ]
        pre_base = scored_base[scored_base["date"] <= cutoff_date].reset_index(drop=True)
        pre_mut = scored_mut[scored_mut["date"] <= cutoff_date].reset_index(drop=True)
        for col in causal_cols:
            np.testing.assert_allclose(
                pre_base[col].to_numpy(dtype=float),
                pre_mut[col].to_numpy(dtype=float),
                err_msg=f"Lookahead leakage detected in {col}",
            )

        res_base = run_independent_audit(panel=panel_base, config=cfg, save=False, compare_baseline=False)
        res_mut = run_independent_audit(panel=panel_mut, config=cfg, save=False, compare_baseline=False)

        eq_base = [pt for pt in res_base["portfolio"]["equity_curve"] if pt["date"] <= cutoff_date.strftime("%Y-%m-%d")]
        eq_mut = [pt for pt in res_mut["portfolio"]["equity_curve"] if pt["date"] <= cutoff_date.strftime("%Y-%m-%d")]
        self.assertEqual(eq_base, eq_mut)

        # Also verify entry at t+1 open never uses close/high/low of entry bar t+1
        df_entry = _make_synthetic_panel("CCC", "Retail", n_bars=10, signal_bar=1, base_price=100.0)
        df_entry.loc[2, ["open", "high", "low", "close"]] = [100.5, 108.0, 99.0, 107.0]
        df_entry.loc[2, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [100.5, 108.0, 99.0, 107.0]
        df_entry_alt = df_entry.copy()
        df_entry_alt.loc[2, ["high", "low", "close", "high_raw", "low_raw", "close_raw"]] = [101.0, 95.0, 96.0, 101.0, 95.0, 96.0]

        _, tr_1 = run_signal_audit(_build_symbol_cache(prepare_scored_panel(df_entry)), cfg, signal_types=("UPTREND_STRONG",))
        _, tr_2 = run_signal_audit(_build_symbol_cache(prepare_scored_panel(df_entry_alt)), cfg, signal_types=("UPTREND_STRONG",))
        self.assertEqual(len(tr_1), 1)
        self.assertEqual(len(tr_2), 1)
        self.assertAlmostEqual(tr_1[0]["entry_price"], 100.5, places=4)
        self.assertAlmostEqual(tr_2[0]["entry_price"], 100.5, places=4)

    def test_h_diagnostic_breakdowns_and_skip_counts(self) -> None:
        """Diagnostics must break down exit reasons, sectors, yearly OOS, and skip counts accurately."""
        # 1) Tech winner (TAKE_PROFIT: target_1 ~ 111.9, so high=115.0 triggers TP)
        df_win = _make_synthetic_panel("TECH1", "Technology", n_bars=10, signal_bar=1, base_price=100.0, score=95.0)
        df_win.loc[5, ["open", "high", "low", "close"]] = [109.0, 115.0, 108.0, 114.0]
        df_win.loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [109.0, 115.0, 108.0, 114.0]

        # 2) Bank loser (STOP_LOSS: stop_loss ~ 94.05, so low=91.0 triggers SL)
        df_loss = _make_synthetic_panel("BANK1", "Banks", n_bars=10, signal_bar=1, base_price=100.0, score=90.0)
        df_loss.loc[5, ["open", "high", "low", "close"]] = [98.0, 99.0, 91.0, 92.0]
        df_loss.loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [98.0, 99.0, 91.0, 92.0]

        # 3) Skipped due to ceiling lock on entry bar 2
        df_ceil = _make_synthetic_panel("CEIL1", "Retail", n_bars=10, signal_bar=1, base_price=100.0, score=85.0)
        ceil_val = float(df_ceil.loc[2, "ceiling_price"])
        df_ceil.loc[2, ["open_raw", "high_raw", "low_raw", "close_raw"]] = ceil_val

        # 4) Skipped due to gap above buy zone on entry bar 2
        df_gap = _make_synthetic_panel("GAP1", "Retail", n_bars=10, signal_bar=1, base_price=100.0, score=84.0)
        df_gap.loc[2, ["open", "open_raw"]] = 104.0

        # 5) Skipped due to illiquidity (ADTV < 3.0 bn)
        df_illiq = _make_synthetic_panel("ILLIQ1", "Utilities", n_bars=10, signal_bar=1, base_price=100.0, score=83.0)
        df_illiq["volume"] = 1_000.0  # 100 * 1000 / 1e9 = 0.0001 bn

        panel = pd.concat([df_win, df_loss, df_ceil, df_gap, df_illiq], ignore_index=True)
        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        summary = run_independent_audit(panel=panel, config=cfg, save=False, compare_baseline=False)

        diag = summary["diagnostics"]
        exit_port = diag["exit_reason_breakdown"]["portfolio"]
        self.assertEqual(exit_port["TAKE_PROFIT"]["count"], 1)
        self.assertEqual(exit_port["STOP_LOSS"]["count"], 1)

        sec_port = diag["sector_breakdown"]["portfolio"]
        self.assertEqual([r["sector"] for r in sec_port], ["Banks", "Technology"])
        self.assertLess(sec_port[0]["sum_net_pct"], 0.0)
        self.assertGreater(sec_port[1]["sum_net_pct"], 0.0)

        sk = diag["skip_reason_breakdown"]["UPTREND_STRONG"]
        self.assertEqual(sk["raw_count"], 5)
        self.assertEqual(sk["executed_trades"], 2)
        self.assertEqual(sk["skipped_ceiling_count"], 1)
        self.assertEqual(sk["skipped_gap_count"], 1)
        self.assertEqual(sk["skipped_illiquid_count"], 1)

        yr_sig = diag["is_vs_oos_breakdown"]["oos_by_year_and_signal"]
        self.assertIn("2025", yr_sig)
        self.assertEqual(yr_sig["2025"]["UPTREND_STRONG"]["count"], 2)

    def test_i_split_cliff_invariance(self) -> None:
        """pe_pit and pb_pit must remain continuous across a stock split between financial reports."""
        dates = pd.bdate_range("2025-03-06", periods=10)
        close_adj = np.full(10, 65_000.0, dtype=float)
        # Split ex-date on bar 4: close_raw drops 33.3% (97,500 -> 65,000) while close_adj is flat
        close_raw = np.array([97_500.0] * 4 + [65_000.0] * 6, dtype=float)
        panel = pd.DataFrame({
            "date": dates,
            "symbol": "VCB_SPLIT",
            "open": close_adj,
            "high": close_adj,
            "low": close_adj,
            "close": close_adj,
            "open_raw": close_raw,
            "high_raw": close_raw,
            "low_raw": close_raw,
            "close_raw": close_raw,
            "volume": np.full(10, 2_000_000.0),
        })
        df_fund = pd.DataFrame([{
            "symbol": "VCB_SPLIT",
            "available_date": pd.Timestamp("2025-03-01"),
            "ttm_revenue": 70e12,
            "ttm_profit": 32.5e12,
            "q_profit": 8.0e12,
            "rev_yoy_pct": 10.0,
            "profit_yoy_pct": 12.0,
            "profit_qoq_pct": 5.0,
            "profit_accel_pct": 2.0,
            "roe_pct": 20.0,
            "roa_pct": 1.5,
            "gross_margin_pct": 30.0,
            "net_margin_pct": 25.0,
            "debt_equity": 1.0,
            "debt_asset_pct": 90.0,
            "current_ratio": 1.2,
            "npl_pct": 1.0,
            "sharesOutstanding": 5_000_000_000.0,
            "equity_est": 162.5e12,
            "bv": 32_500.0,
            "eps": 6_500.0,
            "pe": 10.0,
            "pb": 2.0,
            "dividendYield": 0.0,
        }])

        out = attach_fundamentals_pit(panel, df_fund).sort_values("date").reset_index(drop=True)
        pe_before = float(out.loc[3, "pe_pit"])
        pe_after = float(out.loc[4, "pe_pit"])
        pb_before = float(out.loc[3, "pb_pit"])
        pb_after = float(out.loc[4, "pb_pit"])

        self.assertGreater(pe_before, 0.0)
        self.assertGreater(pb_before, 0.0)
        self.assertLess(abs(pe_after - pe_before) / pe_before, 0.02, f"Split cliff in pe_pit: {pe_before} -> {pe_after}")
        self.assertLess(abs(pb_after - pb_before) / pb_before, 0.02, f"Split cliff in pb_pit: {pb_before} -> {pb_after}")

    def test_j_value_trap_guard_q_profit_negative(self) -> None:
        """Stocks with ttm_profit > 0 but latest quarter loss (q_profit < 0) must not get STRONG_* signals."""
        dates = pd.bdate_range("2025-05-01", periods=10)
        # Row 0: bottom-turn setup; Row 1: uptrend-buy setup (both with ttm_profit > 0, cheap PB, but q_profit < 0)
        base = {
            "date": dates,
            "symbol": "TRAP1",
            "sector": "Consumer Goods",
            "open": np.full(10, 50_000.0),
            "high": np.full(10, 52_000.0),
            "low": np.full(10, 49_000.0),
            "close": np.full(10, 51_500.0),
            "open_raw": np.full(10, 50_000.0),
            "high_raw": np.full(10, 52_000.0),
            "low_raw": np.full(10, 49_000.0),
            "close_raw": np.full(10, 51_500.0),
            "volume": np.full(10, 2_000_000.0),  # ~103bn ADTV
            "sma_20": np.full(10, 50_000.0),
            "sma_50": np.full(10, 49_000.0),
            "sma_200": np.full(10, 48_000.0),
            "ema_10": np.full(10, 51_000.0),
            "atr_14": np.full(10, 1_200.0),
            "atr_14_pct": np.full(10, 2.3),
            "low_20d_prev": np.full(10, 48_000.0),
            "high_20d_prev": np.full(10, 52_000.0),
            "dist_ma20_pct": np.full(10, 3.0),
            "dist_ma50_pct": np.full(10, 5.1),
            "ret_1d": np.full(10, 1.5),
            "ret_5d": np.full(10, 3.0),
            "ret_20d": np.full(10, 4.0),
            "close_pos_in_bar": np.full(10, 0.85),
            "rsi_14": np.full(10, 58.0),
            "rsi_7": np.full(10, 60.0),
            "mfi_14": np.full(10, 55.0),
            "cmf_20": np.full(10, 0.15),
            "obv_slope_10d": np.full(10, 0.20),
            "vol_ratio_20d": np.full(10, 1.6),
            "vol_dryup_5d_min": np.full(10, 0.6),
            "macd_hist_pct": np.full(10, 0.3),
            "plus_di_14": np.full(10, 28.0),
            "minus_di_14": np.full(10, 14.0),
            "adx_14": np.full(10, 25.0),
            "bb_pct_b": np.full(10, 0.7),
            "bb_width_pct_rank_252d": np.full(10, 0.4),
            "pos_in_20d_range": np.full(10, 0.85),
            "rs_20d_vs_vnindex": np.full(10, 4.0),
            "rs_60d_vs_vnindex": np.full(10, 6.0),
            "drawdown_60d_pct": np.full(10, -2.0),
            "drawdown_252d_pct": np.full(10, -5.0),
            "floor_hits_5d": np.zeros(10),
            "floor_hit_flag": np.zeros(10),
            "ceiling_hit_flag": np.zeros(10),
            "hammer_flag": np.zeros(10),
            "bullish_engulfing_flag": np.zeros(10),
            "rsi_bull_div_flag": np.zeros(10),
            "obv_bull_div_flag": np.zeros(10),
            "pocket_pivot_flag": np.ones(10),
            "foreign_net_val_5d": np.full(10, 15.0),
            "foreign_net_pct_liq_5d": np.full(10, 1.5),
            "order_imbalance_pct": np.full(10, 10.0),
            "pe_pit": np.full(10, 3.6),
            "pb_pit": np.full(10, 0.46),
            "pe_pct_rank_3y": np.full(10, 0.05),
            "pb_pct_rank_3y": np.full(10, 0.05),
            "pe_rel_sector": np.full(10, 0.5),
            "pb_rel_sector": np.full(10, 0.5),
            "roe_pct": np.full(10, 18.0),
            "roa_pct": np.full(10, 9.0),
            "ttm_profit": np.full(10, 100e9),
            "q_profit": np.full(10, -258e9),
            "is_profitable": np.ones(10),
            "rev_yoy_pct": np.full(10, 10.0),
            "profit_yoy_pct": np.full(10, -150.0),
            "profit_qoq_pct": np.full(10, -120.0),
            "profit_accel_pct": np.full(10, -50.0),
            "mkt_pct_above_ma20": np.full(10, 62.0),
            "mkt_pct_above_ma50": np.full(10, 55.0),
            "mkt_pct_rsi_lt30": np.full(10, 22.0),
            "vnindex_dist_ma20_pct": np.full(10, 2.0),
            "vnindex_dist_ma50_pct": np.full(10, 3.0),
            "vnindex_dist_ma200_pct": np.full(10, 4.0),
            "vnindex_drawdown_60d_pct": np.full(10, -2.0),
            "vnindex_ret_5d": np.full(10, 1.5),
            "vnindex_ret_1d": np.full(10, 0.5),
            "erp_pct": np.full(10, 4.0),
            "sp500_ret_20d_pct": np.full(10, 2.0),
        }
        df_trap = pd.DataFrame(base)
        # First 5 bars mimic bottom-turn oversold candidate (with q_profit < 0)
        df_trap.loc[:4, "drawdown_60d_pct"] = -20.0
        df_trap.loc[:4, "drawdown_252d_pct"] = -24.0
        df_trap.loc[:4, "rsi_14"] = 33.0
        df_trap.loc[:4, "mfi_14"] = 28.0
        df_trap.loc[:4, "bb_pct_b"] = 0.15
        df_trap.loc[:4, "dist_ma50_pct"] = -10.0
        df_trap.loc[:4, "hammer_flag"] = 1.0
        df_trap.loc[:4, "rsi_bull_div_flag"] = 1.0
        df_trap.loc[:4, "mkt_pct_above_ma50"] = 35.0
        df_trap.loc[:4, "mkt_pct_above_ma20"] = 45.0

        bundle = {
            "feature_cols": ["rsi_14", "drawdown_60d_pct"],
            "feature_cols_uptrend": ["rsi_14", "dist_ma20_pct"],
            "model_bottom": _ConstantProbModel(0.95),
            "model_uptrend": _ConstantProbModel(0.95),
            "bottom_base_rate": 0.25,
            "uptrend_base_rate": 0.35,
            "bottom_prob_mean": 0.35,
            "bottom_prob_std": 0.10,
            "uptrend_prob_mean": 0.35,
            "uptrend_prob_std": 0.10,
        }
        scored_trap = score_dataframe(df_trap, bundle=bundle)
        self.assertFalse(
            scored_trap["action_signal"].isin(["BOTTOM_STRONG", "UPTREND_STRONG", "STRONG_BOTTOM_ZONE", "STRONG_UPTREND_BUY"]).any(),
            f"Value trap with q_profit < 0 received STRONG signal: {scored_trap['action_signal'].tolist()}",
        )

        # Healthy comparison (positive latest quarter profit & YoY growth) should score higher on fund pillars
        df_healthy = df_trap.copy()
        df_healthy["q_profit"] = 250e9
        df_healthy["profit_yoy_pct"] = 25.0
        df_healthy["profit_qoq_pct"] = 12.0
        scored_healthy = score_dataframe(df_healthy, bundle=bundle)
        self.assertGreater(float(scored_healthy.loc[0, "bottom_fund"]), float(scored_trap.loc[0, "bottom_fund"]))
        self.assertGreater(float(scored_healthy.loc[9, "uptrend_fund"]), float(scored_trap.loc[9, "uptrend_fund"]))

    def test_k_six_tier_evaluation_and_legacy_alias_compat(self) -> None:
        """Audit engine must evaluate all 6 signal tiers across IS/OOS and map legacy aliases cleanly."""
        tier_frames = [
            _make_synthetic_panel("U_STR", "Technology", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="UPTREND_STRONG", score=92.0),
            _make_synthetic_panel("U_MED", "Technology", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="UPTREND_MEDIUM", score=74.0),
            _make_synthetic_panel("U_WEAK", "Technology", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="UPTREND_WEAK", score=60.0),
            _make_synthetic_panel("B_STR", "Banks", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="BOTTOM_STRONG", score=90.0),
            _make_synthetic_panel("B_MED", "Banks", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="BOTTOM_MEDIUM", score=72.0),
            _make_synthetic_panel("B_WEAK", "Banks", n_bars=10, start_date="2025-01-02", signal_bar=1, signal_type="BOTTOM_WEAK", score=58.0),
            # In-sample 2023 UPTREND_STRONG & legacy alias STRONG_BOTTOM_ZONE
            _make_synthetic_panel("IS_U", "Retail", n_bars=10, start_date="2023-06-01", signal_bar=1, signal_type="UPTREND_STRONG", score=88.0),
            _make_synthetic_panel("LEG_B", "Retail", n_bars=10, start_date="2025-02-03", signal_bar=1, signal_type="STRONG_BOTTOM_ZONE", score=89.0),
        ]
        # Give STRONG tiers winning exits, WEAK tiers losing exits to test monotonicity check
        for idx_win in (0, 3, 6, 7):
            tier_frames[idx_win].loc[5, ["open", "high", "low", "close"]] = [109.0, 115.0, 108.0, 114.0]
            tier_frames[idx_win].loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [109.0, 115.0, 108.0, 114.0]
        for idx_loss in (2, 5):
            tier_frames[idx_loss].loc[5, ["open", "high", "low", "close"]] = [98.0, 99.0, 91.0, 92.0]
            tier_frames[idx_loss].loc[5, ["open_raw", "high_raw", "low_raw", "close_raw"]] = [98.0, 99.0, 91.0, 92.0]

        panel = pd.concat(tier_frames, ignore_index=True)
        cfg = AuditConfig(start_date="2025-01-01", end_date="2025-12-31", min_hold_bars=3)
        summary = run_independent_audit(panel=panel, config=cfg, save=False, compare_baseline=False)

        sa = summary["signal_audit"]
        expected_six = ("UPTREND_STRONG", "UPTREND_MEDIUM", "UPTREND_WEAK", "BOTTOM_STRONG", "BOTTOM_MEDIUM", "BOTTOM_WEAK")
        self.assertEqual(tuple(sa.keys()), expected_six)
        self.assertEqual(sa["BOTTOM_STRONG"]["executed_trades"], 2)  # B_STR + legacy STRONG_BOTTOM_ZONE

        te = summary["tier_evaluation"]
        self.assertEqual([r["tier"] for r in te["oos"]["UPTREND"]], ["STRONG", "MEDIUM", "WEAK"])
        self.assertEqual([r["tier"] for r in te["oos"]["BOTTOM"]], ["STRONG", "MEDIUM", "WEAK"])
        self.assertEqual(te["in_sample"]["UPTREND"][0]["executed_trades"], 1)
        self.assertTrue(te["monotonicity_check"]["oos_uptrend_strong_gt_weak_pf"])
        self.assertTrue(te["monotonicity_check"]["oos_bottom_strong_gt_weak_pf"])


if __name__ == "__main__":
    unittest.main()
