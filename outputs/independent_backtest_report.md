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
| UPTREND_STRONG | 74 | 0.17 | 1.35 | 10.81 | 0.00 | 65 | 53 | 44.62 | 5.27 | -3.69 | -5.16 | 7.20 | 2.33 | 0 |
| UPTREND_MEDIUM | 548 | 1.24 | 0.00 | 0.55 | 0.00 | 545 | 162 | 52.84 | 0.78 | 0.88 | -4.61 | 8.46 | 1.19 | 0 |
| UPTREND_WEAK | 2298 | 5.20 | 0.00 | 1.13 | 0.00 | 2272 | 520 | 47.49 | 0.06 | -1.75 | -6.06 | 6.70 | 1.01 | 3 |
| BOTTOM_STRONG | 22 | 0.05 | 0.00 | 0.00 | 0.00 | 22 | 22 | 36.36 | -0.30 | -1.31 | -3.45 | 3.99 | 0.85 | 0 |
| BOTTOM_MEDIUM | 431 | 0.98 | 0.23 | 1.62 | 0.00 | 423 | 173 | 52.96 | 0.96 | 0.25 | -4.75 | 6.60 | 1.35 | 1 |
| BOTTOM_WEAK | 1621 | 3.67 | 0.00 | 1.48 | 0.00 | 1597 | 418 | 51.91 | 0.57 | 0.05 | -5.22 | 7.00 | 1.18 | 7 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 96 | 0.13 | 95 | 81 | 45.26 | +1.76 | -2.84 | -4.06 | 6.89 | 1.60 | 1.47 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1090 | 1.46 | 1087 | 250 | 60.17 | +2.19 | +2.14 | -4.31 | 8.33 | 1.85 | 1.55 |
| UPTREND | Yếu | UPTREND_WEAK | 3583 | 4.79 | 3549 | 783 | 54.38 | +0.98 | +0.51 | -4.95 | 7.54 | 1.32 | 1.13 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 20 | 0.03 | 20 | 20 | 80.00 | +4.00 | +4.23 | -2.05 | 7.20 | 7.71 | 7.71 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 470 | 0.63 | 465 | 190 | 62.58 | +1.60 | +1.98 | -3.07 | 8.11 | 1.65 | 1.49 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1599 | 2.14 | 1575 | 454 | 52.06 | +0.41 | +0.05 | -4.87 | 6.73 | 1.12 | 1.03 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 74 | 0.17 | 65 | 53 | 44.62 | +5.27 | -3.69 | -5.16 | 7.20 | 2.33 | 2.60 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 548 | 1.24 | 545 | 162 | 52.84 | +0.78 | +0.88 | -4.61 | 8.46 | 1.19 | 1.25 |
| UPTREND | Yếu | UPTREND_WEAK | 2298 | 5.20 | 2272 | 520 | 47.49 | +0.06 | -1.75 | -6.06 | 6.70 | 1.01 | 1.08 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 22 | 0.05 | 22 | 22 | 36.36 | -0.30 | -1.31 | -3.45 | 3.99 | 0.85 | 0.85 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 431 | 0.98 | 423 | 173 | 52.96 | +0.96 | +0.25 | -4.75 | 6.60 | 1.35 | 1.11 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1621 | 3.67 | 1597 | 418 | 51.91 | +0.57 | +0.05 | -5.22 | 7.00 | 1.18 | 1.32 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 74 | 54.05 | 5.00 | 2.47 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 65 | 44.62 | 5.27 | 2.33 | 1.35 | 10.81 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -12.2% | -9.43 | +0.27 | -0.14 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 22 | 36.36 | -2.29 | 0.39 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 22 | 36.36 | -0.30 | 0.85 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -0.0% | +0.00 | +1.99 | +0.46 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **685,658,831 VND** (Tổng lợi nhuận: **+37.13%** | CAGR: **+19.38%**)
- Max Drawdown: **-11.55%** | Sharpe: **1.40** | Sortino: **2.00** | Calmar: **1.68**
- Số lệnh đóng: **52** | Win Rate: **40.38%** | Profit Factor: **2.42** | Tỷ trọng giải ngân TB: **47.5%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -5.11 | -5.12 | -2.27 | 7 | 14.29 | 0.13 | -33.99 | -35.09 |
| 2023 | Không (IS) | +7.38 | -7.36 | 0.86 | 18 | 55.56 | 1.43 | +8.24 | +37.03 |
| 2024 | Không (IS) | +28.16 | -11.63 | 1.74 | 37 | 59.46 | 3.03 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +37.13 | -11.55 | 1.40 | 52 | 40.38 | 2.42 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+55.47%**
- Thay đổi Max Drawdown: **+29.75%** | Sharpe: **+1.81**
- Thay đổi Win Rate danh mục: **-4.20%** | Profit Factor: **+1.57**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| SL_HARD_PCT | 8 | 15.4 | 0.0 | -6.79 | -54.34 | 11.6 | -7.62 | 5.62 |
| TP_SIG_SWING_PEAK | 8 | 15.4 | 100.0 | +4.92 | +39.32 | 17.4 | -2.38 | 8.94 |
| SL_SIG_B_STRUCT | 6 | 11.5 | 0.0 | -3.00 | -17.99 | 15.8 | -3.65 | 3.18 |
| TP_SIG_CLIMAX_PEAK | 6 | 11.5 | 100.0 | +40.05 | +240.27 | 37.5 | -2.23 | 56.50 |
| SL_CLOSE_PCT | 5 | 9.6 | 0.0 | -6.77 | -33.84 | 6.2 | -8.89 | 3.36 |
| SL_SIG_SUPPORT_BREAK | 5 | 9.6 | 0.0 | -4.13 | -20.66 | 8.8 | -4.75 | 2.86 |
| TP_SIG_WAVE_MA50 | 5 | 9.6 | 100.0 | +24.99 | +124.95 | 89.0 | -2.84 | 39.77 |
| SL_HARD_GAP | 4 | 7.7 | 0.0 | -10.43 | -41.74 | 3.0 | -12.67 | 0.61 |
| TIME_STOP | 2 | 3.9 | 0.0 | -2.04 | -4.09 | 25.0 | -2.71 | 3.62 |
| TP_SIG_STAGE3_SMA20 | 2 | 3.9 | 100.0 | +9.59 | +19.17 | 28.5 | -1.63 | 29.91 |
| SL_SIG_SW_FAIL | 1 | 1.9 | 0.0 | -2.78 | -2.78 | 15.0 | -5.81 | 3.84 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Construction & Materials | 5 | 20.0 | -3.45 | -17.23 | 0.10 | 60.0 |
| Retail | 2 | 0.0 | -6.34 | -12.68 | 0.00 | 100.0 |
| Industrial Goods & Services | 4 | 50.0 | -2.93 | -11.72 | 0.51 | 50.0 |
| Utilities | 2 | 0.0 | -4.41 | -8.82 | 0.00 | 100.0 |
| Personal & Household Goods | 1 | 100.0 | +11.28 | +11.28 | 999.00 | 0.0 |
| Real Estate | 9 | 33.3 | +3.27 | +29.47 | 1.98 | 66.7 |
| Banks | 16 | 43.8 | +2.84 | +45.42 | 1.99 | 50.0 |
| Food & Beverage | 6 | 50.0 | +10.25 | +61.51 | 5.85 | 50.0 |
| Oil & Gas | 1 | 100.0 | +65.99 | +65.99 | 999.00 | 0.0 |
| Financial Services | 6 | 50.0 | +14.18 | +85.06 | 4.84 | 50.0 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | BOTTOM_STRONG | 6 | 50.0 | +0.75 | +4.51 | 1.40 | 50.0 |
| 2025 | UPTREND_STRONG | 27 | 44.4 | +7.37 | +198.97 | 2.90 | 55.6 |
| 2026 | BOTTOM_STRONG | 9 | 22.2 | -1.21 | -10.93 | 0.55 | 55.6 |
| 2026 | UPTREND_STRONG | 10 | 40.0 | +5.57 | +55.73 | 2.58 | 60.0 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 74 | 65 | 87.8 | 1 (1.4%) | 8 (10.8%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 548 | 545 | 99.5 | 0 (0.0%) | 3 (0.6%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 2298 | 2272 | 98.9 | 0 (0.0%) | 26 (1.1%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 22 | 22 | 100.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 431 | 423 | 98.1 | 1 (0.2%) | 7 (1.6%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 1621 | 1597 | 98.5 | 0 (0.0%) | 24 (1.5%) | 0 (0.0%) | 0 |
