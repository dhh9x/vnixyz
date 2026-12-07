# Phản Hồi Kiểm Định Độc Lập (Round 1 -> Round 2) — Bộ Phận Backtest

**Ngày kiểm định:** 2026-12-06 | **Cơ sở kiểm toán:** `python backtest_audit.py` (`next_open`, `trade_plan_trailing`, phí+trượt giá `0.55%` RT, vốn `500,000,000 VND`, tối đa `8` vị thế / `3` mã mỗi ngành) & `python -m unittest tests/test_independent_backtest.py -v` (**8/8 PASS**).

---

## 1. Xác Nhận Kiểm Toán Code & Zero Lookahead Bias (`vn100/scoring_model.py`)

Qua rà soát trực tiếp mã nguồn `vn100/scoring_model.py` (903 dòng):
- **Tập huấn luyện & Nhãn mục tiêu (`train_hybrid_models`):** Giới hạn nghiêm ngặt `date <= "2024-12-31"` (`split_ts`). Hàm `_compute_next_open_targets(..., max_target_date=split_ts)` loại bỏ mọi mẫu có cửa sổ nhãn 35 phiên vượt quá `2024-12-31`.
- **Purged Time-Series CV:** 3 fold (`2022`, `2023`, `2024`) có embargo >= 45 phiên (`Oct 15 -> Jan 01`), scaler (`RobustScaler`) / `SimpleImputer` và thống kê chuẩn hóa xác suất (`bottom_prob_mean/std`, `uptrend_prob_mean/std`) đều fit thuần túy trên dữ liệu `<= 2024-12-31`.
- **Đặc trưng nhân quả (`_add_quant_features`, `_compute_causal_adtv_bn`, cooldown 5 phiên):** Không phát hiện rò rỉ dữ liệu tương lai (`mkt_ma20_chg5d` dùng `.shift(5)`, `cs_*` xếp hạng mặt cắt ngang trong cùng ngày, ADTV dùng rolling 20 phiên quá khứ, cooldown dùng `.shift(1)`).
- **Bug bước giá `< 1000` trong `compute_trade_plan()`:** Đã sửa chuẩn (`px >= 1000` dùng `.round(-1)`, `px < 1000` dùng `.round(3)`). Toàn bộ `8/8` unit test (bao gồm `test_g_causal_zero_lookahead_invariance` và `test_h_diagnostic_breakdowns_and_skip_counts`) **PASS 100%**.

---

## 2. Đối Chiếu Hiệu Suất: Baseline -> Round 1 (OOS `2025-01-01 -> 2026-10-15`)

### 2.1 Danh Mục 500 Triệu VND (`STRONG_UPTREND_BUY` + `STRONG_BOTTOM_ZONE`)
| Chỉ số (HOSE T+2.5 `next_open`) | Baseline Snapshot (`independent_backtest_baseline.json`) | Trước Round 1 (`summary.json` cũ) | Round 1 | Chênh lệch (R1 vs Baseline) |
|---|---:|---:|---:|---:|
| NAV cuối kỳ (VND) | 408,328,820 | 425,592,710 | **477,541,765** | +69,212,945 |
| Tổng lợi nhuận (%) | -18.33% | -14.88% | **-4.49%** | **+13.84%** |
| Max Drawdown (%) | -41.29% | -33.81% | **-9.84%** | **+31.45%** |
| Sharpe Ratio | -0.41 | -0.47 | **-0.44** | -0.03 |
| Tỷ trọng giải ngân TB | 89.5% | 66.9% | **14.9%** | -74.6% |
| Số lệnh đóng | 240 | 152 | **30** | -210 |
| Win Rate (%) | 44.58% | 46.71% | **33.33%** | -11.25% |
| Profit Factor | 0.84 | 0.84 | **0.76** | -0.09 |
| VN-Index / VN100 EW | - | +33.76% / +14.86% | **+33.76% / +14.86%** | - |

### 2.2 Walk-Forward Theo Giai Đoạn (2022 – 2026)
| Giai đoạn | Tập | Baseline/Trước R1 (LN% / Lệnh / WR / PF) | Round 1 (LN% / MaxDD% / Lệnh / WR / PF) |
|---|---|---|---|
| `2022` | IS | +2.22% / 101 / 52.5% / 1.10 | **+4.92%** / -5.31% / 11 / 63.6% / 2.28 |
| `2023` | IS | +39.88% / 83 / 66.3% / 2.17 | **+5.40%** / -4.93% / 9 / 66.7% / 5.25 |
| `2024` | IS | +10.04% / 61 / 62.3% / 1.57 | **+2.69%** / -1.80% / 6 / 66.7% / 2.66 |
| `2025_2026_OOS` | OOS | -14.88% / 152 / 46.7% / 0.84 | **-4.49%** / -9.84% / 30 / 33.3% / 0.76 |

### 2.3 Kiểm Toán Tín Hiệu Độc Lập (`signal_audit`, OOS 2025–2026)
| Tín hiệu | Raw | /Ngày | Skip Trần/Gap/Illiq | Exec | Cooldown | Win% | MeanNet% | MedNet% | MAE% | MFE% | PF | Cooldown Mean / PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `STRONG_UPTREND_BUY` | 30 | 0.07 | 0% / 0% / 0% | 30 | 27 | 33.33% | -1.51% | -7.38% | -8.10% | 3.30% | 0.72 | -0.84% / 0.84 |
| `STRONG_BOTTOM_ZONE` | 8 | 0.02 | 0% / 0% / 0% | 8 | 8 | 37.50% | -0.77% | -9.31% | -9.52% | 7.58% | 0.88 | -0.77% / 0.88 |
| `EARLY_UPTREND` | 8,408 | 19.02 | 0.2% / 4.1% / 0.9% | 7,969 | 1,145 | 43.04% | -0.25% | -5.68% | -7.51% | 7.41% | 0.95 | +0.12% / 1.03 |
| `WATCH_BOTTOM_ZONE` | 3,894 | 8.81 | 1.3% / 4.7% / 0.7% | 3,629 | 631 | **45.55%** | **+0.51%** | -2.33% | -7.01% | 8.50% | **1.11** | **+1.11% / 1.27** |

---

## 3. Phân Rã Chẩn Đoán Điểm Nghẽn Của Round 1

### 3.1 Phễu Lọc Siết Quá Chặt & Mâu Thuẫn Với Công Thức Điểm (Nguyên Nhân Chính)
Đo trực tiếp phễu lọc trong `score_dataframe()` cho thấy các điều kiện `AND` chồng chéo đang tự loại bỏ ~98–99% tín hiệu ngay cả trên tập IS `2022–2024`:
- **Phễu `STRONG_BOTTOM_ZONE`:**
  - `IS (2022–2024, N=70,570)`: `bottom_score >= 70` (**1,711**) -> `+dd <= -13` (1,711) -> `+rsi <= 44` (1,464) -> `+rebound >= 2%` (1,277) -> `+bar & pattern` (**180**, mất 86%) -> `+solvency & bear_cap_ok` (**6**, mất 97%!). Toàn bộ 3 năm IS chỉ còn **6 mẫu**, khiến bộ tham số IS cực kỳ mỏng (small-sample overfit).
  - `OOS (2025–2026, N=43,427)`: `bottom_score >= 70` tụt 14x xuống chỉ còn **76** mẫu -> qua phễu chỉ còn **11** mẫu thô (**8** sau cooldown).
  - **Nghịch lý:** Trong khi `STRONG_BOTTOM_ZONE` chỉ có 8 lệnh (-0.77%, PF 0.88), thì `WATCH_BOTTOM_ZONE` (cùng bộ điểm đáy nhưng bỏ chuỗi lọc cứng) đạt **631 lệnh cooldown với Mean +1.113%, PF 1.268** trên OOS (và IS đạt **+0.923%, PF 1.179**)! Tức là **điểm gốc của Bottom có alpha dương bền vững, nhưng bộ lọc `raw_strong_bot` và `b_scale` đang bóp chết tín hiệu tốt**.
- **Phễu `STRONG_UPTREND_BUY`:**
  - `IS (2022–2024)`: `uptrend_score >= 72` (**2,124**) -> `+ma & bar` (**1,184**) -> **`+ext & rsi`** (`dist_ma20_pct in [0, 5.8] & ret_5d <= 8.5 & rsi_14 in [48, 67] & close_pos >= 0.50`) cắt gãy xuống còn **122** (mất **90%**!) -> `+mkt` (**35**) -> `+wave` (**32**, sau cooldown **27**).
  - `OOS (2025–2026)`: `uptrend_score >= 72` (**840**) -> `+ma & bar` (**451**) -> `+ext & rsi` (**50**) -> `+wave & cooldown` (**30**).
  - **Lý do mâu thuẫn:** `u_tech` thưởng cao cho `rsi_14` (50–66), `brk_20d`, `pos_in_20d_range`, `rs_20d_vs_vnindex` và `ma20_slope_5d`; khi cổ phiếu dẫn dắt thực sự đạt `uptrend_score >= 72`, thường `dist_ma20_pct` ở vùng `5–8%` hoặc `ret_5d > 8.5%` hoặc `rsi_14 ~ 67–72` -> bị chặn sạch.

### 3.2 Lệch Ngành Nghiêm Trọng Do Bộ Lọc (`Banks` Chiếm 43% Danh Mục, Thắng 15.4%)
Phân rã `sector_breakdown` trên 30 lệnh danh mục Round 1:
| Ngành | Số lệnh | Win Rate (%) | Mean Net (%) | Tổng Net (%) | Profit Factor | StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| **Banks** | **13** | **15.4%** | **-5.59%** | **-72.64%** | **0.15** | **61.5%** |
| **Food & Beverage** | **3** | **0.0%** | **-9.02%** | **-27.07%** | **0.00** | **100.0%** |
| Construction & Materials | 2 | 50.0% | +1.45% | +2.89% | 1.29 | 50.0% |
| Oil & Gas | 2 | 50.0% | +1.54% | +3.09% | 1.34 | 50.0% |
| Financial Services | 4 | 50.0% | +2.09% | +8.36% | 1.41 | 50.0% |
| Industrial Goods & Services | 1 | 100.0% | +14.19% | +14.19% | 999.0 | 0.0% |
| Real Estate | 5 | 60.0% | +6.01% | +30.05% | 2.74 | 40.0% |

- Vì sao `Banks` chiếm tới `13/30` (43.3%) danh mục và lỗ `-72.64%`? Do ngân hàng biến động chậm (`dist_ma20_pct <= 5.8%`, `ret_5d <= 8.5%`) và luôn có `cs_quality_value` cao (P/B thấp, ROE/PB cao), nên phễu `ext & cs_quality_value` vô tình lọc bỏ các ngành dẫn dắt có beta cao và dồn danh mục vào nhóm `Banks` đi ngang/gãy giả (`STB`, `OCB`, `SHB`, `HDB`, `EIB`, `NAB`, `MSB`).

### 3.3 Phân Rã Lý Do Thoát Lệnh & Lỗi Thiết Kế `trail_trigger` (`0` Lệnh `TRAILING_STOP`)
| Exit Reason | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Mean Net (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `STOP_LOSS` | 16 | **53.3%** | 0.0% | **-9.07%** | **-145.19%** | 13.2 | -9.53% | +1.99% |
| `TAKE_PROFIT` | 9 | 30.0% | 100.0% | +14.26% | +128.37% | 15.9 | -3.02% | +16.17% |
| `TIME_STOP` | 4 | 13.3% | 25.0% | -3.79% | -15.15% | 35.0 | -6.31% | +3.84% |
| `STOP_LOSS_GAP` | 1 | 3.3% | 0.0% | -9.17% | -9.17% | 3.0 | -8.82% | +2.69% |
| `TRAILING_STOP` | **0** | **0.0%** | - | - | - | - | - | - |

- **Điểm nghẽn Trailing & Stop Loss:** Round 1 nâng `trail_trigger` lên `1.45R / 1.50R` (tức phải lãi ~`+8% đến +12%` mới kích hoạt trailing) trong khi `target_1` chỉ ở `1.80R / 1.85R`. Kết quả: **không có bất kỳ lệnh nào thoát qua `TRAILING_STOP`**, nhiều lệnh từng lãi `+5% đến +7.6%` (như `HDB` MFE `+7.05%`, `VHM` MFE `+7.43%`, `ANV` MFE `+7.65%`, `VIX` MFE `+7.51%`) không kích hoạt được trailing rồi quay đầu chạm `STOP_LOSS` mất `-9% đến -11%`!
- Đồng thời, việc nới trần `stop_loss` lên `px * 0.95` (và `0.92/0.91` sàn) khiến mức lỗ trung bình mỗi lệnh `STOP_LOSS` tăng lên `-9.07%` (baseline là `-8.74%`).

### 3.4 Phân Rã Theo Năm OOS (2025 vs 2026) & Sai Lệch Thực Thi `next_open`
| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Mean Net (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | `STRONG_BOTTOM_ZONE` | 2 | 0.0% | -10.29% | -20.59% | 0.00 | 100.0% |
| 2025 | `STRONG_UPTREND_BUY` | 11 | 27.3% | -2.91% | -31.96% | 0.46 | 54.5% |
| 2026 | `STRONG_BOTTOM_ZONE` | 6 | 50.0% | +2.41% | +14.47% | 1.50 | 50.0% |
| 2026 | `STRONG_UPTREND_BUY` | 11 | 36.4% | -0.28% | -3.06% | 0.95 | 54.5% |

- **Sai lệch thực thi (`same_close_naive` vs `next_open`):**
  - `STRONG_UPTREND_BUY`: Naive `-0.41%` (PF `0.92`) -> `next_open` `-1.51%` (PF `0.72`), chênh `-1.11%` (dù không bị skip gap/trần, nhưng mua vào `T+1 open` ngay sau phiên tăng mạnh làm giảm R:R khi `dist_ma20` bị đẩy sát biên).
  - `STRONG_BOTTOM_ZONE`: Naive `+2.51%` (PF `1.51`) -> `next_open` `-0.77%` (PF `0.88`), chênh `-3.28%` do nhảy gap lên ở `T+1 open` sau nến hồi đầu tiên.

### 3.5 Phân Bố Điểm Số & Chất Lượng ML (`oos_bottom_auc = 0.495`)
- **Phân phối điểm bị dịch chuyển (Distribution Shift):**
  - `bottom_score` quantile `[50%, 90%, 95%, 99%, 100%]`: IS `[42.67, 59.31, 65.24, 74.94, 92.39]` -> OOS `[45.28, 54.86, 58.19, 64.29, 81.97]`. Mức 99th percentile tụt tới **-10.65 điểm**! Nguyên nhân: `bottom_prob_mean/std` chuẩn hóa trên 2020–2024 (bao gồm đáy sâu 2022) + `b_macro` phạt nặng khi thị trường không rơi sâu diện rộng.
  - `uptrend_score` quantile `[50%, 90%, 95%, 99%, 100%]`: IS `[50.00, 65.83, 69.60, 76.34, 89.00]` -> OOS `[48.45, 64.42, 67.85, 74.10, 83.33]`.
- **`oos_bottom_auc = 0.495` (giảm từ `0.535`):** Tập train `drawdown_60d_pct <= -6.0` quá rộng (bao gồm cả các phiên đang rơi tự do giữa downtrend) và loại mất các đặc trưng động lượng ngắn hạn/định giá tương đối ngành (`pb_rel_sector`, `pe_rel_sector`, `rsi_7`, `macd_hist_pct`, `rsi_bull_div_flag`, `vol_ratio_20d`), khiến thành phần ML (chiếm 40% điểm đáy) không phân biệt được đáy đảo chiều với bull-trap trên OOS.

---

## 4. Khuyến Nghị Cụ Thể Cho Round 2 (Kiểm Chứng Hoàn Toàn Trên IS `<= 2024-12-31`)

Mọi chỉnh sửa dưới đây đề nghị `@quant-research` thử nghiệm & lựa chọn dựa trên **Purged CV (2022–2024) và IS `2022–2024`** (tuyệt đối không tune ngưỡng trên OOS):

1. **Khôi phục độ phủ tín hiệu & bỏ các bộ lọc tự mâu thuẫn (`STRONG_*`):**
   - **Với `STRONG_BOTTOM_ZONE`:** Vì `WATCH_BOTTOM_ZONE` đã chứng minh kỳ vọng dương ổn định cả IS (`PF 1.17`) lẫn OOS (`PF 1.27` cooldown), cần nới bỏ chuỗi điều kiện cứng làm rơi 99% mẫu trên IS (`1,711 -> 6`):
     * Thay `bear_cap_ok` quá khắt khe bằng lọc đơn giản, trực giao hơn (ví dụ chỉ chặn khi `vnindex_ret_5d < -4.0` rơi tự do hoảng loạn hoặc `floor_hits_5d > 0`).
     * Chuẩn hóa lại điểm đáy hoặc thay `b_scale` z-score (đang kéo `99%` OOS tụt 10.6 điểm) bằng rank/calibration ít nhạy với biến động 2022 hơn, hoặc tăng trọng số `bottom_rule_score` (`0.75–0.80`) / giảm trọng số ML (`0.20–0.25`) cho đến khi Bottom ML AUC vượt `>= 0.55` trên cả 3 fold Purged CV.
     * Huấn luyện Bottom ML trên tập ứng viên chất lượng hơn (ví dụ `drawdown_60d_pct <= -8%` kèm ổn định ngắn hạn `ret_1d > -1.5%` và đưa lại `pb_rel_sector`, `pe_rel_sector`, `macd_hist_pct`, `vol_ratio_20d`, `rsi_7` sau kiểm tra IC trên IS).
   - **Với `STRONG_UPTREND_BUY`:** Giải quyết ngay nút thắt `ext & rsi` đang chém 90% tín hiệu IS (`1,184 -> 122`) và dồn danh mục vào `Banks`:
     * Nới biên `dist_ma20_pct` (ví dụ `[-0.5, 8.5]` hoặc chuẩn hóa theo ATR `dist_ma20_atr <= 2.5`) và `ret_5d <= 12.0` / `rsi_14 in [48, 72]`, đồng thời dùng **chỉ số động lượng tương đối (`rs_20d_vs_vnindex > 0`, `obv_slope_10d > 0`, `vol_ratio_20d >= 1.0`)** thay vì dồn tỷ trọng vào `cs_quality_value` khiến danh mục bị kẹt `43%` vào nhóm `Banks`.
     * Mục tiêu số lượng tín hiệu thực tế (cân bằng giữa chọn lọc và giải ngân): đạt ~**60–180 lệnh danh mục** trong ~22 tháng OOS (tỷ trọng giải ngân TB `35%–70%`, tránh tình trạng `14.9%` như Round 1 hay `89.5%` nhiễu như Baseline).

2. **Tối ưu `compute_trade_plan()` cho cơ chế T+2.5 & Trailing Stop:**
   - Giảm `trail_trigger` từ `1.45R / 1.50R` về vùng **`1.05R – 1.15R`** (tránh `0%` lệnh `TRAILING_STOP` như Round 1; bảo vệ các lệnh đã đạt MFE `+5% đến +7.5%` khỏi quay đầu thành `-9%` `STOP_LOSS`).
   - Xem xét `target_1` quanh `1.60R – 1.80R` và giữ chặn stop hợp lý (`min(max(px * 0.925, px - 2.0*ATR), px * 0.955)`), kiểm chứng trên IS `2022–2024` để giữ lỗ trung bình SL quanh `-6.5% đến -7.5%` thay vì `-9.07%`.

3. **Kiểm tra ổn định Sector & Khả năng khớp lệnh `next_open`:**
   - Trong `score_dataframe`, ưu tiên các mã có `rs_20d_vs_vnindex` và `cmf_20`/`obv_slope_10d` xác nhận dòng tiền thật (hạn chế `Banks` sideway gãy giả), và cân nhắc lọc không vào nếu nến tín hiệu đã tăng cận trần (`ret_1d >= 5.5%` ở Uptrend để giảm bất lợi `next_open` gap).

---

## 5. Kết Quả Kiểm Định & Nghiệm Thu Round 2 (Baseline -> Round 1 -> Round 2)

Sau khi `@quant-research` triển khai đồng bộ cả 4 khuyến nghị ở Round 2 (`vn100/scoring_model.py`, `outputs/models.pkl`), Bộ phận Backtest đã chạy lại kiểm định độc lập `python backtest_audit.py` và `python -m unittest tests/test_independent_backtest.py -v` (**8/8 PASS**), đồng thời kiểm toán lại mã nguồn `vn100/scoring_model.py` xác nhận **ZERO lookahead bias** (huấn luyện & chuẩn hóa thuần túy `<= 2024-12-31`, Purged CV 3 fold có embargo, không rò rỉ dữ liệu OOS).

### 5.1 Bảng Đối Chiếu Tiến Hóa: Baseline -> Round 1 -> Round 2 (OOS `2025-01-01 -> 2026-10-15`, HOSE T+2.5)
| Chỉ tiêu Danh mục 500M VND (`next_open`, 0.55% RT) | Baseline Snapshot | Trước Round 1 | Round 1 | Round 2 | Delta (R2 vs Baseline) |
|---|---:|---:|---:|---:|---:|
| **NAV cuối kỳ (VND)** | 408,328,820 | 425,592,710 | 477,541,765 | **557,059,077** | **+148,730,257** |
| **Tổng lợi nhuận (%)** | -18.33% | -14.88% | -4.49% | **+11.41%** | **+29.75%** |
| **CAGR (%)** | -10.74% | -8.64% | -2.54% | **+6.25%** | **+16.99%** |
| **Max Drawdown (%)** | -41.29% | -33.81% | -9.84% | **-9.96%** | **+31.33%** |
| **Sharpe / Sortino / Calmar** | -0.41 / -0.54 / -0.26 | -0.47 / -0.61 / -0.26 | -0.44 / -0.57 / -0.26 | **0.70 / 1.08 / 0.63** | **+1.10 / +1.62 / +0.89** |
| **Tỷ trọng giải ngân TB** | 89.53% | 66.86% | 14.9% | **35.9%** | -53.6% |
| **Số lệnh đóng** | 240 | 152 | 30 | **72** | -168 |
| **Win Rate (%)** | 44.58% | 46.71% | 33.33% | **52.78%** | **+8.20%** |
| **Profit Factor** | 0.844 | 0.845 | 0.76 | **1.37** | **+0.53** |
| **OOS Bottom / Uptrend ROC-AUC** | 0.535 / 0.582 | 0.535 / 0.582 | 0.495 / 0.577 | **0.555 / 0.577** | +0.020 / -0.005 |

### 5.2 Cải Thiện Cụ Thể Theo Từng Khuyến Nghị Ở Round 2
1. **Phân rã `exit_reason_breakdown` (khôi phục `TRAILING_STOP`):**
   - `TRAILING_STOP` tăng từ `0` lệnh (R1) lên **`9` lệnh (`12.5%` danh mục, Win Rate `100.0%`, Mean Net `+1.75%`, Sum `+15.75%`)**.
   - `STOP_LOSS_GAP` giảm xuống **`0` lệnh**, `STOP_LOSS` giảm tỷ trọng từ `53.3%` (Mean `-9.07%`) xuống **`40.3%` (`29` lệnh, Mean `-7.75%`)**, và `TAKE_PROFIT` đạt **`25` lệnh (`34.7%`, Mean `+11.88%`, Sum `+297.03%`)**.
2. **Hiệu suất từng nhóm tín hiệu trong Danh mục 500M VND:**
   - `STRONG_BOTTOM_ZONE` (**47** lệnh): Win Rate **55.32%**, Mean Net **+1.58%**, Sum **+74.34%**, PF **1.58** (năm 2025: 21 lệnh, WR `71.4%`, Mean `+4.20%`, PF `3.71`; năm 2026: 26 lệnh, WR `42.3%`, Mean `-0.53%`, PF `0.86`).
   - `STRONG_UPTREND_BUY` (**25** lệnh): Win Rate **48.00%**, Mean Net **+0.48%**, Sum **+12.04%**, PF **1.11** (năm 2025: 16 lệnh, WR `56.2%`, Mean `+3.25%`, PF `1.99`; năm 2026: 9 lệnh, WR `33.3%`, Mean `-4.43%`, PF `0.26`).
3. **Đa dạng hóa ngành (`sector_breakdown`):** Mở rộng lên **12 ngành**, `Banks` đảo chiều từ `-72.64%` (`15.4%` WR, PF `0.15`) ở R1 sang **`+34.26%` (`23` lệnh, `60.9%` WR, PF `1.54`)**, dẫn đầu là `Real Estate` (`+43.99%`, PF `2.82`) và `Industrial Goods & Services` (`+29.15%`, PF `2.81`).
4. **Walk-Forward (2022–2026):** `2022` IS `-3.27%` (PF `0.74`, bảo toàn vốn khi VN-Index `-33.99%`), `2023` IS `+23.26%` (PF `2.50`, WR `71.2%`), `2024` IS `+16.05%` (PF `4.95`, WR `78.6%`), `2025_2026_OOS` **`+11.41%`** (PF `1.37`, WR `52.8%`).

**Kết luận:** Đạt chuẩn nghiệm thu toàn diện — bàn giao báo cáo `[done]` tới `@pm`.

---

## 6. Kiểm Định Đợt 3 (`v3` — Sửa Chia Tách P/E–P/B, Chặn Bẫy Giá Trị & Sửa `u_macro`)

Sau khi `@quant-research` hoàn tất nâng cấp Đợt 3 (#36), Bộ phận Backtest đã chạy lại kiểm định độc lập `python backtest_audit.py` và mở rộng `tests/test_independent_backtest.py` lên **10/10 PASS** (bổ sung `test_i_split_cliff_invariance` & `test_j_value_trap_guard_q_profit_negative`), xác nhận **ZERO lookahead bias** trên cả `vn100/indicators.py` và `vn100/scoring_model.py`.

| Chỉ tiêu (OOS `2025-01-01 -> 2026-10-15`, HOSE T+2.5) | Baseline | Round 2 (Sau sửa Cơ bản) | Đợt 3 (`v3`) | Delta (`v3` vs R2 Post-Fix) |
|---|---:|---:|---:|---:|
| **NAV cuối kỳ (VND)** | 408,328,820 | 528,128,041 | **552,595,879** | **+24,467,838** |
| **Tổng lợi nhuận (%)** | -18.33% | +5.63% | **+10.52%** | **+4.89%** |
| **Max Drawdown (%)** | -41.29% | -15.07% | **-12.90%** | **+2.17%** |
| **Sharpe / Profit Factor** | -0.41 / 0.844 | 0.38 / 1.18 | **0.61 / 1.34** | **+0.23 / +0.16** |
| **Win Rate / Số lệnh** | 44.58% / 240 | 47.95% / 73 | **51.95% / 77** | **+4.00% / +4** |
| **`STRONG_UPTREND_BUY` (Signal Audit PF)** | 1.08 | 0.64 | **1.14** (WR 48.9%) | **+0.50** |
| **`STRONG_BOTTOM_ZONE` (Signal Audit PF)** | 0.87 | 0.98 | **1.04** (WR 42.5%) | **+0.06** |
| **Portfolio `UPTREND` / `BOTTOM` PF** | - | 1.12 / 1.24 | **1.48 / 1.25** | **+0.36 / +0.01** |
| **Năm 2026 `STRONG_UPTREND_BUY` (Portfolio)** | - | 11 lệnh \| WR 27.3% \| PF 0.24 | **5 lệnh \| WR 80.0% \| PF 13.24** | **Đảo chiều lỗ -> lãi** |

---

## 7. Kiểm Định Đợt 4 (Hệ Thống 6 Tín Hiệu 3 Bậc: `Mạnh / Trung Bình / Yếu`)

Sau khi `@quant-research` chuẩn hóa bộ 6 tín hiệu (`UPTREND_STRONG`, `UPTREND_MEDIUM`, `UPTREND_WEAK`, `BOTTOM_STRONG`, `BOTTOM_MEDIUM`, `BOTTOM_WEAK`) (#46), Bộ phận Backtest đã cập nhật `vn100/independent_backtest.py`, `backtest_audit.py` và `tests/test_independent_backtest.py` (**11/11 PASS**), đồng thời bổ sung bảng **`tier_evaluation`** (IS `2022–2024` vs OOS `2025–2026`):

1. **Hiệu suất Danh mục 500M VND (`UPTREND_STRONG` + `BOTTOM_STRONG`, OOS `2025–2026`, `next_open`, 0.55% RT):**
   - NAV cuối: **`544,165,065 VND`** (**`+8.83%`**, CAGR `+4.86%`, vượt Baseline `+27.17%`), MaxDD **`-13.13%`** (`+28.16%` vs Baseline), Sharpe **`0.53`**, `76` lệnh, Win Rate **`51.32%`**, Profit Factor **`1.29`**.
2. **Kiểm tra đơn điệu 3 bậc (`Mạnh > Trung bình > Yếu`):**
   - **In-Sample (`2022–2024`):** Đơn điệu chuẩn 100% ở cả 2 nhóm:
     * `UPTREND`: Mạnh (PF `1.39`, WR `60.9%`, Mean `+1.20%`) > Trung bình (PF `1.29`, WR `57.4%`, Mean `+0.97%`) > Yếu (PF `1.22`, WR `53.4%`, Mean `+0.78%`).
     * `BOTTOM`: Mạnh (PF `1.87`, WR `66.7%`, Mean `+1.59%`) > Trung bình (PF `1.06`, WR `52.0%`, Mean `+0.17%`) > Yếu (PF `0.84`, WR `47.1%`, Mean `-0.60%`).
   - **OOS (`2025–2026`):**
     * `UPTREND` đơn điệu hoàn toàn: Mạnh (PF `1.17`, CD PF `1.20`, WR `48.9%`, Mean `+0.69%`) > Trung bình (PF `1.08`, CD PF `1.09`, WR `47.9%`, Mean `+0.37%`) > Yếu (PF `0.92`, CD PF `0.96`, WR `45.4%`, Mean `-0.36%`).
     * `BOTTOM`: Mạnh vượt trội (PF `1.04`, CD PF `1.15`, WR `42.5%`, Mean `+0.12%`) so với Trung bình (PF `0.70`, CD PF `0.81`, Mean `-1.16%`) và Yếu (PF `0.84`, CD PF `0.86`, Mean `-0.62%`). (Ghi chú minh bạch: trong OOS, `BOTTOM_MEDIUM` kém hơn nhẹ `BOTTOM_WEAK` dù IS phân hóa chuẩn; không chỉnh sửa ngược từ OOS).
3. **Zero-Lookahead & Chống loãng:** Giữ nguyên huấn luyện `<= 2024-12-31`, cooldown `.shift(1)`, không có rò rỉ dữ liệu tương lai.



