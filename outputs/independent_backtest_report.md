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
| UPTREND_STRONG | 107 | 0.24 | 0.00 | 1.87 | 0.00 | 105 | 83 | 54.29 | 9.98 | 0.25 | -4.44 | 9.67 | 4.02 | 0 |
| UPTREND_MEDIUM | 894 | 2.02 | 0.00 | 1.34 | 0.00 | 882 | 262 | 51.36 | 0.85 | 0.05 | -6.14 | 8.89 | 1.21 | 0 |
| UPTREND_WEAK | 4150 | 9.39 | 0.02 | 2.02 | 0.00 | 4065 | 754 | 46.40 | -0.18 | -3.48 | -6.99 | 7.42 | 0.96 | 4 |
| BOTTOM_STRONG | 85 | 0.19 | 0.00 | 0.00 | 0.00 | 85 | 76 | 42.35 | 0.42 | -1.07 | -5.24 | 5.62 | 1.12 | 0 |
| BOTTOM_MEDIUM | 1465 | 3.31 | 0.07 | 1.16 | 0.00 | 1447 | 381 | 43.68 | -1.02 | -3.55 | -5.67 | 5.25 | 0.73 | 12 |
| BOTTOM_WEAK | 3690 | 8.35 | 0.00 | 0.76 | 0.00 | 3662 | 709 | 44.89 | -0.70 | -3.58 | -5.98 | 5.77 | 0.83 | 23 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 219 | 0.29 | 214 | 163 | 57.94 | +2.41 | +0.25 | -5.27 | 9.22 | 1.79 | 1.71 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 2219 | 2.97 | 2196 | 491 | 57.92 | +1.42 | +0.91 | -5.21 | 8.72 | 1.45 | 1.39 |
| UPTREND | Yếu | UPTREND_WEAK | 7491 | 10.01 | 7338 | 1316 | 52.09 | +0.51 | +0.05 | -5.99 | 8.08 | 1.14 | 1.13 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 57 | 0.08 | 57 | 52 | 63.16 | +1.38 | +1.58 | -2.50 | 7.64 | 1.66 | 1.59 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 937 | 1.25 | 929 | 317 | 49.84 | -0.17 | -0.08 | -4.73 | 6.08 | 0.95 | 0.87 |
| BOTTOM | Yếu | BOTTOM_WEAK | 3237 | 4.33 | 3199 | 723 | 46.33 | -0.70 | -2.23 | -5.46 | 5.59 | 0.81 | 0.87 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 107 | 0.24 | 105 | 83 | 54.29 | +9.98 | +0.25 | -4.44 | 9.67 | 4.02 | 4.16 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 894 | 2.02 | 882 | 262 | 51.36 | +0.85 | +0.05 | -6.14 | 8.89 | 1.21 | 1.22 |
| UPTREND | Yếu | UPTREND_WEAK | 4150 | 9.39 | 4065 | 754 | 46.40 | -0.18 | -3.48 | -6.99 | 7.42 | 0.96 | 0.98 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 85 | 0.19 | 85 | 76 | 42.35 | +0.42 | -1.07 | -5.24 | 5.62 | 1.12 | 1.24 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 1465 | 3.31 | 1447 | 381 | 43.68 | -1.02 | -3.55 | -5.67 | 5.25 | 0.73 | 0.84 |
| BOTTOM | Yếu | BOTTOM_WEAK | 3690 | 8.35 | 3662 | 709 | 44.89 | -0.70 | -3.58 | -5.98 | 5.77 | 0.83 | 0.88 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 107 | 51.40 | 4.29 | 2.24 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 105 | 54.29 | 9.98 | 4.02 | 0.00 | 1.87 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -1.9% | +2.89 | +5.69 | +1.78 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 85 | 41.18 | 0.19 | 1.05 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 85 | 42.35 | 0.42 | 1.12 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -0.0% | +1.17 | +0.24 | +0.07 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **704,724,900 VND** (Tổng lợi nhuận: **+40.95%** | CAGR: **+21.23%**)
- Max Drawdown: **-12.51%** | Sharpe: **1.30** | Sortino: **1.88** | Calmar: **1.70**
- Số lệnh đóng: **88** | Win Rate: **53.41%** | Profit Factor: **2.09** | Tỷ trọng giải ngân TB: **63.7%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -18.36 | -20.63 | -2.19 | 33 | 33.33 | 0.12 | -33.99 | -35.09 |
| 2023 | Không (IS) | +27.81 | -13.43 | 1.46 | 50 | 70.00 | 3.23 | +8.24 | +37.03 |
| 2024 | Không (IS) | +18.90 | -10.66 | 1.19 | 48 | 62.50 | 2.03 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +40.95 | -12.51 | 1.30 | 88 | 53.41 | 2.09 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+59.28%**
- Thay đổi Max Drawdown: **+28.78%** | Sharpe: **+1.71**
- Thay đổi Win Rate danh mục: **+8.83%** | Profit Factor: **+1.25**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| STOP_LOSS | 29 | 33.0 | 0.0 | -7.78 | -225.71 | 13.0 | -8.58 | 3.16 |
| TRAILING_STOP | 23 | 26.1 | 87.0 | +14.46 | +332.66 | 38.3 | -1.91 | 33.42 |
| TIME_STOP | 20 | 22.7 | 65.0 | +4.37 | +87.32 | 35.3 | -3.69 | 10.60 |
| TAKE_PROFIT | 14 | 15.9 | 100.0 | +10.34 | +144.73 | 15.9 | -1.96 | 11.89 |
| STOP_LOSS_GAP | 2 | 2.3 | 0.0 | -16.73 | -33.46 | 3.0 | -16.27 | 0.82 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Utilities | 4 | 0.0 | -6.19 | -24.74 | 0.00 | 75.0 |
| Industrial Goods & Services | 6 | 50.0 | -3.26 | -19.56 | 0.54 | 50.0 |
| Retail | 2 | 0.0 | -7.28 | -14.56 | 0.00 | 100.0 |
| Financial Services | 13 | 61.5 | -0.24 | -3.15 | 0.92 | 38.5 |
| Personal & Household Goods | 1 | 0.0 | -1.06 | -1.06 | 0.00 | 0.0 |
| Basic Resources | 2 | 50.0 | +2.86 | +5.71 | 1.93 | 0.0 |
| Construction & Materials | 11 | 54.5 | +0.58 | +6.39 | 1.32 | 18.2 |
| Travel & Leisure | 1 | 100.0 | +13.80 | +13.80 | 999.00 | 0.0 |
| Chemicals | 2 | 100.0 | +7.87 | +15.73 | 999.00 | 0.0 |
| Food & Beverage | 8 | 50.0 | +2.03 | +16.25 | 1.55 | 50.0 |
| Oil & Gas | 3 | 66.7 | +30.96 | +92.90 | 12.13 | 33.3 |
| Real Estate | 10 | 60.0 | +10.72 | +107.22 | 3.75 | 40.0 |
| Banks | 25 | 56.0 | +4.42 | +110.60 | 3.06 | 28.0 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | BOTTOM_STRONG | 20 | 60.0 | +5.78 | +115.62 | 3.15 | 30.0 |
| 2025 | UPTREND_STRONG | 30 | 56.7 | +5.10 | +153.04 | 2.39 | 36.7 |
| 2026 | BOTTOM_STRONG | 24 | 54.2 | +1.09 | +26.19 | 1.43 | 29.2 |
| 2026 | UPTREND_STRONG | 14 | 35.7 | +0.76 | +10.68 | 1.20 | 50.0 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 107 | 105 | 98.1 | 0 (0.0%) | 2 (1.9%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 894 | 882 | 98.7 | 0 (0.0%) | 12 (1.3%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 4150 | 4065 | 98.0 | 1 (0.0%) | 84 (2.0%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 85 | 85 | 100.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 1465 | 1447 | 98.8 | 1 (0.1%) | 17 (1.2%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 3690 | 3662 | 99.2 | 0 (0.0%) | 28 (0.8%) | 0 (0.0%) | 0 |
