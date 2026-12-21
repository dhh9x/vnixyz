# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai

- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `2025-01-01 -> 2026-10-15`
- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`0.548`** | Uptrend Model = **`0.575`**
- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.
- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `+33.76%`

| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BOTTOM_STRONG | 20 | 13 | **40.0%** | -0.86% | -2.21% | **0.71** | 26.6 |
| BOTTOM_MEDIUM | 160 | 69 | **49.4%** | +0.22% | -0.08% | **1.07** | 21.0 |
| BOTTOM_WEAK | 367 | 93 | **52.6%** | +0.95% | +0.05% | **1.30** | 18.1 |
| UPTREND_STRONG | 57 | 39 | **56.1%** | +2.72% | +0.05% | **1.79** | 14.6 |
| UPTREND_MEDIUM | 135 | 63 | **51.9%** | +1.03% | +0.66% | **1.27** | 19.2 |
| UPTREND_WEAK | 490 | 94 | **47.3%** | +0.31% | -0.91% | **1.08** | 19.1 |
| COMBINED_STRONG | 77 | 47 | **51.9%** | +1.79% | +0.05% | **1.54** | 17.8 |