# Báo Cáo Kiến Trúc Theo Dõi Tín Hiệu VN100 & Cảnh Báo Đẩy Trên Di Động

Tài liệu này đánh giá thực tế các phương án theo dõi dashboard VN100 và nhận cảnh báo tín hiệu mua (`STRONG_UPTREND_BUY`, `STRONG_BOTTOM_ZONE`, `EARLY_UPTREND`, `WATCH_BOTTOM_ZONE`) trên điện thoại iOS/Android cho nhà đầu tư và đội nhóm giao dịch chứng khoán Việt Nam.

---

## 1. Giao diện di động: Mobile Web PWA vs Native App (React Native / Flutter)

| Tiêu chí | Mobile Web PWA (Add to Home Screen) | Native / Cross-Platform App (React Native / Flutter) |
|---|---|---|
| **Chi phí phát triển & vận hành** | Gần như **0đ** (tận dụng trực tiếp `vn100/web_app.py` với giao diện responsive + manifest). | Cao: cần codebase riêng, build pipeline Mac/Xcode (cho iOS) & Android SDK. |
| **Rào cản App Store / Play Store** | **Không có**: mở trình duyệt Safari/Chrome và chọn *Add to Home Screen* là dùng như app. | **Rất cao**: Apple Developer **99 USD/năm**, Google Play 25 USD; app liên quan đến tài chính/chứng khoán thường bị xét duyệt khắt khe hoặc yêu cầu pháp nhân. |
| **Tốc độ cập nhật & bảo trì** | Sửa backend/HTML là mọi thiết bị nhận ngay ở lần tải kế tiếp. | Phải build lại bản mới, chờ duyệt store và ép người dùng cập nhật. |
| **Push Notification trên iOS/Android** | Safari iOS (từ iOS 16.4+) hỗ trợ Web Push nhưng cần HTTPS chuẩn & VAPID phức tạp; **giải pháp tối ưu hơn** là tách kênh đẩy sang **Zalo Bot / Telegram / Ntfy** và gắn link mở PWA. | Native push (APNs/FCM) rất tốt nhưng đòi hỏi server giữ device token và chứng chỉ Apple/Firebase. |
| **Kết luận thực tế** | **Khuyến nghị số 1** cho Solo Trader và Team dưới 50 người. | Chỉ nên cân nhắc khi đã đóng gói thành sản phẩm thương mại quy mô lớn. |

### Truy cập Mobile Web PWA từ xa qua 4G/5G (Remote Access)

Khi scanner chạy trên máy cá nhân tại nhà hoặc văn phòng, có 3 mô hình mở truy cập cho điện thoại:

1. **Tailscale (Khuyến nghị cho cá nhân / team nội bộ tin cậy):**
   - Cài Tailscale trên PC chạy `vn100` và trên điện thoại iOS/Android, đăng nhập cùng tài khoản (hoặc chia sẻ node).
   - **Ưu điểm:** Không cần mở port router/NAT, không lộ IP public ra internet, mã hóa WireGuard đầu-cuối, miễn phí cho cá nhân.
   - **Nhược điểm:** Mọi thiết bị truy cập đều phải bật Tailscale; URL dạng HTTP nội bộ (`http://100.x.y.z:8000`) hoặc MagicDNS HTTPS.
2. **Cloudflare Tunnel (`cloudflared`) (Khuyến nghị nếu muốn PWA chuẩn HTTPS & chia sẻ gọn):**
   - Chạy `cloudflared tunnel` trên máy local, ánh xạ `http://localhost:8000` ra domain HTTPS công khai (ví dụ `https://vn100.tenmien.com`).
   - **Ưu điểm:** Có **HTTPS chuẩn** (điều kiện cần để Mobile Web PWA hoạt động mượt), không cần IP tĩnh hay mở port router, gắn được lớp bảo vệ **Cloudflare Access** (OTP email) trước khi vào dashboard, dùng trực tiếp cho biến `PUBLIC_DASHBOARD_URL`.
   - **Nhược điểm:** Cần sở hữu 1 tên miền trỏ qua Cloudflare (~250k/năm).
3. **VPS (Vultr / Vietnix / DigitalOcean / Lightsail + Nginx/Caddy HTTPS):**
   - **Ưu điểm:** Chạy **24/7** độc lập, không phụ thuộc máy tính cá nhân tắt/ngủ giữa phiên HOSE, băng thông ổn định cho nhiều người xem cùng lúc.
   - **Nhược điểm:** Tốn phí thuê VPS hàng tháng (~150k–400k/tháng) và công quản trị cơ bản.

---

## 2. So sánh chi tiết các kênh cảnh báo đẩy (Push Alert Channels)

### 2.1. Zalo Bot Platform (Kênh Zalo chính thống, miễn phí cho cá nhân/nhóm nhỏ)

- **Cổng quản trị & API:** `https://bot.zaloplatforms.com` | Endpoint: `https://bot-api.zaloplatforms.com/bot<token>/sendMessage` và `getUpdates`.
- **Ưu điểm:**
  - Kênh **chính thống của Zalo**, miễn phí, **không yêu cầu Giấy phép kinh doanh (GPKD)** như Zalo OA.
  - Phù hợp thói quen của đa số trader Việt Nam vì Zalo luôn bật thông báo trên điện thoại.
- **Giới hạn kỹ thuật:**
  - Tối đa **2.000 ký tự / tin nhắn**. Module `vn100/notifier.py` tự động tách tin bằng `chunk_text(text, max_len=1900)` theo ranh giới dòng (`\n`) để không bao giờ bị cắt ngang mã cổ phiếu hoặc mất phần cảnh báo khi có nhiều tín hiệu cùng lúc.
- **Quy trình 3 bước thiết lập:**
  1. Truy cập **Zalo Bot Manager** tại `https://bot.zaloplatforms.com`, tạo bot mới và copy `ZALO_BOT_TOKEN` vào `.env`.
  2. Mở ứng dụng **Zalo** trên điện thoại, tìm bot vừa tạo và **nhắn 1 tin bất kỳ** (ví dụ: `hi`).
  3. Chạy lệnh CLI `python vn100_tool.py discover-zalo` (gọi hàm `discover_zalo_chat_id()` trong `vn100/notifier.py`) để lấy `ZALO_CHAT_ID` từ `/getUpdates` và điền vào `.env`.

### 2.2. Zalo Official Account (OA) + ZBS/ZNS Template API (Thương mại / SaaS)

- **Đặc điểm:** API gửi thông báo doanh nghiệp của Zalo (ZNS/ZBS) thông qua OA đã xác thực.
- **Yêu cầu & Chi phí:**
  - Bắt buộc có **Giấy phép kinh doanh (GPKD)** để xác thực OA tích vàng.
  - Mọi mẫu tin (template) phải gửi duyệt trước; chi phí khoảng **200 – 300 VND / tin nhắn** tùy loại template và thời điểm.
- **Cách tích hợp:** Không cần hard-code vào scanner Python; cấu hình `ALERT_WEBHOOK_URL` trỏ về **n8n / Make / backend riêng** để nhận JSON payload từ `dispatch_mobile_alerts()` rồi gọi API ZNS/ZBS.
- **Cảnh báo rủi ro bảo mật & tài khoản:**
  > **TUYỆT ĐỐI KHÔNG** sử dụng các thư viện hoặc script scrape cookie / giả lập trình duyệt tài khoản Zalo cá nhân không chính thức (như `zlapi`, `zca-js`, tự động trích cookie/IMEI) để bắn tín hiệu tự động. Hành vi này vi phạm điều khoản sử dụng của Zalo và có nguy cơ **khóa vĩnh viễn tài khoản Zalo cá nhân** (mất toàn bộ danh bạ, lịch sử giao dịch và xác thực ngân hàng).

### 2.3. Telegram Bot API (HTML Parse Mode)

- **Ưu điểm:**
  - **Miễn phí 100%**, ổn định cực cao, độ trễ < 1 giây, gửi được cả chat 1-1 lẫn Group/Channel cho team.
  - Hỗ trợ `parse_mode="HTML"` kết hợp `html.escape()` (`<b>`, `<code>`, `<i>`, `<a href="...">`) giúp hiển thị bảng tín hiệu rõ ràng và **khắc phục triệt để lỗi HTTP 400** vốn hay xảy ra ở `parse_mode="Markdown"` cũ khi tên tín hiệu/mã chứa dấu gạch dưới `_` như `STRONG_UPTREND_BUY` hay `TEST_VN100`.
  - Hỗ trợ deep link (`<a href="PUBLIC_DASHBOARD_URL">Mở Dashboard VN100</a>`) để bấm mở ngay trên trình duyệt điện thoại.

### 2.4. Ntfy.sh App (`NTFY_TOPIC` — Push 10 giây không cần đăng ký)

- **Ưu điểm:**
  - **Cài đặt trong 10 giây, không cần đăng ký tài khoản (zero-signup)**: tải app **Ntfy** trên App Store / Google Play và nhập tên topic bí mật (ví dụ `vn100-alerts-9f3a2b`).
  - Hỗ trợ các HTTP header chuẩn (`Title`, `Priority`, `Tags`, `Click`):
    - Tín hiệu `STRONG_*` tự động gắn `Priority: high` để nổi bật trên màn hình khóa.
    - Header `Click` gắn trực tiếp `PUBLIC_DASHBOARD_URL` — **chạm vào thông báo là mở thẳng Mobile Web PWA**.
  - Có thể tự host server riêng qua biến `NTFY_SERVER` nếu muốn bảo mật tuyệt đối.
- **Lưu ý bảo mật:** Ai biết tên topic trên `ntfy.sh` công khai đều có thể đọc được tin; vì vậy cần đặt `NTFY_TOPIC` dài, ngẫu nhiên (tối thiểu 16 ký tự).

---

## 3. Ma trận quyết định theo quy mô sử dụng

| Đối tượng | Giao diện Mobile | Kênh Push chính | Kênh dự phòng / mở rộng | Hạ tầng chạy Scanner |
|---|---|---|---|---|
| **Solo Trader (Cá nhân)** | Mobile Web PWA | **Zalo Bot Platform** hoặc **Telegram Bot** | **Ntfy.sh** (chạm mở PWA via `Click`) | PC cá nhân + **Tailscale** hoặc **Cloudflare Tunnel** |
| **Team / Nhóm giao dịch (3–30 người)** | Mobile Web PWA (sau Cloudflare Access) | **Telegram Group/Channel** + **Zalo Bot** | **Webhook** (`ALERT_WEBHOOK_URL` -> Discord/Slack) | **VPS** (24/7 trong phiên HOSE) + Domain HTTPS |
| **Sản phẩm Thương mại / SaaS** | Mobile Web PWA hoặc Native App | **Zalo OA + ZNS/ZBS** (qua n8n/backend) | **Telegram VIP Channel** + Email/Push riêng | **VPS / Cloud** + Database tách biệt + Billing |

---

## 4. Hướng dẫn cài đặt nhanh từng bước (VN100 Notifier)

### Bước 1: Chuẩn bị file `.env`
Sao chép `.env.example` thành `.env` tại thư mục gốc dự án và điền các kênh bạn muốn kích hoạt (có thể bật đồng thời nhiều kênh):

```env
# Zalo Bot Platform (chính thống, không cần GPKD)
ZALO_BOT_TOKEN=your_zalo_bot_token
ZALO_CHAT_ID=your_zalo_chat_id

# Telegram Bot (khuyên dùng song song)
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
TELEGRAM_CHAT_ID=987654321

# Ntfy.sh (push siêu nhanh, chạm mở PWA)
NTFY_TOPIC=vn100-alerts-8f2c19a7e4b0
NTFY_SERVER=https://ntfy.sh

# Webhook (tuỳ chọn cho n8n / Discord / Zalo OA ZBS)
ALERT_WEBHOOK_URL=

# Link PWA công khai (Tailscale / Cloudflare Tunnel / VPS)
PUBLIC_DASHBOARD_URL=https://vn100.yourdomain.com
```

### Bước 2: Lấy `ZALO_CHAT_ID` trong 30 giây
1. Tạo bot tại `https://bot.zaloplatforms.com` và dán `ZALO_BOT_TOKEN` vào `.env`.
2. Dùng app Zalo nhắn 1 tin bất kỳ cho bot.
3. Chạy:
   ```bash
   python vn100_tool.py discover-zalo
   ```
   Copy `chat_id` in ra màn hình vào `ZALO_CHAT_ID` trong `.env`.

### Bước 3: Kiểm tra trạng thái kênh & gửi tin thử nghiệm
- Kiểm tra cấu hình: gọi `get_channel_status()` (hoặc xem trạng thái kênh trên dashboard web).
- Gửi cảnh báo test qua toàn bộ kênh đã bật (`dispatch_mobile_alerts(...)`): xác nhận nhận được tin trên Zalo / Telegram / Ntfy với đầy đủ **Giá, Điểm Đáy, Điểm Uptrend, Vùng Mua, SL (% rủi ro), TP1 (% mục tiêu), Lý do ngắn gọn** và link mở PWA.

### Bước 4: Cài Mobile Web PWA ra màn hình chính điện thoại
1. Mở `PUBLIC_DASHBOARD_URL` (hoặc IP Tailscale) bằng **Safari (iOS)** hoặc **Chrome (Android)**.
2. Chọn **Share -> Add to Home Screen** (iOS) hoặc **Menu -> Install app / Add to Home screen** (Android).
3. Từ giờ mỗi khi nhận push trên Zalo/Telegram/Ntfy, chỉ cần chạm vào link là mở ngay dashboard VN100 ở chế độ toàn màn hình.
