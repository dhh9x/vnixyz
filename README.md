# VN100 Bottom & Uptrend Radar (2020–2026)

Hệ thống nghiên cứu định lượng và quét cảnh báo **real-time** xác định **điểm đáy / vùng đáy** và **điểm bắt đầu uptrend để mua** cho toàn bộ 100 cổ phiếu rổ **VN100** trên thị trường chứng khoán Việt Nam.

## Cấu trúc dự án
- [vn100_tool.py](file:///d:/Antigravity/P9/vn100_tool.py) — CLI chính (`sync`, `analyze`, `audit-backtest`, `scan`, `watch`, `serve`, `discover-zalo`, `test-alert`, `pipeline`).
- [vn100/config.py](file:///d:/Antigravity/P9/vn100/config.py) — Endpoint API (SSI iBoard, Vietcap IQ, DNSE, CafeF, Yahoo Finance, WorldBank), lịch lãi suất điều hành NHNN (2019–2026).
- [vn100/data_fetcher.py](file:///d:/Antigravity/P9/vn100/data_fetcher.py) — Tải dữ liệu lịch sử 2020–2026 (giá điều chỉnh/thô, khối ngoại, sổ lệnh, BCTC theo quý Point-in-Time, vĩ mô, sự kiện doanh nghiệp) với cache Parquet tăng dần.
- [vn100/indicators.py](file:///d:/Antigravity/P9/vn100/indicators.py) — Bộ tính chỉ số nhân quả (Technical, Money Flow, Point-in-Time Fundamental, Độ rộng thị trường, Vĩ mô, Sự kiện).
- [vn100/events_analyzer.py](file:///d:/Antigravity/P9/vn100/events_analyzer.py) — Thống kê lịch sử điểm đáy và điểm bắt đầu uptrend (2020–2026), phân rã theo ngành & chu kỳ vĩ mô.
- [vn100/scoring_model.py](file:///d:/Antigravity/P9/vn100/scoring_model.py) — Chấm điểm lai (Rule 4 trụ cột + HistGBM Out-of-Sample), tính kế hoạch giao dịch (`compute_trade_plan`) & Backtest 2025–2026 chuẩn T+2.5 HOSE.
- [vn100/independent_backtest.py](file:///d:/Antigravity/P9/vn100/independent_backtest.py) — Kiểm toán backtest độc lập HOSE T+2.5 (khớp giá mở cửa T+1, khóa trần/sàn, chi phí + trượt giá 0.55%, mô phỏng danh mục 500M VND, kiểm định đa chế độ).
- [vn100/realtime_scanner.py](file:///d:/Antigravity/P9/vn100/realtime_scanner.py) — Quét real-time SSI iBoard, chuẩn hóa khối lượng intraday, điều chỉnh vi cấu trúc, lưu & gửi cảnh báo.
- [vn100/notifier.py](file:///d:/Antigravity/P9/vn100/notifier.py) — Định dạng và đẩy tín hiệu đa kênh Mobile (Zalo Bot Platform, Telegram HTML, Ntfy.sh Push, Webhook).
- [vn100/web_app.py](file:///d:/Antigravity/P9/vn100/web_app.py) — Giao diện Web Dashboard & Mobile PWA (`manifest.webmanifest`, `sw.js`) tại `http://127.0.0.1:8000`.

## Hướng dẫn sử dụng nhanh
```powershell
# 1. Cài đặt thư viện
python -m pip install -r requirements.txt

# 2. Chạy trọn bộ: Tải dữ liệu 2020-2026 -> Phân tích Đáy/Uptrend & Train/Backtest -> Quét Real-Time
python vn100_tool.py pipeline

# Hoặc chạy từng bước:
python vn100_tool.py sync            # Tải/cập nhật dữ liệu lịch sử VN100
python vn100_tool.py analyze         # Xuất báo cáo & train mô hình
python vn100_tool.py audit-backtest  # Kiểm toán backtest độc lập HOSE T+2.5 (500M VND)
python vn100_tool.py scan            # Quét live 1 lần + ghi nhận cảnh báo
python vn100_tool.py watch --interval 60   # Giám sát real-time liên tục mỗi 60 giây
python vn100_tool.py serve           # Mở Web Dashboard tại http://127.0.0.1:8000
python vn100_tool.py serve --mobile  # Mở rộng 0.0.0.0 & hiện IP Wi-Fi để mở trên điện thoại
```

## Cảnh báo Real-Time (SSE) trên Web/PWA
- `GET /api/stream` (Server-Sent Events, `?once=1` để chỉ nhận snapshot đầu rồi đóng) và `GET /api/stream/status` do `SignalStreamHub` (async pub/sub, quét trong worker thread, không chặn event loop) phục vụ. Sự kiện: `snapshot`, `scan_update`, `signal_alert`, `heartbeat`. Bấm `/api/scan?refresh=1` hoặc `/api/alerts/test` sẽ đẩy tới mọi client đang mở stream trong <1s.
- Giao diện: bảng gọn 8 cột vừa khít chiều ngang (`table-layout: fixed`, zero horizontal scroll trên PC), **ẩn hoàn toàn `NEUTRAL` mặc định**, Sticky Header (`position: sticky`) & Sticky Table Title (`--header-offset`), hiển thị 6 bậc tín hiệu (`UPTREND_STRONG/MEDIUM/WEAK`, `BOTTOM_STRONG/MEDIUM/WEAK`), badge `● LIVE STREAM` + trạng thái phiên HOSE, toast nổi, âm báo (Web Audio), Web/Service Worker Notification, lọc theo nhóm/bậc/`★ Watchlist`, modal chi tiết (ML%, 4 trụ cột, chỉ số cơ bản & `fund_warning`, kế hoạch T+2.5, biểu đồ, Copy tín hiệu). Tự reconnect, fallback polling khi mất kết nối.

## Kết quả kiểm định OOS 2025-01-01 → 2026-10-15 (HOSE T+2.5, `next_open`, phí+trượt giá 0.55%, 500M VND)
| | Baseline | Đợt 3 (v3) | Đợt 4 (6 tín hiệu) | v5 (Wave-Ride) | V10 (`5+1` SW + Signal TP/SL) | V11 (Opt 6-Phase) | **V12 (`V12a_nba_oi`)** |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tổng lợi nhuận | -18.33% | +10.52% | +8.83% | +40.95% | +43.59% | +51.75% | **+52.65%** |
| Profit Factor | 0.844 | 1.34 | 1.29 | 2.09 | 2.71 | 3.60 | **3.70** |
| Win Rate | 44.58% | 51.95% | 51.32% | 51.32% | 47.06% | 51.28% | **51.28%** |
| Max Drawdown | -41.29% | -12.90% | -13.13% | -12.51% | -11.55% | -7.01% | **-7.27%** |
| Sharpe | -0.41 | 0.61 | 0.53 | 1.36 | 1.60 | 2.00 | **2.02** |

- **V12 (`V12a_nba_oi`, đang chạy live):** **39** lệnh OOS, PF excl. top-3 **`1.81`** (vs V10 `1.52`, V11 `1.75`), PF 2025 **`4.39`** / 2026 **`2.41`**, giải ngân TB **`43.2%`**, `models.pkl` ~**`909 KB`**. Bỏ nhánh `xs`, dùng `abs_resid_atr` (`OOS26 corr(score, ATR)` `-0.04 / -0.003`), bỏ 6 biến breadth/macro + 3 biến ATR khỏi base rankers (`nf_b/u = 37/42`), thêm `order_imbalance_pct`, giữ nguyên 4 mô hình precision (`54/44`), giữ P3 (`mkt_pct_above_ma50 >= 45` & `VN-Index >= MA200`) và P5 (gộp `BOTTOM_STRONG` → `BOTTOM_MEDIUM`, giữ tên tín hiệu tương thích API). Đơn điệu cả IS (`U_S 1.40 > U_M 1.33 > U_W 1.07`) lẫn OOS (`U_S 2.45 > U_M 1.27 > U_W 1.11`, `B_M 1.29 > B_W 1.14`).
- **Tối ưu 6 giai đoạn (`opt/six-phases`, V11):** **39** lệnh OOS, PF excl. top-3 **`1.75`**, PF 2025 **`4.39`** / 2026 **`2.22`**, giải ngân TB **`42.7%`**.
  - **Giữ (KEPT):** P1 kỷ luật IC theo ngày + A/B news (`B: news OFF` sạch); P2 trung hòa biến động `c_resid` (`corr(score, ATR)` `0.71 → 0.06`, OOS 2026 IC `-0.12 → +0.03`, HO 14d `~+0.30`); P3 mức giải ngân `{0.33, 0.67, 1.0}` từ `mkt_pct_above_ma50 >= 45` & `VN-Index >= MA200` (chọn trên IS 2020–24); P5 bỏ `model_mb_bottom*` & gộp `BOTTOM_STRONG` vào `BOTTOM_MEDIUM` (giữ tên tín hiệu tương thích API).
  - **Hoàn nguyên (REVERTED):** P4 meta-labeling (CV AUC `0.38–0.45`, IC `-0.12..-0.26`); P6 breakeven stop `5%/6%` (làm xấu mọi chỉ số trên IS 2022–24) & lọc sự kiện (thiếu cột ngày sự kiện dự kiến trước nhân quả).
- **Kiến trúc V10 (`V10_5p1_SW_SM`):** Dual-Target + Precision ML (`lowmae`/`sym6`, `models.pkl` ~`1.02 MB`), cơ chế danh mục `5 Core + 1 Super-Wave Overflow` (`0.80x`, `base_div = 5.8`, tối đa `2` mã/ngành), cắt lỗ sớm theo tín hiệu (`SL_SIG_SW_FAIL`, `SL_SIG_SUPPORT_BREAK`, `SL_SIG_B_STRUCT`, `SL_CLOSE_PCT`), thoát đỉnh sóng single-leg không chốt từng phần (`TP_SIG_CLIMAX_PEAK`, `TP_SIG_STAGE3_SMA20`, `TP_SIG_STAGE3_DIST`, `TP_SIG_WAVE_MA50`, safety rail `-22%`), bỏ `TIME_STOP` khi đã vào sóng (`+12%`).
- **Phân hóa 3 bậc (`tier_evaluation`):**
  - **IS (`2022–2024`):** `UPTREND_STRONG` PF `1.42` > `WEAK` `1.26`; `BOTTOM_STRONG` WR **`81.48%`**, PF **`7.58`** > `MEDIUM` `1.42` > `WEAK` `1.13`.
  - **OOS (`2025-01-01 → 2026-10-15`):** `UPTREND` đơn điệu hoàn toàn (`Mạnh` PF **`2.47`** [CD **`2.78`**], Net TB **`+5.45%`** > `TB` `1.20%` [PF `1.31`] > `Yếu` `0.32%` [PF `1.08`]); danh mục **+43.59%** vượt **VN-Index (+33.76%)**.
- Phiên live `2026-12-25` (V12): 41 mã có tín hiệu (`BOTTOM_MEDIUM`: 3, `BOTTOM_WEAK`: 35, `UPTREND_WEAK`: 3), ẩn 59 mã `NEUTRAL`.
- Gồm sửa lỗi P/E–P/B sụt giả qua ngày chia tách (VCB 03/2025), chặn *bẫy giá trị* (`q_profit <= 0`), sửa `u_macro`, thêm RS vs VN-Index & cảnh báo phân phối Stage-3 / Parabolic Climax. Báo cáo kiểm toán chỉ báo: [indicator_audit_report.md](outputs/indicator_audit_report.md).

Huấn luyện/chọn đặc trưng/ngưỡng chỉ dùng dữ liệu ≤ 2024-12-31 (Purged CV, embargo ≥ 50 phiên). Lưu ý: dù V10 đã vượt VN-Index trong kỳ kiểm định `2025-01-01 → 2026-10-15`, thuật toán đã trải qua nhiều vòng tinh chỉnh & rà soát trên dữ liệu OOS lịch sử nên cần forward-test thực tế trước khi giao dịch vốn thật. Chi tiết: [pm_project_report.md](outputs/pm_project_report.md), [independent_backtest_report.md](outputs/independent_backtest_report.md).

Kiểm thử: `python -m unittest discover -s tests -v` (50 test OK).

## URL cố định dài hạn & Triển khai Cloud 24/7
- **Cloud 24/7 miễn phí — Render.com Free (khuyên dùng, 0đ/tháng, 512MB RAM, không cần bật PC, không cần thẻ Visa)**:
  - Đẩy repo lên GitHub (`.gitignore` tự loại trừ `data/feature_panel_2020_2026.parquet` 111.76 MB vượt giới hạn 100 MB của GitHub; các file còn lại đều `< 20 MB`, không cần Git LFS), sau đó bấm triển khai 1 chạm tại https://render.com/deploy?repo=https://github.com/dhh9x/vnixyz (hoặc chọn **New + -> Blueprint** trên Render với `render.yaml`: `plan: free`, `runtime: docker`, `MALLOC_ARENA_MAX=2`, `healthCheckPath: /api/stream/status`).
  - `run_realtime_scan()` đã tối ưu xuống ~`215 MB` Peak RSS và `api_stock_detail()` tự fallback về `daily_stocks.parquet` + `fundamentals.parquet` (~`273 MB` Peak RSS), chạy đầy đủ **Quét live + SSE** trong giới hạn 512 MB RAM. Dùng UptimeRobot ping `/api/stream/status` (hoặc `/api/scan?refresh=1`) mỗi 5 phút trong giờ giao dịch để giữ dịch vụ không ngủ.
- **Local + Tunnel cố định**: `python vn100_tool.py setup-url` (kiểm tra/lưu cấu hình) rồi `python vn100_tool.py serve --permanent` (hoặc `--tunnel-mode [auto|cloudflare-named|tailscale-funnel|ngrok-static|quick]`, hoặc click đúp `start_permanent_radar.bat`).
- **Lưu ý Hugging Face Spaces (Docker)**: yêu cầu gói **HF PRO ($9/tháng)** (gói Free bị chặn với lỗi `402`; Static Space 0đ không chạy được Python/SSI). Lệnh hỗ trợ (khi có tài khoản PRO):
  ```powershell
  python vn100_tool.py deploy-hf --token <HF_TOKEN> --space <user/vn100-radar>
  ```
  Chi tiết đầy đủ: [docs/PERMANENT_URL_GUIDE.md](docs/PERMANENT_URL_GUIDE.md).
- `POST /api/tunnel/config` chỉ chấp nhận request loopback trực tiếp (403 qua tunnel/proxy). Dashboard công khai không có đăng nhập: cân nhắc rủi ro trước khi mở ra Internet.

## Theo dõi trên điện thoại & Cấu hình Push Alert
1. **Mobile Web PWA (iOS / Android)**:
   - Chạy `python vn100_tool.py serve --mobile` khi máy tính và điện thoại cùng Wi-Fi, sau đó mở URL `http://<LAN_IP>:8000` trên Safari/Chrome và chọn **Add to Home Screen (Thêm vào Màn hình chính)**.
   - Để truy cập từ xa qua **4G/5G**: chạy `python vn100_tool.py serve --public` — tự mở server `0.0.0.0` và Cloudflare Quick Tunnel (`cloudflared`, cài bằng `winget install Cloudflare.cloudflared`), in URL `https://*.trycloudflare.com` + QR để mở trên điện thoại (SSE `/api/stream` và PWA chạy qua HTTPS). URL đổi mỗi lần chạy; muốn cố định hãy dùng Tailscale/Cloudflare Tunnel có tài khoản. Hướng dẫn cũng có trong tab **Kênh & Cảnh báo**.
2. **Đẩy tín hiệu tự động qua Zalo Bot / Telegram / Ntfy / Webhook**:
   - Sao chép `.env.example` thành `.env`.
   - **Zalo Bot Platform** (miễn phí, không cần GPKD): điền `ZALO_BOT_TOKEN`, nhắn 1 tin cho bot từ Zalo rồi chạy:
     ```powershell
     python vn100_tool.py discover-zalo
     ```
     (hoặc dùng tab **Kênh & Cảnh báo** trên Web Dashboard: hướng dẫn 4 bước tạo bot tại `bot.zaloplatforms.com`, dán `ZALO_BOT_TOKEN` để test, lấy `ZALO_CHAT_ID` và tự sinh nội dung `.env`).
   - **Telegram / Ntfy.sh / Webhook**: điền `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, `NTFY_TOPIC` (cài app Ntfy trên iOS/Android), hoặc `ALERT_WEBHOOK_URL`.
   - Kiểm tra đồng bộ tất cả kênh bằng:
     ```powershell
     python vn100_tool.py test-alert
     ```
