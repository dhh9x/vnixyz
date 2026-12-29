"""Real-time VN100 scanner, intraday volume projection, trade plans, and alert dispatcher."""

from __future__ import annotations

import gc
import json
import logging
import os
import pickle
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from dotenv import load_dotenv
from tabulate import tabulate

from vn100.config import (
    ALERTS_DB_PATH,
    BOTTOM_MEDIUM_THRESHOLD,
    BOTTOM_STRONG_THRESHOLD,
    BOTTOM_WEAK_THRESHOLD,
    DATA_DIR,
    DEFAULT_HEADERS,
    DNSE_INDEX_OHLC_URL,
    HIGH_CONVICTION_SIGNALS,
    HOSE_TOTAL_MINUTES,
    ICT_TZ,
    MIN_ADTV_20D_BN,
    ML_NEWS_SOURCES,
    MODELS_PATH,
    OUTPUTS_DIR,
    SIGNAL_TYPES_6,
    SSI_HEADERS,
    SSI_VN100_REALTIME_URL,
    STRONG_COOLDOWN_SESSIONS,
    TAKE_PROFIT_SIGNALS,
    UPTREND_MEDIUM_THRESHOLD,
    UPTREND_STRONG_THRESHOLD,
    UPTREND_WEAK_THRESHOLD,
    VCI_HEADERS,
    VCI_PRICE_BOARD_URL,
    VCI_VN100_URL,
    YAHOO_CHART_URL,
)
from vn100.data_fetcher import make_session
from vn100.indicators import (
    attach_breadth_macro_events,
    attach_fundamentals_pit,
    compute_stock_technicals_and_flow,
)
from vn100.notifier import dispatch_mobile_alerts
from vn100.scoring_model import compute_trade_plan, score_dataframe

load_dotenv()
log = logging.getLogger(__name__)


def _to_float(val: Any, default: float = np.nan) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def parse_ssi_trading_date(raw_val: Any) -> pd.Timestamp:
    """Parse SSI tradingDate safely across YYYYMMDD, dd/MM/yyyy, or fallback today."""
    s = str(raw_val or "").strip()
    for fmt in ("%Y%m%d", "%d/%m/%Y", "%Y-%m-%d"):
        dt = pd.to_datetime(s, format=fmt, errors="coerce")
        if pd.notna(dt):
            return dt.normalize()
    dt = pd.to_datetime(s, errors="coerce")
    if pd.notna(dt):
        return dt.tz_localize(None).normalize() if dt.tzinfo else dt.normalize()
    return pd.Timestamp(datetime.now(ICT_TZ).date())


def compute_intraday_volume_projection(
    raw_vol: float, now_ict: datetime | None = None
) -> tuple[float, float]:
    """Project full-day HOSE volume during live session 09:15-14:45 ICT (Mon-Fri).

    Returns (projected_vol, scale_factor). Outside session or weekends, scale_factor = 1.0.
    """
    now = now_ict or datetime.now(ICT_TZ)
    if now.weekday() >= 5 or raw_vol <= 0:
        return float(raw_vol), 1.0

    mins = now.hour * 60 + now.minute + now.second / 60.0
    # Morning: 09:00 (540) to 11:30 (690) -> 150m; Lunch: 11:30-13:00 (690..780); Afternoon: 13:00 (780) to 14:45 (885)
    if mins < 555 or mins >= 885:
        return float(raw_vol), 1.0
    if 555 <= mins <= 690:
        elapsed = mins - 540.0
    elif 690 < mins < 780:
        elapsed = 150.0
    else:
        elapsed = 150.0 + (mins - 780.0)

    elapsed = max(15.0, min(HOSE_TOTAL_MINUTES, elapsed))
    scale = HOSE_TOTAL_MINUTES / elapsed
    return float(raw_vol * scale), float(scale)


def _normalize_vnd_value(raw_val: Any, qty: float, px: float) -> float:
    """Normalize traded/foreign value to 1-VND scale whether upstream returns 1 VND or 1e6 VND."""
    v = max(0.0, _to_float(raw_val, 0.0))
    est = max(0.0, qty) * max(0.0, px)
    if est <= 0.0:
        return v
    if v <= 0.0:
        return est
    if 0.2 <= (v * 1e6) / est <= 5.0:
        return float(v * 1e6)
    if 0.2 <= v / est <= 5.0:
        return float(v)
    return float(est)


def _load_vn100_symbols() -> list[str]:
    """Load VN100 symbol list from cached universe_vn100.parquet, falling back to Vietcap API."""
    uni_path = DATA_DIR / "universe_vn100.parquet"
    if uni_path.exists():
        try:
            syms = pd.read_parquet(uni_path, columns=["symbol"])["symbol"].dropna().astype(str).unique().tolist()
            if len(syms) >= 50:
                return sorted(syms)
        except Exception as exc:
            log.debug("Failed reading universe_vn100.parquet: %s", exc)
    sess = make_session(VCI_HEADERS, pool_size=2)
    resp = sess.get(VCI_VN100_URL, timeout=10)
    resp.raise_for_status()
    return sorted({str(r["symbol"]).strip() for r in (resp.json() or []) if r.get("symbol")})


def _fetch_ssi_vn100_snapshot(now_ict: datetime | None = None) -> pd.DataFrame:
    """Fetch live VN100 quotes, foreign flow, active buy/sell, and orderbook from SSI iBoard."""
    sess = make_session(SSI_HEADERS, pool_size=4)
    resp = sess.get(SSI_VN100_REALTIME_URL, timeout=6)
    resp.raise_for_status()
    rows = resp.json().get("data") or []

    parsed: list[dict[str, Any]] = []
    for r in rows:
        sym = r.get("stockSymbol")
        if not sym:
            continue
        matched = _to_float(r.get("matchedPrice"), 0.0)
        exp_px = _to_float(r.get("expectedMatchedPrice"), 0.0)
        prior_c = _to_float(r.get("priorClosePrice"), 0.0)
        ref_p = _to_float(r.get("refPrice"), 0.0)
        px = matched if matched > 0 else (exp_px if exp_px > 0 else (prior_c if prior_c > 0 else ref_p))
        if not np.isfinite(px) or px <= 0:
            continue

        o_px = _to_float(r.get("openPrice"), 0.0)
        h_px = _to_float(r.get("highest"), 0.0)
        l_px = _to_float(r.get("lowest"), 0.0)
        o_px = o_px if o_px > 0 else px
        h_px = max(h_px if h_px > 0 else px, px, o_px)
        l_px = min(l_px if l_px > 0 else px, px, o_px)

        vol = max(0.0, _to_float(r.get("nmTotalTradedQty"), 0.0))
        val = max(0.0, _to_float(r.get("nmTotalTradedValue"), px * vol))
        proj_vol, vol_scale = compute_intraday_volume_projection(vol, now_ict=now_ict)

        f_buy_val = max(0.0, _to_float(r.get("buyForeignValue"), 0.0))
        f_sell_val = max(0.0, _to_float(r.get("sellForeignValue"), 0.0))
        f_buy_qty = max(0.0, _to_float(r.get("buyForeignQtty"), 0.0))
        f_sell_qty = max(0.0, _to_float(r.get("sellForeignQtty"), 0.0))
        f_net_val = f_buy_val - f_sell_val if (f_buy_val > 0 or f_sell_val > 0) else (f_buy_qty - f_sell_qty) * px

        bu_vol = max(0.0, _to_float(r.get("stockBUVol"), 0.0))
        sd_vol = max(0.0, _to_float(r.get("stockSDVol"), 0.0))
        active_buy_pct = (bu_vol / (bu_vol + sd_vol) * 100.0) if (bu_vol + sd_vol) > 0 else np.nan

        bid_vol = sum(max(0.0, _to_float(r.get(k), 0.0)) for k in ("best1BidVol", "best2BidVol", "best3BidVol"))
        ask_vol = sum(max(0.0, _to_float(r.get(k), 0.0)) for k in ("best1OfferVol", "best2OfferVol", "best3OfferVol"))
        bid_ask_ratio = bid_vol / max(1.0, ask_vol) if (bid_vol > 0 or ask_vol > 0) else np.nan
        ord_imb = ((bid_vol - ask_vol) / (bid_vol + ask_vol) * 100.0) if (bid_vol + ask_vol) > 0 else np.nan

        pct_chg = _to_float(r.get("priceChangePercent"), np.nan)
        if not np.isfinite(pct_chg) and ref_p > 0:
            pct_chg = (px / ref_p - 1.0) * 100.0

        parsed.append(
            {
                "date": parse_ssi_trading_date(r.get("tradingDate")),
                "symbol": sym,
                "open": o_px,
                "high": h_px,
                "low": l_px,
                "close": px,
                "open_raw": o_px,
                "high_raw": h_px,
                "low_raw": l_px,
                "close_raw": px,
                "ref_price": ref_p,
                "ceiling_price": _to_float(r.get("ceiling"), np.nan),
                "floor_price": _to_float(r.get("floor"), np.nan),
                "avg_price": _to_float(r.get("avgPrice"), px),
                "pct_change": pct_chg,
                "volume": vol,
                "volume_effective": proj_vol,
                "vol_projection_scale": vol_scale,
                "match_val": val,
                "deal_vol": 0.0,
                "deal_val": 0.0,
                "foreign_buy_vol": f_buy_qty,
                "foreign_sell_vol": f_sell_qty,
                "foreign_net_vol": f_buy_qty - f_sell_qty,
                "foreign_buy_val": f_buy_val,
                "foreign_sell_val": f_sell_val,
                "foreign_net_val": f_net_val,
                "foreign_room": _to_float(r.get("remainForeignQtty"), np.nan),
                "buy_orders": np.nan,
                "buy_order_vol": bid_vol,
                "sell_orders": np.nan,
                "sell_order_vol": ask_vol,
                "order_imbalance_live": ord_imb,
                "active_buy_pct": active_buy_pct,
                "bid_ask_ratio": bid_ask_ratio,
                "session": str(r.get("session") or r.get("exchangeSession") or ""),
                "has_live_match": bool(vol > 0 or matched > 0 or exp_px > 0),
                "quote_source": "ssi",
            }
        )
    return pd.DataFrame(parsed)


def _fetch_vietcap_vn100_snapshot(now_ict: datetime | None = None) -> pd.DataFrame:
    """Fetch live VN100 quotes, foreign flow, and top-3 orderbook from Vietcap price board API."""
    symbols = _load_vn100_symbols()
    if not symbols:
        return pd.DataFrame()
    sess = make_session(VCI_HEADERS, pool_size=4)
    resp = sess.post(VCI_PRICE_BOARD_URL, json={"symbols": symbols}, timeout=10)
    resp.raise_for_status()
    rows = resp.json() or []

    parsed: list[dict[str, Any]] = []
    for item in rows:
        li = item.get("listingInfo") or {}
        mp = item.get("matchPrice") or {}
        ba = item.get("bidAsk") or {}
        sym = str(li.get("symbol") or mp.get("symbol") or "").strip()
        if not sym:
            continue

        ref_p = _to_float(li.get("refPrice") or mp.get("referencePrice"), 0.0)
        matched = _to_float(mp.get("matchPrice"), 0.0)
        ato_px = _to_float(mp.get("matchPriceATO"), 0.0)
        atc_px = _to_float(mp.get("matchPriceATC"), 0.0)
        px = matched if matched > 0 else (atc_px if atc_px > 0 else (ato_px if ato_px > 0 else ref_p))
        if not np.isfinite(px) or px <= 0:
            continue

        o_px = _to_float(mp.get("openPrice"), 0.0)
        h_px = _to_float(mp.get("highest"), 0.0)
        l_px = _to_float(mp.get("lowest"), 0.0)
        o_px = o_px if o_px > 0 else px
        h_px = max(h_px if h_px > 0 else px, px, o_px)
        l_px = min(l_px if l_px > 0 else px, px, o_px)

        vol = max(0.0, _to_float(mp.get("accumulatedVolume") or mp.get("accumulatedVolumeG1"), 0.0))
        proj_vol, vol_scale = compute_intraday_volume_projection(vol, now_ict=now_ict)
        avg_px = _to_float(mp.get("avgMatchPrice"), 0.0)
        avg_px = avg_px if avg_px > 0 else px
        val = _normalize_vnd_value(mp.get("accumulatedValue"), vol, avg_px)

        f_buy_qty = max(0.0, _to_float(mp.get("foreignBuyVolume"), 0.0))
        f_sell_qty = max(0.0, _to_float(mp.get("foreignSellVolume"), 0.0))
        f_buy_val = _normalize_vnd_value(mp.get("foreignBuyValue"), f_buy_qty, avg_px)
        f_sell_val = _normalize_vnd_value(mp.get("foreignSellValue"), f_sell_qty, avg_px)
        f_net_val = f_buy_val - f_sell_val

        bids = ba.get("bidPrices") or []
        asks = ba.get("askPrices") or []
        bid_vol = sum(max(0.0, _to_float((x or {}).get("volume"), 0.0)) for x in bids[:3])
        ask_vol = sum(max(0.0, _to_float((x or {}).get("volume"), 0.0)) for x in asks[:3])
        bid_ask_ratio = bid_vol / max(1.0, ask_vol) if (bid_vol > 0 or ask_vol > 0) else np.nan
        ord_imb = ((bid_vol - ask_vol) / (bid_vol + ask_vol) * 100.0) if (bid_vol + ask_vol) > 0 else np.nan
        pct_chg = ((px / ref_p - 1.0) * 100.0) if ref_p > 0 else np.nan

        parsed.append(
            {
                "date": parse_ssi_trading_date(li.get("tradingDate") or mp.get("sendingTime")),
                "symbol": sym,
                "open": o_px,
                "high": h_px,
                "low": l_px,
                "close": px,
                "open_raw": o_px,
                "high_raw": h_px,
                "low_raw": l_px,
                "close_raw": px,
                "ref_price": ref_p,
                "ceiling_price": _to_float(li.get("ceiling") or mp.get("ceilingPrice"), np.nan),
                "floor_price": _to_float(li.get("floor") or mp.get("floorPrice"), np.nan),
                "avg_price": avg_px,
                "pct_change": pct_chg,
                "volume": vol,
                "volume_effective": proj_vol,
                "vol_projection_scale": vol_scale,
                "match_val": val,
                "deal_vol": 0.0,
                "deal_val": 0.0,
                "foreign_buy_vol": f_buy_qty,
                "foreign_sell_vol": f_sell_qty,
                "foreign_net_vol": f_buy_qty - f_sell_qty,
                "foreign_buy_val": f_buy_val,
                "foreign_sell_val": f_sell_val,
                "foreign_net_val": f_net_val,
                "foreign_room": _to_float(mp.get("currentRoom"), np.nan),
                "buy_orders": _to_float(mp.get("totalBuyOrders"), np.nan),
                "buy_order_vol": bid_vol,
                "sell_orders": _to_float(mp.get("totalSellOrders"), np.nan),
                "sell_order_vol": ask_vol,
                "order_imbalance_live": ord_imb,
                "active_buy_pct": np.nan,
                "bid_ask_ratio": bid_ask_ratio,
                "session": str(mp.get("session") or ba.get("session") or ""),
                "has_live_match": bool(vol > 0 or matched > 0 or ato_px > 0 or atc_px > 0),
                "quote_source": "vietcap",
            }
        )
    return pd.DataFrame(parsed)


def fetch_realtime_vn100_snapshot(now_ict: datetime | None = None) -> pd.DataFrame:
    """Fetch live VN100 quotes with resilient cloud fallback: SSI -> Vietcap -> empty history."""
    try:
        df = _fetch_ssi_vn100_snapshot(now_ict=now_ict)
        if len(df) >= 50:
            return df
    except Exception as exc:
        log.warning("SSI live quote failed (%s); falling back to Vietcap", exc)

    try:
        df = _fetch_vietcap_vn100_snapshot(now_ict=now_ict)
        if len(df) >= 50:
            return df
    except Exception as exc:
        log.warning("Vietcap live quote fallback failed (%s); using historical snapshot", exc)

    return pd.DataFrame(
        columns=[
            "symbol", "date", "active_buy_pct", "bid_ask_ratio",
            "vol_projection_scale", "session", "quote_source",
        ]
    )


def merge_live_snapshot_onto_history(
    hist_stocks: pd.DataFrame,
    live_df: pd.DataFrame,
    trailing_sessions: int = 300,
) -> pd.DataFrame:
    """Safely merge live snapshot onto trailing history without duplicating live_date rows."""
    h = hist_stocks.copy()
    h["date"] = pd.to_datetime(h["date"]).dt.normalize()
    cutoff = h["date"].max() - timedelta(days=int(trailing_sessions * 1.6))
    h = h[h["date"] >= cutoff].copy()
    h["volume_effective"] = h["volume"].astype(float)
    if live_df is None or live_df.empty:
        return h.sort_values(["symbol", "date"]).reset_index(drop=True)

    live_map = live_df.set_index("symbol").to_dict("index")
    merged_parts: list[pd.DataFrame] = []

    for sym, grp in h.groupby("symbol", sort=False):
        grp = grp.sort_values("date").reset_index(drop=True)
        lv = live_map.get(sym)
        if lv is None:
            merged_parts.append(grp)
            continue

        live_dt = pd.Timestamp(lv["date"]).normalize()
        last_dt = grp["date"].iloc[-1]
        has_match = bool(lv.get("has_live_match", True))

        if live_dt > last_dt and not has_match:
            # Skip pre-open zero-volume reset bars until ATO/continuous matching starts
            merged_parts.append(grp)
            continue

        row_data = {col: grp[col].iloc[-1] for col in grp.columns}
        for col in grp.columns:
            if col in lv and col != "symbol":
                row_data[col] = lv[col]

        if live_dt == last_dt:
            # Replace last row cleanly without duplicating date row or failing float64->str cast
            grp = pd.concat([grp.iloc[:-1], pd.DataFrame([row_data])], ignore_index=True)
        elif live_dt > last_dt:
            grp = pd.concat([grp, pd.DataFrame([row_data])], ignore_index=True)

        merged_parts.append(grp)

    return pd.concat(merged_parts, ignore_index=True).sort_values(["symbol", "date"]).reset_index(drop=True)


def _refresh_live_indices_and_macro(
    df_indices: pd.DataFrame, df_macro: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pull latest 5-day VNINDEX and Yahoo FX/DXY/US10Y so macro header is fresh."""
    sess = make_session(DEFAULT_HEADERS, pool_size=4)
    idx_df = df_indices.copy()
    idx_df["date"] = pd.to_datetime(idx_df["date"]).dt.normalize()
    now_ts = int(time.time()) + 86400
    # Backfill from last cached index date (up to 90 calendar days) so stale snapshots never leave a hole
    if not idx_df.empty and "date" in idx_df.columns:
        last_idx_dt = pd.to_datetime(idx_df["date"]).max()
        gap_from_ts = int((last_idx_dt - timedelta(days=5)).tz_localize(ICT_TZ).timestamp())
        from_ts = max(now_ts - 90 * 86400, min(now_ts - 14 * 86400, gap_from_ts))
    else:
        from_ts = now_ts - 30 * 86400

    try:
        vni = sess.get(
            DNSE_INDEX_OHLC_URL,
            params={"from": from_ts, "to": now_ts, "symbol": "VNINDEX", "resolution": "1D"},
            timeout=6,
        ).json()
        ts = vni.get("t") or []
        if ts:
            live_vni = pd.DataFrame(
                {
                    "date": pd.to_datetime(ts, unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None).normalize(),
                    "symbol": "VNINDEX",
                    "open": np.array(vni["o"], dtype=float),
                    "high": np.array(vni["h"], dtype=float),
                    "low": np.array(vni["l"], dtype=float),
                    "close": np.array(vni["c"], dtype=float),
                    "volume": np.array(vni["v"], dtype=float),
                }
            )
            idx_df = (
                pd.concat([idx_df, live_vni], ignore_index=True)
                .drop_duplicates(subset=["symbol", "date"], keep="last")
                .sort_values(["symbol", "date"])
                .reset_index(drop=True)
            )
    except Exception as exc:
        log.debug("Live VNINDEX refresh skipped: %s", exc)

    macro_df = df_macro.copy()
    macro_df["date"] = pd.to_datetime(macro_df["date"]).dt.normalize()
    try:
        series_map: dict[str, pd.Series] = {}
        for yf_sym, col in (("VND=X", "usdvnd"), ("DX-Y.NYB", "dxy"), ("^TNX", "us10y"), ("^VIX", "vix"), ("^GSPC", "sp500")):
            res = sess.get(YAHOO_CHART_URL.format(symbol=yf_sym), params={"range": "3mo", "interval": "1d"}, timeout=5).json()
            result = ((res.get("chart") or {}).get("result") or [{}])[0]
            ts = result.get("timestamp") or []
            closes = (((result.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
            if ts and closes:
                dts = pd.to_datetime(ts, unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None).normalize()
                s = pd.Series(pd.to_numeric(closes, errors="coerce"), index=dts, dtype=float).dropna()
                if not s.empty:
                    series_map[col] = s.groupby(level=0).last()
        if series_map:
            new_dates = sorted(set().union(*[set(s.index) for s in series_map.values()]))
            upd = pd.DataFrame({"date": pd.to_datetime(new_dates)})
            for col, s in series_map.items():
                upd[col] = upd["date"].map(s)
            last_row = macro_df.sort_values("date").iloc[-1].to_dict()
            for c in macro_df.columns:
                if c != "date" and c not in upd.columns:
                    upd[c] = last_row.get(c, np.nan)
            macro_df = (
                pd.concat([macro_df, upd[macro_df.columns]], ignore_index=True)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .ffill()
                .reset_index(drop=True)
            )
            macro_df["usdvnd_chg_20d_pct"] = (macro_df["usdvnd"] / macro_df["usdvnd"].shift(20) - 1.0) * 100.0
            macro_df["dxy_chg_20d_pct"] = (macro_df["dxy"] / macro_df["dxy"].shift(20) - 1.0) * 100.0
            if "sp500" in macro_df.columns:
                macro_df["sp500_ret_20d_pct"] = (macro_df["sp500"] / macro_df["sp500"].shift(20) - 1.0) * 100.0
    except Exception as exc:
        log.debug("Live macro refresh skipped: %s", exc)

    return idx_df, macro_df


def _build_reasons_vi(row: pd.Series) -> list[str]:
    reasons: list[str] = []
    warn = str(row.get("fund_warning") or "").strip()
    if warn:
        reasons.append(f"⚠ {warn}")
    sig = str(row.get("action_signal") or "NEUTRAL")
    p_atr = _to_float(row.get("prior_atr_min_20d"))
    base_rng = _to_float(row.get("base_range_60d_pct"))
    bo60 = _to_float(row.get("breakout_60d_pct"))
    dd504 = _to_float(row.get("drawdown_504d_pct"))
    dd252 = _to_float(row.get("drawdown_252d_pct"))
    atr_p = _to_float(row.get("atr_14_pct"))
    pb_val = _to_float(row.get("pb_pit"))
    q_prof = row.get("q_profit")
    q_ok = True if pd.isna(q_prof) else float(q_prof) > 0.0

    if sig in ("TAKE_PROFIT_STRONG", "TAKE_PROFIT_MEDIUM"):
        tp_sc = _to_float(row.get("take_profit_score"))
        run252 = _to_float(row.get("runup_252d_pct"))
        run120 = _to_float(row.get("runup_120d_pct"))
        run60 = _to_float(row.get("runup_60d_pct"))
        cmf_v = _to_float(row.get("cmf_20"))
        ddays_v = _to_float(row.get("dist_days_20d"))
        dma20_v = _to_float(row.get("dist_ma20_pct"))
        if np.isfinite(run60) and run60 >= 65.0:
            reasons.append(f"Chốt lời Parabolic Climax (tăng +{run60:.0f}% 60D)")
        elif np.isfinite(run120) and run120 >= 100.0:
            reasons.append(f"Chốt lời Parabolic Climax (tăng +{run120:.0f}% 120D)")
        elif np.isfinite(run252) and run252 >= 55.0:
            reasons.append(f"Phân phối Stage-3 sau sóng +{run252:.0f}% 1Y")
        else:
            reasons.append(f"Cảnh báo chốt lời / phân phối (TP {tp_sc:.0f}đ)" if np.isfinite(tp_sc) else "Cảnh báo chốt lời / phân phối")
        if np.isfinite(cmf_v) and cmf_v <= -0.08:
            reasons.append(f"Dòng tiền rút CMF {cmf_v:.2f}")
        if np.isfinite(ddays_v) and ddays_v >= 3.0:
            reasons.append(f"{int(ddays_v)} phiên phân phối/20D")
        if np.isfinite(dma20_v) and dma20_v <= -1.0:
            reasons.append(f"Gãy dưới MA20 ({dma20_v:+.1f}%)")
    if sig in ("UPTREND_STRONG", "UPTREND_MEDIUM", "UPTREND_WEAK", "STRONG_UPTREND_BUY", "EARLY_UPTREND"):
        is_s2_reason = (
            np.isfinite(p_atr)
            and p_atr <= 2.60
            and np.isfinite(base_rng)
            and base_rng <= 36.0
            and np.isfinite(bo60)
            and bo60 >= -2.5
        )
        roe_v = _to_float(row.get("roe_pct"))
        ma50_sl20 = _to_float(row.get("ma50_slope_20d"))
        ma200_sl20 = _to_float(row.get("ma200_slope_20d"))
        abv_ma50 = _to_float(row.get("above_ma50_ratio_60d"))
        is_sec_reason = bool(row.get("is_secular_up", False)) or (
            np.isfinite(ma50_sl20)
            and ma50_sl20 >= 0.5
            and np.isfinite(ma200_sl20)
            and ma200_sl20 >= 0.5
            and np.isfinite(abv_ma50)
            and abv_ma50 >= 0.68
            and np.isfinite(roe_v)
            and roe_v >= 17.5
        )
        if is_s2_reason:
            reasons.append(f"Bứt nền chặt Stage-2 (nền 60D {base_rng:.0f}%, ATR {p_atr:.1f}%)")
        elif bool(row.get("is_added_sw", False)) or bool(row.get("is_superwave_up", False)):
            rs20_v = _to_float(row.get("rs_20d_vs_vnindex"))
            if np.isfinite(bo60) and np.isfinite(rs20_v):
                reasons.append(f"Siêu sóng Breakout 60D ({bo60:+.1f}%, RS +{rs20_v:.1f}%)")
            else:
                reasons.append("Siêu sóng Breakout 60D")
        elif is_sec_reason:
            reasons.append(f"Tăng trưởng bền vững đa năm (ROE {roe_v:.0f}%, >MA50/MA200)")
        else:
            if row.get("close", 0) >= (row.get("high_20d_prev") or np.inf) * 0.99:
                reasons.append("Vượt đỉnh 20 phiên")
            if row.get("close", 0) > (row.get("sma_20") or np.inf):
                reasons.append(f"Trên MA20 (+{row.get('dist_ma20_pct', 0):.1f}%)")
        if (row.get("vol_ratio_20d") or 0) >= 1.3:
            reasons.append(f"Vol bùng nổ {row.get('vol_ratio_20d', 1):.1f}x MA20")
        if (row.get("rs_20d_vs_vnindex") or 0) > 1.0:
            reasons.append(f"RS mạnh hơn VNI +{row.get('rs_20d_vs_vnindex', 0):.1f}%")
    if sig in ("BOTTOM_STRONG", "BOTTOM_MEDIUM", "BOTTOM_WEAK", "STRONG_BOTTOM_ZONE", "WATCH_BOTTOM_ZONE"):
        if (row.get("drawdown_60d_pct") or 0) < -55 and (row.get("ret_1d") or 0) <= 0:
            reasons.append("Rơi sâu >55% chưa ngừng rơi (chờ nến xanh)")
        dd504_eff = dd504 if np.isfinite(dd504) else dd252
        if np.isfinite(dd504_eff) and dd504_eff <= -25.0 and np.isfinite(dd252) and dd252 <= -15.0 and np.isfinite(atr_p) and atr_p <= 1.85:
            reasons.append(f"Tích lũy phẳng đáy 2Y (chiết khấu {dd504_eff:.0f}%)")
        elif q_ok and np.isfinite(dd252) and dd252 <= -40.0 and np.isfinite(pb_val) and pb_val <= 1.25:
            reasons.append(f"Chu kỳ sâu P/B {pb_val:.2f} (giảm 1Y {dd252:.0f}%)")
        if (row.get("rsi_14") or 50) <= 35:
            reasons.append(f"RSI quá bán ({row.get('rsi_14', 0):.1f})")
        if (row.get("drawdown_60d_pct") or 0) <= -15:
            reasons.append(f"Chiết khấu {row.get('drawdown_60d_pct', 0):.1f}% từ đỉnh 60D")
        if row.get("rsi_bull_div_flag", 0) > 0:
            reasons.append("Phân kỳ dương RSI")
        if row.get("hammer_flag", 0) > 0:
            reasons.append("Nến rút chân Hammer")

    pqoq = _to_float(row.get("profit_qoq_pct"))
    pyoy = _to_float(row.get("profit_yoy_pct"))
    if q_ok and np.isfinite(pqoq) and pqoq >= 30.0 and np.isfinite(pyoy) and pyoy >= 15.0:
        reasons.append(f"LNST bứt phá +{pqoq:.0f}% QoQ, +{pyoy:.0f}% YoY")
    elif q_ok and np.isfinite(pqoq) and pqoq >= 30.0:
        reasons.append(f"LNST quý đảo chiều +{pqoq:.0f}% QoQ")
    elif q_ok and np.isfinite(pyoy) and pyoy >= 15.0:
        reasons.append(f"LNST +{pyoy:.0f}% YoY")

    mb_prob = _to_float(row.get("ml_multibagger_prob"))
    if np.isfinite(mb_prob) and mb_prob >= 0.25:
        reasons.append(f"Xác suất sóng lớn ML {mb_prob * 100:.0f}%")

    pb_rank = row.get("pb_pct_rank_3y")
    pb_rel = row.get("pb_rel_sector")
    if pd.notna(pb_rank) and float(pb_rank) <= 0.25 and np.isfinite(pb_val):
        if pb_val > 1.5:
            reasons.append(f"P/B {pb_val:.2f} (vùng thấp 3 năm của mã)")
        elif q_ok and (pb_val <= 1.5 or (pd.notna(pb_rel) and float(pb_rel) <= 0.90)):
            reasons.append(f"Định giá rẻ P/B {pb_val:.2f} (thấp 3 năm)")

    if (row.get("foreign_net_val_5d") or 0) > 5:
        reasons.append(f"NN mua ròng 5D +{row.get('foreign_net_val_5d', 0):.1f} tỷ")
    if pd.notna(row.get("active_buy_pct")) and row.get("active_buy_pct", 0) >= 58:
        reasons.append(f"Mua chủ động {row.get('active_buy_pct', 0):.0f}%")

    if (_to_float(row.get("news_forced_sell_20d"), 0.0) or 0.0) > 0:
        reasons.append("⚠ Tin giải chấp/call margin (20D)")
    elif (_to_float(row.get("news_legal_20d"), 0.0) or 0.0) > 0:
        reasons.append("⚠ Tin pháp lý/xử phạt/lỗ (20D)")
    elif (_to_float(row.get("news_dilution_20d"), 0.0) or 0.0) > 0:
        reasons.append("⚠ Tin phát hành/pha loãng (20D)")
    elif int(_to_float(row.get("rss_risk_flag"), 0.0) or 0) > 0:
        src_n = str(row.get("rss_source") or "RSS").strip()
        reasons.append(f"⚠ Tin nóng rủi ro ({src_n})")
    elif (_to_float(row.get("news_earn_net_20d"), 0.0) or 0.0) > 0:
        reasons.append("Tin KQKD tích cực (20D)")
    elif (_to_float(row.get("news_sent_mean_15d"), 0.0) or 0.0) >= 0.45:
        reasons.append(f"Tin tức tích cực ({float(row.get('news_sent_mean_15d')):+.1f})")

    if not reasons:
        reasons.append(f"RSI {row.get('rsi_14', 50):.0f} | MA20 {row.get('dist_ma20_pct', 0):+.1f}%")
    return reasons[:5]


def _apply_live_microstructure_and_signals(scored: pd.DataFrame) -> pd.DataFrame:
    """Apply bounded ±4 pt live active-buy adjustment and re-evaluate action_signal cleanly."""
    out = scored.copy()
    act_buy = out["active_buy_pct"].fillna(50.0) if "active_buy_pct" in out.columns else pd.Series(50.0, index=out.index)
    micro_adj = np.clip((act_buy - 50.0) / 4.0, -4.0, 4.0)

    # Block value traps (latest quarter loss or severe YoY+QoQ collapse) and re-cap after +micro_adj
    q_loss = (out["q_profit"] <= 0.0).fillna(False) if "q_profit" in out.columns else pd.Series(False, index=out.index)
    severe_decay = (
        ((out["profit_yoy_pct"] < -35.0) & (out["profit_qoq_pct"] < -25.0)).fillna(False)
        if ("profit_yoy_pct" in out.columns and "profit_qoq_pct" in out.columns)
        else pd.Series(False, index=out.index)
    )
    no_value_trap = ~(q_loss | severe_decay)

    not_falling_knife = (out["close"] >= out["sma_20"] * 0.98) & (
        out["rsi_14"].fillna(50.0) >= 45.0
    )
    u_adj = np.where(
        not_falling_knife,
        np.clip(out["uptrend_score"] + micro_adj, 0.0, 100.0),
        out["uptrend_score"],
    )
    out["uptrend_score"] = np.where(
        q_loss,
        np.minimum(u_adj, 58.0),
        np.where(severe_decay, np.minimum(u_adj, 62.0), u_adj),
    ).clip(0.0, 100.0)

    pre_sig = out["action_signal"].astype(str) if "action_signal" in out.columns else pd.Series("NEUTRAL", index=out.index)
    pre_bot_tier = out["bottom_tier"].astype(str) if "bottom_tier" in out.columns else pd.Series("NONE", index=out.index)
    pre_tp_tier = out["take_profit_tier"].astype(str) if "take_profit_tier" in out.columns else pd.Series("NONE", index=out.index)
    is_tp_strong = (pre_tp_tier == "STRONG") | (pre_sig == "TAKE_PROFIT_STRONG")
    is_tp_med = (~is_tp_strong) & ((pre_tp_tier == "MEDIUM") | (pre_sig == "TAKE_PROFIT_MEDIUM"))
    no_tp_block = ~(is_tp_strong | is_tp_med)
    out["take_profit_score"] = out["take_profit_score"].fillna(0.0) if "take_profit_score" in out.columns else 0.0
    out["take_profit_tier"] = np.select([is_tp_strong, is_tp_med], ["STRONG", "MEDIUM"], default="NONE")
    ceil_ok = (out["ceiling_hit_flag"].fillna(0.0) == 0.0) if "ceiling_hit_flag" in out.columns else pd.Series(True, index=out.index)
    floor_ok = (out["floor_hit_flag"].fillna(0.0) == 0.0) if "floor_hit_flag" in out.columns else pd.Series(True, index=out.index)
    not_up_cooldown = ~out.get("_in_up_cooldown", pd.Series(False, index=out.index)).astype(bool)

    adtv_ok = (
        (out["_adtv_20d_bn"].fillna(0.0) >= MIN_ADTV_20D_BN)
        if "_adtv_20d_bn" in out.columns
        else pd.Series(True, index=out.index)
    )
    close_pos = out["close_pos_in_bar"].fillna(0.5) if "close_pos_in_bar" in out.columns else pd.Series(0.5, index=out.index)
    is_prof_ok = (out["is_profitable"].fillna(1.0) == 1.0) if "is_profitable" in out.columns else pd.Series(True, index=out.index)
    uptrend_guards = (
        ceil_ok
        & (out["close"] > out["sma_20"])
        & (out["ret_1d"].fillna(0.0) > 0.0)
        & (out["dist_ma20_pct"].fillna(0.0) <= 6.5)
        & (out["ret_5d"].fillna(0.0) <= 9.5)
        & (out["rsi_14"].fillna(50.0) <= 68.0)
        & (close_pos >= 0.50)
        & (out["rs_20d_vs_vnindex"].fillna(0.0) > -1.0)
        & (out["mkt_pct_above_ma20"].fillna(50.0) >= 30.0)
        & is_prof_ok
        & adtv_ok
    )

    _s2_req_cols = (
        "sma_50",
        "prior_atr_min_20d",
        "base_range_60d_pct",
        "ret_60d_prev5",
        "vol_thrust_5d",
        "vol_ratio_20d",
        "cmf_20",
        "obv_slope_10d",
        "breakout_60d_pct",
    )
    if all(c in out.columns for c in _s2_req_cols):
        p_atr_s2 = (
            out["prior_atr_min_20d"].combine_first(out["atr_14_pct"]).fillna(3.0)
            if "atr_14_pct" in out.columns
            else out["prior_atr_min_20d"].fillna(3.0)
        )
        pb_pit_s = out["pb_pit"].fillna(2.5) if "pb_pit" in out.columns else pd.Series(2.5, index=out.index)
        pb_rank_s = out["pb_pct_rank_3y"].fillna(0.5) if "pb_pct_rank_3y" in out.columns else pd.Series(0.5, index=out.index)
        pe_rank_s = out["pe_pct_rank_3y"].fillna(0.5) if "pe_pct_rank_3y" in out.columns else pd.Series(0.5, index=out.index)
        turn_s = out["turnaround_surge"].fillna(0.0) if "turnaround_surge" in out.columns else pd.Series(0.0, index=out.index)
        dd504_s = out["drawdown_504d_pct"].fillna(0.0) if "drawdown_504d_pct" in out.columns else pd.Series(0.0, index=out.index)
        val_or_turn_s2 = (
            (pb_pit_s <= 1.65)
            | (pb_rank_s <= 0.35)
            | (pe_rank_s <= 0.25)
            | (turn_s >= 0.40)
            | (dd504_s <= -25.0)
        )
        s2_setup_live = (
            (out["close"] > out["sma_20"])
            & (out["close"] > out["sma_50"])
            & (out["sma_20"] >= out["sma_50"] * 0.99)
            & (p_atr_s2 <= 2.60)
            & (out["base_range_60d_pct"].fillna(50.0) <= 36.0)
            & (out["ret_60d_prev5"].fillna(30.0) <= 22.0)
            & (out["vol_thrust_5d"].fillna(1.0) >= 2.0)
            & (out["vol_ratio_20d"].fillna(1.0) >= 1.25)
            & (out["cmf_20"].fillna(0.0) >= 0.12)
            & (out["obv_slope_10d"].fillna(0.0) >= 0.35)
            & (out["rs_20d_vs_vnindex"].fillna(0.0) >= 4.0)
            & (out["breakout_60d_pct"].fillna(-10.0) >= -2.5)
            & val_or_turn_s2
        )
        is_q_prof_ok = (out["is_q_profitable"].fillna(1.0) > 0.5) if "is_q_profitable" in out.columns else pd.Series(True, index=out.index)
        vni_ma50_s = out["vnindex_dist_ma50_pct"].fillna(0.0) if "vnindex_dist_ma50_pct" in out.columns else pd.Series(0.0, index=out.index)
        ml_u_ok = (out["ml_uptrend_prob"].fillna(0.0) >= 0.35) if "ml_uptrend_prob" in out.columns else pd.Series(False, index=out.index)
        ml_mb_ok = (out["ml_multibagger_prob"].fillna(0.0) >= 0.22) if "ml_multibagger_prob" in out.columns else pd.Series(False, index=out.index)
        rule_u_ok = (out["uptrend_rule_score"].fillna(0.0) >= 75.0) if "uptrend_rule_score" in out.columns else pd.Series(False, index=out.index)
        s2_prob_ok = (
            (ml_u_ok | ml_mb_ok | rule_u_ok)
            if any(c in out.columns for c in ("ml_uptrend_prob", "ml_multibagger_prob", "uptrend_rule_score"))
            else pd.Series(True, index=out.index)
        )
        stage2_live_guards = (
            ceil_ok
            & s2_setup_live
            & s2_prob_ok
            & (out["dist_ma20_pct"].fillna(0.0).between(4.5, 21.0))
            & (out["ret_1d"].fillna(0.0).between(0.0, 5.8))
            & (out["ret_5d"].fillna(0.0) <= 18.5)
            & (close_pos >= 0.50)
            & is_prof_ok
            & is_q_prof_ok
            & (vni_ma50_s >= -1.5)
            & adtv_ok
        )
        stage2_med_live = (
            ceil_ok
            & s2_setup_live
            & (out["dist_ma20_pct"].fillna(0.0).between(4.5, 21.0))
            & is_prof_ok
            & adtv_ok
        )
    else:
        stage2_live_guards = pd.Series(False, index=out.index)
        stage2_med_live = pd.Series(False, index=out.index)

    _sec_req_cols = ("sma_50", "sma_200", "ma50_slope_20d", "ma200_slope_20d", "above_ma50_ratio_60d")
    if all(c in out.columns for c in _sec_req_cols):
        is_q_prof_sec = (out["is_q_profitable"].fillna(1.0) > 0.5) if "is_q_profitable" in out.columns else pd.Series(True, index=out.index)
        roe_s = out["roe_pct"].fillna(0.0) if "roe_pct" in out.columns else pd.Series(0.0, index=out.index)
        rev_yoy_s = out["rev_yoy_pct"].fillna(0.0) if "rev_yoy_pct" in out.columns else pd.Series(0.0, index=out.index)
        prof_yoy_s = out["profit_yoy_pct"].fillna(0.0) if "profit_yoy_pct" in out.columns else pd.Series(0.0, index=out.index)
        pe_pit_s = out["pe_pit"].fillna(20.0) if "pe_pit" in out.columns else pd.Series(20.0, index=out.index)
        pe_rk_s = out["pe_pct_rank_3y"].fillna(0.5) if "pe_pct_rank_3y" in out.columns else pd.Series(0.5, index=out.index)
        rs252_s = out["rs_252d_vs_vnindex"].fillna(0.0) if "rs_252d_vs_vnindex" in out.columns else pd.Series(0.0, index=out.index)
        rs60_s = out["rs_60d_vs_vnindex"].fillna(0.0) if "rs_60d_vs_vnindex" in out.columns else pd.Series(0.0, index=out.index)
        ddays_s = out["dist_days_20d"].fillna(0.0) if "dist_days_20d" in out.columns else pd.Series(0.0, index=out.index)
        sec_setup_live = (
            (out["close"] > out["sma_50"])
            & (out["sma_50"] > out["sma_200"])
            & (out["ma50_slope_20d"].fillna(0.0) >= 0.5)
            & (out["ma200_slope_20d"].fillna(0.0) >= 0.5)
            & (out["above_ma50_ratio_60d"].fillna(0.0) >= 0.68)
            & (roe_s >= 17.5)
            & is_prof_ok
            & is_q_prof_sec
            & (rev_yoy_s >= 10.0)
            & (prof_yoy_s >= 10.0)
            & (pe_pit_s <= 28.0)
            & (pe_rk_s <= 0.93)
            & ((rs252_s >= 5.0) | (rs60_s >= 2.5))
            & (ddays_s <= 4.0)
            & no_tp_block
            & no_value_trap
        )
        ml_u_sec = (out["ml_uptrend_prob"].fillna(0.0) >= 0.24) if "ml_uptrend_prob" in out.columns else pd.Series(False, index=out.index)
        rule_u_sec = (out["uptrend_rule_score"].fillna(0.0) >= 62.0) if "uptrend_rule_score" in out.columns else pd.Series(False, index=out.index)
        sec_prob_ok = (
            (ml_u_sec | rule_u_sec)
            if any(c in out.columns for c in ("ml_uptrend_prob", "uptrend_rule_score"))
            else pd.Series(True, index=out.index)
        )
        vni_ma50_sec = out["vnindex_dist_ma50_pct"].fillna(0.0) if "vnindex_dist_ma50_pct" in out.columns else pd.Series(0.0, index=out.index)
        vni_ret5_sec = out["vnindex_ret_5d"].fillna(0.0) if "vnindex_ret_5d" in out.columns else pd.Series(0.0, index=out.index)
        sec_vni_ok = (vni_ma50_sec >= -1.5) | ((vni_ma50_sec >= -4.5) & (vni_ret5_sec >= -1.0) & (rs60_s >= 6.0))
        dma50_s = out["dist_ma50_pct"].fillna(0.0) if "dist_ma50_pct" in out.columns else pd.Series(1.0, index=out.index)
        cmf_s = out["cmf_20"].fillna(0.0) if "cmf_20" in out.columns else pd.Series(0.0, index=out.index)
        obv10_s = out["obv_slope_10d"].fillna(0.0) if "obv_slope_10d" in out.columns else pd.Series(0.0, index=out.index)
        f5_s = out["foreign_net_val_5d"].fillna(0.0) if "foreign_net_val_5d" in out.columns else pd.Series(0.0, index=out.index)
        vol_r20_s = out["vol_ratio_20d"].fillna(1.0) if "vol_ratio_20d" in out.columns else pd.Series(1.0, index=out.index)
        f_liq20_s = out["foreign_net_pct_liq_20d"].fillna(0.0) if "foreign_net_pct_liq_20d" in out.columns else pd.Series(0.0, index=out.index)
        secular_live_guards = (
            ceil_ok
            & sec_setup_live
            & sec_prob_ok
            & (out["close"] >= out["sma_20"] * 0.985)
            & (out["sma_20"] >= out["sma_50"] * 0.985)
            & (out["dist_ma20_pct"].fillna(0.0).between(-1.5, 5.0))
            & (dma50_s.between(0.2, 12.0))
            & (out["ret_1d"].fillna(0.0).between(0.2, 5.8))
            & (out["ret_5d"].fillna(0.0) <= 7.0)
            & (close_pos >= 0.50)
            & (out["rsi_14"].fillna(50.0).between(46.0, 68.0))
            & ((cmf_s >= -0.02) | (obv10_s >= 0.02) | (f5_s >= 2.0))
            & (vol_r20_s >= 0.75)
            & (f_liq20_s >= -4.5)
            & sec_vni_ok
            & adtv_ok
            & no_tp_block
        )
        secular_med_live = (
            ceil_ok
            & sec_setup_live
            & (out["dist_ma20_pct"].fillna(0.0).between(-1.5, 5.0))
            & is_prof_ok
            & adtv_ok
            & no_tp_block
        )
    else:
        secular_live_guards = pd.Series(False, index=out.index)
        secular_med_live = pd.Series(False, index=out.index)

    pre_is_up_strong = pre_sig.isin(["UPTREND_STRONG", "STRONG_UPTREND_BUY"])
    pre_is_up_med = pre_sig.isin(["UPTREND_MEDIUM"])
    pre_is_up_weak = pre_sig.isin(["UPTREND_WEAK", "EARLY_UPTREND"])
    pre_is_bot_strong = pre_sig.isin(["BOTTOM_STRONG", "STRONG_BOTTOM_ZONE"]) | (pre_bot_tier == "STRONG")
    pre_is_bot_med = pre_sig.isin(["BOTTOM_MEDIUM"]) | (pre_bot_tier == "MEDIUM")
    pre_is_bot_weak = pre_sig.isin(["BOTTOM_WEAK", "WATCH_BOTTOM_ZONE"]) | (pre_bot_tier == "WEAK")

    is_strong_up = (
        (out["uptrend_score"] >= UPTREND_STRONG_THRESHOLD)
        & ceil_ok
        & no_value_trap
        & no_tp_block
        & ((pre_is_up_strong & (out["close"] > out["sma_20"]) & is_prof_ok) | (not_up_cooldown & (uptrend_guards | stage2_live_guards | secular_live_guards)))
    )
    is_med_up = (
        (~is_strong_up)
        & (out["uptrend_score"] >= UPTREND_MEDIUM_THRESHOLD)
        & (out["close"] > out["sma_20"])
        & ceil_ok
        & no_value_trap
        & no_tp_block
        & (
            (pre_is_up_strong & is_prof_ok)
            | (pre_is_up_med & is_prof_ok)
            | stage2_med_live
            | secular_med_live
            | ((out["ret_1d"].fillna(0.0) > -0.5) & (out["dist_ma20_pct"].fillna(0.0) <= 6.0) & is_prof_ok & adtv_ok)
        )
    )
    is_weak_up = (
        (~is_strong_up)
        & (~is_med_up)
        & (out["uptrend_score"] >= UPTREND_WEAK_THRESHOLD)
        & (out["close"] > out["sma_20"])
        & no_value_trap
        & no_tp_block
        & (
            (pre_is_up_weak & is_prof_ok)
            | (pre_is_up_med & is_prof_ok)
            | (pre_is_up_strong & is_prof_ok)
            | ((out["dist_ma20_pct"].fillna(0.0).between(-1.5, 7.5)) & is_prof_ok & adtv_ok)
        )
    )

    is_strong_bot = pre_is_bot_strong & (out["bottom_score"] >= BOTTOM_STRONG_THRESHOLD) & floor_ok & no_value_trap
    is_med_bot = (~is_strong_bot) & (pre_is_bot_strong | pre_is_bot_med) & (out["bottom_score"] >= BOTTOM_MEDIUM_THRESHOLD) & floor_ok & no_value_trap
    is_weak_bot = (~is_strong_bot) & (~is_med_bot) & (pre_is_bot_strong | pre_is_bot_med | pre_is_bot_weak) & (out["bottom_score"] >= BOTTOM_WEAK_THRESHOLD) & no_value_trap

    out["uptrend_tier"] = np.select([is_strong_up, is_med_up, is_weak_up], ["STRONG", "MEDIUM", "WEAK"], default="NONE")
    out["bottom_tier"] = np.select([is_strong_bot, is_med_bot, is_weak_bot], ["STRONG", "MEDIUM", "WEAK"], default="NONE")
    if "is_superwave_up" in out.columns:
        out["is_superwave_up"] = out["is_superwave_up"].fillna(False).astype(bool)
    if "is_added_sw" in out.columns:
        out["is_added_sw"] = out["is_added_sw"].fillna(False).astype(bool) & is_strong_up

    out["action_signal"] = np.select(
        [is_strong_up, is_strong_bot, is_med_up, is_med_bot, is_weak_up, is_weak_bot, is_tp_strong, is_tp_med],
        [
            "UPTREND_STRONG", "BOTTOM_STRONG", "UPTREND_MEDIUM", "BOTTOM_MEDIUM",
            "UPTREND_WEAK", "BOTTOM_WEAK", "TAKE_PROFIT_STRONG", "TAKE_PROFIT_MEDIUM",
        ],
        default="NEUTRAL",
    )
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
    return out


_SCAN_STOCK_COLS = [
    "date", "symbol",
    "open", "high", "low", "close",
    "open_raw", "high_raw", "low_raw", "close_raw",
    "ceiling_price", "floor_price", "pct_change",
    "volume", "match_val", "deal_val", "foreign_net_val",
    "buy_orders", "buy_order_vol", "sell_orders", "sell_order_vol",
]


def _release_unused_memory() -> None:
    """Force Python GC and return freed PyArrow buffers to the OS."""
    gc.collect()
    try:
        pa.default_memory_pool().release_unused()
    except Exception:
        pass


def _read_recent_daily_stocks(trailing_sessions: int = 820) -> pd.DataFrame:
    """Read only scan-required columns and recent ~1,350 calendar days from daily_stocks.parquet."""
    path = DATA_DIR / "daily_stocks.parquet"
    pf = pq.ParquetFile(path)
    avail_cols = set(pf.schema_arrow.names)
    cols = [c for c in _SCAN_STOCK_COLS if c in avail_cols]
    if "date" in avail_cols:
        dates_tbl = pf.read(columns=["date"])
        max_dt = pd.to_datetime(dates_tbl.column("date").to_pandas()).max()
        del dates_tbl
        if pd.notna(max_dt):
            cutoff = (pd.Timestamp(max_dt) - timedelta(days=int(trailing_sessions * 1.65))).to_pydatetime()
            df = pd.read_parquet(path, columns=cols, filters=[("date", ">=", cutoff)], use_threads=False)
            _release_unused_memory()
            return df
    df = pd.read_parquet(path, columns=cols, use_threads=False)
    _release_unused_memory()
    return df


def run_realtime_scan(save_outputs: bool = True, dispatch_alerts: bool = True) -> dict[str, Any]:
    """Run live VN100 scan, compute scores + trade plans, and trigger deduplicated alerts."""
    hist_stocks = _read_recent_daily_stocks(trailing_sessions=820)
    df_indices = pd.read_parquet(DATA_DIR / "daily_indices.parquet")
    df_fund = pd.read_parquet(DATA_DIR / "fundamentals.parquet")
    df_macro = pd.read_parquet(DATA_DIR / "macro_daily.parquet")
    uni_path = DATA_DIR / "universe_vn100.parquet"
    df_universe = pd.read_parquet(uni_path) if uni_path.exists() else pd.DataFrame()

    now_ict = datetime.now(ICT_TZ)
    live_df = fetch_realtime_vn100_snapshot(now_ict=now_ict)
    idx_df, macro_df = _refresh_live_indices_and_macro(df_indices, df_macro)
    del df_indices, df_macro

    # Track median per-symbol history max date so 1..3 repaired stocks don't mask a stale panel
    hist_med_dt = pd.to_datetime(hist_stocks.groupby("symbol", sort=False)["date"].max()).median() if not hist_stocks.empty else pd.NaT
    hist_max_date = hist_med_dt.strftime("%Y-%m-%d") if pd.notna(hist_med_dt) else ""
    live_max_dt = pd.to_datetime(live_df["date"]).max() if (not live_df.empty and "date" in live_df.columns) else pd.NaT
    history_gap_days = (
        max(0, int(len(pd.bdate_range(hist_med_dt, live_max_dt))) - 1)
        if pd.notna(hist_med_dt) and pd.notna(live_max_dt) and live_max_dt > hist_med_dt
        else 0
    )
    if history_gap_days > 3:
        log.warning("daily_stocks.parquet stale: median max=%s vs live=%s (gap=%d bdays); run `sync --daily-only`", hist_max_date, live_max_dt.strftime("%Y-%m-%d"), history_gap_days)

    combined = merge_live_snapshot_onto_history(hist_stocks, live_df, trailing_sessions=820)
    del hist_stocks
    _release_unused_memory()

    # Compute 3-year technicals & PIT valuation ranks per symbol and trim immediately to 45D
    # (keeps Peak RSS < 320 MB on 512MB Render Free while remaining 100% mathematically identical)
    recent_cutoff = pd.to_datetime(combined["date"]).max() - timedelta(days=45)
    idx_cutoff = recent_cutoff - timedelta(days=400)
    idx_df = idx_df[pd.to_datetime(idx_df["date"]) >= idx_cutoff].reset_index(drop=True)
    macro_cutoff = recent_cutoff - timedelta(days=150)
    macro_df = macro_df[pd.to_datetime(macro_df["date"]) >= macro_cutoff].reset_index(drop=True)
    # Load only the recent 160D window and ML-clean sources after combined trims hist_stocks to minimize peak RSS
    df_events = pd.DataFrame()
    ev_path = DATA_DIR / "corporate_events.parquet"
    if ev_path.exists():
        ev_avail = set(pq.read_schema(ev_path).names)
        ev_dt_col = "trade_date" if "trade_date" in ev_avail else "date"
        ev_cutoff = (recent_cutoff - timedelta(days=160)).to_pydatetime()
        ev_filters: list[tuple[str, str, Any]] = [(ev_dt_col, ">=", ev_cutoff)]
        if "source" in ev_avail:
            ev_filters.append(("source", "in", list(ML_NEWS_SOURCES)))
        ev_keep = [
            c
            for c in (
                "symbol", "date", "pub_dt", "trade_date", "source", "title", "sent_score",
                "is_insider_buy", "is_insider_sell", "is_dividend",
                "is_positive_news", "is_negative_news",
                "is_dilution_risk", "is_forced_sell", "is_legal_risk",
                "is_earnings_pos", "is_earnings_neg",
            )
            if c in ev_avail
        ]
        df_events = pd.read_parquet(
            ev_path,
            columns=ev_keep or None,
            filters=ev_filters,
            use_threads=False,
        )
        _release_unused_memory()

    fund_by_sym = {sym: f_grp for sym, f_grp in df_fund.groupby("symbol", sort=False)}
    empty_fund = df_fund.iloc[0:0].copy()
    del df_fund

    parts: list[pd.DataFrame] = []
    for sym, grp in combined.groupby("symbol", sort=False):
        sym_panel = compute_stock_technicals_and_flow(grp)
        sym_fund = fund_by_sym.get(sym, empty_fund)
        if not sym_fund.empty:
            sym_panel = attach_fundamentals_pit(sym_panel, sym_fund)
        else:
            sym_panel = attach_fundamentals_pit(sym_panel, empty_fund)
        sym_panel = sym_panel[sym_panel["date"] >= recent_cutoff]
        if not sym_panel.empty:
            parts.append(sym_panel)

    del combined, fund_by_sym, empty_fund
    panel = pd.concat(parts, ignore_index=True)
    del parts
    _release_unused_memory()

    panel = attach_breadth_macro_events(panel, idx_df, macro_df, df_events, df_universe)
    del idx_df, macro_df, df_events, df_universe
    _release_unused_memory()

    # Score full 45-day panel BEFORE tail(1) so causal 5-session cooldown/freshness matches backtests
    with open(MODELS_PATH, "rb") as f:
        bundle = pickle.load(f)
    scored_panel = score_dataframe(panel, bundle).sort_values(["symbol", "date"]).reset_index(drop=True)
    scored_panel["_in_up_cooldown"] = (
        scored_panel.groupby("symbol", sort=False)["action_signal"]
        .transform(
            lambda s: s.isin(["UPTREND_STRONG", "STRONG_UPTREND_BUY"])
            .shift(1, fill_value=False)
            .rolling(STRONG_COOLDOWN_SESSIONS, min_periods=1)
            .max()
            .astype(bool)
        )
    )
    scored_panel["_tv_bn"] = (
        scored_panel["close_raw"].astype(float).fillna(0.0)
        * scored_panel["volume"].astype(float).fillna(0.0)
        / 1e9
    )
    scored_panel["_adtv_20d_bn"] = (
        scored_panel.groupby("symbol", sort=False)["_tv_bn"]
        .transform(lambda s: s.rolling(20, min_periods=1).mean())
    )

    # Take latest row per symbol and attach live microstructure fields
    latest = scored_panel.groupby("symbol", as_index=False, sort=False).tail(1).copy()
    live_extra = live_df[["symbol", "active_buy_pct", "bid_ask_ratio", "vol_projection_scale", "session"]].drop_duplicates("symbol")
    scored = pd.merge(
        latest.drop(columns=[c for c in ("active_buy_pct", "bid_ask_ratio", "vol_projection_scale", "session") if c in latest.columns]),
        live_extra,
        on="symbol",
        how="left",
    )

    scored = _apply_live_microstructure_and_signals(scored)
    scored = scored.drop(columns=[c for c in ("_in_up_cooldown", "_adtv_20d_bn", "_tv_bn") if c in scored.columns])

    # Graceful live multi-source RSS news pulse (7 financial news sites)
    news_pulse: dict[str, Any] = {
        "total_articles": 0, "sources_ok": [], "avg_score": 5.0,
        "pct_positive": 0.0, "pct_negative": 0.0,
        "macro_stress_cnt": 0, "macro_tailwind_cnt": 0,
        "mood_label": "Chưa có dữ liệu", "top_headlines": [],
    }
    sym_rss_hits: dict[str, dict[str, Any]] = {}
    try:
        from vn100.news_fetcher import fetch_live_rss_news

        _, raw_pulse = fetch_live_rss_news(
            vn100_symbols=scored["symbol"].astype(str).tolist(),
            timeout=4.0,
            save_cache=save_outputs,
        )
        sym_rss_hits = raw_pulse.pop("symbol_hits", {}) or {}
        news_pulse = raw_pulse
    except Exception as exc:
        log.debug("Live RSS pulse skipped: %s", exc)

    scored["rss_headline"] = [str(sym_rss_hits.get(s, {}).get("latest_title", "")) for s in scored["symbol"].astype(str)]
    scored["rss_source"] = [str(sym_rss_hits.get(s, {}).get("latest_source", "")) for s in scored["symbol"].astype(str)]
    scored["rss_sentiment"] = [str(sym_rss_hits.get(s, {}).get("latest_sentiment", "")) for s in scored["symbol"].astype(str)]
    scored["rss_url"] = [str(sym_rss_hits.get(s, {}).get("latest_url", "")) for s in scored["symbol"].astype(str)]
    scored["rss_risk_flag"] = [int(sym_rss_hits.get(s, {}).get("risk_flag", 0)) for s in scored["symbol"].astype(str)]

    # Concrete Trade Plan from shared scoring_model helper
    scored = compute_trade_plan(scored)
    scored["reasons"] = ["; ".join(_build_reasons_vi(r)) for _, r in scored.iterrows()]
    scored["scan_timestamp"] = now_ict.strftime("%Y-%m-%d %H:%M:%S ICT")
    scored["trading_date"] = scored["date"].dt.strftime("%Y-%m-%d")

    scored = scored.sort_values(
        by=["uptrend_score", "bottom_score"], ascending=[False, False]
    ).reset_index(drop=True)

    # Build macro & breadth regime header
    r0 = scored.iloc[0]
    macro_header = {
        "scan_time": now_ict.strftime("%Y-%m-%d %H:%M:%S ICT"),
        "trading_date": str(r0["trading_date"]),
        "vnindex_close": round(float(r0.get("vnindex_close") or 0), 2),
        "vnindex_ret_1d": round(float(r0.get("vnindex_ret_1d") or 0), 2),
        "vnindex_rsi_14": round(float(r0.get("vnindex_rsi_14") or 50), 1),
        "mkt_pct_above_ma20": round(float(r0.get("mkt_pct_above_ma20") or 0), 1),
        "mkt_pct_above_ma50": round(float(r0.get("mkt_pct_above_ma50") or 0), 1),
        "mkt_pct_rsi_lt30": round(float(r0.get("mkt_pct_rsi_lt30") or 0), 1),
        "mkt_foreign_net_1d_bn": round(float(scored["foreign_net_val_1d"].fillna(0).sum()), 1),
        "usdvnd": round(float(r0.get("usdvnd") or 0), 0),
        "dxy": round(float(r0.get("dxy") or 0), 2),
        "us10y": round(float(r0.get("us10y") or 0), 2),
        "sbv_rate": round(float(r0.get("sbv_rate") or 4.5), 2),
        "erp_pct": round(float(r0.get("erp_pct") or 0), 2),
        "quote_source": str(live_df["quote_source"].iloc[0]) if (not live_df.empty and "quote_source" in live_df.columns) else "history_fallback",
        "history_max_date": hist_max_date,
        "history_gap_days": history_gap_days,
        "counts": scored["action_signal"].value_counts().to_dict(),
        "news_pulse": news_pulse,
    }

    if save_outputs:
        export_cols = [
            "symbol", "sector_vn", "trading_date", "action_signal",
            "bottom_tier", "uptrend_tier", "take_profit_tier", "signal_family", "signal_tier",
            "is_superwave_up", "is_added_sw",
            "bottom_score", "uptrend_score", "take_profit_score",
            "ml_bottom_prob", "ml_uptrend_prob", "ml_multibagger_prob",
            "bottom_tech", "bottom_flow", "bottom_fund", "bottom_macro",
            "uptrend_tech", "uptrend_flow", "uptrend_fund", "uptrend_macro",
            "close_raw", "pct_change", "vol_ratio_20d", "vol_projection_scale", "active_buy_pct",
            "foreign_net_val_1d", "foreign_net_val_5d",
            "rsi_14", "drawdown_60d_pct", "dist_ma20_pct", "rs_20d_vs_vnindex",
            "pe_pit", "pb_pit", "roe_pct", "profit_yoy_pct", "profit_qoq_pct", "rev_yoy_pct",
            "q_profit_bn", "net_margin_pct", "debt_equity", "fund_warning",
            "news_sent_mean_15d", "news_risk_any_20d", "news_legal_20d", "news_forced_sell_20d", "news_dilution_20d",
            "rss_headline", "rss_source", "rss_sentiment", "rss_url", "rss_risk_flag",
            "buy_zone_low", "buy_zone_high", "stop_loss", "target_1", "target_2", "trail_trigger", "rr_ratio",
            "reasons", "scan_timestamp",
        ]
        clean_df = scored[[c for c in export_cols if c in scored.columns]].copy()
        clean_df.to_csv(OUTPUTS_DIR / "latest_scan.csv", index=False)
        with open(OUTPUTS_DIR / "latest_scan.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "macro": macro_header,
                    "stocks": clean_df.replace({np.nan: None}).to_dict("records"),
                },
                f,
                ensure_ascii=False,
                indent=2,
            )

    new_alerts = AlertManager().process_scan(scored, macro=macro_header) if dispatch_alerts else []
    return {"macro": macro_header, "stocks": scored, "new_alerts": new_alerts}


# ---------------------------------------------------------------------------
# Alert Persistence (SQLite) & Multi-Channel Dispatch (Console / Telegram / Webhook)
# ---------------------------------------------------------------------------

class AlertManager:
    """Deduplicated alert persistence in SQLite + Telegram/Webhook notifications."""

    def __init__(self, db_path: Any = ALERTS_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    trading_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    signal_type TEXT NOT NULL,
                    price REAL,
                    bottom_score REAL,
                    uptrend_score REAL,
                    buy_zone TEXT,
                    stop_loss REAL,
                    target_1 REAL,
                    reasons TEXT,
                    UNIQUE(symbol, trading_date, signal_type)
                )
                """
            )

    def process_scan(
        self, scored_df: pd.DataFrame, macro: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Persist new actionable alerts and dispatch notifications."""
        actionable = scored_df[
            scored_df["action_signal"].isin(
                [*SIGNAL_TYPES_6, *TAKE_PROFIT_SIGNALS, "STRONG_UPTREND_BUY", "STRONG_BOTTOM_ZONE", "EARLY_UPTREND", "WATCH_BOTTOM_ZONE"]
            )
        ].copy()
        new_alerts: list[dict[str, Any]] = []
        now_str = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M:%S ICT")

        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            for _, row in actionable.iterrows():
                sig = str(row["action_signal"])
                sym = str(row["symbol"])
                tdate = str(row["trading_date"])
                buy_zone = f"{int(row['buy_zone_low']):,} - {int(row['buy_zone_high']):,}"
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO alerts (
                        created_at, trading_date, symbol, signal_type, price,
                        bottom_score, uptrend_score, buy_zone, stop_loss, target_1, reasons
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now_str, tdate, sym, sig, float(row["close_raw"]),
                        round(float(row["bottom_score"]), 1),
                        round(float(row["uptrend_score"]), 1),
                        buy_zone,
                        float(row["stop_loss"]),
                        float(row["target_1"]),
                        str(row["reasons"]),
                    ),
                )
                if cur.rowcount > 0:
                    new_alerts.append(
                        {
                            "created_at": now_str,
                            "trading_date": tdate,
                            "symbol": sym,
                            "signal_type": sig,
                            "price": float(row["close_raw"]),
                            "bottom_score": round(float(row["bottom_score"]), 1),
                            "uptrend_score": round(float(row["uptrend_score"]), 1),
                            "buy_zone": buy_zone,
                            "stop_loss": float(row["stop_loss"]),
                            "target_1": float(row["target_1"]),
                            "reasons": str(row["reasons"]),
                        }
                    )

        # Send external notifications only for high-conviction alerts
        high_conv = [
            a for a in new_alerts
            if a["signal_type"] in (*HIGH_CONVICTION_SIGNALS, "TAKE_PROFIT_STRONG", "STRONG_UPTREND_BUY", "STRONG_BOTTOM_ZONE")
        ]
        if high_conv:
            self._dispatch_external(high_conv, macro=macro)
        return new_alerts

    def _dispatch_external(
        self, alerts: list[dict[str, Any]], macro: dict[str, Any] | None = None
    ) -> dict[str, dict[str, Any]]:
        """Dispatch alerts via configured mobile channels and return per-channel status."""
        return dispatch_mobile_alerts(alerts, macro=macro)

    def send_test_alert(self) -> dict[str, Any]:
        """Log and optionally dispatch a test alert to verify alert channels."""
        sample = {
            "created_at": datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M:%S ICT"),
            "trading_date": datetime.now(ICT_TZ).strftime("%Y-%m-%d"),
            "symbol": "TEST_VN100",
            "signal_type": "TEST_ALERT",
            "price": 50000.0,
            "bottom_score": 75.0,
            "uptrend_score": 80.0,
            "buy_zone": "49,250 - 50,750",
            "stop_loss": 46500.0,
            "target_1": 57000.0,
            "reasons": "Kiểm tra kết nối hệ thống cảnh báo VN100",
        }
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO alerts (
                    created_at, trading_date, symbol, signal_type, price,
                    bottom_score, uptrend_score, buy_zone, stop_loss, target_1, reasons
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sample["created_at"], sample["trading_date"], sample["symbol"], sample["signal_type"],
                    sample["price"], sample["bottom_score"], sample["uptrend_score"],
                    sample["buy_zone"], sample["stop_loss"], sample["target_1"], sample["reasons"],
                ),
            )
        delivery_results = self._dispatch_external([sample])
        return {**sample, "delivery": delivery_results}

    def get_recent_alerts(self, limit: int = 100) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(r) for r in rows]


def print_scan_summary(scan_res: dict[str, Any], top: int = 25) -> None:
    """Pretty-print macro regime and top VN100 Bottom & Uptrend candidates to console."""
    m = scan_res["macro"]
    print(
        f"\n=== VN100 REAL-TIME RADAR ({m['scan_time']} | Phiên {m['trading_date']}) ===\n"
        f"VN-Index: {m['vnindex_close']:.2f} ({m['vnindex_ret_1d']:+.2f}%) | RSI(14): {m['vnindex_rsi_14']} | "
        f"% > MA20: {m['mkt_pct_above_ma20']}% | % RSI<30: {m['mkt_pct_rsi_lt30']}%\n"
        f"NN ròng VN100: {m['mkt_foreign_net_1d_bn']:+.1f} tỷ | USD/VND: {m['usdvnd']:,.0f} | "
        f"DXY: {m['dxy']} | US10Y: {m['us10y']}% | LS NHNN: {m['sbv_rate']}% | ERP: {m['erp_pct']}%\n"
        f"Phân bổ tín hiệu: {m['counts']}\n"
    )
    df = scan_res["stocks"].copy()

    up_df = df.sort_values("uptrend_score", ascending=False).head(top)
    print(f"--- TOP {top} CỔ PHIẾU ĐIỂM UPTREND MUA ---")
    print(
        tabulate(
            up_df[
                [
                    "symbol", "action_signal", "uptrend_score", "bottom_score",
                    "close_raw", "pct_change", "vol_ratio_20d", "rsi_14",
                    "pe_pit", "pb_pit", "stop_loss", "target_1", "reasons",
                ]
            ].round(2),
            headers="keys",
            tablefmt="simple",
            showindex=False,
        )
    )

    bot_df = df.sort_values("bottom_score", ascending=False).head(min(15, top))
    print(f"\n--- TOP {min(15, top)} CỔ PHIẾU VÙNG ĐÁY / QUÁ BÁN ---")
    print(
        tabulate(
            bot_df[
                [
                    "symbol", "action_signal", "bottom_score", "uptrend_score",
                    "close_raw", "drawdown_60d_pct", "rsi_14", "mfi_14",
                    "pb_pit", "pb_pct_rank_3y", "foreign_net_val_5d", "reasons",
                ]
            ].round(2),
            headers="keys",
            tablefmt="simple",
            showindex=False,
        )
    )
