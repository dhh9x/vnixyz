# Báo Cáo Kiểm Toán Toàn Diện Chỉ Báo — VN100 Bottom & Uptrend Radar

**Ngày kiểm toán:** `2026-12-07` | **Phạm vi dữ liệu:** `data/feature_panel_2020_2026.parquet` (`162,415` dòng × `199` cột, `100` mã VN100, `2020-01-02 -> 2026-12-04`) và đối chiếu trực tiếp với SSI iBoard / SSI Financial Indicator / Vietcap VCI.

---

## 1. Chỉ Báo Cơ Bản (Point-in-Time Fundamentals — `data_fetcher.py`, `indicators.py`)

| Hạng mục | Công thức / Nguồn chuẩn | Lỗi cũ đã phát hiện | Khắc phục & Kiểm chứng |
|---|---|---|---|
| **LNST quý (`q_profit`, `q_profit_bn`) & TTM (`ttm_profit`)** | `isa22` VCI (**LNST cổ đông công ty mẹ**), fallback `netProfit`/`profit` SSI/`isa20` | Gộp cổ đông thiểu số (`profit`/`isa20`) làm lệch nặng `GEX`, `PAN`, `CII`, `FPT`, `PC1`, `HDG`, `NLG`; 14 mã thiếu quý SSI | Phủ **100/100** mã (`2026-12-04`), khớp `eps * shares` SSI ở mức trung vị sai lệch `7.3e-7%`; `FPT` Q3/2026 `profit_yoy_pct = +11.84%` |
| **Vốn chủ sở hữu (`equity_est`)** | `bsa78 - bsa210` VCI (**VCSH công ty mẹ**), fallback `bv * sharesOutstanding` | Dùng `asset * (1 - debtAsset)` gộp lợi ích cổ đông thiểu số (`bsa210`) | Khớp `bv * shares` SSI ở mức trung vị sai lệch `1.2e-13%` |
| **Doanh thu (`q_revenue`, `ttm_revenue`)** | `revenue` SSI, lấp từ VCI theo ngành (`isa3` DN/CK, `isb38` Ngân hàng, `isi64` Bảo hiểm) | `MCH`, `MSN` khuyết `ttm_revenue` & `ttm_profit`; 14 mã khuyết YoY | Lấp đủ **100/100** mã trên lưới quý liên tục (`yearReport * 4 + lengthReport - 1`) để không trượt lag `shift(4)` |
| **P/E & P/B Point-in-Time (`pe_pit`, `pb_pit`)** | `close_raw / eps_eff` (ưu tiên) -> `mkt_cap / ttm_profit`; `close_raw / bv_eff` -> `mkt_cap / equity_est` | (1) Nhân đôi `adj_ratio` làm `TCB` vọt `+43%`; (2) Sụt gãy `-31%` qua ngày GDKHQ chia tách giữa kỳ BCTC (`VCB 2025-03-12`: `15.63 -> 10.77`); (3) Nguy cơ dùng cột `pe`/`pb` quý mới nhất theo `marketCap` hiện tại | Tính nhân quả `unabsorbed_split = raw_split / unsettled_shares_jump` (chỉ áp dụng khi nhảy `>= 6%` và chưa phản ánh vào `sharesOutstanding`), đồng thời **chặn fallback `pe`/`pb` trên quý mới nhất**. `VCB` `2025-03-11 -> 03-12` mượt (`15.63 -> 16.10`, P/B `2.84 -> 2.93`); `2026-12-04` khớp SSI **0/100 mã lệch > 1%** (`max diff = 0.000000%`) |
| **Bẫy giá trị & Cảnh báo (`fund_warning`)** | Kiểm tra `q_profit <= 0` hoặc (`profit_yoy_pct <= -40%` & `profit_qoq_pct <= -25%`); winsorize `profit_yoy_clean` `[-80%, +120%]` | `PNJ` Q2/Q3 lỗ (`-257 tỷ` Q3) nhưng `ttm_profit > 0` nên `P/E 3.56, P/B 0.46` đánh lừa; `VTP` (`P/B 3.69`), `GAS` (`2.37`) bị gắn nhãn `"vùng rẻ 3 năm"` | Chặn `STRONG_*` & hạ trần điểm khi lỗ quý gần nhất (`PNJ`: `NEUTRAL`, `⚠ Quý gần nhất lỗ (-257 tỷ)`); phân tách nhãn `"Định giá rẻ P/B ..."` (`pb <= 1.5` & `q_profit > 0`) vs `"P/B X.XX (vùng thấp 3 năm của mã)"` (`pb > 1.5`) |

---

## 2. Chỉ Báo Kỹ Thuật (Technical Indicators — `vn100/indicators.py`)

Tất cả tính trên chuỗi giá điều chỉnh chia tách (`close`, `open`, `high`, `low`) với cửa sổ thuần quá khứ:
- **RSI Wilder (`rsi_14`, `rsi_7`):** `ewm(alpha=1/period, adjust=False, min_periods=period)` — chuẩn Wilder, phạm vi `[0, 100]`, phiên `2026-12-04` nằm trong `[11.5, 71.0]` (trung vị `41.9`).
- **ATR & ADX (`atr_14`, `atr_14_pct`, `adx_14`, `plus_di_14`, `minus_di_14`):** True Range chuẩn Wilder (`max(H-L, |H-C_prev|, |L-C_prev|)`), `alpha=1/14`; `atr_14_pct = atr_14 / close * 100` (`%`, trung vị `2.81%`).
- **MACD (`macd`, `macd_signal`, `macd_hist`, `macd_hist_pct`):** EMA(12) - EMA(26), Signal EMA(9); `macd_hist_pct = macd_hist / close * 100` (bất biến theo bước giá/chia tách).
- **Bollinger Bands (`bb_pct_b`, `bb_width`, `bb_width_pct_rank_252d`):** `SMA20 ± 2 * std20`, rank 252 phiên thuần quá khứ.
- **Độ rộng & Kháng cự nhân quả (`high_20d_prev`, `low_20d_prev`):** dùng `.shift(1).rolling(20)` — không rò rỉ bar hiện tại vào ngưỡng breakout/stop.
- **Sức mạnh tương đối (`rs_20d_vs_vnindex`, `rs_60d_vs_vnindex`):** `ret_20d - vnindex_ret_20d` (điểm phần trăm `%`), khớp đơn vị giữa historical panel và live scanner.

---

## 3. Dòng Tiền, Độ Rộng Thị Trường & Vĩ Mô (`indicators.py`, `realtime_scanner.py`)

| Chỉ báo | Đơn vị & Công thức | Đối chiếu Lịch sử vs Live SSI iBoard (`2026-12-04`) | Kết luận |
|---|---|---|---|
| **Khối ngoại (`foreign_net_val_1d`, `5d`, `20d`)** | Tỷ VND (`(buyForeignValue - sellForeignValue) / 1e9`) | Kiểm tra mẫu `ACB` (`+22.761 tỷ`), `ANV` (`+5.115 tỷ`), `BAF` (`+0.429 tỷ`), `BID` (`+19.778 tỷ`), `BMP` (`-0.196 tỷ`) — **khớp tuyệt đối từng đồng** giữa `daily_stocks.parquet` và live SSI | **Đạt (100% đồng bộ đơn vị)** |
| **Thanh khoản & Volume (`vol_ratio_20d`, `pocket_pivot_flag`)** | `v_eff / vol_ma20_prev` (`v.shift(1).rolling(20)`), live nhân hệ số phóng chiếu phiên `compute_intraday_volume_projection` | `pocket_pivot_flag` so `v_eff` với `max_down_vol_10d` đã `.shift(1)` | **Đạt (thuần nhân quả)** |
| **MFI(14), CMF(20), OBV (`mfi_14`, `cmf_20`, `obv_slope_10d`)** | `MFI` `[0, 100]`, `CMF` `[-1, 1]`, `OBV slope` chuẩn hóa theo `10 * vol_ma20` | Không phụ thuộc bậc giá thô; phạm vi thực tế `2026-12-04`: `MFI` `8.8..91.3`, `CMF` `-0.60..+0.85` | **Đạt** |
| **Cung cầu sổ lệnh (`order_imbalance_pct`)** | `(bid_vol - ask_vol) / (bid_vol + ask_vol) * 100` (`%`) | Live lấy từ `best1..3BidVol/OfferVol` trên SSI iBoard | **Đạt** |
| **Độ rộng & Vĩ mô (`mkt_pct_above_ma20/50`, `erp_pct`)** | `%` cổ phiếu VN100 `> SMA`; `erp_pct = (100 / mkt_median_pe) - sbv_rate` (`%`) | `mkt_median_pe = 10.01`, `mkt_median_ey = 9.99%`, `sbv_rate = 4.50%` -> `erp_pct = 5.49%` (khớp đơn vị `%`) | **Đạt** |

---

## 4. Kiểm Chứng Độc Lập & Unit Tests
- `python -m unittest tests/test_independent_backtest.py tests/test_pipeline.py -v`: **23/23 PASS** (bao gồm `test_i_split_cliff_invariance`, `test_j_value_trap_guard_q_profit_negative`, `test_01_zero_lookahead_bias`).
- `python backtest_audit.py` (OOS `2025-01-01 -> 2026-10-15`, `next_open`, `0.55% RT`, `500M VND`): `FinalNAV = 552,595,879` (**`+10.52%`**, PF **`1.34`**, Win **`52.0%`**, MaxDD **`-12.90%`**, Sharpe **`0.61`**).
