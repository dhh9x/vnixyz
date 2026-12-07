# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai

- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `2025-01-01 -> 2026-10-15`
- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`0.549`** | Uptrend Model = **`0.575`**
- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.
- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `+33.76%`

| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BOTTOM_STRONG | 73 | 43 | **45.2%** | +0.66% | -0.29% | **1.22** | 21.1 |
| BOTTOM_MEDIUM | 322 | 90 | **43.5%** | -0.78% | -2.74% | **0.79** | 18.6 |
| BOTTOM_WEAK | 629 | 99 | **45.5%** | -0.58% | -2.63% | **0.85** | 16.9 |
| UPTREND_STRONG | 42 | 26 | **50.0%** | +0.81% | -0.84% | **1.20** | 16.9 |
| UPTREND_MEDIUM | 172 | 53 | **48.3%** | +0.36% | -1.34% | **1.09** | 15.9 |
| UPTREND_WEAK | 679 | 92 | **46.2%** | -0.13% | -3.48% | **0.97** | 15.7 |
| COMBINED_STRONG | 115 | 60 | **47.0%** | +0.71% | -0.29% | **1.21** | 19.5 |