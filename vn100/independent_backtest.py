"""Independent, realistic HOSE T+2.5 backtesting and audit engine.

Treats signals from `vn100.scoring_model.score_dataframe` as a black box with
zero shared simulation code with `scoring_model._simulate_strategy`.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from vn100 import scoring_model
from vn100.config import ALERTS_DB_PATH, DATA_DIR, OUTPUTS_DIR, SECTOR_VI_MAP

SIGNAL_TYPES: tuple[str, ...] = (
    "UPTREND_STRONG",
    "UPTREND_MEDIUM",
    "UPTREND_WEAK",
    "BOTTOM_STRONG",
    "BOTTOM_MEDIUM",
    "BOTTOM_WEAK",
)
HIGH_CONVICTION_SIGNALS: tuple[str, ...] = (
    "UPTREND_STRONG",
    "BOTTOM_STRONG",
)
LEGACY_SIGNAL_MAP: dict[str, str] = {
    "STRONG_UPTREND_BUY": "UPTREND_STRONG",
    "EARLY_UPTREND": "UPTREND_MEDIUM",
    "STRONG_BOTTOM_ZONE": "BOTTOM_STRONG",
    "WATCH_BOTTOM_ZONE": "BOTTOM_MEDIUM",
}
TIER_GROUPS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "UPTREND": (
        ("STRONG", "Mạnh", "UPTREND_STRONG"),
        ("MEDIUM", "Trung bình", "UPTREND_MEDIUM"),
        ("WEAK", "Yếu", "UPTREND_WEAK"),
    ),
    "BOTTOM": (
        ("STRONG", "Mạnh", "BOTTOM_STRONG"),
        ("MEDIUM", "Trung bình", "BOTTOM_MEDIUM"),
        ("WEAK", "Yếu", "BOTTOM_WEAK"),
    ),
}
VALID_EXEC_MODES = ("next_open", "same_close_realistic", "same_close_naive")
VALID_EXIT_MODES = ("trade_plan_trailing", "fixed_legacy")

REGIME_WINDOWS: tuple[tuple[str, str, str, bool], ...] = (
    ("2022", "2022-01-01", "2022-12-31", False),
    ("2023", "2023-01-01", "2023-12-31", False),
    ("2024", "2024-01-01", "2024-12-31", False),
    ("2025_2026_OOS", "2025-01-01", "2026-10-15", True),
)


@dataclass
class AuditConfig:
    """Configuration for independent HOSE T+2.5 backtest and portfolio audit."""

    start_date: str = "2025-01-01"
    end_date: str = "2026-10-15"
    exec_mode: str = "next_open"
    exit_mode: str = "trade_plan_trailing"
    initial_capital: float = 500_000_000.0
    max_positions: int = 6
    max_per_sector: int = 2
    max_core_positions: int = 5
    max_sw_positions: int = 1
    sw_alloc_scale: float = 0.80
    buy_fee_pct: float = 0.15
    sell_fee_tax_pct: float = 0.25
    slippage_pct_per_side: float = 0.075
    min_adtv_20d_bn: float = 3.0
    min_hold_bars: int = 3
    max_hold_bars: int = 35
    respect_buy_zone: bool = True

    def __post_init__(self) -> None:
        if self.exec_mode not in VALID_EXEC_MODES:
            raise ValueError(f"Unsupported exec_mode={self.exec_mode!r}; expected one of {VALID_EXEC_MODES}")
        if self.exit_mode not in VALID_EXIT_MODES:
            raise ValueError(f"Unsupported exit_mode={self.exit_mode!r}; expected one of {VALID_EXIT_MODES}")

    @property
    def is_naive(self) -> bool:
        return self.exec_mode == "same_close_naive"

    @property
    def buy_cost_rate(self) -> float:
        if self.is_naive:
            return 0.0015
        return (self.buy_fee_pct + self.slippage_pct_per_side) / 100.0

    @property
    def sell_cost_rate(self) -> float:
        if self.is_naive:
            return 0.0015
        return (self.sell_fee_tax_pct + self.slippage_pct_per_side) / 100.0

    @property
    def round_trip_cost_pct(self) -> float:
        if self.is_naive:
            return 0.30
        return self.buy_fee_pct + self.sell_fee_tax_pct + 2.0 * self.slippage_pct_per_side


@dataclass
class _SymbolSeries:
    """Compact per-symbol numpy arrays for fast causal bar-by-bar simulation."""

    symbol: str
    sector: str
    dates: np.ndarray
    date_strs: list[str]
    date_to_idx: dict[pd.Timestamp, int]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    atr: np.ndarray
    adtv_20d: np.ndarray
    ceil_locked: np.ndarray
    floor_locked: np.ndarray
    plan_stop: np.ndarray
    plan_target: np.ndarray
    plan_trail_trigger: np.ndarray
    plan_buy_zone_high: np.ndarray
    action_signal: np.ndarray
    uptrend_score: np.ndarray
    bottom_score: np.ndarray
    has_waveride: bool = False
    sma_20: np.ndarray | None = None
    sma_50: np.ndarray | None = None
    tp_tier: np.ndarray | None = None
    wave_eligible_sig: np.ndarray | None = None
    v10_arrays: dict[str, np.ndarray] | None = None


def _safe_round(val: float | int | None, digits: int = 3) -> float | None:
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return round(float(val), digits)


def _compute_net_return_pct(entry_px: float, exit_px: float, config: AuditConfig) -> tuple[float, float]:
    """Return (gross_ret_pct, net_ret_pct) respecting buy/sell transaction costs."""
    if entry_px <= 0:
        return 0.0, 0.0
    gross = (exit_px / entry_px - 1.0) * 100.0
    if config.is_naive:
        net = gross - config.round_trip_cost_pct
    else:
        net = ((exit_px * (1.0 - config.sell_cost_rate)) / (entry_px * (1.0 + config.buy_cost_rate)) - 1.0) * 100.0
    return float(gross), float(net)


def _attach_adjusted_trade_plan(df: pd.DataFrame) -> pd.DataFrame:
    """Attach adjusted-basis trade plan columns without mutating caller dataframe."""
    out = df.copy()
    if hasattr(scoring_model, "compute_trade_plan"):
        out = scoring_model.compute_trade_plan(out)

    close = out["close"].astype(float)
    close_raw = out["close_raw"].astype(float) if "close_raw" in out.columns else close
    adj_factor = np.where((close_raw > 0.0) & (close > 0.0), close / close_raw, 1.0)

    if {"stop_loss", "target_1", "buy_zone_high"}.issubset(out.columns):
        stop_adj = out["stop_loss"].astype(float) * adj_factor
        target_adj = out["target_1"].astype(float) * adj_factor
        buy_zone_high_adj = out["buy_zone_high"].astype(float) * adj_factor
        if "trail_trigger" in out.columns:
            trail_trigger_adj = out["trail_trigger"].astype(float) * adj_factor
        else:
            trail_trigger_adj = close + 1.2 * np.maximum(close * 0.03, close - stop_adj)
    else:
        atr = out["atr_14"].astype(float).fillna(close * 0.025) if "atr_14" in out.columns else close * 0.025
        low20 = out["low_20d_prev"].astype(float).fillna(close * 0.94) if "low_20d_prev" in out.columns else close * 0.94
        stop_adj = np.minimum(
            np.maximum(close * 0.925, np.minimum(low20 * 0.99, close - 2.0 * atr)),
            close * 0.96,
        )
        risk = np.maximum(close * 0.03, close - stop_adj)
        target_adj = close + 2.0 * risk
        trail_trigger_adj = close + 1.2 * risk
        buy_zone_high_adj = close * 1.015

    out["_plan_stop_adj"] = stop_adj
    out["_plan_target_adj"] = target_adj
    out["_plan_trail_trigger_adj"] = trail_trigger_adj
    out["_plan_buy_zone_high_adj"] = buy_zone_high_adj
    return out


def prepare_scored_panel(
    panel: pd.DataFrame | None = None,
    bundle: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Load, score via black-box `score_dataframe`, and compute locks/ADTV/trade-plan columns."""
    if panel is None:
        panel_path = DATA_DIR / "feature_panel_2020_2026.parquet"
        df = pd.read_parquet(panel_path)
    else:
        df = panel.copy()

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)

    pre_scored = {"action_signal", "uptrend_score", "bottom_score"}.issubset(df.columns)
    if bundle is not None or not pre_scored:
        df = scoring_model.score_dataframe(df, bundle=bundle)
    if "action_signal" in df.columns:
        df["action_signal"] = df["action_signal"].astype(str).replace(LEGACY_SIGNAL_MAP)

    df = _attach_adjusted_trade_plan(df)

    close = df["close"].astype(float)
    close_raw = df["close_raw"].astype(float) if "close_raw" in df.columns else close
    scale_to_raw = np.where((close > 0.0) & (close_raw > 0.0), close_raw / close, 1.0)

    open_raw = (
        df["open_raw"].astype(float).fillna(df["open"].astype(float) * scale_to_raw)
        if "open_raw" in df.columns
        else df["open"].astype(float) * scale_to_raw
    )
    high_raw = (
        df["high_raw"].astype(float).fillna(df["high"].astype(float) * scale_to_raw)
        if "high_raw" in df.columns
        else df["high"].astype(float) * scale_to_raw
    )
    low_raw = (
        df["low_raw"].astype(float).fillna(df["low"].astype(float) * scale_to_raw)
        if "low_raw" in df.columns
        else df["low"].astype(float) * scale_to_raw
    )

    ceil_px = df["ceiling_price"].astype(float).fillna(0.0) if "ceiling_price" in df.columns else pd.Series(0.0, index=df.index)
    flr_px = df["floor_price"].astype(float).fillna(0.0) if "floor_price" in df.columns else pd.Series(0.0, index=df.index)

    if "ret_1d" in df.columns:
        ret_1d = df["ret_1d"].astype(float).fillna(0.0)
    else:
        ret_1d = df.groupby("symbol")["close"].pct_change().fillna(0.0) * 100.0

    flat_bar = (df["high"].astype(float) - df["low"].astype(float)).abs() <= (1e-6 * np.maximum(1.0, close.abs()))

    df["_ceil_locked"] = np.where(
        ceil_px > 0.0,
        (open_raw >= ceil_px * 0.998) & (low_raw >= ceil_px * 0.998),
        (ret_1d >= 6.6) & flat_bar,
    )
    df["_floor_locked"] = np.where(
        flr_px > 0.0,
        (open_raw <= flr_px * 1.002) & (high_raw <= flr_px * 1.002),
        (ret_1d <= -6.6) & flat_bar,
    )

    vol = df["volume"].astype(float).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    df["_turnover_bn"] = (close_raw * vol) / 1e9
    df["_adtv_20d_bn"] = (
        df.groupby("symbol", sort=False)["_turnover_bn"]
        .transform(lambda s: s.rolling(20, min_periods=1).mean())
    )
    if "sector" not in df.columns:
        df["sector"] = "Unknown"
    else:
        df["sector"] = df["sector"].fillna("Unknown").astype(str)

    if "atr_14" not in df.columns:
        df["atr_14"] = close * 0.025
    else:
        df["atr_14"] = df["atr_14"].astype(float).fillna(close * 0.025)

    return df


def _build_symbol_cache(scored: pd.DataFrame) -> dict[str, _SymbolSeries]:
    has_wr_cols = {"sma_20", "sma_50", "ml_multibagger_prob"}.issubset(scored.columns)
    cache: dict[str, _SymbolSeries] = {}
    for sym, g in scored.groupby("symbol", sort=False):
        dates_idx = pd.to_datetime(g["date"]).reset_index(drop=True)
        date_strs = [d.strftime("%Y-%m-%d") for d in dates_idx]
        date_to_idx = {d: idx for idx, d in enumerate(dates_idx)}
        sector = str(g["sector"].iloc[0]) if len(g) > 0 else "Unknown"
        if has_wr_cols:
            sig_s = g["action_signal"].astype(str)
            mb_p = scoring_model._col(g, "ml_multibagger_prob", 0.0)
            dma20_g = scoring_model._col(g, "dist_ma20_pct", 0.0)
            pb_g = scoring_model._col(g, "pb_pit", 3.0)
            vt5_g = scoring_model._col(g, "vol_thrust_5d", 0.0)
            sec_g = g["is_secular_up"].astype(bool) if "is_secular_up" in g.columns else pd.Series(False, index=g.index)
            s2_g = g["is_stage2_up"].astype(bool) if "is_stage2_up" in g.columns else pd.Series(False, index=g.index)
            is_convex_up_g = (
                (sig_s == "UPTREND_STRONG")
                & (
                    sec_g
                    | s2_g
                    | (mb_p >= 0.22)
                    | (dma20_g > 5.0)
                    | ((pb_g <= 1.50) & (vt5_g >= 1.8))
                )
            )
            is_convex_bot_g = (sig_s == "BOTTOM_STRONG") & ((mb_p >= 0.22) | (pb_g <= 1.50))
            wave_sig = (is_convex_up_g | is_convex_bot_g).to_numpy(dtype=bool)
            sma20_arr = g["sma_20"].astype(float).fillna(0.0).to_numpy(dtype=np.float64)
            sma50_arr = g["sma_50"].astype(float).fillna(0.0).to_numpy(dtype=np.float64)
            tp_arr = (
                g["take_profit_tier"].astype(str).to_numpy()
                if "take_profit_tier" in g.columns
                else np.full(len(g), "NONE", dtype=object)
            )
        else:
            wave_sig = None
            sma20_arr = None
            sma50_arr = None
            tp_arr = None
            v10_arrs = None

        if has_wr_cols:
            def _v10_arr(col: str, default: float = 0.0) -> np.ndarray:
                if col in g.columns:
                    return pd.to_numeric(g[col], errors="coerce").fillna(default).to_numpy(dtype=np.float64)
                return np.full(len(g), default, dtype=np.float64)

            o_g = g["open"].to_numpy(dtype=np.float64)
            h_g = g["high"].to_numpy(dtype=np.float64)
            l_g = g["low"].to_numpy(dtype=np.float64)
            c_g = g["close"].to_numpy(dtype=np.float64)
            rng_g = np.where((h_g - l_g) > 1e-12, h_g - l_g, np.nan)
            uwick_g = np.clip(np.nan_to_num((h_g - np.maximum(o_g, c_g)) / rng_g, nan=0.0), 0.0, 1.0)
            is_add_sw_g = (
                g["is_added_sw"].astype(bool).to_numpy(dtype=bool)
                if "is_added_sw" in g.columns
                else np.zeros(len(g), dtype=bool)
            )
            v10_arrs = {
                "ema10": _v10_arr("ema_10", 0.0),
                "sma20": sma20_arr,
                "sma50": sma50_arr,
                "ma20_sl": _v10_arr("ma20_slope_5d", 0.0),
                "ma50_sl20": _v10_arr("ma50_slope_20d", 0.0),
                "atr_p": _v10_arr("atr_14_pct", 2.5),
                "ret1": _v10_arr("ret_1d", 0.0),
                "pdi": _v10_arr("plus_di_14", 20.0),
                "mdi": _v10_arr("minus_di_14", 20.0),
                "rsi": _v10_arr("rsi_14", 50.0),
                "cmf": _v10_arr("cmf_20", 0.0),
                "obv10": _v10_arr("obv_slope_10d", 0.0),
                "vr": _v10_arr("vol_ratio_20d", 1.0),
                "ddays": _v10_arr("dist_days_20d", 0.0),
                "dma20": _v10_arr("dist_ma20_pct", 0.0),
                "dma50": _v10_arr("dist_ma50_pct", 0.0),
                "run60": _v10_arr("runup_60d_pct", 0.0),
                "low20": _v10_arr("low_20d_prev", 0.0),
                "rs20": _v10_arr("rs_20d_vs_vnindex", 0.0),
                "uwick": uwick_g,
                "flr_hit": _v10_arr("floor_hit_flag", 0.0),
                "is_added_sw": is_add_sw_g,
            }

        cache[str(sym)] = _SymbolSeries(
            symbol=str(sym),
            sector=sector,
            dates=dates_idx.to_numpy(),
            date_strs=date_strs,
            date_to_idx=date_to_idx,
            open=g["open"].to_numpy(dtype=np.float64),
            high=g["high"].to_numpy(dtype=np.float64),
            low=g["low"].to_numpy(dtype=np.float64),
            close=g["close"].to_numpy(dtype=np.float64),
            atr=g["atr_14"].to_numpy(dtype=np.float64),
            adtv_20d=g["_adtv_20d_bn"].to_numpy(dtype=np.float64),
            ceil_locked=g["_ceil_locked"].to_numpy(dtype=bool),
            floor_locked=g["_floor_locked"].to_numpy(dtype=bool),
            plan_stop=g["_plan_stop_adj"].to_numpy(dtype=np.float64),
            plan_target=g["_plan_target_adj"].to_numpy(dtype=np.float64),
            plan_trail_trigger=g["_plan_trail_trigger_adj"].to_numpy(dtype=np.float64),
            plan_buy_zone_high=g["_plan_buy_zone_high_adj"].to_numpy(dtype=np.float64),
            action_signal=g["action_signal"].to_numpy(),
            uptrend_score=g["uptrend_score"].to_numpy(dtype=np.float64),
            bottom_score=g["bottom_score"].to_numpy(dtype=np.float64),
            has_waveride=has_wr_cols,
            sma_20=sma20_arr,
            sma_50=sma50_arr,
            tp_tier=tp_arr,
            wave_eligible_sig=wave_sig,
            v10_arrays=v10_arrs,
        )
    return cache


def _check_entry(
    sd: _SymbolSeries,
    sig_idx: int,
    config: AuditConfig,
) -> tuple[bool, str | None, int, float]:
    """Validate entry eligibility at signal bar `sig_idx`.

    Returns (allowed, skip_reason, entry_idx, entry_price).
    """
    n = len(sd.close)
    entry_idx = sig_idx + 1 if config.exec_mode == "next_open" else sig_idx
    if entry_idx >= n or entry_idx + config.min_hold_bars >= n:
        return False, "SKIPPED_END_OF_DATA", entry_idx, 0.0

    entry_px = float(sd.open[entry_idx] if config.exec_mode == "next_open" else sd.close[entry_idx])
    if entry_px <= 0.0 or math.isnan(entry_px):
        return False, "SKIPPED_INVALID_PRICE", entry_idx, 0.0

    if not config.is_naive:
        if float(sd.adtv_20d[sig_idx]) < config.min_adtv_20d_bn:
            return False, "SKIPPED_ILLIQUID", entry_idx, entry_px
        if bool(sd.ceil_locked[entry_idx]):
            return False, "SKIPPED_CEILING_LOCK", entry_idx, entry_px
        if config.exec_mode == "next_open" and config.respect_buy_zone:
            buy_zone_hi = float(sd.plan_buy_zone_high[sig_idx])
            if entry_px > buy_zone_hi * 1.01:
                return False, "SKIPPED_GAP_ABOVE_BUY_ZONE", entry_idx, entry_px

    return True, None, entry_idx, entry_px


def _initial_trade_bounds(
    sd: _SymbolSeries,
    sig_idx: int,
    entry_px: float,
    config: AuditConfig,
) -> tuple[float, float, float]:
    """Return (initial_stop, target_px, trail_trigger) in adjusted price basis."""
    if config.exit_mode == "fixed_legacy":
        return entry_px * 0.925, entry_px * 1.20, float("inf")
    stop_init = float(sd.plan_stop[sig_idx])
    target_px = float(sd.plan_target[sig_idx])
    trail_trigger = float(sd.plan_trail_trigger[sig_idx])
    return stop_init, target_px, trail_trigger


def _update_waveride_state(
    sd: _SymbolSeries,
    idx: int,
    sig_type: str,
    entry_px: float,
    high_j: float,
    close_j: float,
    highest_close: float,
    active_stop: float,
    target_px: float,
    trail_trigger: float,
    wave_active: bool,
) -> tuple[float, float, bool]:
    """Causal end-of-bar Wave-Ride state transition & structure-aware trailing stop update."""
    sma50_j = float(sd.sma_50[idx]) if sd.sma_50 is not None else 0.0
    sma20_j = float(sd.sma_20[idx]) if sd.sma_20 is not None else 0.0
    atr_j = float(sd.atr[idx])

    if not wave_active:
        if sig_type == "UPTREND_STRONG" and sma50_j > 0.0:
            wave_active = True
            target_px = float("inf")
        elif sig_type == "BOTTOM_STRONG" and sma50_j > 0.0 and close_j > sma50_j * 1.01 and close_j > sma20_j and close_j >= entry_px * 1.09:
            wave_active = True
            target_px = float("inf")

    if not wave_active:
        if high_j >= trail_trigger:
            active_stop = max(active_stop, entry_px * 1.006, highest_close - 2.2 * atr_j)
        return active_stop, target_px, wave_active

    if high_j >= trail_trigger or highest_close >= entry_px * 1.08:
        be_stop = entry_px * 1.008
        struct_ma50 = sma50_j * 0.975 if sma50_j > 0.0 else 0.0
        catastrophic_trail = highest_close * 0.78
        dist_ma50_pct = (close_j / sma50_j - 1.0) * 100.0 if sma50_j > 0.0 else 0.0
        tp_j = str(sd.tp_tier[idx]) if sd.tp_tier is not None else "NONE"
        if dist_ma50_pct >= 65.0 or tp_j == "MEDIUM":
            climax_stop = max(sma20_j * 0.965, highest_close - 3.2 * atr_j)
        else:
            climax_stop = 0.0

        if sma50_j > 0.0 and close_j < sma50_j * 0.985:
            broken_stop = highest_close - 2.6 * atr_j
        else:
            broken_stop = 0.0

        active_stop = max(active_stop, be_stop, struct_ma50, catastrophic_trail, climax_stop, broken_stop)
    return active_stop, target_px, wave_active


def _simulate_trade_path_legacy(
    sd: _SymbolSeries,
    sig_idx: int,
    entry_idx: int,
    entry_px: float,
    config: AuditConfig,
) -> dict[str, Any]:
    """Simulate a single entered trade under HOSE T+2.5, floor lockouts, and trailing rules."""
    n = len(sd.close)
    stop_init, target_px, trail_trigger = _initial_trade_bounds(sd, sig_idx, entry_px, config)
    active_stop = stop_init
    highest_close = float(sd.close[entry_idx])

    # Track adverse/favorable excursion from entry
    if config.exec_mode == "next_open":
        min_low = float(sd.low[entry_idx])
        max_high = float(sd.high[entry_idx])
    else:
        min_low = entry_px
        max_high = entry_px

    # Update trailing state on intermediate T+0..T+2 bars (k = e+1 .. e+min_hold_bars-1)
    earliest_exit = entry_idx + config.min_hold_bars
    for k in range(entry_idx + 1, min(earliest_exit, n)):
        min_low = min(min_low, float(sd.low[k]))
        max_high = max(max_high, float(sd.high[k]))
        highest_close = max(highest_close, float(sd.close[k]))
        if config.exit_mode == "trade_plan_trailing" and not config.is_naive:
            if float(sd.high[k]) >= trail_trigger:
                active_stop = max(
                    active_stop,
                    entry_px * 1.006,
                    highest_close - 2.2 * float(sd.atr[k]),
                )

    max_exit_limit = min(n - 1, entry_idx + config.max_hold_bars)
    floor_lock_days = 0
    exit_idx = max_exit_limit
    exit_px = float(sd.close[max_exit_limit])
    exit_reason = "TIME_STOP"
    pending_time_exit = False

    j = earliest_exit
    while j <= n - 1:
        is_floor = False if config.is_naive else bool(sd.floor_locked[j])
        if is_floor:
            floor_lock_days += 1
            min_low = min(min_low, float(sd.low[j]))
            max_high = max(max_high, float(sd.high[j]))
            highest_close = max(highest_close, float(sd.close[j]))
            if j >= max_exit_limit:
                pending_time_exit = True
            if j == n - 1:
                exit_idx = j
                exit_px = float(sd.close[j])
                exit_reason = "END_OF_DATA_FLOOR_LOCKED"
                break
            j += 1
            continue

        open_j = float(sd.open[j])
        high_j = float(sd.high[j])
        low_j = float(sd.low[j])
        close_j = float(sd.close[j])
        trailed = active_stop > stop_init * 1.0001

        if config.is_naive:
            min_low = min(min_low, low_j)
            max_high = max(max_high, high_j)
            if low_j <= active_stop:
                exit_idx = j
                exit_px = active_stop
                exit_reason = "STOP_LOSS"
                break
            if high_j >= target_px:
                exit_idx = j
                exit_px = target_px
                exit_reason = "TAKE_PROFIT"
                break
            if j >= max_exit_limit:
                exit_idx = j
                exit_px = close_j
                exit_reason = "TIME_STOP" if j == entry_idx + config.max_hold_bars else "END_OF_DATA"
                break
            j += 1
            continue

        # Realistic open-gap check (stop-loss adverse first, then take-profit)
        if open_j <= active_stop:
            min_low = min(min_low, open_j)
            max_high = max(max_high, open_j)
            exit_idx = j
            exit_px = open_j
            exit_reason = "STOP_LOSS_GAP" if j == earliest_exit else ("TRAILING_STOP" if trailed else "STOP_LOSS")
            break
        if open_j >= target_px:
            min_low = min(min_low, open_j)
            max_high = max(max_high, open_j)
            exit_idx = j
            exit_px = open_j
            exit_reason = "TAKE_PROFIT"
            break
        if pending_time_exit:
            min_low = min(min_low, open_j)
            max_high = max(max_high, open_j)
            exit_idx = j
            exit_px = open_j
            exit_reason = "TIME_STOP"
            break

        # Realistic intraday candle (adverse-first)
        min_low = min(min_low, low_j)
        max_high = max(max_high, high_j)
        if low_j <= active_stop:
            exit_idx = j
            exit_px = active_stop
            exit_reason = "TRAILING_STOP" if trailed else "STOP_LOSS"
            break
        if high_j >= target_px:
            exit_idx = j
            exit_px = target_px
            exit_reason = "TAKE_PROFIT"
            break

        if j >= max_exit_limit:
            exit_idx = j
            exit_px = close_j
            exit_reason = "TIME_STOP" if j == entry_idx + config.max_hold_bars else "END_OF_DATA"
            break

        # End-of-bar trailing update for bar j + 1
        highest_close = max(highest_close, close_j)
        if config.exit_mode == "trade_plan_trailing" and high_j >= trail_trigger:
            active_stop = max(
                active_stop,
                entry_px * 1.006,
                highest_close - 2.2 * float(sd.atr[j]),
            )
        j += 1

    gross_ret_pct, net_ret_pct = _compute_net_return_pct(entry_px, exit_px, config)
    mae_pct = (min_low / entry_px - 1.0) * 100.0
    mfe_pct = (max_high / entry_px - 1.0) * 100.0
    sig_name = str(sd.action_signal[sig_idx])
    sig_score = float(sd.uptrend_score[sig_idx] if "UPTREND" in sig_name else sd.bottom_score[sig_idx])

    return {
        "symbol": sd.symbol,
        "sector": sd.sector,
        "signal_score": round(sig_score, 2),
        "signal_date": sd.date_strs[sig_idx],
        "entry_date": sd.date_strs[entry_idx],
        "exit_date": sd.date_strs[exit_idx],
        "entry_idx": entry_idx,
        "exit_idx": exit_idx,
        "entry_price": round(entry_px, 4),
        "exit_price": round(exit_px, 4),
        "stop_loss_init": round(stop_init, 4),
        "stop_loss_final": round(active_stop, 4),
        "target_price": round(target_px, 4),
        "gross_ret_pct": round(gross_ret_pct, 4),
        "net_ret_pct": round(net_ret_pct, 4),
        "mae_pct": round(mae_pct, 4),
        "mfe_pct": round(mfe_pct, 4),
        "hold_bars": int(exit_idx - entry_idx),
        "floor_lock_days": int(floor_lock_days),
        "exit_reason": exit_reason,
    }


def _v10_init_stop(sd: _SymbolSeries, sig_idx: int, entry_px: float, sig_type: str) -> tuple[float, bool]:
    """Compute V10 ATR-bounded hard stop [5.8%..7.5%] (capped at 6.8% for BOTTOM & SW)."""
    sa = sd.v10_arrays
    assert sa is not None
    is_bot = "BOTTOM" in sig_type
    is_add_sw = bool(sa["is_added_sw"][sig_idx])
    atr_p = float(sa["atr_p"][sig_idx])
    msl = 6.8 if (is_bot or is_add_sw) else 7.5
    sl_dist = min(msl, max(5.8, 2.2 * atr_p))
    return entry_px * (1.0 - sl_dist / 100.0), is_add_sw


def _v10_arm_stop(pos: dict[str, Any], cand: float, close_j: float, is_lock: bool) -> None:
    if cand > pos["active_stop"] and close_j >= cand * 1.006:
        pos["active_stop"] = cand
        if is_lock:
            pos["stop_is_profit_lock"] = True


def _v10_eod_check(pos: dict[str, Any], sd: _SymbolSeries, idx: int) -> str | None:
    """Evaluate causal V10 end-of-bar SL/TP signal transitions for next-open execution."""
    sa = sd.v10_arrays
    assert sa is not None
    held = idx - pos["entry_idx"]
    ep = pos["entry_px"]
    c, h = float(sd.close[idx]), float(sd.high[idx])
    is_bot = "BOTTOM" in pos["signal_type"]
    ema10, sma20, sma50 = float(sa["ema10"][idx]), float(sa["sma20"][idx]), float(sa["sma50"][idx])
    ma20_sl, ma50_sl20 = float(sa["ma20_sl"][idx]), float(sa["ma50_sl20"][idx])
    ret1, vr = float(sa["ret1"][idx]), float(sa["vr"][idx])
    pdi, mdi = float(sa["pdi"][idx]), float(sa["mdi"][idx])
    rsi = float(sa["rsi"][idx])
    rsi_p = float(sa["rsi"][idx - 1]) if idx > 0 else rsi
    cmf, obv = float(sa["cmf"][idx]), float(sa["obv10"][idx])
    ddays = float(sa["ddays"][idx])
    dma20, dma50, run60 = float(sa["dma20"][idx]), float(sa["dma50"][idx]), float(sa["run60"][idx])
    rs20 = float(sa["rs20"][idx])
    uwick = float(sa["uwick"][idx])
    flr = float(sa["flr_hit"][idx]) > 0.5
    prev_l = float(sd.low[idx - 1]) if idx > 0 else float(sd.low[idx])
    gain = (c / ep - 1.0) * 100.0
    mfe_h = (pos["sellable_high"] / ep - 1.0) * 100.0 if pos["sellable_high"] > 0 else gain
    mfe_c = (pos["highest_close"] / ep - 1.0) * 100.0

    is_super_trend = (
        (sma20 > 0.0) and (sma50 > 0.0)
        and (c > sma20) and (sma20 > sma50)
        and (ma20_sl > 0.10) and (ma50_sl20 > 0.0)
        and ((cmf >= -0.03) or (rs20 >= 2.5))
    )

    if not pos["wave_active"]:
        if (not is_bot) and mfe_c >= 12.0 and sma50 > 0.0:
            pos["wave_active"] = True
        elif is_bot and mfe_c >= 12.0 and sma50 > 0.0 and c > sma50:
            pos["wave_active"] = True

    if held < 2:
        return None

    # 1. Early failure SL before wave confirms
    if (not pos["wave_active"]) and (not pos["stop_is_profit_lock"]):
        soft_pct = 5.2 if pos["is_added_sw"] else 6.0
        if c <= ep * (1.0 - soft_pct / 100.0):
            return "SL_CLOSE_PCT"
        if is_bot:
            atr_sig = float(sd.atr[pos["sig_idx"]])
            ref_low = min(float(sd.low[pos["sig_idx"]]), float(sd.low[pos["entry_idx"]])) - 0.45 * atr_sig
            low20_ref = float(sa["low20"][pos["sig_idx"]]) * 0.995
            if flr or c < ref_low or (low20_ref > 0.0 and c < low20_ref):
                return "SL_SIG_B_STRUCT"
        else:
            if pos["is_added_sw"] and gain <= -2.2 and ema10 > 0.0:
                if c < ema10 * 0.985 and ((cmf < 0.0) or (ret1 <= -1.5)):
                    return "SL_SIG_SW_FAIL"
            if gain <= -3.0 and sma20 > 0.0 and c < sma20 * 0.990:
                if (cmf < 0.0) or (obv < 0.0) or (mdi > pdi) or (ret1 <= -2.0):
                    return "SL_SIG_SUPPORT_BREAK"

    # 2. Tactical swing peak exit (UPTREND super-trend protected!)
    if (not pos["wave_active"]) and held >= 3 and mfe_h >= 5.5 and gain >= 2.0:
        if is_bot:
            if rsi_p >= 60.0 and rsi < rsi_p - 2.5 and ret1 < 0.0:
                return "TP_SIG_SWING_PEAK"
            if uwick >= 0.45 and vr >= 1.40 and ret1 <= 0.5:
                return "TP_SIG_SWING_PEAK"
            if sma20 > 0.0 and h >= sma20 * 0.995 and c < sma20 * 0.990 and ret1 < 0.0:
                return "TP_SIG_B_MA20_REJ"
            if ema10 > 0.0 and c < ema10 and ret1 < -0.5:
                return "TP_SIG_SWING_PEAK"
        elif not is_super_trend:
            if rsi_p >= 64.0 and rsi < rsi_p - 2.5 and ret1 < 0.0:
                return "TP_SIG_SWING_PEAK"
            if uwick >= 0.45 and vr >= 1.40 and ret1 <= 0.5:
                return "TP_SIG_SWING_PEAK"
            if ema10 > 0.0 and c < ema10 and ret1 < -0.5:
                return "TP_SIG_SWING_PEAK"

    # 3. Mature Super-Wave peak-zone exit
    if pos["wave_active"] and held >= 3:
        is_mat = (gain >= 30.0) and ((dma50 >= 42.0) or (dma20 >= 20.0) or (run60 >= 55.0))
        if is_mat:
            pos["climax_armed"] = True
        if pos["climax_armed"]:
            blow_red = (ret1 <= -3.5) and (c < prev_l) and (vr >= 1.50)
            blow_rsi = (rsi_p >= 83.0) and (rsi < 74.0) and (c < prev_l)
            blow_e10_brk = (
                ema10 > 0.0
                and c < ema10 * 0.990
                and ret1 < -1.0
                and (ma20_sl < 0.8 or vr >= 1.45 or (sma20 > 0.0 and c < sma20 * 1.03))
            )
            if blow_red or blow_rsi or blow_e10_brk:
                return "TP_SIG_CLIMAX_PEAK"

        if (
            mfe_c >= 24.0
            and sma20 > 0.0 and c < sma20 * 0.980
            and ma20_sl <= 0.0
            and rsi < 50.0
            and ((ddays >= 4.0) or (ret1 <= -3.5 and vr >= 1.40) or (cmf <= -0.06))
        ):
            return "TP_SIG_STAGE3_SMA20"

        if sd.tp_tier is not None and str(sd.tp_tier[idx]) == "STRONG":
            return "TP_SIG_STAGE3_DIST"

        if sma50 > 0.0 and c < sma50 * 0.975:
            return "TP_SIG_WAVE_MA50"

        _v10_arm_stop(pos, pos["highest_close"] * 0.78, c, True)
    return None


def _v10_step_bar(
    pos: dict[str, Any],
    sd: _SymbolSeries,
    idx: int,
    min_hold_bars: int,
    force_close_at_end: bool = False,
) -> tuple[int, float, str] | None:
    """Advance one bar for an open V10 position; return (exit_idx, exit_px, reason) if closed."""
    held = idx - pos["entry_idx"]
    o, h, l, c = float(sd.open[idx]), float(sd.high[idx]), float(sd.low[idx]), float(sd.close[idx])
    pos["last_close"] = c
    pos["min_low"] = min(pos["min_low"], l)
    pos["max_high"] = max(pos["max_high"], h)
    is_bot = "BOTTOM" in pos["signal_type"]
    max_hold = 25 if is_bot else 35

    if held < min_hold_bars:
        pos["highest_close"] = max(pos["highest_close"], c)
        if held == min_hold_bars - 1:
            r = _v10_eod_check(pos, sd, idx)
            if r:
                pos["pending_exit_reason"] = r
        return None

    if not bool(sd.floor_locked[idx]):
        pos["sellable_high"] = max(pos["sellable_high"], h)
    else:
        pos["floor_lock_days"] += 1
        pos["highest_close"] = max(pos["highest_close"], c)
        if (not pos["wave_active"]) and held >= max_hold:
            pos["pending_exit_reason"] = "TIME_STOP"
        if force_close_at_end:
            return idx, c, "END_OF_DATA_FLOOR_LOCKED"
        return None

    astop, is_lock = pos["active_stop"], pos["stop_is_profit_lock"]
    if o <= astop:
        r = "SL_HARD_GAP" if (held == min_hold_bars and not is_lock) else ("TP_LOCK_STOP" if is_lock else "SL_HARD_PCT")
        return idx, o, r
    if pos["pending_exit_reason"] is not None:
        return idx, o, pos["pending_exit_reason"]
    if l <= astop:
        return idx, astop, "TP_LOCK_STOP" if is_lock else "SL_HARD_PCT"
    if (not pos["wave_active"]) and held >= max_hold:
        return idx, c, "TIME_STOP"
    if force_close_at_end:
        return idx, c, "END_OF_DATA"

    pos["highest_close"] = max(pos["highest_close"], c)
    r = _v10_eod_check(pos, sd, idx)
    if r:
        pos["pending_exit_reason"] = r
    return None


def _simulate_trade_path(
    sd: _SymbolSeries,
    sig_idx: int,
    entry_idx: int,
    entry_px: float,
    config: AuditConfig,
) -> dict[str, Any]:
    """Simulate a single entered trade under V10 signal exits (when real-panel columns exist) or legacy fallback."""
    if not getattr(sd, "has_waveride", False) or sd.v10_arrays is None or config.exit_mode != "trade_plan_trailing" or config.is_naive:
        return _simulate_trade_path_legacy(sd, sig_idx, entry_idx, entry_px, config)

    sig_name = str(sd.action_signal[sig_idx])
    if sig_name not in HIGH_CONVICTION_SIGNALS:
        return _simulate_trade_path_legacy(sd, sig_idx, entry_idx, entry_px, config)

    n = len(sd.close)
    stop_init, is_add_sw = _v10_init_stop(sd, sig_idx, entry_px, sig_name)
    pos: dict[str, Any] = {
        "signal_type": sig_name,
        "sig_idx": sig_idx,
        "is_added_sw": is_add_sw,
        "entry_idx": entry_idx,
        "entry_px": entry_px,
        "stop_init": stop_init,
        "active_stop": stop_init,
        "stop_is_profit_lock": False,
        "wave_active": False,
        "climax_armed": False,
        "pending_exit_reason": None,
        "highest_close": float(sd.close[entry_idx]),
        "sellable_high": -1.0,
        "min_low": float(sd.low[entry_idx]),
        "max_high": float(sd.high[entry_idx]),
        "floor_lock_days": 0,
        "last_close": float(sd.close[entry_idx]),
    }

    exit_idx = n - 1
    exit_px = float(sd.close[n - 1])
    exit_reason = "END_OF_DATA"
    for idx in range(entry_idx + 1, n):
        closed_res = _v10_step_bar(pos, sd, idx, config.min_hold_bars, force_close_at_end=(idx == n - 1))
        if closed_res is not None:
            exit_idx, exit_px, exit_reason = closed_res
            break

    gross_ret_pct, net_ret_pct = _compute_net_return_pct(entry_px, exit_px, config)
    mae_pct = (pos["min_low"] / entry_px - 1.0) * 100.0
    mfe_pct = (pos["max_high"] / entry_px - 1.0) * 100.0
    sig_score = float(sd.uptrend_score[sig_idx] if "UPTREND" in sig_name else sd.bottom_score[sig_idx])

    return {
        "symbol": sd.symbol,
        "sector": sd.sector,
        "signal_score": round(sig_score, 2),
        "signal_date": sd.date_strs[sig_idx],
        "entry_date": sd.date_strs[entry_idx],
        "exit_date": sd.date_strs[exit_idx],
        "entry_idx": entry_idx,
        "exit_idx": exit_idx,
        "entry_price": round(entry_px, 4),
        "exit_price": round(exit_px, 4),
        "stop_loss_init": round(stop_init, 4),
        "stop_loss_final": round(pos["active_stop"], 4),
        "target_price": round(float(sd.plan_target[sig_idx]), 4),
        "gross_ret_pct": round(gross_ret_pct, 4),
        "net_ret_pct": round(net_ret_pct, 4),
        "mae_pct": round(mae_pct, 4),
        "mfe_pct": round(mfe_pct, 4),
        "hold_bars": int(exit_idx - entry_idx),
        "floor_lock_days": int(pos["floor_lock_days"]),
        "exit_reason": exit_reason,
    }


def _summarize_trade_metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    if not trades:
        return {
            "win_rate_pct": 0.0,
            "mean_net_pct": 0.0,
            "median_net_pct": 0.0,
            "mae_median_pct": 0.0,
            "mfe_median_pct": 0.0,
            "profit_factor": 0.0,
            "profit_factor_excl_top3": 0.0,
            "floor_locked_exits": 0,
        }
    nets = np.array([t["net_ret_pct"] for t in trades], dtype=np.float64)
    maes = np.array([t["mae_pct"] for t in trades], dtype=np.float64)
    mfes = np.array([t["mfe_pct"] for t in trades], dtype=np.float64)
    wins = nets[nets > 0.0]
    losses = nets[nets < 0.0]
    gross_win = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(np.abs(losses.sum())) if len(losses) else 0.0
    pf = gross_win / gross_loss if gross_loss > 1e-12 else (999.0 if gross_win > 0 else 0.0)
    nets_ex3 = np.sort(nets)[:-3] if len(nets) > 3 else np.array([], dtype=np.float64)
    gw_ex3 = float(nets_ex3[nets_ex3 > 0.0].sum()) if len(nets_ex3) else 0.0
    gl_ex3 = float(np.abs(nets_ex3[nets_ex3 < 0.0].sum())) if len(nets_ex3) else 0.0
    pf_ex3 = gw_ex3 / gl_ex3 if gl_ex3 > 1e-12 else (999.0 if gw_ex3 > 0 else 0.0)
    floor_exits = sum(1 for t in trades if t["floor_lock_days"] > 0)
    return {
        "win_rate_pct": round(float((nets > 0.0).mean() * 100.0), 2),
        "mean_net_pct": round(float(nets.mean()), 3),
        "median_net_pct": round(float(np.median(nets)), 3),
        "mae_median_pct": round(float(np.median(maes)), 3),
        "mfe_median_pct": round(float(np.median(mfes)), 3),
        "profit_factor": round(float(pf), 3),
        "profit_factor_excl_top3": round(float(pf_ex3), 3),
        "floor_locked_exits": int(floor_exits),
    }


def run_signal_audit(
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
    signal_types: tuple[str, ...] = SIGNAL_TYPES,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Audit each signal type independently under the configured execution rules."""
    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date)

    # Count unique trading dates across universe within [start_date, end_date]
    all_dates: set[str] = set()
    for sd in symbol_cache.values():
        for d_str in sd.date_strs:
            if config.start_date <= d_str <= config.end_date:
                all_dates.add(d_str)
    n_trading_days = max(1, len(all_dates))

    audit_summary: dict[str, dict[str, Any]] = {}
    all_trades: list[dict[str, Any]] = []

    for sig_type in signal_types:
        canon_sig = LEGACY_SIGNAL_MAP.get(sig_type, sig_type)
        raw_count = 0
        skip_counts = {
            "SKIPPED_ILLIQUID": 0,
            "SKIPPED_CEILING_LOCK": 0,
            "SKIPPED_GAP_ABOVE_BUY_ZONE": 0,
            "SKIPPED_END_OF_DATA": 0,
            "SKIPPED_INVALID_PRICE": 0,
        }
        sig_trades: list[dict[str, Any]] = []
        cooldown_trades_list: list[dict[str, Any]] = []

        for sym, sd in symbol_cache.items():
            last_cooldown_exit_idx = -1
            for i, d_val in enumerate(sd.dates):
                d_ts = pd.Timestamp(d_val)
                if d_ts < start_ts or d_ts > end_ts:
                    continue
                if str(sd.action_signal[i]) != canon_sig:
                    continue

                raw_count += 1
                allowed, skip_reason, entry_idx, entry_px = _check_entry(sd, i, config)
                if not allowed:
                    if skip_reason in skip_counts:
                        skip_counts[skip_reason] += 1
                    continue

                trade = _simulate_trade_path(sd, i, entry_idx, entry_px, config)
                is_cooldown = entry_idx > last_cooldown_exit_idx
                if is_cooldown:
                    last_cooldown_exit_idx = trade["exit_idx"]
                    cooldown_trades_list.append(trade)

                trade_record = {
                    "trade_source": "SIGNAL_AUDIT",
                    "signal_type": sig_type,
                    "is_cooldown_trade": bool(is_cooldown),
                    **{k: v for k, v in trade.items() if k not in ("entry_idx", "exit_idx")},
                }
                sig_trades.append(trade)
                all_trades.append(trade_record)

        denom = max(1, raw_count)
        metrics = _summarize_trade_metrics(sig_trades)
        cd_metrics = _summarize_trade_metrics(cooldown_trades_list)
        exit_reasons: dict[str, int] = {}
        for t in sig_trades:
            r = t["exit_reason"]
            exit_reasons[r] = exit_reasons.get(r, 0) + 1

        audit_summary[sig_type] = {
            "raw_count": int(raw_count),
            "signals_per_day": round(raw_count / n_trading_days, 2),
            "skipped_ceiling_pct": round(skip_counts["SKIPPED_CEILING_LOCK"] / denom * 100.0, 2),
            "skipped_gap_pct": round(skip_counts["SKIPPED_GAP_ABOVE_BUY_ZONE"] / denom * 100.0, 2),
            "skipped_illiquid_pct": round(skip_counts["SKIPPED_ILLIQUID"] / denom * 100.0, 2),
            "skipped_end_of_data_count": int(skip_counts["SKIPPED_END_OF_DATA"]),
            "skip_counts": {k: int(v) for k, v in skip_counts.items()},
            "execution_rate_pct": round(len(sig_trades) / denom * 100.0, 2),
            "executed_trades": int(len(sig_trades)),
            "cooldown_trades": int(len(cooldown_trades_list)),
            **metrics,
            "cooldown_win_rate_pct": cd_metrics["win_rate_pct"],
            "cooldown_mean_net_pct": cd_metrics["mean_net_pct"],
            "cooldown_profit_factor": cd_metrics["profit_factor"],
            "exit_reasons": exit_reasons,
        }

    return audit_summary, all_trades


def _compute_benchmarks(scored: pd.DataFrame, start_date: str, end_date: str, initial_capital: float) -> tuple[dict[str, float], float, float]:
    """Return (date_str -> vnindex_nav, vnindex_return_pct, vn100_ew_return_pct)."""
    sub = scored[(scored["date"] >= pd.Timestamp(start_date)) & (scored["date"] <= pd.Timestamp(end_date))].copy()
    if sub.empty:
        return {}, 0.0, 0.0

    # VNINDEX benchmark
    if "vnindex_close" in sub.columns and sub["vnindex_close"].notna().any():
        vni_s = sub.groupby("date")["vnindex_close"].first().dropna().sort_index()
        if len(vni_s) >= 1 and float(vni_s.iloc[0]) > 0.0:
            vni_base = float(vni_s.iloc[0])
            vni_nav_map = {
                d.strftime("%Y-%m-%d"): float(initial_capital * (float(v) / vni_base))
                for d, v in vni_s.items()
            }
            vni_ret = (float(vni_s.iloc[-1]) / vni_base - 1.0) * 100.0
        else:
            vni_nav_map = {}
            vni_ret = 0.0
    else:
        vni_nav_map = {}
        vni_ret = 0.0

    # VN100 Equal-Weight daily rebalanced benchmark on adjusted close
    sub = sub.sort_values(["symbol", "date"])
    sub["_prev_close"] = sub.groupby("symbol")["close"].shift(1)
    sub["_ret_1d_ew"] = np.where(sub["_prev_close"] > 0.0, sub["close"] / sub["_prev_close"] - 1.0, np.nan)
    daily_ew = sub.groupby("date")["_ret_1d_ew"].mean().dropna()
    ew_ret = float(((1.0 + daily_ew).prod() - 1.0) * 100.0) if len(daily_ew) > 0 else 0.0

    return vni_nav_map, round(float(vni_ret), 3), round(float(ew_ret), 3)


def _run_portfolio_simulation_legacy(
    scored: pd.DataFrame,
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
) -> dict[str, Any]:
    """Run causal daily mark-to-market 500M VND portfolio simulation."""
    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date)

    trading_dates = sorted(
        pd.to_datetime(scored.loc[(scored["date"] >= start_ts) & (scored["date"] <= end_ts), "date"].unique())
    )
    if not trading_dates:
        return {
            "status": "NO_DATA",
            "initial_capital": config.initial_capital,
            "final_nav": config.initial_capital,
            "total_return_pct": 0.0,
            "cagr_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "avg_exposure_pct": 0.0,
            "n_trades": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "vnindex_return_pct": 0.0,
            "vn100_ew_return_pct": 0.0,
            "equity_curve": [],
            "trades": [],
        }

    vni_nav_map, vni_ret_pct, ew_ret_pct = _compute_benchmarks(
        scored, config.start_date, config.end_date, config.initial_capital
    )

    # Pre-index high-conviction signals per date, ranked by max(uptrend_score, bottom_score)
    hc_mask = (
        (scored["date"] >= start_ts)
        & (scored["date"] <= end_ts)
        & (scored["action_signal"].isin(HIGH_CONVICTION_SIGNALS))
    )
    hc_df = scored.loc[hc_mask, ["date", "symbol", "sector", "action_signal", "uptrend_score", "bottom_score"]].copy()
    hc_df["rank_score"] = np.maximum(hc_df["uptrend_score"].astype(float), hc_df["bottom_score"].astype(float))
    hc_df = hc_df.sort_values(["date", "rank_score", "symbol"], ascending=[True, False, True])

    signals_by_date: dict[pd.Timestamp, list[tuple[str, str, float]]] = {}
    for dt_val, grp in hc_df.groupby("date", sort=False):
        signals_by_date[pd.Timestamp(dt_val)] = [
            (str(r.symbol), str(r.action_signal), float(r.rank_score))
            for r in grp.itertuples(index=False)
        ]

    cash = float(config.initial_capital)
    # Active positions: symbol -> state dict
    open_positions: dict[str, dict[str, Any]] = {}
    pending_orders: list[tuple[str, int, str, float]] = []  # (symbol, sig_idx, sig_type, rank_score)
    closed_trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    exposures: list[float] = []
    peak_nav = float(config.initial_capital)

    for dt in trading_dates:
        dt_ts = pd.Timestamp(dt)
        dt_str = dt_ts.strftime("%Y-%m-%d")

        # Mark-to-market NAV entering today (for position sizing)
        mtm_open_val = 0.0
        for sym, pos in open_positions.items():
            sd = symbol_cache[sym]
            idx = sd.date_to_idx.get(dt_ts)
            px = float(sd.close[idx]) if idx is not None else pos["last_close"]
            mtm_open_val += pos["shares"] * px
        nav_entering = cash + mtm_open_val

        # 1. Execute queued next_open orders (decided at close of t-1)
        if config.exec_mode == "next_open" and pending_orders:
            for sym, sig_idx, sig_type, _ in pending_orders:
                if sym in open_positions or len(open_positions) >= config.max_positions:
                    continue
                sd = symbol_cache[sym]
                entry_idx = sd.date_to_idx.get(dt_ts)
                if entry_idx is None or entry_idx != sig_idx + 1:
                    continue
                sector_cnt = sum(1 for p in open_positions.values() if p["sector"] == sd.sector)
                if sector_cnt >= config.max_per_sector:
                    continue

                allowed, _, chk_entry_idx, entry_px = _check_entry(sd, sig_idx, config)
                if not allowed or chk_entry_idx != entry_idx:
                    continue

                alloc_budget = min(cash, nav_entering / max(1, config.max_positions))
                if alloc_budget <= 1000.0:
                    continue
                buy_cost_mult = 1.0 + config.buy_cost_rate
                shares = alloc_budget / (entry_px * buy_cost_mult)
                cash -= shares * entry_px * buy_cost_mult

                sig_score = float(sd.uptrend_score[sig_idx] if "UPTREND" in sig_type else sd.bottom_score[sig_idx])
                stop_init, target_px, trail_trigger = _initial_trade_bounds(sd, sig_idx, entry_px, config)
                open_positions[sym] = {
                    "symbol": sym,
                    "sector": sd.sector,
                    "signal_type": sig_type,
                    "signal_score": round(sig_score, 2),
                    "signal_date": sd.date_strs[sig_idx],
                    "entry_date": dt_str,
                    "entry_idx": entry_idx,
                    "entry_px": entry_px,
                    "shares": shares,
                    "stop_init": stop_init,
                    "active_stop": stop_init,
                    "target_px": target_px,
                    "trail_trigger": trail_trigger,
                    "highest_close": float(sd.close[entry_idx]),
                    "min_low": float(sd.low[entry_idx]),
                    "max_high": float(sd.high[entry_idx]),
                    "floor_lock_days": 0,
                    "pending_time_exit": False,
                    "last_close": float(sd.close[entry_idx]),
                }
            pending_orders = []

        # 2. Evaluate open positions on bar dt_ts (for positions held prior to today, or T+2.5 >= min_hold_bars)
        to_close: list[tuple[str, int, float, str]] = []
        for sym, pos in open_positions.items():
            sd = symbol_cache[sym]
            idx = sd.date_to_idx.get(dt_ts)
            if idx is None:
                continue
            entry_idx = pos["entry_idx"]
            if idx == entry_idx:
                # Entered today at open; update last_close only
                pos["last_close"] = float(sd.close[idx])
                continue

            open_j = float(sd.open[idx])
            high_j = float(sd.high[idx])
            low_j = float(sd.low[idx])
            close_j = float(sd.close[idx])
            pos["last_close"] = close_j

            held_bars = idx - entry_idx
            if held_bars < config.min_hold_bars:
                pos["min_low"] = min(pos["min_low"], low_j)
                pos["max_high"] = max(pos["max_high"], high_j)
                pos["highest_close"] = max(pos["highest_close"], close_j)
                if config.exit_mode == "trade_plan_trailing" and not config.is_naive:
                    if high_j >= pos["trail_trigger"]:
                        pos["active_stop"] = max(
                            pos["active_stop"],
                            pos["entry_px"] * 1.006,
                            pos["highest_close"] - 2.2 * float(sd.atr[idx]),
                        )
                continue

            is_floor = False if config.is_naive else bool(sd.floor_locked[idx])
            if is_floor:
                pos["floor_lock_days"] += 1
                pos["min_low"] = min(pos["min_low"], low_j)
                pos["max_high"] = max(pos["max_high"], high_j)
                pos["highest_close"] = max(pos["highest_close"], close_j)
                if held_bars >= config.max_hold_bars:
                    pos["pending_time_exit"] = True
                continue

            active_stop = pos["active_stop"]
            target_px = pos["target_px"]
            trailed = active_stop > pos["stop_init"] * 1.0001

            if config.is_naive:
                pos["min_low"] = min(pos["min_low"], low_j)
                pos["max_high"] = max(pos["max_high"], high_j)
                if low_j <= active_stop:
                    to_close.append((sym, idx, active_stop, "STOP_LOSS"))
                    continue
                if high_j >= target_px:
                    to_close.append((sym, idx, target_px, "TAKE_PROFIT"))
                    continue
                if held_bars >= config.max_hold_bars:
                    to_close.append((sym, idx, close_j, "TIME_STOP"))
                    continue
                continue

            # Realistic open gap check
            if open_j <= active_stop:
                pos["min_low"] = min(pos["min_low"], open_j)
                pos["max_high"] = max(pos["max_high"], open_j)
                reason = "STOP_LOSS_GAP" if held_bars == config.min_hold_bars else ("TRAILING_STOP" if trailed else "STOP_LOSS")
                to_close.append((sym, idx, open_j, reason))
                continue
            if open_j >= target_px:
                pos["min_low"] = min(pos["min_low"], open_j)
                pos["max_high"] = max(pos["max_high"], open_j)
                to_close.append((sym, idx, open_j, "TAKE_PROFIT"))
                continue
            if pos["pending_time_exit"]:
                pos["min_low"] = min(pos["min_low"], open_j)
                pos["max_high"] = max(pos["max_high"], open_j)
                to_close.append((sym, idx, open_j, "TIME_STOP"))
                continue

            # Realistic intraday candle (adverse-first)
            pos["min_low"] = min(pos["min_low"], low_j)
            pos["max_high"] = max(pos["max_high"], high_j)
            if low_j <= active_stop:
                reason = "TRAILING_STOP" if trailed else "STOP_LOSS"
                to_close.append((sym, idx, active_stop, reason))
                continue
            if high_j >= target_px:
                to_close.append((sym, idx, target_px, "TAKE_PROFIT"))
                continue
            if held_bars >= config.max_hold_bars:
                to_close.append((sym, idx, close_j, "TIME_STOP"))
                continue

            # End-of-bar trailing update
            pos["highest_close"] = max(pos["highest_close"], close_j)
            if config.exit_mode == "trade_plan_trailing" and high_j >= pos["trail_trigger"]:
                pos["active_stop"] = max(
                    pos["active_stop"],
                    pos["entry_px"] * 1.006,
                    pos["highest_close"] - 2.2 * float(sd.atr[idx]),
                )

        for sym, exit_idx, exit_px, reason in to_close:
            pos = open_positions.pop(sym)
            cash += pos["shares"] * exit_px * (1.0 - config.sell_cost_rate)

            gross_ret, net_ret = _compute_net_return_pct(pos["entry_px"], exit_px, config)
            mae_pct = (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0
            mfe_pct = (pos["max_high"] / pos["entry_px"] - 1.0) * 100.0
            closed_trades.append({
                "trade_source": "PORTFOLIO",
                "signal_type": pos["signal_type"],
                "is_cooldown_trade": True,
                "symbol": sym,
                "sector": pos["sector"],
                "signal_score": pos.get("signal_score"),
                "signal_date": pos["signal_date"],
                "entry_date": pos["entry_date"],
                "exit_date": dt_str,
                "entry_price": round(pos["entry_px"], 4),
                "exit_price": round(exit_px, 4),
                "stop_loss_init": round(pos["stop_init"], 4),
                "stop_loss_final": round(pos["active_stop"], 4),
                "target_price": round(pos["target_px"], 4),
                "gross_ret_pct": round(gross_ret, 4),
                "net_ret_pct": round(net_ret, 4),
                "mae_pct": round(mae_pct, 4),
                "mfe_pct": round(mfe_pct, 4),
                "hold_bars": int(exit_idx - pos["entry_idx"]),
                "floor_lock_days": int(pos["floor_lock_days"]),
                "exit_reason": reason,
            })

        # 3. Same-close execution OR queue next_open orders from today's signals
        todays_signals = signals_by_date.get(dt_ts, [])
        if config.exec_mode in ("same_close_realistic", "same_close_naive"):
            mtm_now = cash + sum(p["shares"] * p["last_close"] for p in open_positions.values())
            for sym, sig_type, _ in todays_signals:
                if sym in open_positions or len(open_positions) >= config.max_positions:
                    continue
                sd = symbol_cache[sym]
                sig_idx = sd.date_to_idx.get(dt_ts)
                if sig_idx is None:
                    continue
                sector_cnt = sum(1 for p in open_positions.values() if p["sector"] == sd.sector)
                if sector_cnt >= config.max_per_sector:
                    continue
                allowed, _, entry_idx, entry_px = _check_entry(sd, sig_idx, config)
                if not allowed:
                    continue
                alloc_budget = min(cash, mtm_now / max(1, config.max_positions))
                if alloc_budget <= 1000.0:
                    continue
                buy_mult = 1.0 + config.buy_cost_rate
                shares = alloc_budget / (entry_px * buy_mult)
                cash -= shares * entry_px * buy_mult
                sig_score = float(sd.uptrend_score[sig_idx] if "UPTREND" in sig_type else sd.bottom_score[sig_idx])
                stop_init, target_px, trail_trigger = _initial_trade_bounds(sd, sig_idx, entry_px, config)
                open_positions[sym] = {
                    "symbol": sym,
                    "sector": sd.sector,
                    "signal_type": sig_type,
                    "signal_score": round(sig_score, 2),
                    "signal_date": dt_str,
                    "entry_date": dt_str,
                    "entry_idx": entry_idx,
                    "entry_px": entry_px,
                    "shares": shares,
                    "stop_init": stop_init,
                    "active_stop": stop_init,
                    "target_px": target_px,
                    "trail_trigger": trail_trigger,
                    "highest_close": entry_px,
                    "min_low": entry_px,
                    "max_high": entry_px,
                    "floor_lock_days": 0,
                    "pending_time_exit": False,
                    "last_close": float(sd.close[entry_idx]),
                }
        else:
            # Queue candidates at end of day dt_ts for next trading day open
            queued_sectors: dict[str, int] = {}
            for p in open_positions.values():
                queued_sectors[p["sector"]] = queued_sectors.get(p["sector"], 0) + 1
            open_slots = max(0, config.max_positions - len(open_positions))
            pending_orders = []
            if open_slots > 0 and todays_signals:
                for sym, sig_type, rank_score in todays_signals:
                    if sym in open_positions:
                        continue
                    sd = symbol_cache[sym]
                    sig_idx = sd.date_to_idx.get(dt_ts)
                    if sig_idx is None:
                        continue
                    sec = sd.sector
                    if queued_sectors.get(sec, 0) >= config.max_per_sector:
                        continue
                    # Causal pre-check (ADTV known at close of sig_idx)
                    if float(sd.adtv_20d[sig_idx]) < config.min_adtv_20d_bn:
                        continue
                    pending_orders.append((sym, sig_idx, sig_type, rank_score))
                    queued_sectors[sec] = queued_sectors.get(sec, 0) + 1
                    if len(pending_orders) >= open_slots:
                        break

        # 4. Daily close Mark-to-Market
        invested_val = sum(p["shares"] * p["last_close"] for p in open_positions.values())
        nav = cash + invested_val
        peak_nav = max(peak_nav, nav)
        dd_pct = (nav / peak_nav - 1.0) * 100.0 if peak_nav > 0 else 0.0
        exposure_pct = (invested_val / nav * 100.0) if nav > 0 else 0.0
        exposures.append(exposure_pct)

        vni_nav = vni_nav_map.get(dt_str, config.initial_capital)
        equity_curve.append({
            "date": dt_str,
            "nav": round(float(nav), 2),
            "vnindex_nav": round(float(vni_nav), 2),
            "drawdown_pct": round(float(dd_pct), 3),
            "open_positions": int(len(open_positions)),
        })

    # Aggregate portfolio metrics
    nav_arr = np.array([row["nav"] for row in equity_curve], dtype=np.float64)
    final_nav = float(nav_arr[-1])
    total_return_pct = (final_nav / config.initial_capital - 1.0) * 100.0
    days_elapsed = max(1, (trading_dates[-1] - trading_dates[0]).days)
    years = days_elapsed / 365.25
    cagr_pct = ((final_nav / config.initial_capital) ** (1.0 / years) - 1.0) * 100.0 if len(trading_dates) > 1 and final_nav > 0 else 0.0
    max_dd_pct = float(min(row["drawdown_pct"] for row in equity_curve))

    if len(nav_arr) > 2:
        daily_rets = np.diff(nav_arr) / np.maximum(1e-9, nav_arr[:-1])
        std_r = float(np.std(daily_rets, ddof=1))
        mean_r = float(np.mean(daily_rets))
        sharpe = (math.sqrt(252.0) * mean_r / std_r) if std_r > 1e-12 else 0.0
        downside_r = np.minimum(daily_rets, 0.0)
        down_std = float(np.sqrt(np.mean(downside_r ** 2)))
        sortino = (math.sqrt(252.0) * mean_r / down_std) if down_std > 1e-12 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0

    calmar = (cagr_pct / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-9 else 0.0
    trade_stats = _summarize_trade_metrics(closed_trades)

    return {
        "status": "OK",
        "initial_capital": round(float(config.initial_capital), 2),
        "final_nav": round(final_nav, 2),
        "total_return_pct": round(float(total_return_pct), 3),
        "cagr_pct": round(float(cagr_pct), 3),
        "max_drawdown_pct": round(max_dd_pct, 3),
        "sharpe": round(float(sharpe), 3),
        "sortino": round(float(sortino), 3),
        "calmar": round(float(calmar), 3),
        "avg_exposure_pct": round(float(np.mean(exposures)) if exposures else 0.0, 2),
        "n_trades": int(len(closed_trades)),
        "open_positions_at_end": int(len(open_positions)),
        "win_rate_pct": trade_stats["win_rate_pct"],
        "profit_factor": trade_stats["profit_factor"],
        "profit_factor_excl_top3": trade_stats["profit_factor_excl_top3"],
        "vnindex_return_pct": vni_ret_pct,
        "vn100_ew_return_pct": ew_ret_pct,
        "equity_curve": equity_curve,
        "trades": closed_trades,
    }


def run_portfolio_simulation(
    scored: pd.DataFrame,
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
) -> dict[str, Any]:
    """Run causal daily MTM 500M VND portfolio simulation (V10 5+1 Core/SW + Signal Exits)."""
    any_sd = next(iter(symbol_cache.values()), None)
    if (
        any_sd is None
        or not getattr(any_sd, "has_waveride", False)
        or any_sd.v10_arrays is None
        or config.exit_mode != "trade_plan_trailing"
        or config.exec_mode != "next_open"
    ):
        return _run_portfolio_simulation_legacy(scored, symbol_cache, config)

    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date)
    trading_dates = sorted(
        pd.to_datetime(scored.loc[(scored["date"] >= start_ts) & (scored["date"] <= end_ts), "date"].unique())
    )
    if not trading_dates:
        return _run_portfolio_simulation_legacy(scored, symbol_cache, config)

    vni_nav_map, vni_ret_pct, ew_ret_pct = _compute_benchmarks(
        scored, config.start_date, config.end_date, config.initial_capital
    )

    hc_mask = (
        (scored["date"] >= start_ts)
        & (scored["date"] <= end_ts)
        & (scored["action_signal"].isin(HIGH_CONVICTION_SIGNALS))
    )
    sig_cols = ["date", "symbol", "sector", "action_signal", "uptrend_score", "bottom_score"]
    if "is_added_sw" in scored.columns:
        sig_cols.append("is_added_sw")
    hc_df = scored.loc[hc_mask, sig_cols].copy()
    if "is_added_sw" not in hc_df.columns:
        hc_df["is_added_sw"] = False
    hc_df["rank_score"] = np.maximum(hc_df["uptrend_score"].astype(float), hc_df["bottom_score"].astype(float))
    # Core V2 priority = 1 before Super-Wave overflow = 0
    hc_df["prio"] = np.where(hc_df["is_added_sw"].astype(bool), 0, 1)
    hc_df = hc_df.sort_values(["date", "prio", "rank_score", "symbol"], ascending=[True, False, False, True])

    signals_by_date: dict[pd.Timestamp, list[tuple[str, str, bool, float]]] = {}
    for dt_val, grp in hc_df.groupby("date", sort=False):
        signals_by_date[pd.Timestamp(dt_val)] = [
            (str(r.symbol), str(r.action_signal), bool(r.is_added_sw), float(r.rank_score))
            for r in grp.itertuples(index=False)
        ]

    exposure_by_date: dict[pd.Timestamp, float] = {}
    if "exposure" in scored.columns:
        exp_df = scored[["date", "exposure"]].drop_duplicates("date")
        for r in exp_df.itertuples(index=False):
            ev = float(r.exposure)
            if np.isfinite(ev):
                exposure_by_date[pd.Timestamp(r.date)] = ev

    max_total = max(1, int(config.max_positions))
    if max_total > 5 and config.max_sw_positions > 0:
        eff_core = max(1, min(max_total, int(config.max_core_positions)))
        eff_sw = max(0, min(max_total - eff_core, int(config.max_sw_positions)))
        sw_scale = float(config.sw_alloc_scale)
        base_divisor = float(eff_core + eff_sw * sw_scale)
    else:
        eff_core = max_total
        eff_sw = max_total
        sw_scale = 1.0
        base_divisor = float(max_total)

    cash = float(config.initial_capital)
    open_positions: dict[str, dict[str, Any]] = {}
    pending_orders: list[tuple[str, int, str, bool, float]] = []
    closed_trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    exposures: list[float] = []
    peak_nav = float(config.initial_capital)

    for dt in trading_dates:
        dt_ts = pd.Timestamp(dt)
        dt_str = dt_ts.strftime("%Y-%m-%d")

        mtm_open_val = 0.0
        for sym, pos in open_positions.items():
            sd = symbol_cache[sym]
            idx = sd.date_to_idx.get(dt_ts)
            px = float(sd.close[idx]) if idx is not None else pos["last_close"]
            mtm_open_val += pos["shares"] * px
        nav_entering = cash + mtm_open_val

        if pending_orders:
            for sym, sig_idx, sig_type, is_add_sw, _ in pending_orders:
                if sym in open_positions or len(open_positions) >= max_total:
                    continue
                n_core = sum(1 for p in open_positions.values() if not p["is_added_sw"])
                n_sw = sum(1 for p in open_positions.values() if p["is_added_sw"])
                if (not is_add_sw) and n_core >= eff_core:
                    continue
                if is_add_sw and n_sw >= eff_sw:
                    continue
                sd = symbol_cache[sym]
                entry_idx = sd.date_to_idx.get(dt_ts)
                if entry_idx is None or entry_idx != sig_idx + 1:
                    continue
                sector_cnt = sum(1 for p in open_positions.values() if p["sector"] == sd.sector)
                if sector_cnt >= config.max_per_sector:
                    continue
                allowed, _, chk_entry_idx, entry_px = _check_entry(sd, sig_idx, config)
                if not allowed or chk_entry_idx != entry_idx:
                    continue
                base_slot = nav_entering / max(1e-9, base_divisor)
                target_alloc = base_slot * (sw_scale if is_add_sw else 1.0)
                alloc_budget = min(cash, target_alloc)
                if alloc_budget <= 1000.0:
                    continue
                buy_cost_mult = 1.0 + config.buy_cost_rate
                shares = alloc_budget / (entry_px * buy_cost_mult)
                cash -= shares * entry_px * buy_cost_mult

                sig_score = float(sd.uptrend_score[sig_idx] if "UPTREND" in sig_type else sd.bottom_score[sig_idx])
                stop_init, pos_sw_flag = _v10_init_stop(sd, sig_idx, entry_px, sig_type)
                open_positions[sym] = {
                    "symbol": sym,
                    "sector": sd.sector,
                    "signal_type": sig_type,
                    "sig_idx": sig_idx,
                    "is_added_sw": bool(is_add_sw or pos_sw_flag),
                    "signal_score": round(sig_score, 2),
                    "signal_date": sd.date_strs[sig_idx],
                    "entry_date": dt_str,
                    "entry_idx": entry_idx,
                    "entry_px": entry_px,
                    "shares": shares,
                    "stop_init": stop_init,
                    "active_stop": stop_init,
                    "stop_is_profit_lock": False,
                    "plan_target_orig": float(sd.plan_target[sig_idx]),
                    "wave_active": False,
                    "climax_armed": False,
                    "pending_exit_reason": None,
                    "highest_close": float(sd.close[entry_idx]),
                    "sellable_high": -1.0,
                    "min_low": float(sd.low[entry_idx]),
                    "max_high": float(sd.high[entry_idx]),
                    "floor_lock_days": 0,
                    "last_close": float(sd.close[entry_idx]),
                }
            pending_orders = []

        to_close: list[tuple[str, int, float, str]] = []
        for sym, pos in open_positions.items():
            sd = symbol_cache[sym]
            idx = sd.date_to_idx.get(dt_ts)
            if idx is None:
                continue
            if idx == pos["entry_idx"]:
                pos["last_close"] = float(sd.close[idx])
                continue
            closed_res = _v10_step_bar(pos, sd, idx, config.min_hold_bars, force_close_at_end=False)
            if closed_res is not None:
                to_close.append((sym, closed_res[0], closed_res[1], closed_res[2]))

        for sym, exit_idx, exit_px, reason in to_close:
            pos = open_positions.pop(sym)
            cash += pos["shares"] * exit_px * (1.0 - config.sell_cost_rate)
            gross_ret, net_ret = _compute_net_return_pct(pos["entry_px"], exit_px, config)
            mae_pct = (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0
            mfe_pct = (pos["max_high"] / pos["entry_px"] - 1.0) * 100.0
            closed_trades.append({
                "trade_source": "PORTFOLIO",
                "signal_type": pos["signal_type"],
                "is_sw": bool(pos["is_added_sw"]),
                "is_cooldown_trade": True,
                "symbol": sym,
                "sector": pos["sector"],
                "signal_score": pos.get("signal_score"),
                "signal_date": pos["signal_date"],
                "entry_date": pos["entry_date"],
                "exit_date": dt_str,
                "entry_price": round(pos["entry_px"], 4),
                "exit_price": round(exit_px, 4),
                "stop_loss_init": round(pos["stop_init"], 4),
                "stop_loss_final": round(pos["active_stop"], 4),
                "target_price": round(pos["plan_target_orig"], 4),
                "gross_ret_pct": round(gross_ret, 4),
                "net_ret_pct": round(net_ret, 4),
                "mae_pct": round(mae_pct, 4),
                "mfe_pct": round(mfe_pct, 4),
                "hold_bars": int(exit_idx - pos["entry_idx"]),
                "floor_lock_days": int(pos["floor_lock_days"]),
                "exit_reason": reason,
            })

        todays_signals = signals_by_date.get(dt_ts, [])
        pending_orders = []
        day_exp = float(exposure_by_date.get(dt_ts, 1.0))
        eff_max_total = max(1, int(round(max_total * day_exp)))
        open_slots = max(0, eff_max_total - len(open_positions))
        if open_slots > 0 and todays_signals:
            queued_sectors: dict[str, int] = {}
            n_core_open = sum(1 for p in open_positions.values() if not p["is_added_sw"])
            n_sw_open = sum(1 for p in open_positions.values() if p["is_added_sw"])
            for p in open_positions.values():
                queued_sectors[p["sector"]] = queued_sectors.get(p["sector"], 0) + 1
            pc = 0
            psw = 0
            for sym, sig_type, is_add_sw, rank_score in todays_signals:
                if sym in open_positions:
                    continue
                if (not is_add_sw) and (n_core_open + pc) >= eff_core:
                    continue
                if is_add_sw and (n_sw_open + psw) >= eff_sw:
                    continue
                sd = symbol_cache[sym]
                sig_idx = sd.date_to_idx.get(dt_ts)
                if sig_idx is None:
                    continue
                sec = sd.sector
                if queued_sectors.get(sec, 0) >= config.max_per_sector:
                    continue
                if float(sd.adtv_20d[sig_idx]) < config.min_adtv_20d_bn:
                    continue
                pending_orders.append((sym, sig_idx, sig_type, is_add_sw, rank_score))
                queued_sectors[sec] = queued_sectors.get(sec, 0) + 1
                if is_add_sw:
                    psw += 1
                else:
                    pc += 1
                if len(pending_orders) >= open_slots:
                    break

        invested_val = sum(p["shares"] * p["last_close"] for p in open_positions.values())
        nav = cash + invested_val
        peak_nav = max(peak_nav, nav)
        dd_pct = (nav / peak_nav - 1.0) * 100.0 if peak_nav > 0 else 0.0
        exposure_pct = (invested_val / nav * 100.0) if nav > 0 else 0.0
        exposures.append(exposure_pct)
        vni_nav = vni_nav_map.get(dt_str, config.initial_capital)
        equity_curve.append({
            "date": dt_str,
            "nav": round(float(nav), 2),
            "vnindex_nav": round(float(vni_nav), 2),
            "drawdown_pct": round(float(dd_pct), 3),
            "open_positions": int(len(open_positions)),
        })

    nav_arr = np.array([row["nav"] for row in equity_curve], dtype=np.float64)
    final_nav = float(nav_arr[-1])
    total_return_pct = (final_nav / config.initial_capital - 1.0) * 100.0
    days_elapsed = max(1, (trading_dates[-1] - trading_dates[0]).days)
    years = days_elapsed / 365.25
    cagr_pct = ((final_nav / config.initial_capital) ** (1.0 / years) - 1.0) * 100.0 if len(trading_dates) > 1 and final_nav > 0 else 0.0
    max_dd_pct = float(min(row["drawdown_pct"] for row in equity_curve))
    if len(nav_arr) > 2:
        daily_rets = np.diff(nav_arr) / np.maximum(1e-9, nav_arr[:-1])
        std_r = float(np.std(daily_rets, ddof=1))
        mean_r = float(np.mean(daily_rets))
        sharpe = (math.sqrt(252.0) * mean_r / std_r) if std_r > 1e-12 else 0.0
        downside_r = np.minimum(daily_rets, 0.0)
        down_std = float(np.sqrt(np.mean(downside_r ** 2)))
        sortino = (math.sqrt(252.0) * mean_r / down_std) if down_std > 1e-12 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0
    calmar = (cagr_pct / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-9 else 0.0
    trade_stats = _summarize_trade_metrics(closed_trades)

    return {
        "status": "OK",
        "initial_capital": round(float(config.initial_capital), 2),
        "final_nav": round(final_nav, 2),
        "total_return_pct": round(float(total_return_pct), 3),
        "cagr_pct": round(float(cagr_pct), 3),
        "max_drawdown_pct": round(max_dd_pct, 3),
        "sharpe": round(float(sharpe), 3),
        "sortino": round(float(sortino), 3),
        "calmar": round(float(calmar), 3),
        "avg_exposure_pct": round(float(np.mean(exposures)) if exposures else 0.0, 2),
        "n_trades": int(len(closed_trades)),
        "open_positions_at_end": int(len(open_positions)),
        "win_rate_pct": trade_stats["win_rate_pct"],
        "profit_factor": trade_stats["profit_factor"],
        "profit_factor_excl_top3": trade_stats["profit_factor_excl_top3"],
        "vnindex_return_pct": vni_ret_pct,
        "vn100_ew_return_pct": ew_ret_pct,
        "equity_curve": equity_curve,
        "trades": closed_trades,
    }


def _build_execution_bias_comparison(
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
) -> dict[str, Any]:
    """Compare same_close_naive (0.30% cost, fixed -7.5/+20) vs next_open (0.55% cost, realistic)."""
    naive_cfg = replace(
        config,
        exec_mode="same_close_naive",
        exit_mode="fixed_legacy",
        respect_buy_zone=False,
    )
    realistic_cfg = replace(config, exec_mode="next_open")

    naive_audit, _ = run_signal_audit(symbol_cache, naive_cfg, signal_types=HIGH_CONVICTION_SIGNALS)
    real_audit, _ = run_signal_audit(symbol_cache, realistic_cfg, signal_types=HIGH_CONVICTION_SIGNALS)

    comparison: dict[str, Any] = {}
    for sig in HIGH_CONVICTION_SIGNALS:
        n_s = naive_audit[sig]
        r_s = real_audit[sig]
        n_exec = max(1, n_s["executed_trades"])
        comparison[sig] = {
            "same_close_naive": {
                "raw_count": n_s["raw_count"],
                "executed_trades": n_s["executed_trades"],
                "win_rate_pct": n_s["win_rate_pct"],
                "mean_net_pct": n_s["mean_net_pct"],
                "median_net_pct": n_s["median_net_pct"],
                "profit_factor": n_s["profit_factor"],
            },
            "next_open_realistic": {
                "raw_count": r_s["raw_count"],
                "executed_trades": r_s["executed_trades"],
                "skipped_ceiling_pct": r_s["skipped_ceiling_pct"],
                "skipped_gap_pct": r_s["skipped_gap_pct"],
                "skipped_illiquid_pct": r_s["skipped_illiquid_pct"],
                "win_rate_pct": r_s["win_rate_pct"],
                "mean_net_pct": r_s["mean_net_pct"],
                "median_net_pct": r_s["median_net_pct"],
                "profit_factor": r_s["profit_factor"],
                "floor_locked_exits": r_s["floor_locked_exits"],
            },
            "bias_delta": {
                "mean_net_pct_diff": round(r_s["mean_net_pct"] - n_s["mean_net_pct"], 3),
                "win_rate_pct_diff": round(r_s["win_rate_pct"] - n_s["win_rate_pct"], 2),
                "profit_factor_diff": round(r_s["profit_factor"] - n_s["profit_factor"], 3),
                "execution_drop_pct": round((1.0 - r_s["executed_trades"] / n_exec) * 100.0, 2),
            },
        }
    return comparison


def _build_regime_walkforward(
    scored: pd.DataFrame,
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
) -> dict[str, Any]:
    """Run portfolio + signal summary across 2022, 2023, 2024, and 2025_2026_OOS regimes."""
    results: dict[str, Any] = {}
    for name, r_start, r_end, is_oos in REGIME_WINDOWS:
        reg_cfg = replace(config, start_date=r_start, end_date=r_end)
        port = run_portfolio_simulation(scored, symbol_cache, reg_cfg)
        if port.get("status") == "NO_DATA":
            results[name] = {
                "start_date": r_start,
                "end_date": r_end,
                "is_oos": is_oos,
                "status": "NO_DATA",
            }
            continue
        sig_sum, _ = run_signal_audit(symbol_cache, reg_cfg, signal_types=HIGH_CONVICTION_SIGNALS)
        port_compact = {k: v for k, v in port.items() if k not in ("equity_curve", "trades")}
        results[name] = {
            "start_date": r_start,
            "end_date": r_end,
            "is_oos": is_oos,
            "portfolio": port_compact,
            "signals": {
                s: {
                    "raw_count": sig_sum[s]["raw_count"],
                    "executed_trades": sig_sum[s]["executed_trades"],
                    "win_rate_pct": sig_sum[s]["win_rate_pct"],
                    "mean_net_pct": sig_sum[s]["mean_net_pct"],
                    "profit_factor": sig_sum[s]["profit_factor"],
                }
                for s in HIGH_CONVICTION_SIGNALS
            },
        }
    return results


def audit_alerts_db(
    alerts_db_path: Path = ALERTS_DB_PATH,
    daily_stocks_path: Path | None = None,
) -> dict[str, Any]:
    """Read non-TEST_ALERT rows from data/alerts.db and mark them to market vs daily_stocks.parquet."""
    if daily_stocks_path is None:
        daily_stocks_path = DATA_DIR / "daily_stocks.parquet"

    if not alerts_db_path.exists():
        return {"status": "MISSING_ALERTS_DB", "total_alerts": 0, "items": []}
    if not daily_stocks_path.exists():
        return {"status": "MISSING_DAILY_STOCKS", "total_alerts": 0, "items": []}

    with sqlite3.connect(alerts_db_path) as conn:
        alerts_df = pd.read_sql_query(
            """
            SELECT id, created_at, trading_date, symbol, signal_type, price,
                   bottom_score, uptrend_score, buy_zone, stop_loss, target_1
            FROM alerts
            WHERE signal_type != 'TEST_ALERT'
            ORDER BY trading_date DESC, id DESC
            """,
            conn,
        )

    if alerts_df.empty:
        return {"status": "EMPTY", "total_alerts": 0, "items": []}

    ds = pd.read_parquet(
        daily_stocks_path,
        columns=["date", "symbol", "open", "high", "low", "close", "open_raw", "high_raw", "low_raw", "close_raw"],
    )
    ds["date"] = pd.to_datetime(ds["date"])
    ds = ds.sort_values(["symbol", "date"])
    latest_mkt_date = ds["date"].max().strftime("%Y-%m-%d")

    ds_by_sym = {str(sym): grp.reset_index(drop=True) for sym, grp in ds.groupby("symbol", sort=False)}
    items: list[dict[str, Any]] = []
    by_signal_type: dict[str, int] = {}

    for row in alerts_df.itertuples(index=False):
        sig_type = str(row.signal_type)
        by_signal_type[sig_type] = by_signal_type.get(sig_type, 0) + 1
        sym = str(row.symbol)
        alert_dt = pd.Timestamp(row.trading_date)
        alert_px = float(row.price) if row.price is not None else np.nan
        sym_df = ds_by_sym.get(sym)

        if sym_df is None or sym_df.empty:
            items.append({
                "trading_date": str(row.trading_date),
                "symbol": sym,
                "signal_type": sig_type,
                "alert_price": _safe_round(alert_px, 2),
                "latest_date": None,
                "latest_close_raw": None,
                "mtm_ret_pct": None,
                "days_since_alert": None,
                "status": "NO_MARKET_DATA",
            })
            continue

        latest_row = sym_df.iloc[-1]
        latest_dt = pd.Timestamp(latest_row["date"])
        latest_close_raw = float(latest_row["close_raw"])
        latest_close_adj = float(latest_row["close"])

        alert_bar = sym_df[sym_df["date"] == alert_dt]
        after_bars = sym_df[sym_df["date"] > alert_dt]

        if not alert_bar.empty and float(alert_bar.iloc[0]["close"]) > 0.0:
            base_adj = float(alert_bar.iloc[0]["close"])
            mtm_ret_pct = (latest_close_adj / base_adj - 1.0) * 100.0
        elif not math.isnan(alert_px) and alert_px > 0.0:
            mtm_ret_pct = (latest_close_raw / alert_px - 1.0) * 100.0
        else:
            mtm_ret_pct = None

        hit_stop = False
        hit_target = False
        if not after_bars.empty:
            if row.stop_loss is not None and not math.isnan(float(row.stop_loss)):
                hit_stop = bool((after_bars["low_raw"] <= float(row.stop_loss)).any())
            if row.target_1 is not None and not math.isnan(float(row.target_1)):
                hit_target = bool((after_bars["high_raw"] >= float(row.target_1)).any())

        items.append({
            "trading_date": str(row.trading_date),
            "symbol": sym,
            "signal_type": sig_type,
            "alert_price": _safe_round(alert_px, 2),
            "latest_date": latest_dt.strftime("%Y-%m-%d"),
            "latest_close_raw": _safe_round(latest_close_raw, 2),
            "mtm_ret_pct": _safe_round(mtm_ret_pct, 3),
            "days_since_alert": int(len(after_bars)),
            "hit_stop_loss": hit_stop,
            "hit_target_1": hit_target,
            "status": "FORWARD_TRACKED" if len(after_bars) > 0 else "SAME_DAY_EOD",
        })

    valid_rets = [it["mtm_ret_pct"] for it in items if it["mtm_ret_pct"] is not None]
    return {
        "status": "OK",
        "total_alerts": int(len(items)),
        "latest_market_date": latest_mkt_date,
        "by_signal_type": by_signal_type,
        "evaluated_count": int(len(valid_rets)),
        "forward_tracked_count": int(sum(1 for it in items if (it.get("days_since_alert") or 0) > 0)),
        "mean_mtm_pct": round(float(np.mean(valid_rets)), 3) if valid_rets else 0.0,
        "win_rate_pct": round(float(np.mean([r > 0 for r in valid_rets]) * 100.0), 2) if valid_rets else 0.0,
        "hit_target_1_count": int(sum(1 for it in items if it.get("hit_target_1"))),
        "hit_stop_loss_count": int(sum(1 for it in items if it.get("hit_stop_loss"))),
        "items": items,
    }


def _extract_baseline_snapshot(summary: dict[str, Any]) -> dict[str, Any]:
    port = summary.get("portfolio", {})
    sigs = summary.get("signal_audit", {})
    return {
        "config": summary.get("config", {}),
        "portfolio": {
            k: port.get(k)
            for k in (
                "final_nav",
                "total_return_pct",
                "cagr_pct",
                "max_drawdown_pct",
                "sharpe",
                "sortino",
                "calmar",
                "avg_exposure_pct",
                "n_trades",
                "win_rate_pct",
                "profit_factor",
            )
        },
        "signals": {
            s: {
                k: sigs.get(s, {}).get(k)
                for k in (
                    "raw_count",
                    "executed_trades",
                    "cooldown_trades",
                    "win_rate_pct",
                    "mean_net_pct",
                    "median_net_pct",
                    "profit_factor",
                    "floor_locked_exits",
                )
            }
            for s in SIGNAL_TYPES
        },
    }


def _build_baseline_comparison(before_snap: dict[str, Any], after_snap: dict[str, Any]) -> dict[str, Any]:
    port_delta: dict[str, float | None] = {}
    for k, v_after in after_snap.get("portfolio", {}).items():
        v_before = before_snap.get("portfolio", {}).get(k)
        if isinstance(v_after, (int, float)) and isinstance(v_before, (int, float)):
            port_delta[k] = round(float(v_after) - float(v_before), 3)
        else:
            port_delta[k] = None

    reverse_legacy = {v: k for k, v in LEGACY_SIGNAL_MAP.items()}
    sig_delta: dict[str, dict[str, float | None]] = {}
    before_sigs = before_snap.get("signals", {})
    after_sigs = after_snap.get("signals", {})
    for s in SIGNAL_TYPES:
        sig_delta[s] = {}
        b_s = before_sigs.get(s) or before_sigs.get(reverse_legacy.get(s, ""), {})
        a_s = after_sigs.get(s, {})
        for k, v_after in a_s.items():
            v_before = b_s.get(k)
            if isinstance(v_after, (int, float)) and isinstance(v_before, (int, float)):
                sig_delta[s][k] = round(float(v_after) - float(v_before), 3)
            else:
                sig_delta[s][k] = None

    return {
        "before": before_snap,
        "after": after_snap,
        "delta": {
            "portfolio": port_delta,
            "signals": sig_delta,
        },
    }


def _summarize_group_trades(trades: list[dict[str, Any]], total_denom: int | None = None) -> dict[str, Any]:
    """Compute detailed return, excursion, hold-time, and stop-loss stats for a trade subset."""
    if not trades:
        out: dict[str, Any] = {
            "count": 0,
            "win_rate_pct": 0.0,
            "mean_net_pct": 0.0,
            "median_net_pct": 0.0,
            "sum_net_pct": 0.0,
            "profit_factor": 0.0,
            "avg_hold_bars": 0.0,
            "avg_mae_pct": 0.0,
            "avg_mfe_pct": 0.0,
            "stop_loss_count": 0,
            "stop_loss_rate_pct": 0.0,
            "floor_locked_exits": 0,
        }
        if total_denom is not None:
            out["pct_of_trades"] = 0.0
        return out

    nets = np.array([float(t["net_ret_pct"]) for t in trades], dtype=np.float64)
    holds = np.array([float(t["hold_bars"]) for t in trades], dtype=np.float64)
    maes = np.array([float(t["mae_pct"]) for t in trades], dtype=np.float64)
    mfes = np.array([float(t["mfe_pct"]) for t in trades], dtype=np.float64)
    wins = nets[nets > 0.0]
    losses = nets[nets < 0.0]
    gross_win = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(np.abs(losses.sum())) if len(losses) else 0.0
    pf = gross_win / gross_loss if gross_loss > 1e-12 else (999.0 if gross_win > 0 else 0.0)
    sl_cnt = sum(1 for t in trades if str(t.get("exit_reason", "")).startswith(("STOP_LOSS", "SL_")))
    floor_cnt = sum(1 for t in trades if int(t.get("floor_lock_days", 0)) > 0)

    out = {
        "count": int(len(trades)),
        "win_rate_pct": round(float((nets > 0.0).mean() * 100.0), 2),
        "mean_net_pct": round(float(nets.mean()), 3),
        "median_net_pct": round(float(np.median(nets)), 3),
        "sum_net_pct": round(float(nets.sum()), 3),
        "profit_factor": round(float(pf), 3),
        "avg_hold_bars": round(float(holds.mean()), 2),
        "avg_mae_pct": round(float(maes.mean()), 3),
        "avg_mfe_pct": round(float(mfes.mean()), 3),
        "stop_loss_count": int(sl_cnt),
        "stop_loss_rate_pct": round(float(sl_cnt / len(trades) * 100.0), 2),
        "floor_locked_exits": int(floor_cnt),
    }
    if total_denom is not None:
        out["pct_of_trades"] = round(float(len(trades) / max(1, total_denom) * 100.0), 2)
    return out


def build_exit_reason_breakdown(trades: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate trade performance by exit_reason."""
    by_reason: dict[str, list[dict[str, Any]]] = {}
    for t in trades:
        reason = str(t.get("exit_reason") or "UNKNOWN")
        by_reason.setdefault(reason, []).append(t)
    total = len(trades)
    rows = {
        reason: _summarize_group_trades(grp, total_denom=total)
        for reason, grp in by_reason.items()
    }
    return dict(sorted(rows.items(), key=lambda kv: (-kv[1]["count"], kv[1]["sum_net_pct"])))


def build_sector_breakdown(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate trade performance by sector, sorted from worst to best total net return."""
    by_sec: dict[str, list[dict[str, Any]]] = {}
    for t in trades:
        sec = str(t.get("sector") or "Unknown")
        by_sec.setdefault(sec, []).append(t)
    rows: list[dict[str, Any]] = []
    for sec, grp in by_sec.items():
        stats = _summarize_group_trades(grp, total_denom=len(trades))
        rows.append({
            "sector": sec,
            "sector_vn": SECTOR_VI_MAP.get(sec, sec),
            **stats,
        })
    rows.sort(key=lambda r: (r["sum_net_pct"], r["mean_net_pct"], r["sector"]))
    return rows


def build_yearly_is_oos_breakdown(
    portfolio_trades: list[dict[str, Any]],
    regime_walkforward: dict[str, Any],
) -> dict[str, Any]:
    """Compare In-Sample (2022-2024) regimes against OOS (2025-2026) yearly & signal breakdowns."""
    in_sample_years: dict[str, Any] = {}
    is_returns: list[float] = []
    is_win_rates: list[float] = []
    is_trades_total = 0

    for name, _, _, is_oos in REGIME_WINDOWS:
        reg = regime_walkforward.get(name, {})
        if is_oos or not reg or reg.get("status") == "NO_DATA":
            continue
        rp = reg.get("portfolio", {})
        in_sample_years[name] = {
            "total_return_pct": rp.get("total_return_pct", 0.0),
            "max_drawdown_pct": rp.get("max_drawdown_pct", 0.0),
            "sharpe": rp.get("sharpe", 0.0),
            "n_trades": rp.get("n_trades", 0),
            "win_rate_pct": rp.get("win_rate_pct", 0.0),
            "profit_factor": rp.get("profit_factor", 0.0),
            "vnindex_return_pct": rp.get("vnindex_return_pct", 0.0),
            "signals": reg.get("signals", {}),
        }
        is_returns.append(float(rp.get("total_return_pct", 0.0)))
        is_win_rates.append(float(rp.get("win_rate_pct", 0.0)))
        is_trades_total += int(rp.get("n_trades", 0))

    oos_by_year_raw: dict[str, list[dict[str, Any]]] = {}
    oos_by_year_sig_raw: dict[str, dict[str, list[dict[str, Any]]]] = {}
    oos_by_sig_raw: dict[str, list[dict[str, Any]]] = {s: [] for s in HIGH_CONVICTION_SIGNALS}

    for t in portfolio_trades:
        yr = str(t.get("entry_date", ""))[:4] or "UNKNOWN"
        sig = str(t.get("signal_type", "UNKNOWN"))
        oos_by_year_raw.setdefault(yr, []).append(t)
        oos_by_year_sig_raw.setdefault(yr, {}).setdefault(sig, []).append(t)
        oos_by_sig_raw.setdefault(sig, []).append(t)

    oos_by_year = {
        yr: {
            **_summarize_group_trades(grp, total_denom=len(portfolio_trades)),
            "exit_reasons": build_exit_reason_breakdown(grp),
        }
        for yr, grp in sorted(oos_by_year_raw.items())
    }
    oos_by_year_and_signal = {
        yr: {
            sig: _summarize_group_trades(grp)
            for sig, grp in sorted(sig_map.items())
        }
        for yr, sig_map in sorted(oos_by_year_sig_raw.items())
    }
    oos_portfolio_by_signal = {
        sig: {
            **_summarize_group_trades(grp, total_denom=len(portfolio_trades)),
            "exit_reasons": build_exit_reason_breakdown(grp),
        }
        for sig, grp in oos_by_sig_raw.items()
    }

    return {
        "in_sample_years": in_sample_years,
        "in_sample_aggregate": {
            "years_with_data": int(len(in_sample_years)),
            "total_trades": int(is_trades_total),
            "mean_annual_return_pct": round(float(np.mean(is_returns)), 3) if is_returns else 0.0,
            "mean_win_rate_pct": round(float(np.mean(is_win_rates)), 2) if is_win_rates else 0.0,
        },
        "oos_by_year": oos_by_year,
        "oos_by_year_and_signal": oos_by_year_and_signal,
        "oos_portfolio_by_signal": oos_portfolio_by_signal,
    }


def build_skip_reason_breakdown(signal_audit: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Summarize raw and percentage skip reasons (ceiling lock, gap, illiquidity, end of data)."""
    out: dict[str, dict[str, Any]] = {}
    for sig in SIGNAL_TYPES:
        d = signal_audit.get(sig, {})
        raw = int(d.get("raw_count", 0))
        executed = int(d.get("executed_trades", 0))
        counts = d.get("skip_counts", {})
        out[sig] = {
            "raw_count": raw,
            "executed_trades": executed,
            "execution_rate_pct": round(executed / max(1, raw) * 100.0, 2),
            "skipped_ceiling_count": int(counts.get("SKIPPED_CEILING_LOCK", 0)),
            "skipped_ceiling_pct": float(d.get("skipped_ceiling_pct", 0.0)),
            "skipped_gap_count": int(counts.get("SKIPPED_GAP_ABOVE_BUY_ZONE", 0)),
            "skipped_gap_pct": float(d.get("skipped_gap_pct", 0.0)),
            "skipped_illiquid_count": int(counts.get("SKIPPED_ILLIQUID", 0)),
            "skipped_illiquid_pct": float(d.get("skipped_illiquid_pct", 0.0)),
            "skipped_end_of_data_count": int(d.get("skipped_end_of_data_count", 0)),
            "skipped_invalid_price_count": int(counts.get("SKIPPED_INVALID_PRICE", 0)),
        }
    return out


def build_audit_diagnostics(
    signal_audit: dict[str, dict[str, Any]],
    signal_trades: list[dict[str, Any]],
    portfolio: dict[str, Any],
    regime_walkforward: dict[str, Any],
) -> dict[str, Any]:
    """Build deep diagnostic breakdowns for quantitative research feedback."""
    port_trades = portfolio.get("trades", [])
    hc_signal_trades = [t for t in signal_trades if t.get("signal_type") in HIGH_CONVICTION_SIGNALS]

    port_by_sig: dict[str, list[dict[str, Any]]] = {s: [] for s in HIGH_CONVICTION_SIGNALS}
    for t in port_trades:
        port_by_sig.setdefault(str(t.get("signal_type", "UNKNOWN")), []).append(t)

    sig_by_type: dict[str, list[dict[str, Any]]] = {s: [] for s in SIGNAL_TYPES}
    for t in signal_trades:
        sig_by_type.setdefault(str(t.get("signal_type", "UNKNOWN")), []).append(t)

    return {
        "exit_reason_breakdown": {
            "portfolio": build_exit_reason_breakdown(port_trades),
            "portfolio_by_signal": {
                s: build_exit_reason_breakdown(grp)
                for s, grp in port_by_sig.items()
            },
            "signal_audit": {
                s: build_exit_reason_breakdown(grp)
                for s, grp in sig_by_type.items()
            },
        },
        "sector_breakdown": {
            "portfolio": build_sector_breakdown(port_trades),
            "high_conviction_signal_audit": build_sector_breakdown(hc_signal_trades),
        },
        "is_vs_oos_breakdown": build_yearly_is_oos_breakdown(port_trades, regime_walkforward),
        "skip_reason_breakdown": build_skip_reason_breakdown(signal_audit),
    }


def build_tier_evaluation(
    symbol_cache: dict[str, _SymbolSeries],
    config: AuditConfig,
    oos_signal_audit: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare 3 signal tiers (STRONG / MEDIUM / WEAK) for UPTREND & BOTTOM across IS (2022-2024) and OOS."""
    is_cfg = replace(config, start_date="2022-01-01", end_date="2024-12-31")
    is_audit, _ = run_signal_audit(symbol_cache, is_cfg, signal_types=SIGNAL_TYPES)
    if oos_signal_audit is None:
        oos_audit, _ = run_signal_audit(symbol_cache, config, signal_types=SIGNAL_TYPES)
    else:
        oos_audit = oos_signal_audit

    def _format_split(audit_map: dict[str, dict[str, Any]], window_label: str) -> dict[str, Any]:
        split_out: dict[str, Any] = {"window": window_label}
        for family, tiers in TIER_GROUPS.items():
            rows: list[dict[str, Any]] = []
            for tier_key, tier_vi, sig_name in tiers:
                d = audit_map.get(sig_name, {})
                rows.append({
                    "family": family,
                    "tier": tier_key,
                    "tier_vi": tier_vi,
                    "signal_type": sig_name,
                    "raw_count": int(d.get("raw_count", 0)),
                    "signals_per_day": float(d.get("signals_per_day", 0.0)),
                    "executed_trades": int(d.get("executed_trades", 0)),
                    "cooldown_trades": int(d.get("cooldown_trades", 0)),
                    "win_rate_pct": float(d.get("win_rate_pct", 0.0)),
                    "mean_net_pct": float(d.get("mean_net_pct", 0.0)),
                    "median_net_pct": float(d.get("median_net_pct", 0.0)),
                    "mae_median_pct": float(d.get("mae_median_pct", 0.0)),
                    "mfe_median_pct": float(d.get("mfe_median_pct", 0.0)),
                    "profit_factor": float(d.get("profit_factor", 0.0)),
                    "cooldown_win_rate_pct": float(d.get("cooldown_win_rate_pct", 0.0)),
                    "cooldown_mean_net_pct": float(d.get("cooldown_mean_net_pct", 0.0)),
                    "cooldown_profit_factor": float(d.get("cooldown_profit_factor", 0.0)),
                })
            split_out[family] = rows
        return split_out

    in_sample = _format_split(is_audit, "2022-01-01 -> 2024-12-31")
    oos = _format_split(oos_audit, f"{config.start_date} -> {config.end_date}")

    def _strong_gt_weak(rows: list[dict[str, Any]], field: str) -> bool:
        strong = next((r for r in rows if r["tier"] == "STRONG"), {})
        weak = next((r for r in rows if r["tier"] == "WEAK"), {})
        if int(strong.get("executed_trades", 0)) == 0 or int(weak.get("executed_trades", 0)) == 0:
            return False
        return float(strong.get(field, 0.0)) > float(weak.get(field, 0.0))

    monotonicity_check = {
        "in_sample_uptrend_strong_gt_weak_pf": _strong_gt_weak(in_sample["UPTREND"], "profit_factor"),
        "in_sample_bottom_strong_gt_weak_pf": _strong_gt_weak(in_sample["BOTTOM"], "profit_factor"),
        "oos_uptrend_strong_gt_weak_pf": _strong_gt_weak(oos["UPTREND"], "profit_factor"),
        "oos_bottom_strong_gt_weak_pf": _strong_gt_weak(oos["BOTTOM"], "profit_factor"),
        "oos_uptrend_strong_gt_weak_mean": _strong_gt_weak(oos["UPTREND"], "mean_net_pct"),
        "oos_bottom_strong_gt_weak_mean": _strong_gt_weak(oos["BOTTOM"], "mean_net_pct"),
    }

    return {
        "in_sample": in_sample,
        "oos": oos,
        "monotonicity_check": monotonicity_check,
    }


def _render_markdown_report_vi(summary: dict[str, Any]) -> str:
    cfg = summary["config"]
    port = summary["portfolio"]
    sigs = summary["signal_audit"]
    bias = summary["execution_bias_comparison"]
    regimes = summary["regime_walkforward"]
    alerts = summary["alerts_db_audit"]

    lines: list[str] = [
        "# Báo Cáo Kiểm Toán Độc Lập Hệ Thống VN100 (HOSE T+2.5)",
        "",
        "## 1. Cấu Hình Kiểm Toán & Quy Tắc Thực Thi Thực Tế",
        f"- Khoảng thời gian chính (OOS): **{cfg['start_date']}** đến **{cfg['end_date']}**",
        f"- Chế độ khớp lệnh: `{cfg['exec_mode']}` | Quản trị thoát lệnh: `{cfg['exit_mode']}`",
        f"- Vốn ban đầu: **{cfg['initial_capital']:,.0f} VND** | Tối đa **{cfg['max_positions']}** vị thế | Tối đa **{cfg['max_per_sector']}** mã/ngành",
        f"- Chi phí giao dịch: Mua {cfg['buy_fee_pct']:.2f}% + Bán/Thuế {cfg['sell_fee_tax_pct']:.2f}% + Trượt giá {cfg['slippage_pct_per_side']:.3f}%/chiều = **{summary['round_trip_cost_pct']:.2f}%** khứ hồi",
        f"- Thanh khoản tối thiểu: ADTV 20 phiên >= **{cfg['min_adtv_20d_bn']:.1f} tỷ VND** | Chu kỳ T+2.5: giữ tối thiểu **{cfg['min_hold_bars']}** phiên, tối đa **{cfg['max_hold_bars']}** phiên",
        "- Giá tính PnL dùng **giá đã điều chỉnh cổ tức/chia tách**, còn khóa trần/sàn đối chiếu bằng **giá raw (`open_raw`, `high_raw`, `low_raw`, `ceiling_price`, `floor_price`)**.",
        "",
        "## 2. Kết Quả Từng Nhóm Tín Hiệu (`signal_audit`)",
        "",
        "| Tín hiệu | Số TH | TH/ngày | Bỏ trần (%) | Bỏ gap (%) | Kém thanh khoản (%) | Lệnh chạy | Cooldown | Win Rate (%) | Net TB (%) | Trung vị (%) | MAE (%) | MFE (%) | Profit Factor | Bị nhốt sàn |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in SIGNAL_TYPES:
        d = sigs[s]
        lines.append(
            f"| {s} | {d['raw_count']} | {d['signals_per_day']:.2f} | {d['skipped_ceiling_pct']:.2f} | "
            f"{d['skipped_gap_pct']:.2f} | {d['skipped_illiquid_pct']:.2f} | {d['executed_trades']} | "
            f"{d['cooldown_trades']} | {d['win_rate_pct']:.2f} | {d['mean_net_pct']:.2f} | "
            f"{d['median_net_pct']:.2f} | {d['mae_median_pct']:.2f} | {d['mfe_median_pct']:.2f} | "
            f"{d['profit_factor']:.2f} | {d['floor_locked_exits']} |"
        )

    tier_eval = summary.get("tier_evaluation", {})
    if tier_eval:
        lines.extend([
            "",
            "## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)",
        ])
        for split_key, split_title in (("in_sample", "In-Sample (2022-01-01 -> 2024-12-31)"), ("oos", "Out-of-Sample (OOS)")):
            sp = tier_eval.get(split_key, {})
            if not sp:
                continue
            lines.extend([
                "",
                f"### {split_title}: `{sp.get('window', '')}`",
                "",
                "| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |",
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ])
            for fam in ("UPTREND", "BOTTOM"):
                for r in sp.get(fam, []):
                    lines.append(
                        f"| {fam} | {r['tier_vi']} | {r['signal_type']} | {r['raw_count']} | {r['signals_per_day']:.2f} | "
                        f"{r['executed_trades']} | {r['cooldown_trades']} | {r['win_rate_pct']:.2f} | {r['mean_net_pct']:+.2f} | "
                        f"{r['median_net_pct']:+.2f} | {r['mae_median_pct']:.2f} | {r['mfe_median_pct']:.2f} | "
                        f"{r['profit_factor']:.2f} | {r['cooldown_profit_factor']:.2f} |"
                    )

    lines.extend([
        "",
        "## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)",
        "",
        "| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for s in HIGH_CONVICTION_SIGNALS:
        b = bias[s]
        n = b["same_close_naive"]
        r = b["next_open_realistic"]
        d = b["bias_delta"]
        lines.append(
            f"| {s} | same_close_naive (0.30%, -7.5/+20) | {n['executed_trades']} | {n['win_rate_pct']:.2f} | {n['mean_net_pct']:.2f} | {n['profit_factor']:.2f} | 0.00 | 0.00 | 0 |"
        )
        lines.append(
            f"| {s} | next_open thực tế (0.55%, khóa T+2.5) | {r['executed_trades']} | {r['win_rate_pct']:.2f} | {r['mean_net_pct']:.2f} | {r['profit_factor']:.2f} | {r['skipped_ceiling_pct']:.2f} | {r['skipped_gap_pct']:.2f} | {r['floor_locked_exits']} |"
        )
        lines.append(
            f"| {s} | Chênh lệch (Thực tế - Naive) | -{d['execution_drop_pct']:.1f}% | {d['win_rate_pct_diff']:+.2f} | {d['mean_net_pct_diff']:+.2f} | {d['profit_factor_diff']:+.2f} | - | - | - |"
        )

    lines.extend([
        "",
        "## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)",
        "",
        f"- NAV cuối kỳ: **{port['final_nav']:,.0f} VND** (Tổng lợi nhuận: **{port['total_return_pct']:+.2f}%** | CAGR: **{port['cagr_pct']:+.2f}%**)",
        f"- Max Drawdown: **{port['max_drawdown_pct']:.2f}%** | Sharpe: **{port['sharpe']:.2f}** | Sortino: **{port['sortino']:.2f}** | Calmar: **{port['calmar']:.2f}**",
        f"- Số lệnh đóng: **{port['n_trades']}** | Win Rate: **{port['win_rate_pct']:.2f}%** | Profit Factor: **{port['profit_factor']:.2f}** (excl. top-3: **{port.get('profit_factor_excl_top3', 0.0):.2f}**) | Tỷ trọng giải ngân TB: **{port['avg_exposure_pct']:.1f}%**",
        f"- Đối chiếu thị trường cùng kỳ: **VN-Index {port['vnindex_return_pct']:+.2f}%** | **VN100 Equal-Weight {port['vn100_ew_return_pct']:+.2f}%**",
        "",
        "## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)",
        "",
        "| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for name, _, _, _ in REGIME_WINDOWS:
        reg = regimes.get(name, {})
        if reg.get("status") == "NO_DATA":
            lines.append(f"| {name} | {'Có' if reg.get('is_oos') else 'Không (IS)'} | N/A | N/A | N/A | 0 | N/A | N/A | N/A | N/A |")
            continue
        rp = reg["portfolio"]
        lines.append(
            f"| {name} | {'Có (OOS)' if reg['is_oos'] else 'Không (IS)'} | {rp['total_return_pct']:+.2f} | "
            f"{rp['max_drawdown_pct']:.2f} | {rp['sharpe']:.2f} | {rp['n_trades']} | "
            f"{rp['win_rate_pct']:.2f} | {rp['profit_factor']:.2f} | {rp['vnindex_return_pct']:+.2f} | {rp['vn100_ew_return_pct']:+.2f} |"
        )

    lines.extend([
        "",
        "## 6. Kiểm Tra Thực Tế `data/alerts.db`",
        f"- Trạng thái: `{alerts.get('status')}` | Tổng cảnh báo thật (khác `TEST_ALERT`): **{alerts.get('total_alerts', 0)}**",
        f"- Ngày dữ liệu thị trường mới nhất: **{alerts.get('latest_market_date', 'N/A')}** | Cảnh báo đã có phiên kế tiếp: **{alerts.get('forward_tracked_count', 0)}**",
        f"- MTM trung bình: **{alerts.get('mean_mtm_pct', 0.0):+.2f}%** | Tỷ lệ dương: **{alerts.get('win_rate_pct', 0.0):.2f}%**",
    ])

    if "baseline_comparison" in summary:
        bc = summary["baseline_comparison"]
        dp = bc["delta"]["portfolio"]
        lines.extend([
            "",
            "## 7. So Sánh Với Baseline Trước Chỉnh Sửa",
            f"- Thay đổi Tổng lợi nhuận danh mục: **{dp.get('total_return_pct', 0.0):+.2f}%**",
            f"- Thay đổi Max Drawdown: **{dp.get('max_drawdown_pct', 0.0):+.2f}%** | Sharpe: **{dp.get('sharpe', 0.0):+.2f}**",
            f"- Thay đổi Win Rate danh mục: **{dp.get('win_rate_pct', 0.0):+.2f}%** | Profit Factor: **{dp.get('profit_factor', 0.0):+.2f}**",
        ])

    diag = summary.get("diagnostics", {})
    if diag:
        lines.extend([
            "",
            "## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)",
            "",
            "### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)",
            "",
            "| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for reason, st in (diag.get("exit_reason_breakdown", {}).get("portfolio", {}) or {}).items():
            lines.append(
                f"| {reason} | {st['count']} | {st.get('pct_of_trades', 0.0):.1f} | {st['win_rate_pct']:.1f} | "
                f"{st['mean_net_pct']:+.2f} | {st['sum_net_pct']:+.2f} | {st['avg_hold_bars']:.1f} | "
                f"{st['avg_mae_pct']:.2f} | {st['avg_mfe_pct']:.2f} |"
            )

        lines.extend([
            "",
            "### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)",
            "",
            "| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for sr in (diag.get("sector_breakdown", {}).get("portfolio", []) or []):
            lines.append(
                f"| {sr['sector']} | {sr['count']} | {sr['win_rate_pct']:.1f} | {sr['mean_net_pct']:+.2f} | "
                f"{sr['sum_net_pct']:+.2f} | {sr['profit_factor']:.2f} | {sr['stop_loss_rate_pct']:.1f} |"
            )

        oos_yr_sig = diag.get("is_vs_oos_breakdown", {}).get("oos_by_year_and_signal", {}) or {}
        if oos_yr_sig:
            lines.extend([
                "",
                "### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)",
                "",
                "| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |",
                "|---|---|---:|---:|---:|---:|---:|---:|",
            ])
            for yr, sig_map in oos_yr_sig.items():
                for sig_name, st in sig_map.items():
                    lines.append(
                        f"| {yr} | {sig_name} | {st['count']} | {st['win_rate_pct']:.1f} | "
                        f"{st['mean_net_pct']:+.2f} | {st['sum_net_pct']:+.2f} | {st['profit_factor']:.2f} | {st['stop_loss_rate_pct']:.1f} |"
                    )

        skip_bd = diag.get("skip_reason_breakdown", {}) or {}
        if skip_bd:
            lines.extend([
                "",
                "### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)",
                "",
                "| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ])
            for sig_name in SIGNAL_TYPES:
                sk = skip_bd.get(sig_name)
                if not sk:
                    continue
                lines.append(
                    f"| {sig_name} | {sk['raw_count']} | {sk['executed_trades']} | {sk['execution_rate_pct']:.1f} | "
                    f"{sk['skipped_ceiling_count']} ({sk['skipped_ceiling_pct']:.1f}%) | "
                    f"{sk['skipped_gap_count']} ({sk['skipped_gap_pct']:.1f}%) | "
                    f"{sk['skipped_illiquid_count']} ({sk['skipped_illiquid_pct']:.1f}%) | "
                    f"{sk['skipped_end_of_data_count']} |"
                )

    return "\n".join(lines) + "\n"


def build_take_profit_audit(scored: pd.DataFrame, config: AuditConfig) -> dict[str, Any]:
    """Evaluate causal Take-Profit signals (TAKE_PROFIT_STRONG / MEDIUM) by forward drawdown avoided."""
    if "take_profit_tier" not in scored.columns:
        return {}
    start_ts = pd.Timestamp(config.start_date)
    end_ts = pd.Timestamp(config.end_date)
    rows: list[dict[str, Any]] = []
    for sym, grp in scored.groupby("symbol", sort=False):
        grp = grp.sort_values("date").reset_index(drop=True)
        dates = pd.to_datetime(grp["date"])
        o_arr = grp["open"].to_numpy(dtype=float)
        l_arr = grp["low"].to_numpy(dtype=float)
        c_arr = grp["close"].to_numpy(dtype=float)
        n = len(grp)
        tp_idx = grp.index[
            (dates >= start_ts) & (dates <= end_ts) & grp["take_profit_tier"].isin(["STRONG", "MEDIUM"])
        ].tolist()
        for i in tp_idx:
            if i + 5 >= n:
                continue
            ep = o_arr[i + 1]
            if ep <= 0 or math.isnan(ep):
                continue
            dd60 = (float(np.min(l_arr[i + 1 : min(n, i + 61)])) / ep - 1.0) * 100.0
            dd120 = (float(np.min(l_arr[i + 1 : min(n, i + 121)])) / ep - 1.0) * 100.0
            ret60 = (float(c_arr[min(n - 1, i + 60)]) / ep - 1.0) * 100.0
            rows.append({
                "tier": str(grp.loc[i, "take_profit_tier"]),
                "symbol": str(sym),
                "fwd_dd60_pct": dd60,
                "fwd_dd120_pct": dd120,
                "fwd_ret60_pct": ret60,
            })
    if not rows:
        return {}
    tp_df = pd.DataFrame(rows)
    out: dict[str, Any] = {}
    for tier, grp in tp_df.groupby("tier"):
        out[str(tier)] = {
            "count": int(len(grp)),
            "syms": int(grp["symbol"].nunique()),
            "mean_dd60_pct": round(float(grp["fwd_dd60_pct"].mean()), 2),
            "med_dd60_pct": round(float(grp["fwd_dd60_pct"].median()), 2),
            "mean_dd120_pct": round(float(grp["fwd_dd120_pct"].mean()), 2),
            "med_dd120_pct": round(float(grp["fwd_dd120_pct"].median()), 2),
            "mean_ret60_pct": round(float(grp["fwd_ret60_pct"].mean()), 2),
            "pct_dd120_le_15": round(float((grp["fwd_dd120_pct"] <= -15.0).mean() * 100.0), 2),
        }
    return out


def run_independent_audit(
    panel: pd.DataFrame | None = None,
    bundle: dict[str, Any] | None = None,
    config: AuditConfig | None = None,
    save: bool = True,
    save_as_baseline: bool = False,
    compare_baseline: bool = True,
) -> dict[str, Any]:
    """Run the complete independent HOSE T+2.5 audit, walk-forward, and alerts check."""
    cfg = config or AuditConfig()
    scored = prepare_scored_panel(panel=panel, bundle=bundle)
    symbol_cache = _build_symbol_cache(scored)

    signal_audit, signal_trades = run_signal_audit(symbol_cache, cfg, signal_types=SIGNAL_TYPES)
    bias_comparison = _build_execution_bias_comparison(symbol_cache, cfg)
    portfolio = run_portfolio_simulation(scored, symbol_cache, cfg)
    regime_walkforward = _build_regime_walkforward(scored, symbol_cache, cfg)
    tier_evaluation = build_tier_evaluation(symbol_cache, cfg, oos_signal_audit=signal_audit)
    alerts_db_audit = audit_alerts_db()
    diagnostics = build_audit_diagnostics(signal_audit, signal_trades, portfolio, regime_walkforward)
    take_profit_audit = build_take_profit_audit(scored, cfg)

    portfolio_summary = {k: v for k, v in portfolio.items() if k != "trades"}

    summary: dict[str, Any] = {
        "config": asdict(cfg),
        "round_trip_cost_pct": round(cfg.round_trip_cost_pct, 4),
        "signal_audit": signal_audit,
        "take_profit_audit": take_profit_audit,
        "tier_evaluation": tier_evaluation,
        "execution_bias_comparison": bias_comparison,
        "portfolio": portfolio_summary,
        "regime_walkforward": regime_walkforward,
        "alerts_db_audit": alerts_db_audit,
        "diagnostics": diagnostics,
    }

    baseline_path = OUTPUTS_DIR / "independent_backtest_baseline.json"
    if compare_baseline and baseline_path.exists():
        with open(baseline_path, "r", encoding="utf-8") as f:
            before_snap = json.load(f)
        after_snap = _extract_baseline_snapshot(summary)
        summary["baseline_comparison"] = _build_baseline_comparison(before_snap, after_snap)

    if save:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        summary_path = OUTPUTS_DIR / "independent_backtest_summary.json"
        trades_path = OUTPUTS_DIR / "independent_backtest_trades.csv"
        equity_path = OUTPUTS_DIR / "independent_backtest_equity.csv"
        report_path = OUTPUTS_DIR / "independent_backtest_report.md"

        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

        all_trade_rows = signal_trades + portfolio.get("trades", [])
        trades_df = pd.DataFrame(all_trade_rows)
        trades_df.to_csv(trades_path, index=False, encoding="utf-8-sig")

        equity_df = pd.DataFrame(portfolio.get("equity_curve", []))
        equity_df.to_csv(equity_path, index=False, encoding="utf-8-sig")

        report_md = _render_markdown_report_vi(summary)
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_md)

    if save_as_baseline:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        snap = _extract_baseline_snapshot(summary)
        with open(baseline_path, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2, ensure_ascii=False)

    return summary
