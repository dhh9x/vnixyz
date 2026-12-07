# Báo Cáo Tổng Kết Điều Phối Dự Án — VN100 Bottom & Uptrend Radar

Người lập: `pm` | Phạm vi: 3 bộ phận `quant-research`, `backtest`, `frontend`.

## 1. Kết luận nghiệm thu

| Hạng mục | Kết quả |
|---|---|
| Unit test toàn cục (`python -m unittest discover -s tests -v`) | **24/24 PASS** (3.1s) |
| Zero lookahead (train/CV/chọn đặc trưng ≤ 2024-12-31) | Đạt: `test_01_zero_lookahead_bias`, `test_g_causal_zero_lookahead_invariance` pass. Rà soát `scoring_model.py`: mốc `2025/2026` chỉ xuất hiện ở `run_oos_backtest` (cửa sổ đánh giá), `split_date=2024-12-31` mặc định cho huấn luyện. |
| Vòng phản hồi khép kín | Đạt: quant R1 (#12) → backtest (#13) → quant R2 (#14) → backtest (#15) |
| KPI OOS: lợi nhuận dương, PF > 1.10 | Đạt: **+11.41%**, PF **1.37** |
| KPI Front-End real-time (SSE + PWA) | Đạt (xem mục 4) |

## 2. Tiến hóa chỉ số OOS 2025-01-01 → 2026-10-15 (HOSE T+2.5, `next_open`, 0.55% RT, 500M VND)

| Chỉ tiêu | Baseline | Trước R1 | Round 1 | **Round 2** |
|---|---:|---:|---:|---:|
| Tổng lợi nhuận | -18.33% | -14.88% | -4.49% | **+11.41%** |
| NAV cuối kỳ (VND) | 408.33M | 425.59M | 477.54M | **557.06M** |
| Max Drawdown | -41.29% | -33.81% | -9.84% | **-9.96%** |
| Sharpe | -0.41 | -0.47 | -0.44 | **0.70** |
| Số lệnh | 240 | 152 | 30 | **72** |
| Win Rate | 44.58% | 46.71% | 33.33% | **52.78%** |
| Profit Factor | 0.844 | 0.845 | 0.76 | **1.37** |
| OOS ROC-AUC Bottom | 0.535 | 0.535 | 0.495 | **0.555** |
| OOS ROC-AUC Uptrend | 0.582 | 0.582 | 0.577 | **0.577** |

Ghi chú: mức "-16.05% / PF 0.66" trong charter là số trước đó; snapshot baseline thực tế trong `independent_backtest_baseline.json` là -18.33% / PF 0.844.

Chi tiết Round 2 (danh mục): `STRONG_BOTTOM_ZONE` 47 lệnh, WR 55.3%, PF 1.58; `STRONG_UPTREND_BUY` 25 lệnh, WR 48.0%, PF 1.11; `TRAILING_STOP` phục hồi 9 lệnh (WR 100%); 12 ngành, `Banks` còn 23/72 lệnh.

## 3. Công việc từng bộ phận

- **quant-research**: sửa lỗi làm tròn giá `< 1000` trong `compute_trade_plan`; đặc trưng ATR-normalized + cross-sectional `cs_*`; ensemble `0.65 Logistic + 0.35 HistGBM`; Purged CV 3 fold (embargo ≥ 45 phiên); R2: nới điều kiện `STRONG_BOTTOM_ZONE`, ML-led `STRONG_UPTREND_BUY` chống đuổi giá, hạ `trail_trigger` về 1.15R/1.20R. Ghi chú: `outputs/quant_research_notes.md`.
- **backtest**: bổ sung `exit_reason_breakdown`, `sector_breakdown`, `is_vs_oos_breakdown`, `skip_reason_breakdown`; thêm test nhân quả (`test_g`, `test_h`); chẩn đoán baseline (#7), phản hồi R1 (#13, `outputs/backtest_feedback_to_quant.md`), nghiệm thu R2 (`outputs/independent_backtest_report.md`).
- **frontend**: `SignalStreamHub` (async pub/sub, `asyncio.Lock`, `asyncio.to_thread`), `GET /api/stream` (`?once=1`) + `/api/stream/status`, broadcast <1s khi `/api/scan?refresh=1` hoặc `/api/alerts/test`; PWA có EventSource auto-reconnect + fallback polling, toast, âm báo Web Audio, Web/SW Notification, lọc Watchlist/Strong, xác suất ML, 4 trụ cột, trade plan T+2.5, Copy tín hiệu, đa kênh Zalo/Telegram/Ntfy/Webhook; thêm test `TestSignalStreamHubAsync` và `test_08`.

## 4. Rủi ro & hạn chế còn lại (cần minh bạch)

1. **OOS không còn "tinh khiết"**: Round 2 được tinh chỉnh sau khi đọc phản hồi từ backtest trên chính cửa sổ 2025–2026 (chẩn đoán theo năm/ngành/exit). Quant khẳng định các quyết định được kiểm chứng lại trên IS ≤ 2024, nhưng ảnh hưởng gián tiếp của phản hồi OOS là có thể (selection bias). Kết quả +11.41% nên coi là ước lượng lạc quan; cần theo dõi forward-test thực (`data/alerts.db`) để xác nhận.
2. **Thua VN-Index** cùng kỳ (+33.76%) và VN100 Equal-Weight (+14.86%); tỷ trọng giải ngân TB chỉ 35.9%.
3. **`STRONG_UPTREND_BUY` yếu**: signal audit PF 0.80 (44 lệnh, WR 36.4%); năm 2026 PF 0.26 (9 lệnh, WR 33.3%); OOS Uptrend AUC không cải thiện (0.577 vs 0.582). Lợi nhuận danh mục chủ yếu đến từ `STRONG_BOTTOM_ZONE` và năm 2025 (2026: Bottom PF 0.86).
4. **Mẫu nhỏ**: 72 lệnh danh mục, AUC ~0.55; ngưỡng ý nghĩa thống kê thấp. 2022 (IS) vẫn âm (-3.27%).
5. `data/alerts.db`: chưa có cảnh báo thật nào có phiên kế tiếp để đối chiếu forward.

## 5. Đề xuất tiếp theo
- Forward-test tối thiểu 1–2 quý trước khi dùng vốn thật; không tinh chỉnh thêm trên cửa sổ 2025–2026 (hoặc dành riêng một cửa sổ holdout mới từ 2026-10-16).
- Cải thiện `STRONG_UPTREND_BUY` theo chế độ thị trường 2026; kiểm tra độ nhạy ngưỡng.
- Giám sát SSE khi triển khai thực (nhiều subscriber, reconnect trên mobile).

## 6. Đợt 2: Kiểm toán chỉ số cơ bản, Public URL & Zalo Bot

**quant-research** (#25) — sửa gốc rễ chỉ số cơ bản:
- `indicators.py`: bỏ nhân đôi `adj_ratio` lên `sharesOutstanding` (TCB `pe_pit` 11.37 → **7.94**, `pb_pit` 1.73 → **1.22**); ghép `close_raw` với `eps`/`bv`.
- `data_fetcher.py`: bổ sung VCI `INCOME_STATEMENT` (LNST công ty mẹ) và `BALANCE_SHEET` (VCSH công ty mẹ) thay cho `equity_est` gồm cổ đông thiểu số; backfill các quý thiếu → 100/100 mã có `profit_yoy_pct`, `rev_yoy_pct`, `pe_pit`, `pb_pit`, `roe_pct` (PM kiểm lại trên panel 2026-12-04: 0 NaN).
- Tái huấn luyện `models.pkl` (≤ 2024-12-31).

**backtest** (#26) — kiểm định lại, test độc lập 8/8, không lookahead (`merge_asof backward` theo `available_date`):

| OOS 2025→2026-10 | Baseline | R2 trước sửa | **R2 sau sửa** |
|---|---:|---:|---:|
| Lợi nhuận | -18.33% | +11.41% | **+5.63%** |
| Profit Factor | 0.844 | 1.37 | **1.18** |
| Win Rate | 44.58% | 52.78% | **47.95%** |
| MaxDD | -41.29% | -9.96% | **-15.07%** |
| Sharpe | -0.41 | 0.70 | **0.38** |
| AUC Bottom / Uptrend | 0.535 / 0.582 | 0.555 / 0.577 | **0.551 / 0.575** |
| `STRONG_BOTTOM_ZONE` DM | - | 47 lệnh, PF 1.58 | 45 lệnh, PF 1.24 |
| `STRONG_UPTREND_BUY` DM | - | 25 lệnh, PF 1.11 | 28 lệnh, PF 1.12 |

Kết luận: KPI (lãi dương, PF > 1.10) vẫn đạt nhưng mức +11.41% ở mục 2 là do dữ liệu cơ bản sai; **số liệu đúng là +5.63% / PF 1.18** (biên PF trên ngưỡng 1.10 mỏng). Walk-forward: 2022 -3.79%, 2023 +12.65%, 2024 +16.15%.

**frontend** (#23) — `serve --public` (Cloudflare Quick Tunnel, `cloudflared` đã cài qua winget; tự test sống `/`, `/api/stream/status`, `/api/stream?once=1` đều 200, tiến trình test đã dọn — PM xác nhận không còn `cloudflared` hay cổng 8000/8765 nào đang listen); thẻ truy cập 4G/5G + QR; hướng dẫn 4 bước Zalo Bot Platform và ô test token/sinh `.env` trong tab `Kênh & Cảnh báo`; endpoint Zalo khớp docs hiện hành (giới hạn 2000 ký tự → chunk ≤ 1900); `.env.example` có `PUBLIC_DASHBOARD_URL`.

**Kiểm tra tích hợp của PM**: `python -m unittest discover -s tests` → **26/26 PASS**; `serve --help` có `--public`.

**Lưu ý còn lại**
- Một số mã vẫn có giá trị cơ bản bất thường về kinh tế dù khớp 100% nguồn SSI: `PNJ` (`pe_pit` 3.56, `pb_pit` 0.46, `profit_yoy` -151.8%), `PAN` (3.10 / 0.69), `FPT` `rev_yoy` -20.05%, `NVL` `profit_yoy` +227%. Đây là dữ liệu nguồn, không phải lỗi pipeline; nên cân nhắc cờ cảnh báo/loại ngoại lai khi chấm điểm cơ bản.
- `outputs/latest_scan.json` (22:41) được tạo trước khi dựng lại `fundamentals.parquet` (22:52): cần chạy `python vn100_tool.py scan` để làm mới trước khi dùng.
- Các hạn chế OOS ở mục 4 (selection bias, thua VN-Index, `STRONG_UPTREND_BUY` yếu năm 2026) vẫn áp dụng.

## 7. Đợt 3: Mô hình v3, sửa chia tách P/E-P/B, chặn bẫy giá trị, URL cố định

**quant-research** (#36): sửa sụt gãy giả P/E–P/B qua ngày GDKHQ (`unabsorbed_split`), không dùng `pe`/`pb` SSI mới nhất cho quá khứ; thêm `q_profit(_bn)`, `profit_qoq_pct`, `net_margin_pct`, `debt_equity`, `fund_warning`; winsorize YoY; chặn `STRONG_*` khi `q_profit <= 0`; sửa `u_macro` (`_ramp_low` → `_ramp_high`); thêm RS vs VN-Index/độ dốc MA20 vào `u_tech`; sửa nhãn "Định giá rẻ" trong `_build_reasons_vi`; báo cáo `outputs/indicator_audit_report.md`. Huấn luyện ≤ 2024-12-31, embargo ≥ 50 phiên.

**backtest** (#37): test độc lập 10/10 (thêm `test_i_split_cliff_invariance`, `test_j_value_trap_guard_q_profit_negative`), không lookahead.

| OOS 2025→2026-10 | Baseline | R2 sau sửa cơ bản | **v3** |
|---|---:|---:|---:|
| Lợi nhuận | -18.33% | +5.63% | **+10.52%** |
| NAV (VND) | 408.33M | 528.13M | **552.60M** |
| Profit Factor | 0.844 | 1.18 | **1.34** |
| Win Rate | 44.58% | 47.95% | **51.95%** |
| MaxDD | -41.29% | -15.07% | **-12.90%** |
| Sharpe | -0.41 | 0.38 | **0.61** |
| Số lệnh | 240 | 73 | 77 |
| AUC Bottom / Uptrend | 0.535 / 0.582 | 0.551 / 0.575 | **0.549 / 0.575** |
| `STRONG_UPTREND_BUY` DM | - | 28 lệnh, PF 1.12 | 30 lệnh, PF 1.48 (2026: 5 lệnh) |
| `STRONG_BOTTOM_ZONE` DM | - | 45 lệnh, PF 1.24 | 47 lệnh, PF 1.25 |

Walk-forward v3: 2022 -11.52%, 2023 +18.46%, 2024 +14.22%, OOS +10.52%. Lưu ý: cải thiện `STRONG_UPTREND_BUY` 2026 dựa trên chỉ 5 lệnh (PF 13.24) — mẫu quá nhỏ; signal-audit `STRONG_BOTTOM_ZONE` chỉ PF 1.04. Vòng này dùng lại cửa sổ OOS 2025–2026 nhiều lần để đánh giá nên rủi ro selection bias tăng thêm; backtest không gửi vòng phản hồi thứ hai cho quant trong đợt này.

**frontend** (#34): `serve --permanent` / `--tunnel-mode [auto|cloudflare-named|tailscale-funnel|ngrok-static|quick]`, `setup-url`, `start_permanent_radar.bat`; đã cài qua winget `cloudflared`, `ngrok`, `tailscale`; `Dockerfile` (HF Spaces/Render, `.dockerignore` loại `.env`, `alerts.db`, `tests/`), `render.yaml`, [PERMANENT_URL_GUIDE.md](file:///d:/Antigravity/P9/docs/PERMANENT_URL_GUIDE.md); `GET /api/tunnel/status` che secret (`***`), `POST /api/tunnel/config` chỉ nhận loopback trực tiếp và trả 403 khi có header proxy; Zalo Bot thu gọn vào `<details>`; UI hiển thị P/E, P/B, ROE, `% DT/LNST YoY`, `LNST Quý`, `Nợ/VCSH`, huy hiệu `fund_warning`.

**Kiểm tra tích hợp của PM (2026-12-07)**
- `python -m unittest discover -s tests` → **30/30 PASS**.
- `python vn100_tool.py scan --no-alert` → làm mới `outputs/latest_scan.json` (100 mã, đủ cột cơ bản mới, không thiếu cột).
- **VCB** quanh GDKHQ 2025-03-12 (giá raw -31%): `pe_pit` 15.63 → 16.10, `pb_pit` 2.85 → 2.93; biến động ngày tối đa trong 2025-02-25→05-05 là 7% — hết sụt giả.
- **PNJ**: `NEUTRAL`, cảnh báo "Quý gần nhất lỗ (-257 tỷ)". **VTP** (P/B 3.69) và **GAS** (2.37) chỉ ghi "vùng thấp 3 năm của mã"; **TCB** pe 7.94/pb 1.22, **FPT** 8.54/2.06, **CMG** 11.5/1.34 hợp lý.
- Phiên 2026-12-04 không có tín hiệu `STRONG_*` nào (chỉ WATCH/EARLY), nên chưa kiểm chứng được tín hiệu mạnh live.
- Chưa tự chạy tunnel thật (cần token/tài khoản); chỉ xác minh qua unit test (bảo mật 403, che secret), file `Dockerfile`, `.bat`, tài liệu; không có tiến trình `cloudflared`/`ngrok`/cổng 8000/7860 nào đang treo.
- Đã `docker build`? **Chưa** — Dockerfile chưa được build thử trong phạm vi này.

## 8. Đợt 4: Hệ thống 6 tín hiệu 3 bậc, Giao diện gọn Sticky & `deploy-hf`

**quant-research** (#46): chuẩn hóa 6 tín hiệu (`UPTREND_STRONG/MEDIUM/WEAK`, `BOTTOM_STRONG/MEDIUM/WEAK` + `NEUTRAL`), xuất `bottom_tier`, `uptrend_tier`, `signal_family`, `signal_tier`; siết ngưỡng trên IS `<= 2024-12-31` chống loãng (mật độ live giảm từ 78 mã cũ xuống 34 mã, 66 mã `NEUTRAL`). Đồng bộ `AlertManager` và `_apply_live_microstructure_and_signals` trong `realtime_scanner.py`.

**backtest** (#48): nâng cấp `SIGNAL_TYPES` và bổ sung `tier_evaluation` (IS vs OOS) trong `independent_backtest_summary.json` / `independent_backtest_report.md`; test độc lập **11/11 PASS** (thêm `test_k_six_tier_evaluation_and_legacy_alias_compat`).

| OOS 2025→2026-10 | Baseline | Đợt 3 (v3) | **Đợt 4 (6 tín hiệu 3 bậc)** |
|---|---:|---:|---:|
| Lợi nhuận | -18.33% | +10.52% | **+8.83%** |
| NAV (VND) | 408.33M | 552.60M | **544.17M** |
| Profit Factor | 0.844 | 1.34 | **1.29** |
| Win Rate | 44.58% | 51.95% | **51.32%** |
| MaxDD | -41.29% | -12.90% | **-13.13%** |
| Sharpe | -0.41 | 0.61 | **0.53** |
| Số lệnh | 240 | 77 | **76** |

Phân hóa 3 bậc (`tier_evaluation`):
- **IS (`2022–2024`)** đơn điệu hoàn toàn: `UPTREND` Mạnh (`PF 1.39`, WR `60.9%`) > Trung bình (`PF 1.29`, WR `57.4%`) > Yếu (`PF 1.22`, WR `53.4%`); `BOTTOM` Mạnh (`PF 1.87`, WR `66.7%`) > Trung bình (`PF 1.06`, WR `52.0%`) > Yếu (`PF 0.84`, WR `47.1%`).
- **OOS (`2025–2026`)**: `UPTREND` đơn điệu (`Mạnh` `PF 1.17` > `TB` `1.08` > `Yếu` `0.92`); `BOTTOM_STRONG` (`PF 1.04`, CD `PF 1.15`) vượt trội `BOTTOM_MEDIUM` (`PF 0.70`) & `BOTTOM_WEAK` (`PF 0.84`). Lưu ý: `BOTTOM_MEDIUM` và `BOTTOM_WEAK` trên OOS vẫn âm (PF < 1.0), và năm 2026 `UPTREND_STRONG` mới có 4 lệnh (WR 75%, PF 7.42).

**frontend** (#49):
- `vn100/web_app.py`: ẩn `NEUTRAL` mặc định (`isActionableSignal`), bảng 8 cột `table-layout: fixed` (`width: 100%`, không cuộn ngang trên desktop), ghim `header` (`position: sticky; top: 0; z-index: 60`) và `#radar-table-wrap thead th` (`position: sticky; top: var(--header-offset, 46px); z-index: 40`) dùng `html, body { overflow-x: clip; }` + `overflow: visible` trên `#radar-table-wrap` (desktop) + `ResizeObserver` cập nhật `--header-offset`; bổ sung bảng `#indep-tier-tbl`; đồng bộ `_SCAN_EXPORT_COLS` & `vn100/notifier.py`.
- `vn100_tool.py` & `.dockerignore`: thêm lệnh `deploy-hf` (`--token`, `--space`, `--wait/--no-wait`, `--private`) sử dụng `huggingface_hub.HfApi`, tự sinh `README.md` YAML frontmatter `app_port: 7860`, set `PUBLIC_DASHBOARD_URL`, loại trừ `data/raw_stocks/`, `data/alerts.db*`, `.env*`, `graphify-out/`, `tests/`.

**Kiểm tra tích hợp của PM (Đợt 4)**
- `python -m unittest discover -s tests -v` → **33/33 PASS** (`3.073s`).
- `python vn100_tool.py scan --no-alert` → làm mới `outputs/latest_scan.json` (100 mã): `BOTTOM_MEDIUM`: 19, `BOTTOM_WEAK`: 12, `UPTREND_WEAK`: 3, `NEUTRAL`: 66; đủ 4 cột `bottom_tier`, `uptrend_tier`, `signal_family`, `signal_tier`; `PNJ` giữ `NEUTRAL` + cảnh báo `"Quý gần nhất lỗ (-257 tỷ)"`.
- `python vn100_tool.py deploy-hf --help` → hiển thị đầy đủ `--token`, `--space`, `--wait/--no-wait`, `--private`.
- Kiểm tra trực tiếp `vn100/web_app.py`: xác nhận CSS `overflow-x: clip`, `position: sticky`, `table-layout: fixed`, bảng 8 cột (`Mã`, `Tín hiệu`, `Giá (%)`, `Điểm (Đáy | Up)`, `KL | NN 5D`, `Vùng Mua`, `Cắt Lỗ`, `Mục Tiêu (R:R)`), JS lọc ẩn `NEUTRAL` mặc định. (Chưa chạy `deploy-hf` thật lên Hugging Face vì cần `HF_TOKEN` người dùng; mới kiểm chứng qua mock test `test_12`.)

## 9. Đợt 5: Tối ưu RAM < 300MB & Sẵn sàng Render.com Free 24/7

**quant-research** (#59) — tối ưu RAM `run_realtime_scan()` trong `vn100/realtime_scanner.py`:
- `_read_recent_daily_stocks()` chỉ đọc `_SCAN_STOCK_COLS` (21 cột) với `filters=[("date", ">=", cutoff)]` (~1,350 ngày cho `trailing_sessions=820`).
- Lọc sớm cửa sổ thời gian cho index/macro/events, tính technicals + fundamentals từng mã rồi cắt ngay về 45 ngày gần nhất trước `pd.concat`, giải phóng bằng `gc.collect()` + `pyarrow.default_memory_pool().release_unused()`.

**frontend** (#57) — sẵn sàng GitHub (<100MB) & Render.com Free (512MB RAM):
- `vn100/web_app.py`: `_load_stock_detail_sync()` đọc có lọc 1 mã + tối đa 17 cột từ `feature_panel_2020_2026.parquet`; nếu file này không có (trên GitHub/Render), tự fallback đọc riêng 1 mã từ `daily_stocks.parquet` + `fundamentals.parquet` tính 180 nến & chỉ báo PIT.
- Tạo `.gitignore` (loại `data/feature_panel_2020_2026.parquet` 111.76 MB, `data/raw_stocks/`, `data/alerts.db*`, `.env*` trừ `.env.example`, `graphify-out/`, `.venv/`), cập nhật `.dockerignore`, `Dockerfile` (`MALLOC_ARENA_MAX=2`, `--workers 1`), `render.yaml` (`plan: free`, `PYTHON_VERSION: "3.12"`, `MALLOC_ARENA_MAX: "2"`, `healthCheckPath: /api/stream/status`).
- Cập nhật UI `#tab-alerts` và `docs/PERMANENT_URL_GUIDE.md`: đưa **Render.com Free** (`0đ/tháng`, 24/7 Cloud, không cần thẻ Visa, kèm UptimeRobot ping 5 phút) làm phương án Cloud chính; ghi rõ **Hugging Face Spaces Docker** yêu cầu **HF PRO ($9/tháng)** (lỗi `402` ở gói Free). Bổ sung `test_13_api_stock_detail_fallback_without_feature_panel`.

**Kiểm tra tích hợp của PM (Đợt 5)**
- `python -m unittest discover -s tests -v` → **34/34 PASS** (`6.092s`).
- Đo Peak RSS trực tiếp trên tiến trình Python sạch bằng `psutil`:
  - `run_realtime_scan(save_outputs=False, dispatch_alerts=False)`: **PeakRSS `271.4 MB`**, CurrentRSS `214.8 MB` (`21.86s`, `< 320 MB` và dưới xa ngưỡng `512 MB`; quant báo khớp 100/100 số liệu ở thời điểm 03:10, khi PM chạy lại lúc 08:06 ngày 07/12 có 92/100 trùng tín hiệu do dữ liệu live SSI cập nhật theo ngày mới).
  - `_load_stock_detail_sync("VCB")` (có `feature_panel`): **PeakRSS `245.1 MB`**.
  - `_load_stock_detail_sync("VCB")` (mô phỏng thiếu `feature_panel` — fallback): **PeakRSS `272.5 MB`**, `180` nến.
- Xác nhận `.gitignore` loại `data/feature_panel_2020_2026.parquet` (111.76 MB); không còn file non-ignored nào > 20 MB gây lỗi push GitHub. (Chưa đẩy GitHub/Render thật trong phiên này vì cần tài khoản người dùng.)

## 10. Tệp chính
[README.md](file:///d:/Antigravity/P9/README.md) · [independent_backtest_report.md](file:///d:/Antigravity/P9/outputs/independent_backtest_report.md) · [backtest_feedback_to_quant.md](file:///d:/Antigravity/P9/outputs/backtest_feedback_to_quant.md) · [quant_research_notes.md](file:///d:/Antigravity/P9/outputs/quant_research_notes.md) · [backtest_2025_2026_report.md](file:///d:/Antigravity/P9/outputs/backtest_2025_2026_report.md)
