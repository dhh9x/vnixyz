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
| BOTTOM_STRONG | 20 | 0.05 | 0.00 | 0.00 | 0.00 | 20 | 20 | 40.00 | -0.03 | -1.66 | -3.48 | 3.96 | 0.98 | 0 |
| BOTTOM_MEDIUM | 417 | 0.94 | 0.24 | 1.44 | 0.00 | 410 | 177 | 52.68 | 0.88 | 0.05 | -4.75 | 6.71 | 1.32 | 1 |
| BOTTOM_WEAK | 1649 | 3.73 | 0.00 | 1.46 | 0.00 | 1625 | 428 | 51.69 | 0.47 | 0.05 | -5.25 | 6.91 | 1.14 | 8 |

## 2B. Đánh Giá Phân Hóa 3 Bậc Tín Hiệu (`Mạnh / Trung Bình / Yếu` — IS 2022–2024 vs OOS 2025–2026)

### In-Sample (2022-01-01 -> 2024-12-31): `2022-01-01 -> 2024-12-31`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 118 | 0.16 | 117 | 101 | 42.74 | +0.93 | -3.53 | -4.40 | 6.89 | 1.31 | 1.27 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 1567 | 2.09 | 1563 | 304 | 57.52 | +1.65 | +1.57 | -4.42 | 7.56 | 1.60 | 1.50 |
| UPTREND | Yếu | UPTREND_WEAK | 4457 | 5.96 | 4429 | 849 | 51.50 | +0.48 | +0.05 | -5.33 | 6.95 | 1.15 | 0.99 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 27 | 0.04 | 27 | 27 | 81.48 | +4.18 | +3.17 | -2.22 | 7.62 | 7.58 | 7.58 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 464 | 0.62 | 458 | 191 | 59.39 | +1.08 | +1.52 | -3.23 | 7.81 | 1.40 | 1.24 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1615 | 2.16 | 1593 | 449 | 52.04 | +0.43 | +0.05 | -4.85 | 6.73 | 1.12 | 1.00 |

### Out-of-Sample (OOS): `2025-01-01 -> 2026-10-15`

| Nhóm | Bậc | Tín hiệu | Số TH | TH/ngày | Lệnh chạy | Cooldown | Win% | Net TB% | Trung vị% | MAE% | MFE% | PF | Cooldown PF |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| UPTREND | Mạnh | UPTREND_STRONG | 99 | 0.22 | 89 | 70 | 43.82 | +4.81 | -3.60 | -5.18 | 6.67 | 2.31 | 2.35 |
| UPTREND | Trung bình | UPTREND_MEDIUM | 863 | 1.95 | 861 | 201 | 54.59 | +1.08 | +1.84 | -4.23 | 8.41 | 1.28 | 1.39 |
| UPTREND | Yếu | UPTREND_WEAK | 2880 | 6.52 | 2857 | 589 | 48.37 | +0.41 | -0.93 | -5.84 | 6.72 | 1.11 | 1.12 |
| BOTTOM | Mạnh | BOTTOM_STRONG | 20 | 0.05 | 20 | 20 | 40.00 | -0.03 | -1.66 | -3.48 | 3.96 | 0.98 | 0.98 |
| BOTTOM | Trung bình | BOTTOM_MEDIUM | 417 | 0.94 | 410 | 177 | 52.68 | +0.88 | +0.05 | -4.75 | 6.71 | 1.32 | 1.07 |
| BOTTOM | Yếu | BOTTOM_WEAK | 1649 | 3.73 | 1625 | 428 | 51.69 | +0.47 | +0.05 | -5.25 | 6.91 | 1.14 | 1.28 |

## 3. So Sánh Sai Lệch Thực Thi (`same_close_naive` vs `next_open`)

| Tín hiệu | Mô hình | Số lệnh | Win Rate (%) | Net TB (%) | Profit Factor | Bỏ trần (%) | Bỏ gap (%) | Nhốt sàn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | same_close_naive (0.30%, -7.5/+20) | 99 | 50.51 | 4.23 | 2.22 | 0.00 | 0.00 | 0 |
| UPTREND_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 89 | 43.82 | 4.81 | 2.31 | 1.01 | 9.09 | 0 |
| UPTREND_STRONG | Chênh lệch (Thực tế - Naive) | -10.1% | -6.69 | +0.58 | +0.08 | - | - | - |
| BOTTOM_STRONG | same_close_naive (0.30%, -7.5/+20) | 20 | 40.00 | -2.42 | 0.35 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | next_open thực tế (0.55%, khóa T+2.5) | 20 | 40.00 | -0.03 | 0.98 | 0.00 | 0.00 | 0 |
| BOTTOM_STRONG | Chênh lệch (Thực tế - Naive) | -0.0% | +0.00 | +2.38 | +0.63 | - | - | - |

## 4. Mô Phỏng Danh Mục 500 Triệu VND (`UPTREND_STRONG` + `BOTTOM_STRONG`)

- NAV cuối kỳ: **656,788,006 VND** (Tổng lợi nhuận: **+31.36%** | CAGR: **+16.54%**)
- Max Drawdown: **-13.58%** | Sharpe: **1.32** | Sortino: **1.92** | Calmar: **1.22**
- Số lệnh đóng: **52** | Win Rate: **46.15%** | Profit Factor: **2.22** (excl. top-3: **1.15**) | Tỷ trọng giải ngân TB: **42.4%**
- Đối chiếu thị trường cùng kỳ: **VN-Index +33.76%** | **VN100 Equal-Weight +14.86%**

## 5. Kiểm Định Walk-Forward Theo Chế Độ Thị Trường (2022 - 2026)

| Giai đoạn | OOS | Lợi nhuận DM (%) | MaxDD (%) | Sharpe | Số lệnh | Win Rate (%) | Profit Factor | VN-Index (%) | VN100 EW (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Không (IS) | -5.98 | -5.99 | -2.48 | 8 | 12.50 | 0.12 | -33.99 | -35.09 |
| 2023 | Không (IS) | +4.47 | -8.60 | 0.48 | 24 | 50.00 | 0.96 | +8.24 | +37.03 |
| 2024 | Không (IS) | +27.25 | -10.28 | 1.67 | 35 | 60.00 | 2.96 | +11.93 | +13.79 |
| 2025_2026_OOS | Có (OOS) | +31.36 | -13.58 | 1.32 | 52 | 46.15 | 2.22 | +33.76 | +14.86 |

## 6. Kiểm Tra Thực Tế `data/alerts.db`
- Trạng thái: `OK` | Tổng cảnh báo thật (khác `TEST_ALERT`): **232**
- Ngày dữ liệu thị trường mới nhất: **2026-12-11** | Cảnh báo đã có phiên kế tiếp: **6**
- MTM trung bình: **+0.00%** | Tỷ lệ dương: **8.62%**

## 7. So Sánh Với Baseline Trước Chỉnh Sửa
- Thay đổi Tổng lợi nhuận danh mục: **+49.69%**
- Thay đổi Max Drawdown: **+27.71%** | Sharpe: **+1.73**
- Thay đổi Win Rate danh mục: **+1.57%** | Profit Factor: **+1.38**

## 8. Phân Rã Chẩn Đoán Chuyên Sâu (Exit Reason, Ngành, Năm OOS & Lệnh Bị Loại)

### 8.1 Theo Lý Do Thoát Lệnh (Danh Mục)

| Lý do thoát | Số lệnh | Tỷ trọng (%) | Win Rate (%) | Net TB (%) | Tổng Net (%) | Giữ TB (phiên) | MAE TB (%) | MFE TB (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TP_SIG_SWING_PEAK | 11 | 21.1 | 100.0 | +4.85 | +53.33 | 18.2 | -2.32 | 9.29 |
| SL_HARD_PCT | 8 | 15.4 | 0.0 | -6.83 | -54.66 | 11.6 | -7.31 | 5.65 |
| SL_SIG_SUPPORT_BREAK | 7 | 13.5 | 0.0 | -4.25 | -29.74 | 6.3 | -5.39 | 1.93 |
| SL_SIG_B_STRUCT | 5 | 9.6 | 0.0 | -2.81 | -14.05 | 12.8 | -3.61 | 3.15 |
| TP_SIG_WAVE_MA50 | 5 | 9.6 | 100.0 | +13.41 | +67.06 | 61.6 | -2.40 | 27.33 |
| TP_SIG_CLIMAX_PEAK | 4 | 7.7 | 100.0 | +46.58 | +186.33 | 34.2 | -2.16 | 63.17 |
| SL_HARD_GAP | 3 | 5.8 | 0.0 | -11.35 | -34.05 | 3.0 | -13.95 | 0.63 |
| TIME_STOP | 3 | 5.8 | 33.3 | -0.96 | -2.88 | 28.3 | -3.67 | 3.86 |
| TP_SIG_STAGE3_SMA20 | 3 | 5.8 | 100.0 | +11.10 | +33.29 | 31.0 | -2.53 | 30.72 |
| SL_CLOSE_PCT | 2 | 3.9 | 0.0 | -6.98 | -13.95 | 7.0 | -9.66 | 2.45 |
| SL_SIG_SW_FAIL | 1 | 1.9 | 0.0 | -2.78 | -2.78 | 15.0 | -5.81 | 3.84 |

### 8.2 Theo Ngành (Danh Mục - Sắp Xếp Từ Lỗ Nhiều Nhất)

| Ngành | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | Tỷ lệ StopLoss (%) |
|---|---:|---:|---:|---:|---:|---:|
| Utilities | 3 | 0.0 | -5.92 | -17.75 | 0.00 | 100.0 |
| Retail | 2 | 0.0 | -6.34 | -12.68 | 0.00 | 100.0 |
| Construction & Materials | 7 | 28.6 | -0.95 | -6.67 | 0.71 | 57.1 |
| Food & Beverage | 5 | 40.0 | -0.92 | -4.58 | 0.64 | 60.0 |
| Industrial Goods & Services | 3 | 66.7 | -0.76 | -2.27 | 0.86 | 33.3 |
| Real Estate | 7 | 28.6 | +1.22 | +8.51 | 1.36 | 71.4 |
| Personal & Household Goods | 1 | 100.0 | +11.28 | +11.28 | 999.00 | 0.0 |
| Banks | 18 | 61.1 | +3.03 | +54.48 | 2.70 | 33.3 |
| Oil & Gas | 1 | 100.0 | +65.99 | +65.99 | 999.00 | 0.0 |
| Financial Services | 5 | 60.0 | +18.32 | +91.61 | 6.87 | 40.0 |

### 8.3 Phân Rã OOS Theo Năm & Tín Hiệu (Danh Mục)

| Năm | Tín hiệu | Số lệnh | Win Rate (%) | Net TB (%) | Tổng Net (%) | PF | StopLoss (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | BOTTOM_STRONG | 6 | 66.7 | +2.07 | +12.40 | 3.36 | 33.3 |
| 2025 | UPTREND_STRONG | 26 | 46.1 | +4.78 | +124.16 | 2.43 | 50.0 |
| 2026 | BOTTOM_STRONG | 8 | 37.5 | -0.17 | -1.32 | 0.93 | 50.0 |
| 2026 | UPTREND_STRONG | 12 | 41.7 | +4.39 | +52.68 | 2.22 | 58.3 |

### 8.4 Lệnh Bị Loại Trước Khi Khớp (`next_open`)

| Tín hiệu | Raw | Khớp | Tỷ lệ khớp (%) | Trần (n / %) | Gap BuyZone (n / %) | Thanh khoản (n / %) | Cuối dữ liệu |
|---|---:|---:|---:|---:|---:|---:|---:|
| UPTREND_STRONG | 99 | 89 | 89.9 | 1 (1.0%) | 9 (9.1%) | 0 (0.0%) | 0 |
| UPTREND_MEDIUM | 863 | 861 | 99.8 | 0 (0.0%) | 2 (0.2%) | 0 (0.0%) | 0 |
| UPTREND_WEAK | 2880 | 2857 | 99.2 | 0 (0.0%) | 23 (0.8%) | 0 (0.0%) | 0 |
| BOTTOM_STRONG | 20 | 20 | 100.0 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| BOTTOM_MEDIUM | 417 | 410 | 98.3 | 1 (0.2%) | 6 (1.4%) | 0 (0.0%) | 0 |
| BOTTOM_WEAK | 1649 | 1625 | 98.5 | 0 (0.0%) | 24 (1.5%) | 0 (0.0%) | 0 |
