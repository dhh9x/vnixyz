# Ghi Chép Nghiên Cứu Định Lượng — VN100 Bottom & Uptrend Radar (Round 1 & Round 2)

## 1. Sửa Lỗi Hạ Tầng & Kỷ Luật Zero Lookahead Bias
- **Sửa lỗi bước giá `< 1000` trong `compute_trade_plan()` (`vn100/scoring_model.py`):** Chỉ làm tròn hàng chục (`.round(-1)`) khi `px >= 1000.0`; với `px < 1000.0` giữ `.round(3)` để đảm bảo độ chính xác cho các mức stop, buy-zone và target.
- **Kỷ luật Zero Lookahead Bias:** Toàn bộ quá trình khám phá nhân tố (Spearman IC trên `2020–2024`), chọn đặc trưng, huấn luyện ML và hiệu chỉnh cấu trúc chỉ dùng dữ liệu `date <= 2024-12-31` với **Purged Time-Series CV** 3 fold (`2022`, `2023`, `2024`), khoảng embargo `>= 45` phiên giao dịch và `max_target_date <= split_ts`.
- Kiểm thử tự động sau chỉnh sửa cuối:
  - `tests/test_independent_backtest.py`: **8/8 PASS**.
  - `tests/test_pipeline.py` (`test_01_zero_lookahead_bias`, `test_07_alert_manager_delivery_and_live_microstructure`): **2/2 PASS**.

## 2. Khắc Phục 4 Điểm Nghẽn Từ Phản Hồi Round 1 (`outputs/backtest_feedback_to_quant.md`)

1. **Sửa `oos_bottom_auc` (`0.495 -> 0.555`) & dịch chuyển phân phối `bottom_score`:**
   - Loại bỏ các biến mức vĩ mô gây trôi phân phối giữa thị trường gấu 2022 và thị trường tăng (`mkt_pct_above_ma50`, `vnindex_dist_ma50_pct`, `vnindex_drawdown_60d_pct`) khỏi `ML_FEATURES_BOTTOM`, bổ sung lại `pe_rel_sector`, `pb_rel_sector`, `rsi_7`, `macd_hist_pct`, `vol_ratio_20d`, `order_imbalance_pct` cùng `cs_*`.
   - Thay chuẩn hóa z-score (bị lệch do đuôi 2022) bằng tỷ lệ xác suất so với `bottom_base_rate` và giữ tỷ trọng rule `0.78 / 0.22` để ổn định phân bố `bottom_score` trên cả IS và OOS.
   - Purged CV Bottom AUC (`2022/2023/2024`): `[0.626, 0.549, 0.516]`; OOS Bottom AUC: **`0.555`** (vượt baseline `0.535` và R1 `0.495`).

2. **Khôi phục alpha của `WATCH_BOTTOM_ZONE` trong `STRONG_BOTTOM_ZONE`:**
   - Bỏ chuỗi điều kiện `AND` chồng chéo từng bóp IS xuống còn 6 mẫu; tập trung vào vùng chiết khấu lành mạnh (`drawdown_60d_pct` trong `[-32%, -9%]`, `drawdown_252d_pct >= -40%`, `atr_14_pct <= 3.8%`), có hồi phục xác nhận từ đáy 20D (`rebound_low20_pct >= 1.0%`, `ret_1d >= 0.2%`, `floor_hits_5d == 0`) và không bắt đáy khi VN-Index rơi tự do (`vnindex_ret_5d >= -1.0%`, `vnindex_ret_1d >= 0.0%`, `mkt_ma20_chg5d >= 0.0%`).

3. **Sửa nghịch lý đuổi giá `next_open` & thiên lệch `Banks` trong `STRONG_UPTREND_BUY`:**
   - Phát hiện trên IS `2022–2024`: yêu cầu bắt buộc nến xanh bứt phá (`ret_1d > 0.2%`, `close_pos >= 0.50`) ép lệnh vào `T+1 open` sau gap tăng, đồng thời ưu tiên `atr_14_pct` thấp + `pe_pit` thấp khiến danh mục dồn `43%` vào `Banks`.
   - Nâng trọng số thành phần ML (`0.65 * u_scale + 0.35 * rule`) cho mô hình Uptrend đã chứng minh `OOS AUC = 0.577`, kết hợp điều kiện xu hướng chính (`close > sma_20`, `close > sma_50`), không đuổi giá quá xa (`dist_ma20_pct` trong `[-1.0%, 5.0%]`, `ret_5d <= 6.5%`), cổ phiếu có lợi nhuận (`is_profitable == 1`) và trạng thái VN-Index không suy yếu (`vnindex_dist_ma50_pct >= -1.0%`).
   - Trên kiểm nghiệm IS `2022–2024`, cấu hình `ML_TOP25 + QUIET` tương ứng đạt `IS_22_24` `PF = 1.83` (`2023 PF 3.01`, `2024 PF 3.51`), tỷ trọng `Banks` giảm xuống `14.6%`.

4. **Tối ưu `compute_trade_plan()` cho T+2.5 & Trailing Stop:**
   - Hạ `trail_trigger` từ `1.45R / 1.50R` (gây `0` lệnh `TRAILING_STOP` ở R1) xuống **`1.15R` (Bottom) / `1.20R` (Uptrend)** để bảo vệ các lệnh từng có MFE `+5%..+8%`.
   - Trần stop tại `px * 0.945` (`2.3*ATR` Bottom / `2.2*ATR` Uptrend, sàn `0.915` / `0.920`), `target_1` tại `1.75R` / `1.85R`.

## 3. Kết Quả Round 2 (`run_oos_backtest`, `2025-01-01 -> 2026-10-15`)
- **ROC-AUC:** Purged CV Bottom `[0.626, 0.549, 0.516]`, Uptrend `[0.622, 0.535, 0.524]` | **OOS Bottom = `0.555`**, **OOS Uptrend = `0.577`**.
- **Chiến lược mô phỏng (`outputs/backtest_summary.json`):**
  - `A_STRONG_BOTTOM_TURN`: **62** lệnh (`37` mã), Win Rate **50.0%**, LN TB **+0.91%**, Profit Factor **1.31** (tăng từ PF `0.58` R1 và `0.89` Baseline).
  - `B_STRONG_UPTREND_BUY`: **40** lệnh (`23` mã), Win Rate **37.5%**, LN TB **-0.86%**, Profit Factor **0.83**.
  - `C_COMBINED_BOTTOM_UPTREND`: **102** lệnh (`53` mã), Win Rate **45.1%**, LN TB **+0.22%**, Profit Factor **1.06** (tăng từ PF `0.71` R1 và `0.91` Baseline).
- Bàn giao `@backtest` kiểm định danh mục 500M VND (`independent_backtest.py`) vòng 2.

## 4. Kiểm Toán & Chuẩn Hóa Chỉ Số Cơ Bản + Kỹ Thuật (`data_fetcher.py`, `indicators.py`)
1. **Loại bỏ lỗi nhân đôi chia tách `adj_ratio` trong `attach_fundamentals_pit()` (`vn100/indicators.py`):**
   - Trước đó, `shares_adj_basis = sharesOutstanding * adj_ratio` nhân đôi hệ số chia tách/cổ tức với dữ liệu `sharesOutstanding`, `eps`, `bv` của SSI vốn đã tính trên cơ sở sau chia tại từng quý (gây lệch +15%..+57% ở `TCB`, `SJS`, `VPX`, `PC1`, `FPT` và nén `pe_pct_rank_3y` / `pb_pct_rank_3y`).
   - Đã sửa thành ghép trực tiếp `close_raw` với `sharesOutstanding`, `eps` (ưu tiên `pe_eps = close_raw / eps`, fallback `mkt_cap / ttm_profit`, rồi `pe`) và `bv` (ưu tiên `pb_bv = close_raw / bv`, fallback `mkt_cap / equity_est`, rồi `pb`), đảm bảo **0.000000%** sai lệch so với `pe`/`pb` SSI trên toàn bộ 100/100 mã tại `2026-12-04`.
2. **Tách lợi ích cổ đông thiểu số & lấp quý thiếu từ VCI (`vn100/data_fetcher.py`):**
   - Dùng **Lợi nhuận sau thuế cổ đông công ty mẹ (`isa22`)** của VCI làm `q_profit` và **Vốn chủ sở hữu công ty mẹ (`bsa78 - bsa210`)** (fallback `bv * sharesOutstanding`) làm `equity_est`, khắc phục sai lệch tại các công ty nhiều công ty con (`GEX`, `PAN`, `CII`, `FPT`, `PC1`, `HDG`, `VGC`, `NLG`).
   - Tích hợp VCI `INCOME_STATEMENT` (`isa3` / `isb38` ngân hàng / `isi64` bảo hiểm) và `BALANCE_SHEET` (`bsa53`, `bsa78`, `bsa210`) để lấp các quý SSI bỏ sót (như `GEX 2025Q3`, `PNJ 2025Q3`, `MCH 2026Q3`, `OCB 2025Q3`, `NVL`, `MSN`, `DIG`, `BWE`, `CTR`, `DCM`, `VSC`, `VHC`, `SAB`, `PDR`).
   - Bổ sung `"eps"` vào `backfill_cols` (từ Q5 năm / CafeF) và tính `ttm_revenue`, `ttm_profit`, `rev_yoy_pct`, `profit_yoy_pct` trên lưới quý liên tục (`yearReport * 4 + lengthReport - 1`) để quý khuyết không làm trượt độ trễ YoY/TTM.
3. **Kết quả kiểm tra dữ liệu & tái huấn luyện (`<= 2024-12-31`):**
   - `data/fundamentals.parquet`: **4,074** dòng / **100** mã; `data/feature_panel_2020_2026.parquet`: **162,415** dòng x **195** cột (`2020-01-02 -> 2026-12-04`).
   - Phủ **100/100** mã có đủ `ttm_revenue`, `ttm_profit`, `rev_yoy_pct`, `profit_yoy_pct`, `pe_pit`, `pb_pit`, `roe_pct` tại `2026-12-04`; `pe_pit` & `pb_pit` khớp SSI **0/100 mã lệch > 1%** (max diff `0.000000%`).
   - **ML & Backtest sau chuẩn hóa:** Purged CV Bottom `[0.6225, 0.5667, 0.5221]` (OOS **`0.5506`**), Uptrend `[0.6241, 0.5495, 0.5258]` (OOS **`0.5754`**). Danh mục `independent_backtest` (`backtest_audit.py`): `FinalNAV = 528,128,041` (**+5.63%**, PF **1.18**, Win **48.0%**, MaxDD **-15.07%**, Sharpe **0.38**, vượt Baseline `+23.96%` lợi nhuận và `+26.22%` MaxDD); `2025` Bottom PF **2.33** & Uptrend PF **2.25**.
   - `tests/test_independent_backtest.py` + `tests/test_pipeline.py`: **19/19 PASS**. Bàn giao `@backtest` chạy nghiệm thu cuối cùng.

## 5. Mô Hình v3, Sửa Chia Tách P/E-P/B & Chặn Bẫy Giá Trị (Đợt 3)
1. **Sửa lỗi sụt gãy P/E-P/B qua ngày chia tách (`vn100/indicators.py`):**
   - Phát hiện tỷ lệ chia tách thực tế chưa phản ánh vào `sharesOutstanding` (`unabsorbed_split = raw_split / unsettled_shares_jump` với ngưỡng `>= 6%`) dựa hoàn toàn vào dữ liệu quá khứ `<= t` (kèm fallback `first_adj` khi `available_date` trước bar đầu tiên của panel), đồng thời chặn fallback cột `pe`/`pb` SSI trên quý mới nhất.
   - Kiểm chứng `VCB` `2025-03-11 -> 2025-03-12` (GDKHQ giảm `-31.1%` giá raw): `pe_pit` đi mượt `15.63 -> 16.10`, `pb_pit` `2.84 -> 2.93` (hết sụt giả xuống `10.77` / `1.96`).
2. **Chặn bẫy giá trị & sửa giải thích tiếng Việt (`scoring_model.py`, `realtime_scanner.py`):**
   - Winsorize `profit_yoy_pct` (`[-80%, +120%]`) và `profit_accel_pct` (`[-80%, +100%]`); gắn `q_profit_bn`, `fund_warning`, `is_q_profitable`; chặn `STRONG_*` và hạ điểm cơ bản/điểm tổng khi `q_profit <= 0` (như `PNJ` `-257 tỷ` -> `NEUTRAL`, `⚠ Quý gần nhất lỗ (-257 tỷ)`) hoặc `profit_yoy < -35% & profit_qoq < -25%`.
   - Sửa `_build_reasons_vi()`: phân biệt `"Định giá rẻ P/B ..."` (`pb <= 1.5` & `q_profit > 0`) vs `"P/B X.XX (vùng thấp 3 năm của mã)"` (`pb > 1.5`, như `VTP` `3.69`, `GAS` `2.37`).
3. **Nâng cấp `scoring_model.py` v3 (`<= 2024-12-31`, Purged CV embargo `>= 50` phiên):**
   - Sửa bug `u_macro` dòng 319 từ `_ramp_low(mkt_pct_above_ma50, 45, 82)` sang `_ramp_high(..., 30, 75)` (hết phạt thị trường tăng); bổ sung `sma_20 > sma_50`, `ma20_slope_5d`, `rs_20d_vs_vnindex`, `rs_60d_vs_vnindex`, `is_q_profitable` vào `u_tech` / `u_fund` / ML features.
   - **Kết quả sau nâng cấp v3 (`split_date = 2024-12-31`):**
     * Purged CV Bottom `[0.6245, 0.5670, 0.5195]` (OOS `0.5490`), Uptrend `[0.6213, 0.5499, 0.5287]` (OOS `0.5747`).
     * `run_oos_backtest`: `A_STRONG_BOTTOM_TURN` **73** lệnh, WR **45.2%**, **+0.66%**, PF **1.22**; `B_STRONG_UPTREND_BUY` tăng mạnh từ PF `0.67` -> **1.17** (**42** lệnh, WR **50.0%**, **+0.70%**); `C_COMBINED` PF **1.20**.
     * `python backtest_audit.py` (500M VND, `next_open`, `0.55% RT`): `FinalNAV = 552,595,879` (**`+10.52%`**, CAGR **`+5.77%`**, vượt Baseline **`+28.85%`**), MaxDD **`-12.90%`**, Sharpe **`0.61`**, **77** lệnh, WR **`52.0%`**, PF **`1.34`** (2025 Bottom PF `2.35` / Uptrend PF `1.23`; 2026 Uptrend PF `13.24`).
   - Xem báo cáo kiểm toán chỉ báo chi tiết tại [indicator_audit_report.md](file:///d:/Antigravity/P9/outputs/indicator_audit_report.md). Bàn giao `@backtest` chạy nghiệm thu Đợt 3!

## 6. Hệ Thống 6 Tín Hiệu 3 Bậc (Mạnh / Trung bình / Yếu — Đợt 4)
1. **Chuẩn hóa 6 tín hiệu (`vn100/config.py`, `vn100/scoring_model.py`, `vn100/realtime_scanner.py`):**
   - Nhóm Uptrend: `UPTREND_STRONG`, `UPTREND_MEDIUM`, `UPTREND_WEAK`.
   - Nhóm Vùng Đáy: `BOTTOM_STRONG`, `BOTTOM_MEDIUM`, `BOTTOM_WEAK`.
   - Còn lại: `NEUTRAL`. Bổ sung đầy đủ các cột `bottom_tier`, `uptrend_tier`, `signal_family`, `signal_tier` trong `score_dataframe()` và `latest_scan.json`/`csv`; `AlertManager` kích hoạt cảnh báo đẩy cho bậc `STRONG` (`UPTREND_STRONG`, `BOTTOM_STRONG`).
2. **Hiệu chỉnh chống loãng & phân hóa trên IS (`2022–2024`, ZERO lookahead):**
   - Siết điều kiện lọc `MEDIUM` và `WEAK` (yêu cầu chiết khấu thực sự `drawdown_60d_pct <= -9% / -10%`, không lỗ quý gần nhất `q_profit > 0`, thanh khoản `ADTV >= 3 tỷ`, `close > sma_20` cho Uptrend) giúp mật độ tín hiệu trung bình IS gọn ở mức **`17.0` mã/phiên** và phiên live `2026-12-04` ở mức **`34` mã** (`19` `BOTTOM_MEDIUM`, `12` `BOTTOM_WEAK`, `3` `UPTREND_WEAK`, `66` `NEUTRAL` — giảm mạnh từ `78` mã loãng trước đây).
   - **Phân hóa 3 bậc trên IS (`2022–2024`):**
     * `BOTTOM_STRONG`: WR **67.4%**, LN TB **+1.99%**, PF **2.19** > `BOTTOM_MEDIUM`: WR **52.2%**, **+0.29%**, PF **1.09** > `BOTTOM_WEAK`: WR **46.9%**, **-0.54%**, PF **0.86**.
     * `UPTREND_STRONG`: WR **61.0%**, LN TB **+1.04%**, PF **1.32** | `UPTREND_MEDIUM`: WR **58.7%**, **+1.24%**, PF **1.38** > `UPTREND_WEAK`: WR **53.0%**, **+0.71%**, PF **1.19**.
3. **Đánh giá 6 bậc trên OOS (`run_oos_backtest`, `2025-01-01 -> 2026-10-15`):**
   - `UPTREND_STRONG` (**42** lệnh, WR **50.0%**, **+0.81%**, PF **1.20**) > `UPTREND_MEDIUM` (**172** lệnh, WR **48.3%**, **+0.36%**, PF **1.09**) > `UPTREND_WEAK` (**679** lệnh, WR **46.2%**, **-0.13%**, PF **0.97**).
   - `BOTTOM_STRONG` (**73** lệnh, WR **45.2%**, **+0.66%**, PF **1.22**) > `BOTTOM_MEDIUM` (**322** lệnh, WR **43.5%**, **-0.78%**, PF **0.79**) & `BOTTOM_WEAK` (**629** lệnh, WR **45.5%**, **-0.58%**, PF **0.85**).
   - `COMBINED_STRONG`: **115** lệnh (`60` mã), WR **47.0%**, LN TB **+0.71%**, PF **1.21**.
   - Purged CV AUC: Bottom `[0.6250, 0.5657, 0.5196]` (OOS `0.5487`), Uptrend `[0.6217, 0.5495, 0.5294]` (OOS `0.5747`). Bàn giao `@backtest` kiểm định 3 bậc!


## 7. Nâng Cấp Mô Hình v4: Dual-Horizon Multi-Bagger & Stage-2 Tight-Base Ignition (Đợt 5)
1. **Đặc trưng nhân quả đa khung cho sóng tăng bằng lần (`vn100/indicators.py`, `vn100/scoring_model.py`):**
   - Bổ sung vào `compute_stock_technicals_and_flow()` (tính trên 820 phiên trước khi cắt 45 ngày ở live scanner, `min_periods <= 15..60`): `high_504d`, `drawdown_504d_pct`, `high_60d_prev`, `high_120d_prev`, `breakout_60d_pct`, `breakout_120d_pct`, `prior_atr_min_20d`, `prior_bb_squeeze_20d`, `prior_bb_width_min_20d`, `base_range_60d_pct`, `ret_60d_prev5`, `ret_120d`, `vol_thrust_5d`, `pocket_pivots_10d`, và `rs_120d_vs_vnindex` (từ `vnindex_ret_120d`).
   - Bổ sung vào `_add_quant_features()` (tính trên từng lát cắt ngày giao dịch / từng dòng): `bv_yield_pct` (`100/pb_pit`), `earnings_yield_clean`, `pqoq_clean`, `rev_yoy_clean`, `turnaround_surge` (chỉ kích hoạt khi `q_profit > 0`), `dd_stab_252_60`, `dd_stab_504_60`, `ma50_slope_clean`, và các hạng phân vị chéo `cs_pb_rel_sector`, `cs_bv_yield_pct`, `cs_rs_120d_vs_vnindex`, `cs_turnaround_surge`.
2. **Dual-Horizon Calibrated Ensemble (`train_hybrid_models`, `<= 2024-12-31`, Zero Lookahead):**
   - Siết chuẩn Purged Time-Series CV (`2022/2023/2024`) với `max_target_date = va_start - 1d` cho từng fold để chặn tuyệt đối rò rỉ nhãn tương lai.
   - Bổ sung nhánh **Convex Multi-Bagger 110 phiên (`+45% / -13%`, `ML_FEATURES_CONVEX_MB`, `lr_weight=0.55`)** song song với nhánh chiến thuật 35 phiên (`+12%/+13% / -7.5%`).
   - **Purged CV & OOS ROC-AUC (`outputs/backtest_summary.json`):**
     * Tactical 35D: Bottom CV `[0.5986, 0.5866, 0.5230]` -> OOS **`0.5487`** | Uptrend CV `[0.5963, 0.5720, 0.5287]` -> OOS **`0.5747`**.
     * Convex 110D: MB Bottom CV `[0.6945, 0.6249, 0.4670]` -> OOS **`0.5452`** | MB Uptrend CV `[0.7235, 0.5833, 0.4580]` -> OOS **`0.5953`**.
3. **Phân loại Two-Path `UPTREND_STRONG` & Three-Path `BOTTOM_STRONG` + `compute_trade_plan` thích ứng:**
   - `UPTREND_STRONG` gồm **Path 1 (Pullback tiếp diễn)** và **Path 2 (Stage-2 Tight-Base Ignition)**: nền tích lũy chặt trước đó (`prior_atr_min_20d <= 2.60%`, `base_range_60d_pct <= 36%`, `ret_60d_prev5 <= 22%`) + dòng tiền bùng nổ (`vol_thrust_5d >= 2.0`, `vol_ratio_20d >= 1.25`, `cmf_20 >= 0.12`, `obv_slope_10d >= 0.35`, `rs_20d_vs_vnindex >= 4.0`) + dư địa định giá/đảo chiều (`pb_pit <= 1.65` hoặc `pb_pct_rank_3y <= 0.35` hoặc `turnaround_surge >= 0.40` hoặc `drawdown_504d_pct <= -25%`), cho phép `dist_ma20_pct` trong `[4.5%, 21.0%]`.
   - `BOTTOM_STRONG` gồm **Path 1 (Chiết khấu lành mạnh có dư địa tăng bằng lần)**, **Path 2a (Chu kỳ sâu `dd252 [-75%, -40%]`, `pb_pit <= 1.00`, `p_mb_b >= 0.28`, `q_profit > 0`)**, và **Path 2b (Nền ngang tích lũy dài hạn `dd504 <= -25%`, `atr_14_pct <= 1.85%`, `cmf_20 >= 0.08`, `turnaround_surge >= 0.40`)**. Giữ nguyên chặn cứng bẫy giá trị `q_profit <= 0` hoặc `severe_decay`.
   - `compute_trade_plan()`: mở rộng mục tiêu `target_1 = 3.20R` / `target_2 = 4.80R` **chỉ trên `UPTREND_STRONG`** có tín hiệu lồi thực tế (`ml_multibagger_prob >= 0.22` / `dist_ma20_pct > 5.0` / `pb_pit <= 1.50 & vol_thrust_5d >= 1.8`), giữ nguyên biên chuẩn trên `BOTTOM_STRONG` (`1.75R`) và các bộ test tổng hợp (`test_d`, `test_f`, `test_h`, `test_k`).
4. **Kết quả `python vn100_tool.py analyze` (`run_oos_backtest`, `2025-01-01 -> 2026-10-15`):**
   - `UPTREND_STRONG`: **81** lệnh (`42` mã), WR **59.3%**, LN TB **+2.85%**, Trung vị **+0.63%**, PF **1.94** (tăng từ PF `1.20`).
   - `BOTTOM_STRONG`: **75** lệnh (`45` mã), WR **46.7%**, LN TB **+0.90%**, Trung vị **-0.15%**, PF **1.31** (tăng từ PF `1.22`).
   - `COMBINED_STRONG`: **155** lệnh (`68` mã), WR **52.9%**, LN TB **+1.89%**, PF **1.63** (tăng từ PF `1.21`).
   - Phân hóa 3 bậc OOS giữ vững tuyệt đối: `UPTREND` PF **`1.94 > 1.18 > 1.00`**, `BOTTOM` PF **`1.31 > 0.78 / 0.83`**.
   - Kiểm thử tự động sau chỉnh sửa cuối: `tests/test_independent_backtest.py` **11/11 PASS**, `test_01_zero_lookahead_bias` **PASS**.


## 8. Nâng Cấp Hệ Thống v5: Làm Sạch Dữ Liệu, Secular Path 3, Take-Profit & Wave-Ride (Đợt 6)
1. **Làm sạch dữ liệu & sửa lỗi chia tách (`vn100/data_fetcher.py`, `vn100/indicators.py`):**
   - Tích hợp `repair_ssi_unadjusted_islands()` và kiểm tra trôi điều chỉnh chồng lấp (`>0.15%` tự động tải lại toàn bộ lịch sử) trong `fetch_symbol_daily_history()`. Đã sửa dữ liệu thực tế cho `BID`, `MSB`, `VHC` và chuẩn hóa 100 mã (`177,467` dòng, sửa đảo SSI chưa điều chỉnh tại `SJS`: 3, `VJC`: 3, `VRE`: 3) trên `data/raw_stocks/*.parquet` & `data/daily_stocks.parquet`.
   - `compute_stock_technicals_and_flow()`: chuẩn hóa `v_adj` nội bộ cho các chỉ báo khối lượng (`vol_ratio_20d`, `cmf_20`, `obv_slope_10d`, `mfi_14`, `pocket_pivot_flag`, `dist_days_20d`) trong khi giữ nguyên `volume` thô cho `_compute_causal_adtv_bn`; bổ sung `ret_252d`, `runup_*`, `sma20_over_sma50_pct`, `ma50_slope_20d`, `ma200_slope_20d`, `above_ma50_ratio_60d`, `vnindex_ret_252d`, `rs_252d_vs_vnindex`.
   - `attach_fundamentals_pit()`: chặn gãy định giá do SSI cập nhật `sharesOutstanding` trước ngày GDKHQ (`_unsettled_shares_jump` kiểm chứng thêm tăng vốn chủ / giảm BVPS).
2. **Secular Compounder Path 3 & Causal Take-Profit (`vn100/config.py`, `vn100/scoring_model.py`):**
   - Bổ sung `TAKE_PROFIT_SIGNALS = ("TAKE_PROFIT_STRONG", "TAKE_PROFIT_MEDIUM")` trong `config.py` (giữ nguyên `SIGNAL_TYPES_6` & `HIGH_CONVICTION_SIGNALS`).
   - Nâng cấp `compute_rule_subscores()` với hỗ trợ định giá GARP cho cổ phiếu tăng trưởng bền vững, tích hợp `compute_take_profit_signals()` (Weinstein Stage-3 + Parabolic Climax) và nhánh Path 3 `is_secular_up` trong `score_dataframe()`.
3. **Wave-Ride Exit & Take-Profit Audit (`vn100/independent_backtest.py`):**
   - Tích hợp `_update_waveride_state()`, Wave-Ride `_simulate_trade_path()` và `run_portfolio_simulation()` có điều kiện cổng `has_waveride` + `exec_mode == "next_open"` + `exit_mode == "trade_plan_trailing"`, bảo toàn 100% hành vi legacy cho các chế độ `same_close_*` và 11 unit test tổng hợp.
   - Giữ `SIGNAL_TYPES` là 6 tín hiệu vào lệnh và tách đánh giá Take-Profit vào khóa `"take_profit_audit"` trong `run_independent_audit()`.
4. **Kết quả `python vn100_tool.py analyze` & Kiểm thử sau chỉnh sửa cuối:**
   - **OOS ROC-AUC (`2025–2026`):** Bottom = **`0.549`** | Uptrend = **`0.578`**.
   - **OOS Strategies (`2025-01-01 -> 2026-10-15`):** `UPTREND_STRONG` (**91** lệnh, WR **56.0%**, PF **1.88**) > `UPTREND_MEDIUM` (**254**, WR **50.8%**, PF **1.17**) > `UPTREND_WEAK` (**722**, WR **46.8%**, PF **1.01**); `BOTTOM_STRONG` (**75**, WR **44.0%**, PF **1.19**) > `BOTTOM_MEDIUM` (**350**, WR **43.7%**, PF **0.83**) & `BOTTOM_WEAK` (**640**, WR **44.8%**, PF **0.86**); `COMBINED_STRONG` (**165**, WR **50.3%**, PF **1.56**).
   - **Kiểm thử tự động:** `python -m unittest tests/test_independent_backtest.py -v` -> **11/11 OK** (`1.676s`).
