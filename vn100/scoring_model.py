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
]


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
    # Winsorize YoY/accel outliers from low-base recoveries (e.g., +227%..+500%)
    d["profit_yoy_clean"] = _col_raw(d, "profit_yoy_pct").clip(-80.0, 120.0)
    d["profit_accel_clean"] = _col_raw(d, "profit_accel_pct").clip(-80.0, 100.0)
    if "q_profit" in d.columns:
        qp = _col_raw(d, "q_profit")
        d["is_q_profitable"] = np.where(qp.notna(), (qp > 0.0).astype(float), _col(d, "is_profitable", 0.5))
    else:
        d["is_q_profitable"] = _col(d, "is_profitable", 0.5)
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
        ("roe_over_pb", True),
        ("rs_20d_vs_vnindex", True),
        ("rs_60d_vs_vnindex", True),
        ("cmf_20", True),
        ("obv_slope_10d", True),
        ("foreign_net_pct_liq_5d", True),
        ("rebound_low20_pct", True),
        ("atr_14_pct", True),
        ("bb_width_pct_rank_252d", True),
        ("profit_yoy_clean", True),
        ("dist_ma20_pct", True),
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

    stop_bottom = np.minimum(np.maximum(px * 0.915, px - 2.3 * atr_raw), px * 0.945)
    stop_uptrend = np.minimum(
        np.maximum(px * 0.920, np.minimum(low20_raw * 0.99, px - 2.2 * atr_raw)),
        px * 0.945,
    )
    stop = np.where(is_bottom, stop_bottom, stop_uptrend)

    risk = np.maximum(px * 0.03, px - stop)
    t1 = np.where(is_bottom, px + 1.75 * risk, px + 1.85 * risk)
    t2 = np.where(is_bottom, px + 2.90 * risk, px + 3.10 * risk)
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
    feat = df if "cs_quality_value" in df.columns else _add_quant_features(df)
    out = pd.DataFrame(index=df.index)

    # --- BOTTOM ZONE SUB-SCORES (0-100) ---
    turn_candle = np.maximum(_col(feat, "hammer_flag", 0.0), _col(feat, "bullish_engulfing_flag", 0.0))
    turn_bar = ((_col(feat, "ret_1d", 0.0) > 0.0) & (_col(feat, "close_pos_in_bar", 0.5) >= 0.50)).astype(float) * 0.85
    b_tech = (
        0.18 * _ramp_low(_col(feat, "rsi_14", 50.0), 30.0, 46.0)
        + 0.20 * _band(_col(feat, "drawdown_60d_pct", 0.0), -26.0, -9.0)
        + 0.16 * _ramp_high(_col(feat, "drawdown_252d_pct", 0.0), -45.0, -15.0)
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

    b_fund = (
        0.30 * _ramp_low(_col(feat, "pb_pct_rank_3y", 0.5), 0.15, 0.55)
        + 0.22 * _ramp_low(_col(feat, "pe_pct_rank_3y", 0.5), 0.15, 0.60)
        + 0.14 * _ramp_low(_col(feat, "pb_rel_sector", 1.0), 0.75, 1.25)
        + 0.14 * _ramp_high(_col(feat, "roe_pct", 10.0), 6.0, 18.0)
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
    u_tech = (
        0.12 * above_ma20
        + 0.10 * sma20_gt_sma50
        + 0.10 * _ramp_high(_col(feat, "ma20_slope_5d", 0.0), -0.5, 2.5)
        + 0.10 * _ramp_high(_col(feat, "rs_20d_vs_vnindex", 0.0), -2.0, 8.0)
        + 0.08 * _ramp_high(_col(feat, "rs_60d_vs_vnindex", 0.0), -3.0, 14.0)
        + 0.16 * _ramp_low(_col(feat, "atr_14_pct", 2.5), 1.6, 3.8)
        + 0.12 * _band(_col(feat, "dist_ma20_pct", 2.0), 0.5, 5.5)
        + 0.12 * _band(_col(feat, "rsi_14", 55.0), 50.0, 66.0)
        + 0.10 * _ramp_high(_col(feat, "macd_hist_pct", 0.0), -0.05, 0.45)
    ) * 100.0

    u_flow = (
        0.28 * _ramp_high(_col(feat, "cmf_20", 0.0), -0.02, 0.18)
        + 0.24 * _ramp_high(_col(feat, "obv_slope_10d", 0.0), 0.0, 0.25)
        + 0.18 * _ramp_high(_col(feat, "vol_ratio_20d", 1.0), 0.9, 1.9)
        + 0.10 * _col(feat, "pocket_pivot_flag", 0.0)
        + 0.10 * _ramp_high(_col(feat, "foreign_net_val_5d", 0.0), -2.0, 20.0)
        + 0.10 * _ramp_high(_col(feat, "order_imbalance_pct", 0.0), -5.0, 15.0)
    ) * 100.0

    u_fund = (
        0.15 * _col(feat, "is_profitable", 0.5)
        + 0.15 * _col(feat, "is_q_profitable", 0.5)
        + 0.24 * _ramp_high(_col(feat, "roe_pct", 10.0), 8.0, 22.0)
        + 0.20 * _ramp_low(_col(feat, "pe_pit", 15.0), 8.0, 26.0)
        + 0.16 * _ramp_high(_col(feat, "profit_yoy_clean", 0.0), -5.0, 35.0)
        + 0.10 * _ramp_high(_col(feat, "profit_accel_clean", 0.0), -10.0, 25.0)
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
    y_bot_all = _compute_next_open_targets(p, tp_pct=12.0, sl_pct=-7.5, max_bars=35, max_target_date=None)
    y_up_all = _compute_next_open_targets(p, tp_pct=13.0, sl_pct=-7.5, max_bars=35, max_target_date=None)

    feat_cols_b = [c for c in ML_FEATURES_BOTTOM if c in p.columns]
    feat_cols_u = [c for c in ML_FEATURES_STATIONARY if c in p.columns]
    X_b = p[feat_cols_b].astype(float)
    X_u = p[feat_cols_u].astype(float)

    purged_folds = [
        ("2022", "2021-10-15", "2022-01-01", "2022-12-31"),
        ("2023", "2022-10-15", "2023-01-01", "2023-12-31"),
        ("2024", "2023-10-15", "2024-01-01", "2024-12-31"),
    ]
    cv_b_aucs: list[float] = []
    cv_u_aucs: list[float] = []
    for _, tr_end, va_s, va_e in purged_folds:
        tr_end_ts = min(split_ts, pd.Timestamp(tr_end))
        va_s_ts = pd.Timestamp(va_s)
        va_e_ts = min(split_ts, pd.Timestamp(va_e))
        tr_b_f = (p["date"] <= tr_end_ts) & np.isfinite(y_bot_train) & (p["drawdown_60d_pct"] <= -6.0)
        va_b_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(y_bot_train) & (p["drawdown_60d_pct"] <= -6.0)
        if tr_b_f.sum() > 200 and va_b_f.sum() > 50 and len(np.unique(y_bot_train[va_b_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_b.loc[tr_b_f], y_bot_train[tr_b_f].astype(int), min_leaf=450, l2_reg=35.0)
            cv_b_aucs.append(float(roc_auc_score(y_bot_train[va_b_f].astype(int), _predict_ensemble(lr_f, gb_f, X_b.loc[va_b_f]))))

        valid_u_all = p["close"] >= p["sma_20"] * 0.98
        tr_u_f = (p["date"] <= tr_end_ts) & np.isfinite(y_up_train) & valid_u_all
        va_u_f = (p["date"] >= va_s_ts) & (p["date"] <= va_e_ts) & np.isfinite(y_up_train) & valid_u_all
        if tr_u_f.sum() > 200 and va_u_f.sum() > 50 and len(np.unique(y_up_train[va_u_f])) > 1:
            lr_f, gb_f = _fit_ensemble(X_u.loc[tr_u_f], y_up_train[tr_u_f].astype(int), min_leaf=500, l2_reg=40.0)
            cv_u_aucs.append(float(roc_auc_score(y_up_train[va_u_f].astype(int), _predict_ensemble(lr_f, gb_f, X_u.loc[va_u_f]))))

    train_b_mask = (p["date"] <= split_ts) & np.isfinite(y_bot_train) & (p["drawdown_60d_pct"] <= -6.0)
    test_b_mask = (p["date"] > split_ts) & np.isfinite(y_bot_all) & (p["drawdown_60d_pct"] <= -6.0)
    lr_bot, gb_bot = _fit_ensemble(X_b.loc[train_b_mask], y_bot_train[train_b_mask].astype(int), min_leaf=450, l2_reg=35.0)

    valid_u = p["close"] >= p["sma_20"] * 0.98
    train_u_mask = (p["date"] <= split_ts) & np.isfinite(y_up_train) & valid_u
    test_u_mask = (p["date"] > split_ts) & np.isfinite(y_up_all) & valid_u
    lr_up, gb_up = _fit_ensemble(X_u.loc[train_u_mask], y_up_train[train_u_mask].astype(int), min_leaf=500, l2_reg=40.0)

    oos_b_auc = (
        float(roc_auc_score(y_bot_all[test_b_mask].astype(int), _predict_ensemble(lr_bot, gb_bot, X_b.loc[test_b_mask])))
        if test_b_mask.sum() > 100 and len(np.unique(y_bot_all[test_b_mask])) > 1
        else np.nan
    )
    oos_u_auc = (
        float(roc_auc_score(y_up_all[test_u_mask].astype(int), _predict_ensemble(lr_up, gb_up, X_u.loc[test_u_mask])))
        if test_u_mask.sum() > 100 and len(np.unique(y_up_all[test_u_mask])) > 1
        else np.nan
    )

    bundle = {
        "feature_cols": feat_cols_b,
        "feature_cols_uptrend": feat_cols_u,
        "lr_weight": 0.65,
        "model_bottom_lr": lr_bot,
        "model_bottom": gb_bot,
        "model_uptrend_lr": lr_up,
        "model_uptrend": gb_up,
        "split_date": split_date,
        "oos_bottom_auc": oos_b_auc,
        "oos_uptrend_auc": oos_u_auc,
        "purged_cv_bottom_aucs": cv_b_aucs,
        "purged_cv_uptrend_aucs": cv_u_aucs,
        "bottom_base_rate": float(np.mean(y_bot_train[train_b_mask])),
        "uptrend_base_rate": float(np.mean(y_up_train[train_u_mask])),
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
        p_b = _predict_ensemble(bundle["model_bottom_lr"], bundle["model_bottom"], X_b, lr_weight=lr_w)
    else:
        p_b = bundle["model_bottom"].predict_proba(X_b)[:, 1]

    if "model_uptrend_lr" in bundle:
        p_u = _predict_ensemble(bundle["model_uptrend_lr"], bundle["model_uptrend"], X_u, lr_weight=lr_w)
    else:
        p_u = bundle["model_uptrend"].predict_proba(X_u)[:, 1]

    # Ratio scaling anchored on training base rates avoids 2022 bear-tail z-score compression
    b_scale = np.clip((p_b / max(0.05, float(bundle["bottom_base_rate"]) * 1.15)) * 100.0, 0.0, 100.0)
    u_scale = np.clip(p_u * 185.0, 0.0, 100.0)

    raw_b = 0.78 * np.clip(out["bottom_rule_score"] * 1.09, 0.0, 100.0) + 0.22 * b_scale
    raw_u = 0.35 * out["uptrend_rule_score"] + 0.65 * u_scale

    # Hard domain guards & value-trap caps
    q_loss = (
        (_col_raw(out, "q_profit") <= 0.0).fillna(False)
        if "q_profit" in out.columns
        else pd.Series(False, index=out.index)
    )
    severe_decay = (_col(out, "profit_yoy_pct", 0.0) < -35.0) & (_col(out, "profit_qoq_pct", 0.0) < -25.0)
    value_trap = q_loss | severe_decay

    not_pullback = _col(out, "drawdown_60d_pct", 0.0) > -6.0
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
    out["ml_bottom_prob"] = p_b
    out["ml_uptrend_prob"] = p_u

    liq_ok = _compute_causal_adtv_bn(out) >= MIN_ADTV_20D_BN
    vni_ma50 = _col(out, "vnindex_dist_ma50_pct", 0.0)
    vni_ma200 = _col(out, "vnindex_dist_ma200_pct", 0.0)
    vni_ret5 = _col(out, "vnindex_ret_5d", 0.0)
    vni_ret1 = _col(out, "vnindex_ret_1d", 0.0)
    mkt_rsi30 = _col(out, "mkt_pct_rsi_lt30", 0.0)
    mkt_chg5 = _col(out, "mkt_ma20_chg5d", 0.0)

    # Bottom signal quality guards: preserve WATCH_BOTTOM_ZONE alpha while blocking falling-knife & value traps
    turn_ok = (
        (_col(out, "rebound_low20_pct", 0.0) >= 1.0)
        & (_col(out, "floor_hits_5d", 0.0) == 0.0)
        & (_col(out, "floor_hit_flag", 0.0) == 0.0)
        & (_col(out, "ret_1d", 0.0) >= 0.2)
        & (_col(out, "close_pos_in_bar", 0.5) >= 0.45)
    )
    solvency_ok = ((_col(out, "is_profitable", 1.0) == 1.0) | (_col(out, "pb_pct_rank_3y", 0.5) <= 0.35)) & (~value_trap)
    bear_cap_ok = (
        (vni_ret5 >= -1.0)
        & (vni_ret1 >= 0.0)
        & (mkt_chg5 >= 0.0)
        & ((vni_ma200 >= -3.5) | (mkt_rsi30 >= 20.0))
    )
    raw_strong_bot = (
        (out["bottom_score"] >= BOTTOM_STRONG_THRESHOLD)
        & (_col(out, "drawdown_60d_pct", 0.0).between(-32.0, -9.0))
        & (_col(out, "drawdown_252d_pct", 0.0) >= -40.0)
        & (_col(out, "atr_14_pct", 2.5) <= 3.8)
        & (_col(out, "rsi_14", 50.0) <= 46.0)
        & turn_ok
        & solvency_ok
        & bear_cap_ok
        & liq_ok
    )

    # Uptrend 3-tier causal guards (STRONG > MEDIUM > WEAK; strictly <=2024-12-31 calibrated)
    raw_strong_up = (
        (out["uptrend_score"] >= UPTREND_STRONG_THRESHOLD)
        & (out["ml_uptrend_prob"] >= 0.40)
        & (out["close"] > out["sma_20"])
        & (out["close"] > out["sma_50"])
        & (out["sma_20"] >= out["sma_50"] * 0.995)
        & (_col(out, "rs_20d_vs_vnindex", 0.0) >= -1.5)
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & (_col(out, "dist_ma20_pct", 0.0).between(-1.0, 5.0))
        & (_col(out, "ret_5d", 0.0) <= 6.5)
        & (_col(out, "is_profitable", 1.0) == 1.0)
        & (~value_trap)
        & (vni_ma50 >= -1.0)
        & liq_ok
    )
    raw_med_up = (
        (out["uptrend_score"] >= UPTREND_MEDIUM_THRESHOLD)
        & (out["ml_uptrend_prob"] >= 0.35)
        & (out["close"] > out["sma_20"])
        & (out["close"] > out["sma_50"])
        & (_col(out, "ceiling_hit_flag", 0.0) == 0.0)
        & (_col(out, "dist_ma20_pct", 0.0).between(-1.5, 5.5))
        & (_col(out, "ret_5d", 0.0) <= 7.5)
        & (_col(out, "rs_20d_vs_vnindex", 0.0) >= -1.5)
        & (_col(out, "is_profitable", 1.0) == 1.0)
        & (~value_trap)
        & (vni_ma50 >= -2.5)
        & liq_ok
    )
    raw_weak_up = (
        (out["uptrend_score"] >= UPTREND_WEAK_THRESHOLD)
        & (out["ml_uptrend_prob"] >= 0.28)
        & (out["close"] > out["sma_20"])
        & (_col(out, "dist_ma20_pct", 0.0).between(-1.5, 7.5))
        & (_col(out, "rsi_14", 50.0).between(46.0, 70.0))
        & (_col(out, "is_profitable", 1.0) == 1.0)
        & (~value_trap)
        & liq_ok
    )

    # Bottom 3-tier causal guards (STRONG > MEDIUM > WEAK; anti-dilution & value-trap protected)
    raw_med_bot = (
        (out["bottom_score"] >= BOTTOM_MEDIUM_THRESHOLD)
        & (_col(out, "drawdown_60d_pct", 0.0).between(-35.0, -9.0))
        & (_col(out, "drawdown_252d_pct", 0.0) >= -45.0)
        & (_col(out, "atr_14_pct", 2.5) <= 4.0)
        & (_col(out, "rsi_14", 50.0) <= 45.0)
        & (_col(out, "floor_hits_5d", 0.0) == 0.0)
        & (_col(out, "rebound_low20_pct", 0.0) >= 0.8)
        & (_col(out, "ret_1d", 0.0) >= -0.5)
        & solvency_ok
        & liq_ok
    )
    raw_weak_bot = (
        (out["bottom_score"] >= BOTTOM_WEAK_THRESHOLD)
        & (_col(out, "drawdown_60d_pct", 0.0).between(-38.0, -10.0))
        & (_col(out, "atr_14_pct", 2.5) <= 4.4)
        & (_col(out, "rsi_14", 50.0) <= 42.0)
        & (_col(out, "floor_hits_5d", 0.0) == 0.0)
        & (~value_trap)
        & liq_ok
    )

    # Causal 5-session cooldown: suppress repeat STRONG within prior 5 sessions on same symbol
    has_multi_dates = (
        "symbol" in out.columns
        and "date" in out.columns
        and len(out) > 1
        and int(out.groupby("symbol")["date"].transform("count").max()) > 1
    )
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
        [is_strong_up, is_strong_bot, is_med_up, is_med_bot, is_weak_up, is_weak_bot],
        ["UPTREND_STRONG", "BOTTOM_STRONG", "UPTREND_MEDIUM", "BOTTOM_MEDIUM", "UPTREND_WEAK", "BOTTOM_WEAK"],
        default="NEUTRAL",
    )
    out["signal_family"] = np.where(
        out["action_signal"].str.startswith("UPTREND_"),
        "UPTREND",
        np.where(out["action_signal"].str.startswith("BOTTOM_"), "BOTTOM", "NONE"),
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
        "purged_cv_bottom_aucs": bundle.get("purged_cv_bottom_aucs"),
        "purged_cv_uptrend_aucs": bundle.get("purged_cv_uptrend_aucs"),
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
