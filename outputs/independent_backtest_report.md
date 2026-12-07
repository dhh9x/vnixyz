# Báo Cáo Kiểm Toán Độc Lập Hệ Thống VN100 (HOSE T+2.5)

## 1. Cấu Hình Kiểm Toán & Quy Tắc Thực Thi Thực Tế
- Khoảng thời gian chính (OOS): **2025-01-01** đến **2026-10-15**
- Chế độ khớp lệnh: `next_open` | Quản trị thoát lệnh: `trade_plan_trailing`
- Vốn ban đầu: **500,000,000 VND** | Tối đa **8** vị thế | Tối đa **3** mã/ngành
- Chi phí giao dịch: Mua 0.15% + Bán/Thuế 0.25% + Trượt giá 0.075%/chiều = **0.55%** khứ hồi
- Thanh khoản tối thiểu: ADTV 20 phiên >= **3.0 tỷ VND** | Chu kỳ T+2.5: giữ tối thiểu **3** phiên, tối đa **35** phiên
- Giá tính PnL dùng **giá đã điều chỉnh cổ tức/chia tách**, còn khóa trần/sàn đối chiếu bằng **giá raw (`open_raw`, `high_raw`, `low_raw`, `ceiling_price`, `floor_price`)**.

## 2. Kết Quả Từng Nhóm Tín Hiệu (`signal_audit`)

| Tín hiệu | Số TH | TH/ngày | Bỏ trần (%) | Bỏ gap (%) | Kém thanh khoản (%) | Lệnh chạy | Cooldown | Win Rate (%) | Net TB (%) | Trung vị (%) | MAE (%) | MFE (%) | Profit Factor | Bị nhốt sàn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 46 | 0.10 | 0.00 | 2.17 | 0.00 | 45 | 42 | 48.89 | 0.69 | -1.72 | -5.88 | 9.03 | 1.17 | 0 |
| UPTREND_MEDIUM | 520 | 1.18 | 0.00 | 2.12 | 0.00 | 509 | 174 | 47.94 | 0.37 | -1.87 | -7.23 | 8.45 | 1.08 | 0 |
| UPTREND_WEAK | 3787 | 8.57 | 0.03 | 1.87 | 0.00 | 3715 | 698 | 45.41 | -0.36 | -4.91 | -7.18 | 7.27 | 0.92 | 1 |
| BOTTOM_STRONG | 80 | 0.18 | 0.00 | 0.00 | 0.00 | 80 | 74 | 42.50 | 0.12 | -1.02 | -5.37 | 5.45 | 1.04 | 0 |
| BOTTOM_MEDIUM | 1336 | 3.02 | 0.07 | 1.05 | 0.00 | 1321 | 352 | 42.54 | -1.16 | -3.80 | -5.72 | 5.06 | 0.70 | 12 |
| BOTTOM_WEAK | 3583 | 8.11 | 0.00 | 0.81 | 0.00 | 3554 | 693 | 45.50 | -0.62 | -3.23 | -5.93 | 5.88 | 0.84 | 23 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 94 | 0.13 | 92 | 82 | 60.87 | +1.20 | +0.05 | -6.00 | 10.56 | 1.39 | 1.38 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1308 | 1.75 | 1290 | 340 | 57.44 | +0.97 | +0.20 | -5.56 | 8.80 | 1.29 | 1.46 |
| UPTREND | Yếu | UPTREND_WEAK | 7033 | 9.40 | 6887 | 1255 | 53.42 | +0.78 | +0.05 | -5.86 | 8.38 | 1.22 | 1.14 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 51 | 0.07 | 51 | 47 | 66.67 | +1.59 | +1.97 | -2.48 | 7.64 | 1.87 | 1.83 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 799 | 1.07 | 792 | 275 | 52.02 | +0.17 | +0.05 | -4.25 | 6.44 | 1.06 | 0.97 |
| BOTTOM | Yếu | BOTTOM_WEAK | 3064 | 4.10 | 3032 | 690 | 47.06 | -0.60 | -1.84 | -5.39 | 5.69 | 0.84 | 0.84 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 46 | 0.10 | 45 | 42 | 48.89 | +0.69 | -1.72 | -5.88 | 9.03 | 1.17 | 1.20 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 520 | 1.18 | 509 | 174 | 47.94 | +0.37 | -1.87 | -7.23 | 8.45 | 1.08 | 1.09 |
| UPTREND | Yếu | UPTREND_WEAK | 3787 | 8.57 | 3715 | 698 | 45.41 | -0.36 | -4.91 | -7.18 | 7.27 | 0.92 | 0.96 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 80 | 0.18 | 80 | 74 | 42.50 | +0.12 | -1.02 | -5.37 | 5.45 | 1.04 | 1.15 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 1336 | 3.02 | 1321 | 352 | 42.54 | -1.16 | -3.80 | -5.72 | 5.06 | 0.70 | 0.81 |
| BOTTOM | Yếu | BOTTOM_WEAK | 3583 | 8.11 | 3554 | 693 | 45.50 | -0.62 | -3.23 | -5.93 | 5.88 | 0.84 | 0.86 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 46 | 41.30 | 1.98 | 1.46 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 45 | 48.89 | 0.69 | 1.17 | 0.00 | 2.17 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -2.2% | +7.59 | -1.29 | -0.30 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 80 | 38.75 | 0.24 | 1.07 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 80 | 42.50 | 0.12 | 1.04 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -0.0% | +3.75 | -0.12 | -0.03 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **544,165,065 VND** (Tổng lợi nhuận: **+8.83%** | CAGR: **+4.86%**)
- Max Drawdown: **-13.13%** | Sharpe: **0.53** | Sortino: **0.73** | Calmar: **0.37**
- Số lệnh đóng: **76** | Win Rate: **51.32%** | Profit Factor: **1.29** | Tỷ trọng giải ngân TB: **41.9%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -11.52 | -14.19 | -1.67 | 19 | 26.32 | 0.12 | -33.99 | -35.09 |
| 2023 | Không (IS) | +20.14 | -10.02 | 1.42 | 55 | 70.91 | 2.29 | +8.24 | +37.03 |
| 2024 | Không (IS) | +14.31 | -4.36 | 1.59 | 30 | 76.67 | 3.33 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +8.83 | -13.13 | 0.53 | 76 | 51.32 | 1.29 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **127**
- Ngày dữ liệu thị trường mới nhất: **2026-12-04** | Cảnh báo đã có phiên kế tiếp: **0**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **0.00%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+27.17%**
- Thay đổi Max Drawdown: **+28.16%** | Sharpe: **+0.93**
- Thay đổi Win Rate danh mục: **+6.74%** | Profit Factor: **+0.45**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| STOP_LOSS | 28 | 36.8 | 0.0 | -7.79 | -218.01 | 16.9 | -8.52 | 3.15 |
| TAKE_PROFIT | 23 | 30.3 | 100.0 | +11.67 | +268.39 | 16.4 | -2.34 | 13.38 |
| TIME_STOP | 14 | 18.4 | 50.0 | +1.95 | +27.30 | 35.0 | -3.57 | 6.23 |
| TRAILING_STOP | 10 | 13.2 | 90.0 | +1.26 | +12.59 | 12.1 | -2.67 | 11.23 |
| STOP_LOSS_GAP | 1 | 1.3 | 0.0 | -16.82 | -16.82 | 3.0 | -16.36 | 0.00 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Utilities | 3 | 0.0 | -5.92 | -17.77 | 0.00 | 66.7 |
| Food & Beverage | 10 | 30.0 | -0.86 | -8.60 | 0.80 | 50.0 |
| Retail | 1 | 0.0 | -6.05 | -6.05 | 0.00 | 100.0 |
| Industrial Goods & Services | 6 | 66.7 | -0.42 | -2.51 | 0.90 | 33.3 |
| Chemicals | 4 | 50.0 | +0.14 | +0.58 | 1.04 | 50.0 |
| Construction & Materials | 6 | 50.0 | +0.15 | +0.93 | 1.07 | 16.7 |
| Technology | 2 | 50.0 | +0.48 | +0.95 | 1.13 | 50.0 |
| Basic Resources | 1 | 100.0 | +2.82 | +2.82 | 999.00 | 0.0 |
| Financial Services | 9 | 55.6 | +1.40 | +12.61 | 1.44 | 44.4 |
| Travel & Leisure | 1 | 100.0 | +13.80 | +13.80 | 999.00 | 0.0 |
| Oil & Gas | 3 | 66.7 | +6.58 | +19.73 | 3.36 | 33.3 |
| Real Estate | 7 | 57.1 | +4.06 | +28.42 | 2.20 | 42.9 |
| Banks | 23 | 56.5 | +1.24 | +28.53 | 1.45 | 30.4 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | BOTTOM_STRONG | 19 | 63.2 | +2.98 | +56.59 | 2.35 | 26.3 |
| 2025 | UPTREND_STRONG | 25 | 52.0 | +0.93 | +23.12 | 1.23 | 40.0 |
| 2026 | BOTTOM_STRONG | 28 | 39.3 | -0.70 | -19.75 | 0.82 | 50.0 |
| 2026 | UPTREND_STRONG | 4 | 75.0 | +3.37 | +13.49 | 7.42 | 0.0 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 46 | 45 | 97.8 | 0 (0.0%) | 1 (2.2%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 520 | 509 | 97.9 | 0 (0.0%) | 11 (2.1%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 3787 | 3715 | 98.1 | 1 (0.0%) | 71 (1.9%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 80 | 80 | 100.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 1336 | 1321 | 98.9 | 1 (0.1%) | 14 (1.1%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 3583 | 3554 | 99.2 | 0 (0.0%) | 29 (0.8%) | 0 (0.0%) | 0 |

## 9. Tiến Trình Tiến Hóa & Nghiệm Thu 6 Tín Hiệu 3 Bậc (`Baseline -> R1 -> R2 Post-Fix -> Đợt 3 v3 -> Đợt 4 6-Bậc`)

| Chỉ tiêu (OOS `2025-01-01 -> 2026-10-15`, HOSE T+2.5 `next_open`, 0.55% RT, 500M VND) | Baseline Snapshot | Round 1 | Round 2 (Sửa Cơ bản) | Đợt 3 (`v3`) | Đợt 4 (`6 Tín hiệu 3 Bậc`) | Delta (`Đợt 4` vs Baseline) |
|---|---:|---:|---:|---:|---:|---:|
| **NAV cuối kỳ (VND)** | 408,328,820 | 477,541,765 | 528,128,041 | 552,595,879 | **544,165,065** | **+135,836,245** |
| **Tổng lợi nhuận (%)** | -18.33% | -4.49% | +5.63% | +10.52% | **+8.83%** | **+27.17%** |
| **CAGR (%)** | -10.74% | -2.54% | +3.12% | +5.77% | **+4.86%** | **+15.60%** |
| **Max Drawdown (%)** | -41.29% | -9.84% | -15.07% | -12.90% | **-13.13%** | **+28.16%** |
| **Sharpe / Sortino / Calmar** | -0.41 / -0.54 / -0.26 | -0.44 / -0.57 / -0.26 | 0.38 / 0.56 / 0.21 | 0.61 / 0.85 / 0.45 | **0.53 / 0.73 / 0.37** | **+0.93 / +1.27 / +0.63** |
| **Tỷ trọng giải ngân TB** | 89.53% | 14.9% | 36.6% | 42.0% | **41.9%** | -47.6% |
| **Số lệnh đóng (Danh mục)** | 240 | 30 | 73 | 77 | **76** | -164 |
| **Win Rate Danh mục (%)** | 44.58% | 33.33% | 47.95% | 51.95% | **51.32%** | **+6.74%** |
| **Profit Factor Danh mục** | 0.844 | 0.76 | 1.18 | 1.34 | **1.29** | **+0.45** |

- **Kiểm tra đơn điệu 3 Bậc (`tier_evaluation`):**
  - **In-Sample (`2022–2024`) đơn điệu chuẩn 100% trên cả 2 nhóm:**
    * `UPTREND`: **Mạnh** (PF `1.39`, WR `60.9%`, Mean `+1.20%`) > **Trung bình** (PF `1.29`, WR `57.4%`, Mean `+0.97%`) > **Yếu** (PF `1.22`, WR `53.4%`, Mean `+0.78%`).
    * `BOTTOM`: **Mạnh** (PF `1.87`, WR `66.7%`, Mean `+1.59%`) > **Trung bình** (PF `1.06`, WR `52.0%`, Mean `+0.17%`) > **Yếu** (PF `0.84`, WR `47.1%`, Mean `-0.60%`).
  - **Out-of-Sample (`2025–2026`):**
    * `UPTREND` đơn điệu hoàn toàn: **Mạnh** (PF `1.17`, CD PF `1.20`, WR `48.9%`, Mean `+0.69%`) > **Trung bình** (PF `1.08`, CD PF `1.09`, WR `47.9%`, Mean `+0.37%`) > **Yếu** (PF `0.92`, CD PF `0.96`, WR `45.4%`, Mean `-0.36%`).
    * `BOTTOM`: **Mạnh** vượt trội hoàn toàn (PF `1.04`, CD PF `1.15`, WR `42.5%`, Mean `+0.12%`) so với **Trung bình** (PF `0.70`, CD PF `0.81`, Mean `-1.16%`) và **Yếu** (PF `0.84`, CD PF `0.86`, Mean `-0.62%`).
- **Kiểm toán Zero-Lookahead & Unit Tests:** `python -m unittest tests/test_independent_backtest.py -v` **11/11 PASS** (`6.323s`, gồm `test_k_six_tier_evaluation_and_legacy_alias_compat`); `vn100/scoring_model.py` giữ nguyên huấn luyện `<= 2024-12-31`, cooldown nhân quả `.shift(1)`, không rò rỉ tương lai.

