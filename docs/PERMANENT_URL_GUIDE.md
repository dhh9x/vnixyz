# Hướng Dẫn Thiết Lập URL Cố Định Dài Hạn (VN100 Bottom & Uptrend Radar)

Tài liệu này hướng dẫn các cách để bạn có **1 đường dẫn HTTPS cố định vĩnh viễn** truy cập VN100 Radar từ điện thoại 4G/5G mọi lúc mọi nơi (hỗ trợ đầy đủ **Quét Live SSI**, **Real-Time SSE `/api/stream`**, và cài đặt thành ứng dụng **PWA** trên iOS/Android).

---

## Bảng So Sánh Nhanh Các Phương Án

| Phương án | Chi phí | Cần thẻ Visa / Tên miền? | Bật PC mới chạy? | Quét Live SSI & SSE | Phù hợp nhất với |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Render.com Free (Cloud 24/7)** | **0đ / tháng** | **Không thẻ Visa**, `*.onrender.com` miễn phí | **KHÔNG (Cloud 24/7)** | **Đầy đủ** (`512MB RAM`) | Muốn tắt PC mà điện thoại vẫn quét Live SSI 24/7 |
| **2. Ngrok Free Static Domain** | **0đ vĩnh viễn** | Không (`*.ngrok-free.app`) | Có | Đầy đủ | Chạy trên PC Windows, cài xong trong **2 phút** |
| **3. Tailscale Funnel** | **0đ vĩnh viễn** | Không (`*.ts.net`) | Có | Đầy đủ | Dùng cá nhân / nhóm nhỏ ổn định lâu dài |
| **4. Cloudflare Named Tunnel** | **0đ hạ tầng** | Tên miền riêng (VD `.id.vn`) | Có | Đầy đủ | Muốn tên miền đẹp kiểu `radar.tenban.id.vn` |
| **5. Hugging Face Spaces (Docker)** | **HF PRO $9/tháng** | Cần gói HF PRO (`402` ở gói Free) | Không | Đầy đủ (nếu nâng PRO) | Lưu ý: HF Free chỉ hỗ trợ Static Space (không chạy Python/SSI) |

---

## Phương án 1 (Khuyên Dùng Cloud 0đ): Render.com Free + UptimeRobot (24/7, Không Cần Bật PC)

Repo đã tối ưu sẵn cho **Render Free (512MB RAM)** và **giới hạn <100MB của GitHub**:
- `.gitignore` tự động loại trừ `data/feature_panel_2020_2026.parquet` (112MB) cùng `data/raw_stocks/`, `data/alerts.db*`, `.env*`, nên bạn `git push` lên GitHub bình thường **không cần Git LFS**.
- Trên Render, `api_stock_detail()` tự động đọc/tính gọn 1 mã từ `daily_stocks.parquet` + `fundamentals.parquet`, và `Dockerfile` dùng `MALLOC_ARENA_MAX=2 --workers 1` để chạy nhẹ nhàng dưới ngưỡng 512MB RAM.

### Các bước triển khai (5 phút, 0đ, không cần thẻ Visa):
1. **Đẩy code lên GitHub:**
   ```powershell
   git init
   git add .
   git commit -m "VN100 Radar Render ready"
   git remote add origin https://github.com/<tai-khoan-cua-ban>/vn100-radar.git
   git push -u origin main
   ```
2. **Tạo Web Service tự động bằng `render.yaml`:**
   - Đăng nhập [dashboard.render.com](https://dashboard.render.com) bằng GitHub (không cần thẻ Visa cho gói Free).
   - Chọn **New +** -> **Blueprint** -> chọn repo `vn100-radar`.
   - Render tự đọc file **`render.yaml`** (`plan: free`, `runtime: docker`, `healthCheckPath: /api/stream/status`). Bấm **Apply**.
3. **Cấu hình biến môi trường (tùy chọn nhận Push về điện thoại):**
   - Trong Render Dashboard -> mục **Environment**:
     - `PUBLIC_DASHBOARD_URL`: điền URL Render vừa cấp (VD: `https://vn100-bottom-uptrend-radar.onrender.com`).
     - `NTFY_TOPIC` (hoặc `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`) để đẩy tín hiệu về điện thoại.
4. **Giữ server luôn thức trong giờ giao dịch HOSE (chống sleep sau 15 phút):**
   - Render Free tự sleep nếu **15 phút** không có truy cập (khi có truy cập lại sẽ tự khởi động trong ~30–40s).
   - Để không bao giờ bị ngủ trong phiên HOSE, tạo tài khoản miễn phí tại [uptimerobot.com](https://uptimerobot.com) -> **Add New Monitor** -> **HTTP(s)** -> URL: `https://<ten-app>.onrender.com/api/stream/status` -> **Monitoring Interval = 5 minutes**.
   - *(Mẹo tiết kiệm 750 giờ Free/tháng của Render: trong UptimeRobot chọn **Maintenance Windows** hoặc chỉ bật monitor trong khung giờ 08:50–15:10 ICT thứ 2–thứ 6, hoặc chạy 1 cron nhỏ gọi `/api/stream/status` mỗi 5 phút từ GitHub Actions).*

---

## Phương án 2: Ngrok Free Static Domain (0đ, 2 phút thiết lập trên PC)

1. Đăng ký tài khoản miễn phí tại [dashboard.ngrok.com](https://dashboard.ngrok.com).
2. Vào **Your Authtoken** -> sao chép `NGROK_AUTHTOKEN`.
3. Vào **Cloud Edge -> Domains -> Create Domain** để nhận miễn phí 1 tên miền tĩnh vĩnh viễn (VD: `vn100-radar-vip.ngrok-free.app`).
4. Lưu vào `.env` (qua tab **Kênh & URL** trên `http://127.0.0.1:8000` hoặc `python vn100_tool.py setup-url`):
   ```env
   NGROK_AUTHTOKEN=2abc...xyz
   NGROK_DOMAIN=vn100-radar-vip.ngrok-free.app
   PUBLIC_DASHBOARD_URL=https://vn100-radar-vip.ngrok-free.app
   ```
5. Chạy `python vn100_tool.py serve --permanent` (hoặc click đúp **`start_permanent_radar.bat`**).

---

## Phương án 3: Tailscale Funnel (0đ vĩnh viễn trên PC, KHÔNG cần tên miền)

1. Đăng nhập ứng dụng **Tailscale** trên Windows PC.
2. Truy cập [login.tailscale.com/admin/dns](https://login.tailscale.com/admin/dns) -> bật **MagicDNS** & **HTTPS Certificates**.
3. Chạy:
   ```powershell
   python vn100_tool.py serve --permanent --tunnel-mode tailscale-funnel
   ```
   URL cố định có dạng `https://<ten-may>.<tailnet>.ts.net`.

---

## Phương án 4: Cloudflare Named Tunnel (0đ hạ tầng + tên miền `.id.vn`)

1. Trỏ tên miền (VD `.id.vn`) về [dash.cloudflare.com](https://dash.cloudflare.com) (gói Free).
2. Vào **Cloudflare Zero Trust -> Networks -> Tunnels -> Create a tunnel -> Cloudflared** -> copy `CLOUDFLARE_TUNNEL_TOKEN` và trỏ Public Hostname `radar.<tenmien.id.vn>` về `http://127.0.0.1:8000`.
3. Điền `CLOUDFLARE_TUNNEL_TOKEN` & `PUBLIC_DASHBOARD_URL` vào `.env`, rồi chạy `python vn100_tool.py serve --permanent --tunnel-mode cloudflare-named`.

---

## Phương án 5: Hugging Face Spaces Docker (Yêu cầu HF PRO $9/tháng)

- Hugging Face đã khóa việc tạo **Docker Space** trên tài khoản Free (API trả mã lỗi `402 Payment Required`), chỉ cho phép **Static Space** miễn phí (không chạy được Python/Uvicorn/Quét Live SSI).
- Nếu bạn đã có gói **HF PRO ($9/tháng)**, bạn có thể dùng lệnh tích hợp sẵn:
  ```powershell
  python vn100_tool.py deploy-hf --token <HF_TOKEN> --space vn100-radar
  ```

---

## Tự Động Chạy Khi Khởi Động Windows (Nếu chạy trên PC)

1. Chạy `python vn100_tool.py setup-url --create-startup` (hoặc nhấn `Win + R` -> gõ `shell:startup` -> dán shortcut của file `start_permanent_radar.bat`).
2. Hoặc tạo Scheduled Task bằng PowerShell:
   ```powershell
   $Action = New-ScheduledTaskAction -Execute "D:\Antigravity\P9\start_permanent_radar.bat"
   $Trigger = New-ScheduledTaskTrigger -AtLogOn
   Register-ScheduledTask -TaskName "VN100RadarPermanent" -Action $Action -Trigger $Trigger -Description "Auto-start VN100 Radar Permanent URL"
   ```
