# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai

- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `2025-01-01 -> 2026-10-15`
- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`0.553`** | Uptrend Model = **`0.576`**
- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.
- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `+33.76%`

| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BOTTOM_STRONG | 22 | 15 | **40.9%** | -0.33% | -1.30% | **0.88** | 27.4 |
| BOTTOM_MEDIUM | 161 | 68 | **50.3%** | +0.41% | +0.02% | **1.13** | 20.3 |
| BOTTOM_WEAK | 361 | 93 | **53.2%** | +1.13% | +0.05% | **1.37** | 18.3 |
| UPTREND_STRONG | 56 | 37 | **55.4%** | +2.60% | +0.05% | **1.72** | 14.0 |
| UPTREND_MEDIUM | 155 | 69 | **50.3%** | +0.74% | +0.05% | **1.19** | 19.2 |
| UPTREND_WEAK | 511 | 94 | **47.9%** | +0.26% | -0.70% | **1.07** | 18.8 |
| COMBINED_STRONG | 78 | 47 | **51.3%** | +1.78% | +0.05% | **1.53** | 17.8 |