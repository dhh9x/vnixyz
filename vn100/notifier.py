"""Multi-channel mobile alert formatting and dispatch for VN100 signals."""

from __future__ import annotations

import html
import json
import logging
import os
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger(__name__)

ZALO_BOT_API_BASE = "https://bot-api.zaloplatforms.com"
TELEGRAM_API_BASE = "https://api.telegram.org"
DEFAULT_NTFY_SERVER = "https://ntfy.sh"


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name, default) or "").strip()


def _resolve_dashboard_url(dashboard_url: str | None) -> str:
    if dashboard_url is not None:
        return dashboard_url.strip()
    return _env("PUBLIC_DASHBOARD_URL")


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _pct_diff(target: float, base: float) -> float | None:
    if base <= 0 or target <= 0:
        return None
    return (target - base) / base * 100.0


def _format_pct(pct: float | None) -> str:
    if pct is None:
        return "N/A"
    return f"{pct:+.1f}%"


def _truncate_text(text: str, max_len: int = 160) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def get_channel_status() -> dict[str, dict[str, Any]]:
    """Return configuration status for each mobile notification channel and public dashboard."""
    zalo_token = _env("ZALO_BOT_TOKEN")
    zalo_chat = _env("ZALO_CHAT_ID")
    tg_token = _env("TELEGRAM_BOT_TOKEN")
    tg_chat = _env("TELEGRAM_CHAT_ID")
    ntfy_topic = _env("NTFY_TOPIC")
    ntfy_server = (_env("NTFY_SERVER") or DEFAULT_NTFY_SERVER).rstrip("/")
    webhook_url = _env("ALERT_WEBHOOK_URL")
    dashboard_url = _env("PUBLIC_DASHBOARD_URL")

    return {
        "zalo_bot": {
            "configured": bool(zalo_token and zalo_chat),
            "label": "Zalo Bot Platform",
            "detail": (
                f"chat_id={zalo_chat}"
                if (zalo_token and zalo_chat)
                else "Thiếu ZALO_BOT_TOKEN hoặc ZALO_CHAT_ID"
            ),
        },
        "telegram": {
            "configured": bool(tg_token and tg_chat),
            "label": "Telegram Bot",
            "detail": (
                f"chat_id={tg_chat}"
                if (tg_token and tg_chat)
                else "Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID"
            ),
        },
        "ntfy": {
            "configured": bool(ntfy_topic),
            "label": "Ntfy Push",
            "detail": (
                f"{ntfy_server}/{ntfy_topic}"
                if ntfy_topic
                else "Thiếu NTFY_TOPIC"
            ),
        },
        "webhook": {
            "configured": bool(webhook_url),
            "label": "Webhook",
            "detail": webhook_url if webhook_url else "Thiếu ALERT_WEBHOOK_URL",
        },
        "public_dashboard": {
            "configured": bool(dashboard_url),
            "label": "Public Dashboard URL",
            "detail": dashboard_url if dashboard_url else "Chưa đặt PUBLIC_DASHBOARD_URL",
        },
    }


def _extract_zalo_update_info(item: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (chat_id, sender_name) from a single Zalo getUpdates result object."""
    msg = item.get("message") if isinstance(item.get("message"), dict) else item
    if not isinstance(msg, dict):
        return None, None

    chat = msg.get("chat") if isinstance(msg.get("chat"), dict) else {}
    sender_obj = msg.get("from") if isinstance(msg.get("from"), dict) else {}
    if not sender_obj and isinstance(msg.get("sender"), dict):
        sender_obj = msg["sender"]

    chat_id = chat.get("id") or msg.get("chat_id") or sender_obj.get("id")
    sender = (
        sender_obj.get("display_name")
        or sender_obj.get("name")
        or sender_obj.get("username")
        or chat.get("title")
        or chat.get("name")
    )
    return (str(chat_id) if chat_id is not None else None), (
        str(sender) if sender is not None else None
    )


def discover_zalo_chat_id(bot_token: str | None = None, timeout: int = 8) -> dict[str, Any]:
    """Call Zalo Bot getUpdates and extract the latest chat_id and sender display name."""
    token = (bot_token if bot_token is not None else _env("ZALO_BOT_TOKEN")).strip()
    if not token:
        return {
            "ok": False,
            "chat_id": None,
            "sender": None,
            "message": "Thiếu ZALO_BOT_TOKEN. Hãy cấu hình token trước khi dò chat_id.",
        }

    url = f"{ZALO_BOT_API_BASE}/bot{token}/getUpdates"
    poll_timeout = max(1, min(3, int(timeout) - 2)) if timeout >= 3 else 1
    try:
        resp = requests.post(url, json={"timeout": poll_timeout}, timeout=timeout)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "chat_id": None,
                "sender": None,
                "message": f"Zalo API HTTP {resp.status_code}: {resp.text[:200]}",
            }
        data = resp.json()
    except requests.exceptions.Timeout:
        return {
            "ok": False,
            "chat_id": None,
            "sender": None,
            "message": "Chưa có tin nhắn mới gửi tới bot (getUpdates timeout). Hãy mở Zalo nhắn 'hi' cho bot rồi bấm thử lại.",
        }
    except Exception as exc:
        log.warning("discover_zalo_chat_id failed: %s", exc)
        return {
            "ok": False,
            "chat_id": None,
            "sender": None,
            "message": f"Lỗi kết nối Zalo Bot API: {exc}",
        }

    if not isinstance(data, dict) or data.get("ok") is False:
        err_msg = (
            data.get("description") or data.get("message") or str(data)
            if isinstance(data, dict)
            else str(data)
        )
        hint = ""
        if "webhook" in err_msg.lower():
            hint = " (Lưu ý: Zalo Bot API không hỗ trợ dùng đồng thời Webhook và getUpdates; hãy xóa Webhook (deleteWebhook) trước khi dò chat_id)."
        return {
            "ok": False,
            "chat_id": None,
            "sender": None,
            "message": f"Zalo Bot API trả lỗi: {err_msg}{hint}",
        }

    result = data.get("result")
    candidates: list[dict[str, Any]] = []
    if isinstance(result, dict):
        candidates = [result]
    elif isinstance(result, list):
        candidates = [item for item in reversed(result) if isinstance(item, dict)]

    for item in candidates:
        chat_id, sender = _extract_zalo_update_info(item)
        if chat_id:
            who = f" ({sender})" if sender else ""
            return {
                "ok": True,
                "chat_id": chat_id,
                "sender": sender,
                "message": f"Tìm thấy chat_id={chat_id}{who}",
            }

    return {
        "ok": False,
        "chat_id": None,
        "sender": None,
        "message": "Chưa có tin nhắn gần đây tới bot. Hãy mở Zalo nhắn 1 tin cho bot rồi thử lại.",
    }


def chunk_text(text: str, max_len: int = 1900) -> list[str]:
    """Split text into chunks of at most max_len characters, preferring newline boundaries."""
    if max_len <= 0:
        raise ValueError("max_len must be positive")
    if not text:
        return []
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    def _flush() -> None:
        nonlocal current_lines, current_len
        if current_lines:
            chunks.append("\n".join(current_lines))
            current_lines = []
            current_len = 0

    for line in text.splitlines():
        if len(line) > max_len:
            _flush()
            for start in range(0, len(line), max_len):
                chunks.append(line[start : start + max_len])
            continue

        added_len = len(line) if not current_lines else len(line) + 1
        if current_len + added_len > max_len:
            _flush()
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += added_len

    _flush()
    return chunks


_SIGNAL_LABELS_VI: dict[str, str] = {
    "UPTREND_STRONG": "Uptrend Mạnh",
    "UPTREND_MEDIUM": "Uptrend TB",
    "UPTREND_WEAK": "Uptrend Yếu",
    "BOTTOM_STRONG": "Đáy Mạnh",
    "BOTTOM_MEDIUM": "Đáy TB",
    "BOTTOM_WEAK": "Đáy Yếu",
    "TAKE_PROFIT_STRONG": "Chốt lời Mạnh",
    "TAKE_PROFIT_MEDIUM": "Chốt lời TB",
    "STRONG_UPTREND_BUY": "Uptrend Mạnh",
    "EARLY_UPTREND": "Uptrend TB",
    "STRONG_BOTTOM_ZONE": "Đáy Mạnh",
    "WATCH_BOTTOM_ZONE": "Đáy Yếu",
}


def format_signal_label_vi(signal_type: str) -> str:
    """Return human-readable Vietnamese tier label for 6-tier or legacy signal names."""
    key = str(signal_type or "").upper()
    return _SIGNAL_LABELS_VI.get(key, str(signal_type or "SIGNAL"))


def is_strong_signal_type(signal_type: str) -> bool:
    """Return True for high-conviction STRONG tier signals across new & legacy naming."""
    return "STRONG" in str(signal_type or "").upper()


def _group_alerts(
    alerts: list[dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    uptrend: list[dict[str, Any]] = []
    bottom: list[dict[str, Any]] = []
    take_profit: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []

    for alert in alerts:
        sig = str(alert.get("signal_type", "")).upper()
        if "UPTREND" in sig:
            uptrend.append(alert)
        elif "BOTTOM" in sig:
            bottom.append(alert)
        elif "TAKE_PROFIT" in sig:
            take_profit.append(alert)
        else:
            other.append(alert)

    groups: list[tuple[str, list[dict[str, Any]]]] = []
    if uptrend:
        groups.append(("🟢 MUA UPTREND", uptrend))
    if bottom:
        groups.append(("🟡 VÙNG ĐÁY", bottom))
    if take_profit:
        groups.append(("🔴 CHỐT LỜI / PHÂN PHỐI", take_profit))
    if other:
        groups.append(("🔔 TÍN HIỆU KHÁC", other))
    return groups


def _macro_summary_line(macro: dict[str, Any] | None) -> str | None:
    if not macro:
        return None
    parts: list[str] = []
    if macro.get("vnindex_close") is not None:
        ret = _to_float(macro.get("vnindex_ret_1d"), 0.0)
        parts.append(f"VNINDEX {float(macro['vnindex_close']):,.2f} ({ret:+.2f}%)")
    if macro.get("vnindex_rsi_14") is not None:
        parts.append(f"RSI {float(macro['vnindex_rsi_14']):.1f}")
    if macro.get("mkt_pct_above_ma20") is not None:
        parts.append(f">MA20 {float(macro['mkt_pct_above_ma20']):.1f}%")
    if not parts:
        return None
    return "📊 " + " | ".join(parts)


def format_mobile_alert_text(
    alerts: list[dict[str, Any]],
    macro: dict[str, Any] | None = None,
    dashboard_url: str | None = None,
) -> str:
    """Format alerts into compact Vietnamese plain text suitable for Zalo, Ntfy, and mobile screens."""
    header_time = ""
    if macro and macro.get("scan_time"):
        header_time = f" ({macro['scan_time']})"
    elif alerts and alerts[0].get("created_at"):
        header_time = f" ({alerts[0]['created_at']})"

    lines: list[str] = [f"🚨 CẢNH BÁO VN100{header_time}"]
    macro_line = _macro_summary_line(macro)
    if macro_line:
        lines.append(macro_line)

    if not alerts:
        lines.append("Không có tín hiệu mới.")
    else:
        for group_title, items in _group_alerts(alerts):
            lines.append("")
            lines.append(f"{group_title} ({len(items)})")
            for a in items:
                sym = str(a.get("symbol", "?"))
                sig = str(a.get("signal_type", "SIGNAL"))
                price = _to_float(a.get("price"))
                b_score = _to_float(a.get("bottom_score"))
                u_score = _to_float(a.get("uptrend_score"))
                buy_zone = str(a.get("buy_zone") or "N/A")
                sl = _to_float(a.get("stop_loss"))
                tp1 = _to_float(a.get("target_1"))
                sl_pct = _format_pct(_pct_diff(sl, price))
                tp_pct = _format_pct(_pct_diff(tp1, price))
                reasons = _truncate_text(str(a.get("reasons") or ""))

                lines.append(f"• {sym} [{sig}] ({format_signal_label_vi(sig)})")
                lines.append(
                    f"  Giá {price:,.0f} | Đáy {b_score:.1f} | Uptrend {u_score:.1f}"
                )
                lines.append(
                    f"  Mua: {buy_zone} | SL {sl:,.0f} ({sl_pct}) | TP1 {tp1:,.0f} ({tp_pct})"
                )
                if reasons:
                    lines.append(f"  Lý do: {reasons}")

    url = _resolve_dashboard_url(dashboard_url)
    if url:
        lines.append("")
        lines.append(f"🔗 Dashboard: {url}")

    return "\n".join(lines)


def format_telegram_html(
    alerts: list[dict[str, Any]],
    macro: dict[str, Any] | None = None,
    dashboard_url: str | None = None,
) -> str:
    """Format alerts using Telegram HTML parse mode with full html.escape() safety."""
    esc = lambda v: html.escape(str(v), quote=True)

    header_time = ""
    if macro and macro.get("scan_time"):
        header_time = f" ({esc(macro['scan_time'])})"
    elif alerts and alerts[0].get("created_at"):
        header_time = f" ({esc(alerts[0]['created_at'])})"

    lines: list[str] = [f"🚨 <b>CẢNH BÁO VN100</b>{header_time}"]
    macro_line = _macro_summary_line(macro)
    if macro_line:
        lines.append(esc(macro_line))

    if not alerts:
        lines.append("<i>Không có tín hiệu mới.</i>")
    else:
        for group_title, items in _group_alerts(alerts):
            lines.append("")
            lines.append(f"<b>{esc(group_title)} ({len(items)})</b>")
            for a in items:
                sym = esc(a.get("symbol", "?"))
                sig = esc(a.get("signal_type", "SIGNAL"))
                price = _to_float(a.get("price"))
                b_score = _to_float(a.get("bottom_score"))
                u_score = _to_float(a.get("uptrend_score"))
                buy_zone = esc(a.get("buy_zone") or "N/A")
                sl = _to_float(a.get("stop_loss"))
                tp1 = _to_float(a.get("target_1"))
                sl_pct = esc(_format_pct(_pct_diff(sl, price)))
                tp_pct = esc(_format_pct(_pct_diff(tp1, price)))
                reasons = esc(_truncate_text(str(a.get("reasons") or "")))

                lines.append(f"• <b>{sym}</b> <code>{sig}</code> <i>({esc(format_signal_label_vi(sig))})</i>")
                lines.append(
                    f"  Giá <code>{price:,.0f}</code> | Đáy <code>{b_score:.1f}</code> | Uptrend <code>{u_score:.1f}</code>"
                )
                lines.append(
                    f"  Mua <code>{buy_zone}</code> | SL <code>{sl:,.0f}</code> ({sl_pct}) | TP1 <code>{tp1:,.0f}</code> ({tp_pct})"
                )
                if reasons:
                    lines.append(f"  <i>{reasons}</i>")

    url = _resolve_dashboard_url(dashboard_url)
    if url:
        esc_url = esc(url)
        lines.append("")
        lines.append(f'🔗 <a href="{esc_url}">Mở Dashboard VN100</a>')

    return "\n".join(lines)


def _check_json_api_response(resp: requests.Response, channel_name: str) -> str | None:
    """Validate HTTP status and JSON 'ok' flag for Zalo/Telegram responses."""
    body: Any = None
    try:
        body = resp.json()
    except Exception:
        body = None

    desc = ""
    if isinstance(body, dict):
        desc = str(
            body.get("description")
            or body.get("message")
            or body.get("error")
            or ""
        ).strip()

    if resp.status_code >= 400:
        detail = desc or (resp.text[:200] if resp.text else "Request failed")
        return f"{channel_name} HTTP {resp.status_code}: {detail}"

    if isinstance(body, dict) and body.get("ok") is False:
        detail = desc or json.dumps(body, ensure_ascii=False)[:200]
        return f"{channel_name} API error: {detail}"

    return None


def _send_zalo_bot(token: str, chat_id: str, text: str) -> str | None:
    url = f"{ZALO_BOT_API_BASE}/bot{token}/sendMessage"
    for chunk in chunk_text(text, max_len=1900):
        resp = requests.post(url, json={"chat_id": chat_id, "text": chunk}, timeout=8)
        err = _check_json_api_response(resp, "Zalo Bot")
        if err:
            return err
    return None


def _send_telegram(token: str, chat_id: str, html_text: str) -> str | None:
    url = f"{TELEGRAM_API_BASE}/bot{token}/sendMessage"
    for chunk in chunk_text(html_text, max_len=4000):
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=8,
        )
        err = _check_json_api_response(resp, "Telegram")
        if err:
            return err
    return None


def _send_ntfy(
    server: str,
    topic: str,
    text: str,
    alerts: list[dict[str, Any]],
    dashboard_url: str,
) -> str | None:
    url = f"{server.rstrip('/')}/{topic}"
    symbols = [str(a.get("symbol", "")).strip() for a in alerts if a.get("symbol")]
    if symbols:
        head = ", ".join(symbols[:3])
        extra = f" (+{len(symbols) - 3})" if len(symbols) > 3 else ""
        title = f"VN100 Alert: {head}{extra}"
    else:
        title = "VN100 Alert"

    has_strong = any(is_strong_signal_type(str(a.get("signal_type", ""))) for a in alerts)
    headers: dict[str, str] = {
        "Title": title,
        "Priority": "high" if has_strong else "default",
        "Tags": "chart_with_upwards_trend,rotating_light",
    }
    if dashboard_url:
        headers["Click"] = dashboard_url

    resp = requests.post(url, data=text.encode("utf-8"), headers=headers, timeout=8)
    if resp.status_code >= 400:
        return f"Ntfy HTTP {resp.status_code}: {(resp.text or '')[:200]}"
    return None


def _send_webhook(
    webhook_url: str,
    text: str,
    html_text: str,
    alerts: list[dict[str, Any]],
    macro: dict[str, Any] | None,
    dashboard_url: str,
) -> str | None:
    payload: dict[str, Any] = {
        "text": text,
        "html": html_text,
        "alerts": alerts,
    }
    if macro is not None:
        payload["macro"] = macro
    if dashboard_url:
        payload["dashboard_url"] = dashboard_url

    resp = requests.post(webhook_url, json=payload, timeout=8)
    if resp.status_code >= 400:
        return f"Webhook HTTP {resp.status_code}: {(resp.text or '')[:200]}"
    return None


def dispatch_mobile_alerts(
    alerts: list[dict[str, Any]],
    macro: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Dispatch alerts across configured mobile channels (Zalo Bot, Telegram, Ntfy, Webhook)."""
    zalo_token = _env("ZALO_BOT_TOKEN")
    zalo_chat = _env("ZALO_CHAT_ID")
    tg_token = _env("TELEGRAM_BOT_TOKEN")
    tg_chat = _env("TELEGRAM_CHAT_ID")
    ntfy_topic = _env("NTFY_TOPIC")
    ntfy_server = (_env("NTFY_SERVER") or DEFAULT_NTFY_SERVER).rstrip("/")
    webhook_url = _env("ALERT_WEBHOOK_URL")
    dashboard_url = _env("PUBLIC_DASHBOARD_URL")

    results: dict[str, dict[str, Any]] = {
        "zalo_bot": {"configured": bool(zalo_token and zalo_chat), "sent": False, "error": None},
        "telegram": {"configured": bool(tg_token and tg_chat), "sent": False, "error": None},
        "ntfy": {"configured": bool(ntfy_topic), "sent": False, "error": None},
        "webhook": {"configured": bool(webhook_url), "sent": False, "error": None},
    }

    if not alerts:
        return results

    plain_text = format_mobile_alert_text(alerts, macro=macro, dashboard_url=dashboard_url)
    tg_html = format_telegram_html(alerts, macro=macro, dashboard_url=dashboard_url)

    def _run(channel: str, fn: Any) -> None:
        if not results[channel]["configured"]:
            return
        try:
            err = fn()
        except Exception as exc:
            err = str(exc)
        if err:
            log.warning("%s alert dispatch failed: %s", channel, err)
            results[channel]["error"] = err
        else:
            results[channel]["sent"] = True

    _run("zalo_bot", lambda: _send_zalo_bot(zalo_token, zalo_chat, plain_text))
    _run("telegram", lambda: _send_telegram(tg_token, tg_chat, tg_html))
    _run("ntfy", lambda: _send_ntfy(ntfy_server, ntfy_topic, plain_text, alerts, dashboard_url))
    _run("webhook", lambda: _send_webhook(webhook_url, plain_text, tg_html, alerts, macro, dashboard_url))

    return results
