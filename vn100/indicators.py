"""Strictly causal feature & indicator engine shared by historical analysis and real-time scanner."""

from __future__ import annotations

import numpy as np
import pandas as pd

from vn100.config import ANALYSIS_START_DATE, DATA_DIR, ML_NEWS_SOURCES


def _wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.where(avg_loss > 0, 100.0).where(avg_gain.notna())


def _wilder_atr_adx(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    plus_di = 100.0 * (
        pd.Series(plus_dm, index=close.index).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
        / atr.replace(0.0, np.nan)
    )
    minus_di = 100.0 * (
        pd.Series(minus_dm, index=close.index).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
        / atr.replace(0.0, np.nan)
    )
    dx = 100.0 * ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan))
    adx = dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    return atr, adx, plus_di, minus_di


def compute_stock_technicals_and_flow(df: pd.DataFrame) -> pd.DataFrame:
    """Strictly causal technical + split-adjusted volume flow + secular/distribution features."""
    d = df.sort_values("date").copy()
    c = d["close"].astype(float)
    o = d["open"].astype(float)
    h_in = d["high"].astype(float)
    l_in = d["low"].astype(float)
    h = pd.Series(np.maximum.reduce([h_in.to_numpy(), o.to_numpy(), c.to_numpy()]), index=d.index)
    l = pd.Series(np.minimum.reduce([l_in.to_numpy(), o.to_numpy(), c.to_numpy()]), index=d.index)
    d["high"] = h
    d["low"] = l

    v = d["volume"].astype(float).fillna(0.0)
    v_eff = d["volume_effective"].astype(float) if "volume_effective" in d.columns else v
    c_raw = d["close_raw"].astype(float).fillna(c) if "close_raw" in d.columns else c

    # Split-adjusted share volume (c * v_adj == c_raw * v; raw d["volume"] & d["vol_ma20"] preserved for ADTV)
    split_vol_mult = np.where((c > 0.0) & (c_raw > 0.0), c_raw / c, 1.0)
    v_hist_adj = v * split_vol_mult
    v_adj = v_eff * split_vol_mult

    floor_p = d["floor_price"].astype(float) if "floor_price" in d.columns else pd.Series(np.nan, index=d.index)
    ceil_p = d["ceiling_price"].astype(float) if "ceiling_price" in d.columns else pd.Series(np.nan, index=d.index)
    match_val = d["match_val"].astype(float).fillna(c_raw * v) if "match_val" in d.columns else (c_raw * v)
    deal_val = d["deal_val"].astype(float).fillna(0.0) if "deal_val" in d.columns else pd.Series(0.0, index=d.index)
    f_net = d["foreign_net_val"].astype(float).fillna(0.0) if "foreign_net_val" in d.columns else pd.Series(0.0, index=d.index)
    buy_ord = d["buy_orders"].astype(float).fillna(0.0) if "buy_orders" in d.columns else pd.Series(0.0, index=d.index)
    sell_ord = d["sell_orders"].astype(float).fillna(0.0) if "sell_orders" in d.columns else pd.Series(0.0, index=d.index)
    buy_ord_v = d["buy_order_vol"].astype(float).fillna(0.0) if "buy_order_vol" in d.columns else pd.Series(0.0, index=d.index)
    sell_ord_v = d["sell_order_vol"].astype(float).fillna(0.0) if "sell_order_vol" in d.columns else pd.Series(0.0, index=d.index)

    # Returns & Moving Averages
    d["ret_1d"] = c.pct_change(1) * 100.0
    d["ret_5d"] = c.pct_change(5) * 100.0
    d["ret_20d"] = c.pct_change(20) * 100.0
    d["ret_60d"] = c.pct_change(60) * 100.0
    d["ret_120d"] = c.pct_change(120) * 100.0
    d["ret_252d"] = c.pct_change(252) * 100.0
    d["ret_60d_prev5"] = ((c.shift(5) / c.shift(60).replace(0.0, np.nan) - 1.0) * 100.0).clip(-70.0, 150.0)

    d["ema_10"] = c.ewm(span=10, adjust=False).mean()
    d["sma_20"] = c.rolling(20, min_periods=10).mean()
    d["sma_50"] = c.rolling(50, min_periods=25).mean()
    d["sma_200"] = c.rolling(200, min_periods=100).mean()

    d["dist_ma20_pct"] = (c / d["sma_20"] - 1.0) * 100.0
    d["dist_ma50_pct"] = (c / d["sma_50"] - 1.0) * 100.0
    d["dist_ma200_pct"] = (c / d["sma_200"] - 1.0) * 100.0
    d["sma20_over_sma50_pct"] = (d["sma_20"] / d["sma_50"] - 1.0) * 100.0
    d["ma20_slope_5d"] = (d["sma_20"] / d["sma_20"].shift(5) - 1.0) * 100.0
    d["ma50_slope_5d"] = (d["sma_50"] / d["sma_50"].shift(5) - 1.0) * 100.0
    d["ma50_slope_20d"] = (d["sma_50"] / d["sma_50"].shift(20) - 1.0) * 100.0
    d["ma200_slope_20d"] = (d["sma_200"] / d["sma_200"].shift(20) - 1.0) * 100.0
    d["above_ma50_ratio_60d"] = (c > d["sma_50"]).astype(float).rolling(60, min_periods=20).mean()

    # Oscillators
    d["rsi_14"] = _wilder_rsi(c, 14)
    d["rsi_7"] = _wilder_rsi(c, 7)

    ll_14 = l.rolling(14, min_periods=7).min()
    hh_14 = h.rolling(14, min_periods=7).max()
    fast_k = 100.0 * (c - ll_14) / (hh_14 - ll_14).replace(0.0, np.nan)
    d["stoch_k"] = fast_k.rolling(3, min_periods=1).mean()
    d["stoch_d"] = d["stoch_k"].rolling(3, min_periods=1).mean()
    d["willr_14"] = -100.0 * (hh_14 - c) / (hh_14 - ll_14).replace(0.0, np.nan)

    tp = (h + l + c) / 3.0
    tp_sma = tp.rolling(20, min_periods=10).mean()
    tp_mad = tp.rolling(20, min_periods=10).apply(lambda x: np.mean(np.abs(x - np.mean(x))), raw=True)
    d["cci_20"] = (tp - tp_sma) / (0.015 * tp_mad.replace(0.0, np.nan))
    d["roc_10"] = c.pct_change(10) * 100.0
    d["roc_20"] = d["ret_20d"]

    # MACD
    ema_12 = c.ewm(span=12, adjust=False).mean()
    ema_26 = c.ewm(span=26, adjust=False).mean()
    d["macd"] = ema_12 - ema_26
    d["macd_signal"] = d["macd"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d["macd"] - d["macd_signal"]
    d["macd_hist_pct"] = d["macd_hist"] / c.replace(0.0, np.nan) * 100.0
    d["macd_cross_up"] = ((d["macd_hist"] > 0) & (d["macd_hist"].shift(1) <= 0)).astype(float)

    # ATR & ADX
    atr_14, adx_14, plus_di, minus_di = _wilder_atr_adx(h, l, c, 14)
    d["atr_14"] = atr_14
    d["atr_14_pct"] = atr_14 / c.replace(0.0, np.nan) * 100.0
    d["adx_14"] = adx_14
    d["plus_di_14"] = plus_di
    d["minus_di_14"] = minus_di

    # Bollinger Bands & Volatility Squeeze
    bb_std = c.rolling(20, min_periods=10).std()
    bb_upper = d["sma_20"] + 2.0 * bb_std
    bb_lower = d["sma_20"] - 2.0 * bb_std
    d["bb_pct_b"] = (c - bb_lower) / (bb_upper - bb_lower).replace(0.0, np.nan)
    d["bb_width"] = (bb_upper - bb_lower) / d["sma_20"].replace(0.0, np.nan) * 100.0
    d["bb_width_pct_rank_252d"] = d["bb_width"].rolling(252, min_periods=60).rank(pct=True)
    d["prior_atr_min_20d"] = d["atr_14_pct"].shift(1).rolling(20, min_periods=5).min()
    d["prior_bb_squeeze_20d"] = d["bb_width_pct_rank_252d"].shift(1).rolling(20, min_periods=5).min()
    d["prior_bb_width_min_20d"] = d["bb_width"].shift(1).rolling(20, min_periods=5).min()

    # Price Ranges, Base Coils, Runups & Drawdowns
    d["high_20d_prev"] = h.shift(1).rolling(20, min_periods=5).max()
    d["low_20d_prev"] = l.shift(1).rolling(20, min_periods=5).min()
    d["high_60d_prev"] = h.shift(1).rolling(60, min_periods=15).max()
    d["high_120d_prev"] = h.shift(1).rolling(120, min_periods=25).max()
    d["high_60d"] = h.rolling(60, min_periods=10).max()
    d["high_252d"] = h.rolling(252, min_periods=30).max()
    d["high_504d"] = h.rolling(504, min_periods=60).max()
    low_60d = l.rolling(60, min_periods=15).min()
    low_120d = l.rolling(120, min_periods=25).min()
    low_252d = l.rolling(252, min_periods=30).min()
    low_504d = l.rolling(504, min_periods=60).min()
    d["runup_60d_pct"] = (c / low_60d.replace(0.0, np.nan) - 1.0) * 100.0
    d["runup_120d_pct"] = (c / low_120d.replace(0.0, np.nan) - 1.0) * 100.0
    d["runup_252d_pct"] = (c / low_252d.replace(0.0, np.nan) - 1.0) * 100.0
    d["runup_504d_pct"] = (c / low_504d.replace(0.0, np.nan) - 1.0) * 100.0

    d["drawdown_60d_pct"] = (c / d["high_60d"].replace(0.0, np.nan) - 1.0) * 100.0
    d["drawdown_252d_pct"] = (c / d["high_252d"].replace(0.0, np.nan) - 1.0) * 100.0
    d["drawdown_504d_pct"] = (c / d["high_504d"].replace(0.0, np.nan) - 1.0) * 100.0
    d["breakout_60d_pct"] = ((c / d["high_60d_prev"].replace(0.0, np.nan) - 1.0) * 100.0).clip(-50.0, 35.0)
    d["breakout_120d_pct"] = ((c / d["high_120d_prev"].replace(0.0, np.nan) - 1.0) * 100.0).clip(-60.0, 35.0)
    h_base_55 = h.shift(5).rolling(55, min_periods=20).max()
    l_base_55 = l.shift(5).rolling(55, min_periods=20).min()
    d["base_range_60d_pct"] = ((h_base_55 / l_base_55.replace(0.0, np.nan) - 1.0) * 100.0).clip(0.0, 150.0)
    d["min_dd60_30d"] = d["drawdown_60d_pct"].rolling(30, min_periods=5).min()

    ll_20 = l.rolling(20, min_periods=5).min()
    hh_20 = h.rolling(20, min_periods=5).max()
    d["pos_in_20d_range"] = (c - ll_20) / (hh_20 - ll_20).replace(0.0, np.nan)

    bar_rng = (h - l).replace(0.0, np.nan)
    d["close_pos_in_bar"] = ((c - l) / bar_rng).fillna(0.5)
    body_low = np.minimum(o, c)
    d["lower_wick_ratio"] = ((body_low - l) / bar_rng).fillna(0.0)
    d["hammer_flag"] = ((d["lower_wick_ratio"] >= 0.50) & (d["close_pos_in_bar"] >= 0.60)).astype(float)
    d["bullish_engulfing_flag"] = (
        (c > o) & (c.shift(1) < o.shift(1)) & (c >= o.shift(1)) & (o <= c.shift(1))
    ).astype(float)

    d["floor_hit_flag"] = np.where(floor_p > 0, (c_raw <= floor_p * 1.002).astype(float), (d["ret_1d"] <= -6.6).astype(float))
    d["ceiling_hit_flag"] = np.where(ceil_p > 0, (c_raw >= ceil_p * 0.998).astype(float), (d["ret_1d"] >= 6.6).astype(float))
    d["floor_hits_5d"] = d["floor_hit_flag"].rolling(5, min_periods=1).sum()

    # Bullish RSI divergence (strictly causal)
    d["rsi_bull_div_flag"] = (
        (c <= c.shift(5).rolling(20, min_periods=10).min() * 1.03)
        & (d["rsi_14"] >= d["rsi_14"].shift(5).rolling(20, min_periods=10).min() + 3.5)
        & (d["rsi_14"] < 42.0)
    ).astype(float)

    # Money Flow & Microstructure (split-adjusted volume ratios, raw vol_ma20 preserved)
    d["vol_ma20"] = v.rolling(20, min_periods=5).mean()
    vol_ma20_adj_prev = v_hist_adj.shift(1).rolling(20, min_periods=5).mean()
    vol_ma20_adj = v_hist_adj.rolling(20, min_periods=5).mean()
    d["vol_ratio_20d"] = v_adj / vol_ma20_adj_prev.replace(0.0, np.nan)
    d["vol_dryup_5d_min"] = d["vol_ratio_20d"].rolling(5, min_periods=1).min()

    dist_day_flag = ((d["ret_1d"] <= -0.5) & (d["vol_ratio_20d"] >= 1.05)).astype(float)
    d["dist_days_20d"] = dist_day_flag.rolling(20, min_periods=5).sum()

    d["selling_climax_flag"] = (
        (d["vol_ratio_20d"] >= 2.0) & (d["drawdown_60d_pct"] <= -15.0) & (d["lower_wick_ratio"] >= 0.30)
    ).astype(float)
    max_down_vol_10d = v_hist_adj.where(d["ret_1d"] < 0, 0.0).shift(1).rolling(10, min_periods=3).max()
    d["pocket_pivot_flag"] = ((d["ret_1d"] > 0) & (v_adj > max_down_vol_10d)).astype(float)
    d["vol_thrust_5d"] = d["vol_ratio_20d"].rolling(5, min_periods=1).max().clip(0.0, 12.0)
    d["pocket_pivots_10d"] = d["pocket_pivot_flag"].rolling(10, min_periods=1).sum()

    # MFI(14)
    raw_mf = tp * v_adj
    pos_mf = raw_mf.where(tp > tp.shift(1), 0.0).rolling(14, min_periods=7).sum()
    neg_mf = raw_mf.where(tp < tp.shift(1), 0.0).rolling(14, min_periods=7).sum()
    mf_ratio = pos_mf / neg_mf.replace(0.0, np.nan)
    d["mfi_14"] = (100.0 - 100.0 / (1.0 + mf_ratio)).where(neg_mf > 0, 100.0)

    # CMF(20)
    mfm = ((c - l) - (h - c)) / bar_rng
    mfv = mfm.fillna(0.0) * v_adj
    d["cmf_20"] = mfv.rolling(20, min_periods=10).sum() / v_adj.rolling(20, min_periods=10).sum().replace(0.0, np.nan)

    # OBV & OBV Divergence
    obv_step = np.where(c > c.shift(1), v_adj, np.where(c < c.shift(1), -v_adj, 0.0))
    d["obv"] = pd.Series(obv_step, index=d.index).cumsum()
    d["obv_slope_10d"] = (d["obv"] - d["obv"].shift(10)) / (10.0 * vol_ma20_adj.replace(0.0, np.nan))
    d["obv_bull_div_flag"] = ((d["ret_20d"] < -8.0) & (d["obv"] > d["obv"].shift(20))).astype(float)

    # 20D VWAP distance
    vwap_20 = (tp * v_adj).rolling(20, min_periods=5).sum() / v_adj.rolling(20, min_periods=5).sum().replace(0.0, np.nan)
    d["vwap_20d_dist_pct"] = (c / vwap_20 - 1.0) * 100.0

    # Foreign & Whale Put-Through Flow (billion VND)
    d["foreign_net_val_1d"] = f_net / 1e9
    d["foreign_net_val_5d"] = f_net.rolling(5, min_periods=1).sum() / 1e9
    d["foreign_net_val_20d"] = f_net.rolling(20, min_periods=1).sum() / 1e9
    match_5d = match_val.rolling(5, min_periods=1).sum()
    match_20d = match_val.rolling(20, min_periods=5).sum()
    d["foreign_net_pct_liq_5d"] = (f_net.rolling(5, min_periods=1).sum() / match_5d.replace(0.0, np.nan) * 100.0).clip(-50, 50)
    d["foreign_net_pct_liq_20d"] = (f_net.rolling(20, min_periods=5).sum() / match_20d.replace(0.0, np.nan) * 100.0).clip(-50, 50)

    total_val_5d = (match_val + deal_val).rolling(5, min_periods=1).sum()
    d["deal_pct_total_val_5d"] = (deal_val.rolling(5, min_periods=1).sum() / total_val_5d.replace(0.0, np.nan) * 100.0).clip(0, 100)
    d["deal_spike_flag"] = (deal_val > match_val * 0.25).astype(float)

    # Order Supply/Demand Imbalance (available historically on SSI stock-info from ~2022+)
    tot_ord_v = buy_ord_v + sell_ord_v
    d["order_imbalance_pct"] = np.where(tot_ord_v > 0, (buy_ord_v - sell_ord_v) / tot_ord_v * 100.0, np.nan)
    d["order_imbalance_5d"] = d["order_imbalance_pct"].rolling(5, min_periods=1).mean()
    avg_buy_sz = np.where(buy_ord > 0, buy_ord_v / buy_ord, np.nan)
    avg_sell_sz = np.where(sell_ord > 0, sell_ord_v / sell_ord, np.nan)
    d["avg_order_size_ratio"] = np.where(avg_sell_sz > 0, avg_buy_sz / avg_sell_sz, np.nan)
    d["avg_order_size_ratio"] = d["avg_order_size_ratio"].clip(0.1, 10.0)

    return d


def compute_vnindex_features(df_indices: pd.DataFrame) -> pd.DataFrame:
    """Compute causal VNINDEX trend, RSI, drawdown, and return features."""
    vni = df_indices[df_indices["symbol"] == "VNINDEX"].sort_values("date").copy()
    c = vni["close"].astype(float)
    h = vni["high"].astype(float)
    vni["vnindex_close"] = c
    vni["vnindex_ret_1d"] = c.pct_change(1) * 100.0
    vni["vnindex_ret_5d"] = c.pct_change(5) * 100.0
    vni["vnindex_ret_20d"] = c.pct_change(20) * 100.0
    vni["vnindex_ret_60d"] = c.pct_change(60) * 100.0
    vni["vnindex_ret_120d"] = c.pct_change(120) * 100.0
    vni["vnindex_ret_252d"] = c.pct_change(252) * 100.0
    vni["vnindex_sma_20"] = c.rolling(20, min_periods=10).mean()
    vni["vnindex_sma_50"] = c.rolling(50, min_periods=25).mean()
    vni["vnindex_sma_200"] = c.rolling(200, min_periods=100).mean()
    vni["vnindex_dist_ma20_pct"] = (c / vni["vnindex_sma_20"] - 1.0) * 100.0
    vni["vnindex_dist_ma50_pct"] = (c / vni["vnindex_sma_50"] - 1.0) * 100.0
    vni["vnindex_dist_ma200_pct"] = (c / vni["vnindex_sma_200"] - 1.0) * 100.0
    vni["vnindex_drawdown_60d_pct"] = (c / h.rolling(60, min_periods=10).max() - 1.0) * 100.0
    vni["vnindex_rsi_14"] = _wilder_rsi(c, 14)
    cols = [c_name for c_name in vni.columns if c_name == "date" or c_name.startswith("vnindex_")]
    return vni[cols].drop_duplicates(subset=["date"]).sort_values("date")


def attach_fundamentals_pit(panel: pd.DataFrame, df_fund: pd.DataFrame) -> pd.DataFrame:
    """Point-in-Time backward merge of quarterly fundamentals + daily PE/PB + 3Y ranks."""
    fund_cols = [
        "symbol", "available_date", "q_profit", "ttm_revenue", "ttm_profit",
        "rev_yoy_pct", "profit_yoy_pct", "profit_qoq_pct", "profit_accel_pct",
        "roe_pct", "roa_pct", "gross_margin_pct", "net_margin_pct",
        "debt_equity", "debt_asset_pct", "current_ratio", "npl_pct",
        "sharesOutstanding", "equity_est", "bv", "eps", "pe", "pb", "dividendYield",
    ]
    f = df_fund[[c for c in fund_cols if c in df_fund.columns]].copy()
    f["available_date"] = pd.to_datetime(f["available_date"])
    f = f.sort_values(["symbol", "available_date"]).reset_index(drop=True)

    p = panel.sort_values(["date", "symbol"]).copy()
    p["date"] = pd.to_datetime(p["date"])

    # Compute strictly causal adj_ratio (close_raw / close) at each report available_date
    # to detect real stock splits/bonuses occurring AFTER available_date and BEFORE the next FS.
    c_p = p["close"].astype(float)
    c_raw_p = p["close_raw"].astype(float).fillna(c_p) if "close_raw" in p.columns else c_p
    px_basis = pd.DataFrame(
        {
            "symbol": p["symbol"],
            "date": p["date"],
            "_adj_t0": np.where((c_p > 0.0) & (c_raw_p > 0.0), c_raw_p / c_p, 1.0),
        }
    )
    f = pd.merge_asof(
        f.sort_values("available_date"),
        px_basis.sort_values("date"),
        left_on="available_date",
        right_on="date",
        by="symbol",
        direction="backward",
    ).drop(columns=["date"])
    first_adj = px_basis.sort_values("date").groupby("symbol", sort=False)["_adj_t0"].first()
    f["_adj_t0"] = f["_adj_t0"].fillna(f["symbol"].map(first_adj)).fillna(1.0)

    f = f.sort_values(["symbol", "available_date"]).reset_index(drop=True)
    prev_adj_t0 = f.groupby("symbol", sort=False)["_adj_t0"].shift(1)
    prev_sh = f.groupby("symbol", sort=False)["sharesOutstanding"].shift(1)
    prev_eq = f.groupby("symbol", sort=False)["equity_est"].shift(1) if "equity_est" in f.columns else pd.Series(np.nan, index=f.index)
    prev_bv = f.groupby("symbol", sort=False)["bv"].shift(1) if "bv" in f.columns else pd.Series(np.nan, index=f.index)

    prev_adj_drop = np.where((f["_adj_t0"] > 0.0) & prev_adj_t0.notna(), np.maximum(1.0, prev_adj_t0 / f["_adj_t0"]), 1.0)
    sh_jump = np.where((prev_sh > 0.0) & f["sharesOutstanding"].notna(), f["sharesOutstanding"] / prev_sh, 1.0)
    eq_series = f["equity_est"] if "equity_est" in f.columns else pd.Series(np.nan, index=f.index)
    bv_series = f["bv"] if "bv" in f.columns else pd.Series(np.nan, index=f.index)
    eq_chg = np.where((prev_eq > 0.0) & eq_series.notna(), np.clip(eq_series / prev_eq, 0.5, 2.5), 1.0)
    bv_chg = np.where((prev_bv > 0.0) & bv_series.notna(), bv_series / prev_bv, 1.0)

    is_prerestated_split = (sh_jump > 1.06 * prev_adj_drop) & (
        (sh_jump / np.maximum(1.0, eq_chg) > 1.06 * prev_adj_drop) | (bv_chg < 0.94)
    )
    f["_unsettled_shares_jump"] = np.where(is_prerestated_split, sh_jump / prev_adj_drop, 1.0)
    f["_is_latest_q"] = f.groupby("symbol", sort=False).cumcount(ascending=False) == 0

    # merge_asof requires sorted on-key globally
    merged = pd.merge_asof(
        p.sort_values("date"),
        f.sort_values("available_date"),
        left_on="date",
        right_on="available_date",
        by="symbol",
        direction="backward",
    )

    c_adj = merged["close"].astype(float)
    c_raw = merged["close_raw"].astype(float).fillna(c_adj) if "close_raw" in merged.columns else c_adj
    if "eps" not in merged.columns:
        merged["eps"] = np.nan
    if "q_profit" not in merged.columns:
        merged["q_profit"] = np.nan

    # Detect causal ex-date split ratio since available_date (only >=6% true splits/bonuses)
    adj_t = np.where((c_adj > 0.0) & (c_raw > 0.0), c_raw / c_adj, 1.0)
    split_px_ratio = np.where(adj_t > 0.0, merged["_adj_t0"].fillna(pd.Series(adj_t, index=merged.index)) / adj_t, 1.0)
    raw_split = np.where(split_px_ratio >= 1.06, split_px_ratio, 1.0)
    unsettled = merged["_unsettled_shares_jump"].fillna(1.0)
    ratio_vs_unsettled = raw_split / unsettled
    unabsorbed_split = np.where(np.abs(ratio_vs_unsettled - 1.0) >= 0.05, ratio_vs_unsettled, 1.0)

    shares_eff = merged["sharesOutstanding"].replace(0.0, np.nan) * unabsorbed_split
    eps_eff = np.where(merged["eps"] > 1.0, merged["eps"] / unabsorbed_split, np.nan)
    bv_eff = np.where(merged["bv"] > 100.0, merged["bv"] / unabsorbed_split, np.nan)
    mkt_cap = c_raw * shares_eff
    merged["market_cap_bn"] = mkt_cap / 1e9

    pe_eps = np.where((eps_eff > 1.0) & c_raw.notna(), c_raw / eps_eff, np.nan)
    pe_calc = np.where((merged["ttm_profit"] > 1e6) & mkt_cap.notna(), mkt_cap / merged["ttm_profit"], np.nan)
    pb_bv = np.where((bv_eff > 100.0) & c_raw.notna(), c_raw / bv_eff, np.nan)
    pb_calc = np.where((merged["equity_est"] > 1e6) & mkt_cap.notna(), mkt_cap / merged["equity_est"], np.nan)

    # Never use latest-quarter SSI pe/pb snapshot column across prior historical dates
    is_hist_q = ~merged["_is_latest_q"].fillna(False).astype(bool)
    ssi_pe_fb = merged["pe"].where(is_hist_q) if "pe" in merged.columns else pd.Series(np.nan, index=merged.index)
    ssi_pb_fb = merged["pb"].where(is_hist_q) if "pb" in merged.columns else pd.Series(np.nan, index=merged.index)

    merged["pe_pit"] = (
        pd.Series(pe_eps, index=merged.index)
        .combine_first(pd.Series(pe_calc, index=merged.index))
        .combine_first(ssi_pe_fb)
        .where(lambda s: (s > 0.2) & (s < 150.0))
    )
    merged["pb_pit"] = (
        pd.Series(pb_bv, index=merged.index)
        .combine_first(pd.Series(pb_calc, index=merged.index))
        .combine_first(ssi_pb_fb)
        .where(lambda s: (s > 0.1) & (s < 25.0))
    )
    merged["earnings_yield_pct"] = np.where(merged["pe_pit"] > 0, 100.0 / merged["pe_pit"], np.nan)
    merged["dividend_yield_pct"] = (merged["dividendYield"] * 100.0).clip(0, 25)
    merged["is_profitable"] = (merged["ttm_profit"] > 0).astype(float)
    merged["q_profit_bn"] = merged["q_profit"] / 1e9
    merged["is_q_profitable"] = np.where(
        merged["q_profit"].notna(),
        (merged["q_profit"] > 0).astype(float),
        merged["is_profitable"],
    )

    qp_bn = merged["q_profit_bn"]
    pyoy = merged["profit_yoy_pct"] if "profit_yoy_pct" in merged.columns else pd.Series(np.nan, index=merged.index)
    pqoq = merged["profit_qoq_pct"] if "profit_qoq_pct" in merged.columns else pd.Series(np.nan, index=merged.index)
    ryoy = merged["rev_yoy_pct"] if "rev_yoy_pct" in merged.columns else pd.Series(np.nan, index=merged.index)
    warns: list[str] = []
    for q_val, y_val, qoq_val, r_val in zip(qp_bn, pyoy, pqoq, ryoy):
        if pd.notna(q_val) and q_val <= 0.0:
            warns.append(f"Quý gần nhất lỗ ({q_val:,.0f} tỷ)")
        elif pd.notna(y_val) and y_val <= -40.0 and pd.notna(qoq_val) and qoq_val <= -25.0:
            warns.append(f"LNST sụt mạnh ({y_val:+.0f}% YoY, {qoq_val:+.0f}% QoQ)")
        elif pd.notna(y_val) and y_val <= -40.0:
            warns.append(f"LNST giảm sâu ({y_val:+.0f}% YoY)")
        elif pd.notna(r_val) and r_val <= -30.0 and pd.notna(y_val) and y_val <= -25.0:
            warns.append(f"Doanh thu & LNST cùng giảm ({r_val:+.0f}% / {y_val:+.0f}%)")
        else:
            warns.append("")
    merged["fund_warning"] = warns
    merged = merged.drop(columns=["_adj_t0", "_unsettled_shares_jump", "_is_latest_q"])

    merged = merged.sort_values(["symbol", "date"]).reset_index(drop=True)
    # 3Y (756D) causal valuation percentile rank per stock (lower = cheaper)
    merged["pe_pct_rank_3y"] = merged.groupby("symbol")["pe_pit"].transform(
        lambda s: s.rolling(756, min_periods=120).rank(pct=True)
    )
    merged["pb_pct_rank_3y"] = merged.groupby("symbol")["pb_pit"].transform(
        lambda s: s.rolling(756, min_periods=120).rank(pct=True)
    )
    return merged


def attach_breadth_macro_events(
    panel: pd.DataFrame,
    df_indices: pd.DataFrame,
    df_macro: pd.DataFrame,
    df_events: pd.DataFrame | None = None,
    df_universe: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Attach daily VN100 market breadth, sector relative valuations, VNINDEX, macro, and 15D events."""
    p = panel.copy()

    # Universe sector metadata
    if df_universe is not None and not df_universe.empty:
        meta_cols = [c for c in ["symbol", "sector", "sector_vn", "is_bank", "free_float_pct"] if c in df_universe.columns]
        p = pd.merge(p, df_universe[meta_cols].drop_duplicates("symbol"), on="symbol", how="left")
    else:
        p["sector"] = "Unknown"
        p["sector_vn"] = "Khác"
        p["is_bank"] = False

    # Daily VN100 cross-sectional breadth (strictly same-day t)
    p["_above_ma20"] = (p["close"] > p["sma_20"]).astype(float)
    p["_above_ma50"] = (p["close"] > p["sma_50"]).astype(float)
    p["_above_ma200"] = (p["close"] > p["sma_200"]).astype(float)
    p["_rsi_lt30"] = (p["rsi_14"] < 30.0).astype(float)
    p["_adv"] = (p["ret_1d"] > 0).astype(float)
    p["_dec"] = (p["ret_1d"] < 0).astype(float)

    breadth = p.groupby("date", as_index=False).agg(
        mkt_pct_above_ma20=("_above_ma20", lambda s: s.mean() * 100.0),
        mkt_pct_above_ma50=("_above_ma50", lambda s: s.mean() * 100.0),
        mkt_pct_above_ma200=("_above_ma200", lambda s: s.mean() * 100.0),
        mkt_pct_rsi_lt30=("_rsi_lt30", lambda s: s.mean() * 100.0),
        mkt_pct_floor_hit=("floor_hit_flag", lambda s: s.mean() * 100.0),
        mkt_pct_ceiling_hit=("ceiling_hit_flag", lambda s: s.mean() * 100.0),
        mkt_adv_cnt=("_adv", "sum"),
        mkt_dec_cnt=("_dec", "sum"),
        mkt_vol_ratio_20d=("vol_ratio_20d", "median"),
        mkt_foreign_net_1d_bn=("foreign_net_val_1d", "sum"),
        mkt_foreign_net_5d_bn=("foreign_net_val_5d", "sum"),
        mkt_median_pe=("pe_pit", "median"),
        mkt_median_pb=("pb_pit", "median"),
    )
    breadth["mkt_adv_dec_ratio"] = breadth["mkt_adv_cnt"] / breadth["mkt_dec_cnt"].clip(lower=1.0)
    breadth["mkt_median_ey"] = np.where(breadth["mkt_median_pe"] > 0, 100.0 / breadth["mkt_median_pe"], np.nan)
    p = p.drop(columns=["_above_ma20", "_above_ma50", "_above_ma200", "_rsi_lt30", "_adv", "_dec"])
    p = pd.merge(p, breadth, on="date", how="left")

    # Sector relative P/E and P/B
    sec_med = p.groupby(["date", "sector"], as_index=False).agg(
        sec_median_pe=("pe_pit", "median"),
        sec_median_pb=("pb_pit", "median"),
    )
    p = pd.merge(p, sec_med, on=["date", "sector"], how="left")
    p["pe_rel_sector"] = p["pe_pit"] / p["sec_median_pe"].replace(0.0, np.nan)
    p["pb_rel_sector"] = p["pb_pit"] / p["sec_median_pb"].replace(0.0, np.nan)

    # VNINDEX features & Relative Strength (merge_asof handles minor index-provider date gaps cleanly)
    if df_indices is not None and not df_indices.empty:
        vni = compute_vnindex_features(df_indices)
        p = pd.merge_asof(p.sort_values("date"), vni.sort_values("date"), on="date", direction="backward")
        p["rs_20d_vs_vnindex"] = p["ret_20d"] - p["vnindex_ret_20d"]
        p["rs_60d_vs_vnindex"] = p["ret_60d"] - p["vnindex_ret_60d"]
        if "ret_120d" in p.columns and "vnindex_ret_120d" in p.columns:
            p["rs_120d_vs_vnindex"] = (p["ret_120d"] - p["vnindex_ret_120d"]).clip(-80.0, 120.0)
        else:
            p["rs_120d_vs_vnindex"] = np.nan
        if "ret_252d" in p.columns and "vnindex_ret_252d" in p.columns:
            p["rs_252d_vs_vnindex"] = (
                (p["ret_252d"] - p["vnindex_ret_252d"])
                .combine_first(p.get("rs_120d_vs_vnindex", pd.Series(np.nan, index=p.index)))
                .clip(-120.0, 250.0)
            )
        else:
            p["rs_252d_vs_vnindex"] = p.get("rs_120d_vs_vnindex", pd.Series(np.nan, index=p.index))
    else:
        p["rs_20d_vs_vnindex"] = np.nan
        p["rs_60d_vs_vnindex"] = np.nan
        p["rs_120d_vs_vnindex"] = np.nan
        p["rs_252d_vs_vnindex"] = np.nan

    # Macro merge_asof (backward onto trading dates)
    if df_macro is not None and not df_macro.empty:
        m = df_macro.copy()
        m["date"] = pd.to_datetime(m["date"])
        m = m.sort_values("date")
        p = pd.merge_asof(p.sort_values("date"), m, on="date", direction="backward")
        p["erp_pct"] = p["mkt_median_ey"] - p["sbv_rate"]
    else:
        p["erp_pct"] = np.nan

    # Causal corporate events & financial news features aligned to trade_date (zero intraday look-ahead)
    ev_cols = [
        "insider_buy_15d", "insider_sell_15d", "dividend_event_15d",
        "positive_news_15d", "negative_news_15d",
        "news_cnt_15d", "news_sent_mean_15d", "news_sent_delta",
        "news_earn_net_20d", "news_div_20d",
        "news_dilution_20d", "news_forced_sell_20d", "news_legal_20d", "news_risk_any_20d",
        "mkt_news_sent_5d", "mkt_news_sent_z60", "mkt_news_neg_pct_5d", "mkt_news_vol_ratio_5d",
        "sec_news_sent_15d",
    ]
    for c_ev in ev_cols:
        p[c_ev] = 0.0

    if df_events is not None and not df_events.empty and not p.empty:
        ev = df_events.copy()
        if "source" in ev.columns:
            ev = ev[ev["source"].fillna("cafef").astype(str).isin(ML_NEWS_SOURCES)]
        if "trade_date" in ev.columns:
            ev["eff_date"] = pd.to_datetime(ev["trade_date"], errors="coerce").dt.normalize()
        elif "pub_dt" in ev.columns:
            pub_ts = pd.to_datetime(ev["pub_dt"], errors="coerce")
            after_close = (pub_ts.dt.hour > 14) | ((pub_ts.dt.hour == 14) & (pub_ts.dt.minute >= 45))
            eff = pub_ts.dt.normalize().where(~after_close, pub_ts.dt.normalize() + pd.Timedelta(days=1))
            dow = eff.dt.dayofweek
            ev["eff_date"] = eff + pd.to_timedelta(np.where(dow == 5, 2, np.where(dow == 6, 1, 0)), unit="D")
        else:
            ev["eff_date"] = pd.to_datetime(ev["date"], errors="coerce").dt.normalize()
        ev = ev.dropna(subset=["symbol", "eff_date"])

        # Shift weekend/non-business eff_date forward to next business day
        dow_e = ev["eff_date"].dt.dayofweek
        ev["eff_date"] = ev["eff_date"] + pd.to_timedelta(np.where(dow_e == 5, 2, np.where(dow_e == 6, 1, 0)), unit="D")

        def _ev_num(col: str, default: float = 0.0) -> pd.Series:
            return pd.to_numeric(ev[col], errors="coerce").fillna(default).astype(float) if col in ev.columns else pd.Series(default, index=ev.index, dtype=float)

        sent_sc = _ev_num("sent_score", 5.0) if "sent_score" in ev.columns else pd.Series(
            5.0 + 1.5 * _ev_num("is_positive_news") - 1.5 * _ev_num("is_negative_news"), index=ev.index, dtype=float
        )
        ev["_cnt"] = 1.0
        ev["_sent_d"] = sent_sc - 5.0
        ev["_ibuy"] = _ev_num("is_insider_buy")
        ev["_isell"] = _ev_num("is_insider_sell")
        ev["_div"] = _ev_num("is_dividend")
        ev["_pos"] = _ev_num("is_positive_news")
        ev["_neg"] = _ev_num("is_negative_news")
        ev["_dil"] = _ev_num("is_dilution_risk")
        ev["_fs"] = _ev_num("is_forced_sell")
        ev["_leg"] = _ev_num("is_legal_risk")
        ev["_epos"] = _ev_num("is_earnings_pos")
        ev["_eneg"] = _ev_num("is_earnings_neg")

        # Fix rare conflict: "báo lãi giảm" flagged as both earnings_pos and earnings_neg in cached files
        if "title" in ev.columns and "is_earnings_neg" in ev.columns and "is_earnings_pos" in ev.columns:
            low_t = ev["title"].fillna("").astype(str).str.lower()
            ev.loc[(ev["_eneg"] > 0) & low_t.str.contains("báo lãi sụt giảm|báo lãi giảm|lãi giảm|lãi sụt giảm", regex=True), "_epos"] = 0.0

        p_min = pd.to_datetime(p["date"]).min()
        p_max = pd.to_datetime(p["date"]).max()
        ev_win_start = min(p_min, ev["eff_date"].min()) if len(ev) else p_min
        # Cap history before panel start to 150 calendar days for fast/compact live scans
        ev_win_start = max(ev_win_start, p_min - pd.Timedelta(days=150))
        ev = ev[(ev["eff_date"] >= ev_win_start) & (ev["eff_date"] <= p_max)]

        if not ev.empty:
            bday_idx = pd.date_range(start=ev_win_start, end=p_max, freq="B")
            # Map panel non-business/holiday dates backward onto bday grid via merge_asof later; map events strictly forward onto bday_idx
            daily_ev = ev.groupby(["symbol", "eff_date"], as_index=False)[
                ["_cnt", "_sent_d", "_ibuy", "_isell", "_div", "_pos", "_neg", "_dil", "_fs", "_leg", "_epos", "_eneg"]
            ].sum()
            all_syms = sorted(set(p["symbol"].astype(str).unique()) | set(daily_ev["symbol"].astype(str).unique()))

            def _roll_mat(col: str, window: int, min_p: int = 1) -> pd.DataFrame:
                mat = daily_ev.pivot(index="eff_date", columns="symbol", values=col).reindex(
                    index=bday_idx, columns=all_syms, fill_value=0.0
                ).fillna(0.0)
                return mat.rolling(window, min_periods=min_p).sum()

            cnt15 = _roll_mat("_cnt", 15)
            cnt60 = _roll_mat("_cnt", 60, min_p=5)
            sent15 = _roll_mat("_sent_d", 15)
            sent60 = _roll_mat("_sent_d", 60, min_p=5)
            mean15 = (sent15 / cnt15.replace(0.0, np.nan)).fillna(0.0).clip(-4.0, 4.0)
            mean60 = (sent60 / cnt60.replace(0.0, np.nan)).fillna(0.0).clip(-4.0, 4.0)
            dil20 = _roll_mat("_dil", 20)
            fs20 = _roll_mat("_fs", 20)
            leg20 = _roll_mat("_leg", 20)
            epos20 = _roll_mat("_epos", 20)
            eneg20 = _roll_mat("_eneg", 20)
            div20 = _roll_mat("_div", 20)

            panel_bdays = pd.Index(sorted(pd.to_datetime(p["date"]).dt.normalize().unique()))
            keep_dates = bday_idx.intersection(panel_bdays)
            if len(keep_dates) > 0:
                p_syms = [s for s in sorted(p["symbol"].astype(str).unique()) if s in all_syms]
                def _stack(mat: pd.DataFrame, name: str) -> pd.Series:
                    sub_m = mat.reindex(index=keep_dates, columns=p_syms)
                    s = sub_m.stack(future_stack=True) if hasattr(sub_m, "stack") else sub_m.stack()
                    s.name = name
                    return s

                feat_ev = pd.concat(
                    [
                        _stack(_roll_mat("_ibuy", 11), "_ibuy15"),
                        _stack(_roll_mat("_isell", 11), "_isell15"),
                        _stack(_roll_mat("_div", 11), "_div15"),
                        _stack(_roll_mat("_pos", 11), "_pos15"),
                        _stack(_roll_mat("_neg", 11), "_neg15"),
                        _stack(cnt15, "_ncnt15"),
                        _stack(mean15, "_nsent15"),
                        _stack((mean15 - mean60).clip(-4.0, 4.0), "_nsent_d"),
                        _stack(epos20 - eneg20, "_nearn20"),
                        _stack(div20, "_ndiv20"),
                        _stack(dil20, "_ndil20"),
                        _stack(fs20, "_nfs20"),
                        _stack(leg20, "_nleg20"),
                        _stack((leg20 + fs20 + dil20).clip(0.0, 10.0), "_nrisk20"),
                    ],
                    axis=1,
                ).reset_index()
                feat_ev.columns = ["date", "symbol", *feat_ev.columns[2:]]
                p["_dt_norm"] = pd.to_datetime(p["date"]).dt.normalize()
                p = pd.merge(p, feat_ev, left_on=["_dt_norm", "symbol"], right_on=["date", "symbol"], how="left", suffixes=("", "_evr"))
                p = p.drop(columns=["_dt_norm", "date_evr"], errors="ignore")
                mapping = [
                    ("_ibuy15", "insider_buy_15d"),
                    ("_isell15", "insider_sell_15d"),
                    ("_div15", "dividend_event_15d"),
                    ("_pos15", "positive_news_15d"),
                    ("_neg15", "negative_news_15d"),
                    ("_ncnt15", "news_cnt_15d"),
                    ("_nsent15", "news_sent_mean_15d"),
                    ("_nsent_d", "news_sent_delta"),
                    ("_nearn20", "news_earn_net_20d"),
                    ("_ndiv20", "news_div_20d"),
                    ("_ndil20", "news_dilution_20d"),
                    ("_nfs20", "news_forced_sell_20d"),
                    ("_nleg20", "news_legal_20d"),
                    ("_nrisk20", "news_risk_any_20d"),
                ]
                for src, dst in mapping:
                    if src in p.columns:
                        p[dst] = p[src].fillna(0.0).astype(float)
                        p = p.drop(columns=[src])

            # Market-wide daily news pulse computed on full bday_idx (100% 45D slice parity)
            mkt_ev = ev.groupby("eff_date")[["_cnt", "_sent_d", "_neg"]].sum().reindex(bday_idx, fill_value=0.0).fillna(0.0)
            mc5 = mkt_ev["_cnt"].rolling(5, min_periods=1).sum().clip(lower=1.0)
            mc60 = mkt_ev["_cnt"].rolling(60, min_periods=10).mean().clip(lower=1.0)
            ms5 = mkt_ev["_sent_d"].rolling(5, min_periods=1).sum() / mc5
            ms_mu = ms5.rolling(60, min_periods=15).mean()
            ms_sd = ms5.rolling(60, min_periods=15).std().replace(0.0, np.nan)
            mkt_news_df = pd.DataFrame(
                {
                    "date": bday_idx,
                    "_m_sent5": ms5.clip(-4.0, 4.0),
                    "_m_z60": ((ms5 - ms_mu) / ms_sd).clip(-3.5, 3.5).fillna(0.0),
                    "_m_neg5": (mkt_ev["_neg"].rolling(5, min_periods=1).sum() / mc5 * 100.0).clip(0.0, 100.0),
                    "_m_vrat": (mkt_ev["_cnt"].rolling(5, min_periods=1).mean() / mc60).clip(0.0, 5.0),
                }
            )
            p = pd.merge_asof(p.sort_values("date"), mkt_news_df.sort_values("date"), on="date", direction="backward")
            for src, dst in [
                ("_m_sent5", "mkt_news_sent_5d"),
                ("_m_z60", "mkt_news_sent_z60"),
                ("_m_neg5", "mkt_news_neg_pct_5d"),
                ("_m_vrat", "mkt_news_vol_ratio_5d"),
            ]:
                p[dst] = p[src].fillna(0.0).astype(float)
                p = p.drop(columns=[src])

            # Same-date causal sector news sentiment mean
            sec_n = p.groupby(["date", "sector"])["news_sent_mean_15d"].transform("mean")
            p["sec_news_sent_15d"] = sec_n.fillna(0.0).astype(float)

    p["is_earnings_season"] = p["date"].dt.month.isin([1, 4, 7, 10]).astype(float)
    return p.sort_values(["symbol", "date"]).reset_index(drop=True)


def build_full_feature_panel(save: bool = True) -> pd.DataFrame:
    """Build complete 2020-2026 causal feature panel from cached Parquet files."""
    df_stocks = pd.read_parquet(DATA_DIR / "daily_stocks.parquet")
    df_indices = pd.read_parquet(DATA_DIR / "daily_indices.parquet")
    df_fund = pd.read_parquet(DATA_DIR / "fundamentals.parquet")
    df_macro = pd.read_parquet(DATA_DIR / "macro_daily.parquet")
    ev_path = DATA_DIR / "corporate_events.parquet"
    df_events = pd.read_parquet(ev_path) if ev_path.exists() else pd.DataFrame()
    uni_path = DATA_DIR / "universe_vn100.parquet"
    df_universe = pd.read_parquet(uni_path) if uni_path.exists() else pd.DataFrame()

    df_stocks["date"] = pd.to_datetime(df_stocks["date"])
    parts = [compute_stock_technicals_and_flow(grp) for _, grp in df_stocks.groupby("symbol", sort=False)]
    panel = pd.concat(parts, ignore_index=True)

    # Filter to 2020-2026 analysis period AFTER 2019 warmup indicators are computed
    panel = panel[panel["date"] >= pd.Timestamp(ANALYSIS_START_DATE)].reset_index(drop=True)
    panel = attach_fundamentals_pit(panel, df_fund)
    panel = attach_breadth_macro_events(panel, df_indices, df_macro, df_events, df_universe)

    if save:
        panel.to_parquet(DATA_DIR / "feature_panel_2020_2026.parquet", index=False)
    return panel
