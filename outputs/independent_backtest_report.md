# Báo Cáo Kiểm Toán Độc Lập Hệ Thống VN100 (HOSE T+2.5)

## 1. Cấu Hình Kiểm Toán & Quy Tắc Thực Thi Thực Tế
- Khoảng thời gian chính (OOS): **2025-01-01** đến **2026-10-15**
- Chế độ khớp lệnh: `next_open` | Quản trị thoát lệnh: `trade_plan_trailing`
- Vốn ban đầu: **500,000,000 VND** | Tối đa **6** vị thế | Tối đa **2** mã/ngành
- Chi phí giao dịch: Mua 0.15% + Bán/Thuế 0.25% + Trượt giá 0.075%/chiều = **0.55%** khứ hồi
- Thanh khoản tối thiểu: ADTV 20 phiên >= **3.0 tỷ VND** | Chu kỳ T+2.5: giữ tối thiểu **3** phiên, tối đa **35** phiên
- Giá tính PnL dùng **giá đã điều chỉnh cổ tức/chia tách**, còn khóa trần/sàn đối chiếu bằng **giá raw (`open_raw`, `high_raw`, `low_raw`, `ceiling_price`, `floor_price`)**.

## 2. Kết Quả Từng Nhóm Tín Hiệu (`signal_audit`)

| Tín hiệu | Số TH | TH/ngày | Bỏ trần (%) | Bỏ gap (%) | Kém thanh khoản (%) | Lệnh chạy | Cooldown | Win Rate (%) | Net TB (%) | Trung vị (%) | MAE (%) | MFE (%) | Profit Factor | Bị nhốt sàn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 96 | 0.22 | 1.04 | 9.38 | 0.00 | 86 | 68 | 45.35 | 5.18 | -3.37 | -4.99 | 6.99 | 2.45 | 0 |
| UPTREND_MEDIUM | 827 | 1.87 | 0.00 | 0.24 | 0.00 | 825 | 195 | 54.55 | 1.03 | 1.55 | -4.22 | 8.22 | 1.27 | 1 |
| UPTREND_WEAK | 2739 | 6.20 | 0.00 | 0.88 | 0.00 | 2715 | 576 | 48.29 | 0.43 | -0.95 | -5.80 | 6.56 | 1.11 | 4 |
| BOTTOM_STRONG | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_MEDIUM | 437 | 0.99 | 0.23 | 1.37 | 0.00 | 430 | 178 | 52.09 | 0.80 | 0.05 | -4.70 | 6.66 | 1.29 | 1 |
| BOTTOM_WEAK | 1649 | 3.73 | 0.00 | 1.46 | 0.00 | 1625 | 428 | 51.69 | 0.47 | 0.05 | -5.25 | 6.91 | 1.14 | 8 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 114 | 0.15 | 113 | 97 | 44.25 | +1.50 | -3.29 | -3.96 | 6.98 | 1.52 | 1.52 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1525 | 2.04 | 1521 | 305 | 58.32 | +1.71 | +1.69 | -4.35 | 7.68 | 1.64 | 1.41 |
| UPTREND | Yếu | UPTREND_WEAK | 4327 | 5.78 | 4299 | 836 | 51.66 | +0.52 | +0.05 | -5.26 | 6.94 | 1.16 | 1.03 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 0 | 0.00 | 0 | 0 | 0.00 | +0.00 | +0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 492 | 0.66 | 486 | 193 | 60.70 | +1.24 | +1.65 | -3.20 | 7.91 | 1.47 | 1.27 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1614 | 2.16 | 1592 | 449 | 52.01 | +0.42 | +0.05 | -4.85 | 6.73 | 1.12 | 1.00 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 96 | 0.22 | 86 | 68 | 45.35 | +5.18 | -3.37 | -4.99 | 6.99 | 2.45 | 2.47 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 827 | 1.87 | 825 | 195 | 54.55 | +1.03 | +1.55 | -4.22 | 8.22 | 1.27 | 1.37 |
| UPTREND | Yếu | UPTREND_WEAK | 2739 | 6.20 | 2715 | 576 | 48.29 | +0.43 | -0.95 | -5.80 | 6.56 | 1.11 | 1.10 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 0 | 0.00 | 0 | 0 | 0.00 | +0.00 | +0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 437 | 0.99 | 430 | 178 | 52.09 | +0.80 | +0.05 | -4.70 | 6.66 | 1.29 | 1.09 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1649 | 3.73 | 1625 | 428 | 51.69 | +0.47 | +0.05 | -5.25 | 6.91 | 1.14 | 1.28 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 96 | 52.08 | 4.59 | 2.37 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 86 | 45.35 | 5.18 | 2.45 | 1.04 | 9.38 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -10.4% | -6.73 | +0.59 | +0.08 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -100.0% | +0.00 | +0.00 | +0.00 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **763,247,215 VND** (Tổng lợi nhuận: **+52.65%** | CAGR: **+26.78%**)
- Max Drawdown: **-7.27%** | Sharpe: **2.02** | Sortino: **3.07** | Calmar: **3.69**
- Số lệnh đóng: **39** | Win Rate: **51.28%** | Profit Factor: **3.70** (excl. top-3: **1.80**) | Tỷ trọng giải ngân TB: **43.2%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -6.71 | -6.72 | -2.90 | 7 | 0.00 | 0.00 | -33.99 | -35.09 |
| 2023 | Không (IS) | +5.07 | -6.88 | 0.61 | 19 | 52.63 | 1.00 | +8.24 | +37.03 |
| 2024 | Không (IS) | +19.42 | -9.33 | 1.52 | 24 | 50.00 | 2.60 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +52.65 | -7.27 | 2.02 | 39 | 51.28 | 3.70 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+70.98%**
- Thay đổi Max Drawdown: **+34.03%** | Sharpe: **+2.43**
- Thay đổi Win Rate danh mục: **+6.70%** | Profit Factor: **+2.86**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| SL_SIG_SUPPORT_BREAK | 7 | 17.9 | 0.0 | -4.11 | -28.77 | 7.7 | -4.96 | 2.14 |
| TP_SIG_SWING_PEAK | 7 | 17.9 | 100.0 | +2.55 | +17.87 | 20.1 | -2.03 | 8.18 |
| SL_HARD_PCT | 6 | 15.4 | 0.0 | -6.60 | -39.62 | 8.7 | -7.40 | 3.86 |
| TP_SIG_WAVE_MA50 | 5 | 12.8 | 100.0 | +30.31 | +151.55 | 97.8 | -2.83 | 46.37 |
| TP_SIG_CLIMAX_PEAK | 5 | 12.8 | 100.0 | +43.56 | +217.80 | 33.2 | -1.90 | 62.26 |
| SL_HARD_GAP | 3 | 7.7 | 0.0 | -11.35 | -34.05 | 3.0 | -13.95 | 0.63 |
| TP_SIG_STAGE3_SMA20 | 3 | 7.7 | 100.0 | +11.10 | +33.29 | 31.0 | -2.53 | 30.72 |
| SL_CLOSE_PCT | 1 | 2.6 | 0.0 | -6.93 | -6.93 | 3.0 | -11.89 | 4.91 |
| SL_SIG_SW_FAIL | 1 | 2.6 | 0.0 | -2.78 | -2.78 | 15.0 | -5.81 | 3.84 |
| TIME_STOP | 1 | 2.6 | 0.0 | -1.52 | -1.52 | 35.0 | -6.10 | 4.39 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Industrial Goods & Services | 2 | 50.0 | -7.59 | -15.19 | 0.09 | 50.0 |
| Retail | 2 | 0.0 | -6.34 | -12.68 | 0.00 | 100.0 |
| Utilities | 2 | 0.0 | -5.44 | -10.88 | 0.00 | 100.0 |
| Construction & Materials | 5 | 40.0 | -0.07 | -0.34 | 0.98 | 60.0 |
| Personal & Household Goods | 1 | 100.0 | +11.28 | +11.28 | 999.00 | 0.0 |
| Banks | 14 | 64.3 | +3.10 | +43.45 | 2.52 | 28.6 |
| Real Estate | 7 | 42.9 | +6.69 | +46.85 | 3.76 | 57.1 |
| Oil & Gas | 1 | 100.0 | +65.99 | +65.99 | 999.00 | 0.0 |
| Food & Beverage | 2 | 50.0 | +43.59 | +87.19 | 25.50 | 50.0 |
| Financial Services | 3 | 66.7 | +30.40 | +91.19 | 12.42 | 33.3 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | UPTREND_STRONG | 27 | 55.6 | +9.29 | +250.86 | 4.39 | 40.7 |
| 2026 | UPTREND_STRONG | 12 | 41.7 | +4.67 | +55.99 | 2.41 | 58.3 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 96 | 86 | 89.6 | 1 (1.0%) | 9 (9.4%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 827 | 825 | 99.8 | 0 (0.0%) | 2 (0.2%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 2739 | 2715 | 99.1 | 0 (0.0%) | 24 (0.9%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 0 | 0 | 0.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 437 | 430 | 98.4 | 1 (0.2%) | 6 (1.4%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 1649 | 1625 | 98.5 | 0 (0.0%) | 24 (1.5%) | 0 (0.0%) | 0 |
