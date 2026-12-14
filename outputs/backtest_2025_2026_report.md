# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai

- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `2025-01-01 -> 2026-10-15`
- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`0.549`** | Uptrend Model = **`0.578`**
- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.
- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `+33.76%`

| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BOTTOM_STRONG | 75 | 43 | **44.0%** | +0.61% | -0.79% | **1.19** | 20.4 |
| BOTTOM_MEDIUM | 350 | 91 | **43.7%** | -0.63% | -2.82% | **0.83** | 18.4 |
| BOTTOM_WEAK | 640 | 99 | **44.8%** | -0.56% | -2.73% | **0.86** | 16.8 |
| UPTREND_STRONG | 91 | 47 | **56.0%** | +2.97% | +0.05% | **1.88** | 16.2 |
| UPTREND_MEDIUM | 254 | 72 | **50.8%** | +0.70% | +0.05% | **1.17** | 15.4 |
| UPTREND_WEAK | 722 | 92 | **46.8%** | +0.05% | -2.53% | **1.01** | 15.6 |
| COMBINED_STRONG | 165 | 70 | **50.3%** | +1.88% | +0.05% | **1.56** | 18.2 |