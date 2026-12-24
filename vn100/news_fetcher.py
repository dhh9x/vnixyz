"""Multi-source Vietnamese financial news ingestion, causal timestamp alignment & sentiment tagging.

Sources:
- Historical & incremental per-symbol news (2023-2026): Vietcap AI News aggregator
  (CafeF, Vietstock, FireAnt, Người quan sát, VietnamFinance, Markettimes, Nhà đầu tư, Vnbusiness, ...).
- Real-time market/macro RSS feeds (7 sites): CafeF, Vietstock, VnEconomy,
  TinNhanhChungKhoan (ĐTCK), VnExpress Kinh doanh, Tuổi Trẻ Kinh doanh, Thanh Niên Kinh tế.
"""

from __future__ import annotations

import html
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import numpy as np
import pandas as pd
import requests
from lxml import etree
from tqdm import tqdm

from vn100.config import (
    DATA_DIR,
    DEFAULT_HEADERS,
    DTCK_SEARCH_URL,
    FINANCIAL_NEWS_RSS_FEEDS,
    ICT_TZ,
    LIVE_RSS_NEWS_PATH,
    MARKET_NEWS_PATH,
    VCI_AI_NEWS_URL,
    VIETNAMBIZ_STOCK_NEWS_URL,
    VIETNAMBIZ_STOCK_PAGE_URL,
    VNDIRECT_NEWS_URL,
    VNEXPRESS_SEARCH_URL,
)
from vn100.data_fetcher import make_session

log = logging.getLogger(__name__)

_VCI_NEWS_HEADERS = {
    **DEFAULT_HEADERS,
    "Origin": "https://iq.vietcap.com.vn",
    "Referer": "https://iq.vietcap.com.vn/",
}

_TAG_PATTERNS: dict[str, tuple[str, ...]] = {
    "is_dilution_risk": (
        "phát hành riêng lẻ",
        "chào bán riêng lẻ",
        "chào bán thêm",
        "phát hành thêm",
        "phát hành gần",
        "phát hành hơn",
        "trái phiếu chuyển đổi",
        "pha loãng",
        "chào bán cổ phiếu",
        "chào bán quyền mua",
        "bán cổ phiếu quỹ",
    ),
    "is_forced_sell": (
        "bán giải chấp",
        "giải chấp",
        "call margin",
    ),
    "is_legal_risk": (
        "bị phạt",
        "xử phạt",
        "khởi tố",
        "tạm giam",
        "đình chỉ giao dịch",
        "diện cảnh báo",
        "diện kiểm soát",
        "hủy niêm yết cổ phiếu",
        "hủy niêm yết bắt buộc",
        "truy thu",
        "sai phạm",
        "ý kiến ngoại trừ",
        "đổi công ty kiểm toán",
        "gặp biến",
        "thua lỗ",
        "lỗ kỷ lục",
        "báo lỗ",
        "lỗ ròng",
        "tạm lỗ",
        "nợ xấu",
        "vi phạm công bố",
        "vi phạm quy định",
    ),
    "is_mgmt_change": (
        "từ nhiệm",
        "miễn nhiệm",
    ),
    "is_earnings_pos": (
        "lãi kỷ lục",
        "lãi đậm",
        "lãi tăng",
        "lãi trước thuế tăng",
        "lãi sau thuế tăng",
        "lợi nhuận tăng",
        "tăng trưởng mạnh",
        "vượt kế hoạch",
        "doanh thu kỷ lục",
        "lợi nhuận kỷ lục",
        "lãi nghìn tỷ",
        "báo lãi",
        "xóa sạch lỗ lũy kế",
        "xóa hết lỗ lũy kế",
    ),
    "is_earnings_neg": (
        "lãi giảm",
        "lợi nhuận giảm",
        "sụt giảm",
        "bốc hơi",
        "đi lùi",
        "hụt hơi",
        "không đạt kế hoạch",
        "lỗ hơn",
        "lỗ hàng trăm",
        "lỗ nghìn tỷ",
        "doanh thu giảm",
        "lnst giảm",
        "âm vốn chủ",
    ),
    "is_dividend": (
        "cổ tức",
        "tạm ứng cổ tức",
        "thưởng cổ phiếu",
        "gdkhq",
        "đkcc",
        "chia cổ tức",
        "trả cổ tức",
    ),
    "is_catalyst": (
        "trúng thầu",
        "khởi công",
        "hợp tác chiến lược",
        "nâng hạng",
        "mua lại cổ phiếu",
        "mua cổ phiếu quỹ",
        "dự án tỷ usd",
        "mở rộng nhà máy",
    ),
    "is_macro_stress": (
        "bán ròng",
        "rút ròng",
        "xả hàng",
        "tỷ giá tăng",
        "áp lực tỷ giá",
        "tăng lãi suất",
        "lãi suất huy động",
        "lạm phát",
        "thuế quan",
        "chiến tranh thương mại",
        "lao dốc",
        "bán tháo",
        "thủng mốc",
        "đỏ lửa",
        "thận trọng",
        "diều hâu",
        "căng thẳng địa chính trị",
        "khối ngoại bán",
        "suy thoái",
    ),
    "is_macro_tailwind": (
        "mua ròng",
        "hạ lãi suất",
        "giảm lãi suất",
        "nới lỏng tiền tệ",
        "nâng hạng",
        "ftse",
        "krx",
        "giải ngân đầu tư công",
        "tăng trưởng tín dụng",
        "bùng nổ",
        "hồi phục mạnh",
        "tạo đáy",
        "fed giảm lãi suất",
        "fed hạ lãi suất",
        "dòng tiền trở lại",
        "khối ngoại mua",
        "vượt mốc",
    ),
}

_WARRANT_NOISE_RE = re.compile(r"chứng quyền|\bC[A-Z]{3}\d{4}\b", re.IGNORECASE)

_SENT_MAP = {"Positive": 1, "Neutral": 0, "Negative": -1}
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_UPPER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{2}(?![A-Za-z0-9])")
_FALSE_POS_NOISE_RE = re.compile(
    r"(?:TP\.?\s*HCM|TPHCM|Sài Gòn\s*-?\s*HCM|USD/VND|VND/USD|EUR/VND|JPY/VND|"
    r"(?:đồng|tỷ|triệu|nghìn|ngàn|\d[\d.,]*)\s*VND\b|\bVND\s*/\s*(?:cp|cổ phiếu|USD|EUR|kg|lít))",
    re.IGNORECASE,
)


def _extract_vn100_tickers(text: str, vn100_set: set[str]) -> list[str]:
    """Extract genuine VN100 ticker mentions while stripping TP.HCM & VND currency noise."""
    cleaned = _FALSE_POS_NOISE_RE.sub(" ", text or "")
    hits = {tok for tok in _UPPER_TOKEN_RE.findall(cleaned) if tok in vn100_set}
    # Require explicit stock/company context for ultra-ambiguous currency/city acronyms
    for ambig, ctx_pat in (
        ("HCM", r"\b(cổ phiếu|cp|chứng khoán|hsc|ctck)\s+HCM\b|\bHCM\s*[:(]"),
        ("VND", r"\b(cổ phiếu|cp|chứng khoán|vndirect|ctck)\s+VND\b|\bVND\s*[:(]"),
    ):
        if ambig in hits and not re.search(ctx_pat, cleaned, flags=re.IGNORECASE):
            hits.discard(ambig)
    return sorted(hits)


def _clean_text(raw: Any) -> str:
    if not raw:
        return ""
    txt = html.unescape(str(raw))
    txt = _HTML_TAG_RE.sub(" ", txt)
    return re.sub(r"\s+", " ", txt).strip()


_EARN_POS_RE = re.compile(
    r"(?:lợi nhuận|lnst|lntt|lãi\s+(?:ròng|trước thuế|sau thuế|quý|năm|\d+\s*tháng|cả năm))[^.,;]{0,36}(?:\btăng\b|\bgấp\b|\bphục hồi\b|\bvượt\b|\bđạt đỉnh\b|\bkỷ lục\b)",
    re.IGNORECASE,
)
_EARN_NEG_RE = re.compile(
    r"(?:lợi nhuận|lnst|lntt|lãi\s+(?:ròng|trước thuế|sau thuế|quý|năm|\d+\s*tháng|cả năm))[^.,;]{0,36}(?:\bgiảm\b|\bsụt\b|\blao dốc\b|\bđi lùi\b|\bbốc hơi\b|\bchạm đáy\b|\blỗ\b)",
    re.IGNORECASE,
)


def tag_financial_news(title: str) -> dict[str, int]:
    """Tag Vietnamese financial headline with context-guarded risk/catalyst/macro flags."""
    raw = title or ""
    low = raw.lower()
    is_warrant = bool(_WARRANT_NOISE_RE.search(raw))
    out = {
        col: int(any(kw in low for kw in kws))
        for col, kws in _TAG_PATTERNS.items()
    }
    if not ("lãi suất" in low or "kỳ tính lãi" in low):
        if _EARN_POS_RE.search(raw):
            out["is_earnings_pos"] = 1
        if _EARN_NEG_RE.search(raw):
            out["is_earnings_neg"] = 1
    if is_warrant:
        out["is_legal_risk"] = 0
        out["is_dilution_risk"] = 0
    if "bán cổ phiếu quỹ" in low or "chào bán" in low and "cổ phiếu quỹ" in low:
        out["is_catalyst"] = 0
    if "lãi suất" in low or "kỳ tính lãi" in low:
        out["is_earnings_pos"] = 0
    if ("xóa hết lỗ lũy kế" in low or "xóa sạch lỗ lũy kế" in low) and "bị phạt" not in low:
        out["is_earnings_neg"] = 0
    if out["is_earnings_neg"] and any(p in low for p in ("báo lãi sụt giảm", "báo lãi giảm", "lãi giảm", "lãi sụt giảm", "lợi nhuận giảm", "lợi nhuận sụt giảm")):
        out["is_earnings_pos"] = 0
    if ("chấm dứt chuỗi" in low or "ngừng" in low) and "mua ròng" in low:
        out["is_macro_tailwind"] = 0
    if any(p in low for p in ("chấm dứt chuỗi", "kết thúc chuỗi")) and "bán ròng" in low:
        out["is_macro_stress"] = 0
    return out


def score_headline_lexicon(title: str) -> tuple[str, float]:
    """Rule-based Vietnamese sentiment fallback (0..10) when API sentiment is absent."""
    low = (title or "").lower()
    tags = tag_financial_news(title)
    insider_rescue = int(
        any(p in low for p in ("sau đợt giải chấp", "sau nhiều lần bị bán giải chấp", "sau quãng"))
        and any(k in low for k in ("mua", "gom"))
    )
    pos = (
        1.6 * tags["is_earnings_pos"]
        + 1.3 * tags["is_catalyst"]
        + 0.8 * tags["is_dividend"]
        + 1.2 * tags["is_macro_tailwind"]
        + 1.0 * insider_rescue
    )
    neg = (
        1.9 * tags["is_legal_risk"]
        + 1.8 * tags["is_forced_sell"] * (1 - 0.65 * insider_rescue)
        + 1.6 * tags["is_earnings_neg"]
        + 1.2 * tags["is_dilution_risk"]
        + 0.6 * tags["is_mgmt_change"]
        + 1.2 * tags["is_macro_stress"]
    )
    score = float(np.clip(5.0 + pos - neg, 0.5, 9.5))
    if score >= 6.0:
        return "Positive", round(score, 2)
    if score <= 4.0:
        return "Negative", round(score, 2)
    return "Neutral", round(score, 2)


def align_news_to_trade_date(dt_series: pd.Series) -> pd.Series:
    """Map article publish timestamp (ICT) to earliest causal HOSE close date.

    Articles published strictly after 14:45 ICT (market close) or on Sat/Sun shift
    to the next weekday so bar t close NEVER sees post-close or weekend news.
    """
    ts = pd.to_datetime(dt_series, errors="coerce")
    after_close = (ts.dt.hour > 14) | ((ts.dt.hour == 14) & (ts.dt.minute >= 45))
    out = ts.dt.normalize()
    out = out.where(~after_close, out + pd.Timedelta(days=1))
    # Shift Sat (5) -> Mon (+2), Sun (6) -> Mon (+1)
    dow = out.dt.dayofweek
    out = out + pd.to_timedelta(np.where(dow == 5, 2, np.where(dow == 6, 1, 0)), unit="D")
    return out


def _fetch_vci_symbol_news(
    sess: requests.Session,
    symbol: str,
    stop_before: pd.Timestamp | None = None,
    max_pages: int = 80,
    page_delay: float = 0.25,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    page_size = 50
    consecutive_fails = 0
    for page in range(1, max_pages + 1):
        payload: dict[str, Any] | None = None
        for attempt in range(2):
            try:
                if page_delay > 0:
                    time.sleep(page_delay)
                resp = sess.get(
                    VCI_AI_NEWS_URL,
                    params={"ticker": symbol, "page": page, "page_size": page_size},
                    timeout=10,
                )
                if resp.status_code == 429:
                    time.sleep(2.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                payload = resp.json() or {}
                consecutive_fails = 0
                break
            except Exception as exc:
                log.debug("VCI AI news retry %d %s p=%d: %s", attempt + 1, symbol, page, exc)
                time.sleep(1.5 * (attempt + 1))
        if payload is None:
            consecutive_fails += 1
            if consecutive_fails >= 2:
                break
            continue

        items = payload.get("news_info") or []
        if not items:
            break

        page_dates: list[pd.Timestamp] = []
        for it in items:
            upd = pd.to_datetime(it.get("update_date"), errors="coerce")
            if pd.isna(upd):
                continue
            page_dates.append(upd)
            title = _clean_text(it.get("news_title"))[:240]
            sent_raw = str(it.get("sentiment") or "").strip().title()
            if sent_raw not in _SENT_MAP:
                sent_raw, sc_val = score_headline_lexicon(title)
            else:
                try:
                    sc_val = float(it.get("score"))
                    if not np.isfinite(sc_val):
                        sc_val = 5.0
                except (TypeError, ValueError):
                    sc_val = 5.0
            tags = tag_financial_news(title)
            rows.append(
                {
                    "id": str(it.get("id") or f"{symbol}_{upd}_{title[:40]}"),
                    "symbol": symbol,
                    "update_date": upd,
                    "source": str(it.get("news_from_name") or it.get("news_from") or "unknown")[:40],
                    "sentiment": sent_raw,
                    "sent_num": np.int8(_SENT_MAP[sent_raw]),
                    "score": np.float32(np.clip(sc_val, 0.0, 10.0)),
                    "title": title,
                    "url": str(it.get("news_source_link") or "")[:300],
                    **{k: np.int8(v) for k, v in tags.items()},
                }
            )

        total = int(payload.get("total_records") or 0)
        if stop_before is not None and page_dates and min(page_dates) < stop_before:
            break
        if total > 0 and page >= math.ceil(total / page_size):
            break
        if len(items) < page_size:
            break
    return rows


def sync_market_news(
    symbols: list[str] | None = None,
    force: bool = False,
    max_workers: int = 2,
    page_delay: float = 0.25,
) -> pd.DataFrame:
    """Sync multi-source VN100 financial news (2023-2026) into compact data/market_news.parquet."""
    if symbols is None:
        uni_path = DATA_DIR / "universe_vn100.parquet"
        symbols = sorted(pd.read_parquet(uni_path, columns=["symbol"])["symbol"].astype(str).unique().tolist())

    existing = pd.DataFrame()
    last_by_sym: dict[str, pd.Timestamp] = {}
    if MARKET_NEWS_PATH.exists() and not force:
        existing = pd.read_parquet(MARKET_NEWS_PATH)
        if not existing.empty:
            existing["update_date"] = pd.to_datetime(existing["update_date"], errors="coerce")
            for sym, dt in existing.groupby("symbol")["update_date"].max().items():
                if pd.notna(dt):
                    last_by_sym[str(sym)] = pd.Timestamp(dt) - timedelta(days=4)

    sess = make_session(_VCI_NEWS_HEADERS, pool_size=max(4, max_workers * 2))
    fetched: list[dict[str, Any]] = []
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {
            ex.submit(
                _fetch_vci_symbol_news,
                sess,
                sym,
                last_by_sym.get(sym),
                12 if sym in last_by_sym else 80,
                page_delay,
            ): sym
            for sym in symbols
        }
        for fut in tqdm(as_completed(futs), total=len(symbols), desc="Sync Market News"):
            try:
                fetched.extend(fut.result())
            except Exception as exc:
                log.warning("Market news worker failed: %s", exc)
            done += 1
            if done % 20 == 0 and fetched:
                _persist_market_news(existing, pd.DataFrame(fetched))

    return _persist_market_news(existing, pd.DataFrame(fetched))


def _persist_market_news(existing: pd.DataFrame, new_df: pd.DataFrame) -> pd.DataFrame:
    if not existing.empty and not new_df.empty:
        combined = pd.concat([existing, new_df], ignore_index=True)
    elif not new_df.empty:
        combined = new_df
    else:
        combined = existing

    if combined.empty:
        return pd.DataFrame(
            columns=[
                "id", "symbol", "update_date", "trade_date", "source",
                "sentiment", "sent_num", "score", "title", "url",
                *_TAG_PATTERNS.keys(),
            ]
        )

    combined["update_date"] = pd.to_datetime(combined["update_date"], errors="coerce")
    combined = (
        combined.dropna(subset=["symbol", "update_date", "title"])
        .drop_duplicates(subset=["id", "symbol"], keep="last")
        .sort_values(["symbol", "update_date"])
        .reset_index(drop=True)
    )
    combined["trade_date"] = align_news_to_trade_date(combined["update_date"])
    for c in ("sent_num", *_TAG_PATTERNS.keys()):
        if c in combined.columns:
            combined[c] = combined[c].fillna(0).astype(np.int8)
    combined["score"] = combined["score"].astype(np.float32)

    combined.to_parquet(MARKET_NEWS_PATH, index=False, compression="zstd")
    return combined


def _parse_rss_datetime(raw: str | None) -> pd.Timestamp:
    if not raw:
        return pd.Timestamp(datetime.now(ICT_TZ).replace(tzinfo=None))
    s = _clean_text(raw).replace("\u202f", " ").replace("\xa0", " ")
    # Fix common Vietnamese RSS quirks (e.g., "+07:00", "26 16:23:00 +0700")
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is not None:
            return pd.Timestamp(dt.astimezone(ICT_TZ).replace(tzinfo=None))
        return pd.Timestamp(dt)
    except Exception:
        pass
    dt_pd = pd.to_datetime(s, errors="coerce")
    if pd.notna(dt_pd):
        if getattr(dt_pd, "tzinfo", None) is not None:
            return pd.Timestamp(dt_pd.tz_convert(ICT_TZ).tz_localize(None))
        return pd.Timestamp(dt_pd)
    return pd.Timestamp(datetime.now(ICT_TZ).replace(tzinfo=None))


def _fetch_one_rss(
    sess: requests.Session,
    source_code: str,
    source_name: str,
    url: str,
    vn100_set: set[str],
    timeout: float = 5.0,
) -> tuple[str, list[dict[str, Any]]]:
    try:
        resp = sess.get(url, timeout=timeout)
        resp.raise_for_status()
        parser = etree.XMLParser(recover=True, encoding="utf-8")
        root = etree.fromstring(resp.content, parser=parser)
        if root is None:
            return source_code, []
    except Exception as exc:
        log.debug("RSS fetch failed %s (%s): %s", source_name, url, exc)
        return source_code, []

    rows: list[dict[str, Any]] = []
    for item in root.xpath("//item")[:50]:
        title = _clean_text(item.findtext("title"))[:240]
        if not title:
            continue
        link = _clean_text(item.findtext("link"))[:300]
        pub_dt = _parse_rss_datetime(item.findtext("pubDate"))
        desc = _clean_text(item.findtext("description"))[:240]
        matched_syms = _extract_vn100_tickers(f"{title} {desc[:120]}", vn100_set)
        sent_lbl, sc_val = score_headline_lexicon(f"{title} {desc[:120]}")
        tags = tag_financial_news(f"{title} {desc[:120]}")
        rows.append(
            {
                "source_code": source_code,
                "source": source_name,
                "pub_date": pub_dt,
                "title": title,
                "url": link,
                "symbols": ",".join(matched_syms[:5]),
                "sentiment": sent_lbl,
                "score": float(sc_val),
                **tags,
            }
        )
    return source_code, rows


def fetch_live_rss_news(
    vn100_symbols: list[str] | None = None,
    timeout: float = 5.0,
    save_cache: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch breaking financial & macro news across 7 Vietnamese sites via public RSS feeds."""
    if vn100_symbols is None:
        uni_path = DATA_DIR / "universe_vn100.parquet"
        if uni_path.exists():
            vn100_symbols = pd.read_parquet(uni_path, columns=["symbol"])["symbol"].astype(str).tolist()
        else:
            vn100_symbols = []
    vn100_set = {s.upper() for s in vn100_symbols}

    sess = make_session(DEFAULT_HEADERS, pool_size=12)
    all_rows: list[dict[str, Any]] = []
    sources_ok: set[str] = set()
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [
            ex.submit(_fetch_one_rss, sess, sc, sn, url, vn100_set, timeout)
            for sc, sn, url in FINANCIAL_NEWS_RSS_FEEDS
        ]
        for fut in as_completed(futs):
            sc, rows = fut.result()
            if rows:
                sources_ok.add(sc)
                all_rows.extend(rows)

    df = pd.DataFrame(all_rows)
    if df.empty:
        if LIVE_RSS_NEWS_PATH.exists():
            try:
                df = pd.read_parquet(LIVE_RSS_NEWS_PATH)
            except Exception:
                df = pd.DataFrame()
    else:
        df["pub_date"] = pd.to_datetime(df["pub_date"], errors="coerce")
        df = (
            df.dropna(subset=["title", "pub_date"])
            .drop_duplicates(subset=["title"], keep="first")
            .sort_values("pub_date", ascending=False)
            .head(500)
            .reset_index(drop=True)
        )
        if save_cache:
            try:
                df.to_parquet(LIVE_RSS_NEWS_PATH, index=False, compression="zstd")
            except Exception as exc:
                log.debug("Failed saving RSS cache: %s", exc)

    pulse = summarize_live_rss_pulse(df, sources_ok=sorted(sources_ok))
    return df, pulse


def summarize_live_rss_pulse(df: pd.DataFrame, sources_ok: list[str] | None = None) -> dict[str, Any]:
    """Build compact live market-news mood, macro stress flags, and per-symbol RSS alerts."""
    if df is None or df.empty:
        return {
            "total_articles": 0,
            "sources_ok": sources_ok or [],
            "avg_score": 5.0,
            "pct_positive": 0.0,
            "pct_negative": 0.0,
            "macro_stress_cnt": 0,
            "macro_tailwind_cnt": 0,
            "mood_label": "Chưa có dữ liệu",
            "top_headlines": [],
            "symbol_hits": {},
        }

    # Focus pulse on recent 72 hours for crisp market regime signal
    now_naive = datetime.now(ICT_TZ).replace(tzinfo=None)
    pub = pd.to_datetime(df["pub_date"], errors="coerce")
    recent = df[pub >= (now_naive - timedelta(hours=72))].copy()
    if len(recent) < 15:
        recent = df.head(120).copy()

    n = len(recent)
    avg_sc = float(recent["score"].mean()) if "score" in recent.columns else 5.0
    pct_pos = float((recent["sentiment"] == "Positive").mean() * 100.0) if "sentiment" in recent.columns else 0.0
    pct_neg = float((recent["sentiment"] == "Negative").mean() * 100.0) if "sentiment" in recent.columns else 0.0
    stress_cnt = int(recent["is_macro_stress"].sum()) if "is_macro_stress" in recent.columns else 0
    tail_cnt = int(recent["is_macro_tailwind"].sum()) if "is_macro_tailwind" in recent.columns else 0

    stress_ratio = (stress_cnt - tail_cnt) / max(1, n)
    if avg_sc >= 5.35 and stress_ratio < 0.05:
        mood = "Tích cực"
    elif avg_sc <= 4.70 or stress_ratio >= 0.14 or pct_neg >= 26.0:
        mood = "Tiêu cực"
    elif stress_ratio >= 0.06 or pct_neg >= 16.0:
        mood = "Thận trọng"
    else:
        mood = "Trung tính"

    # Prioritize macro/market & VN100-tagged headlines in top 10
    recent["_prio"] = (
        recent.get("is_legal_risk", 0).astype(int) * 2
        + recent.get("is_macro_stress", 0).astype(int) * 2
        + recent.get("is_macro_tailwind", 0).astype(int) * 2
        + (recent["symbols"].fillna("").str.len() > 0).astype(int)
    )
    top_df = recent.sort_values(["_prio", "pub_date"], ascending=[False, False]).head(12)
    headlines = [
        {
            "source": str(r["source"]),
            "pub_date": pd.Timestamp(r["pub_date"]).strftime("%Y-%m-%d %H:%M"),
            "title": str(r["title"]),
            "url": str(r.get("url") or ""),
            "sentiment": str(r.get("sentiment") or "Neutral"),
            "score": round(float(r.get("score") or 5.0), 1),
            "symbols": [s for s in str(r.get("symbols") or "").split(",") if s],
        }
        for _, r in top_df.iterrows()
    ]

    sym_hits: dict[str, dict[str, Any]] = {}
    for _, r in recent.iterrows():
        syms_str = str(r.get("symbols") or "")
        if not syms_str:
            continue
        for sym in syms_str.split(","):
            sym = sym.strip()
            if not sym:
                continue
            entry = sym_hits.setdefault(
                sym,
                {
                    "count": 0,
                    "neg_count": 0,
                    "pos_count": 0,
                    "risk_flag": 0,
                    "score_sum": 0.0,
                    "latest_title": "",
                    "latest_source": "",
                    "latest_sentiment": "Neutral",
                    "latest_url": "",
                },
            )
            entry["count"] += 1
            entry["score_sum"] += float(r.get("score") or 5.0)
            if r.get("sentiment") == "Negative":
                entry["neg_count"] += 1
            elif r.get("sentiment") == "Positive":
                entry["pos_count"] += 1
            if int(r.get("is_legal_risk") or 0) or int(r.get("is_dilution_risk") or 0):
                entry["risk_flag"] = 1
            if not entry["latest_title"]:
                entry["latest_title"] = str(r["title"])
                entry["latest_source"] = str(r["source"])
                entry["latest_sentiment"] = str(r.get("sentiment") or "Neutral")
                entry["latest_url"] = str(r.get("url") or "")

    for entry in sym_hits.values():
        entry["avg_score"] = round(entry.pop("score_sum") / max(1, entry["count"]), 2)

    all_srcs = sources_ok or (sorted(recent["source_code"].dropna().unique().tolist()) if "source_code" in recent.columns else [])
    return {
        "total_articles": int(n),
        "sources_ok": all_srcs,
        "avg_score": round(avg_sc, 2),
        "pct_positive": round(pct_pos, 1),
        "pct_negative": round(pct_neg, 1),
        "macro_stress_cnt": stress_cnt,
        "macro_tailwind_cnt": tail_cnt,
        "mood_label": mood,
        "top_headlines": headlines,
        "symbol_hits": sym_hits,
    }


# ---------------------------------------------------------------------------
# Multi-source historical archive enrichment (VNDirect / VietnamBiz / ĐTCK / VnExpress / VCI)
# ---------------------------------------------------------------------------

_VND_SKIP_TYPES = {"charter", "annual_report", "listed", "management_reports", "change_name"}
_VN_DATE_TIME_RE = re.compile(r"(\d{1,2}:\d{2})\s*\|\s*(\d{2}/\d{2}/\d{4})")
_VN_DATE_ONLY_RE = re.compile(r"(\d{2}/\d{2}/\d{4})")


def _norm_title_key(title: str) -> str:
    low = re.sub(r"^\d{1,2}:\d{2}\s*[-:]?\s*", "", (title or "").lower())
    low = re.sub(r"[^0-9a-zà-ỹ\s]", " ", low)
    return re.sub(r"\s+", " ", low).strip()[:75]


def _make_event_row(symbol: str, pub_dt: pd.Timestamp, title: str, source: str, event_type: int = 0) -> dict[str, Any]:
    clean_t = _clean_text(title)[:220]
    tags = tag_financial_news(clean_t)
    low = clean_t.lower()
    has_sell = any(k in low for k in ("đăng ký bán", "đã bán", "bán giải chấp", "thoái vốn", "bán ra", "giao dịch bán"))
    has_buy = (
        any(k in low for k in ("đăng ký mua", "đã mua", "mua vào", "mua cổ phiếu quỹ", "mua lại cổ phiếu"))
        and ("mua" in low)
        and not has_sell
    )
    sent_lbl, sc_val = score_headline_lexicon(clean_t)
    return {
        "date": pub_dt.normalize(),
        "pub_dt": pub_dt,
        "symbol": symbol,
        "event_type": event_type,
        "source": source[:32],
        "title": clean_t,
        "is_dividend": bool(tags["is_dividend"]),
        "is_insider_buy": bool(has_buy),
        "is_insider_sell": bool(has_sell),
        "is_positive_news": bool(sc_val >= 6.0),
        "is_negative_news": bool(sc_val <= 4.0),
        "sentiment": sent_lbl,
        "sent_score": np.float32(sc_val),
        **{k: np.int8(v) for k, v in tags.items()},
    }


def _fetch_vndirect_symbol_news(
    sess: requests.Session,
    symbol: str,
    start_date: str = "2020-01-01",
    max_pages: int = 5,
) -> list[dict[str, Any]]:
    """Fetch structured JSON financial news from VNDirect Finfo (VnEconomy, TCCT, HOSE, HNX, VSD)."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    page_size = 500
    for page in range(1, max_pages + 1):
        try:
            resp = sess.get(
                VNDIRECT_NEWS_URL,
                params={
                    "q": f"tagCodes:{symbol}~newsDate:gte:{start_date}~locale:VN",
                    "size": page_size,
                    "page": page,
                    "sort": "newsDate:desc",
                },
                timeout=12,
            )
            resp.raise_for_status()
            payload = resp.json() or {}
        except Exception as exc:
            log.debug("VNDirect news failed %s p=%d: %s", symbol, page, exc)
            break
        items = payload.get("data") or []
        if not items:
            break
        for it in items:
            nid = str(it.get("newsId") or "")
            if nid and nid in seen:
                continue
            seen.add(nid)
            ntype = str(it.get("newsType") or "").lower()
            if ntype in _VND_SKIP_TYPES:
                continue
            title = _clean_text(it.get("newsTitle"))
            if not title:
                continue
            d_str = str(it.get("newsDate") or "").strip()
            t_str = str(it.get("newsTime") or "00:00:00").strip()[:8]
            pub_dt = pd.to_datetime(f"{d_str} {t_str}", errors="coerce")
            if pd.isna(pub_dt):
                pub_dt = pd.to_datetime(d_str, errors="coerce")
            if pd.isna(pub_dt):
                continue
            src_raw = str(it.get("newsSource") or "VNDIRECT").strip().lower()
            src_name = f"vnd_{src_raw}" if src_raw else "vndirect"
            grp = str(it.get("newsGroup") or "").lower()
            ev_type = 2 if ntype == "dividend" else (5 if "investor_trans" in ntype else (3 if "financialstatement" in ntype else (0 if grp in ("stock_news", "company_news", "macro_news", "international_news", "commodity_news", "analytic_report") else 0)))
            rows.append(_make_event_row(symbol, pd.Timestamp(pub_dt), title, src_name, event_type=ev_type))
        total_pages = int(payload.get("totalPages") or 1)
        if page >= total_pages or len(items) < page_size:
            break
    return rows


def _fetch_vietnambiz_symbol_news(
    sess: requests.Session,
    symbol: str,
    stop_before: pd.Timestamp = pd.Timestamp("2019-12-01"),
    max_pages: int = 30,
) -> list[dict[str, Any]]:
    """Fetch ticker-tagged historical financial news from VietnamBiz (2020-2026)."""
    rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for page in range(1, max_pages + 1):
        url = (
            VIETNAMBIZ_STOCK_NEWS_URL.format(symbol=symbol)
            if page == 1
            else VIETNAMBIZ_STOCK_PAGE_URL.format(symbol=symbol, page=page)
        )
        try:
            resp = sess.get(url, timeout=10)
            if resp.status_code != 200 or not resp.content:
                break
            doc = etree.HTML(resp.content)
            if doc is None:
                break
        except Exception as exc:
            log.debug("VietnamBiz news failed %s p=%d: %s", symbol, page, exc)
            break

        new_on_page = 0
        page_dates: list[pd.Timestamp] = []
        for node in doc.xpath('//div[contains(@class,"description")]'):
            links = node.xpath(".//h3//a | .//h2//a")
            if not links:
                continue
            a = links[0]
            href = str(a.get("href") or "").strip()
            title = _clean_text(a.get("title") or "".join(a.xpath(".//text()")))
            if not title or not href or href in seen_urls:
                continue
            raw_txt = _clean_text(" ".join(node.xpath(".//text()")))
            m_dt = _VN_DATE_TIME_RE.search(raw_txt)
            if m_dt:
                pub_dt = pd.to_datetime(f"{m_dt.group(2)} {m_dt.group(1)}", format="%d/%m/%Y %H:%M", errors="coerce")
            else:
                m_d = _VN_DATE_ONLY_RE.search(raw_txt)
                pub_dt = pd.to_datetime(m_d.group(1), format="%d/%m/%Y", errors="coerce") if m_d else pd.NaT
            if pd.isna(pub_dt):
                continue
            seen_urls.add(href)
            page_dates.append(pd.Timestamp(pub_dt))
            new_on_page += 1
            if pub_dt < stop_before:
                continue
            rows.append(_make_event_row(symbol, pd.Timestamp(pub_dt), title, "vietnambiz", event_type=0))

        if new_on_page == 0 or (page_dates and min(page_dates) < stop_before):
            break
    return rows


def _fetch_dtck_symbol_news(
    sess: requests.Session,
    symbol: str,
    stop_before: pd.Timestamp = pd.Timestamp("2019-12-01"),
    max_pages: int = 8,
) -> list[dict[str, Any]]:
    """Fetch financial news articles matching symbol from Đầu Tư Chứng Khoán (tinnhanhchungkhoan.vn)."""
    rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    sym_set = {symbol.upper()}
    for page in range(1, max_pages + 1):
        try:
            resp = sess.get(DTCK_SEARCH_URL, params={"q": symbol, "page": page}, timeout=10)
            if resp.status_code != 200 or not resp.content:
                break
            doc = etree.HTML(resp.content)
            if doc is None:
                break
        except Exception as exc:
            log.debug("DTCK search failed %s p=%d: %s", symbol, page, exc)
            break

        arts = doc.xpath("//article")
        if not arts:
            break
        new_on_page = 0
        page_dates: list[pd.Timestamp] = []
        for a in arts:
            href = (a.xpath(".//h2//a/@href|.//h3//a/@href|.//a/@href") or [""])[0]
            if not href or href in seen_urls:
                continue
            title = _clean_text(" ".join(a.xpath(".//h2//text()|.//h3//text()")))
            if not title:
                continue
            tm_raw = (a.xpath(".//time/@datetime") or [""])[0]
            pub_dt = _parse_rss_datetime(tm_raw) if tm_raw else pd.NaT
            if pd.isna(pub_dt):
                continue
            seen_urls.add(href)
            new_on_page += 1
            page_dates.append(pd.Timestamp(pub_dt))
            if pub_dt < stop_before:
                continue
            if symbol.upper() not in _extract_vn100_tickers(title, sym_set):
                continue
            rows.append(_make_event_row(symbol, pd.Timestamp(pub_dt), title, "dtck", event_type=0))

        if new_on_page == 0 or (page_dates and min(page_dates) < stop_before):
            break
    return rows


def _fetch_vnexpress_symbol_news(
    sess: requests.Session,
    symbol: str,
    stop_before: pd.Timestamp = pd.Timestamp("2019-12-01"),
    max_pages: int = 8,
) -> list[dict[str, Any]]:
    """Fetch business-section historical articles matching symbol from VnExpress Kinh doanh."""
    rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    sym_set = {symbol.upper()}
    for page in range(1, max_pages + 1):
        try:
            resp = sess.get(
                VNEXPRESS_SEARCH_URL,
                params={"q": symbol, "cate_code": "kinhdoanh", "page": page},
                timeout=10,
            )
            if resp.status_code != 200 or not resp.content:
                break
            doc = etree.HTML(resp.content)
            if doc is None:
                break
        except Exception as exc:
            log.debug("VnExpress search failed %s p=%d: %s", symbol, page, exc)
            break

        arts = doc.xpath('//article[contains(@class,"item-news")]')
        if not arts:
            break
        new_on_page = 0
        page_dates: list[pd.Timestamp] = []
        for a in arts:
            href = (a.xpath(".//h3//a/@href|.//h2//a/@href") or [""])[0]
            if not href or href in seen_urls:
                continue
            title = _clean_text(" ".join(a.xpath(".//h3//a/text()|.//h2//a/text()")))
            desc = _clean_text(" ".join(a.xpath('.//p[contains(@class,"description")]//text()')))
            ts_str = str(a.get("data-publishtime") or "").strip()
            if not title or not ts_str.isdigit():
                continue
            pub_dt = pd.to_datetime(int(ts_str), unit="s", utc=True).tz_convert(ICT_TZ).tz_localize(None)
            seen_urls.add(href)
            new_on_page += 1
            page_dates.append(pd.Timestamp(pub_dt))
            if pub_dt < stop_before:
                continue
            if symbol.upper() not in _extract_vn100_tickers(f"{title} {desc[:120]}", sym_set):
                continue
            rows.append(_make_event_row(symbol, pd.Timestamp(pub_dt), title, "vnexpress", event_type=0))

        if new_on_page == 0 or (page_dates and min(page_dates) < stop_before):
            break
    return rows


def sync_primary_multisource_news(
    symbols: list[str] | None = None,
    events_path: Any = None,
    include_incremental_cafef: bool = False,
    start_date: str = "2020-01-01",
    max_workers: int = 5,
) -> pd.DataFrame:
    """Enrich primary corporate_events.parquet with VNDirect, VietnamBiz, ĐTCK, VnExpress, and cached VCI AI news."""
    target_path = events_path or (DATA_DIR / "corporate_events.parquet")
    if symbols is None:
        uni_path = DATA_DIR / "universe_vn100.parquet"
        symbols = sorted(pd.read_parquet(uni_path, columns=["symbol"])["symbol"].astype(str).unique().tolist())

    existing = pd.read_parquet(target_path) if target_path.exists() else pd.DataFrame()
    if not existing.empty and "source" not in existing.columns:
        existing["source"] = "cafef"

    stop_ts = pd.Timestamp(start_date) - timedelta(days=30)
    sess = make_session(DEFAULT_HEADERS, pool_size=max_workers * 3)
    all_new: list[dict[str, Any]] = []

    def _run_sym(sym: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        out.extend(_fetch_vndirect_symbol_news(sess, sym, start_date=start_date, max_pages=5))
        out.extend(_fetch_vietnambiz_symbol_news(sess, sym, stop_before=stop_ts, max_pages=30))
        out.extend(_fetch_dtck_symbol_news(sess, sym, stop_before=stop_ts, max_pages=8))
        out.extend(_fetch_vnexpress_symbol_news(sess, sym, stop_before=stop_ts, max_pages=8))
        return out

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_run_sym, s): s for s in symbols}
        for fut in tqdm(as_completed(futs), total=len(symbols), desc="Sync Multi-Source News"):
            try:
                all_new.extend(fut.result())
            except Exception as exc:
                log.warning("Multi-source worker failed: %s", exc)

    frames: list[pd.DataFrame] = []
    if not existing.empty:
        frames.append(existing)
    if all_new:
        frames.append(pd.DataFrame(all_new))

    # Also merge cached Vietcap AI News (FireAnt, Người quan sát, Markettimes, Vietstock, ...) preserving API sentiment score
    if MARKET_NEWS_PATH.exists():
        try:
            vci_df = pd.read_parquet(MARKET_NEWS_PATH)
            if not vci_df.empty:
                vci_df["pub_dt"] = pd.to_datetime(vci_df["update_date"], errors="coerce")
                vci_df["date"] = vci_df["pub_dt"].dt.normalize()
                vci_df["event_type"] = 0
                vci_df["source"] = "vci_" + vci_df["source"].fillna("ai").astype(str).str.lower().str.replace(r"\s+", "_", regex=True).str.slice(0, 20)
                vci_df["sent_score"] = pd.to_numeric(vci_df["score"], errors="coerce").fillna(5.0).astype(np.float32)
                vci_df["is_positive_news"] = vci_df["sentiment"].astype(str) == "Positive"
                vci_df["is_negative_news"] = vci_df["sentiment"].astype(str) == "Negative"
                for c in ("is_insider_buy", "is_insider_sell"):
                    vci_df[c] = False
                keep_vci = list(dict.fromkeys(
                    c for c in (
                        "date", "pub_dt", "symbol", "event_type", "source", "title",
                        "is_insider_buy", "is_insider_sell",
                        "is_positive_news", "is_negative_news", "sentiment", "sent_score",
                        *_TAG_PATTERNS.keys(),
                    )
                    if c in vci_df.columns
                ))
                frames.append(vci_df[keep_vci].dropna(subset=["symbol", "pub_dt", "title"]))
        except Exception as exc:
            log.warning("Skipping cached market_news merge: %s", exc)

    if include_incremental_cafef:
        from vn100.data_fetcher import _fetch_symbol_events

        cf_rows: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=4) as ex:
            for res in ex.map(lambda s: _fetch_symbol_events(sess, s), symbols):
                cf_rows.extend(res)
        if cf_rows:
            cf_df = pd.DataFrame(cf_rows)
            cf_df["source"] = "cafef"
            frames.append(cf_df)

    if not frames:
        return pd.DataFrame()

    frames = [f.loc[:, ~f.columns.duplicated()] for f in frames]
    merged = pd.concat(frames, ignore_index=True)
    merged["date"] = pd.to_datetime(merged["date"], errors="coerce").dt.normalize()
    merged["pub_dt"] = pd.to_datetime(merged["pub_dt"], errors="coerce").fillna(merged["date"])
    merged = merged.dropna(subset=["symbol", "date", "title"]).copy()
    merged["source"] = merged["source"].fillna("cafef").astype(str)

    # Re-tag consistently across all 26 sources; keep raw VCI AI score in api_sent_score so sent_score stays uniform across all 100 stocks & years
    titles = merged["title"].fillna("").astype(str).tolist()
    tag_df = pd.DataFrame([tag_financial_news(t) for t in titles], index=merged.index)
    for c in tag_df.columns:
        merged[c] = tag_df[c].astype(np.int8)
    is_vci = merged["source"].str.startswith("vci_")
    merged["api_sent_score"] = np.where(
        is_vci,
        pd.to_numeric(merged.get("sent_score"), errors="coerce"),
        np.nan,
    ).astype(np.float32)
    lex = [score_headline_lexicon(t) for t in titles]
    merged["sentiment"] = [x[0] for x in lex]
    merged["sent_score"] = np.array([x[1] for x in lex], dtype=np.float32)
    merged["is_positive_news"] = (merged["sent_score"] >= 6.0)
    merged["is_negative_news"] = (merged["sent_score"] <= 4.0)
    merged["is_dividend"] = merged["is_dividend"].fillna(False).astype(bool) | (merged["is_dividend"].astype(int) > 0)
    for c in ("is_insider_buy", "is_insider_sell"):
        merged[c] = merged[c].fillna(False).astype(bool)

    # Cross-source deduplication: prefer structured API/VCI scores when same (symbol, date, title) appears twice
    merged["_tkey"] = [_norm_title_key(t) for t in titles]
    merged["_src_prio"] = np.where(
        merged["source"].isin(["cafef", "dtck", "vnexpress"]),
        3,
        np.where(is_vci | (merged["source"] == "vietnambiz"), 2, 1),
    )
    merged = (
        merged.sort_values(["symbol", "date", "_src_prio", "pub_dt"])
        .drop_duplicates(subset=["symbol", "date", "_tkey"], keep="last")
        .drop(columns=["_tkey", "_src_prio"])
    )
    merged["trade_date"] = align_news_to_trade_date(merged["pub_dt"])
    merged = merged.sort_values(["symbol", "date", "pub_dt"]).reset_index(drop=True)
    merged.to_parquet(target_path, index=False, compression="zstd")
    return merged
