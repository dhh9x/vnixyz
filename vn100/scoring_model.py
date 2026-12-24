"""Hybrid Rule + Calibrated Ensemble (Logistic + HistGBM) scoring engine & HOSE T+2.5 Backtester."""

from __future__ import annotations

import json
import pickle
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import RobustScaler

from vn100.config import (
    BOTTOM_MEDIUM_THRESHOLD,
    BOTTOM_STRONG_THRESHOLD,
    BOTTOM_WEAK_THRESHOLD,
    MIN_ADTV_20D_BN,
    MODELS_PATH,
    OUTPUTS_DIR,
    STRONG_COOLDOWN_SESSIONS,
    UPTREND_MEDIUM_THRESHOLD,
    UPTREND_STRONG_THRESHOLD,
    UPTREND_WEAK_THRESHOLD,
)

ML_FEATURES = [
    "rsi_14", "rsi_7", "stoch_k", "cci_20", "willr_14", "macd_hist_pct",
    "adx_14", "plus_di_14", "minus_di_14", "bb_pct_b", "bb_width", "bb_width_pct_rank_252d",
    "dist_ma20_pct", "dist_ma50_pct", "dist_ma200_pct", "ma20_slope_5d",
    "drawdown_60d_pct", "drawdown_252d_pct", "pos_in_20d_range", "atr_14_pct",
    "ret_1d", "ret_5d", "ret_20d", "rs_20d_vs_vnindex", "floor_hits_5d",
    "rsi_bull_div_flag", "hammer_flag",
    "vol_ratio_20d", "vol_dryup_5d_min", "mfi_14", "cmf_20", "obv_slope_10d",
    "vwap_20d_dist_pct", "foreign_net_val_5d", "foreign_net_pct_liq_5d",
    "deal_pct_total_val_5d", "order_imbalance_pct",
    "pe_pit", "pb_pit", "pe_pct_rank_3y", "pb_pct_rank_3y", "pe_rel_sector", "pb_rel_sector",
    "roe_pct", "roa_pct", "rev_yoy_pct", "profit_yoy_pct", "profit_accel_pct",
    "debt_equity", "is_profitable",
    "vnindex_rsi_14", "vnindex_drawdown_60d_pct", "vnindex_dist_ma50_pct",
    "mkt_pct_above_ma20", "mkt_pct_above_ma50", "mkt_pct_rsi_lt30",
    "usdvnd_chg_20d_pct", "dxy_chg_20d_pct", "us10y", "vix", "sbv_rate", "erp_pct",
    "insider_buy_15d", "dividend_event_15d",
]

_NON_STATIONARY_MACRO = {"us10y", "sbv_rate", "erp_pct", "vix", "dxy_chg_20d_pct", "usdvnd_chg_20d_pct"}
ML_FEATURES_UPTREND = [c for c in ML_FEATURES if c not in _NON_STATIONARY_MACRO]
_NEWS_STATIONARY_FEATURES: list[str] = []

ML_FEATURES_STATIONARY = [
    "cs_pe_pit", "cs_pb_pit", "cs_roe_over_pb", "cs_quality_value", "cs_profit_yoy_pct",
    "cs_rs_20d_vs_vnindex", "cs_rs_60d_vs_vnindex", "cs_cmf_20", "cs_obv_slope_10d",
    "cs_foreign_net_pct_liq_5d", "cs_rebound_low20_pct", "cs_bb_width_pct_rank_252d",
    "cs_dist_ma20_pct", "cs_atr_14_pct",
    "dist_ma20_atr", "dist_ma50_atr", "dist_ma200_atr", "ret_1d_atr", "ret_5d_atr", "ret_20d_atr",
    "ma20_slope_5d", "rs_20d_vs_vnindex", "rs_60d_vs_vnindex",
    "rebound_low20_pct", "dist_high20_pct", "di_spread", "rsi_14", "adx_14",
    "bb_width_pct_rank_252d", "drawdown_60d_pct", "drawdown_252d_pct",
    "vol_dryup_5d_min", "vol_up_pressure", "cmf_20", "mfi_14", "obv_slope_10d",
    "pe_pct_rank_3y", "pb_pct_rank_3y", "roe_pct", "profit_accel_clean", "is_profitable", "is_q_profitable",
    "breadth_thrust", "mkt_ma20_chg5d", "mkt_pct_above_ma50", "vnindex_dist_ma50_pct", "vnindex_drawdown_60d_pct",
    *_NEWS_STATIONARY_FEATURES,
]

ML_FEATURES_BOTTOM = [
    "cs_pe_pit", "cs_pb_pit", "cs_roe_over_pb", "cs_quality_value", "cs_profit_yoy_pct",
    "cs_rebound_low20_pct", "cs_cmf_20", "cs_obv_slope_10d", "cs_foreign_net_pct_liq_5d",
    "cs_atr_14_pct", "cs_dist_ma20_pct",
    "pe_rel_sector", "pb_rel_sector", "pe_pct_rank_3y", "pb_pct_rank_3y",
    "roe_pct", "profit_yoy_clean", "is_profitable", "is_q_profitable",
    "rsi_14", "rsi_7", "macd_hist_pct", "adx_14", "di_spread", "bb_pct_b", "bb_width_pct_rank_252d",
    "drawdown_60d_pct", "rebound_low20_pct", "dist_ma50_atr", "ma20_slope_5d",
    "vol_ratio_20d", "vol_dryup_5d_min", "cmf_20", "mfi_14", "obv_slope_10d",
    "rsi_bull_div_flag", "hammer_flag", "order_imbalance_pct",
    "breadth_thrust",
    *_NEWS_STATIONARY_FEATURES,
]

ML_FEATURES_CONVEX_MB = [
    "cs_pb_pit", "cs_pb_rel_sector", "cs_bv_yield_pct", "cs_pe_pit", "cs_roe_over_pb",
    "cs_profit_yoy_pct", "cs_turnaround_surge",
    "cs_rs_20d_vs_vnindex", "cs_rs_60d_vs_vnindex", "cs_rs_120d_vs_vnindex",
    "cs_cmf_20", "cs_obv_slope_10d", "cs_atr_14_pct",
    "pb_pct_rank_3y", "pe_pct_rank_3y", "pb_rel_sector", "bv_yield_pct", "earnings_yield_clean",
    "roe_pct", "profit_yoy_clean", "pqoq_clean", "rev_yoy_clean", "turnaround_surge",
    "is_profitable", "is_q_profitable",
    "drawdown_60d_pct", "drawdown_252d_pct", "drawdown_504d_pct", "dd_stab_252_60", "dd_stab_504_60",
    "prior_atr_min_20d", "prior_bb_squeeze_20d", "prior_bb_width_min_20d", "base_range_60d_pct",
    "breakout_60d_pct", "breakout_120d_pct", "dist_ma20_atr", "dist_ma50_atr", "dist_ma200_atr",
    "ma20_slope_5d", "ma50_slope_clean", "rs_20d_vs_vnindex", "rs_60d_vs_vnindex", "rs_120d_vs_vnindex",
    "vol_ratio_20d", "vol_thrust_5d", "pocket_pivots_10d", "vol_dryup_5d_min", "cmf_20", "obv_slope_10d", "mfi_14",
    "di_spread", "adx_14", "rsi_14",
]

ML_FEATURES_UP_PREC = list(
    dict.fromkeys(
        ML_FEATURES_STATIONARY
        + [
            "upper_wick_ratio",
            "body_pct_bar",
            "sec_rs_20d",
            "sec_pct_above_ma50",
            "stock_vs_sec_20d",
            "dist_days_20d",
            "prior_atr_min_20d",
        ]
    )
)

ML_FEATURES_BOT_PREC = list(
    dict.fromkeys(
        ML_FEATURES_BOTTOM
        + [
            "upper_wick_ratio",
            "sec_rs_20d",
            "sec_pct_above_ma50",
            "mkt_pct_above_ma50",
            "vnindex_dist_ma200_pct",
        ]
    )
)


def _col(df: pd.DataFrame, name: str, default: float = 0.0) -> pd.Series:
    """Safely extract a float Series from df, filling missing columns/NaNs with default."""
    if name in df.columns:
        return pd.to_numeric(df[name], errors="coerce").astype(float).fillna(default)
    return pd.Series(default, index=df.index, dtype=float)


def _col_raw(df: pd.DataFrame, name: str) -> pd.Series:
    """Extract float Series preserving NaNs (for cross-sectional ranking & imputation)."""
    if name in df.columns:
        return pd.to_numeric(df[name], errors="coerce").astype(float)
    return pd.Series(np.nan, index=df.index, dtype=float)


def _ramp_low(s: pd.Series, good: float, bad: float) -> pd.Series:
    """1.0 when s <= good, 0.0 when s >= bad, linear in between (NaN -> 0.35 neutral-low)."""
    out = (bad - s) / max(1e-9, bad - good)
    return out.clip(0.0, 1.0).fillna(0.35)


def _ramp_high(s: pd.Series, bad: float, good: float) -> pd.Series:
    """1.0 when s >= good, 0.0 when s <= bad, linear in between (NaN -> 0.35 neutral-low)."""
    out = (s - bad) / max(1e-9, good - bad)
    return out.clip(0.0, 1.0).fillna(0.35)


def _band(s: pd.Series, lo: float, hi: float) -> pd.Series:
    """1.0 inside [lo, hi], tapering smoothly outside."""
    mid = 0.5 * (lo + hi)
    half = max(1e-9, 0.5 * (hi - lo))
    dist = (s - mid).abs() - half
    return (1.0 - dist.clip(lower=0.0) / half).clip(0.0, 1.0).fillna(0.35)


def _add_quant_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal stationary ATR-scaled & same-date cross-sectional features.

    Safe across full multi-year panels, 45-day live scanner panels, and single-symbol/single-row inputs.
    """
    d = df.copy()
    c = _col_raw(d, "close")
    atr = _col_raw(d, "atr_14").replace(0.0, np.nan)
    atr_p = _col_raw(d, "atr_14_pct").replace(0.0, np.nan)

    d["dist_ma20_atr"] = ((c - _col_raw(d, "sma_20")) / atr).clip(-10.0, 10.0)
    d["dist_ma50_atr"] = ((c - _col_raw(d, "sma_50")) / atr).clip(-12.0, 12.0)
    d["dist_ma200_atr"] = ((c - _col_raw(d, "sma_200")) / atr).clip(-15.0, 15.0)
    d["ret_1d_atr"] = (_col_raw(d, "ret_1d") / atr_p).clip(-5.0, 5.0)
    d["ret_5d_atr"] = (_col_raw(d, "ret_5d") / (atr_p * np.sqrt(5.0))).clip(-6.0, 6.0)
    d["ret_20d_atr"] = (_col_raw(d, "ret_20d") / (atr_p * np.sqrt(20.0))).clip(-6.0, 6.0)

    low20 = _col_raw(d, "low_20d_prev").replace(0.0, np.nan)
    high20 = _col_raw(d, "high_20d_prev").replace(0.0, np.nan)
    d["rebound_low20_pct"] = ((c / low20 - 1.0) * 100.0).clip(-20.0, 60.0)
    d["dist_high20_pct"] = ((c / high20 - 1.0) * 100.0).clip(-40.0, 20.0)
    d["di_spread"] = (_col_raw(d, "plus_di_14") - _col_raw(d, "minus_di_14")).clip(-60.0, 60.0)

    pb_safe = _col_raw(d, "pb_pit").clip(lower=0.25)
    d["roe_over_pb"] = (_col_raw(d, "roe_pct") / pb_safe).clip(-30.0, 60.0)
    d["bv_yield_pct"] = (100.0 / pb_safe).clip(0.0, 250.0)
    d["earnings_yield_clean"] = _col_raw(d, "earnings_yield_pct").clip(0.0, 25.0)
    # Winsorize YoY/QoQ/accel outliers from low-base recoveries (e.g., +227%..+500%)
    d["profit_yoy_clean"] = _col_raw(d, "profit_yoy_pct").clip(-80.0, 120.0)
    d["profit_accel_clean"] = _col_raw(d, "profit_accel_pct").clip(-80.0, 100.0)
    d["pqoq_clean"] = _col_raw(d, "profit_qoq_pct").clip(-80.0, 200.0)
    d["rev_yoy_clean"] = _col_raw(d, "rev_yoy_pct").clip(-60.0, 120.0)
    if "q_profit" in d.columns:
        qp = _col_raw(d, "q_profit")
        d["is_q_profitable"] = np.where(qp.notna(), (qp > 0.0).astype(float), _col(d, "is_profitable", 0.5))
    else:
        d["is_q_profitable"] = _col(d, "is_profitable", 0.5)

    q_pos = (d["is_q_profitable"] > 0.5).astype(float)
    d["turnaround_surge"] = q_pos * (
        0.45 * np.clip(_col(d, "pqoq_clean", 0.0) / 100.0, 0.0, 1.5)
        + 0.35 * np.clip(_col(d, "profit_yoy_clean", 0.0) / 100.0, 0.0, 1.2)
        + 0.20 * np.clip(_col(d, "rev_yoy_clean", 0.0) / 60.0, 0.0, 1.2)
    )
    dd60 = _col_raw(d, "drawdown_60d_pct")
    dd252 = _col_raw(d, "drawdown_252d_pct")
    dd504 = _col_raw(d, "drawdown_504d_pct").combine_first(dd252)
    d["dd_stab_252_60"] = (dd60 - dd252).clip(-10.0, 80.0)
    d["dd_stab_504_60"] = (dd60 - dd504).clip(-10.0, 85.0)
    d["ma50_slope_clean"] = _col_raw(d, "ma50_slope_5d").clip(-8.0, 8.0)

    d["breadth_thrust"] = (_col(d, "mkt_pct_above_ma20", 50.0) - _col(d, "mkt_pct_above_ma50", 50.0)).clip(-50.0, 50.0)
    d["vol_up_pressure"] = (_col_raw(d, "vol_ratio_20d") * (_col(d, "close_pos_in_bar", 0.5) - 0.5) * 2.0).clip(-5.0, 5.0)

    # Causal 5-session market breadth change computed on deduplicated dates (never peeks forward)
    if "date" in d.columns and "mkt_pct_above_ma20" in d.columns and len(d) > 1:
        dt_norm = pd.to_datetime(d["date"]).dt.normalize()
        b_ser = (
            pd.DataFrame({"_dt": dt_norm, "_m20": _col(d, "mkt_pct_above_ma20", 50.0)})
            .drop_duplicates("_dt")
            .sort_values("_dt")
        )
        b_ser["_chg5"] = (b_ser["_m20"] - b_ser["_m20"].shift(5)).fillna(0.0)
        chg_map = b_ser.set_index("_dt")["_chg5"]
        d["mkt_ma20_chg5d"] = dt_norm.map(chg_map).fillna(0.0).astype(float)
    else:
        d["mkt_ma20_chg5d"] = 0.0

    # Same-date cross-sectional percentile ranks (fallback 0.5 when <5 symbols on date)
    cs_specs = [
        ("pe_pit", False),
        ("pb_pit", False),
        ("pb_rel_sector", False),
        ("bv_yield_pct", True),
        ("roe_over_pb", True),
        ("rs_20d_vs_vnindex", True),
        ("rs_60d_vs_vnindex", True),
        ("rs_120d_vs_vnindex", True),
        ("cmf_20", True),
        ("obv_slope_10d", True),
        ("foreign_net_pct_liq_5d", True),
        ("rebound_low20_pct", True),
        ("atr_14_pct", True),
        ("bb_width_pct_rank_252d", True),
        ("profit_yoy_clean", True),
        ("turnaround_surge", True),
        ("dist_ma20_pct", True),
        ("sec_news_sent_15d", True),
    ]
    if "date" in d.columns and "symbol" in d.columns and len(d) > 1:
        dt_key = pd.to_datetime(d["date"]).dt.normalize()
        n_per_date = d.groupby(dt_key)["symbol"].transform("count")
        multi_sym = n_per_date >= 5
        for col, asc in cs_specs:
            vals = _col_raw(d, col)
            ranked = vals.groupby(dt_key).rank(pct=True, ascending=asc)
            out_name = "cs_profit_yoy_pct" if col == "profit_yoy_clean" else f"cs_{col}"
            d[out_name] = np.where(multi_sym & ranked.notna(), ranked, 0.5)
    else:
        for col, _ in cs_specs:
            out_name = "cs_profit_yoy_pct" if col == "profit_yoy_clean" else f"cs_{col}"
            d[out_name] = 0.5

    d["cs_quality_value"] = 0.5 * d["cs_roe_over_pb"] + 0.5 * d["cs_pe_pit"]

    # Same-bar candle structure & causal cross-sectional sector RS (45d slice parity safe)
    o_raw = _col_raw(d, "open")
    h_raw = _col_raw(d, "high")
    l_raw = _col_raw(d, "low")
    rng = (h_raw - l_raw).replace(0.0, np.nan)
    d["upper_wick_ratio"] = ((h_raw - np.maximum(o_raw, c)) / rng).fillna(0.0).clip(0.0, 1.0)
    d["body_pct_bar"] = ((c - o_raw) / rng).fillna(0.0).clip(-1.0, 1.0)

    if {"date", "symbol", "sector"}.issubset(d.columns) and len(d) > 1:
        dt_key = pd.to_datetime(d["date"]).dt.normalize()
        n_per_date = d.groupby(dt_key)["symbol"].transform("count")
        multi_sym = n_per_date >= 5
        d["_ab50_tmp"] = (c > _col_raw(d, "sma_50")).astype(float)
        sec_ret20 = d.groupby([dt_key, "sector"])["ret_20d"].transform("median")
        sec_ab50 = d.groupby([dt_key, "sector"])["_ab50_tmp"].transform("mean") * 100.0
        d = d.drop(columns=["_ab50_tmp"])
        vni_r20 = _col(d, "vnindex_ret_20d", 0.0)
        d["sec_rs_20d"] = np.where(multi_sym, (sec_ret20 - vni_r20).fillna(0.0), 0.0)
        d["sec_pct_above_ma50"] = np.where(multi_sym, sec_ab50.fillna(50.0), 50.0)
        d["stock_vs_sec_20d"] = np.where(multi_sym, (_col(d, "ret_20d", 0.0) - sec_ret20).fillna(0.0), 0.0)
    else:
        d["sec_rs_20d"] = 0.0
        d["sec_pct_above_ma50"] = 50.0
        d["stock_vs_sec_20d"] = 0.0
    return d


def compute_trade_plan(df: pd.DataFrame) -> pd.DataFrame:
    """Attach raw-VND-scaled buy zone, stop loss, targets, trail trigger, and R:R ratio."""
    out = df.copy()
    close = out["close"].astype(float)
    close_raw = out["close_raw"].astype(float) if "close_raw" in out.columns else close
    px = close_raw.where(close_raw > 0.0, close)
    raw_factor = np.where((close > 0.0) & (px > 0.0), px / close, 1.0)

    atr_adj = out["atr_14"].astype(float) if "atr_14" in out.columns else close * 0.025
    atr_raw = (atr_adj * raw_factor).fillna(px * 0.025)
    low20_adj = out["low_20d_prev"].astype(float) if "low_20d_prev" in out.columns else close * 0.94
    low20_raw = (low20_adj * raw_factor).fillna(px * 0.94)

    sig = out["action_signal"].astype(str) if "action_signal" in out.columns else pd.Series("NEUTRAL", index=out.index)
    is_bottom = sig.isin(["BOTTOM_STRONG", "BOTTOM_MEDIUM", "BOTTOM_WEAK", "STRONG_BOTTOM_ZONE", "WATCH_BOTTOM_ZONE"])
    is_up_strong = sig.isin(["UPTREND_STRONG", "STRONG_UPTREND_BUY"])

    # Adaptive convex target expansion ONLY on UPTREND_STRONG when explicit convex features exist
    # (preserves exact legacy bounds on minimal synthetic unit-test panels and BOTTOM_STRONG Stage-1 rebounds)
    has_convex_cols = ("ml_multibagger_prob" in out.columns) and ("pb_pit" in out.columns)
    if has_convex_cols:
        is_convex_up = is_up_strong & (
            (_col(out, "ml_multibagger_prob", 0.0) >= 0.22)
            | (_col(out, "dist_ma20_pct", 0.0) > 5.0)
            | ((_col(out, "pb_pit", 3.0) <= 1.50) & (_col(out, "vol_thrust_5d", 0.0) >= 1.8))
        )
    else:
        is_convex_up = pd.Series(False, index=out.index)

    stop_bottom = np.minimum(np.maximum(px * 0.915, px - 2.3 * atr_raw), px * 0.945)
    stop_uptrend_base = np.minimum(
        np.maximum(px * 0.920, np.minimum(low20_raw * 0.99, px - 2.2 * atr_raw)),
        px * 0.945,
    )
    stop_uptrend_s2 = np.minimum(np.maximum(px * 0.920, px - 2.35 * atr_raw), px * 0.942)
    stop = np.where(is_bottom, stop_bottom, np.where(is_convex_up, stop_uptrend_s2, stop_uptrend_base))

    risk = np.maximum(px * 0.03, px - stop)
    t1_mult = np.where(is_convex_up, 3.20, np.where(is_bottom, 1.75, 1.85))
    t2_mult = np.where(is_convex_up, 4.80, np.where(is_bottom, 2.90, 3.10))
    t1 = px + t1_mult * risk
    t2 = px + t2_mult * risk
    trail = np.where(is_bottom, px + 1.15 * risk, px + 1.20 * risk)

    use_vnd_round = px >= 1000.0

    def _round_px(arr: Any) -> pd.Series:
        s = pd.Series(arr, index=out.index, dtype=float)
        return pd.Series(np.where(use_vnd_round, s.round(-1), s.round(3)), index=out.index)

    out["buy_zone_low"] = _round_px(px * 0.985)
    out["buy_zone_high"] = _round_px(px * 1.015)
    out["stop_loss"] = _round_px(stop)
    out["target_1"] = _round_px(t1)
    out["target_2"] = _round_px(t2)
    out["trail_trigger"] = _round_px(trail)
    out["rr_ratio"] = ((out["target_1"] - px) / np.maximum(1e-9, risk)).round(2)
    return out


def compute_rule_subscores(df: pd.DataFrame) -> pd.DataFrame:
    """Compute transparent 0-100 sub-scores across 4 pillars for Bottom Zone & Uptrend Buy."""
    feat = df if "turnaround_surge" in df.columns else _add_quant_features(df)
    out = pd.DataFrame(index=df.index)

    # --- BOTTOM ZONE SUB-SCORES (0-100) ---
    turn_candle = np.maximum(_col(feat, "hammer_flag", 0.0), _col(feat, "bullish_engulfing_flag", 0.0))
    turn_bar = ((_col(feat, "ret_1d", 0.0) > 0.0) & (_col(feat, "close_pos_in_bar", 0.5) >= 0.50)).astype(float) * 0.85
    dd504_eff = _col_raw(feat, "drawdown_504d_pct").combine_first(_col_raw(feat, "drawdown_252d_pct")).fillna(0.0)
    flat_coil_score = (
        _ramp_low(dd504_eff, -42.0, -20.0)
        * _ramp_low(_col(feat, "atr_14_pct", 2.5), 1.25, 2.0)
        * _band(_col(feat, "drawdown_60d_pct", 0.0), -12.0, -3.5)
    )
    dd60_score = np.maximum(_band(_col(feat, "drawdown_60d_pct", 0.0), -26.0, -9.0), 0.90 * flat_coil_score)
    b_tech = (
        0.18 * _ramp_low(_col(feat, "rsi_14", 50.0), 30.0, 46.0)
        + 0.20 * dd60_score
        + 0.16 * _ramp_high(_col(feat, "drawdown_252d_pct", 0.0), -52.0, -15.0)
        + 0.16 * _ramp_low(_col(feat, "atr_14_pct", 2.5), 1.8, 4.0)
        + 0.12 * _ramp_low(_col(feat, "bb_pct_b", 0.5), 0.05, 0.45)
        + 0.10 * np.maximum(_col(feat, "rsi_bull_div_flag", 0.0), _col(feat, "obv_bull_div_flag", 0.0))
        + 0.08 * np.maximum(turn_candle, turn_bar)
    ) * 100.0

    b_flow = (
        0.22 * _ramp_low(_col(feat, "mfi_14", 50.0), 25.0, 50.0)
        + 0.20 * np.maximum(_ramp_low(_col(feat, "vol_dryup_5d_min", 1.0), 0.45, 0.90), _col(feat, "selling_climax_flag", 0.0))
        + 0.20 * _ramp_high(_col(feat, "foreign_net_val_5d", 0.0), -5.0, 15.0)
        + 0.18 * _ramp_high(_col(feat, "cmf_20", 0.0), -0.10, 0.12)
        + 0.10 * _col(feat, "obv_bull_div_flag", 0.0)
        + 0.10 * _ramp_high(_col(feat, "order_imbalance_pct", 0.0), -10.0, 12.0)
    ) * 100.0

    q_loss = (
        (_col_raw(feat, "q_profit") <= 0.0).fillna(False)
        if "q_profit" in feat.columns
        else pd.Series(False, index=feat.index)
    )
    severe_decay = (_col(feat, "profit_yoy_pct", 0.0) < -35.0) & (_col(feat, "profit_qoq_pct", 0.0) < -25.0)

    b_roe_or_turn = np.maximum(
        _ramp_high(_col(feat, "roe_pct", 10.0), 6.0, 18.0),
        0.85 * _ramp_high(_col(feat, "turnaround_surge", 0.0), 0.20, 0.85),
    )
    b_fund = (
        0.30 * _ramp_low(_col(feat, "pb_pct_rank_3y", 0.5), 0.15, 0.55)
        + 0.22 * _ramp_low(_col(feat, "pe_pct_rank_3y", 0.5), 0.15, 0.60)
        + 0.14 * _ramp_low(_col(feat, "pb_rel_sector", 1.0), 0.75, 1.25)
        + 0.14 * b_roe_or_turn
        + 0.10 * _col(feat, "is_profitable", 0.5)
        + 0.10 * _col(feat, "is_q_profitable", 0.5)
    ) * 100.0
    b_fund = np.where(q_loss, b_fund * 0.35, np.where(severe_decay, b_fund * 0.50, b_fund))

    b_macro = (
        0.28 * _ramp_low(_col(feat, "mkt_pct_above_ma50", 50.0), 20.0, 60.0)
        + 0.24 * _ramp_high(_col(feat, "breadth_thrust", 0.0), -8.0, 8.0)
        + 0.20 * _ramp_high(_col(feat, "erp_pct", 2.0), 0.5, 4.0)
        + 0.16 * _ramp_high(_col(feat, "vnindex_dist_ma200_pct", 0.0), -8.0, 4.0)
        + 0.12 * np.minimum(
            1.0,
            (_col(feat, "insider_buy_15d", 0.0) > 0).astype(float)
            + 0.5 * (_col(feat, "dividend_event_15d", 0.0) > 0).astype(float),
        )
    ) * 100.0

    out["bottom_tech"] = b_tech.clip(0.0, 100.0)
    out["bottom_flow"] = b_flow.clip(0.0, 100.0)
    out["bottom_fund"] = b_fund.clip(0.0, 100.0)
    out["bottom_macro"] = b_macro.clip(0.0, 100.0)
    out["bottom_rule_score"] = (
        0.30 * out["bottom_tech"]
        + 0.25 * out["bottom_flow"]
        + 0.28 * out["bottom_fund"]
        + 0.17 * out["bottom_macro"]
    )

    # --- UPTREND BUY SUB-SCORES (0-100) ---
    above_ma20 = (_col(feat, "close", 0.0) > _col(feat, "sma_20", 0.0)).astype(float)
    sma20_gt_sma50 = (_col(feat, "sma_20", 0.0) > _col(feat, "sma_50", 0.0)).astype(float)
    p_atr = _col_raw(feat, "prior_atr_min_20d").combine_first(_col_raw(feat, "atr_14_pct")).fillna(2.5)
    eff_atr = np.minimum(_col(feat, "atr_14_pct", 2.5), p_atr * 1.15)
    is_tight_base = (
        (p_atr <= 2.60)
        & (_col(feat, "base_range_60d_pct", 50.0) <= 36.0)
        & (_col(feat, "ret_60d_prev5", 30.0) <= 22.0)
        & (_col(feat, "vol_thrust_5d", 1.0) >= 1.8)
    ).astype(float)
    dma20_score = np.maximum(
        _band(_col(feat, "dist_ma20_pct", 2.0), 0.5, 5.5),
        0.88 * is_tight_base * _band(_col(feat, "dist_ma20_pct", 2.0), 4.5, 20.5),
    )
    rsi_score = np.maximum(
        _band(_col(feat, "rsi_14", 55.0), 50.0, 66.0),
        0.85 * is_tight_base * _band(_col(feat, "rsi_14", 55.0), 62.0, 78.0),
    )
    u_tech = (
        0.12 * above_ma20
        + 0.10 * sma20_gt_sma50
        + 0.10 * _ramp_high(_col(feat, "ma20_slope_5d", 0.0), -0.5, 2.5)
        + 0.10 * _ramp_high(_col(feat, "rs_20d_vs_vnindex", 0.0), -2.0, 8.0)
        + 0.08 * _ramp_high(_col(feat, "rs_60d_vs_vnindex", 0.0), -3.0, 14.0)
        + 0.16 * _ramp_low(eff_atr, 1.6, 3.8)
        + 0.12 * dma20_score
        + 0.12 * rsi_score
        + 0.10 * _ramp_high(_col(feat, "macd_hist_pct", 0.0), -0.05, 0.45)
    ) * 100.0

    vol_flow_score = np.maximum(
        _ramp_high(_col(feat, "vol_ratio_20d", 1.0), 0.9, 1.9),
        0.85 * _ramp_high(_col(feat, "vol_thrust_5d", 1.0), 1.7, 3.6),
    )
    u_flow = (
        0.28 * _ramp_high(_col(feat, "cmf_20", 0.0), -0.02, 0.18)
        + 0.24 * _ramp_high(_col(feat, "obv_slope_10d", 0.0), 0.0, 0.25)
        + 0.18 * vol_flow_score
        + 0.10 * _col(feat, "pocket_pivot_flag", 0.0)
        + 0.10 * _ramp_high(_col(feat, "foreign_net_val_5d", 0.0), -2.0, 20.0)
        + 0.10 * _ramp_high(_col(feat, "order_imbalance_pct", 0.0), -5.0, 15.0)
    ) * 100.0

    is_garp_compounder = (
        (_col(feat, "is_profitable", 0.0) >= 0.9)
        & (_col(feat, "is_q_profitable", 0.0) > 0.5)
        & (_col(feat, "roe_pct", 0.0) >= 18.0)
        & (_col(feat, "rev_yoy_clean", 0.0) >= 10.0)
        & (_col(feat, "profit_yoy_clean", 0.0) >= 10.0)
    ).astype(float)
    garp_val_support = (
        0.90
        * is_garp_compounder
        * _ramp_low(_col(feat, "pe_pit", 20.0), 15.0, 29.0)
        * _ramp_low(_col(feat, "pe_pct_rank_3y", 0.5), 0.70, 0.96)
    )
    val_pe_or_pb = np.maximum.reduce([
        _ramp_low(_col(feat, "pe_pit", 15.0), 8.0, 26.0),
        0.90 * _ramp_low(_col(feat, "pb_pit", 2.0), 0.90, 1.65),
        garp_val_support,
    ])
    roe_or_turn = np.maximum(
        _ramp_high(_col(feat, "roe_pct", 10.0), 8.0, 22.0),
        0.92 * _ramp_high(_col(feat, "turnaround_surge", 0.0), 0.15, 0.85),
    )
    growth_yoy_or_qoq = np.maximum(
        _ramp_high(_col(feat, "profit_yoy_clean", 0.0), -5.0, 35.0),
        0.90 * _ramp_high(_col(feat, "pqoq_clean", 0.0), 5.0, 75.0),
    )
    accel_or_steady = np.maximum(
        _ramp_high(_col(feat, "profit_accel_clean", 0.0), -10.0, 25.0),
        0.90 * is_garp_compounder * _ramp_high(_col(feat, "rev_yoy_clean", 0.0), 8.0, 22.0),
    )
    u_fund = (
        0.15 * _col(feat, "is_profitable", 0.5)
        + 0.15 * _col(feat, "is_q_profitable", 0.5)
        + 0.24 * roe_or_turn
        + 0.20 * val_pe_or_pb
        + 0.16 * growth_yoy_or_qoq
        + 0.10 * accel_or_steady
    ) * 100.0
    u_fund = np.where(q_loss, u_fund * 0.30, np.where(severe_decay, u_fund * 0.45, u_fund))

    u_macro = (
        0.36 * _ramp_high(_col(feat, "breadth_thrust", 0.0), -2.0, 8.0)
        + 0.22 * _ramp_high(_col(feat, "mkt_pct_above_ma50", 50.0), 30.0, 75.0)
        + 0.20 * _ramp_high(_col(feat, "vnindex_dist_ma50_pct", 0.0), -2.0, 3.0)
        + 0.12 * _ramp_high(_col(feat, "sp500_ret_20d_pct", 0.0), -4.0, 4.0)
        + 0.10 * np.minimum(
            1.0,
            (_col(feat, "positive_news_15d", 0.0) > 0).astype(float)
            + 0.6 * (_col(feat, "insider_buy_15d", 0.0) > 0).astype(float),
        )
    ) * 100.0

    out["uptrend_tech"] = u_tech.clip(0.0, 100.0)
    out["uptrend_flow"] = u_flow.clip(0.0, 100.0)
    out["uptrend_fund"] = u_fund.clip(0.0, 100.0)
    out["uptrend_macro"] = u_macro.clip(0.0, 100.0)
    out["uptrend_rule_score"] = (
        0.34 * out["uptrend_tech"]
        + 0.26 * out["uptrend_flow"]
        + 0.22 * out["uptrend_fund"]
        + 0.18 * out["uptrend_macro"]
    )
    return out


def _compute_next_open_targets(
    df: pd.DataFrame,
    tp_pct: float,
    sl_pct: float = -7.5,
    max_bars: int = 35,
    max_target_date: pd.Timestamp | None = None,
) -> np.ndarray:
    """Compute causal T+1 open entry path labels respecting HOSE T+2.5 (earliest exit i+4)."""
    res = np.full(len(df), np.nan)
    for _, idx in df.groupby("symbol", sort=False).groups.items():
        pos = np.asarray(list(idx), dtype=int)
        dates = df.loc[pos, "date"].to_numpy()
        o = df.loc[pos, "open"].to_numpy(dtype=float)
        h = df.loc[pos, "high"].to_numpy(dtype=float)
        l = df.loc[pos, "low"].to_numpy(dtype=float)
        n = len(pos)
        for i in range(n):
            e_idx = i + 1
            if e_idx + max_bars >= n:
                continue
            if max_target_date is not None and pd.Timestamp(dates[e_idx + max_bars]) > max_target_date:
                continue
            ep = o[e_idx]
            if not np.isfinite(ep) or ep <= 0.0:
                continue
            hit = 0.0
            for j in range(e_idx + 3, min(n, e_idx + max_bars + 1)):
                if (o[j] / ep - 1.0) * 100.0 <= sl_pct or (l[j] / ep - 1.0) * 100.0 <= sl_pct:
                    hit = 0.0
                    break
                if (h[j] / ep - 1.0) * 100.0 >= tp_pct:
                    hit = 1.0
                    break
            res[pos[i]] = hit
    return res


def _compute_precision_targets(
    df: pd.DataFrame,
    tp_pct: float,
    sl_pct: float,
    max_bars: int,
    max_target_date: pd.Timestamp | None = None,
) -> np.ndarray:
    """Compute causal HOSE T+2.5 precision barrier labels (rejects T+0..T+2 stop breaches)."""
    res = np.full(len(df), np.nan, dtype=np.float64)
    max_ns = max_target_date.value if max_target_date is not None else None
    for _, grp in df.groupby("symbol", sort=False):
        pos = grp.index.to_numpy(dtype=int)
        dates_ns = pd.to_datetime(grp["date"]).to_numpy(dtype="datetime64[ns]").astype(np.int64)
        o = grp["open"].to_numpy(dtype=np.float64)
        h = grp["high"].to_numpy(dtype=np.float64)
        l = grp["low"].to_numpy(dtype=np.float64)
        n = len(pos)
        for i in range(n):
            e = i + 1
            if e + max_bars >= n:
                continue
            if max_ns is not None and dates_ns[e + max_bars] > max_ns:
                continue
            ep = o[e]
            if not np.isfinite(ep) or ep <= 0.0:
                continue
            if (np.min(l[e : e + 3]) / ep - 1.0) * 100.0 <= sl_pct:
                res[pos[i]] = 0.0
                continue
            hit = 0.0
            for j in range(e + 3, e + max_bars + 1):
                if (o[j] / ep - 1.0) * 100.0 <= sl_pct or (l[j] / ep - 1.0) * 100.0 <= sl_pct:
                    hit = 0.0
                    break
                if (h[j] / ep - 1.0) * 100.0 >= tp_pct:
                    hit = 1.0
                    break
            res[pos[i]] = hit
    return res


def _compute_fwd_returns(df: pd.DataFrame, horizon: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """Compute per-symbol forward return (%) from next open to close[t+horizon+1] and end date."""
    g = df.groupby("symbol", sort=False)
    entry = g["open"].shift(-1).astype(float)
    exit_ = g["close"].shift(-(horizon + 1)).astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        fwd = np.where((entry > 0) & np.isfinite(entry) & np.isfinite(exit_), (exit_ / entry - 1.0) * 100.0, np.nan)
    end_dates = g["date"].shift(-(horizon + 1)).to_numpy(dtype="datetime64[ns]")
    return fwd.astype(float), end_dates


def compute_daily_rank_ic(
    dates: pd.Series | np.ndarray,
    scores: pd.Series | np.ndarray,
    fwd_rets: pd.Series | np.ndarray,
    min_cs: int = 10,
) -> dict[str, Any]:
    """Compute daily cross-sectional Spearman rank IC (mean, ICIR, % days > 0, top-10% spread)."""
    d = pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "s": np.asarray(scores, dtype=float),
            "r": np.asarray(fwd_rets, dtype=float),
        }
    )
    d = d.replace([np.inf, -np.inf], np.nan).dropna()
    if d.empty:
        return {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0}
    counts = d.groupby("date")["s"].transform("size")
    d = d.loc[counts >= min_cs].copy()
    if d.empty:
        return {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0}
    g = d.groupby("date")
    rs = g["s"].rank(method="average")
    rr = g["r"].rank(method="average")
    rs_c = rs - rs.groupby(d["date"]).transform("mean")
    rr_c = rr - rr.groupby(d["date"]).transform("mean")
    num = (rs_c * rr_c).groupby(d["date"]).sum()
    den = np.sqrt((rs_c * rs_c).groupby(d["date"]).sum() * (rr_c * rr_c).groupby(d["date"]).sum())
    ics = (num / den.where(den > 1e-12)).dropna()
    if ics.empty:
        return {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0}
    q = g["s"].rank(pct=True)
    top_mean = d.loc[q >= 0.90].groupby("date")["r"].mean()
    univ_mean = g["r"].mean()
    spreads = (top_mean - univ_mean).dropna()
    ic_mean = float(ics.mean())
    ic_std = float(ics.std(ddof=1)) if len(ics) > 1 else float("nan")
    icir = float(ic_mean / ic_std) if np.isfinite(ic_std) and ic_std > 1e-12 else 0.0
    return {
        "ic_mean": round(ic_mean, 5),
        "icir": round(icir, 4),
        "ic_pos_pct": round(float((ics > 0.0).mean() * 100.0), 2),
        "top10_spread_pp": round(float(spreads.mean()), 4) if not spreads.empty else None,
        "n_days": int(len(ics)),
    }


def _compute_xs_top_targets(
    df: pd.DataFrame,
    valid_mask: pd.Series | np.ndarray,
    horizon: int = 20,
    top_pct: float = 0.70,
    max_end_date: pd.Timestamp | None = None,
) -> np.ndarray:
    """Cross-sectional top-fraction forward return label within valid universe per day (causal purge)."""
    fwd, fwd_end = _compute_fwd_returns(df, horizon=horizon)
    ok = np.asarray(valid_mask, dtype=bool) & np.isfinite(fwd)
    if max_end_date is not None:
        ok = ok & (fwd_end <= np.datetime64(max_end_date))
    s = pd.Series(np.where(ok, fwd, np.nan), index=df.index)
    rk = s.groupby(df["date"]).rank(pct=True)
    return np.where(ok & rk.notna().to_numpy(), (rk.to_numpy() >= top_pct).astype(float), np.nan)


def _cs_rank_pct(values: np.ndarray, dates: pd.Series | np.ndarray, min_cs: int = 10) -> np.ndarray:
    """Per-day cross-sectional percentile rank in (0, 1]; falls back to raw values on tiny cross-sections."""
    v = np.asarray(values, dtype=float)
    d = pd.Series(pd.to_datetime(dates)).reset_index(drop=True)
    s = pd.Series(v, index=d.index)
    cnt = s.groupby(d).transform("count")
    rk = s.groupby(d).rank(pct=True)
    return np.where(cnt.to_numpy() >= min_cs, rk.to_numpy(dtype=float), v)


def _cs_residualize_atr(
    scores: np.ndarray,
    atr: np.ndarray,
    dates: pd.Series | np.ndarray,
    min_cs: int = 10,
) -> np.ndarray:
    """Causal same-day cross-sectional OLS residualization of score against atr_14_pct, ranked to (0, 1]."""
    s_all = np.asarray(scores, dtype=float)
    a_all = np.asarray(atr, dtype=float)
    d_arr = pd.to_datetime(dates).to_numpy()
    out = s_all.copy()
    tmp = pd.DataFrame({"d": d_arr, "s": s_all, "a": a_all})
    for _, grp in tmp.groupby("d", sort=False):
        idx = grp.index.to_numpy()
        sv = grp["s"].to_numpy()
        av = grp["a"].to_numpy()
        ok = np.isfinite(sv) & np.isfinite(av)
        if int(ok.sum()) < min_cs:
            continue
        sa, aa = sv[ok], av[ok]
        ac = aa - aa.mean()
        denom = float((ac * ac).sum())
        resid = (sa - sa.mean()) - (float((ac * (sa - sa.mean())).sum()) / denom) * ac if denom > 1e-12 else (sa - sa.mean())
        out[idx[ok]] = pd.Series(resid).rank(pct=True).to_numpy(dtype=float)
    return out


def _combine_vol_neutral(
    p_abs: np.ndarray,
    p_xs: np.ndarray,
    atr: np.ndarray,
    dates: pd.Series | np.ndarray,
    min_cs: int = 10,
) -> np.ndarray:
    """Variant (c): rank-average of abs-barrier and xs-top30% probs, ATR-residualized per day."""
    d_arr = pd.to_datetime(dates)
    cnt = pd.Series(p_abs).groupby(d_arr.reset_index(drop=True)).transform("count").to_numpy()
    raw_avg = 0.5 * np.asarray(p_abs, dtype=float) + 0.5 * np.asarray(p_xs, dtype=float)
    blend = 0.5 * _cs_rank_pct(p_abs, d_arr, min_cs=min_cs) + 0.5 * _cs_rank_pct(p_xs, d_arr, min_cs=min_cs)
    resid = _cs_residualize_atr(blend, atr, d_arr, min_cs=min_cs)
    return np.where(cnt >= min_cs, resid, raw_avg)


def _compute_cs_corr_atr(
    dates: pd.Series | np.ndarray,
    scores: np.ndarray,
    atr: np.ndarray,
    min_cs: int = 10,
) -> float | None:
    """Mean daily cross-sectional Spearman correlation between score and atr_14_pct."""
    d = pd.DataFrame(
        {
            "d": pd.to_datetime(dates).to_numpy(),
            "s": np.asarray(scores, dtype=float),
            "a": np.asarray(atr, dtype=float),
        }
    ).replace([np.inf, -np.inf], np.nan).dropna()
    if d.empty:
        return None
    cnt = d.groupby("d")["s"].transform("size")
    d = d.loc[cnt >= min_cs]
    if d.empty:
        return None
    rs = d.groupby("d")["s"].rank(method="average")
    ra = d.groupby("d")["a"].rank(method="average")
    rs_c = rs - rs.groupby(d["d"]).transform("mean")
    ra_c = ra - ra.groupby(d["d"]).transform("mean")
    num = (rs_c * ra_c).groupby(d["d"]).sum()
    den = np.sqrt((rs_c * rs_c).groupby(d["d"]).sum() * (ra_c * ra_c).groupby(d["d"]).sum())
    vals = (num / den.where(den > 1e-12)).dropna()
    return round(float(vals.mean()), 4) if not vals.empty else None


def _fit_ensemble(
    X_tr: pd.DataFrame,
    y_tr: np.ndarray,
    min_leaf: int = 500,
    l2_reg: float = 40.0,
) -> tuple[Pipeline, HistGradientBoostingClassifier]:
    """Fit regularized Logistic + shallow HistGBM ensemble for cross-regime stability."""
    lr = Pipeline([
        ("imp", SimpleImputer(strategy="median")),
        ("sc", RobustScaler()),
        ("clf", LogisticRegression(C=0.01, max_iter=500)),
    ])
    gb = HistGradientBoostingClassifier(
        max_depth=2,
        max_iter=70,
        min_samples_leaf=min_leaf,
        l2_regularization=l2_reg,
        learning_rate=0.03,
        max_features=0.5,
        random_state=42,
    )
    lr.fit(X_tr, y_tr)
    gb.fit(X_tr, y_tr)
    return lr, gb


def _predict_ensemble(
    lr: Pipeline,
    gb: HistGradientBoostingClassifier,
    X: pd.DataFrame,
    lr_weight: float = 0.65,
) -> np.ndarray:
    p_lr = lr.predict_proba(X)[:, 1]
    p_gb = gb.predict_proba(X)[:, 1]
    return lr_weight * p_lr + (1.0 - lr_weight) * p_gb


def train_hybrid_models(
    panel_with_fwd: pd.DataFrame,
    bottoms_df: pd.DataFrame,
    split_date: str = "2024-12-31",
) -> dict[str, Any]:
    """Train causal LR+HistGBM ensembles strictly <= split_date with Purged CV validation."""
    del bottoms_df
    p = panel_with_fwd.sort_values(["symbol", "date"]).reset_index(drop=True).copy()
    p["date"] = pd.to_datetime(p["date"])
    p = _add_quant_features(p)
    sub_df = compute_rule_subscores(p)
    for col in sub_df.columns:
        p[col] = sub_df[col]

    split_ts = pd.Timestamp(split_date)
    y_bot_train = _compute_next_open_targets(p, tp_pct=12.0, sl_pct=-7.5, max_bars=35, max_target_date=split_ts)
    y_up_train = _compute_next_open_targets(p, tp_pct=13.0, sl_pct=-7.5, max_bars=35, max_target_date=split_ts)
    y_mb_train = _compute_next_open_targets(p, tp_pct=45.0, sl_pct=-13.0, max_bars=110, max_target_date=split_ts)
    y_lowmae_train = _compute_precision_targets(p, tp_pct=5.5, sl_pct=-4.5, max_bars=20, max_target_date=split_ts)
    y_sym6_train = _compute_precision_targets(p, tp_pct=6.0, sl_pct=-6.0, max_bars=25, max_target_date=split_ts)

    y_bot_all = _compute_next_open_targets(p, tp_pct=12.0, sl_pct=-7.5, max_bars=35, max_target_date=None)
    y_up_all = _compute_next_open_targets(p, tp_pct=13.0, sl_pct=-7.5, max_bars=35, max_target_date=None)
    y_mb_all = _compute_next_open_targets(p, tp_pct=45.0, sl_pct=-13.0, max_bars=110, max_target_date=None)

    feat_cols_b = [c for c in ML_FEATURES_BOTTOM if c in p.columns]
    feat_cols_u = [c for c in ML_FEATURES_STATIONARY if c in p.columns]
    feat_cols_mb = [c for c in ML_FEATURES_CONVEX_MB if c in p.columns]
    feat_cols_up_p = [c for c in ML_FEATURES_UP_PREC if c in p.columns]
    feat_cols_bot_p = [c for c in ML_FEATURES_BOT_PREC if c in p.columns]
    X_b = p[feat_cols_b].astype(float)
    X_u = p[feat_cols_u].astype(float)
    X_mb = p[feat_cols_mb].astype(float)
    X_up_p = p[feat_cols_up_p].astype(float)
    X_bot_p = p[feat_cols_bot_p].astype(float)

    # Strict Purged Time-Series CV: per-fold max_target_date = va_start - 1d prevents any post-cutoff label leakage
    purged_folds = [
        ("2022", "2021-12-31", "2022-01-01", "2022-12-31"),
        ("2023", "2022-12-31", "2023-01-01", "2023-12-31"),
        ("2024", "2023-12-31", "2024-01-01", "2024-12-31"),
    ]
    cv_b_aucs: list[float] = []
    cv_u_aucs: list[float] = []
    cv_mb_b_aucs: list[float] = []
    cv_mb_u_aucs: list[float] = []
    cv_b_ics: list[dict[str, Any]] = []
    cv_u_ics: list[dict[str, Any]] = []
    cv_b_corr_atr: list[float | None] = []
    cv_u_corr_atr: list[float | None] = []
    fwd20, fwd20_end = _compute_fwd_returns(p, horizon=20)
    atr_all = _col(p, "atr_14_pct", 0.0).astype(float).to_numpy()
    adtv_ok_all = _compute_causal_adtv_bn(p) >= MIN_ADTV_20D_BN
    valid_u_all = (p["close"] >= p["sma_20"] * 0.98) & adtv_ok_all
    valid_b_all = (p["drawdown_60d_pct"] <= -6.0) & adtv_ok_all
    valid_b_mb_all = ((p["drawdown_252d_pct"] <= -14.0) | (p["drawdown_60d_pct"] <= -6.0)) & adtv_ok_all

    for fold_name, tr_end, va_s, va_e in purged_folds:
        tr_end_ts = min(split_ts, pd.Timestamp(tr_end))
        va_s_ts = pd.Timestamp(va_s)
        va_e_ts = min(split_ts, pd.Timestamp(va_e))
        fwd_ok_f = np.isfinite(fwd20) & (fwd20_end <= np.datetime64(va_e_ts))

        yb_tr_f = _compute_next_open_targets(p, tp_pct=12.0, sl_pct=-7.5, max_bars=35, max_target_date=tr_end_ts)
        yb_xs_tr_f = _compute_xs_top_targets(p, valid_b_all, horizon=20, top_pct=0.70, max_end_date=tr_end_ts)
        yb_va_f = _compute_next_open_targets(p, tp_pct=12.0, sl_pct=-7.5, max_bars=35, max_target_date=va_e_ts)
        tr_b_f = (p["date"] <= tr_end_ts) & np.isfinite(yb_tr_f) & valid_b_all
        tr_bxs_f = (p["date"] <= tr_end_ts) & np.isfinite(yb_xs_tr_f) & valid_b_all
        va_b_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(yb_va_f) & valid_b_all
        if tr_b_f.sum() > 200 and tr_bxs_f.sum() > 200 and va_b_f.sum() > 50 and len(np.unique(yb_va_f[va_b_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_b.loc[tr_b_f], yb_tr_f[tr_b_f].astype(int), min_leaf=450, l2_reg=35.0)
            lr_bx_f, gb_bx_f = _fit_ensemble(X_b.loc[tr_bxs_f], yb_xs_tr_f[tr_bxs_f].astype(int), min_leaf=450, l2_reg=35.0)
            p_va_b_abs = _predict_ensemble(lr_f, gb_f, X_b.loc[va_b_f])
            p_va_b_xs = _predict_ensemble(lr_bx_f, gb_bx_f, X_b.loc[va_b_f])
            va_b_idx = va_b_f.to_numpy()
            p_va_b = _combine_vol_neutral(p_va_b_abs, p_va_b_xs, atr_all[va_b_idx], p.loc[va_b_f, "date"])
            cv_b_aucs.append(float(roc_auc_score(yb_va_f[va_b_f].astype(int), p_va_b)))
            ic_b = compute_daily_rank_ic(p.loc[va_b_f, "date"], p_va_b, np.where(fwd_ok_f[va_b_idx], fwd20[va_b_idx], np.nan))
            ic_b["fold"] = fold_name
            cv_b_ics.append(ic_b)
            cv_b_corr_atr.append(_compute_cs_corr_atr(p.loc[va_b_f, "date"], p_va_b, atr_all[va_b_idx]))

        yu_tr_f = _compute_next_open_targets(p, tp_pct=13.0, sl_pct=-7.5, max_bars=35, max_target_date=tr_end_ts)
        yu_xs_tr_f = _compute_xs_top_targets(p, valid_u_all, horizon=20, top_pct=0.70, max_end_date=tr_end_ts)
        yu_va_f = _compute_next_open_targets(p, tp_pct=13.0, sl_pct=-7.5, max_bars=35, max_target_date=va_e_ts)
        tr_u_f = (p["date"] <= tr_end_ts) & np.isfinite(yu_tr_f) & valid_u_all
        tr_uxs_f = (p["date"] <= tr_end_ts) & np.isfinite(yu_xs_tr_f) & valid_u_all
        va_u_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(yu_va_f) & valid_u_all
        if tr_u_f.sum() > 200 and tr_uxs_f.sum() > 200 and va_u_f.sum() > 50 and len(np.unique(yu_va_f[va_u_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_u.loc[tr_u_f], yu_tr_f[tr_u_f].astype(int), min_leaf=500, l2_reg=40.0)
            lr_ux_f, gb_ux_f = _fit_ensemble(X_u.loc[tr_uxs_f], yu_xs_tr_f[tr_uxs_f].astype(int), min_leaf=500, l2_reg=40.0)
            p_va_u_abs = _predict_ensemble(lr_f, gb_f, X_u.loc[va_u_f])
            p_va_u_xs = _predict_ensemble(lr_ux_f, gb_ux_f, X_u.loc[va_u_f])
            va_u_idx = va_u_f.to_numpy()
            p_va_u = _combine_vol_neutral(p_va_u_abs, p_va_u_xs, atr_all[va_u_idx], p.loc[va_u_f, "date"])
            cv_u_aucs.append(float(roc_auc_score(yu_va_f[va_u_f].astype(int), p_va_u)))
            ic_u = compute_daily_rank_ic(p.loc[va_u_f, "date"], p_va_u, np.where(fwd_ok_f[va_u_idx], fwd20[va_u_idx], np.nan))
            ic_u["fold"] = fold_name
            cv_u_ics.append(ic_u)
            cv_u_corr_atr.append(_compute_cs_corr_atr(p.loc[va_u_f, "date"], p_va_u, atr_all[va_u_idx]))

        ymb_tr_f = _compute_next_open_targets(p, tp_pct=45.0, sl_pct=-13.0, max_bars=110, max_target_date=tr_end_ts)
        ymb_va_f = _compute_next_open_targets(p, tp_pct=45.0, sl_pct=-13.0, max_bars=110, max_target_date=va_e_ts)
        tr_mbu_f = (p["date"] <= tr_end_ts) & np.isfinite(ymb_tr_f) & valid_u_all
        va_mbu_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(ymb_va_f) & valid_u_all
        if tr_mbu_f.sum() > 200 and va_mbu_f.sum() > 50 and len(np.unique(ymb_va_f[va_mbu_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_mb.loc[tr_mbu_f], ymb_tr_f[tr_mbu_f].astype(int), min_leaf=450, l2_reg=35.0)
            cv_mb_u_aucs.append(float(roc_auc_score(ymb_va_f[va_mbu_f].astype(int), _predict_ensemble(lr_f, gb_f, X_mb.loc[va_mbu_f], lr_weight=0.55))))

        tr_mbb_f = (p["date"] <= tr_end_ts) & np.isfinite(ymb_tr_f) & valid_b_mb_all
        va_mbb_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(ymb_va_f) & valid_b_mb_all
        if tr_mbb_f.sum() > 200 and va_mbb_f.sum() > 50 and len(np.unique(ymb_va_f[va_mbb_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_mb.loc[tr_mbb_f], ymb_tr_f[tr_mbb_f].astype(int), min_leaf=450, l2_reg=35.0)
            cv_mb_b_aucs.append(float(roc_auc_score(ymb_va_f[va_mbb_f].astype(int), _predict_ensemble(lr_f, gb_f, X_mb.loc[va_mbb_f], lr_weight=0.55))))

    def _fit_masked(X_df: pd.DataFrame, y_arr: np.ndarray, mask: pd.Series, base_leaf: int, reg: float) -> tuple[Pipeline, HistGradientBoostingClassifier, float]:
        m = (p["date"] <= split_ts) & mask & np.isfinite(y_arr)
        leaf = max(20, min(base_leaf, int(m.sum() * 0.025))) if int(m.sum()) < 4800 else base_leaf
        lr_m, gb_m = _fit_ensemble(X_df.loc[m], y_arr[m].astype(int), min_leaf=leaf, l2_reg=reg)
        return lr_m, gb_m, float(np.mean(y_arr[m]))

    lr_bot, gb_bot, br_bot = _fit_masked(X_b, y_bot_train, valid_b_all, 450, 35.0)
    lr_up, gb_up, br_up = _fit_masked(X_u, y_up_train, valid_u_all, 500, 40.0)
    y_bot_xs_train = _compute_xs_top_targets(p, valid_b_all, horizon=20, top_pct=0.70, max_end_date=split_ts)
    y_up_xs_train = _compute_xs_top_targets(p, valid_u_all, horizon=20, top_pct=0.70, max_end_date=split_ts)
    lr_bot_xs, gb_bot_xs, _ = _fit_masked(X_b, y_bot_xs_train, valid_b_all, 450, 35.0)
    lr_up_xs, gb_up_xs, _ = _fit_masked(X_u, y_up_xs_train, valid_u_all, 500, 40.0)
    # Match IS dispersion of original abs-barrier prob so downstream base-rate ratios stay on IS scale
    _is_b_m = (p["date"] <= split_ts) & valid_b_all & np.isfinite(y_bot_train)
    _is_u_m = (p["date"] <= split_ts) & valid_u_all & np.isfinite(y_up_train)
    raw_std_b = float(np.std(_predict_ensemble(lr_bot, gb_bot, X_b.loc[_is_b_m]))) if _is_b_m.sum() > 10 else 0.08
    raw_std_u = float(np.std(_predict_ensemble(lr_up, gb_up, X_u.loc[_is_u_m]))) if _is_u_m.sum() > 10 else 0.08
    lr_mb_up, gb_mb_up, br_mbu = _fit_masked(X_mb, y_mb_train, valid_u_all, 450, 35.0)
    lr_mb_bot, gb_mb_bot, br_mbb = _fit_masked(X_mb, y_mb_train, valid_b_mb_all, 450, 35.0)
    lr_u_lm, gb_u_lm, br_u_lm = _fit_masked(X_up_p, y_lowmae_train, valid_u_all, 450, 40.0)
    lr_u_s6, gb_u_s6, br_u_s6 = _fit_masked(X_up_p, y_sym6_train, valid_u_all, 450, 40.0)
    lr_b_lm, gb_b_lm, br_b_lm = _fit_masked(X_bot_p, y_lowmae_train, valid_b_all, 400, 40.0)
    lr_b_s6, gb_b_s6, br_b_s6 = _fit_masked(X_bot_p, y_sym6_train, valid_b_all, 400, 40.0)

    test_b_mask = (p["date"] > split_ts) & np.isfinite(y_bot_all) & valid_b_all
    test_u_mask = (p["date"] > split_ts) & np.isfinite(y_up_all) & valid_u_all
    test_mbu_mask = (p["date"] > split_ts) & np.isfinite(y_mb_all) & valid_u_all
    test_mbb_mask = (p["date"] > split_ts) & np.isfinite(y_mb_all) & valid_b_mb_all

    def _pred_vn_b(mask: pd.Series) -> np.ndarray:
        pa = _predict_ensemble(lr_bot, gb_bot, X_b.loc[mask])
        px = _predict_ensemble(lr_bot_xs, gb_bot_xs, X_b.loc[mask])
        return _combine_vol_neutral(pa, px, atr_all[mask.to_numpy()], p.loc[mask, "date"])

    def _pred_vn_u(mask: pd.Series) -> np.ndarray:
        pa = _predict_ensemble(lr_up, gb_up, X_u.loc[mask])
        px = _predict_ensemble(lr_up_xs, gb_up_xs, X_u.loc[mask])
        return _combine_vol_neutral(pa, px, atr_all[mask.to_numpy()], p.loc[mask, "date"])

    oos_b_auc = (
        float(roc_auc_score(y_bot_all[test_b_mask].astype(int), _pred_vn_b(test_b_mask)))
        if test_b_mask.sum() > 100 and len(np.unique(y_bot_all[test_b_mask])) > 1
        else np.nan
    )
    oos_u_auc = (
        float(roc_auc_score(y_up_all[test_u_mask].astype(int), _pred_vn_u(test_u_mask)))
        if test_u_mask.sum() > 100 and len(np.unique(y_up_all[test_u_mask])) > 1
        else np.nan
    )
    oos_mb_u_auc = (
        float(roc_auc_score(y_mb_all[test_mbu_mask].astype(int), _predict_ensemble(lr_mb_up, gb_mb_up, X_mb.loc[test_mbu_mask], lr_weight=0.55)))
        if test_mbu_mask.sum() > 100 and len(np.unique(y_mb_all[test_mbu_mask])) > 1
        else np.nan
    )
    oos_mb_b_auc = (
        float(roc_auc_score(y_mb_all[test_mbb_mask].astype(int), _predict_ensemble(lr_mb_bot, gb_mb_bot, X_mb.loc[test_mbb_mask], lr_weight=0.55)))
        if test_mbb_mask.sum() > 100 and len(np.unique(y_mb_all[test_mbb_mask])) > 1
        else np.nan
    )

    oos_ic_by_year: dict[str, dict[str, Any]] = {}
    oos_corr_atr_by_year: dict[str, dict[str, float | None]] = {}
    for yr, s_dt, e_dt, purge_e in [
        ("2025", "2025-01-01", "2025-12-31", None),
        ("2026", "2026-01-01", "2026-10-15", "2026-10-15"),
    ]:
        wm = (p["date"] >= pd.Timestamp(s_dt)) & (p["date"] <= pd.Timestamp(e_dt)) & np.isfinite(fwd20)
        if purge_e is not None:
            wm = wm & (fwd20_end <= np.datetime64(pd.Timestamp(purge_e)))
        mb = wm & valid_b_all
        mu = wm & valid_u_all
        sb = _pred_vn_b(mb) if mb.sum() > 20 else np.array([])
        su = _pred_vn_u(mu) if mu.sum() > 20 else np.array([])
        oos_ic_by_year[yr] = {
            "bottom": compute_daily_rank_ic(p.loc[mb, "date"], sb, fwd20[mb.to_numpy()]) if mb.sum() > 20 else {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0},
            "uptrend": compute_daily_rank_ic(p.loc[mu, "date"], su, fwd20[mu.to_numpy()]) if mu.sum() > 20 else {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0},
        }
        oos_corr_atr_by_year[yr] = {
            "bottom": _compute_cs_corr_atr(p.loc[mb, "date"], sb, atr_all[mb.to_numpy()]) if mb.sum() > 20 else None,
            "uptrend": _compute_cs_corr_atr(p.loc[mu, "date"], su, atr_all[mu.to_numpy()]) if mu.sum() > 20 else None,
        }

    ho_m = (p["date"] >= pd.Timestamp("2026-10-16")) & np.isfinite(fwd20)
    ho_b = ho_m & valid_b_all
    ho_u = ho_m & valid_u_all
    holdout_ic = {
        "bottom": compute_daily_rank_ic(p.loc[ho_b, "date"], _pred_vn_b(ho_b), fwd20[ho_b.to_numpy()]) if ho_b.sum() > 20 else {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0},
        "uptrend": compute_daily_rank_ic(p.loc[ho_u, "date"], _pred_vn_u(ho_u), fwd20[ho_u.to_numpy()]) if ho_u.sum() > 20 else {"ic_mean": None, "icir": None, "ic_pos_pct": None, "top10_spread_pp": None, "n_days": 0},
    }

    bundle = {
        "feature_cols": feat_cols_b,
        "feature_cols_uptrend": feat_cols_u,
        "feature_cols_multibagger": feat_cols_mb,
        "feature_cols_up_prec": feat_cols_up_p,
        "feature_cols_bot_prec": feat_cols_bot_p,
        "lr_weight": 0.65,
        "mb_lr_weight": 0.55,
        "prec_lr_weight": 0.60,
        "model_bottom_lr": lr_bot,
        "model_bottom": gb_bot,
        "model_bottom_xs_lr": lr_bot_xs,
        "model_bottom_xs": gb_bot_xs,
        "model_uptrend_lr": lr_up,
        "model_uptrend": gb_up,
        "model_uptrend_xs_lr": lr_up_xs,
        "model_uptrend_xs": gb_up_xs,
        "vol_neutral_mode": "c_resid",
        "bottom_raw_std": raw_std_b,
        "uptrend_raw_std": raw_std_u,
        "model_mb_uptrend_lr": lr_mb_up,
        "model_mb_uptrend": gb_mb_up,
        "model_mb_bottom_lr": lr_mb_bot,
        "model_mb_bottom": gb_mb_bot,
        "model_u_lowmae_lr": lr_u_lm,
        "model_u_lowmae": gb_u_lm,
        "model_u_sym6_lr": lr_u_s6,
        "model_u_sym6": gb_u_s6,
        "model_b_lowmae_lr": lr_b_lm,
        "model_b_lowmae": gb_b_lm,
        "model_b_sym6_lr": lr_b_s6,
        "model_b_sym6": gb_b_s6,
        "split_date": split_date,
        "oos_bottom_auc": oos_b_auc,
        "oos_uptrend_auc": oos_u_auc,
        "oos_mb_uptrend_auc": oos_mb_u_auc,
        "oos_mb_bottom_auc": oos_mb_b_auc,
        "purged_cv_bottom_aucs": cv_b_aucs,
        "purged_cv_uptrend_aucs": cv_u_aucs,
        "purged_cv_mb_uptrend_aucs": cv_mb_u_aucs,
        "purged_cv_mb_bottom_aucs": cv_mb_b_aucs,
        "purged_cv_bottom_ic": cv_b_ics,
        "purged_cv_uptrend_ic": cv_u_ics,
        "purged_cv_corr_atr_bottom": cv_b_corr_atr,
        "purged_cv_corr_atr_uptrend": cv_u_corr_atr,
        "oos_ic_by_year": oos_ic_by_year,
        "oos_corr_atr_by_year": oos_corr_atr_by_year,
        "holdout_ic": holdout_ic,
        "bottom_base_rate": br_bot,
        "uptrend_base_rate": br_up,
        "mb_uptrend_base_rate": br_mbu,
        "mb_bottom_base_rate": br_mbb,
        "u_lowmae_base_rate": br_u_lm,
        "u_sym6_base_rate": br_u_s6,
        "b_lowmae_base_rate": br_b_lm,
        "b_sym6_base_rate": br_b_s6,
    }
    with open(MODELS_PATH, "wb") as f:
        pickle.dump(bundle, f)
    return bundle


def _compute_causal_adtv_bn(df: pd.DataFrame) -> pd.Series:
    """Compute causal 20D average daily match value in billion VND (fallback True if unavailable)."""
    if "volume" not in df.columns or "close_raw" not in df.columns:
        return pd.Series(np.inf, index=df.index, dtype=float)

    close_raw = df["close_raw"].astype(float).fillna(0.0)
    vol = df["volume"].astype(float).fillna(0.0)

    has_multi = (
        "symbol" in df.columns
        and "date" in df.columns
        and len(df) > 1
        and int(df.groupby("symbol")["date"].transform("count").max()) > 1
    )
    if has_multi:
        tmp = pd.DataFrame(
            {"symbol": df["symbol"], "date": pd.to_datetime(df["date"]), "_tv": (close_raw * vol) / 1e9},
            index=df.index,
        ).sort_values(["symbol", "date"])
        return tmp.groupby("symbol", sort=False)["_tv"].transform(lambda s: s.rolling(20, min_periods=1).mean()).reindex(df.index)

    if "vol_ma20" in df.columns:
        return (close_raw * df["vol_ma20"].astype(float).fillna(0.0)) / 1e9
    return (close_raw * vol) / 1e9


def compute_take_profit_signals(df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Strictly causal Weinstein Stage-3 & Parabolic Climax Take-Profit Engine."""
    idx = df.index
    if "runup_252d_pct" not in df.columns or "dist_days_20d" not in df.columns:
        return (
            pd.Series(0.0, index=idx, dtype=float),
            pd.Series(False, index=idx, dtype=bool),
            pd.Series(False, index=idx, dtype=bool),
        )

    run60 = _col(df, "runup_60d_pct", 0.0)
    run120 = _col(df, "runup_120d_pct", 0.0)
    run252 = _col(df, "runup_252d_pct", 0.0)
    run504 = _col_raw(df, "runup_504d_pct").combine_first(_col_raw(df, "runup_252d_pct")).fillna(0.0)
    dd252 = _col(df, "drawdown_252d_pct", 0.0)
    dd60 = _col(df, "drawdown_60d_pct", 0.0)

    dma20 = _col(df, "dist_ma20_pct", 0.0)
    dma50 = _col(df, "dist_ma50_pct", 0.0)
    ma20_50 = _col(df, "sma20_over_sma50_pct", 5.0)
    ma20_sl = _col(df, "ma20_slope_5d", 0.0)
    ma50_sl20 = _col(df, "ma50_slope_20d", 0.0)

    cmf = _col(df, "cmf_20", 0.0)
    obv10 = _col(df, "obv_slope_10d", 0.0)
    f_val20 = _col(df, "foreign_net_val_20d", 0.0)
    f_liq20 = _col(df, "foreign_net_pct_liq_20d", 0.0)
    ddays = _col(df, "dist_days_20d", 0.0)
    pe_rk = _col_raw(df, "pe_pct_rank_3y")
    pb_rk = _col_raw(df, "pb_pct_rank_3y")
    val_rk_max = np.maximum(pe_rk.fillna(0.0), pb_rk.fillna(0.0))

    # 1. Stage-3 Secular/Cyclical Distribution & Trend Breakdown Score
    s3_run = 0.65 * _ramp_high(run252, 55.0, 125.0) + 0.35 * _ramp_high(run504, 110.0, 185.0)
    s3_val = _ramp_high(val_rk_max, 0.80, 0.96)
    f_outflow = np.maximum(_ramp_low(f_liq20, -10.0, -2.5), _ramp_low(f_val20, -1000.0, -250.0))
    s3_dist_flow = (
        0.34 * _ramp_low(cmf, -0.25, -0.08)
        + 0.20 * _ramp_low(obv10, -0.35, 0.02)
        + 0.28 * f_outflow
        + 0.18 * _ramp_high(ddays, 2.0, 5.0)
    )
    s3_trend_break = (
        0.35 * _ramp_low(dma20, -3.5, -0.3)
        + 0.25 * _ramp_low(ma20_sl, -1.2, 0.0)
        + 0.20 * _ramp_low(dma50, -2.5, 2.5)
        + 0.20 * _ramp_low(ma20_50, 0.0, 3.0)
    )
    s3_near_top = (dd252 >= -16.0).astype(float)
    s3_score = (0.22 * s3_run + 0.22 * s3_val + 0.32 * s3_dist_flow + 0.24 * s3_trend_break) * 100.0 * s3_near_top

    # 2. Parabolic Climax / Blow-Off Reversal Score
    cx_run = np.maximum(_ramp_high(run60, 65.0, 125.0), _ramp_high(run120, 105.0, 185.0))
    cx_flow = (
        0.40 * _ramp_low(cmf, -0.25, -0.06)
        + 0.30 * _ramp_low(obv10, -0.35, -0.05)
        + 0.30 * _ramp_high(ddays, 3.0, 6.0)
    )
    cx_break = (
        0.38 * _ramp_low(dma20, -6.0, -1.0)
        + 0.30 * _ramp_low(ma20_sl, -2.5, -0.2)
        + 0.32 * _ramp_low(dma50, -4.0, 1.5)
    )
    cx_near_top = (dd60.between(-22.0, -3.0)).astype(float)
    cx_score = (0.34 * cx_run + 0.33 * cx_flow + 0.33 * cx_break) * 100.0 * cx_near_top

    tp_score = pd.Series(np.maximum(s3_score, cx_score), index=idx, dtype=float).clip(0.0, 100.0)
    liq_ok = _compute_causal_adtv_bn(df) >= MIN_ADTV_20D_BN

    heavy_inst_dump = (cmf <= -0.14) & ((f_liq20 <= -4.5) | (f_val20 <= -500.0) | ((obv10 <= -0.22) & (ddays >= 5.0)))
    not_v_rebound = (_col(df, "ret_1d", 0.0) <= 0.6) | (ma50_sl20 <= 2.2)

    s3_strong_guard = (
        (s3_score >= 68.0)
        & (run252 >= 62.0)
        & (dd252 >= -15.5)
        & (val_rk_max >= 0.88)
        & heavy_inst_dump
        & not_v_rebound
        & (dma20 <= -1.0)
        & (ma20_sl <= -0.20)
        & (dma50 <= -0.1)
        & (ma20_50 <= 1.8)
        & (ma50_sl20 <= 4.3)
        & liq_ok
    )
    s3_med_guard = (
        (s3_score >= 60.0)
        & (run252 >= 62.0)
        & (dd252 >= -16.5)
        & (val_rk_max >= 0.90)
        & heavy_inst_dump
        & not_v_rebound
        & (dma20 <= -1.0)
        & (ma20_sl <= -0.05)
        & (dma50 <= 3.5)
        & (ma20_50 <= 4.6)
        & (ma50_sl20 <= 4.45)
        & liq_ok
    )

    cx_strong_guard = (
        (cx_score >= 72.0)
        & ((run120 >= 115.0) | (run60 >= 75.0))
        & dd60.between(-22.0, -4.0)
        & (dma20 <= -2.5)
        & (ma20_sl <= -0.5)
        & (dma50 <= 0.0)
        & (cmf <= -0.10)
        & ((obv10 <= -0.12) | (f_liq20 <= -3.5) | (f_val20 <= -350.0))
        & (ddays >= 4.0)
        & liq_ok
    )
    cx_med_guard = (
        (cx_score >= 66.0)
        & ((run120 >= 105.0) | (run60 >= 68.0))
        & dd60.between(-22.0, -3.5)
        & (dma20 <= -2.0)
        & (ma20_sl <= -0.2)
        & (dma50 <= 2.0)
        & (cmf <= -0.08)
        & (ddays >= 4.0)
        & liq_ok
    )

    raw_tp_strong = s3_strong_guard | cx_strong_guard
    raw_tp_med = (~raw_tp_strong) & (s3_med_guard | cx_med_guard)
    return tp_score, raw_tp_strong, raw_tp_med


def compute_market_exposure(df: pd.DataFrame) -> np.ndarray:
    """Causal rule-based market exposure in {0.33, 0.67, 1.0} calibrated on IS 2020-2024 (breadth>=45, VNI>=MA200)."""
    breadth = _col(df, "mkt_pct_above_ma50", 50.0)
    dist200 = _col(df, "vnindex_dist_ma200_pct", 0.0)
    score = (breadth >= 45.0).astype(int) + (dist200 >= 0.0).astype(int)
    return np.where(score == 2, 1.0, np.where(score == 1, 0.67, 0.33)).astype(float)


def score_dataframe(df: pd.DataFrame, bundle: dict[str, Any] | None = None) -> pd.DataFrame:
    """Compute causal BottomZoneScore (0-100), UptrendBuyScore (0-100), signals & trade plan."""
    if bundle is None:
        with open(MODELS_PATH, "rb") as f:
            bundle = pickle.load(f)

    out = _add_quant_features(df)
    sub = compute_rule_subscores(out)
    for col in sub.columns:
        out[col] = sub[col]

    feat_cols_b = bundle["feature_cols"]
    feat_cols_u = bundle.get("feature_cols_uptrend", feat_cols_b)
    X_b = out.reindex(columns=feat_cols_b).astype(float)
    X_u = out.reindex(columns=feat_cols_u).astype(float)

    lr_w = float(bundle.get("lr_weight", 0.65))
    if "model_bottom_lr" in bundle:
        p_b_abs = _predict_ensemble(bundle["model_bottom_lr"], bundle["model_bottom"], X_b, lr_weight=lr_w)
    else:
        p_b_abs = bundle["model_bottom"].predict_proba(X_b)[:, 1]
    if "model_bottom_xs_lr" in bundle and "model_bottom_xs" in bundle and bundle.get("vol_neutral_mode") == "c_resid":
        p_b_xs = _predict_ensemble(bundle["model_bottom_xs_lr"], bundle["model_bottom_xs"], X_b, lr_weight=lr_w)
        atr_s = _col(out, "atr_14_pct", 0.0).astype(float).to_numpy()
        d_s = out["date"] if "date" in out.columns else pd.Series(pd.Timestamp("2000-01-01"), index=out.index)
        p_b_vn = _combine_vol_neutral(p_b_abs, p_b_xs, atr_s, d_s)
        br_b = max(0.10, float(bundle.get("bottom_base_rate", 0.37)))
        std_b = float(bundle.get("bottom_raw_std", 0.08))
        p_b = np.clip(br_b + (p_b_vn - 0.5) * 3.4641 * std_b, 0.01, 0.99)
    else:
        p_b = p_b_abs

    if "model_uptrend_lr" in bundle:
        p_u_abs = _predict_ensemble(bundle["model_uptrend_lr"], bundle["model_uptrend"], X_u, lr_weight=lr_w)
    else:
        p_u_abs = bundle["model_uptrend"].predict_proba(X_u)[:, 1]
    if "model_uptrend_xs_lr" in bundle and "model_uptrend_xs" in bundle and bundle.get("vol_neutral_mode") == "c_resid":
        p_u_xs = _predict_ensemble(bundle["model_uptrend_xs_lr"], bundle["model_uptrend_xs"], X_u, lr_weight=lr_w)
        atr_s = _col(out, "atr_14_pct", 0.0).astype(float).to_numpy()
        d_s = out["date"] if "date" in out.columns else pd.Series(pd.Timestamp("2000-01-01"), index=out.index)
        p_u_vn = _combine_vol_neutral(p_u_abs, p_u_xs, atr_s, d_s)
        br_u = max(0.10, float(bundle.get("uptrend_base_rate", 0.34)))
        std_u = float(bundle.get("uptrend_raw_std", 0.08))
        p_u = np.clip(br_u + (p_u_vn - 0.5) * 3.4641 * std_u, 0.01, 0.99)
    else:
        p_u = p_u_abs

    # Optional Convex Multi-Bagger Dual-Horizon Ensemble (graceful fallback for minimal test stubs)
    if "model_mb_uptrend" in bundle and "feature_cols_multibagger" in bundle:
        X_mb = out.reindex(columns=bundle["feature_cols_multibagger"]).astype(float)
        mb_w = float(bundle.get("mb_lr_weight", 0.55))
        p_mb_u = (
            _predict_ensemble(bundle["model_mb_uptrend_lr"], bundle["model_mb_uptrend"], X_mb, lr_weight=mb_w)
            if "model_mb_uptrend_lr" in bundle
            else bundle["model_mb_uptrend"].predict_proba(X_mb)[:, 1]
        )
        p_mb_b = (
            _predict_ensemble(bundle["model_mb_bottom_lr"], bundle["model_mb_bottom"], X_mb, lr_weight=mb_w)
            if "model_mb_bottom_lr" in bundle
            else bundle["model_mb_bottom"].predict_proba(X_mb)[:, 1]
        )
        mb_u_base = max(0.08, float(bundle.get("mb_uptrend_base_rate", 0.198)))
        mb_u_scale = np.clip((p_mb_u / (mb_u_base * 1.35)) * 100.0, 0.0, 100.0)
        p_mb = np.where(out["close"] >= _col(out, "sma_20", 0.0), p_mb_u, p_mb_b)
    else:
        p_mb_u = p_u
        p_mb_b = p_b
        mb_u_scale = np.clip(p_u * 185.0, 0.0, 100.0)
        p_mb = np.maximum(p_u, p_b)

    # Dual Low-MAE & Symmetric-6% Precision Ensemble Ratios (base-rate anchored -> zero regime drift)
    u_base_r = p_u / max(0.10, float(bundle.get("uptrend_base_rate", 0.34)))
    b_base_r = p_b / max(0.10, float(bundle.get("bottom_base_rate", 0.37)))

    if "model_u_lowmae" in bundle and "feature_cols_up_prec" in bundle:
        pw = float(bundle.get("prec_lr_weight", 0.60))
        X_up_p = out.reindex(columns=bundle["feature_cols_up_prec"]).astype(float)
        X_bt_p = out.reindex(columns=bundle["feature_cols_bot_prec"]).astype(float)
        p_u_lm = _predict_ensemble(bundle["model_u_lowmae_lr"], bundle["model_u_lowmae"], X_up_p, lr_weight=pw)
        p_u_s6 = _predict_ensemble(bundle["model_u_sym6_lr"], bundle["model_u_sym6"], X_up_p, lr_weight=pw)
        p_b_lm = _predict_ensemble(bundle["model_b_lowmae_lr"], bundle["model_b_lowmae"], X_bt_p, lr_weight=pw)
        p_b_s6 = _predict_ensemble(bundle["model_b_sym6_lr"], bundle["model_b_sym6"], X_bt_p, lr_weight=pw)

        u_lm_r = p_u_lm / max(0.10, float(bundle.get("u_lowmae_base_rate", 0.40)))
        u_s6_r = p_u_s6 / max(0.10, float(bundle.get("u_sym6_base_rate", 0.45)))
        b_lm_r = p_b_lm / max(0.10, float(bundle.get("b_lowmae_base_rate", 0.40)))
        b_s6_r = p_b_s6 / max(0.10, float(bundle.get("b_sym6_base_rate", 0.45)))

        u_prec_blend = 0.45 * u_lm_r + 0.25 * u_s6_r + 0.30 * u_base_r
        b_prec_blend = 0.60 * b_lm_r + 0.40 * b_s6_r
        p_u_cal = 0.50 * p_u_lm + 0.25 * p_u_s6 + 0.25 * p_u
        p_b_cal = 0.60 * p_b_lm + 0.40 * p_b_s6
    else:
        u_prec_blend = u_base_r
        b_prec_blend = b_base_r
        p_u_cal = p_u
        p_b_cal = p_b

    # Hard domain guards & value-trap caps
    q_loss = (
        (_col_raw(out, "q_profit") <= 0.0).fillna(False)
        if "q_profit" in out.columns
        else pd.Series(False, index=out.index)
    )
    severe_decay = (_col(out, "profit_yoy_pct", 0.0) < -35.0) & (_col(out, "profit_qoq_pct", 0.0) < -25.0)
    value_trap = q_loss | severe_decay

    tp_score, raw_tp_strong, raw_tp_med = compute_take_profit_signals(out)
    out["take_profit_score"] = tp_score

    # Stage-2 Tight-Base Ignition structural archetype (strictly causal)
    p_atr = _col_raw(out, "prior_atr_min_20d").combine_first(_col_raw(out, "atr_14_pct")).fillna(3.0)
    atr_p = _col(out, "atr_14_pct", 2.5)
    val_or_turn_headroom = (
        (_col(out, "pb_pit", 2.5) <= 1.65)
        | (_col(out, "pb_pct_rank_3y", 0.5) <= 0.35)
        | (_col(out, "pe_pct_rank_3y", 0.5) <= 0.25)
        | (_col(out, "turnaround_surge", 0.0) >= 0.40)
        | (_col(out, "drawdown_504d_pct", 0.0) <= -25.0)
    )
    stage2_setup = (
        (out["close"] > out["sma_20"])
        & (out["close"] > out["sma_50"])
        & (out["sma_20"] >= out["sma_50"] * 0.99)
        & (p_atr <= 2.60)
        & (_col(out, "base_range_60d_pct", 50.0) <= 36.0)
        & (_col(out, "ret_60d_prev5", 30.0) <= 22.0)
        & (_col(out, "vol_thrust_5d", 1.0) >= 2.0)
        & (_col(out, "vol_ratio_20d", 1.0) >= 1.25)
        & (_col(out, "cmf_20", 0.0) >= 0.12)
        & (_col(out, "obv_slope_10d", 0.0) >= 0.35)
        & (_col(out, "rs_20d_vs_vnindex", 0.0) >= 4.0)
        & (_col(out, "breakout_60d_pct", -10.0) >= -2.5)
        & val_or_turn_headroom
    )

    has_secular_cols = {"ma50_slope_20d", "ma200_slope_20d", "above_ma50_ratio_60d", "sma_200"}.issubset(out.columns)
    if has_secular_cols:
        # Low-vol secular compounder (`atr_14_pct <= 2.65%` eliminates high-ATR cyclical brokerage/steel tops)
        secular_setup = (
            (out["close"] > out["sma_50"])
            & (out["sma_50"] > out["sma_200"])
            & (_col(out, "ma50_slope_20d", 0.0) >= 0.5)
            & (_col(out, "ma200_slope_20d", 0.0) >= 0.5)
            & (_col(out, "above_ma50_ratio_60d", 0.0) >= 0.68)
            & (atr_p <= 2.65)
            & (_col(out, "roe_pct", 0.0) >= 17.5)
            & (_col(out, "is_profitable", 0.0) == 1.0)
            & (_col(out, "is_q_profitable", 0.0) > 0.5)
            & (_col(out, "rev_yoy_pct", 0.0) >= 10.0)
            & (_col(out, "profit_yoy_pct", 0.0) >= 10.0)
            & (_col(out, "pe_pit", 20.0) <= 28.0)
            & (_col(out, "pe_pct_rank_3y", 0.5) <= 0.93)
            & ((_col(out, "rs_252d_vs_vnindex", 0.0) >= 5.0) | (_col(out, "rs_60d_vs_vnindex", 0.0) >= 2.5))
            & (_col(out, "dist_days_20d", 0.0) <= 4.0)
            & (~raw_tp_strong)
            & (~raw_tp_med)
            & (~value_trap)
        )
        secular_quality_score = (
            0.26 * _ramp_high(_col(out, "roe_pct", 0.0), 16.0, 24.0)
            + 0.22 * _ramp_high(_col(out, "above_ma50_ratio_60d", 0.5), 0.62, 0.88)
            + 0.20 * _ramp_high(_col(out, "ma200_slope_20d", 0.0), 0.3, 3.2)
            + 0.18 * _ramp_high(_col(out, "rs_252d_vs_vnindex", 0.0), 0.0, 28.0)
            + 0.14 * _ramp_low(atr_p, 1.5, 2.8)
        ) * 100.0
    else:
        secular_setup = pd.Series(False, index=out.index)
        secular_quality_score = pd.Series(0.0, index=out.index)

    mkt_ma50 = _col(out, "mkt_pct_above_ma50", 50.0)
    mkt_ma20 = _col(out, "mkt_pct_above_ma20", 50.0)
    raw_b = (
        0.58 * np.clip(out["bottom_rule_score"] * 1.08, 0.0, 100.0)
        + 0.27 * np.clip(b_prec_blend * 60.0, 0.0, 100.0)
        + 0.15 * _ramp_low(mkt_ma50, 15.0, 38.0) * 100.0
    )
    raw_u_tactical = (
        0.38 * out["uptrend_rule_score"]
        + 0.38 * np.clip(u_prec_blend * 60.0, 0.0, 100.0)
        + 0.14 * out["uptrend_flow"]
        + 0.10 * _ramp_low(atr_p, 1.8, 3.8) * 100.0
    )
    raw_u_stage2 = (
        0.54 * np.clip(out["uptrend_rule_score"] * 1.06, 0.0, 100.0)
        + 0.26 * np.clip(u_prec_blend * 62.0, 0.0, 100.0)
        + 0.20 * mb_u_scale
    )
    # Full-panel secular scaling (prevents FPT cross-sectional PE rank score compression)
    raw_u_secular = (
        0.50 * np.clip(out["uptrend_rule_score"] * 1.18, 0.0, 100.0)
        + 0.14 * np.clip(u_prec_blend * 68.0, 0.0, 100.0)
        + 0.36 * secular_quality_score
    )

    raw_u = np.where(stage2_setup, np.maximum(raw_u_tactical, raw_u_stage2), raw_u_tactical)
    raw_u = np.where(secular_setup, np.maximum(raw_u, raw_u_secular), raw_u)

    dd504_eff = _col_raw(out, "drawdown_504d_pct").combine_first(_col_raw(out, "drawdown_252d_pct")).fillna(0.0)
    is_flat_coil = (
        (dd504_eff <= -25.0)
        & (_col(out, "drawdown_252d_pct", 0.0) <= -15.0)
        & (_col(out, "drawdown_60d_pct", 0.0) <= -3.5)
        & (atr_p <= 1.85)
    )
    not_pullback = (_col(out, "drawdown_60d_pct", 0.0) > -6.0) & (~is_flat_coil)
    b_guarded = np.where(not_pullback, np.minimum(raw_b, 48.0), raw_b).clip(0.0, 100.0)
    unstabilized_crash = (
        (_col(out, "drawdown_60d_pct", 0.0) < -45.0)
        & (_col(out, "ret_1d", 0.0) <= 0.0)
        & (_col(out, "hammer_flag", 0.0) == 0.0)
    )
    b_guarded = np.where(unstabilized_crash, np.minimum(b_guarded - 12.0, 68.0), b_guarded)
    out["bottom_score"] = np.where(
        q_loss,
        np.minimum(b_guarded, 58.0),
        np.where(severe_decay, np.minimum(b_guarded, 62.0), b_guarded),
    ).clip(0.0, 100.0)

    falling_knife = (out["close"] < out["sma_20"] * 0.98) | (_col(out, "rsi_14", 50.0) < 45.0)
    u_guarded = np.where(falling_knife, np.minimum(raw_u, 50.0), raw_u)
    out["uptrend_score"] = np.where(
        q_loss,
        np.minimum(u_guarded, 58.0),
        np.where(severe_decay, np.minimum(u_guarded, 62.0), u_guarded),
    ).clip(0.0, 100.0)
    out["ml_bottom_prob"] = p_b_cal
    out["ml_uptrend_prob"] = p_u_cal
    out["exposure"] = compute_market_exposure(out)
    out["ml_multibagger_prob"] = p_mb

    liq_ok = _compute_causal_adtv_bn(out) >= MIN_ADTV_20D_BN
    vni_ma20 = _col(out, "vnindex_dist_ma20_pct", 0.0)
    vni_ma50 = _col(out, "vnindex_dist_ma50_pct", 0.0)
    vni_ma200 = _col(out, "vnindex_dist_ma200_pct", 0.0)
    vni_ret5 = _col(out, "vnindex_ret_5d", 0.0)
    vni_ret1 = _col(out, "vnindex_ret_1d", 0.0)
    mkt_rsi30 = _col(out, "mkt_pct_rsi_lt30", 0.0)
    mkt_chg5 = _col(out, "mkt_ma20_chg5d", 0.0)
    ret1 = _col(out, "ret_1d", 0.0)
    ret5 = _col(out, "ret_5d", 0.0)
    cpos = _col(out, "close_pos_in_bar", 0.5)
    uwick = _col(out, "upper_wick_ratio", 0.2)
    dma20 = _col(out, "dist_ma20_pct", 0.0)
    dma50 = _col(out, "dist_ma50_pct", 0.0)
    no_floor_5d = (_col(out, "floor_hits_5d", 0.0) == 0.0) & (_col(out, "floor_hit_flag", 0.0) == 0.0)
    q_pos_ok = (_col(out, "is_q_profitable", 1.0) > 0.5) & (_col(out, "is_profitable", 1.0) == 1.0) & (~value_trap)

    # Stabilized High-Conviction BOTTOM_STRONG across all 3 paths (V2_PRIMARY)
    deep_mkt_washout = (mkt_ma50 <= 33.0) | (mkt_ma20 <= 27.0) | (mkt_rsi30 >= 18.0)
    mkt_stabilized = (vni_ret1 >= 0.0) & (mkt_chg5 >= 0.0) & (vni_ret5 >= -1.0)
    turn_ok = (
        (_col(out, "rebound_low20_pct", 0.0) >= 1.1)
        & no_floor_5d
        & (ret1 >= 0.4)
        & (cpos >= 0.52)
        & (uwick <= 0.40)
    )
    convex_bot = (_col(out, "pb_pit", 1.5) <= 1.75) | (p_mb_b >= 0.22) | (_col(out, "turnaround_surge", 0.0) >= 0.35)

    bot_path1 = (
        (out["bottom_rule_score"] >= 62.0)
        & (b_prec_blend >= 1.00)
        & convex_bot
        & (_col(out, "drawdown_60d_pct", 0.0).between(-32.0, -9.5))
        & (_col(out, "drawdown_252d_pct", 0.0) >= -42.0)
        & (atr_p <= 3.7)
        & (_col(out, "rsi_14", 50.0) <= 45.0)
        & turn_ok
        & q_pos_ok
        & deep_mkt_washout
        & mkt_stabilized
        & liq_ok
    )
    bot_deep_cyc = (
        (out["bottom_rule_score"] >= 60.0)
        & (b_prec_blend >= 1.00)
        & q_pos_ok
        & no_floor_5d
        & mkt_stabilized
        & (_col(out, "drawdown_252d_pct", 0.0).between(-75.0, -40.0))
        & (_col(out, "drawdown_60d_pct", 0.0).between(-45.0, -9.0))
        & (_col(out, "pb_pit", 2.5) <= 1.00)
        & (p_mb_b >= 0.28)
        & (_col(out, "rebound_low20_pct", 0.0) >= 1.8)
        & (ret1 >= 1.2)
        & (cpos >= 0.55)
        & (
            (deep_mkt_washout & (atr_p <= 4.2))
            | ((vni_ma200 >= -2.0) & (atr_p <= 2.70) & (_col(out, "turnaround_surge", 0.0) >= 0.50))
        )
        & liq_ok
    )
    bot_flat_coil = (
        (out["bottom_rule_score"] >= 61.5)
        & (b_prec_blend >= 1.00)
        & q_pos_ok
        & no_floor_5d
        & mkt_stabilized
        & is_flat_coil
        & (_col(out, "rsi_14", 50.0) <= 48.0)
        & (_col(out, "pb_pit", 2.5) <= 1.35)
        & (_col(out, "cmf_20", 0.0) >= 0.10)
        & (_col(out, "turnaround_surge", 0.0) >= 0.40)
        & (ret1 >= 0.8)
        & (cpos >= 0.55)
        & (vni_ma200 >= -2.0)
        & liq_ok
    )
    raw_strong_bot = bot_path1 | bot_deep_cyc | bot_flat_coil
    out["bottom_score"] = np.where(
        raw_strong_bot & (~value_trap),
        np.maximum(out["bottom_score"], BOTTOM_STRONG_THRESHOLD),
        out["bottom_score"],
    )

    # Causal 5-session cooldown for Take-Profit STRONG before Uptrend guards
    has_multi_dates = (
        "symbol" in out.columns
        and "date" in out.columns
        and len(out) > 1
        and int(out.groupby("symbol")["date"].transform("count").max()) > 1
    )
    if has_multi_dates:
        tmp_tp = pd.DataFrame(
            {"symbol": out["symbol"], "date": pd.to_datetime(out["date"]), "tp": raw_tp_strong.astype(float)},
            index=out.index,
        ).sort_values(["symbol", "date"])
        prev_tp = (
            tmp_tp.groupby("symbol", sort=False)["tp"]
            .transform(lambda s: s.rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1).max().shift(1).fillna(0.0))
            .reindex(out.index)
            > 0.0
        )
    else:
        prev_tp = pd.Series(False, index=out.index)

    is_tp_strong = raw_tp_strong & (~prev_tp)
    is_tp_med = (~is_tp_strong) & (raw_tp_strong | raw_tp_med)
    out["take_profit_tier"] = np.select([is_tp_strong, is_tp_med], ["STRONG", "MEDIUM"], default="NONE")
    no_tp_block = out["take_profit_tier"] == "NONE"

    # V2_PRIMARY Core Uptrend Three-Path causal guards
    not_bear_deadcat = (vni_ma200 >= -2.0) | ((vni_ma50 >= 1.0) & (mkt_ma20 >= 55.0) & (mkt_chg5 >= -1.0))
    regime_up_clean = (
        not_bear_deadcat
        & (vni_ma50 >= 0.0)
        & ((vni_ma20 >= 0.0) | ((vni_ma50 >= 2.0) & (mkt_chg5 >= 0.0)))
        & (mkt_ma20 >= 42.0)
    )
    up_path1_pullback = (
        (out["uptrend_score"] >= 72.5)
        & (u_prec_blend >= 1.04)
        & (out["close"] > out["sma_20"])
        & (out["close"] > out["sma_50"])
        & (out["sma_20"] >= out["sma_50"] * 0.995)
        & (_col(out, "ma20_slope_5d", 0.0) >= 0.0)
        & dma20.between(0.0, 5.0)
        & (ret5 <= 6.5)
        & (_col(out, "rs_20d_vs_vnindex", 0.0) >= -1.0)
        & (atr_p <= 3.7)
        & ret1.between(0.4, 5.5)
        & (cpos >= 0.48)
        & (uwick <= 0.40)
        & (out["uptrend_flow"] >= 44.0)
        & (_col(out, "dist_days_20d", 0.0) <= 4.0)
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & q_pos_ok
        & regime_up_clean
        & liq_ok
        & no_tp_block
    )
    up_path2_stage2 = (
        (out["uptrend_score"] >= UPTREND_STRONG_THRESHOLD)
        & stage2_setup
        & ((u_prec_blend >= 1.00) | (p_mb_u >= 0.25) | (out["uptrend_rule_score"] >= 76.0))
        & not_bear_deadcat
        & (vni_ma50 >= -0.5)
        & (atr_p <= 3.6)
        & dma20.between(4.5, 21.0)
        & ret1.between(0.8, 5.8)
        & (ret5 <= 18.5)
        & (cpos >= 0.52)
        & (uwick <= 0.38)
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & q_pos_ok
        & liq_ok
        & no_tp_block
    )
    secular_vni_ok = (vni_ma50 >= -1.6) | ((vni_ma50 >= -4.5) & (vni_ret5 >= -1.0) & (_col(out, "rs_60d_vs_vnindex", 0.0) >= 6.0))
    up_path3_secular = (
        (out["uptrend_score"] >= 69.5)
        & secular_setup
        & ((u_prec_blend >= 0.90) | (out["uptrend_rule_score"] >= 60.0))
        & (out["close"] > out["sma_20"])
        & (out["sma_20"] >= out["sma_50"] * 0.985)
        & dma20.between(0.2, 5.0)
        & dma50.between(0.2, 12.0)
        & ret1.between(0.3, 5.8)
        & (ret5 <= 7.0)
        & (cpos >= 0.52)
        & (uwick <= 0.40)
        & (_col(out, "rsi_14", 50.0).between(46.0, 68.0))
        & ((_col(out, "cmf_20", 0.0) >= -0.02) | (_col(out, "obv_slope_10d", 0.0) >= 0.02) | (_col(out, "foreign_net_val_5d", 0.0) >= 2.0) | (secular_quality_score >= 68.0))
        & (_col(out, "vol_ratio_20d", 1.0) >= 0.72)
        & (_col(out, "foreign_net_pct_liq_20d", 0.0) >= -4.5)
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & secular_vni_ok
        & liq_ok
        & no_tp_block
    )
    out["is_secular_up"] = up_path3_secular
    out["is_stage2_up"] = up_path2_stage2
    raw_strong_up = up_path1_pullback | up_path2_stage2 | up_path3_secular
    out["uptrend_score"] = np.where(
        raw_strong_up & (~value_trap),
        np.maximum(out["uptrend_score"], UPTREND_STRONG_THRESHOLD),
        out["uptrend_score"],
    )

    med_up_normal = (u_prec_blend >= 0.96) & dma20.between(-1.5, 5.5) & (ret5 <= 7.5)
    raw_med_up = (
        (out["uptrend_score"] >= UPTREND_MEDIUM_THRESHOLD)
        & (
            med_up_normal
            | (stage2_setup & dma20.between(4.5, 21.0))
            | (secular_setup & dma20.between(-1.5, 5.0))
        )
        & (out["close"] > out["sma_20"] * 0.99)
        & (out["close"] > out["sma_50"])
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & (_col(out, "rs_20d_vs_vnindex", 0.0) >= -1.5)
        & (_col(out, "is_profitable", 1.0) == 1.0)
        & (~value_trap)
        & (vni_ma50 >= -2.5)
        & liq_ok
        & no_tp_block
    )
    raw_weak_up = (
        (out["uptrend_score"] >= UPTREND_WEAK_THRESHOLD)
        & (u_prec_blend >= 0.85)
        & (out["close"] > out["sma_20"])
        & dma20.between(-1.5, 7.5)
        & (_col(out, "rsi_14", 50.0).between(46.0, 70.0))
        & (_col(out, "is_profitable", 1.0) == 1.0)
        & (~value_trap)
        & liq_ok
        & no_tp_block
    )

    # Bottom 3-tier causal guards (STRONG > MEDIUM > WEAK; anti-dilution & value-trap protected)
    raw_med_bot = (
        (out["bottom_score"] >= BOTTOM_MEDIUM_THRESHOLD)
        & (_col(out, "drawdown_60d_pct", 0.0).between(-35.0, -9.0))
        & (_col(out, "drawdown_252d_pct", 0.0) >= -45.0)
        & (atr_p <= 4.0)
        & (_col(out, "rsi_14", 50.0) <= 45.0)
        & no_floor_5d
        & (_col(out, "rebound_low20_pct", 0.0) >= 0.8)
        & (ret1 >= -0.5)
        & q_pos_ok
        & liq_ok
    )
    raw_weak_bot = (
        (out["bottom_score"] >= BOTTOM_WEAK_THRESHOLD)
        & (_col(out, "drawdown_60d_pct", 0.0).between(-38.0, -10.0))
        & (atr_p <= 4.4)
        & (_col(out, "rsi_14", 50.0) <= 42.0)
        & no_floor_5d
        & (~value_trap)
        & liq_ok
    )

    # Causal 5-session cooldown: suppress repeat STRONG within prior 5 sessions on same symbol
    if has_multi_dates:
        tmp_cd = pd.DataFrame(
            {
                "symbol": out["symbol"],
                "date": pd.to_datetime(out["date"]),
                "u": raw_strong_up.astype(float),
                "b": raw_strong_bot.astype(float),
            },
            index=out.index,
        ).sort_values(["symbol", "date"])
        prev_u = (
            tmp_cd.groupby("symbol", sort=False)["u"]
            .transform(lambda s: s.rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1).max().shift(1).fillna(0.0))
            .reindex(out.index)
            > 0.0
        )
        prev_b = (
            tmp_cd.groupby("symbol", sort=False)["b"]
            .transform(lambda s: s.rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1).max().shift(1).fillna(0.0))
            .reindex(out.index)
            > 0.0
        )
    else:
        prev_u = pd.Series(False, index=out.index)
        prev_b = pd.Series(False, index=out.index)

    is_strong_up = raw_strong_up & (~prev_u)
    is_med_up = (~is_strong_up) & (raw_strong_up | raw_med_up)
    is_weak_up = (~is_strong_up) & (~is_med_up) & raw_weak_up

    is_strong_bot = raw_strong_bot & (~prev_b)
    is_med_bot = (~is_strong_bot) & (raw_strong_bot | raw_med_bot)
    is_weak_bot = (~is_strong_bot) & (~is_med_bot) & raw_weak_bot

    out["uptrend_tier"] = np.select(
        [is_strong_up, is_med_up, is_weak_up],
        ["STRONG", "MEDIUM", "WEAK"],
        default="NONE",
    )
    out["bottom_tier"] = np.select(
        [is_strong_bot, is_med_bot, is_weak_bot],
        ["STRONG", "MEDIUM", "WEAK"],
        default="NONE",
    )

    out["action_signal"] = np.select(
        [is_strong_up, is_strong_bot, is_med_up, is_med_bot, is_weak_up, is_weak_bot, is_tp_strong, is_tp_med],
        [
            "UPTREND_STRONG",
            "BOTTOM_STRONG",
            "UPTREND_MEDIUM",
            "BOTTOM_MEDIUM",
            "UPTREND_WEAK",
            "BOTTOM_WEAK",
            "TAKE_PROFIT_STRONG",
            "TAKE_PROFIT_MEDIUM",
        ],
        default="NEUTRAL",
    )

    # V10 Super-Wave (V8_STRICT high-precision 60D breakout overflow, subordinate priority <= 72.3)
    sma20_s = _col(out, "sma_20", 0.0)
    sma50_s = _col(out, "sma_50", 0.0)
    ma20_sl = _col(out, "ma20_slope_5d", 0.0)
    ma50_sl20 = _col(out, "ma50_slope_20d", 0.0)
    brk60 = _col(out, "breakout_60d_pct", -10.0)
    ddays = _col(out, "dist_days_20d", 0.0)
    vt5 = _col(out, "vol_thrust_5d", 1.0)
    vr20 = _col(out, "vol_ratio_20d", 1.0)
    cmf20 = _col(out, "cmf_20", 0.0)
    rs20 = _col(out, "rs_20d_vs_vnindex", 0.0)
    run60 = _col(out, "runup_60d_pct", 0.0)
    q_turn_ok = (
        (_col(out, "is_q_profitable", 1.0) > 0.5)
        & (
            (_col(out, "is_profitable", 1.0) == 1.0)
            | (_col(out, "turnaround_surge", 0.0) >= 0.35)
            | (_col(out, "profit_yoy_pct", 0.0) >= 25.0)
        )
        & (~value_trap)
    )
    leader_regime = regime_up_clean | (
        (vni_ma50 >= -3.5)
        & (mkt_ma20 >= 28.0)
        & (vni_ret5 >= -3.0)
        & (rs20 >= 12.0)
        & (out["uptrend_flow"] >= 68.0)
    )
    trend_aligned = (sma20_s >= sma50_s * 0.99) | ((sma20_s >= sma50_s * 0.96) & (ma20_sl >= 2.0) & (ma50_sl20 >= 0.20))
    convex_sw = (p_mb >= 0.30) | ((rs20 >= 24.0) & (out["uptrend_flow"] >= 72.0) & (out["uptrend_rule_score"] >= 66.0))
    is_superwave_up = (
        (out["close"] > sma20_s)
        & (out["close"] > sma50_s)
        & trend_aligned
        & (ma20_sl >= 0.50)
        & (ma50_sl20 >= -0.05)
        & (atr_p <= 4.55)
        & (p_atr <= 4.25)
        & brk60.between(-0.5, 7.5)
        & dma20.between(7.5, 27.5)
        & (dma50 <= 38.0)
        & (run60 <= 62.0)
        & ret1.between(1.5, 7.0)
        & ret5.between(7.5, 25.0)
        & (cpos >= 0.55)
        & (uwick <= 0.35)
        & (ddays <= 4.0)
        & convex_sw
        & (out["uptrend_rule_score"] >= 66.5)
        & (out["uptrend_flow"] >= 70.0)
        & ((vt5 >= 1.70) | (vr20 >= 1.40))
        & (cmf20 >= 0.05)
        & (rs20 >= 12.0)
        & not_bear_deadcat
        & leader_regime
        & q_turn_ok
        & liq_ok
        & no_tp_block
    )
    out["is_superwave_up"] = is_superwave_up

    is_v2_up_s = out["action_signal"] == "UPTREND_STRONG"
    sw_boost_score = np.maximum(
        UPTREND_STRONG_THRESHOLD,
        73.0 + 4.0 * np.clip((np.asarray(p_mb, dtype=np.float64) - 0.25) * 4.0, 0.0, 2.0),
    )
    out["uptrend_score"] = np.where(
        is_superwave_up & (~value_trap),
        np.maximum(out["uptrend_score"], sw_boost_score),
        out["uptrend_score"],
    ).clip(0.0, 100.0)

    if has_multi_dates:
        tmp_sw_cd = pd.DataFrame(
            {
                "symbol": out["symbol"],
                "date": pd.to_datetime(out["date"]),
                "sw": (is_superwave_up & (~value_trap)).astype(float),
                "v2u": is_v2_up_s.astype(float),
            },
            index=out.index,
        ).sort_values(["symbol", "date"])
        prev_sw = (
            tmp_sw_cd.groupby("symbol", sort=False)["sw"]
            .transform(lambda s: s.rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1).max().shift(1).fillna(0.0))
            .reindex(out.index)
            > 0.0
        )
        v2_recent = (
            tmp_sw_cd.groupby("symbol", sort=False)["v2u"]
            .transform(lambda s: s.rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1).max().shift(1).fillna(0.0))
            .reindex(out.index)
            > 0.0
        )
    else:
        prev_sw = pd.Series(False, index=out.index)
        v2_recent = pd.Series(False, index=out.index)

    add_sw = is_superwave_up & (~value_trap) & (~prev_sw) & (~is_v2_up_s) & (~v2_recent)
    out["is_added_sw"] = add_sw.to_numpy(dtype=bool)
    if add_sw.any():
        out.loc[add_sw, "action_signal"] = "UPTREND_STRONG"
        out.loc[add_sw, "uptrend_tier"] = "STRONG"
        out.loc[add_sw, "uptrend_score"] = np.minimum(out.loc[add_sw, "uptrend_score"].astype(float), 72.3)

    out["signal_family"] = np.where(
        out["action_signal"].str.startswith("UPTREND_"),
        "UPTREND",
        np.where(
            out["action_signal"].str.startswith("BOTTOM_"),
            "BOTTOM",
            np.where(out["action_signal"].str.startswith("TAKE_PROFIT_"), "TAKE_PROFIT", "NONE"),
        ),
    )
    out["signal_tier"] = np.where(
        out["action_signal"].str.endswith("_STRONG"),
        "STRONG",
        np.where(
            out["action_signal"].str.endswith("_MEDIUM"),
            "MEDIUM",
            np.where(out["action_signal"].str.endswith("_WEAK"), "WEAK", "NONE"),
        ),
    )
    return compute_trade_plan(out)


# ---------------------------------------------------------------------------
# Out-of-Sample HOSE Backtester (2025-2026) with T+2.5 Settlement & Costs
# ---------------------------------------------------------------------------

def _simulate_strategy(
    scored_panel: pd.DataFrame,
    signal_col: pd.Series,
    strategy_name: str,
    start_date: str = "2025-01-01",
    end_date: str = "2026-10-15",
    max_hold_sessions: int = 35,
    round_trip_cost_pct: float = 0.55,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    df = scored_panel[
        (scored_panel["date"] >= pd.Timestamp(start_date)) & (scored_panel["date"] <= pd.Timestamp(end_date))
    ].copy()
    df["_sig"] = signal_col.loc[df.index].astype(bool)

    trades: list[dict[str, Any]] = []
    for sym, grp in df.groupby("symbol", sort=False):
        grp = grp.sort_values("date").reset_index(drop=True)
        n = len(grp)
        i = 0
        while i < n - 5:
            if not grp.at[i, "_sig"]:
                i += 1
                continue

            entry_idx = i + 1
            if entry_idx + 3 >= n:
                break
            entry_price = float(grp.at[entry_idx, "open"])
            if not np.isfinite(entry_price) or entry_price <= 0:
                i += 1
                continue

            close_sig = float(grp.at[i, "close"])
            close_raw_sig = float(grp.at[i, "close_raw"]) if "close_raw" in grp.columns else close_sig
            adj_factor = (close_sig / close_raw_sig) if (close_raw_sig > 0 and close_sig > 0) else 1.0

            if "buy_zone_high" in grp.columns and np.isfinite(grp.at[i, "buy_zone_high"]):
                buy_zone_hi_adj = float(grp.at[i, "buy_zone_high"]) * adj_factor
                if entry_price > buy_zone_hi_adj * 1.01:
                    i += 1
                    continue

            stop_px = (
                float(grp.at[i, "stop_loss"]) * adj_factor
                if "stop_loss" in grp.columns and np.isfinite(grp.at[i, "stop_loss"])
                else entry_price * 0.925
            )
            target_px = (
                float(grp.at[i, "target_1"]) * adj_factor
                if "target_1" in grp.columns and np.isfinite(grp.at[i, "target_1"])
                else entry_price * 1.15
            )
            trail_trigger = (
                float(grp.at[i, "trail_trigger"]) * adj_factor
                if "trail_trigger" in grp.columns and np.isfinite(grp.at[i, "trail_trigger"])
                else float("inf")
            )

            active_stop = stop_px
            highest_close = float(grp.at[entry_idx, "close"])
            for k in range(entry_idx + 1, min(n, entry_idx + 3)):
                highest_close = max(highest_close, float(grp.at[k, "close"]))
                if float(grp.at[k, "high"]) >= trail_trigger:
                    atr_k = float(grp.at[k, "atr_14"]) if "atr_14" in grp.columns else entry_price * 0.025
                    active_stop = max(active_stop, entry_price * 1.006, highest_close - 2.2 * atr_k)

            exit_idx = min(n - 1, entry_idx + max_hold_sessions)
            exit_reason = "TIME_EXIT"
            exit_price = float(grp.at[exit_idx, "close"])

            for j in range(entry_idx + 3, min(n, entry_idx + max_hold_sessions + 1)):
                open_j = float(grp.at[j, "open"])
                low_j = float(grp.at[j, "low"])
                high_j = float(grp.at[j, "high"])
                close_j = float(grp.at[j, "close"])
                trailed = active_stop > stop_px * 1.0001

                if open_j <= active_stop:
                    exit_idx = j
                    exit_price = open_j
                    exit_reason = "TRAILING_STOP" if trailed else "STOP_LOSS"
                    break
                if open_j >= target_px:
                    exit_idx = j
                    exit_price = open_j
                    exit_reason = "TAKE_PROFIT"
                    break
                if low_j <= active_stop:
                    exit_idx = j
                    exit_price = active_stop
                    exit_reason = "TRAILING_STOP" if trailed else "STOP_LOSS"
                    break
                if high_j >= target_px:
                    exit_idx = j
                    exit_price = target_px
                    exit_reason = "TAKE_PROFIT"
                    break

                highest_close = max(highest_close, close_j)
                if high_j >= trail_trigger:
                    atr_j = float(grp.at[j, "atr_14"]) if "atr_14" in grp.columns else entry_price * 0.025
                    active_stop = max(active_stop, entry_price * 1.006, highest_close - 2.2 * atr_j)

            gross_ret = (exit_price / entry_price - 1.0) * 100.0
            net_ret = gross_ret - round_trip_cost_pct
            trades.append(
                {
                    "strategy": strategy_name,
                    "symbol": sym,
                    "entry_date": grp.at[entry_idx, "date"].strftime("%Y-%m-%d"),
                    "exit_date": grp.at[exit_idx, "date"].strftime("%Y-%m-%d"),
                    "hold_sessions": int(exit_idx - entry_idx),
                    "entry_price": round(entry_price, 1),
                    "exit_price": round(exit_price, 1),
                    "net_return_pct": round(net_ret, 2),
                    "exit_reason": exit_reason,
                    "bottom_score": round(float(grp.at[i, "bottom_score"]), 1),
                    "uptrend_score": round(float(grp.at[i, "uptrend_score"]), 1),
                }
            )
            i = exit_idx + 2

    t_df = pd.DataFrame(trades)
    if t_df.empty:
        return t_df, {
            "strategy": strategy_name, "n_trades": 0, "win_rate_pct": 0.0,
            "avg_return_pct": 0.0, "median_return_pct": 0.0, "profit_factor": 0.0,
        }

    wins = t_df[t_df["net_return_pct"] > 0]["net_return_pct"]
    losses = t_df[t_df["net_return_pct"] <= 0]["net_return_pct"].abs()
    pf = float(wins.sum() / losses.sum()) if losses.sum() > 0 else float("inf")

    metrics = {
        "strategy": strategy_name,
        "n_trades": int(len(t_df)),
        "unique_symbols": int(t_df["symbol"].nunique()),
        "win_rate_pct": float((t_df["net_return_pct"] > 0).mean() * 100.0),
        "avg_return_pct": float(t_df["net_return_pct"].mean()),
        "median_return_pct": float(t_df["net_return_pct"].median()),
        "avg_hold_sessions": float(t_df["hold_sessions"].mean()),
        "profit_factor": round(pf, 2),
        "take_profit_pct_trades": float((t_df["exit_reason"] == "TAKE_PROFIT").mean() * 100.0),
        "stop_loss_pct_trades": float((t_df["exit_reason"] == "STOP_LOSS").mean() * 100.0),
    }
    return t_df, metrics


def run_oos_backtest(
    panel_with_fwd: pd.DataFrame,
    bundle: dict[str, Any],
    save: bool = True,
) -> dict[str, Any]:
    """Score full panel and backtest all 6 signal tiers strictly out-of-sample (2025-2026)."""
    scored = score_dataframe(panel_with_fwd, bundle)

    sig_bot_s = scored["action_signal"] == "BOTTOM_STRONG"
    sig_bot_m = scored["action_signal"] == "BOTTOM_MEDIUM"
    sig_bot_w = scored["action_signal"] == "BOTTOM_WEAK"
    sig_up_s = scored["action_signal"] == "UPTREND_STRONG"
    sig_up_m = scored["action_signal"] == "UPTREND_MEDIUM"
    sig_up_w = scored["action_signal"] == "UPTREND_WEAK"
    sig_combined = sig_bot_s | sig_up_s

    tier_defs = [
        ("BOTTOM_STRONG", sig_bot_s),
        ("BOTTOM_MEDIUM", sig_bot_m),
        ("BOTTOM_WEAK", sig_bot_w),
        ("UPTREND_STRONG", sig_up_s),
        ("UPTREND_MEDIUM", sig_up_m),
        ("UPTREND_WEAK", sig_up_w),
        ("COMBINED_STRONG", sig_combined),
    ]
    trade_frames: list[pd.DataFrame] = []
    strategies: list[dict[str, Any]] = []
    for name, mask in tier_defs:
        t_df, metrics = _simulate_strategy(scored, mask, name)
        if not t_df.empty:
            trade_frames.append(t_df)
        strategies.append(metrics)

    oos_vni = scored[["date", "vnindex_close"]].drop_duplicates("date").sort_values("date")
    oos_vni = oos_vni[(oos_vni["date"] >= pd.Timestamp("2025-01-01")) & (oos_vni["date"] <= pd.Timestamp("2026-10-15"))]
    vni_bh = (
        float((oos_vni["vnindex_close"].iloc[-1] / oos_vni["vnindex_close"].iloc[0] - 1.0) * 100.0)
        if len(oos_vni) >= 2
        else 0.0
    )

    all_trades = pd.concat(trade_frames, ignore_index=True) if trade_frames else pd.DataFrame()
    summary = {
        "oos_window": "2025-01-01 -> 2026-10-15",
        "oos_bottom_auc": bundle.get("oos_bottom_auc"),
        "oos_uptrend_auc": bundle.get("oos_uptrend_auc"),
        "oos_mb_bottom_auc": bundle.get("oos_mb_bottom_auc"),
        "oos_mb_uptrend_auc": bundle.get("oos_mb_uptrend_auc"),
        "purged_cv_bottom_aucs": bundle.get("purged_cv_bottom_aucs"),
        "purged_cv_uptrend_aucs": bundle.get("purged_cv_uptrend_aucs"),
        "purged_cv_mb_bottom_aucs": bundle.get("purged_cv_mb_bottom_aucs"),
        "purged_cv_mb_uptrend_aucs": bundle.get("purged_cv_mb_uptrend_aucs"),
        "purged_cv_bottom_ic": bundle.get("purged_cv_bottom_ic"),
        "purged_cv_uptrend_ic": bundle.get("purged_cv_uptrend_ic"),
        "purged_cv_corr_atr_bottom": bundle.get("purged_cv_corr_atr_bottom"),
        "purged_cv_corr_atr_uptrend": bundle.get("purged_cv_corr_atr_uptrend"),
        "oos_ic_by_year": bundle.get("oos_ic_by_year"),
        "oos_corr_atr_by_year": bundle.get("oos_corr_atr_by_year"),
        "holdout_ic": bundle.get("holdout_ic"),
        "vnindex_buy_hold_pct": round(vni_bh, 2),
        "strategies": strategies,
    }

    if save:
        all_trades.to_csv(OUTPUTS_DIR / "backtest_trades_2025_2026.csv", index=False)
        with open(OUTPUTS_DIR / "backtest_summary.json", "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

        lines = [
            "# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai",
            "",
            f"- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `{summary['oos_window']}`",
            f"- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`{bundle.get('oos_bottom_auc', 0):.3f}`** | Uptrend Model = **`{bundle.get('oos_uptrend_auc', 0):.3f}`**",
            "- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.",
            f"- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `{vni_bh:+.2f}%`",
            "",
            "| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for m in summary["strategies"]:
            lines.append(
                f"| {m['strategy']} | {m['n_trades']} | {m.get('unique_symbols', 0)} | **{m['win_rate_pct']:.1f}%** | {m['avg_return_pct']:+.2f}% | {m['median_return_pct']:+.2f}% | **{m['profit_factor']:.2f}** | {m.get('avg_hold_sessions', 0):.1f} |"
            )
        (OUTPUTS_DIR / "backtest_2025_2026_report.md").write_text("\n".join(lines), encoding="utf-8")

    return {"summary": summary, "trades": all_trades, "scored_panel": scored}
