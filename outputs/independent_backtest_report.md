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
| UPTREND_STRONG | 99 | 0.22 | 1.01 | 9.09 | 0.00 | 89 | 70 | 43.82 | 4.81 | -3.60 | -5.18 | 6.67 | 2.31 | 0 |
| UPTREND_MEDIUM | 863 | 1.95 | 0.00 | 0.23 | 0.00 | 861 | 201 | 54.59 | 1.08 | 1.84 | -4.23 | 8.41 | 1.28 | 1 |
| UPTREND_WEAK | 2880 | 6.52 | 0.00 | 0.80 | 0.00 | 2857 | 589 | 48.37 | 0.41 | -0.93 | -5.84 | 6.72 | 1.11 | 6 |
| BOTTOM_STRONG | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_MEDIUM | 437 | 0.99 | 0.23 | 1.37 | 0.00 | 430 | 178 | 52.09 | 0.80 | 0.05 | -4.70 | 6.66 | 1.29 | 1 |
| BOTTOM_WEAK | 1649 | 3.73 | 0.00 | 1.46 | 0.00 | 1625 | 428 | 51.69 | 0.47 | 0.05 | -5.25 | 6.91 | 1.14 | 8 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 118 | 0.16 | 117 | 101 | 42.74 | +0.93 | -3.53 | -4.40 | 6.89 | 1.31 | 1.27 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1567 | 2.09 | 1563 | 304 | 57.52 | +1.65 | +1.57 | -4.42 | 7.56 | 1.60 | 1.50 |
| UPTREND | Yếu | UPTREND_WEAK | 4457 | 5.96 | 4429 | 849 | 51.50 | +0.48 | +0.05 | -5.33 | 6.95 | 1.15 | 0.99 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 0 | 0.00 | 0 | 0 | 0.00 | +0.00 | +0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 492 | 0.66 | 486 | 193 | 60.70 | +1.24 | +1.65 | -3.20 | 7.91 | 1.47 | 1.27 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1614 | 2.16 | 1592 | 449 | 52.01 | +0.42 | +0.05 | -4.85 | 6.73 | 1.12 | 1.00 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 99 | 0.22 | 89 | 70 | 43.82 | +4.81 | -3.60 | -5.18 | 6.67 | 2.31 | 2.35 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 863 | 1.95 | 861 | 201 | 54.59 | +1.08 | +1.84 | -4.23 | 8.41 | 1.28 | 1.39 |
| UPTREND | Yếu | UPTREND_WEAK | 2880 | 6.52 | 2857 | 589 | 48.37 | +0.41 | -0.93 | -5.84 | 6.72 | 1.11 | 1.12 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 0 | 0.00 | 0 | 0 | 0.00 | +0.00 | +0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 437 | 0.99 | 430 | 178 | 52.09 | +0.80 | +0.05 | -4.70 | 6.66 | 1.29 | 1.09 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1649 | 3.73 | 1625 | 428 | 51.69 | +0.47 | +0.05 | -5.25 | 6.91 | 1.14 | 1.28 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 99 | 50.51 | 4.23 | 2.22 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 89 | 43.82 | 4.81 | 2.31 | 1.01 | 9.09 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -10.1% | -6.69 | +0.58 | +0.08 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -100.0% | +0.00 | +0.00 | +0.00 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **758,762,114 VND** (Tổng lợi nhuận: **+51.75%** | CAGR: **+26.36%**)
- Max Drawdown: **-7.01%** | Sharpe: **2.00** | Sortino: **3.04** | Calmar: **3.76**
- Số lệnh đóng: **39** | Win Rate: **51.28%** | Profit Factor: **3.60** (excl. top-3: **1.75**) | Tỷ trọng giải ngân TB: **42.7%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -6.71 | -6.72 | -2.90 | 7 | 0.00 | 0.00 | -33.99 | -35.09 |
| 2023 | Không (IS) | +3.67 | -7.77 | 0.46 | 20 | 50.00 | 0.87 | +8.24 | +37.03 |
| 2024 | Không (IS) | +15.03 | -9.73 | 1.16 | 26 | 46.15 | 2.05 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +51.75 | -7.01 | 2.00 | 39 | 51.28 | 3.60 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+70.09%**
- Thay đổi Max Drawdown: **+34.28%** | Sharpe: **+2.41**
- Thay đổi Win Rate danh mục: **+6.70%** | Profit Factor: **+2.75**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| SL_HARD_PCT | 7 | 17.9 | 0.0 | -6.64 | -46.48 | 7.9 | -7.49 | 3.34 |
| TP_SIG_SWING_PEAK | 7 | 17.9 | 100.0 | +2.55 | +17.87 | 20.1 | -2.03 | 8.18 |
| SL_SIG_SUPPORT_BREAK | 6 | 15.4 | 0.0 | -4.20 | -25.21 | 6.5 | -5.19 | 2.15 |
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
| Utilities | 3 | 0.0 | -5.92 | -17.75 | 0.00 | 100.0 |
| Industrial Goods & Services | 2 | 50.0 | -7.59 | -15.19 | 0.09 | 50.0 |
| Retail | 2 | 0.0 | -6.34 | -12.68 | 0.00 | 100.0 |
| Construction & Materials | 5 | 40.0 | -0.07 | -0.34 | 0.98 | 60.0 |
| Personal & Household Goods | 1 | 100.0 | +11.28 | +11.28 | 999.00 | 0.0 |
| Banks | 14 | 64.3 | +3.10 | +43.45 | 2.52 | 28.6 |
| Real Estate | 7 | 42.9 | +6.69 | +46.85 | 3.76 | 57.1 |
| Oil & Gas | 1 | 100.0 | +65.99 | +65.99 | 999.00 | 0.0 |
| Food & Beverage | 1 | 100.0 | +90.74 | +90.74 | 999.00 | 0.0 |
| Financial Services | 3 | 66.7 | +30.40 | +91.19 | 12.42 | 33.3 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | UPTREND_STRONG | 27 | 55.6 | +9.29 | +250.86 | 4.39 | 40.7 |
| 2026 | UPTREND_STRONG | 12 | 41.7 | +4.39 | +52.68 | 2.22 | 58.3 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 99 | 89 | 89.9 | 1 (1.0%) | 9 (9.1%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 863 | 861 | 99.8 | 0 (0.0%) | 2 (0.2%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 2880 | 2857 | 99.2 | 0 (0.0%) | 23 (0.8%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 0 | 0 | 0.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 437 | 430 | 98.4 | 1 (0.2%) | 6 (1.4%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 1649 | 1625 | 98.5 | 0 (0.0%) | 24 (1.5%) | 0 (0.0%) | 0 |
