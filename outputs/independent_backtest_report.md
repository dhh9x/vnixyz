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
| UPTREND_STRONG | 76 | 0.17 | 1.32 | 10.53 | 0.00 | 67 | 54 | 47.76 | 5.45 | -2.78 | -5.05 | 7.86 | 2.48 | 0 |
| UPTREND_MEDIUM | 517 | 1.17 | 0.00 | 0.58 | 0.00 | 514 | 146 | 55.64 | 1.20 | 2.15 | -4.34 | 9.18 | 1.31 | 0 |
| UPTREND_WEAK | 2261 | 5.12 | 0.00 | 0.97 | 0.00 | 2239 | 510 | 48.15 | 0.31 | -1.12 | -6.03 | 6.84 | 1.08 | 3 |
| BOTTOM_STRONG | 20 | 0.05 | 0.00 | 0.00 | 0.00 | 20 | 20 | 40.00 | -0.03 | -1.66 | -3.48 | 3.96 | 0.98 | 0 |
| BOTTOM_MEDIUM | 417 | 0.94 | 0.24 | 1.44 | 0.00 | 410 | 177 | 52.68 | 0.88 | 0.05 | -4.75 | 6.71 | 1.32 | 1 |
| BOTTOM_WEAK | 1649 | 3.73 | 0.00 | 1.46 | 0.00 | 1625 | 428 | 51.69 | 0.47 | 0.05 | -5.25 | 6.91 | 1.14 | 8 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 92 | 0.12 | 91 | 77 | 43.96 | +1.25 | -2.84 | -3.96 | 6.81 | 1.43 | 1.41 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1013 | 1.35 | 1010 | 239 | 57.72 | +1.69 | +1.58 | -4.52 | 7.58 | 1.61 | 1.32 |
| UPTREND | Yếu | UPTREND_WEAK | 3683 | 4.92 | 3647 | 777 | 53.44 | +0.77 | +0.30 | -5.16 | 7.39 | 1.25 | 1.08 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 27 | 0.04 | 27 | 27 | 81.48 | +4.18 | +3.17 | -2.22 | 7.62 | 7.58 | 7.58 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 464 | 0.62 | 458 | 191 | 59.39 | +1.08 | +1.52 | -3.23 | 7.81 | 1.40 | 1.24 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1615 | 2.16 | 1593 | 449 | 52.04 | +0.43 | +0.05 | -4.85 | 6.73 | 1.12 | 1.00 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 76 | 0.17 | 67 | 54 | 47.76 | +5.45 | -2.78 | -5.05 | 7.86 | 2.48 | 2.78 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 517 | 1.17 | 514 | 146 | 55.64 | +1.20 | +2.15 | -4.34 | 9.18 | 1.31 | 1.39 |
| UPTREND | Yếu | UPTREND_WEAK | 2261 | 5.12 | 2239 | 510 | 48.15 | +0.31 | -1.12 | -6.03 | 6.84 | 1.08 | 1.14 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 20 | 0.05 | 20 | 20 | 40.00 | -0.03 | -1.66 | -3.48 | 3.96 | 0.98 | 0.98 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 417 | 0.94 | 410 | 177 | 52.68 | +0.88 | +0.05 | -4.75 | 6.71 | 1.32 | 1.07 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1649 | 3.73 | 1625 | 428 | 51.69 | +0.47 | +0.05 | -5.25 | 6.91 | 1.14 | 1.28 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 76 | 53.95 | 5.21 | 2.60 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 67 | 47.76 | 5.45 | 2.48 | 1.32 | 10.53 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -11.8% | -6.19 | +0.23 | -0.13 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 20 | 40.00 | -2.42 | 0.35 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 20 | 40.00 | -0.03 | 0.98 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -0.0% | +0.00 | +2.38 | +0.63 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **717,974,387 VND** (Tổng lợi nhuận: **+43.59%** | CAGR: **+22.51%**)
- Max Drawdown: **-11.55%** | Sharpe: **1.60** | Sortino: **2.30** | Calmar: **1.95**
- Số lệnh đóng: **51** | Win Rate: **47.06%** | Profit Factor: **2.71** (excl. top-3: **1.52**) | Tỷ trọng giải ngân TB: **46.8%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -5.08 | -5.24 | -2.24 | 7 | 14.29 | 0.13 | -33.99 | -35.09 |
| 2023 | Không (IS) | +7.33 | -7.69 | 0.78 | 22 | 59.09 | 1.36 | +8.24 | +37.03 |
| 2024 | Không (IS) | +34.42 | -10.21 | 2.05 | 33 | 66.67 | 4.50 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +43.59 | -11.55 | 1.60 | 51 | 47.06 | 2.71 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+61.93%**
- Thay đổi Max Drawdown: **+29.75%** | Sharpe: **+2.00**
- Thay đổi Win Rate danh mục: **+2.48%** | Profit Factor: **+1.87**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TP_SIG_SWING_PEAK | 10 | 19.6 | 100.0 | +4.91 | +49.08 | 18.1 | -2.55 | 9.06 |
| SL_HARD_PCT | 8 | 15.7 | 0.0 | -6.79 | -54.34 | 11.6 | -7.62 | 5.62 |
| TP_SIG_CLIMAX_PEAK | 6 | 11.8 | 100.0 | +40.05 | +240.27 | 37.5 | -2.23 | 56.50 |
| SL_SIG_B_STRUCT | 5 | 9.8 | 0.0 | -2.81 | -14.05 | 12.8 | -3.61 | 3.15 |
| TP_SIG_WAVE_MA50 | 5 | 9.8 | 100.0 | +24.99 | +124.95 | 89.0 | -2.84 | 39.77 |
| SL_HARD_GAP | 4 | 7.8 | 0.0 | -10.43 | -41.74 | 3.0 | -12.67 | 0.61 |
| SL_CLOSE_PCT | 4 | 7.8 | 0.0 | -6.87 | -27.47 | 5.8 | -9.24 | 4.20 |
| SL_SIG_SUPPORT_BREAK | 4 | 7.8 | 0.0 | -4.25 | -17.00 | 5.8 | -5.06 | 2.10 |
| TIME_STOP | 2 | 3.9 | 50.0 | -0.68 | -1.36 | 25.0 | -2.46 | 3.59 |
| TP_SIG_STAGE3_SMA20 | 2 | 3.9 | 100.0 | +9.59 | +19.17 | 28.5 | -1.63 | 29.91 |
| SL_SIG_SW_FAIL | 1 | 2.0 | 0.0 | -2.78 | -2.78 | 15.0 | -5.81 | 3.84 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Construction & Materials | 5 | 20.0 | -3.45 | -17.23 | 0.10 | 60.0 |
| Retail | 2 | 0.0 | -6.34 | -12.68 | 0.00 | 100.0 |
| Industrial Goods & Services | 4 | 50.0 | -2.81 | -11.22 | 0.53 | 50.0 |
| Utilities | 1 | 0.0 | -4.57 | -4.57 | 0.00 | 100.0 |
| Personal & Household Goods | 1 | 100.0 | +11.28 | +11.28 | 999.00 | 0.0 |
| Real Estate | 9 | 33.3 | +3.27 | +29.47 | 1.98 | 66.7 |
| Food & Beverage | 6 | 50.0 | +10.25 | +61.51 | 5.85 | 50.0 |
| Oil & Gas | 1 | 100.0 | +65.99 | +65.99 | 999.00 | 0.0 |
| Banks | 16 | 62.5 | +4.20 | +67.13 | 2.90 | 37.5 |
| Financial Services | 6 | 50.0 | +14.18 | +85.06 | 4.84 | 50.0 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | BOTTOM_STRONG | 6 | 66.7 | +2.07 | +12.40 | 3.36 | 33.3 |
| 2025 | UPTREND_STRONG | 27 | 44.4 | +7.39 | +199.47 | 2.90 | 55.6 |
| 2026 | BOTTOM_STRONG | 8 | 37.5 | -0.17 | -1.32 | 0.93 | 50.0 |
| 2026 | UPTREND_STRONG | 10 | 50.0 | +6.42 | +64.20 | 3.04 | 50.0 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 76 | 67 | 88.2 | 1 (1.3%) | 8 (10.5%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 517 | 514 | 99.4 | 0 (0.0%) | 3 (0.6%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 2261 | 2239 | 99.0 | 0 (0.0%) | 22 (1.0%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 20 | 20 | 100.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 417 | 410 | 98.3 | 1 (0.2%) | 6 (1.4%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 1649 | 1625 | 98.5 | 0 (0.0%) | 24 (1.5%) | 0 (0.0%) | 0 |
