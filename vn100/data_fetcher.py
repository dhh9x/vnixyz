"""Multi-threaded historical & incremental data fetchers for VN100 (2020-2026)."""

from __future__ import annotations

import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import requests
from lxml import html as lxml_html
from requests.adapters import HTTPAdapter
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential
from tqdm import tqdm

from vn100.config import (
    CAFEF_EVENTS_URL,
    CAFEF_FI_URL,
    DATA_DIR,
    DEFAULT_HEADERS,
    DNSE_INDEX_OHLC_URL,
    DNSE_STOCK_OHLC_URL,
    ICT_TZ,
    RAW_STOCKS_DIR,
    SBV_REFINANCING_RATES,
    SSI_FIN_IND_URL,
    SSI_HEADERS,
    SSI_STOCK_HIST_URL,
    SSI_VN100_REALTIME_URL,
    VCI_COMPANY_URL,
    VCI_FIN_STMT_URL,
    VCI_HEADERS,
    VCI_VN100_URL,
    VN100_INDICES,
    WARMUP_START_DATE,
    WARMUP_START_DDMMYYYY,
    WARMUP_START_TS,
    WORLDBANK_VN_MACRO_URL,
    YAHOO_CHART_URL,
    YAHOO_MACRO_SYMBOLS,
)

log = logging.getLogger(__name__)


def make_session(headers: dict[str, str], pool_size: int = 20) -> requests.Session:
    """Create a keep-alive requests.Session with a sized connection pool."""
    sess = requests.Session()
    sess.headers.update(headers)
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    return sess


def _to_float(val: Any) -> float:
    if val is None or val == "":
        return float("nan")
    try:
        return float(val)
    except (TypeError, ValueError):
        return float("nan")


@retry(
    retry=retry_if_exception_type((requests.RequestException, ValueError)),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    stop=stop_after_attempt(4),
    reraise=True,
)
def _get_json(sess: requests.Session, url: str, params: dict[str, Any] | None = None, timeout: int = 15) -> Any:
    resp = sess.get(url, params=params, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


@retry(
    retry=retry_if_exception_type(requests.RequestException),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _get_text(sess: requests.Session, url: str, params: dict[str, Any] | None = None, timeout: int = 15) -> str:
    resp = sess.get(url, params=params, timeout=timeout)
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# 1. VN100 Universe & Company Metadata
# ---------------------------------------------------------------------------

def fetch_vn100_universe(force: bool = False) -> pd.DataFrame:
    """Fetch all 100 VN100 constituent tickers plus sector/free-float metadata."""
    out_path = DATA_DIR / "universe_vn100.parquet"
    if out_path.exists() and not force:
        df = pd.read_parquet(out_path)
        if len(df) >= 95:
            return df

    ssi_sess = make_session(SSI_HEADERS, pool_size=10)
    vci_sess = make_session(VCI_HEADERS, pool_size=16)

    ssi_rows: list[dict[str, Any]] = []
    try:
        payload = _get_json(ssi_sess, SSI_VN100_REALTIME_URL)
        ssi_rows = payload.get("data", [])
    except Exception as exc:
        log.warning("SSI VN100 list failed (%s), falling back to Vietcap", exc)

    if ssi_rows:
        base_map = {
            r["stockSymbol"]: {
                "symbol": r["stockSymbol"],
                "company_name_vi": r.get("companyNameVi") or "",
                "company_name_en": r.get("companyNameEn") or "",
                "exchange": r.get("exchange") or "HOSE",
            }
            for r in ssi_rows
            if r.get("stockSymbol")
        }
    else:
        vci_list = _get_json(vci_sess, VCI_VN100_URL)
        base_map = {
            r["symbol"]: {"symbol": r["symbol"], "company_name_vi": "", "company_name_en": "", "exchange": "HOSE"}
            for r in vci_list
            if r.get("symbol")
        }

    symbols = sorted(base_map.keys())

    def _fetch_meta(sym: str) -> dict[str, Any]:
        row = dict(base_map[sym])
        try:
            info = _get_json(vci_sess, VCI_COMPANY_URL.format(symbol=sym)).get("data") or {}
            row.update(
                {
                    "company_name_vi": info.get("viOrganName") or row["company_name_vi"],
                    "company_name_en": info.get("enOrganName") or row["company_name_en"],
                    "sector": info.get("sector") or "Unknown",
                    "sector_vn": info.get("sectorVn") or info.get("sector") or "Khác",
                    "icb_code_lv2": str(info.get("icbCodeLv2") or ""),
                    "is_bank": bool(info.get("isBank")),
                    "shares_outstanding": _to_float(info.get("issueShare") or info.get("numberOfSharesMktCap")),
                    "free_float_pct": _to_float(info.get("freeFloatPercentage")),
                    "foreign_pct": _to_float(info.get("foreignerPercentage")),
                    "max_foreign_pct": _to_float(info.get("maximumForeignPercentage")),
                    "listing_date": info.get("listingDate"),
                    "vci_rating": info.get("rating") or "",
                    "vci_target_price": _to_float(info.get("targetPrice")),
                }
            )
        except Exception as exc:
            log.warning("VCI metadata failed for %s: %s", sym, exc)
            row.update({"sector": "Unknown", "sector_vn": "Khác", "is_bank": False})
        return row

    records: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_fetch_meta, symbols):
            records.append(res)

    df = pd.DataFrame(records).sort_values("symbol").reset_index(drop=True)
    df.to_parquet(out_path, index=False)
    return df


# ---------------------------------------------------------------------------
# 2. Historical Daily Stock OHLCV + Foreign Flow + Order Flow (2019-05..now)
# ---------------------------------------------------------------------------

def _parse_ssi_stock_rows(raw_rows: list[dict[str, Any]], symbol: str) -> pd.DataFrame:
    if not raw_rows:
        return pd.DataFrame()
    records = []
    for r in raw_rows:
        tdate = r.get("tradingDate")
        if not tdate:
            continue
        records.append(
            {
                "date": pd.to_datetime(tdate, format="%d/%m/%Y", errors="coerce"),
                "symbol": symbol,
                "open": _to_float(r.get("open")),
                "high": _to_float(r.get("high")),
                "low": _to_float(r.get("low")),
                "close": _to_float(r.get("closePriceAdjusted") or r.get("close")),
                "open_raw": _to_float(r.get("openRaw")),
                "high_raw": _to_float(r.get("highRaw")),
                "low_raw": _to_float(r.get("lowRaw")),
                "close_raw": _to_float(r.get("closeRaw")),
                "ref_price": _to_float(r.get("refPrice")),
                "ceiling_price": _to_float(r.get("ceilingPrice")),
                "floor_price": _to_float(r.get("floorPrice")),
                "avg_price": _to_float(r.get("avgPrice")),
                "pct_change": _to_float(r.get("perPriceChange")),
                "volume": _to_float(r.get("totalMatchVol") or r.get("volume")),
                "match_val": _to_float(r.get("totalMatchVal")),
                "deal_vol": _to_float(r.get("totalDealVol")),
                "deal_val": _to_float(r.get("totalDealVal")),
                "foreign_buy_vol": _to_float(r.get("foreignBuyVolTotal")),
                "foreign_sell_vol": _to_float(r.get("foreignSellVolTotal")),
                "foreign_net_vol": _to_float(r.get("netBuySellVol")),
                "foreign_buy_val": _to_float(r.get("foreignBuyValTotal")),
                "foreign_sell_val": _to_float(r.get("foreignSellValTotal")),
                "foreign_net_val": _to_float(r.get("netBuySellVal")),
                "foreign_room": _to_float(r.get("foreignCurrentRoom")),
                "buy_orders": _to_float(r.get("totalBuyTrade")),
                "buy_order_vol": _to_float(r.get("totalBuyTradeVol")),
                "sell_orders": _to_float(r.get("totalSellTrade")),
                "sell_order_vol": _to_float(r.get("totalSellTradeVol")),
            }
        )
    df = pd.DataFrame(records)
    df = df.dropna(subset=["date", "close"]).drop_duplicates(subset=["date"]).sort_values("date")
    return df.reset_index(drop=True)


def _fetch_dnse_stock_fallback(sess: requests.Session, symbol: str, start_ts: int, end_ts: int) -> pd.DataFrame:
    """Fallback OHLCV from DNSE (stock prices are in 1,000 VND -> multiply by 1,000)."""
    params = {"from": start_ts, "to": end_ts, "symbol": symbol, "resolution": "1D"}
    payload = _get_json(sess, DNSE_STOCK_OHLC_URL, params=params)
    ts = payload.get("t", [])
    if not ts:
        return pd.DataFrame()
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(ts, unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None).normalize(),
            "symbol": symbol,
            "open": np.array(payload["o"], dtype=float) * 1000.0,
            "high": np.array(payload["h"], dtype=float) * 1000.0,
            "low": np.array(payload["l"], dtype=float) * 1000.0,
            "close": np.array(payload["c"], dtype=float) * 1000.0,
            "volume": np.array(payload["v"], dtype=float),
        }
    )
    for col in ("open_raw", "high_raw", "low_raw", "close_raw"):
        df[col] = df[col.replace("_raw", "")]
    return df.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)


def repair_ssi_unadjusted_islands(df_sym: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Ingestion-time sanitation: clamp bad_ohlc & repair SSI 1..12-bar unadjusted islands."""
    d = df_sym.sort_values("date").copy().reset_index(drop=True)
    if "close_raw" not in d.columns or len(d) < 5:
        return d, 0
    for o_c, h_c, l_c, c_c in [("open", "high", "low", "close"), ("open_raw", "high_raw", "low_raw", "close_raw")]:
        if {o_c, h_c, l_c, c_c}.issubset(d.columns):
            mask_fin = d[[o_c, h_c, l_c, c_c]].notna().all(axis=1)
            d.loc[mask_fin, h_c] = np.maximum.reduce([d.loc[mask_fin, h_c], d.loc[mask_fin, o_c], d.loc[mask_fin, c_c]])
            d.loc[mask_fin, l_c] = np.minimum.reduce([d.loc[mask_fin, l_c], d.loc[mask_fin, o_c], d.loc[mask_fin, c_c]])

    c = d["close"].to_numpy(dtype=float)
    cr = d["close_raw"].to_numpy(dtype=float)
    ratio = np.where((c > 0) & (cr > 0), cr / c, 1.0)
    n = len(d)
    repaired = 0
    i = 1
    while i < n - 1:
        if abs(ratio[i] - 1.0) <= 0.0015 and ratio[i - 1] >= 1.025:
            j = i
            while j < n and abs(ratio[j] - 1.0) <= 0.0015 and (j - i) <= 12:
                j += 1
            if j < n and ratio[j] >= 1.025 and abs(ratio[i - 1] / ratio[j] - 1.0) <= 0.05:
                fix_r = ratio[j]
                for k in range(i, j):
                    for col, rcol in [("open", "open_raw"), ("high", "high_raw"), ("low", "low_raw"), ("close", "close_raw")]:
                        if pd.notna(d.at[k, rcol]) and float(d.at[k, rcol]) > 0:
                            d.at[k, col] = float(d.at[k, rcol]) / fix_r
                    repaired += 1
                i = j
                continue
        i += 1
    return d, repaired


def _fetch_ssi_or_dnse_range(
    sess: requests.Session,
    symbol: str,
    from_ddmmyyyy: str,
    end_ddmmyyyy: str,
) -> pd.DataFrame:
    """Fetch daily stock rows from SSI (with DNSE fallback) for a date range."""
    try:
        p1 = _get_json(
            sess,
            SSI_STOCK_HIST_URL,
            params={
                "symbol": symbol,
                "page": 1,
                "pageSize": 100,
                "fromDate": from_ddmmyyyy,
                "toDate": end_ddmmyyyy,
            },
        )
        all_rows = list(p1.get("data") or [])
        paging = p1.get("paging") or {}
        total = int(paging.get("total") or len(all_rows))
        page_size = int(paging.get("pageSize") or 40)
        total_pages = max(1, math.ceil(total / max(1, page_size)))

        for page in range(2, total_pages + 1):
            res = _get_json(
                sess,
                SSI_STOCK_HIST_URL,
                params={
                    "symbol": symbol,
                    "page": page,
                    "pageSize": 100,
                    "fromDate": from_ddmmyyyy,
                    "toDate": end_ddmmyyyy,
                },
            )
            rows = res.get("data") or []
            if not rows:
                break
            all_rows.extend(rows)

        return _parse_ssi_stock_rows(all_rows, symbol)
    except Exception as exc:
        log.warning("SSI stock-info failed for %s (%s); trying DNSE fallback", symbol, exc)
        try:
            start_ts = int(pd.Timestamp(datetime.strptime(from_ddmmyyyy, "%d/%m/%Y"), tz=ICT_TZ).timestamp()) - 86400
        except ValueError:
            start_ts = WARMUP_START_TS
        return _fetch_dnse_stock_fallback(sess, symbol, start_ts, int(time.time()) + 86400)


def fetch_symbol_daily_history(
    sess: requests.Session,
    symbol: str,
    end_ddmmyyyy: str,
    force: bool = False,
    existing_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Fetch or incrementally update full daily OHLCV + foreign + order flow for one symbol."""
    cache_path = RAW_STOCKS_DIR / f"{symbol}.parquet"
    existing = pd.DataFrame()
    from_ddmmyyyy = WARMUP_START_DDMMYYYY

    if not force:
        if cache_path.exists():
            existing = pd.read_parquet(cache_path)
        elif existing_df is not None and not existing_df.empty:
            existing = existing_df.copy()
        if not existing.empty:
            last_dt = pd.to_datetime(existing["date"]).max()
            # Re-fetch last 5 days to catch any corporate adjustment or intraday revision
            refresh_dt = max(pd.Timestamp(WARMUP_START_DATE), last_dt - timedelta(days=5))
            from_ddmmyyyy = refresh_dt.strftime("%d/%m/%Y")

    new_df = _fetch_ssi_or_dnse_range(sess, symbol, from_ddmmyyyy, end_ddmmyyyy)

    if not existing.empty and not new_df.empty and from_ddmmyyyy != WARMUP_START_DDMMYYYY:
        ov = pd.merge(
            existing[["date", "close"]].assign(date=pd.to_datetime(existing["date"])),
            new_df[["date", "close"]].assign(date=pd.to_datetime(new_df["date"])),
            on="date",
            suffixes=("_old", "_new"),
        )
        if not ov.empty:
            rel_diff = (ov["close_new"].astype(float) - ov["close_old"].astype(float)).abs() / np.maximum(
                1e-9, ov["close_old"].astype(float).abs()
            )
            if bool((rel_diff > 0.0015).any()):
                log.info("Adjustment drift >0.15%% detected for %s; re-fetching full history.", symbol)
                full_df = _fetch_ssi_or_dnse_range(sess, symbol, WARMUP_START_DDMMYYYY, end_ddmmyyyy)
                if not full_df.empty:
                    new_df = full_df
                    existing = pd.DataFrame()

    if not existing.empty and not new_df.empty:
        combined = (
            pd.concat([existing, new_df], ignore_index=True)
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .reset_index(drop=True)
        )
    elif not new_df.empty:
        combined = new_df
    else:
        combined = existing

    if not combined.empty:
        combined, _ = repair_ssi_unadjusted_islands(combined)
        combined.to_parquet(cache_path, index=False)
    return combined


def sync_vn100_daily_stocks(
    symbols: list[str],
    force: bool = False,
    max_workers: int = 8,
) -> pd.DataFrame:
    """Sync daily OHLCV, foreign flow, and order flow for all VN100 symbols."""
    end_ddmmyyyy = (datetime.now(ICT_TZ) + timedelta(days=1)).strftime("%d/%m/%Y")
    sess = make_session(SSI_HEADERS, pool_size=max_workers * 2)

    frames: list[pd.DataFrame] = []
    failed: list[str] = []
    seed_map: dict[str, pd.DataFrame] = {}
    daily_path = DATA_DIR / "daily_stocks.parquet"
    if not force and daily_path.exists():
        prev_all = pd.read_parquet(daily_path)
        if not prev_all.empty and "symbol" in prev_all.columns:
            seed_map = {str(s): g.reset_index(drop=True) for s, g in prev_all.groupby("symbol", sort=False)}

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        fut_map = {
            ex.submit(fetch_symbol_daily_history, sess, sym, end_ddmmyyyy, force, seed_map.get(sym)): sym
            for sym in symbols
        }
        for fut in tqdm(as_completed(fut_map), total=len(symbols), desc="Sync VN100 Daily"):
            sym = fut_map[fut]
            try:
                df_sym = fut.result()
                if not df_sym.empty:
                    frames.append(df_sym)
                elif sym in seed_map:
                    frames.append(seed_map[sym])
                    failed.append(sym)
                else:
                    failed.append(sym)
            except Exception as exc:
                log.error("Failed syncing %s: %s", sym, exc)
                if sym in seed_map:
                    frames.append(seed_map[sym])
                failed.append(sym)

    if failed:
        log.warning("Failed symbols during daily sync (%d): %s", len(failed), failed)

    panel = pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"]).reset_index(drop=True)
    panel.to_parquet(DATA_DIR / "daily_stocks.parquet", index=False)
    return panel


# ---------------------------------------------------------------------------
# 3. Market Indices (VNINDEX, VN100, VN30, HNXINDEX)
# ---------------------------------------------------------------------------

def sync_indices_daily(indices: list[str] | None = None) -> pd.DataFrame:
    """Fetch daily OHLCV for Vietnamese benchmark indices via DNSE."""
    indices = indices or VN100_INDICES
    sess = make_session(DEFAULT_HEADERS, pool_size=8)
    end_ts = int(time.time()) + 86400
    frames = []
    for idx in indices:
        try:
            payload = _get_json(
                sess,
                DNSE_INDEX_OHLC_URL,
                params={"from": WARMUP_START_TS, "to": end_ts, "symbol": idx, "resolution": "1D"},
            )
            ts = payload.get("t", [])
            if not ts:
                continue
            df = pd.DataFrame(
                {
                    "date": pd.to_datetime(ts, unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None).normalize(),
                    "symbol": idx,
                    "open": np.array(payload["o"], dtype=float),
                    "high": np.array(payload["h"], dtype=float),
                    "low": np.array(payload["l"], dtype=float),
                    "close": np.array(payload["c"], dtype=float),
                    "volume": np.array(payload["v"], dtype=float),
                }
            )
            frames.append(df.drop_duplicates(subset=["date"]).sort_values("date"))
        except Exception as exc:
            log.warning("Failed fetching index %s: %s", idx, exc)

    out = pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"]).reset_index(drop=True)
    out.to_parquet(DATA_DIR / "daily_indices.parquet", index=False)
    return out


# ---------------------------------------------------------------------------
# 4. Point-in-Time Fundamentals (SSI Finance Indicator + VCI PublicDate + CafeF)
# ---------------------------------------------------------------------------

def _statutory_available_date(year: int, quarter: int) -> pd.Timestamp:
    if quarter == 1:
        return pd.Timestamp(year=year, month=5, day=1)
    if quarter == 2:
        return pd.Timestamp(year=year, month=8, day=1)
    if quarter == 3:
        return pd.Timestamp(year=year, month=11, day=1)
    return pd.Timestamp(year=year + 1, month=3, day=31)


def _quarter_end_date(year: int, quarter: int) -> pd.Timestamp:
    month = quarter * 3
    return (pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(1)).normalize()


def _extract_vci_rev(q: dict[str, Any]) -> float:
    """Extract quarterly revenue/operating income across sectors (corp/sec/bank/ins)."""
    for key in ("isa3", "isb38", "isi64", "isa1"):
        val = _to_float(q.get(key))
        if np.isfinite(val) and abs(val) > 1e-3:
            return val
    return float("nan")


def _extract_vci_parent_profit(q: dict[str, Any]) -> tuple[float, float]:
    """Return (consolidated_profit, parent_net_profit) from VCI income statement row."""
    p_tot = _to_float(q.get("isa20"))
    p_par = _to_float(q.get("isa22"))
    if np.isfinite(p_par) and (abs(p_par) > 1e-3 or not np.isfinite(p_tot) or abs(p_tot) < 1e-3):
        return p_tot, p_par
    return p_tot, p_tot


def _fetch_one_symbol_fundamentals(
    ssi_sess: requests.Session,
    vci_sess: requests.Session,
    cafef_sess: requests.Session,
    symbol: str,
) -> pd.DataFrame:
    ssi_rows = []
    try:
        res = _get_json(ssi_sess, SSI_FIN_IND_URL, params={"symbol": symbol, "page": 1, "pageSize": 100})
        ssi_rows = res.get("data") or []
    except Exception as exc:
        log.warning("SSI fundamentals failed for %s: %s", symbol, exc)

    # VCI balance sheet provides exact publicDate, total assets, and parent equity (bsa78 - bsa210)
    pub_dates: dict[tuple[int, int], pd.Timestamp] = {}
    vci_bs_map: dict[tuple[int, int], dict[str, float]] = {}
    try:
        vci_bs = _get_json(vci_sess, VCI_FIN_STMT_URL.format(symbol=symbol), params={"section": "BALANCE_SHEET"})
        for q in (vci_bs.get("data") or {}).get("quarters") or []:
            yr = q.get("yearReport")
            qr = q.get("lengthReport")
            if not yr or qr not in (1, 2, 3, 4):
                continue
            key = (int(yr), int(qr))
            pd_str = q.get("publicDate")
            if pd_str:
                dt = pd.to_datetime(pd_str, errors="coerce")
                if pd.notna(dt):
                    pub_dates[key] = dt.tz_localize(None).normalize() if dt.tzinfo else dt.normalize()
            tot_eq = _to_float(q.get("bsa78"))
            min_eq = _to_float(q.get("bsa210"))
            par_eq = (tot_eq - (min_eq if np.isfinite(min_eq) else 0.0)) if (np.isfinite(tot_eq) and abs(tot_eq) > 1e-3) else float("nan")
            vci_bs_map[key] = {
                "asset": _to_float(q.get("bsa53")),
                "parent_eq": par_eq,
            }
    except Exception:
        pass

    # VCI income statement provides parent net profit (isa22) and fills missing SSI quarters
    vci_inc_map: dict[tuple[int, int], dict[str, float]] = {}
    try:
        vci_inc = _get_json(vci_sess, VCI_FIN_STMT_URL.format(symbol=symbol), params={"section": "INCOME_STATEMENT"})
        for q in (vci_inc.get("data") or {}).get("quarters") or []:
            yr = q.get("yearReport")
            qr = q.get("lengthReport")
            if not yr or qr not in (1, 2, 3, 4) or int(yr) < 2019:
                continue
            key = (int(yr), int(qr))
            p_tot, p_par = _extract_vci_parent_profit(q)
            vci_inc_map[key] = {
                "revenue": _extract_vci_rev(q),
                "profit": p_tot,
                "parent_profit": p_par,
            }
    except Exception:
        pass

    # CafeF annual fallback (gives annual EPS, BV, ROE, ROA in 1,000 VND for EPS/BV)
    cafef_annual: dict[int, dict[str, float]] = {}
    try:
        cf_rows = _get_json(cafef_sess, CAFEF_FI_URL, params={"symbol": symbol})
        if isinstance(cf_rows, list):
            for r in cf_rows:
                yr = r.get("Year")
                if yr:
                    cafef_annual[int(yr)] = {
                        "eps_cf": _to_float(r.get("EPS")) * 1000.0,
                        "bv_cf": _to_float(r.get("BV")) * 1000.0,
                        "roe_cf": _to_float(r.get("ROE")) / 100.0,
                        "roa_cf": _to_float(r.get("ROA")) / 100.0,
                    }
    except Exception:
        pass

    if not ssi_rows and not vci_inc_map:
        return pd.DataFrame()

    num_cols = [
        "revenue", "profit", "netProfit", "eps", "dilutedEPS", "pe", "pb",
        "roe", "roa", "roic", "grossProfitMargin", "netProfitMargin",
        "debtEquity", "debtAsset", "quickRatio", "currentRatio",
        "sharesOutstanding", "bv", "beta", "dividendYield", "npl",
        "financialLeverage", "asset", "marketCap",
    ]
    if ssi_rows:
        raw_df = pd.DataFrame(ssi_rows)
        for c in num_cols:
            if c in raw_df.columns:
                raw_df[c] = raw_df[c].apply(_to_float)
            else:
                raw_df[c] = np.nan
        raw_df["yearReport"] = raw_df["yearReport"].astype(int)
        raw_df["lengthReport"] = raw_df["lengthReport"].astype(int)
        annual_map = (
            raw_df[raw_df["lengthReport"] == 5]
            .drop_duplicates(subset=["yearReport"])
            .set_index("yearReport")
            .to_dict("index")
        )
        q_df = (
            raw_df[raw_df["lengthReport"].isin([1, 2, 3, 4])]
            .drop_duplicates(subset=["yearReport", "lengthReport"])
            .sort_values(["yearReport", "lengthReport"])
            .reset_index(drop=True)
        )
    else:
        annual_map = {}
        q_df = pd.DataFrame(columns=["yearReport", "lengthReport", *num_cols])

    # Add quarters present in VCI income statement that SSI completely omitted
    existing_keys = set(zip(q_df["yearReport"].astype(int), q_df["lengthReport"].astype(int))) if not q_df.empty else set()
    extra_rows: list[dict[str, Any]] = []
    for (yr, qr), vdata in vci_inc_map.items():
        if (yr, qr) not in existing_keys and (np.isfinite(vdata.get("parent_profit", np.nan)) or np.isfinite(vdata.get("revenue", np.nan))):
            row_dict: dict[str, Any] = {"yearReport": yr, "lengthReport": qr}
            for c in num_cols:
                row_dict[c] = np.nan
            extra_rows.append(row_dict)
    if extra_rows:
        q_df = pd.concat([q_df, pd.DataFrame(extra_rows)], ignore_index=True)

    if q_df.empty:
        return pd.DataFrame()

    q_df = q_df.sort_values(["yearReport", "lengthReport"]).reset_index(drop=True)

    backfill_cols = ["sharesOutstanding", "bv", "eps", "pe", "pb", "roe", "roa", "debtEquity", "debtAsset", "npl", "asset", "marketCap"]
    for idx, row in q_df.iterrows():
        yr = int(row["yearReport"])
        qr = int(row["lengthReport"])
        if qr == 4 and yr in annual_map:
            ann = annual_map[yr]
            for c in backfill_cols:
                if pd.isna(row[c]) and pd.notna(ann.get(c)):
                    q_df.at[idx, c] = ann[c]
        if yr in cafef_annual:
            cf = cafef_annual[yr]
            if qr == 4 and pd.isna(q_df.at[idx, "eps"]) and pd.notna(cf.get("eps_cf")):
                q_df.at[idx, "eps"] = cf["eps_cf"]
            if qr == 4 and pd.isna(q_df.at[idx, "bv"]) and pd.notna(cf.get("bv_cf")):
                q_df.at[idx, "bv"] = cf["bv_cf"]
            if qr == 4 and pd.isna(q_df.at[idx, "roe"]) and pd.notna(cf.get("roe_cf")):
                q_df.at[idx, "roe"] = cf["roe_cf"]
            if qr == 4 and pd.isna(q_df.at[idx, "roa"]) and pd.notna(cf.get("roa_cf")):
                q_df.at[idx, "roa"] = cf["roa_cf"]

    # Enrich quarterly revenue, parent net profit, assets, and parent equity from VCI
    vci_rev_s = pd.Series(
        [vci_inc_map.get((int(y), int(q)), {}).get("revenue", np.nan) for y, q in zip(q_df["yearReport"], q_df["lengthReport"])],
        index=q_df.index,
        dtype=float,
    )
    vci_prof_s = pd.Series(
        [vci_inc_map.get((int(y), int(q)), {}).get("profit", np.nan) for y, q in zip(q_df["yearReport"], q_df["lengthReport"])],
        index=q_df.index,
        dtype=float,
    )
    vci_par_prof_s = pd.Series(
        [vci_inc_map.get((int(y), int(q)), {}).get("parent_profit", np.nan) for y, q in zip(q_df["yearReport"], q_df["lengthReport"])],
        index=q_df.index,
        dtype=float,
    )
    vci_asset_s = pd.Series(
        [vci_bs_map.get((int(y), int(q)), {}).get("asset", np.nan) for y, q in zip(q_df["yearReport"], q_df["lengthReport"])],
        index=q_df.index,
        dtype=float,
    )
    vci_par_eq_s = pd.Series(
        [vci_bs_map.get((int(y), int(q)), {}).get("parent_eq", np.nan) for y, q in zip(q_df["yearReport"], q_df["lengthReport"])],
        index=q_df.index,
        dtype=float,
    )

    q_df["q_revenue"] = q_df["revenue"].combine_first(vci_rev_s)
    # Parent Net Profit (isa22) matches SSI EPS basis and excludes minority interest
    q_df["q_profit"] = (
        vci_par_prof_s
        .combine_first(q_df["netProfit"])
        .combine_first(q_df["profit"])
        .combine_first(vci_prof_s)
    )
    q_df["asset"] = q_df["asset"].combine_first(vci_asset_s)

    # Ensure sharesOutstanding & asset continuity across quarters
    q_df["sharesOutstanding"] = q_df["sharesOutstanding"].ffill().bfill()
    q_df["asset"] = q_df["asset"].ffill()

    # Estimate Parent Equity strictly from balance sheet / BVPS (excluding minority interest)
    equity_bv = q_df["bv"] * q_df["sharesOutstanding"]
    equity_da = np.where(
        (q_df["debtAsset"] > 0) & (q_df["debtAsset"] < 0.99),
        q_df["asset"] * (1.0 - q_df["debtAsset"]),
        np.nan,
    )
    equity_de = np.where(
        q_df["debtEquity"] > 0,
        q_df["asset"] / (1.0 + q_df["debtEquity"]),
        np.nan,
    )
    q_df["equity_est"] = (
        vci_par_eq_s
        .combine_first(equity_bv)
        .combine_first(pd.Series(equity_da, index=q_df.index))
        .combine_first(pd.Series(equity_de, index=q_df.index))
    )

    # Compute TTM & YoY on a continuous quarterly calendar so missing quarters never shift lags
    q_df["_q_idx"] = q_df["yearReport"].astype(int) * 4 + (q_df["lengthReport"].astype(int) - 1)
    full_idx = pd.RangeIndex(int(q_df["_q_idx"].min()), int(q_df["_q_idx"].max()) + 1)
    q_grid = q_df.set_index("_q_idx").reindex(full_idx)

    q_grid["ttm_revenue"] = q_grid["q_revenue"].rolling(4, min_periods=4).sum()
    q_grid["ttm_profit"] = q_grid["q_profit"].rolling(4, min_periods=4).sum()

    rev_lag4 = q_grid["q_revenue"].shift(4)
    prof_lag4 = q_grid["q_profit"].shift(4)
    prof_lag1 = q_grid["q_profit"].shift(1)

    q_grid["rev_yoy_pct"] = np.where(rev_lag4.abs() > 1e6, (q_grid["q_revenue"] - rev_lag4) / rev_lag4.abs() * 100.0, np.nan)
    q_grid["rev_yoy_pct"] = q_grid["rev_yoy_pct"].clip(-200, 500)
    q_grid["profit_yoy_pct"] = np.where(prof_lag4.abs() > 1e6, (q_grid["q_profit"] - prof_lag4) / prof_lag4.abs() * 100.0, np.nan)
    q_grid["profit_yoy_pct"] = q_grid["profit_yoy_pct"].clip(-200, 500)
    q_grid["profit_qoq_pct"] = np.where(prof_lag1.abs() > 1e6, (q_grid["q_profit"] - prof_lag1) / prof_lag1.abs() * 100.0, np.nan)
    q_grid["profit_qoq_pct"] = q_grid["profit_qoq_pct"].clip(-200, 500)
    q_grid["profit_accel_pct"] = q_grid["profit_yoy_pct"] - q_grid["profit_yoy_pct"].shift(1)

    q_df = q_grid.loc[q_df["_q_idx"].values].reset_index(drop=True)

    # Fill missing ROE / ROA / Net Margin using TTM parent profit and parent equity/assets
    roe_calc = np.where(q_df["equity_est"] > 1e6, q_df["ttm_profit"] / q_df["equity_est"], np.nan)
    roa_calc = np.where(q_df["asset"] > 1e6, q_df["ttm_profit"] / q_df["asset"], np.nan)
    net_m_calc = np.where(q_df["q_revenue"] > 1e6, q_df["q_profit"] / q_df["q_revenue"], np.nan)
    q_df["roe_pct"] = (q_df["roe"].combine_first(pd.Series(roe_calc, index=q_df.index)) * 100.0).clip(-100, 150)
    q_df["roa_pct"] = (q_df["roa"].combine_first(pd.Series(roa_calc, index=q_df.index)) * 100.0).clip(-50, 80)
    q_df["gross_margin_pct"] = (q_df["grossProfitMargin"] * 100.0).clip(-50, 100)
    q_df["net_margin_pct"] = (q_df["netProfitMargin"].combine_first(pd.Series(net_m_calc, index=q_df.index)) * 100.0).clip(-100, 100)
    q_df["debt_equity"] = q_df["debtEquity"].clip(0, 30)
    q_df["debt_asset_pct"] = (q_df["debtAsset"] * 100.0).clip(0, 100)
    q_df["current_ratio"] = q_df["currentRatio"].clip(0, 20)
    q_df["npl_pct"] = (q_df["npl"] * 100.0).clip(0, 50)

    # Strict Point-in-Time available_date
    avail_dates = []
    q_ends = []
    for _, row in q_df.iterrows():
        yr, qr = int(row["yearReport"]), int(row["lengthReport"])
        q_end = _quarter_end_date(yr, qr)
        q_ends.append(q_end)
        pub_dt = pub_dates.get((yr, qr))
        if pub_dt is not None and (q_end + timedelta(days=5)) <= pub_dt <= (q_end + timedelta(days=125)):
            avail_dates.append(pub_dt)
        else:
            avail_dates.append(_statutory_available_date(yr, qr))

    q_df["quarter_end"] = q_ends
    q_df["available_date"] = avail_dates
    q_df["symbol"] = symbol

    keep_cols = [
        "symbol", "yearReport", "lengthReport", "quarter_end", "available_date",
        "q_revenue", "q_profit", "ttm_revenue", "ttm_profit",
        "rev_yoy_pct", "profit_yoy_pct", "profit_qoq_pct", "profit_accel_pct",
        "roe_pct", "roa_pct", "gross_margin_pct", "net_margin_pct",
        "debt_equity", "debt_asset_pct", "current_ratio", "npl_pct",
        "sharesOutstanding", "equity_est", "bv", "pe", "pb", "eps", "dividendYield",
    ]
    return q_df[keep_cols].sort_values("available_date").reset_index(drop=True)


def sync_fundamentals(symbols: list[str], max_workers: int = 10) -> pd.DataFrame:
    """Fetch quarterly & point-in-time fundamental indicators for all VN100 symbols."""
    ssi_sess = make_session(SSI_HEADERS, pool_size=max_workers * 2)
    vci_sess = make_session(VCI_HEADERS, pool_size=max_workers * 2)
    cafef_sess = make_session(DEFAULT_HEADERS, pool_size=max_workers * 2)

    frames: list[pd.DataFrame] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_fetch_one_symbol_fundamentals, ssi_sess, vci_sess, cafef_sess, sym): sym for sym in symbols}
        for fut in tqdm(as_completed(futs), total=len(symbols), desc="Sync Fundamentals"):
            sym = futs[fut]
            try:
                df = fut.result()
                if not df.empty:
                    frames.append(df)
            except Exception as exc:
                log.warning("Fundamental sync error for %s: %s", sym, exc)

    out = pd.concat(frames, ignore_index=True).sort_values(["symbol", "available_date"]).reset_index(drop=True)
    out.to_parquet(DATA_DIR / "fundamentals.parquet", index=False)
    return out


# ---------------------------------------------------------------------------
# 5. Macro Daily (Yahoo FX/Rates/Commodities + SBV + WorldBank) & Corporate Events
# ---------------------------------------------------------------------------

def _fetch_yahoo_series(sess: requests.Session, yf_symbol: str, col_name: str, start_ts: int, end_ts: int) -> pd.DataFrame:
    payload = _get_json(
        sess,
        YAHOO_CHART_URL.format(symbol=yf_symbol),
        params={"period1": start_ts, "period2": end_ts, "interval": "1d"},
    )
    res = (payload.get("chart") or {}).get("result") or []
    if not res:
        return pd.DataFrame()
    ts = res[0].get("timestamp") or []
    closes = ((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(ts, unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None).normalize(),
            col_name: pd.Series(closes, dtype=float),
        }
    )
    return df.dropna().drop_duplicates(subset=["date"]).sort_values("date")


def fetch_worldbank_vn_macro(sess: requests.Session) -> pd.DataFrame:
    """Fetch Vietnam annual GDP growth, CPI, lending rate, M2 broad money growth from WorldBank."""
    try:
        payload = _get_json(
            sess,
            WORLDBANK_VN_MACRO_URL,
            params={"source": 2, "format": "json", "date": "2018:2026", "per_page": 200},
        )
        rows = payload[1] if isinstance(payload, list) and len(payload) > 1 and payload[1] else []
        ind_map = {
            "NY.GDP.MKTP.KD.ZG": "vn_gdp_growth",
            "FP.CPI.TOTL.ZG": "vn_cpi_yoy",
            "FR.INR.LEND": "vn_lending_rate",
            "FM.LBL.BMNY.ZG": "vn_m2_growth",
        }
        records: dict[int, dict[str, Any]] = {}
        for r in rows:
            ind_id = (r.get("indicator") or {}).get("id")
            yr = r.get("date")
            val = r.get("value")
            if ind_id in ind_map and yr and val is not None:
                y = int(yr)
                records.setdefault(y, {"year": y, "available_date": pd.Timestamp(year=y + 1, month=1, day=31)})
                records[y][ind_map[ind_id]] = float(val)
        if not records:
            return pd.DataFrame()
        return pd.DataFrame(sorted(records.values(), key=lambda x: x["year"])).sort_values("available_date")
    except Exception as exc:
        log.warning("WorldBank macro fetch failed: %s", exc)
        return pd.DataFrame()


def sync_macro_daily() -> pd.DataFrame:
    """Build continuous daily macro dataframe (USD/VND, DXY, US10Y, S&P500, VIX, Brent, Gold, SBV, WB)."""
    sess = make_session(DEFAULT_HEADERS, pool_size=8)
    end_ts = int(time.time()) + 86400

    dates = pd.date_range(start=WARMUP_START_DATE, end=datetime.now(ICT_TZ).date(), freq="B")
    macro = pd.DataFrame({"date": dates})

    for yf_sym, col in YAHOO_MACRO_SYMBOLS.items():
        try:
            s_df = _fetch_yahoo_series(sess, yf_sym, col, WARMUP_START_TS, end_ts)
            if not s_df.empty:
                macro = pd.merge(macro, s_df, on="date", how="left")
        except Exception as exc:
            log.warning("Yahoo macro %s failed: %s", yf_sym, exc)
            macro[col] = np.nan

    macro = macro.sort_values("date").ffill().bfill()

    # SBV Refinancing rate step schedule (zero look-ahead)
    sbv_df = pd.DataFrame(
        [{"available_date": pd.Timestamp(d), "sbv_rate": r} for d, r in SBV_REFINANCING_RATES]
    ).sort_values("available_date")
    macro = pd.merge_asof(macro, sbv_df, left_on="date", right_on="available_date", direction="backward").drop(
        columns=["available_date"]
    )
    macro["sbv_rate_chg_90d"] = macro["sbv_rate"] - macro["sbv_rate"].shift(63)

    # WorldBank lagged annual macro (available_date = YYYY+1-01-31)
    wb_df = fetch_worldbank_vn_macro(sess)
    if not wb_df.empty:
        macro = pd.merge_asof(
            macro,
            wb_df.drop(columns=["year"]),
            left_on="date",
            right_on="available_date",
            direction="backward",
        ).drop(columns=["available_date"])
        for c in ("vn_gdp_growth", "vn_cpi_yoy", "vn_lending_rate", "vn_m2_growth"):
            if c in macro.columns:
                macro[c] = macro[c].ffill().bfill()

    # Derived daily macro changes
    macro["usdvnd_chg_20d_pct"] = (macro["usdvnd"] / macro["usdvnd"].shift(20) - 1.0) * 100.0
    macro["usdvnd_chg_60d_pct"] = (macro["usdvnd"] / macro["usdvnd"].shift(60) - 1.0) * 100.0
    macro["dxy_chg_20d_pct"] = (macro["dxy"] / macro["dxy"].shift(20) - 1.0) * 100.0
    macro["us10y_chg_20d_bps"] = (macro["us10y"] - macro["us10y"].shift(20)) * 100.0
    macro["sp500_ret_20d_pct"] = (macro["sp500"] / macro["sp500"].shift(20) - 1.0) * 100.0
    macro["brent_chg_20d_pct"] = (macro["brent"] / macro["brent"].shift(20) - 1.0) * 100.0
    macro["gold_chg_20d_pct"] = (macro["gold"] / macro["gold"].shift(20) - 1.0) * 100.0

    macro.to_parquet(DATA_DIR / "macro_daily.parquet", index=False)
    return macro


_DATE_RE = re.compile(r"(\d{2}/\d{2}/\d{4})")
_TIME_RE = re.compile(r"(\d{2}:\d{2})")


def _tag_event(text: str) -> dict[str, bool]:
    low = text.lower()
    is_div = any(k in low for k in ("cổ tức", "tạm ứng", "thưởng cổ phiếu", "đkcc", "gdkhq", "chia cổ", "trả cổ tức"))
    has_sell = any(k in low for k in ("đăng ký bán", "đã bán", "bán giải chấp", "thoái vốn", "bán ra", "giao dịch bán"))
    has_buy = (
        any(k in low for k in ("đăng ký mua", "đã mua", "mua vào", "mua cổ phiếu quỹ", "báo cáo kết quả giao dịch", "thông báo giao dịch"))
        and ("mua" in low)
        and not has_sell
    )
    is_pos = any(k in low for k in ("lãi kỷ lục", "vượt kế hoạch", "tăng trưởng", "trúng thầu", "nâng hạng", "mua lại", "khởi công"))
    is_neg = any(k in low for k in ("bán giải chấp", "thua lỗ", "bị phạt", "cảnh báo", "kiểm soát", "hủy niêm yết", "đình chỉ", "truy thu"))
    return {
        "is_dividend": is_div,
        "is_insider_buy": has_buy,
        "is_insider_sell": has_sell,
        "is_positive_news": is_pos,
        "is_negative_news": is_neg,
    }


def _fetch_symbol_events(sess: requests.Session, symbol: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    # Type=2 configIDs: 5=Insider/Major Shareholder, 2=Dividends/Rights, 3=FS/AGM; Type=1 configID=0: Full historical news archive
    targets: list[tuple[int, int, int]] = [(2, 5, 5), (2, 2, 3), (2, 3, 2), (1, 0, 45)]
    for ev_type, cfg_id, max_pages in targets:
        for page in range(1, max_pages + 1):
            try:
                raw_html = _get_text(
                    sess,
                    CAFEF_EVENTS_URL,
                    params={
                        "symbol": symbol,
                        "floorID": 0,
                        "configID": cfg_id,
                        "PageIndex": page,
                        "PageSize": 50,
                        "Type": ev_type,
                    },
                    timeout=10,
                )
                if not raw_html or "<li" not in raw_html:
                    break
                doc = lxml_html.fromstring(raw_html)
                lis = doc.xpath("//li")
                if not lis:
                    break
                page_dates: list[pd.Timestamp] = []
                for li in lis:
                    txt = " ".join(li.xpath(".//text()")).strip()
                    txt = re.sub(r"\s+", " ", txt)
                    m = _DATE_RE.search(txt)
                    if not m:
                        continue
                    dt = pd.to_datetime(m.group(1), format="%d/%m/%Y", errors="coerce")
                    if pd.isna(dt):
                        continue
                    page_dates.append(dt)
                    if dt < pd.Timestamp("2019-10-01"):
                        continue
                    title = txt.replace(m.group(1), "").strip(" -:\t")
                    tm = _TIME_RE.match(title)
                    if tm:
                        hh, mm = map(int, tm.group(1).split(":"))
                        pub_dt = dt + timedelta(hours=hh, minutes=mm)
                        title = title[len(tm.group(1)):].strip(" -:\t")
                    else:
                        pub_dt = dt
                    key = (dt.strftime("%Y-%m-%d"), title[:80])
                    if key in seen:
                        continue
                    seen.add(key)
                    tags = _tag_event(title)
                    rows.append({"date": dt, "pub_dt": pub_dt, "symbol": symbol, "event_type": cfg_id, "title": title[:220], **tags})
                if page_dates and min(page_dates) < pd.Timestamp("2020-01-01"):
                    break
            except Exception:
                break
    return rows


def sync_corporate_events(symbols: list[str], max_workers: int = 4) -> pd.DataFrame:
    """Fetch corporate actions, insider transactions, and full news archive from CafeF."""
    from vn100.news_fetcher import align_news_to_trade_date, score_headline_lexicon, tag_financial_news

    sess = make_session(DEFAULT_HEADERS, pool_size=max_workers * 2)
    all_rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for res in tqdm(ex.map(lambda s: _fetch_symbol_events(sess, s), symbols), total=len(symbols), desc="Sync Events/News"):
            all_rows.extend(res)

    df = pd.DataFrame(all_rows)
    if df.empty:
        df = pd.DataFrame(
            columns=[
                "date", "pub_dt", "trade_date", "symbol", "event_type", "title",
                "is_dividend", "is_insider_buy", "is_insider_sell",
                "is_positive_news", "is_negative_news",
                "sentiment", "sent_score",
            ]
        )
    else:
        df["date"] = pd.to_datetime(df["date"])
        df["pub_dt"] = pd.to_datetime(df["pub_dt"]) if "pub_dt" in df.columns else df["date"]
        df["trade_date"] = align_news_to_trade_date(df["pub_dt"])
        titles = df["title"].fillna("").astype(str).tolist()
        tag_df = pd.DataFrame([tag_financial_news(t) for t in titles], index=df.index)
        for c in tag_df.columns:
            df[c] = tag_df[c].astype(np.int8)
        scored = [score_headline_lexicon(t) for t in titles]
        df["sentiment"] = [x[0] for x in scored]
        df["sent_score"] = np.array([x[1] for x in scored], dtype=np.float32)
        df["is_positive_news"] = (df["sent_score"] >= 6.0) | df["is_positive_news"].astype(bool)
        df["is_negative_news"] = (df["sent_score"] <= 4.0) | df["is_negative_news"].astype(bool)
        df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    df.to_parquet(DATA_DIR / "corporate_events.parquet", index=False, compression="zstd")
    return df


def sync_all_data(force: bool = False, daily_only: bool = False) -> dict[str, pd.DataFrame]:
    """Run VN100 historical & incremental sync (daily_only skips fundamentals/events scraping)."""
    universe = fetch_vn100_universe(force=force)
    symbols = universe["symbol"].tolist()
    stocks = sync_vn100_daily_stocks(symbols, force=force)
    indices = sync_indices_daily()
    macro = sync_macro_daily()
    if daily_only:
        return {"universe": universe, "stocks": stocks, "indices": indices, "macro": macro}
    fundamentals = sync_fundamentals(symbols)
    events = sync_corporate_events(symbols)
    return {
        "universe": universe,
        "stocks": stocks,
        "indices": indices,
        "fundamentals": fundamentals,
        "macro": macro,
        "events": events,
    }
