"""Historical Bottom (Req 2) and Uptrend Initiation (Req 3) statistical analyzer (2020-2026)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu
from sklearn.metrics import roc_auc_score

from vn100.config import OUTPUTS_DIR

# 4-Pillar Indicator Catalog (Technical, Flow, Fundamental, Macro & Info/Breadth)
PILLAR_FEATURES: dict[str, list[tuple[str, str]]] = {
    "Kỹ thuật (Technical)": [
        ("rsi_14", "RSI(14)"),
        ("rsi_7", "RSI(7)"),
        ("stoch_k", "Stochastic %K"),
        ("cci_20", "CCI(20)"),
        ("willr_14", "Williams %R(14)"),
        ("macd_hist_pct", "MACD Histogram (% giá)"),
        ("adx_14", "ADX(14)"),
        ("bb_pct_b", "Bollinger %B"),
        ("bb_width", "Độ rộng Bollinger (%)"),
        ("bb_width_pct_rank_252d", "Xếp hạng nén BB 1 năm (0-1)"),
        ("dist_ma20_pct", "Khoảng cách MA20 (%)"),
        ("dist_ma50_pct", "Khoảng cách MA50 (%)"),
        ("dist_ma200_pct", "Khoảng cách MA200 (%)"),
        ("ma20_slope_5d", "Độ dốc MA20 5 phiên (%)"),
        ("drawdown_60d_pct", "Drawdown từ đỉnh 60 phiên (%)"),
        ("drawdown_252d_pct", "Drawdown từ đỉnh 252 phiên (%)"),
        ("pos_in_20d_range", "Vị trí trong biên 20 phiên (0-1)"),
        ("atr_14_pct", "ATR(14) (% giá)"),
        ("ret_1d", "Biến động 1 phiên (%)"),
        ("ret_5d", "Biến động 5 phiên (%)"),
        ("ret_20d", "Biến động 20 phiên (%)"),
        ("rs_20d_vs_vnindex", "Sức mạnh tương đối RS 20D vs VNI (%)"),
        ("floor_hits_5d", "Số phiên giảm sàn trong 5 phiên"),
        ("rsi_bull_div_flag", "Phân kỳ dương RSI (tỷ lệ)"),
        ("hammer_flag", "Nến Hammer rút chân (tỷ lệ)"),
    ],
    "Dòng tiền & Cung cầu (Money Flow)": [
        ("vol_ratio_20d", "KLGD / MA20 (lần)"),
        ("vol_dryup_5d_min", "KLGD thấp nhất 5 phiên / MA20"),
        ("mfi_14", "MFI(14)"),
        ("cmf_20", "Chaikin Money Flow (20D)"),
        ("obv_slope_10d", "Độ dốc OBV 10 phiên (chuẩn hóa)"),
        ("vwap_20d_dist_pct", "Khoảng cách VWAP 20D (%)"),
        ("foreign_net_val_1d", "Khối ngoại ròng 1 phiên (tỷ VND)"),
        ("foreign_net_val_5d", "Khối ngoại ròng 5 phiên (tỷ VND)"),
        ("foreign_net_val_20d", "Khối ngoại ròng 20 phiên (tỷ VND)"),
        ("foreign_net_pct_liq_5d", "Khối ngoại ròng / GTGD 5D (%)"),
        ("deal_pct_total_val_5d", "Tỷ trọng Thỏa thuận 5D (%)"),
        ("order_imbalance_pct", "Chênh lệch đặt mua-bán (%)"),
        ("avg_order_size_ratio", "Tỷ lệ cỡ lệnh Mua/Bán"),
        ("selling_climax_flag", "Selling Climax (tỷ lệ)"),
        ("pocket_pivot_flag", "Pocket Pivot (tỷ lệ)"),
    ],
    "Cơ bản (Fundamental Point-in-Time)": [
        ("pe_pit", "P/E (Point-in-Time)"),
        ("pb_pit", "P/B (Point-in-Time)"),
        ("pe_pct_rank_3y", "Xếp hạng P/E 3 năm (0-1)"),
        ("pb_pct_rank_3y", "Xếp hạng P/B 3 năm (0-1)"),
        ("pe_rel_sector", "P/E so với trung vị ngành"),
        ("pb_rel_sector", "P/B so với trung vị ngành"),
        ("earnings_yield_pct", "Earnings Yield 1/PE (%)"),
        ("roe_pct", "ROE (%)"),
        ("roa_pct", "ROA (%)"),
        ("gross_margin_pct", "Biên lợi nhuận gộp (%)"),
        ("net_margin_pct", "Biên lợi nhuận ròng (%)"),
        ("rev_yoy_pct", "Tăng trưởng Doanh thu YoY (%)"),
        ("profit_yoy_pct", "Tăng trưởng LNST YoY (%)"),
        ("profit_accel_pct", "Gia tốc tăng trưởng LN (%)"),
        ("debt_equity", "Nợ / Vốn chủ sở hữu (lần)"),
        ("is_profitable", "Tỷ lệ doanh nghiệp có lãi TTM"),
    ],
    "Vĩ mô, Độ rộng & Thông tin (Macro & Info)": [
        ("vnindex_close", "Điểm số VN-Index"),
        ("vnindex_rsi_14", "VN-Index RSI(14)"),
        ("vnindex_drawdown_60d_pct", "VN-Index Drawdown 60D (%)"),
        ("vnindex_dist_ma50_pct", "VN-Index vs MA50 (%)"),
        ("vnindex_dist_ma200_pct", "VN-Index vs MA200 (%)"),
        ("mkt_pct_above_ma20", "% VN100 trên MA20"),
        ("mkt_pct_above_ma50", "% VN100 trên MA50"),
        ("mkt_pct_above_ma200", "% VN100 trên MA200"),
        ("mkt_pct_rsi_lt30", "% VN100 có RSI < 30"),
        ("mkt_pct_floor_hit", "% VN100 giảm sàn"),
        ("mkt_adv_dec_ratio", "Tỷ lệ Tăng/Giảm VN100"),
        ("mkt_foreign_net_5d_bn", "NN ròng toàn VN100 5D (tỷ)"),
        ("usdvnd", "Tỷ giá USD/VND"),
        ("usdvnd_chg_20d_pct", "Biến động USD/VND 20D (%)"),
        ("dxy", "Chỉ số DXY"),
        ("us10y", "Lợi suất TPCP Mỹ 10Y (%)"),
        ("vix", "Chỉ số sợ hãi VIX"),
        ("sp500_ret_20d_pct", "S&P 500 20D (%)"),
        ("brent_chg_20d_pct", "Dầu Brent 20D (%)"),
        ("sbv_rate", "Lãi suất tái cấp vốn NHNN (%)"),
        ("erp_pct", "Equity Risk Premium (EY - SBV %)"),
        ("vn_gdp_growth", "Tăng trưởng GDP VN (%)"),
        ("vn_cpi_yoy", "Lạm phát CPI VN (%)"),
        ("insider_buy_15d", "Tin nội bộ mua 15D (TB)"),
        ("insider_sell_15d", "Tin nội bộ bán 15D (TB)"),
        ("dividend_event_15d", "Tin cổ tức/thưởng 15D (TB)"),
        ("is_earnings_season", "Mùa công bố BCTC (tỷ lệ)"),
    ],
}


def compute_expost_outcomes(panel: pd.DataFrame) -> pd.DataFrame:
    """Compute forward outcomes ONLY for ex-post historical labeling & validation (never for causal features)."""
    p = panel.sort_values(["symbol", "date"]).copy()

    def _add_fwd(df_s: pd.DataFrame) -> pd.DataFrame:
        c = df_s["close"].to_numpy(dtype=float)
        h = df_s["high"].to_numpy(dtype=float)
        l = df_s["low"].to_numpy(dtype=float)
        n = len(c)

        fwd_ret_5 = np.full(n, np.nan)
        fwd_ret_20 = np.full(n, np.nan)
        fwd_ret_60 = np.full(n, np.nan)
        fwd_ret_120 = np.full(n, np.nan)
        fwd_max_gain_60 = np.full(n, np.nan)
        fwd_max_dd_60 = np.full(n, np.nan)
        fwd_hit_15_before_8 = np.full(n, np.nan)
        fwd_mae_before_target = np.full(n, np.nan)
        is_local_min_20 = np.zeros(n, dtype=bool)

        for i in range(n):
            c0 = c[i]
            if not np.isfinite(c0) or c0 <= 0:
                continue
            if i + 5 < n:
                fwd_ret_5[i] = (c[i + 5] / c0 - 1.0) * 100.0
            if i + 20 < n:
                fwd_ret_20[i] = (c[i + 20] / c0 - 1.0) * 100.0
            if i + 60 < n:
                fwd_ret_60[i] = (c[i + 60] / c0 - 1.0) * 100.0
            if i + 120 < n:
                fwd_ret_120[i] = (c[i + 120] / c0 - 1.0) * 100.0

            # Need at least 20 future bars to evaluate local minimum & path
            w_end = min(n, i + 61)
            if i + 20 < n:
                future_h = h[i + 1 : w_end]
                future_l = l[i + 1 : w_end]
                fwd_max_gain_60[i] = (np.nanmax(future_h) / c0 - 1.0) * 100.0
                fwd_max_dd_60[i] = (np.nanmin(future_l) / c0 - 1.0) * 100.0

                # Local minimum in [i-20, i+20]
                left = max(0, i - 20)
                right = min(n, i + 21)
                if c0 <= np.nanmin(c[left:right]) + 1e-9:
                    is_local_min_20[i] = True

                # Path-dependent outcome: +15% before -8% within 60 sessions
                hit = 0.0
                mae = 0.0
                for j in range(i + 1, w_end):
                    dd_j = (l[j] / c0 - 1.0) * 100.0
                    up_j = (h[j] / c0 - 1.0) * 100.0
                    if dd_j < mae:
                        mae = dd_j
                    if dd_j <= -8.0:
                        hit = 0.0
                        break
                    if up_j >= 15.0:
                        hit = 1.0
                        break
                fwd_hit_15_before_8[i] = hit
                fwd_mae_before_target[i] = mae

        df_s = df_s.copy()
        df_s["fwd_ret_5d"] = fwd_ret_5
        df_s["fwd_ret_20d"] = fwd_ret_20
        df_s["fwd_ret_60d"] = fwd_ret_60
        df_s["fwd_ret_120d"] = fwd_ret_120
        df_s["fwd_max_gain_60d"] = fwd_max_gain_60
        df_s["fwd_max_dd_60d"] = fwd_max_dd_60
        df_s["fwd_hit_15_before_8"] = fwd_hit_15_before_8
        df_s["fwd_mae_before_target"] = fwd_mae_before_target
        df_s["is_local_min_20"] = is_local_min_20
        return df_s

    return pd.concat([_add_fwd(grp) for _, grp in p.groupby("symbol", sort=False)], ignore_index=True)


def _compute_feature_stats(
    event_df: pd.DataFrame,
    base_df: pd.DataFrame,
    compare_df: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pillar, feats in PILLAR_FEATURES.items():
        for col, label in feats:
            if col not in event_df.columns:
                continue
            ev_s = event_df[col].dropna().astype(float)
            ba_s = base_df[col].dropna().astype(float)
            if len(ev_s) < 10 or len(ba_s) < 30:
                continue

            p_val = np.nan
            auc = np.nan
            try:
                _, p_val = mannwhitneyu(ev_s, ba_s, alternative="two-sided")
            except Exception:
                pass
            try:
                ref = compare_df[col].dropna().astype(float) if compare_df is not None else ba_s.sample(min(len(ba_s), 8000), random_state=42)
                if len(ref) >= 10:
                    y = np.concatenate([np.ones(len(ev_s)), np.zeros(len(ref))])
                    x = np.concatenate([ev_s.to_numpy(), ref.to_numpy()])
                    raw_auc = roc_auc_score(y, x)
                    auc = max(raw_auc, 1.0 - raw_auc)
                    direction = "higher" if raw_auc >= 0.5 else "lower"
                else:
                    direction = "neutral"
            except Exception:
                direction = "neutral"

            cmp_med = float(compare_df[col].median()) if (compare_df is not None and len(compare_df[col].dropna()) > 0) else np.nan
            rows.append(
                {
                    "pillar": pillar,
                    "feature": col,
                    "label": label,
                    "count": int(len(ev_s)),
                    "p10": float(np.percentile(ev_s, 10)),
                    "p25": float(np.percentile(ev_s, 25)),
                    "median": float(np.median(ev_s)),
                    "mean": float(np.mean(ev_s)),
                    "p75": float(np.percentile(ev_s, 75)),
                    "p90": float(np.percentile(ev_s, 90)),
                    "baseline_median": float(np.median(ba_s)),
                    "compare_median": cmp_med,
                    "p_value": float(p_val) if np.isfinite(p_val) else None,
                    "roc_auc": float(auc) if np.isfinite(auc) else None,
                    "direction": direction,
                }
            )
    return rows


def _dedup_symbol_events(df: pd.DataFrame, min_gap_sessions: int = 20, prefer_lowest_close: bool = True) -> pd.DataFrame:
    """De-duplicate nearby events for the same symbol using trading-day index gap."""
    if df.empty:
        return df
    kept_idx: list[int] = []
    for _, grp in df.groupby("symbol", sort=False):
        grp = grp.sort_values("date")
        last_pos = -10**9
        last_close = np.inf
        last_idx = None
        for idx, row in grp.iterrows():
            pos = int(row["_sym_pos"])
            if pos - last_pos >= min_gap_sessions:
                if last_idx is not None:
                    kept_idx.append(last_idx)
                last_idx = idx
                last_pos = pos
                last_close = float(row["close"])
            elif prefer_lowest_close and float(row["close"]) < last_close:
                last_idx = idx
                last_pos = pos
                last_close = float(row["close"])
        if last_idx is not None:
            kept_idx.append(last_idx)
    return df.loc[kept_idx].sort_values(["date", "symbol"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Requirement 2: Historical Bottom Analysis
# ---------------------------------------------------------------------------

def analyze_historical_bottoms(panel_with_fwd: pd.DataFrame, save: bool = True) -> dict[str, Any]:
    """Detect and profile all VN100 cyclical bottoms (2020-2026)."""
    p = panel_with_fwd.sort_values(["symbol", "date"]).copy()
    p["_sym_pos"] = p.groupby("symbol").cumcount()

    # Exclude last 40 trading days from ex-post labeling so right-censored bars aren't mislabeled
    max_date = p["date"].max()
    cutoff_date = max_date - pd.Timedelta(days=58)
    eval_p = p[p["date"] <= cutoff_date].copy()

    cand = eval_p[
        eval_p["is_local_min_20"]
        & ((eval_p["drawdown_60d_pct"] <= -15.0) | (eval_p["drawdown_252d_pct"] <= -20.0))
        & (eval_p["fwd_max_gain_60d"] >= 20.0)
    ].copy()

    bottoms = _dedup_symbol_events(cand, min_gap_sessions=20, prefer_lowest_close=True)
    bottoms["bottom_grade"] = np.where(
        (bottoms["drawdown_252d_pct"] <= -25.0) & (bottoms["fwd_max_gain_60d"] >= 30.0),
        "MAJOR_BOTTOM",
        "MEDIUM_BOTTOM",
    )
    bottoms["bottom_scope"] = np.where(
        bottoms["mkt_pct_above_ma20"] < 25.0,
        "MARKET_WIDE_BOTTOM",
        "SECTOR_OR_STOCK_BOTTOM",
    )

    non_bottoms = eval_p[~eval_p["is_local_min_20"]].copy()
    stats_rows = _compute_feature_stats(bottoms, non_bottoms)

    # Sector valuation floor matrix
    sector_df = (
        bottoms.groupby("sector_vn", as_index=False)
        .agg(
            n_bottoms=("symbol", "count"),
            med_rsi14=("rsi_14", "median"),
            med_dd60=("drawdown_60d_pct", "median"),
            med_pe=("pe_pit", "median"),
            med_pb=("pb_pit", "median"),
            med_pb_rank_3y=("pb_pct_rank_3y", "median"),
            med_roe=("roe_pct", "median"),
            med_fwd_60d=("fwd_ret_60d", "median"),
            med_max_gain_60d=("fwd_max_gain_60d", "median"),
        )
        .sort_values("n_bottoms", ascending=False)
    )

    # Major Market Bottom Waves (cluster months with >= 8 VN100 bottoms)
    bottoms["ym"] = bottoms["date"].dt.to_period("M").astype(str)
    wave_df = (
        bottoms.groupby("ym", as_index=False)
        .agg(
            n_stocks=("symbol", "count"),
            peak_date=("date", lambda s: s.mode().iloc[0].strftime("%Y-%m-%d")),
            vnindex=("vnindex_close", "median"),
            pct_above_ma20=("mkt_pct_above_ma20", "median"),
            pct_floor=("mkt_pct_floor_hit", "max"),
            usdvnd=("usdvnd", "median"),
            dxy=("dxy", "median"),
            us10y=("us10y", "median"),
            sbv_rate=("sbv_rate", "median"),
            erp_pct=("erp_pct", "median"),
            med_pe=("pe_pit", "median"),
            med_pb=("pb_pit", "median"),
            med_fwd_60d=("fwd_ret_60d", "median"),
        )
        .sort_values("n_stocks", ascending=False)
    )
    major_waves = wave_df[wave_df["n_stocks"] >= 8].sort_values("ym")

    summary = {
        "total_bottoms": int(len(bottoms)),
        "major_bottoms": int((bottoms["bottom_grade"] == "MAJOR_BOTTOM").sum()),
        "market_wide_bottoms": int((bottoms["bottom_scope"] == "MARKET_WIDE_BOTTOM").sum()),
        "unique_stocks": int(bottoms["symbol"].nunique()),
        "median_fwd_ret_20d": float(bottoms["fwd_ret_20d"].median()),
        "median_fwd_ret_60d": float(bottoms["fwd_ret_60d"].median()),
        "median_fwd_ret_120d": float(bottoms["fwd_ret_120d"].median()),
        "median_fwd_max_gain_60d": float(bottoms["fwd_max_gain_60d"].median()),
        "median_fwd_max_dd_60d": float(bottoms["fwd_max_dd_60d"].median()),
        "pct_insider_buy_15d": float((bottoms["insider_buy_15d"] > 0).mean() * 100.0),
        "pct_dividend_15d": float((bottoms["dividend_event_15d"] > 0).mean() * 100.0),
        "top_discriminators": sorted(
            [r for r in stats_rows if r["roc_auc"] is not None],
            key=lambda x: x["roc_auc"],
            reverse=True,
        )[:15],
    }

    if save:
        export_cols = [
            "date", "symbol", "sector_vn", "bottom_grade", "bottom_scope",
            "close", "close_raw", "drawdown_60d_pct", "drawdown_252d_pct",
            "rsi_14", "mfi_14", "cmf_20", "vol_ratio_20d", "foreign_net_val_5d",
            "pe_pit", "pb_pit", "pb_pct_rank_3y", "roe_pct", "profit_yoy_pct",
            "vnindex_close", "mkt_pct_above_ma20", "usdvnd", "dxy", "us10y", "sbv_rate", "erp_pct",
            "insider_buy_15d", "fwd_ret_20d", "fwd_ret_60d", "fwd_ret_120d", "fwd_max_gain_60d", "fwd_max_dd_60d",
        ]
        bottoms[[c for c in export_cols if c in bottoms.columns]].to_csv(
            OUTPUTS_DIR / "bottom_events_2020_2026.csv", index=False
        )
        with open(OUTPUTS_DIR / "bottom_stats.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "summary": summary,
                    "feature_stats": stats_rows,
                    "sector_matrix": sector_df.replace({np.nan: None}).to_dict("records"),
                    "major_waves": major_waves.replace({np.nan: None}).to_dict("records"),
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        _write_bottom_report(summary, stats_rows, sector_df, major_waves)

    return {
        "bottoms": bottoms,
        "summary": summary,
        "feature_stats": stats_rows,
        "sector_matrix": sector_df,
        "major_waves": major_waves,
    }


def _fmt(val: Any, digits: int = 2) -> str:
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return "N/A"
    return f"{float(val):.{digits}f}"


def _fmt_pct(val: Any, digits: int = 1) -> str:
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return "N/A"
    return f"{float(val):+.{digits}f}%"


def _write_bottom_report(
    summary: dict[str, Any],
    stats_rows: list[dict[str, Any]],
    sector_df: pd.DataFrame,
    major_waves: pd.DataFrame,
) -> None:
    lines = [
        "# Báo Cáo Phân Tích Lịch Sử Điểm Đáy VN100 (2020–2026)",
        "",
        "## 1. Tổng Quan Mẫu Dữ Liệu Điểm Đáy",
        f"- **Tổng số điểm đáy xác nhận:** `{summary['total_bottoms']}` sự kiện trên `{summary['unique_stocks']}` cổ phiếu VN100.",
        f"- **Đáy chu kỳ lớn (`MAJOR_BOTTOM`, giảm >=25% từ đỉnh năm & hồi >=30%):** `{summary['major_bottoms']}` sự kiện.",
        f"- **Đáy đồng pha toàn thị trường (`% VN100 > MA20 < 25%`):** `{summary['market_wide_bottoms']}` sự kiện.",
        f"- **Hiệu suất trung vị sau đáy:** T+20: **`+{_fmt(summary['median_fwd_ret_20d'])}%`** | T+60: **`+{_fmt(summary['median_fwd_ret_60d'])}%`** | T+120: **`+{_fmt(summary['median_fwd_ret_120d'])}%`** | Đỉnh tối đa 60D: **`+{_fmt(summary['median_fwd_max_gain_60d'])}%`** | Rủi ro giảm thêm tối đa 60D: **`{_fmt(summary['median_fwd_max_dd_60d'])}%`**.",
        f"- **Tín hiệu thông tin nội bộ tại đáy:** `{_fmt(summary['pct_insider_buy_15d'], 1)}%` điểm đáy có tin nội bộ đăng ký mua trong 15 ngày gần nhất; `{_fmt(summary['pct_dividend_15d'], 1)}%` có sự kiện cổ tức.",
        "",
        "## 2. Top 15 Chỉ Số Phân Biệt Điểm Đáy Mạnh Nhất (ROC-AUC Đơn Biến)",
        "| Chỉ số | Nhóm | P25 (Đáy) | Trung vị (Đáy) | P75 (Đáy) | Trung vị Thị trường | ROC-AUC | p-value |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary["top_discriminators"]:
        lines.append(
            f"| {r['label']} | {r['pillar']} | {_fmt(r['p25'])} | **{_fmt(r['median'])}** | {_fmt(r['p75'])} | {_fmt(r['baseline_median'])} | **{_fmt(r['roc_auc'], 3)}** | {r['p_value']:.1e} |"
        )

    lines.extend(["", "## 3. Chi Tiết 4 Trụ Cột Chỉ Số Tại Điểm Đáy"])
    for pillar in PILLAR_FEATURES:
        sub = [r for r in stats_rows if r["pillar"] == pillar]
        if not sub:
            continue
        lines.extend([
            "",
            f"### {pillar}",
            "| Chỉ số | Số mẫu | P10 | P25 | Trung vị (Đáy) | P75 | P90 | Trung vị Baseline | AUC |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for r in sub:
            lines.append(
                f"| {r['label']} | {r['count']} | {_fmt(r['p10'])} | {_fmt(r['p25'])} | **{_fmt(r['median'])}** | {_fmt(r['p75'])} | {_fmt(r['p90'])} | {_fmt(r['baseline_median'])} | {_fmt(r['roc_auc'], 3)} |"
            )

    lines.extend([
        "",
        "## 4. Vùng Định Giá & Kỹ Thuật Đáy Theo Nhóm Ngành VN100",
        "| Ngành | Số đáy | RSI(14) TV | Drawdown 60D (%) | P/E TV | P/B TV | Xếp hạng P/B 3 năm | ROE (%) | LN sau 60D (%) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for _, r in sector_df.iterrows():
        lines.append(
            f"| {r['sector_vn']} | {int(r['n_bottoms'])} | {_fmt(r['med_rsi14'], 1)} | {_fmt(r['med_dd60'], 1)} | {_fmt(r['med_pe'])} | **{_fmt(r['med_pb'])}** | {_fmt(r['med_pb_rank_3y'])} | {_fmt(r['med_roe'], 1)} | {_fmt_pct(r['med_fwd_60d'], 1)} |"
        )

    lines.extend([
        "",
        "## 5. Các Nhịp Đáy Lớn Của Thị Trường & Bối Cảnh Vĩ Mô (2020–2026)",
        "| Tháng | Số CP tạo đáy | VN-Index | % > MA20 | USD/VND | DXY | US10Y (%) | LS NHNN (%) | ERP (%) | P/E TV | P/B TV | Hồi 60D (%) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for _, r in major_waves.iterrows():
        lines.append(
            f"| {r['ym']} | {int(r['n_stocks'])} | {_fmt(r['vnindex'], 0)} | {_fmt(r['pct_above_ma20'], 1)}% | {_fmt(r['usdvnd'], 0)} | {_fmt(r['dxy'], 1)} | {_fmt(r['us10y'])} | {_fmt(r['sbv_rate'])} | {_fmt(r['erp_pct'])} | {_fmt(r['med_pe'], 1)} | {_fmt(r['med_pb'])} | {_fmt_pct(r['med_fwd_60d'], 1)} |"
        )

    (OUTPUTS_DIR / "bottom_analysis_report.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Requirement 3: Historical Uptrend Start Analysis (True Uptrend vs Bull Trap)
# ---------------------------------------------------------------------------

def analyze_historical_uptrends(
    panel_with_fwd: pd.DataFrame,
    bottoms_df: pd.DataFrame | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Detect and profile Uptrend Start triggers vs False Breakouts across VN100 (2020-2026)."""
    p = panel_with_fwd.sort_values(["symbol", "date"]).copy()
    p["_sym_pos"] = p.groupby("symbol").cumcount()

    # Causal breakout / trend-shift trigger
    ema10_prev = p.groupby("symbol")["ema_10"].shift(1)
    sma20_prev = p.groupby("symbol")["sma_20"].shift(1)
    macd_hist_prev = p.groupby("symbol")["macd_hist"].shift(1)

    emerging_base = (p["min_dd60_30d"] <= -12.0) | (p["bb_width_pct_rank_252d"] <= 0.50)
    not_chasing = p["dist_ma50_pct"] <= 15.0
    trend_shift = (
        (p["close"] > p["sma_20"])
        & (p["ema_10"] >= p["sma_20"] * 0.995)
        & (p["ma20_slope_5d"] >= -0.25)
        & ((p["macd_hist"] > 0) | (p["macd_hist"] > macd_hist_prev))
        & ((p["close"] >= p["high_20d_prev"] * 0.99) | ((p["ema_10"] > p["sma_20"]) & (ema10_prev <= sma20_prev)))
    )
    impulse_flow = (p["ret_1d"] >= 2.5) & (p["close_pos_in_bar"] >= 0.60) & (p["vol_ratio_20d"] >= 1.30)

    max_date = p["date"].max()
    cutoff_date = max_date - pd.Timedelta(days=58)
    cand = p[(p["date"] <= cutoff_date) & emerging_base & not_chasing & trend_shift & impulse_flow].copy()
    triggers = _dedup_symbol_events(cand, min_gap_sessions=15, prefer_lowest_close=False)

    triggers["is_true_uptrend"] = triggers["fwd_hit_15_before_8"] == 1.0
    triggers["uptrend_outcome"] = np.where(
        triggers["is_true_uptrend"],
        "TRUE_UPTREND_START",
        np.where((triggers["fwd_hit_15_before_8"] == 0.0) & (triggers["fwd_max_gain_60d"] < 12.0), "FALSE_BREAKOUT", "MODERATE_UPTREND"),
    )

    # Lag in trading sessions from previous confirmed bottom of the same stock
    if bottoms_df is not None and not bottoms_df.empty:
        b_map = {sym: grp.sort_values("date")["date"].to_numpy() for sym, grp in bottoms_df.groupby("symbol")}
        lags = []
        for _, row in triggers.iterrows():
            arr = b_map.get(row["symbol"])
            if arr is None or len(arr) == 0:
                lags.append(np.nan)
                continue
            dt64 = np.datetime64(row["date"])
            idx = np.searchsorted(arr, dt64, side="right") - 1
            if idx >= 0:
                cal_days = (dt64 - arr[idx]).astype("timedelta64[D]").astype(float)
                lags.append(cal_days * 5.0 / 7.0)
            else:
                lags.append(np.nan)
        triggers["sessions_after_bottom"] = lags
    else:
        triggers["sessions_after_bottom"] = np.nan

    true_up = triggers[triggers["is_true_uptrend"]].copy()
    false_bo = triggers[~triggers["is_true_uptrend"]].copy()
    baseline = p[p["date"] <= cutoff_date].copy()

    # Stats comparing TRUE_UPTREND_START vs Baseline, plus compare_median = FALSE_BREAKOUT
    stats_vs_base = _compute_feature_stats(true_up, baseline, compare_df=false_bo)
    # Also compute AUC separating TRUE_UPTREND_START vs FALSE_BREAKOUT specifically
    trap_sep_stats = _compute_feature_stats(true_up, false_bo)
    trap_auc_map = {r["feature"]: r["roc_auc"] for r in trap_sep_stats}
    for r in stats_vs_base:
        r["auc_vs_false_breakout"] = trap_auc_map.get(r["feature"])

    sector_up = (
        triggers.groupby("sector_vn", as_index=False)
        .agg(
            n_triggers=("symbol", "count"),
            win_rate_pct=("is_true_uptrend", lambda s: s.mean() * 100.0),
            med_rs20=("rs_20d_vs_vnindex", "median"),
            med_roe=("roe_pct", "median"),
            med_profit_yoy=("profit_yoy_pct", "median"),
            med_fwd_20d=("fwd_ret_20d", "median"),
            med_fwd_60d=("fwd_ret_60d", "median"),
        )
        .sort_values("n_triggers", ascending=False)
    )

    # Regime breakdown by Market Breadth (% > MA20) & Macro USD/VND
    triggers["mkt_regime"] = pd.cut(
        triggers["mkt_pct_above_ma20"],
        bins=[-1, 25, 50, 75, 101],
        labels=["Hoảng loạn (<25% >MA20)", "Hồi phục sớm (25-50%)", "Tăng trưởng (50-75%)", "Hưng phấn (>75%)"],
    )
    regime_up = (
        triggers.groupby("mkt_regime", observed=False, as_index=False)
        .agg(
            n_triggers=("symbol", "count"),
            win_rate_pct=("is_true_uptrend", lambda s: s.mean() * 100.0),
            med_fwd_20d=("fwd_ret_20d", "median"),
            med_fwd_60d=("fwd_ret_60d", "median"),
            med_max_gain_60d=("fwd_max_gain_60d", "median"),
        )
    )

    summary = {
        "total_triggers": int(len(triggers)),
        "true_uptrends": int(len(true_up)),
        "false_breakouts": int(len(false_bo)),
        "win_rate_pct": float(triggers["is_true_uptrend"].mean() * 100.0) if len(triggers) else 0.0,
        "median_sessions_after_bottom": float(true_up["sessions_after_bottom"].median()),
        "true_med_ret_5d": float(true_up["fwd_ret_5d"].median()),
        "true_med_ret_20d": float(true_up["fwd_ret_20d"].median()),
        "true_med_ret_60d": float(true_up["fwd_ret_60d"].median()),
        "true_med_ret_120d": float(true_up["fwd_ret_120d"].median()),
        "true_med_max_gain_60d": float(true_up["fwd_max_gain_60d"].median()),
        "true_mae_p25": float(true_up["fwd_mae_before_target"].quantile(0.25)),
        "true_mae_median": float(true_up["fwd_mae_before_target"].median()),
        "false_med_ret_60d": float(false_bo["fwd_ret_60d"].median()),
        "top_trap_filters": sorted(
            [r for r in stats_vs_base if r.get("auc_vs_false_breakout") is not None],
            key=lambda x: x["auc_vs_false_breakout"],
            reverse=True,
        )[:15],
    }

    if save:
        export_cols = [
            "date", "symbol", "sector_vn", "uptrend_outcome", "is_true_uptrend", "sessions_after_bottom",
            "close", "close_raw", "ret_1d", "vol_ratio_20d", "rsi_14", "adx_14", "bb_width_pct_rank_252d",
            "rs_20d_vs_vnindex", "cmf_20", "foreign_net_val_5d", "pe_pit", "pb_pit", "roe_pct", "profit_yoy_pct",
            "vnindex_close", "mkt_pct_above_ma20", "usdvnd_chg_20d_pct", "dxy", "sbv_rate", "erp_pct",
            "fwd_ret_5d", "fwd_ret_20d", "fwd_ret_60d", "fwd_ret_120d", "fwd_max_gain_60d", "fwd_max_dd_60d",
        ]
        triggers[[c for c in export_cols if c in triggers.columns]].to_csv(
            OUTPUTS_DIR / "uptrend_events_2020_2026.csv", index=False
        )
        with open(OUTPUTS_DIR / "uptrend_stats.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "summary": summary,
                    "feature_stats": stats_vs_base,
                    "sector_matrix": sector_up.replace({np.nan: None}).to_dict("records"),
                    "regime_matrix": regime_up.astype(object).where(pd.notna(regime_up), None).to_dict("records"),
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        _write_uptrend_report(summary, stats_vs_base, sector_up, regime_up)

    return {
        "triggers": triggers,
        "true_uptrends": true_up,
        "false_breakouts": false_bo,
        "summary": summary,
        "feature_stats": stats_vs_base,
        "sector_matrix": sector_up,
        "regime_matrix": regime_up,
    }


def _write_uptrend_report(
    summary: dict[str, Any],
    stats_rows: list[dict[str, Any]],
    sector_up: pd.DataFrame,
    regime_up: pd.DataFrame,
) -> None:
    lines = [
        "# Báo Cáo Phân Tích Điểm Bắt Đầu Uptrend VN100 (2020–2026)",
        "",
        "## 1. Tổng Quan Mẫu Điểm Breakout / Khởi Phát Uptrend",
        f"- **Tổng số điểm bùng nổ đạt điều kiện kích hoạt:** `{summary['total_triggers']}` phiên.",
        f"- **Uptrend thật (`TRUE_UPTREND_START`, đạt +15% trong 60 phiên trước khi chạm cắt lỗ -8%):** `{summary['true_uptrends']}` (**Tỷ lệ thành công: `{_fmt(summary['win_rate_pct'], 1)}%`**).",
        f"- **Bẫy tăng giá (`FALSE_BREAKOUT`):** `{summary['false_breakouts']}` phiên (LN 60D trung vị: `{_fmt(summary['false_med_ret_60d'], 1)}%`).",
        f"- **Độ trễ từ Đáy gần nhất đến Điểm Bắt Đầu Uptrend:** Trung vị **`{_fmt(summary['median_sessions_after_bottom'], 0)}` phiên giao dịch**.",
        f"- **Đường cong lợi nhuận Uptrend thật:** T+5: **`+{_fmt(summary['true_med_ret_5d'])}%`** | T+20: **`+{_fmt(summary['true_med_ret_20d'])}%`** | T+60: **`+{_fmt(summary['true_med_ret_60d'])}%`** | T+120: **`+{_fmt(summary['true_med_ret_120d'])}%`** | Đỉnh 60D: **`+{_fmt(summary['true_med_max_gain_60d'])}%`**.",
        f"- **Ngưỡng rung lắc tối đa (MAE) của Uptrend thật:** Trung vị **`{_fmt(summary['true_mae_median'])}%`** | Phân vị 25% (điểm đặt Stop-Loss hợp lý): **`{_fmt(summary['true_mae_p25'])}%`**.",
        "",
        "## 2. Top 15 Bộ Lọc Phân Biệt Uptrend Thật vs Bẫy Tăng Giá (Bull Trap)",
        "| Chỉ số | Nhóm | Uptrend Thật (TV) | Bull Trap (TV) | Thị trường (TV) | AUC (Thật vs Trap) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in summary["top_trap_filters"]:
        lines.append(
            f"| {r['label']} | {r['pillar']} | **{_fmt(r['median'])}** | {_fmt(r['compare_median'])} | {_fmt(r['baseline_median'])} | **{_fmt(r['auc_vs_false_breakout'], 3)}** |"
        )

    lines.extend(["", "## 3. Chi Tiết 4 Trụ Cột Chỉ Số Tại Điểm Bắt Đầu Uptrend"])
    for pillar in PILLAR_FEATURES:
        sub = [r for r in stats_rows if r["pillar"] == pillar]
        if not sub:
            continue
        lines.extend([
            "",
            f"### {pillar}",
            "| Chỉ số | Số mẫu | P25 (Uptrend) | Trung vị (Uptrend) | P75 (Uptrend) | Trung vị Bull Trap | Trung vị Baseline | AUC vs Trap |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for r in sub:
            lines.append(
                f"| {r['label']} | {r['count']} | {_fmt(r['p25'])} | **{_fmt(r['median'])}** | {_fmt(r['p75'])} | {_fmt(r['compare_median'])} | {_fmt(r['baseline_median'])} | {_fmt(r.get('auc_vs_false_breakout'), 3)} |"
            )

    lines.extend([
        "",
        "## 4. Hiệu Suất Theo Chế Độ Độ Rộng Thị Trường (% VN100 > MA20)",
        "| Chế độ thị trường | Số tín hiệu | Tỷ lệ Uptrend Thật (%) | LN 20D (%) | LN 60D (%) | Đỉnh 60D (%) |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for _, r in regime_up.iterrows():
        lines.append(
            f"| {r['mkt_regime']} | {int(r['n_triggers'])} | **{_fmt(r['win_rate_pct'], 1)}%** | {_fmt_pct(r['med_fwd_20d'], 1)} | {_fmt_pct(r['med_fwd_60d'], 1)} | {_fmt_pct(r['med_max_gain_60d'], 1)} |"
        )

    lines.extend([
        "",
        "## 5. Hiệu Suất Uptrend Theo Nhóm Ngành VN100",
        "| Ngành | Số tín hiệu | Win Rate (%) | RS 20D vs VNI (%) | ROE (%) | Tăng trưởng LN YoY (%) | LN 60D (%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for _, r in sector_up.iterrows():
        lines.append(
            f"| {r['sector_vn']} | {int(r['n_triggers'])} | **{_fmt(r['win_rate_pct'], 1)}%** | {_fmt(r['med_rs20'], 1)} | {_fmt(r['med_roe'], 1)} | {_fmt(r['med_profit_yoy'], 1)} | {_fmt_pct(r['med_fwd_60d'], 1)} |"
        )

    (OUTPUTS_DIR / "uptrend_analysis_report.md").write_text("\n".join(lines), encoding="utf-8")
