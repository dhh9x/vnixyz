# Kết Quả Kiểm Định Out-of-Sample (2025–2026) & Mô Hình Chấm Điểm Lai

- **Tập huấn luyện:** `2020-01-01 -> 2024-12-31` | **Tập kiểm định độc lập (OOS):** `2025-01-01 -> 2026-10-15`
- **Chất lượng phân loại OOS (ROC-AUC):** Bottom Model = **`0.507`** | Uptrend Model = **`0.551`**
- **Quy tắc khớp lệnh HOSE:** Vào giá mở cửa `T+1 open`, giữ tối thiểu T+2.5 (3 phiên), phí/thuế/trượt giá `0.55%` khứ hồi, stop/target/trailing theo kế hoạch giao dịch, tối đa 35 phiên.
- **Tham chiếu VN-Index Buy & Hold (2025–10/2026):** `+33.76%`

| Chiến lược | Số lệnh | Số mã | Win Rate (%) | LN TB/lệnh (%) | LN Trung vị (%) | Profit Factor | Giữ TB (phiên) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BOTTOM_STRONG | 0 | 0 | **0.0%** | +0.00% | +0.00% | **0.00** | 0.0 |
| BOTTOM_MEDIUM | 162 | 69 | **49.4%** | +0.23% | -0.08% | **1.07** | 20.9 |
| BOTTOM_WEAK | 364 | 93 | **52.5%** | +0.88% | +0.05% | **1.28** | 18.1 |
| UPTREND_STRONG | 71 | 45 | **52.1%** | +2.04% | +0.05% | **1.55** | 16.3 |
| UPTREND_MEDIUM | 187 | 73 | **49.2%** | +0.80% | -0.55% | **1.22** | 19.8 |
| UPTREND_WEAK | 555 | 95 | **47.2%** | +0.32% | -1.12% | **1.08** | 18.8 |
| COMBINED_STRONG | 71 | 45 | **52.1%** | +2.04% | +0.05% | **1.55** | 16.3 |