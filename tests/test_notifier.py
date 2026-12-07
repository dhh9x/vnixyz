"""Unit tests for vn100.notifier mobile channels, formatting, chunking, and error handling."""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch

import requests

from vn100.notifier import (
    chunk_text,
    discover_zalo_chat_id,
    dispatch_mobile_alerts,
    format_mobile_alert_text,
    format_signal_label_vi,
    format_telegram_html,
    get_channel_status,
    is_strong_signal_type,
)


def _sample_alerts() -> list[dict]:
    return [
        {
            "created_at": "2026-12-06 10:15:00 ICT",
            "trading_date": "2026-12-06",
            "symbol": "FPT",
            "signal_type": "STRONG_UPTREND_BUY",
            "price": 130000.0,
            "bottom_score": 62.5,
            "uptrend_score": 88.0,
            "buy_zone": "128,050 - 131,950",
            "stop_loss": 120900.0,
            "target_1": 148200.0,
            "reasons": "Breakout MA20 & RS dẫn dắt; Khối ngoại mua ròng",
        },
        {
            "created_at": "2026-12-06 10:15:00 ICT",
            "trading_date": "2026-12-06",
            "symbol": "TEST_VN100",
            "signal_type": "STRONG_BOTTOM_ZONE",
            "price": 50000.0,
            "bottom_score": 84.0,
            "uptrend_score": 45.0,
            "buy_zone": "49,250 - 50,750",
            "stop_loss": 46500.0,
            "target_1": 57000.0,
            "reasons": "RSI < 30 & P/B rẻ < trung vị 3 năm; <test & check>",
        },
    ]


def _sample_macro() -> dict:
    return {
        "scan_time": "2026-12-06 10:15:00 ICT",
        "vnindex_close": 1265.4,
        "vnindex_ret_1d": 0.85,
        "vnindex_rsi_14": 56.2,
        "mkt_pct_above_ma20": 62.0,
    }


def _mock_response(status_code: int = 200, json_data: dict | None = None, text: str = "") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


class TestNotifier(unittest.TestCase):
    def test_get_channel_status_reads_env_dynamically(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            status_empty = get_channel_status()
            for key in ("zalo_bot", "telegram", "ntfy", "webhook", "public_dashboard"):
                self.assertIn(key, status_empty)
                self.assertFalse(status_empty[key]["configured"])
                self.assertIn("label", status_empty[key])
                self.assertIn("detail", status_empty[key])

        with patch.dict(
            os.environ,
            {
                "ZALO_BOT_TOKEN": "z_tok",
                "ZALO_CHAT_ID": "z_chat",
                "TELEGRAM_BOT_TOKEN": "tg_tok",
                "TELEGRAM_CHAT_ID": "tg_chat",
                "NTFY_TOPIC": "vn100-secret",
                "NTFY_SERVER": "https://ntfy.example.com/",
                "ALERT_WEBHOOK_URL": "https://hook.example.com/alerts",
                "PUBLIC_DASHBOARD_URL": "https://pwa.example.com",
            },
            clear=True,
        ):
            status_full = get_channel_status()
            for key in ("zalo_bot", "telegram", "ntfy", "webhook", "public_dashboard"):
                self.assertTrue(status_full[key]["configured"], f"Expected {key} configured")
            self.assertEqual(status_full["ntfy"]["detail"], "https://ntfy.example.com/vn100-secret")

    def test_chunk_text_splits_on_newline_under_1900_chars(self) -> None:
        line = "A" * 600
        long_text = "\n".join([line, line, line, line])  # 4 * 600 + 3 = 2403 chars
        chunks = chunk_text(long_text, max_len=1900)
        self.assertEqual(len(chunks), 2)
        for ch in chunks:
            self.assertLessEqual(len(ch), 1900)
        self.assertEqual("\n".join(chunks), long_text)

        # Single oversized line still respects max_len
        oversized = "X" * 4000
        hard_chunks = chunk_text(oversized, max_len=1900)
        self.assertEqual(len(hard_chunks), 3)
        self.assertTrue(all(len(c) <= 1900 for c in hard_chunks))

    def test_format_mobile_alert_text_and_telegram_html_escaping(self) -> None:
        alerts = _sample_alerts()
        macro = _sample_macro()
        plain = format_mobile_alert_text(alerts, macro=macro, dashboard_url="https://pwa.example.com")
        self.assertIn("🟢 MUA UPTREND", plain)
        self.assertIn("🟡 VÙNG ĐÁY", plain)
        self.assertIn("FPT [STRONG_UPTREND_BUY]", plain)
        self.assertIn("-7.0%", plain)
        self.assertIn("+14.0%", plain)
        self.assertIn("https://pwa.example.com", plain)

        tg_html = format_telegram_html(alerts, macro=macro, dashboard_url="https://pwa.example.com?a=1&b=2")
        self.assertIn("<b>FPT</b>", tg_html)
        self.assertIn("<code>STRONG_UPTREND_BUY</code>", tg_html)
        self.assertIn("<b>TEST_VN100</b>", tg_html)
        self.assertIn("<code>STRONG_BOTTOM_ZONE</code>", tg_html)
        self.assertIn("&lt;test &amp; check&gt;", tg_html)
        self.assertNotIn("<test & check>", tg_html)
        self.assertIn('<a href="https://pwa.example.com?a=1&amp;b=2">', tg_html)

    @patch("vn100.notifier.requests.post")
    def test_discover_zalo_chat_id_dict_and_list_results(self, mock_post: MagicMock) -> None:
        # Case 1: Single dict result (Zalo Bot Platform object format)
        mock_post.return_value = _mock_response(
            200,
            {
                "ok": True,
                "result": {
                    "event_name": "message.text.received",
                    "message": {
                        "chat": {"id": "84901234567"},
                        "from": {"id": "84901234567", "display_name": "Minh Trader"},
                        "text": "hi",
                    },
                },
            },
        )
        res_dict = discover_zalo_chat_id("zalo-token-123")
        self.assertTrue(res_dict["ok"])
        self.assertEqual(res_dict["chat_id"], "84901234567")
        self.assertEqual(res_dict["sender"], "Minh Trader")
        self.assertIn("/botzalo-token-123/getUpdates", mock_post.call_args.args[0])

        # Case 2: List result (picks latest valid chat_id)
        mock_post.return_value = _mock_response(
            200,
            {
                "ok": True,
                "result": [
                    {"message": {"chat": {"id": "old-id"}, "from": {"display_name": "Old"}}},
                    {"message": {"chat": {"id": "new-id-999"}, "from": {"display_name": "Latest User"}}},
                ],
            },
        )
        res_list = discover_zalo_chat_id("zalo-token-123")
        self.assertTrue(res_list["ok"])
        self.assertEqual(res_list["chat_id"], "new-id-999")
        self.assertEqual(res_list["sender"], "Latest User")

    @patch("vn100.notifier.requests.post")
    def test_dispatch_mobile_alerts_all_channels_and_zalo_chunking(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _mock_response(200, {"ok": True, "result": {"message_id": "m1"}})

        # Build enough alerts to exceed 1900 chars so Zalo Bot sends multiple chunks
        many_alerts = []
        for i in range(18):
            item = dict(_sample_alerts()[0])
            item["symbol"] = f"VN{i:02d}"
            item["reasons"] = "Breakout MA20 kèm thanh khoản cao và khối ngoại mua ròng liên tiếp"
            many_alerts.append(item)

        env = {
            "ZALO_BOT_TOKEN": "z-tok",
            "ZALO_CHAT_ID": "z-chat",
            "TELEGRAM_BOT_TOKEN": "tg-tok",
            "TELEGRAM_CHAT_ID": "tg-chat",
            "NTFY_TOPIC": "vn100-topic",
            "NTFY_SERVER": "https://ntfy.sh",
            "ALERT_WEBHOOK_URL": "https://hook.example.com/vn100",
            "PUBLIC_DASHBOARD_URL": "https://vn100.example.com",
        }
        with patch.dict(os.environ, env, clear=True):
            res = dispatch_mobile_alerts(many_alerts, macro=_sample_macro())

        for ch in ("zalo_bot", "telegram", "ntfy", "webhook"):
            self.assertTrue(res[ch]["configured"])
            self.assertTrue(res[ch]["sent"], f"{ch} failed: {res[ch]['error']}")
            self.assertIsNone(res[ch]["error"])

        zalo_calls = [
            c for c in mock_post.call_args_list
            if "bot-api.zaloplatforms.com/botz-tok/sendMessage" in c.args[0]
        ]
        self.assertGreaterEqual(len(zalo_calls), 2)
        for c in zalo_calls:
            payload = c.kwargs["json"]
            self.assertEqual(payload["chat_id"], "z-chat")
            self.assertLessEqual(len(payload["text"]), 1900)

        tg_calls = [
            c for c in mock_post.call_args_list
            if "api.telegram.org/bottg-tok/sendMessage" in c.args[0]
        ]
        self.assertGreaterEqual(len(tg_calls), 1)
        self.assertEqual(tg_calls[0].kwargs["json"]["parse_mode"], "HTML")

        ntfy_calls = [
            c for c in mock_post.call_args_list
            if c.args[0] == "https://ntfy.sh/vn100-topic"
        ]
        self.assertEqual(len(ntfy_calls), 1)
        ntfy_headers = ntfy_calls[0].kwargs["headers"]
        self.assertIn("Title", ntfy_headers)
        self.assertEqual(ntfy_headers["Priority"], "high")
        self.assertIn("Tags", ntfy_headers)
        self.assertEqual(ntfy_headers["Click"], "https://vn100.example.com")

        hook_calls = [
            c for c in mock_post.call_args_list
            if c.args[0] == "https://hook.example.com/vn100"
        ]
        self.assertEqual(len(hook_calls), 1)
        hook_json = hook_calls[0].kwargs["json"]
        self.assertEqual(len(hook_json["alerts"]), len(many_alerts))
        self.assertIn("text", hook_json)
        self.assertIn("html", hook_json)
        self.assertEqual(hook_json["dashboard_url"], "https://vn100.example.com")

    @patch("vn100.notifier.requests.post")
    def test_dispatch_captures_http_400_without_raising(self, mock_post: MagicMock) -> None:
        def _side_effect(url: str, **kwargs: dict) -> MagicMock:
            if "api.telegram.org" in url:
                return _mock_response(
                    400,
                    {"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities"},
                )
            if "bot-api.zaloplatforms.com" in url:
                return _mock_response(200, {"ok": False, "description": "Invalid chat_id"})
            return _mock_response(400, None, text="Bad webhook payload")

        mock_post.side_effect = _side_effect

        env = {
            "ZALO_BOT_TOKEN": "z-tok",
            "ZALO_CHAT_ID": "bad-chat",
            "TELEGRAM_BOT_TOKEN": "tg-tok",
            "TELEGRAM_CHAT_ID": "tg-chat",
            "NTFY_TOPIC": "vn100-topic",
            "ALERT_WEBHOOK_URL": "https://hook.example.com/vn100",
        }
        with patch.dict(os.environ, env, clear=True), self.assertLogs("vn100.notifier", level="WARNING") as cm:
            res = dispatch_mobile_alerts(_sample_alerts(), macro=_sample_macro())

        self.assertGreaterEqual(len(cm.output), 4)

        self.assertFalse(res["telegram"]["sent"])
        self.assertIn("400", res["telegram"]["error"])
        self.assertIn("can't parse entities", res["telegram"]["error"])

        self.assertFalse(res["zalo_bot"]["sent"])
        self.assertIn("Invalid chat_id", res["zalo_bot"]["error"])

        self.assertFalse(res["ntfy"]["sent"])
        self.assertIn("400", res["ntfy"]["error"])

        self.assertFalse(res["webhook"]["sent"])
        self.assertIn("400", res["webhook"]["error"])

    @patch("vn100.notifier.requests.post")
    def test_discover_zalo_timeout_and_webhook_conflict_hints(self, mock_post: MagicMock) -> None:
        mock_post.side_effect = requests.exceptions.ReadTimeout("timed out")
        res_to = discover_zalo_chat_id("zalo-tok-999")
        self.assertFalse(res_to["ok"])
        self.assertIn("Chưa có tin nhắn mới", res_to["message"])

        mock_post.side_effect = None
        mock_post.return_value = _mock_response(
            200,
            {"ok": False, "description": "Conflict: can't use getUpdates method while webhook is active"},
        )
        res_wh = discover_zalo_chat_id("zalo-tok-999")
        self.assertFalse(res_wh["ok"])
        self.assertIn("deleteWebhook", res_wh["message"])

    @patch("vn100.notifier.requests.post")
    def test_six_tier_signal_labels_and_ntfy_high_priority(self, mock_post: MagicMock) -> None:
        self.assertTrue(is_strong_signal_type("UPTREND_STRONG"))
        self.assertTrue(is_strong_signal_type("BOTTOM_STRONG"))
        self.assertTrue(is_strong_signal_type("STRONG_UPTREND_BUY"))
        self.assertFalse(is_strong_signal_type("UPTREND_MEDIUM"))
        self.assertFalse(is_strong_signal_type("BOTTOM_WEAK"))

        self.assertEqual(format_signal_label_vi("UPTREND_STRONG"), "Uptrend Mạnh")
        self.assertEqual(format_signal_label_vi("BOTTOM_WEAK"), "Đáy Yếu")

        alerts_6 = [
            {**_sample_alerts()[0], "symbol": "FPT", "signal_type": "UPTREND_STRONG"},
            {**_sample_alerts()[1], "symbol": "MWG", "signal_type": "BOTTOM_MEDIUM"},
            {**_sample_alerts()[1], "symbol": "HPG", "signal_type": "BOTTOM_WEAK"},
        ]
        txt = format_mobile_alert_text(alerts_6, macro=_sample_macro())
        self.assertIn("FPT [UPTREND_STRONG] (Uptrend Mạnh)", txt)
        self.assertIn("MWG [BOTTOM_MEDIUM] (Đáy TB)", txt)
        self.assertIn("HPG [BOTTOM_WEAK] (Đáy Yếu)", txt)

        tg = format_telegram_html(alerts_6, macro=_sample_macro())
        self.assertIn("<code>UPTREND_STRONG</code>", tg)
        self.assertIn("Uptrend Mạnh", tg)

        mock_post.return_value = _mock_response(200, {"ok": True})
        with patch.dict(os.environ, {"NTFY_TOPIC": "vn100-test-6tier"}, clear=True):
            res = dispatch_mobile_alerts([alerts_6[0]], macro=_sample_macro())
        self.assertTrue(res["ntfy"]["sent"])
        self.assertEqual(mock_post.call_args.kwargs["headers"]["Priority"], "high")


if __name__ == "__main__":
    unittest.main()
