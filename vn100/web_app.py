"""Starlette REST API, SSE Real-Time Hub & mobile-first PWA Vietnamese Web Dashboard for VN100 Radar."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import json
import logging
import math
import os
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, AsyncIterator, Mapping

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from vn100.config import BASE_DIR, DATA_DIR, ICT_TZ, OUTPUTS_DIR
from vn100.indicators import attach_fundamentals_pit, compute_stock_technicals_and_flow
from vn100.notifier import discover_zalo_chat_id, get_channel_status
from vn100.realtime_scanner import AlertManager, _release_unused_memory, run_realtime_scan

log = logging.getLogger(__name__)

_SCAN_EXPORT_COLS = [
    "symbol", "sector_vn", "trading_date", "action_signal",
    "bottom_tier", "uptrend_tier", "take_profit_tier", "signal_family", "signal_tier",
    "is_superwave_up", "is_added_sw",
    "bottom_score", "uptrend_score", "take_profit_score",
    "ml_bottom_prob", "ml_uptrend_prob", "ml_multibagger_prob",
    "bottom_tech", "bottom_flow", "bottom_fund", "bottom_macro",
    "uptrend_tech", "uptrend_flow", "uptrend_fund", "uptrend_macro",
    "close_raw", "pct_change", "vol_ratio_20d", "vol_projection_scale", "active_buy_pct",
    "foreign_net_val_1d", "foreign_net_val_5d",
    "rsi_14", "drawdown_60d_pct", "dist_ma20_pct", "rs_20d_vs_vnindex",
    "pe_pit", "pb_pit", "roe_pct", "profit_yoy_pct",
    "rev_yoy_pct", "q_profit", "q_profit_bn", "profit_qoq_pct", "net_margin_pct",
    "debt_equity", "fund_warning", "eps", "bv",
    "news_sent_mean_15d", "news_risk_any_20d", "news_legal_20d", "news_forced_sell_20d", "news_dilution_20d",
    "rss_headline", "rss_source", "rss_sentiment", "rss_url", "rss_risk_flag",
    "buy_zone_low", "buy_zone_high", "stop_loss", "target_1", "target_2", "trail_trigger", "rr_ratio",
    "reasons", "scan_timestamp",
]


_TUNNEL_BINARY_CANDIDATES: dict[str, tuple[Path, ...]] = {
    "cloudflared": (
        Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe"),
        Path(r"C:\Program Files\cloudflared\cloudflared.exe"),
        Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe",
    ),
    "ngrok": (
        Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ngrok.exe",
        Path(r"C:\Program Files\ngrok\ngrok.exe"),
        Path(r"C:\ProgramData\chocolatey\bin\ngrok.exe"),
    ),
    "tailscale": (
        Path(r"C:\Program Files\Tailscale\tailscale.exe"),
        Path(r"C:\Program Files (x86)\Tailscale\tailscale.exe"),
        Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "tailscale.exe",
    ),
}

_ALLOWED_ENV_KEYS = (
    "CLOUDFLARE_TUNNEL_TOKEN",
    "PUBLIC_DASHBOARD_URL",
    "NGROK_AUTHTOKEN",
    "NGROK_DOMAIN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "NTFY_TOPIC",
    "NTFY_SERVER",
    "ALERT_WEBHOOK_URL",
)

_PROXY_HEADER_NAMES = (
    "x-forwarded-for",
    "cf-connecting-ip",
    "forwarded",
    "x-real-ip",
    "true-client-ip",
    "x-forwarded-host",
)


def find_tunnel_binary(name: str) -> str | None:
    """Locate cloudflared, ngrok, or tailscale binary in PATH or standard Windows folders."""
    found = shutil.which(name)
    if found:
        return found
    for candidate in _TUNNEL_BINARY_CANDIDATES.get(name, ()):
        if candidate.exists():
            return str(candidate)
    if name == "ngrok":
        pkg_root = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.exists():
            for match in pkg_root.glob("Ngrok.Ngrok*/ngrok.exe"):
                return str(match)
    return None


def get_tailscale_funnel_url() -> str | None:
    """Inspect local `tailscale status --json` to derive fixed https://<machine>.<tailnet>.ts.net URL."""
    ts_bin = find_tunnel_binary("tailscale")
    if not ts_bin:
        return None
    try:
        proc = subprocess.run(
            [ts_bin, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        info = json.loads(proc.stdout)
        self_node = info.get("Self") if isinstance(info, dict) else None
        dns_name = str((self_node or {}).get("DNSName") or "").strip().rstrip(".")
        if dns_name and "." in dns_name:
            return f"https://{dns_name}"
    except Exception:
        return None
    return None


def _normalize_public_url(raw: str) -> str:
    val = (raw or "").strip().rstrip("/")
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        return f"https://{val}"
    return val


def resolve_tunnel_plan(
    tunnel_mode: str = "auto",
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Select the active permanent/quick tunnel mode and derive expected public URL."""
    src = env if env is not None else os.environ
    mode = (tunnel_mode or "auto").strip().lower()
    cf_tok = (src.get("CLOUDFLARE_TUNNEL_TOKEN") or "").strip()
    pub_url = _normalize_public_url(src.get("PUBLIC_DASHBOARD_URL") or "")
    ng_tok = (src.get("NGROK_AUTHTOKEN") or "").strip()
    ng_dom = (src.get("NGROK_DOMAIN") or "").strip()
    ng_host = ng_dom.removeprefix("https://").removeprefix("http://").strip().rstrip("/")

    cf_bin = find_tunnel_binary("cloudflared")
    ng_bin = find_tunnel_binary("ngrok")
    ts_bin = find_tunnel_binary("tailscale")
    ts_url = get_tailscale_funnel_url() if mode in ("auto", "tailscale-funnel") else None

    if mode == "auto":
        if cf_tok and cf_bin:
            mode = "cloudflare-named"
        elif ng_tok and ng_host and ng_bin:
            mode = "ngrok-static"
        elif ts_bin and ts_url:
            mode = "tailscale-funnel"
        else:
            mode = "quick"

    if mode == "cloudflare-named":
        missing = []
        if not cf_bin:
            missing.append("cloudflared binary")
        if not cf_tok:
            missing.append("CLOUDFLARE_TUNNEL_TOKEN")
        return {
            "mode": mode,
            "ready": not missing,
            "public_url": pub_url or None,
            "missing": missing,
        }
    if mode == "ngrok-static":
        missing = []
        if not ng_bin:
            missing.append("ngrok binary")
        if not ng_tok:
            missing.append("NGROK_AUTHTOKEN")
        if not ng_host:
            missing.append("NGROK_DOMAIN")
        return {
            "mode": mode,
            "ready": not missing,
            "public_url": f"https://{ng_host}" if ng_host else (pub_url or None),
            "ngrok_domain": ng_host or None,
            "missing": missing,
        }
    if mode == "tailscale-funnel":
        missing = []
        if not ts_bin:
            missing.append("tailscale binary")
        if ts_bin and not ts_url:
            missing.append("Tailscale login/DNSName")
        return {
            "mode": mode,
            "ready": not missing,
            "public_url": ts_url or pub_url or None,
            "missing": missing,
        }

    return {
        "mode": "quick",
        "ready": bool(cf_bin),
        "public_url": pub_url or None,
        "missing": [] if cf_bin else ["cloudflared binary"],
    }


def get_tunnel_status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return masked permanent tunnel status (never exposing raw secret tokens)."""
    src = env if env is not None else os.environ
    plan = resolve_tunnel_plan("auto", env=src)
    cf_tok = (src.get("CLOUDFLARE_TUNNEL_TOKEN") or "").strip()
    ng_tok = (src.get("NGROK_AUTHTOKEN") or "").strip()
    ng_dom = (src.get("NGROK_DOMAIN") or "").strip()
    pub_url = _normalize_public_url(src.get("PUBLIC_DASHBOARD_URL") or "") or plan.get("public_url")
    ts_url = get_tailscale_funnel_url()

    return {
        "active_mode": plan["mode"],
        "ready": plan["ready"],
        "public_url": pub_url,
        "missing": plan.get("missing", []),
        "binaries": {
            "cloudflared": {"installed": bool(find_tunnel_binary("cloudflared"))},
            "ngrok": {"installed": bool(find_tunnel_binary("ngrok"))},
            "tailscale": {"installed": bool(find_tunnel_binary("tailscale"))},
        },
        "providers": {
            "cloudflare_named": {
                "configured": bool(cf_tok),
                "token_masked": "***" if cf_tok else "",
                "public_url": pub_url if cf_tok else "",
            },
            "ngrok_static": {
                "configured": bool(ng_tok and ng_dom),
                "token_masked": "***" if ng_tok else "",
                "domain": ng_dom,
            },
            "tailscale_funnel": {
                "configured": bool(ts_url),
                "dns_url": ts_url or "",
            },
        },
    }


def upsert_env_file(
    updates: Mapping[str, str],
    env_path: Path | None = None,
) -> list[str]:
    """Safely update allowed keys in .env and sync os.environ without exposing secrets."""
    target = env_path or (BASE_DIR / ".env")
    clean_updates: dict[str, str] = {}
    for k, v in updates.items():
        if k in _ALLOWED_ENV_KEYS and v is not None:
            s_val = str(v).strip()
            if s_val:
                clean_updates[k] = s_val

    if not clean_updates:
        return []

    existing_lines: list[str] = []
    if target.exists():
        existing_lines = target.read_text(encoding="utf-8").splitlines()

    seen_keys: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in clean_updates:
                new_lines.append(f"{key}={clean_updates[key]}")
                seen_keys.add(key)
                continue
        new_lines.append(line)

    for k, v in clean_updates.items():
        if k not in seen_keys:
            new_lines.append(f"{k}={v}")

    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    for k, v in clean_updates.items():
        os.environ[k] = v
    return list(clean_updates.keys())


def is_direct_loopback_request(request: Request) -> bool:
    """Allow config writes ONLY from direct loopback (127.0.0.1 / ::1) with zero proxy headers."""
    lower_headers = {k.lower() for k in request.headers.keys()}
    if any(h in lower_headers for h in _PROXY_HEADER_NAMES):
        return False
    client_host = (request.client.host if request.client else "") or ""
    return client_host in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def _sanitize_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _sanitize_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_obj(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return obj.strftime("%Y-%m-%d")
    return obj


def _json_ok(data: Any) -> JSONResponse:
    return JSONResponse(_sanitize_obj(data))


def get_hose_session_status(now_ict: datetime | None = None) -> dict[str, Any]:
    """Return HOSE trading session state and recommended scan interval in ICT."""
    now = now_ict or datetime.now(ICT_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=ICT_TZ)
    mins = now.hour * 60 + now.minute
    is_weekday = now.weekday() < 5
    if is_weekday and (540 <= mins < 690):
        state, label, is_trading, interval = "TRADING_MORNING", "Đang giao dịch (Sáng)", True, 20.0
    elif is_weekday and (690 <= mins < 780):
        state, label, is_trading, interval = "LUNCH_BREAK", "Nghỉ trưa", False, 90.0
    elif is_weekday and (780 <= mins < 900):
        state, label, is_trading, interval = "TRADING_AFTERNOON", "Đang giao dịch (Chiều)", True, 20.0
    else:
        state, label, is_trading, interval = "AFTER_HOURS", "Ngoài giờ", False, 180.0

    return {
        "state": state,
        "label": label,
        "is_trading": is_trading,
        "recommended_interval_sec": interval,
        "server_time_ict": now.strftime("%Y-%m-%d %H:%M:%S ICT"),
        "tick_time": now.strftime("%H:%M:%S"),
    }


def _extract_scan_payload(scan_res: dict[str, Any]) -> dict[str, Any]:
    """Convert run_realtime_scan() output into JSON-safe dict without relying solely on disk."""
    macro = _sanitize_obj(scan_res.get("macro") or {})
    raw_stocks = scan_res.get("stocks")
    if isinstance(raw_stocks, pd.DataFrame):
        cols = [c for c in _SCAN_EXPORT_COLS if c in raw_stocks.columns]
        sub = raw_stocks[cols] if cols else raw_stocks
        stocks = _sanitize_obj(sub.replace({np.nan: None}).to_dict("records"))
    elif isinstance(raw_stocks, list):
        stocks = _sanitize_obj(raw_stocks)
    else:
        stocks = []
    new_alerts = _sanitize_obj(scan_res.get("new_alerts") or [])
    return {
        "macro": macro,
        "stocks": stocks,
        "new_alerts_count": len(new_alerts),
    }


class SignalStreamHub:
    """Async pub/sub SSE hub coordinating background HOSE scans and instant alert broadcasts."""

    def __init__(
        self,
        trading_interval_sec: float = 20.0,
        lunch_interval_sec: float = 90.0,
        offhours_interval_sec: float = 180.0,
        heartbeat_interval_sec: float = 15.0,
    ) -> None:
        self.trading_interval_sec = trading_interval_sec
        self.lunch_interval_sec = lunch_interval_sec
        self.offhours_interval_sec = offhours_interval_sec
        self.heartbeat_interval_sec = heartbeat_interval_sec

        self._loop: asyncio.AbstractEventLoop | None = None
        self._scan_lock: asyncio.Lock | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._bg_task: asyncio.Task[None] | None = None
        self._seq: int = 0
        self._scan_count: int = 0
        self._last_scan_at: str | None = None
        self._last_alert_at: str | None = None
        self._last_error: str | None = None
        self._cached_scan: dict[str, Any] | None = None

    def _ensure_loop_state(self) -> asyncio.AbstractEventLoop:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self._scan_lock = asyncio.Lock()
            self._subscribers = set()
            self._bg_task = None
        elif self._scan_lock is None:
            self._scan_lock = asyncio.Lock()
        return loop

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    @staticmethod
    def format_sse(event: str, data: Any, event_id: int | None = None) -> str:
        payload = json.dumps(_sanitize_obj(data), ensure_ascii=False)
        lines: list[str] = []
        if event_id is not None:
            lines.append(f"id: {event_id}")
        lines.append(f"event: {event}")
        for part in payload.splitlines() or ["{}"]:
            lines.append(f"data: {part}")
        return "\n".join(lines) + "\n\n"

    def read_latest_scan(self) -> dict[str, Any]:
        scan_json = OUTPUTS_DIR / "latest_scan.json"
        if scan_json.exists():
            try:
                with open(scan_json, "r", encoding="utf-8") as f:
                    data = _sanitize_obj(json.load(f))
                self._cached_scan = data
                return data
            except Exception as exc:
                log.warning("Failed reading latest_scan.json: %s", exc)
        if self._cached_scan is not None:
            return self._cached_scan
        return {"macro": {}, "stocks": []}

    def get_cached_scan(self) -> dict[str, Any]:
        return self._cached_scan or self.read_latest_scan()

    def status(self) -> dict[str, Any]:
        sess = get_hose_session_status()
        bg_running = self._bg_task is not None and not self._bg_task.done()
        scan_locked = self._scan_lock is not None and self._scan_lock.locked()
        return {
            "active_subscribers": len(self._subscribers),
            "background_running": bg_running,
            "scan_in_progress": scan_locked,
            "scan_count": self._scan_count,
            "event_seq": self._seq,
            "last_scan_at": self._last_scan_at,
            "last_alert_at": self._last_alert_at,
            "last_error": self._last_error,
            "session": sess,
            "intervals_sec": {
                "trading": self.trading_interval_sec,
                "lunch": self.lunch_interval_sec,
                "after_hours": self.offhours_interval_sec,
                "heartbeat": self.heartbeat_interval_sec,
            },
        }

    async def build_snapshot(self, alert_limit: int = 50) -> dict[str, Any]:
        scan = await asyncio.to_thread(self.read_latest_scan)
        alerts = await asyncio.to_thread(lambda: AlertManager().get_recent_alerts(limit=alert_limit))
        sess = get_hose_session_status()
        return _sanitize_obj(
            {
                "type": "snapshot",
                "scan": scan,
                "alerts": alerts,
                "session": sess,
                "hub": self.status(),
                "ts": sess["server_time_ict"],
            }
        )

    async def publish(self, event: str, data: dict[str, Any]) -> int:
        self._ensure_loop_state()
        seq = self.next_seq()
        sanitized = _sanitize_obj(data)
        if event == "signal_alert":
            self._last_alert_at = datetime.now(ICT_TZ).strftime("%Y-%m-%d %H:%M:%S ICT")
        msg = {"id": seq, "event": event, "data": sanitized}

        delivered = 0
        for q in list(self._subscribers):
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(msg)
                delivered += 1
        return delivered

    def _ensure_bg_loop(self) -> None:
        if self._bg_task is None or self._bg_task.done():
            self._bg_task = asyncio.create_task(self._background_loop())

    async def subscribe(self, start_background: bool = True) -> asyncio.Queue[dict[str, Any]]:
        self._ensure_loop_state()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.add(q)
        if start_background:
            self._ensure_bg_loop()
        return q

    async def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)
        if not self._subscribers and self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bg_task
            self._bg_task = None

    async def run_scan(self, dispatch_alerts: bool = True, source: str = "auto") -> dict[str, Any]:
        self._ensure_loop_state()
        assert self._scan_lock is not None
        async with self._scan_lock:
            res = await asyncio.to_thread(run_realtime_scan, True, dispatch_alerts)
            payload = _extract_scan_payload(res)
            self._cached_scan = {"macro": payload["macro"], "stocks": payload["stocks"]}
            self._scan_count += 1
            sess = get_hose_session_status()
            self._last_scan_at = sess["server_time_ict"]
            self._last_error = None

            await self.publish(
                "scan_update",
                {
                    "macro": payload["macro"],
                    "stocks": payload["stocks"],
                    "new_alerts_count": payload["new_alerts_count"],
                    "source": source,
                    "session": sess,
                    "ts": sess["server_time_ict"],
                },
            )

            new_alerts = _sanitize_obj(res.get("new_alerts") or [])
            strong_alerts = [
                a
                for a in new_alerts
                if str(a.get("signal_type", ""))
                in ("UPTREND_STRONG", "BOTTOM_STRONG", "TAKE_PROFIT_STRONG", "STRONG_UPTREND_BUY", "STRONG_BOTTOM_ZONE")
            ]
            if strong_alerts:
                await self.publish(
                    "signal_alert",
                    {
                        "alerts": strong_alerts,
                        "macro": payload["macro"],
                        "is_test": False,
                        "ts": sess["server_time_ict"],
                    },
                )
            return payload

    def _needs_immediate_scan(self, now_ict: datetime | None = None) -> bool:
        if self._scan_count > 0:
            return False
        cached = self._cached_scan or self.read_latest_scan()
        trading_date = str((cached.get("macro") or {}).get("trading_date") or "").strip()
        if not trading_date:
            return True
        now = now_ict or datetime.now(ICT_TZ)
        # Expected latest weekday session <= today (Sat/Sun -> Friday)
        d = now.date()
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        return trading_date < d.strftime("%Y-%m-%d")

    async def _background_loop(self) -> None:
        try:
            first_tick = True
            while self._subscribers:
                sess = get_hose_session_status()
                if sess["state"].startswith("TRADING"):
                    interval = self.trading_interval_sec
                elif sess["state"] == "LUNCH_BREAK":
                    interval = self.lunch_interval_sec
                else:
                    interval = self.offhours_interval_sec

                run_now = first_tick and self._needs_immediate_scan()
                first_tick = False
                if not run_now:
                    await asyncio.sleep(interval)
                if not self._subscribers:
                    break
                if self._scan_lock is not None and self._scan_lock.locked():
                    continue
                try:
                    await self.run_scan(dispatch_alerts=True, source="startup" if run_now else "auto")
                except Exception as exc:
                    self._last_error = str(exc)
                    log.warning("Background SSE scan failed: %s", exc)
        except asyncio.CancelledError:
            pass

    async def shutdown(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._bg_task
        self._bg_task = None
        self._subscribers.clear()


stream_hub = SignalStreamHub()


@contextlib.asynccontextmanager
async def _app_lifespan(app_instance: Starlette) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await stream_hub.shutdown()


_MANIFEST_DATA = {
    "name": "VN100 Bottom & Uptrend Radar",
    "short_name": "VN100 Radar",
    "description": "Quét tín hiệu đáy và điểm mua Uptrend rổ VN100 real-time trên điện thoại & PC",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#0b111e",
    "theme_color": "#0b111e",
    "orientation": "portrait-primary",
    "icons": [
        {
            "src": "/icon.svg",
            "sizes": "any",
            "type": "image/svg+xml",
            "purpose": "any maskable",
        }
    ],
}

_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="28" fill="#0b111e"/>
  <circle cx="64" cy="64" r="44" fill="none" stroke="#253454" stroke-width="4"/>
  <circle cx="64" cy="64" r="28" fill="none" stroke="#3b82f6" stroke-width="3" stroke-dasharray="6 4"/>
  <circle cx="64" cy="64" r="12" fill="none" stroke="#10b981" stroke-width="3"/>
  <line x1="64" y1="64" x2="96" y2="34" stroke="#10b981" stroke-width="4" stroke-linecap="round"/>
  <circle cx="92" cy="38" r="6" fill="#10b981"/>
  <circle cx="64" cy="64" r="5" fill="#e6edf7"/>
</svg>
"""

_SW_JS = """const CACHE_NAME = 'vn100-radar-shell-v12';
const APP_SHELL = ['/', '/manifest.webmanifest', '/icon.svg'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientsArr) => {
      for (const client of clientsArr) {
        if ('focus' in client) {
          client.focus();
          if (event.notification.data && event.notification.data.symbol) {
            client.postMessage({ type: 'OPEN_SYMBOL', symbol: event.notification.data.symbol });
          }
          return;
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.pathname.startsWith('/api/')) {
    return;
  }
  event.respondWith(
    fetch(APP_SHELL.includes(url.pathname) ? new Request(event.request, { cache: 'no-store' }) : event.request)
      .then((resp) => {
        if (resp && resp.ok && APP_SHELL.includes(url.pathname)) {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone)).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(event.request).then((cached) => cached || caches.match('/')))
  );
});
"""


async def manifest_webmanifest(request: Request) -> Response:
    return Response(
        json.dumps(_MANIFEST_DATA, ensure_ascii=False, indent=2),
        media_type="application/manifest+json",
    )


async def icon_svg(request: Request) -> Response:
    return Response(_ICON_SVG, media_type="image/svg+xml")


async def service_worker_js(request: Request) -> Response:
    return Response(
        _SW_JS,
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


async def api_stream_status(request: Request) -> JSONResponse:
    return _json_ok(stream_hub.status())


async def api_stream(request: Request) -> StreamingResponse:
    once = request.query_params.get("once") == "1"

    async def event_generator() -> AsyncIterator[str]:
        if once:
            snap = await stream_hub.build_snapshot()
            yield stream_hub.format_sse("snapshot", snap, event_id=stream_hub.next_seq())
            return

        q = await stream_hub.subscribe(start_background=True)
        try:
            snap = await stream_hub.build_snapshot()
            yield stream_hub.format_sse("snapshot", snap, event_id=stream_hub.next_seq())
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=stream_hub.heartbeat_interval_sec)
                    yield stream_hub.format_sse(msg["event"], msg["data"], event_id=msg["id"])
                except asyncio.TimeoutError:
                    sess = get_hose_session_status()
                    hb = {
                        "ts": sess["server_time_ict"],
                        "tick_time": sess["tick_time"],
                        "session": sess,
                        "active_subscribers": len(stream_hub._subscribers),
                    }
                    yield stream_hub.format_sse("heartbeat", hb, event_id=stream_hub.next_seq())
        except (asyncio.CancelledError, GeneratorExit):
            pass
        finally:
            await stream_hub.unsubscribe(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def api_scan(request: Request) -> JSONResponse:
    refresh = request.query_params.get("refresh") == "1"
    scan_json = OUTPUTS_DIR / "latest_scan.json"
    if refresh or not scan_json.exists():
        payload = await stream_hub.run_scan(dispatch_alerts=refresh, source="manual")
        return _json_ok(payload)

    with open(scan_json, "r", encoding="utf-8") as f:
        return _json_ok(json.load(f))


_STOCK_DETAIL_PANEL_COLS = [
    "symbol", "date", "open", "high", "low", "close", "close_raw", "volume",
    "ema_10", "sma_20", "sma_50", "sma_200", "rsi_14", "mfi_14",
    "foreign_net_val_1d", "pe_pit", "pb_pit",
]


def _load_stock_detail_sync(symbol: str) -> tuple[dict[str, Any] | None, str | None]:
    """Load 180-session chart bars for 1 symbol with minimal RAM (filtered parquet + fallback)."""
    panel_path = DATA_DIR / "feature_panel_2020_2026.parquet"
    daily_path = DATA_DIR / "daily_stocks.parquet"
    sub = pd.DataFrame()

    if panel_path.exists():
        avail = set(pq.read_schema(panel_path).names)
        read_cols = [c for c in _STOCK_DETAIL_PANEL_COLS if c in avail]
        sub = pd.read_parquet(
            panel_path,
            filters=[("symbol", "==", symbol)],
            columns=read_cols or None,
            use_threads=False,
        )
        if not sub.empty:
            sub = sub.sort_values("date").tail(180).copy()
    elif daily_path.exists():
        px_df = pd.read_parquet(daily_path, filters=[("symbol", "==", symbol)], use_threads=False)
        if not px_df.empty:
            tech_df = compute_stock_technicals_and_flow(px_df)
            fund_path = DATA_DIR / "fundamentals.parquet"
            if fund_path.exists():
                fn_df = pd.read_parquet(fund_path, filters=[("symbol", "==", symbol)], use_threads=False)
                if not fn_df.empty:
                    tech_df = attach_fundamentals_pit(tech_df, fn_df)
                del fn_df
            sub = tech_df.sort_values("date").tail(180).copy()
            del tech_df
        del px_df
    else:
        return None, "Chưa có dữ liệu feature panel hoặc daily_stocks"

    if sub.empty:
        _release_unused_memory()
        return None, f"Không tìm thấy mã {symbol}"

    sub["date_str"] = pd.to_datetime(sub["date"]).dt.strftime("%Y-%m-%d")
    bar_cols = [
        "date_str", "open", "high", "low", "close", "close_raw", "volume",
        "ema_10", "sma_20", "sma_50", "sma_200", "rsi_14", "mfi_14",
        "foreign_net_val_1d", "pe_pit", "pb_pit",
    ]
    bars = sub[[c for c in bar_cols if c in sub.columns]].to_dict("records")
    del sub

    scan_row = None
    scan_json = OUTPUTS_DIR / "latest_scan.json"
    if scan_json.exists():
        with open(scan_json, "r", encoding="utf-8") as f:
            s_data = json.load(f)
        for item in s_data.get("stocks", []):
            if item.get("symbol") == symbol:
                scan_row = item
                break

    ev_list: list[dict[str, Any]] = []
    ev_path = DATA_DIR / "corporate_events.parquet"
    if ev_path.exists():
        ev_avail = set(pq.read_schema(ev_path).names)
        ev_cols = [c for c in ("date", "title", "is_dividend", "is_insider_buy", "is_insider_sell") if c in ev_avail]
        ev_df = pd.read_parquet(
            ev_path,
            filters=[("symbol", "==", symbol)],
            columns=ev_cols or None,
            use_threads=False,
        )
        if not ev_df.empty:
            ev_sub = ev_df.sort_values("date", ascending=False).head(15)
            for _, r in ev_sub.iterrows():
                ev_list.append(
                    {
                        "date": pd.to_datetime(r["date"]).strftime("%Y-%m-%d"),
                        "title": r["title"],
                        "is_dividend": bool(r.get("is_dividend")),
                        "is_insider_buy": bool(r.get("is_insider_buy")),
                        "is_insider_sell": bool(r.get("is_insider_sell")),
                    }
                )
        del ev_df

    _release_unused_memory()
    return {"symbol": symbol, "latest": scan_row, "bars": bars, "events": ev_list}, None


async def api_stock_detail(request: Request) -> JSONResponse:
    symbol = request.path_params["symbol"].upper()
    payload, err = await asyncio.to_thread(_load_stock_detail_sync, symbol)
    if err is not None:
        return JSONResponse({"error": err}, status_code=404)
    return _json_ok(payload)


async def api_bottoms(request: Request) -> JSONResponse:
    stats_path = OUTPUTS_DIR / "bottom_stats.json"
    csv_path = OUTPUTS_DIR / "bottom_events_2020_2026.csv"
    if not stats_path.exists():
        return JSONResponse({"error": "Chưa chạy phân tích đáy"}, status_code=404)
    with open(stats_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if csv_path.exists():
        ev = pd.read_csv(csv_path).sort_values("date", ascending=False).head(250)
        data["events"] = ev.to_dict("records")
    return _json_ok(data)


async def api_uptrends(request: Request) -> JSONResponse:
    stats_path = OUTPUTS_DIR / "uptrend_stats.json"
    csv_path = OUTPUTS_DIR / "uptrend_events_2020_2026.csv"
    if not stats_path.exists():
        return JSONResponse({"error": "Chưa chạy phân tích uptrend"}, status_code=404)
    with open(stats_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if csv_path.exists():
        ev = pd.read_csv(csv_path).sort_values("date", ascending=False).head(250)
        data["events"] = ev.to_dict("records")
    return _json_ok(data)


async def api_backtest(request: Request) -> JSONResponse:
    sum_path = OUTPUTS_DIR / "backtest_summary.json"
    csv_path = OUTPUTS_DIR / "backtest_trades_2025_2026.csv"
    if not sum_path.exists():
        return JSONResponse({"error": "Chưa chạy backtest"}, status_code=404)
    with open(sum_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if csv_path.exists():
        tr = pd.read_csv(csv_path).sort_values("entry_date", ascending=False).head(250)
        data["trades"] = tr.to_dict("records")
    return _json_ok(data)


async def api_independent_backtest(request: Request) -> JSONResponse:
    sum_path = OUTPUTS_DIR / "independent_backtest_summary.json"
    trades_path = OUTPUTS_DIR / "independent_backtest_trades.csv"
    equity_path = OUTPUTS_DIR / "independent_backtest_equity.csv"
    if not sum_path.exists():
        return JSONResponse({"error": "Chưa chạy kiểm toán backtest độc lập"}, status_code=404)
    with open(sum_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if trades_path.exists():
        tr = pd.read_csv(trades_path)
        if not tr.empty and "trade_source" in tr.columns:
            tr["_is_port"] = (tr["trade_source"] == "PORTFOLIO").astype(int)
            tr = tr.sort_values(["_is_port", "entry_date"], ascending=[False, False]).drop(columns=["_is_port"])
        elif not tr.empty and "entry_date" in tr.columns:
            tr = tr.sort_values("entry_date", ascending=False)
        data["trades"] = tr.head(200).to_dict("records")
    else:
        data["trades"] = []
    if equity_path.exists():
        eq = pd.read_csv(equity_path)
        data["equity"] = eq.to_dict("records")
        del eq
    else:
        data["equity"] = (data.get("portfolio") or {}).get("equity_curve", [])
    gc.collect()
    return _json_ok(data)


async def api_alerts(request: Request) -> JSONResponse:
    alerts = await asyncio.to_thread(lambda: AlertManager().get_recent_alerts(limit=150))
    return _json_ok({"alerts": alerts})


async def api_alerts_test(request: Request) -> JSONResponse:
    sample = await asyncio.to_thread(lambda: AlertManager().send_test_alert())
    sess = get_hose_session_status()
    cached = stream_hub.get_cached_scan()
    await stream_hub.publish(
        "signal_alert",
        {
            "alerts": [sample],
            "macro": cached.get("macro", {}),
            "is_test": True,
            "ts": sess["server_time_ict"],
        },
    )
    return _json_ok({"status": "ok", "alert": sample, "delivery": sample.get("delivery", {})})


async def api_channels(request: Request) -> JSONResponse:
    return _json_ok(get_channel_status())


async def api_news(request: Request) -> JSONResponse:
    """Return latest multi-source financial news pulse across 7 Vietnamese news sites."""
    refresh = request.query_params.get("refresh") in ("1", "true", "yes")

    def _load() -> dict[str, Any]:
        from vn100.config import LIVE_RSS_NEWS_PATH
        from vn100.news_fetcher import fetch_live_rss_news, summarize_live_rss_pulse

        if not refresh and LIVE_RSS_NEWS_PATH.exists():
            try:
                df = pd.read_parquet(LIVE_RSS_NEWS_PATH)
                pulse = summarize_live_rss_pulse(df)
                pulse.pop("symbol_hits", None)
                return pulse
            except Exception:
                pass
        _, pulse = fetch_live_rss_news(timeout=5.0, save_cache=True)
        pulse.pop("symbol_hits", None)
        return pulse

    return _json_ok(await asyncio.to_thread(_load))


async def api_tunnel_status(request: Request) -> JSONResponse:
    return _json_ok(get_tunnel_status())


async def api_tunnel_config(request: Request) -> JSONResponse:
    if not is_direct_loopback_request(request):
        return JSONResponse(
            {
                "ok": False,
                "error": "Forbidden: Chỉ cho phép ghi cấu hình .env trực tiếp từ localhost (127.0.0.1 / ::1), không qua tunnel/proxy.",
            },
            status_code=403,
        )
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Payload JSON không hợp lệ"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "Payload phải là JSON object"}, status_code=400)

    filtered = {
        k: str(v).strip()
        for k, v in body.items()
        if k in _ALLOWED_ENV_KEYS and v is not None and str(v).strip()
    }
    if filtered.get("NGROK_DOMAIN") and not filtered.get("PUBLIC_DASHBOARD_URL"):
        dom = filtered["NGROK_DOMAIN"].removeprefix("https://").removeprefix("http://").rstrip("/")
        if dom:
            filtered["NGROK_DOMAIN"] = dom
            filtered["PUBLIC_DASHBOARD_URL"] = f"https://{dom}"
    elif filtered.get("PUBLIC_DASHBOARD_URL"):
        filtered["PUBLIC_DASHBOARD_URL"] = _normalize_public_url(filtered["PUBLIC_DASHBOARD_URL"])

    saved_keys = await asyncio.to_thread(upsert_env_file, filtered)
    return _json_ok({"ok": True, "saved_keys": saved_keys, "status": get_tunnel_status()})


async def api_zalo_discover(request: Request) -> JSONResponse:
    bot_token: str | None = None
    try:
        raw_body = await request.body()
        if raw_body:
            payload = json.loads(raw_body)
            if isinstance(payload, dict) and payload.get("bot_token"):
                bot_token = str(payload["bot_token"]).strip() or None
    except Exception:
        pass
    if not bot_token:
        qp = (request.query_params.get("bot_token") or "").strip()
        if qp:
            bot_token = qp
    res = await asyncio.to_thread(discover_zalo_chat_id, bot_token)
    return _json_ok(res)


async def index_page(request: Request) -> HTMLResponse:
    return HTMLResponse(
        _DASHBOARD_HTML,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


_DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<meta name="theme-color" content="#0b111e">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>VN100 Bottom &amp; Uptrend Radar (2020-2026)</title>
<style>
  :root {
    --bg: #0b111e; --card: #121b2d; --card2: #18233a; --border: #253454;
    --text: #e6edf7; --muted: #8ea0c0; --green: #10b981; --red: #ef4444;
    --amber: #f59e0b; --blue: #3b82f6; --cyan: #06b6d4;
    --header-offset: 46px;
  }
  * { box-sizing: border-box; }
  html, body { max-width: 100%; overflow-x: clip; }
  body {
    margin: 0; font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    background: var(--bg); color: var(--text); font-size: 13.5px;
    -webkit-tap-highlight-color: transparent;
  }
  header {
    position: sticky; top: 0; z-index: 60;
    background: rgba(15, 23, 42, 0.96); backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
    min-height: 44px; padding: 6px 14px;
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
  }
  .brand { font-size: 15px; font-weight: 700; color: #fff; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
  .badge-live { background: rgba(16,185,129,0.16); color: var(--green); border: 1px solid var(--green); font-size: 10.5px; padding: 2px 7px; border-radius: 999px; white-space: nowrap; display: inline-flex; align-items: center; gap: 4px; font-weight: 700; }
  .badge-live.reconnecting { background: rgba(245,158,11,0.16); color: #fbbf24; border-color: #f59e0b; }
  .badge-live.polling { background: rgba(59,130,246,0.16); color: #60a5fa; border-color: #3b82f6; }
  .badge-session { background: rgba(142,160,192,0.14); color: #cbd5e1; border: 1px solid var(--border); font-size: 10.5px; padding: 2px 7px; border-radius: 999px; white-space: nowrap; font-weight: 600; }
  .badge-session.trading { background: rgba(16,185,129,0.12); color: #6ee7b7; border-color: rgba(16,185,129,0.45); }
  .badge-session.lunch { background: rgba(245,158,11,0.12); color: #fcd34d; border-color: rgba(245,158,11,0.45); }
  .dot-pulse { width: 6px; height: 6px; border-radius: 50%; background: currentColor; display: inline-block; animation: pulse 1.6s infinite; }
  @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .45; transform: scale(.8); } }
  .header-right { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .nav { display: flex; gap: 4px; flex-wrap: wrap; }
  .nav button, .btn-sec {
    background: var(--card2); color: var(--muted); border: 1px solid var(--border);
    padding: 5px 10px; border-radius: 7px; cursor: pointer; font-weight: 600; transition: .15s; font-size: 12px;
  }
  .nav button.active, .nav button:hover, .btn-sec.active { background: var(--blue); color: #fff; border-color: var(--blue); }
  .btn-primary {
    background: var(--green); color: #052e16; border: none; padding: 6px 11px;
    border-radius: 7px; font-weight: 700; cursor: pointer; font-size: 12px; white-space: nowrap;
  }
  .btn-primary:hover { filter: brightness(1.08); }
  .btn-amber {
    background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid #f59e0b;
    padding: 6px 10px; border-radius: 7px; font-weight: 700; cursor: pointer; font-size: 12px;
  }
  .btn-mini {
    background: var(--card2); color: #cbd5e1; border: 1px solid var(--border);
    padding: 3px 7px; border-radius: 6px; cursor: pointer; font-size: 11px; font-weight: 600; white-space: nowrap;
  }
  .btn-mini:hover { border-color: var(--blue); color: #fff; }
  .btn-mini.copied { background: rgba(16,185,129,0.2); border-color: var(--green); color: #34d399; }
  .container { max-width: 1460px; margin: 0 auto; padding: 8px 14px; }
  .macro-bar { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 8px; margin-bottom: 10px; }
  .kpi { background: var(--card); border: 1px solid var(--border); border-radius: 9px; padding: 8px 10px; min-width: 0; }
  .kpi .lbl { font-size: 10.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .3px; }
  .kpi .val { font-size: 14px; font-weight: 700; margin-top: 2px; word-break: break-word; }

  /* Compact Single-Strip Macro + Real-Time Alert Bar (~38px) */
  .compact-strip {
    display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; justify-content: space-between;
    background: linear-gradient(90deg, rgba(16,185,129,0.07), rgba(59,130,246,0.07));
    border: 1px solid var(--border); border-radius: 9px; padding: 5px 10px; margin-bottom: 8px; min-height: 36px;
  }
  .strip-left { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; }
  .strip-metric { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
  .strip-metric .lbl { color: var(--muted); font-size: 11px; }
  .strip-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .strip-right select {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    padding: 4px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 600;
  }
  .macro-popover {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px;
    background: var(--card); border: 1px solid var(--border); border-radius: 9px; padding: 8px; margin-bottom: 8px;
  }

  .controls {
    display: flex; gap: 7px; flex-wrap: wrap; align-items: center; margin-bottom: 8px;
    background: var(--card); padding: 7px 10px; border-radius: 9px; border: 1px solid var(--border);
  }
  .controls input, .controls select {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    padding: 6px 9px; border-radius: 7px; font-size: 12.5px; max-width: 100%;
  }
  .controls input { flex: 1 1 170px; min-width: 0; }
  .controls select { flex: 1 1 170px; min-width: 0; }

  /* Table: Zero horizontal scroll on PC >= 1024px & sticky column header */
  .table-wrap { overflow-x: auto; background: var(--card); border: 1px solid var(--border); border-radius: 9px; }
  #radar-table-wrap { overflow: visible; background: var(--card); border: 1px solid var(--border); border-radius: 9px; }
  #radar-table-wrap table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: 12.5px; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: right; white-space: nowrap; }
  #radar-table-wrap th, #radar-table-wrap td { padding: 6px 7px; overflow: hidden; text-overflow: ellipsis; line-height: 1.25; }
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2), th:last-child, td:last-child { text-align: left; }
  #radar-table-wrap th:last-child, #radar-table-wrap td:last-child { text-align: right; }
  th { background: var(--card2); color: var(--muted); font-weight: 600; cursor: pointer; }
  #radar-table-wrap thead th {
    position: sticky; top: var(--header-offset, 46px); z-index: 40;
    background: var(--card2); box-shadow: 0 1px 0 var(--border);
  }
  tr:hover { background: rgba(59,130,246,0.09); cursor: pointer; }

  /* 6-Tier Signal Badges + Legacy Compatibility */
  .sig { padding: 2px 7px; border-radius: 6px; font-size: 11px; font-weight: 700; display: inline-block; white-space: nowrap; }
  .sig-UPTREND_STRONG, .sig-STRONG_UPTREND_BUY { background: rgba(16,185,129,.22); color: #34d399; border: 1px solid #10b981; }
  .sig-UPTREND_MEDIUM, .sig-EARLY_UPTREND { background: rgba(6,182,212,.18); color: #22d3ee; border: 1px solid #06b6d4; }
  .sig-UPTREND_WEAK { background: rgba(45,212,191,.10); color: #99f6e4; border: 1px solid rgba(45,212,191,.42); }
  .sig-BOTTOM_STRONG, .sig-STRONG_BOTTOM_ZONE { background: rgba(245,158,11,.22); color: #fbbf24; border: 1px solid #f59e0b; }
  .sig-BOTTOM_MEDIUM { background: rgba(59,130,246,.20); color: #60a5fa; border: 1px solid #3b82f6; }
  .sig-BOTTOM_WEAK, .sig-WATCH_BOTTOM_ZONE { background: rgba(129,140,248,.14); color: #a5b4fc; border: 1px solid rgba(129,140,248,.42); }
  .sig-TAKE_PROFIT_STRONG { background: rgba(239,68,68,.22); color: #f87171; border: 1px solid #ef4444; }
  .sig-TAKE_PROFIT_MEDIUM { background: rgba(249,115,22,.18); color: #fb923c; border: 1px solid #f97316; }
  .sig-NEUTRAL { background: rgba(142,160,192,.12); color: var(--muted); }
  .sig-TEST_ALERT { background: rgba(168,85,247,.2); color: #c084fc; border: 1px solid #a855f7; }
  .pos { color: var(--green); font-weight: 600; } .neg { color: var(--red); font-weight: 600; }
  .sub-line { font-size: 10.5px; color: var(--muted); display: block; margin-top: 1px; overflow: hidden; text-overflow: ellipsis; }
  .warn-ico { color: #f87171; font-size: 12px; margin-left: 3px; }
  .badge-warn { display: inline-block; font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 6px; background: rgba(239,68,68,0.16); color: #fca5a5; border: 1px solid rgba(239,68,68,0.5); margin-top: 3px; white-space: normal; }
  .ml-chip { font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 999px; background: rgba(59,130,246,0.16); color: #93c5fd; border: 1px solid rgba(59,130,246,0.35); display: inline-block; }
  .section-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 440px), 1fr)); gap: 14px; margin-bottom: 14px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; margin-bottom: 14px; min-width: 0; }
  .card h3 { margin: 0 0 10px 0; font-size: 15px; color: #fff; }
  .hidden { display: none !important; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,.74); display: flex; align-items: center; justify-content: center; z-index: 1000; padding: 12px; }
  .modal { background: var(--card); border: 1px solid var(--border); border-radius: 12px; max-width: 1020px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 16px; }
  .modal-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
  .close-btn { background: var(--card2); color: #fff; border: 1px solid var(--border); border-radius: 7px; padding: 6px 12px; cursor: pointer; }
  .pill-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; margin: 10px 0; }
  .pill { background: var(--card2); padding: 10px 12px; border-radius: 8px; border: 1px solid var(--border); min-width: 0; }
  .reasons-cell { max-width: 260px; white-space: normal; font-size: 12px; color: var(--muted); }

  /* 4-Pillar Mini Bars */
  .pillars-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin-bottom: 8px; }
  .pil-item { background: rgba(11,17,30,0.55); border: 1px solid var(--border); border-radius: 6px; padding: 4px 6px; }
  .pil-lbl { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); margin-bottom: 2px; }
  .pil-track { height: 5px; background: var(--bg); border-radius: 999px; overflow: hidden; }
  .pil-fill { height: 100%; background: linear-gradient(90deg, #3b82f6, #10b981); }
  .pil-fill-bot { height: 100%; background: linear-gradient(90deg, #6366f1, #f59e0b); }

  /* Mobile Signal Card View */
  .cards-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 360px), 1fr)); gap: 10px; }
  .sig-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 12px; cursor: pointer; transition: border-color .15s; min-width: 0;
  }
  .sig-card:hover { border-color: var(--blue); }
  .sig-card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 8px; }
  .sig-sym-wrap { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
  .sig-sym { font-size: 17px; font-weight: 800; color: #fff; }
  .star-btn {
    background: none; border: none; color: #526384; font-size: 18px; line-height: 1;
    cursor: pointer; padding: 2px 4px;
  }
  .star-btn.starred { color: #fbbf24; }
  .sig-sector { font-size: 11px; color: var(--muted); display: block; }
  .sig-price-row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
  .sig-price { font-size: 17px; font-weight: 700; }
  .sig-meta { font-size: 11px; color: var(--muted); display: flex; gap: 8px; flex-wrap: wrap; }
  .score-bars { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px; }
  .sbar-lbl { display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); margin-bottom: 3px; }
  .sbar-track { height: 7px; border-radius: 999px; background: var(--bg); overflow: hidden; border: 1px solid var(--border); }
  .sbar-fill-bot { height: 100%; background: linear-gradient(90deg, #3b82f6, #f59e0b); }
  .sbar-fill-up { height: 100%; background: linear-gradient(90deg, #06b6d4, #10b981); }
  .plan-strip {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px;
    background: var(--card2); border: 1px solid var(--border); border-radius: 8px;
    padding: 7px 8px; margin-bottom: 8px; text-align: center;
  }
  .plan-item .pl-k { font-size: 10px; color: var(--muted); text-transform: uppercase; }
  .plan-item .pl-v { font-size: 12px; font-weight: 700; margin-top: 2px; word-break: break-word; }
  .sig-reasons { font-size: 12px; color: var(--muted); line-height: 1.35; word-break: break-word; }
  .sig-card-foot { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 8px; }

  /* Channels & Alerts */
  .channels-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr)); gap: 10px; margin-bottom: 12px; }
  .ch-card { background: var(--card2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
  .ch-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 5px; }
  .pill-ok { background: rgba(16,185,129,.2); color: #34d399; border: 1px solid #10b981; font-size: 11px; padding: 2px 7px; border-radius: 999px; font-weight: 700; }
  .pill-off { background: rgba(142,160,192,.14); color: var(--muted); border: 1px solid var(--border); font-size: 11px; padding: 2px 7px; border-radius: 999px; font-weight: 600; }
  .status-box { background: var(--card2); border: 1px solid var(--border); border-radius: 9px; padding: 10px 12px; margin-bottom: 12px; font-size: 13px; }
  .guide-steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 10px; margin: 10px 0 12px 0; }
  .guide-step { background: var(--card2); border: 1px solid var(--border); border-radius: 9px; padding: 10px 12px; font-size: 12.5px; line-height: 1.45; }
  .guide-step b { color: #fff; display: block; margin-bottom: 4px; }
  .note-box { background: rgba(59,130,246,0.08); border: 1px solid rgba(59,130,246,0.35); border-radius: 9px; padding: 10px 12px; font-size: 12px; color: #cbd5e1; line-height: 1.5; margin-bottom: 12px; }
  .sub-tabs { display: none; gap: 8px; margin-bottom: 12px; }
  .sub-tabs button { flex: 1; background: var(--card2); color: var(--muted); border: 1px solid var(--border); padding: 8px; border-radius: 8px; font-weight: 700; cursor: pointer; }
  .sub-tabs button.active { background: var(--blue); color: #fff; border-color: var(--blue); }
  .env-pre { background: #090e1a; border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-family: ui-monospace, monospace; font-size: 12px; color: #cbd5e1; overflow-x: auto; margin: 8px 0 0 0; }

  /* Floating Real-Time Toast Stack */
  .toast-stack {
    position: fixed; top: 14px; right: 14px; z-index: 1300;
    display: flex; flex-direction: column; gap: 8px; max-width: min(390px, calc(100vw - 24px));
  }
  .toast-card {
    background: #0d1f26; border: 1px solid var(--green); color: #ecfdf5;
    padding: 11px 13px; border-radius: 11px; box-shadow: 0 12px 28px rgba(0,0,0,.55);
    font-size: 13px; animation: slideIn .2s ease-out;
  }
  .toast-card.bottom { background: #211a0b; border-color: var(--amber); color: #fef3c7; }
  .toast-card.test { background: #1c132b; border-color: #a855f7; color: #f3e8ff; }
  .toast-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 4px; }
  .toast-actions { display: flex; gap: 6px; margin-top: 7px; }
  @keyframes slideIn { from { opacity: 0; transform: translateY(-8px); } to { opacity: 1; transform: translateY(0); } }

  /* Sticky Bottom Mobile Navigation */
  .mobile-bottom-nav {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 900;
    background: rgba(15, 23, 42, 0.96); backdrop-filter: blur(10px);
    border-top: 1px solid var(--border);
    padding: 6px 6px calc(6px + env(safe-area-inset-bottom));
    justify-content: space-around; align-items: stretch; gap: 4px;
  }
  .mobile-bottom-nav button {
    flex: 1; background: transparent; border: none; color: var(--muted);
    padding: 6px 4px; border-radius: 8px; font-size: 11px; font-weight: 700;
    display: flex; flex-direction: column; align-items: center; gap: 2px; cursor: pointer;
  }
  .mobile-bottom-nav button.active { color: #fff; background: rgba(59, 130, 246, 0.22); }
  .mobile-bottom-nav .mb-ico { font-size: 15px; line-height: 1; }

  @media (max-width: 1023px) {
    #radar-table-wrap { overflow-x: auto; }
    #radar-table-wrap table { table-layout: auto; }
  }
  @media (max-width: 860px) {
    body { padding-bottom: calc(70px + env(safe-area-inset-bottom)); }
    header { padding: 7px 10px; }
    .brand { font-size: 14px; }
    .nav { display: none; }
    .mobile-bottom-nav { display: flex; }
    .sub-tabs { display: flex; }
    .container { padding: 8px 10px; }
    .macro-bar { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
    .kpi .val { font-size: 13.5px; }
    .section-grid { grid-template-columns: 1fr; }
    .plan-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); text-align: left; padding: 7px 9px; }
    .pillars-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .toast-stack { left: 10px; right: 10px; max-width: none; }
  }
</style>
</head>
<body>
<header id="app-header">
  <div class="brand">
    <span>VN100 Bottom &amp; Uptrend Radar</span>
    <span class="badge-live reconnecting" id="stream-status-badge"><span class="dot-pulse"></span> ĐANG KẾT NỐI...</span>
    <span class="badge-session" id="hose-session-badge">Phiên HOSE</span>
    <span class="badge-session" id="scan-time-badge">2020–2026</span>
  </div>
  <div class="header-right">
    <div class="nav">
      <button class="active" data-tab="radar" onclick="switchTab('radar', this)">Radar</button>
      <button data-tab="indep" onclick="switchTab('indep', this)">Backtest Độc lập</button>
      <button data-tab="bottoms" onclick="switchTab('bottoms', this)">Lịch Sử Đáy</button>
      <button data-tab="uptrends" onclick="switchTab('uptrends', this)">Uptrend &amp; OOS</button>
      <button data-tab="alerts" onclick="switchTab('alerts', this)">Kênh &amp; URL</button>
    </div>
    <button class="btn-primary" onclick="loadScan(true)">Quét live</button>
  </div>
</header>

<div id="toast-container" class="toast-stack"></div>

<div class="container">
  <!-- COMBINED COMPACT MACRO + REAL-TIME ALERT STRIP (~38px) -->
  <div class="compact-strip" id="compact-strip">
    <div class="strip-left" id="compact-macro-line">
      <span class="strip-metric"><span class="lbl">VN-Index:</span> <b>—</b></span>
    </div>
    <div class="strip-right">
      <button class="btn-mini" type="button" onclick="toggleNewsPopover()" id="news-pop-btn">Tin ▾</button>
      <button class="btn-mini" type="button" onclick="toggleMacroPopover()" id="macro-pop-btn">Vĩ mô ▾</button>
      <button class="btn-mini" id="sound-toggle-btn" onclick="toggleSoundAlert()" title="Bật/Tắt âm báo">🔊</button>
      <button class="btn-mini" id="push-perm-btn" onclick="requestPushPermission()" title="Bật thông báo Web/PWA">🔔</button>
      <select id="alert-scope-filter" onchange="saveAlertScope(this.value)" title="Phạm vi nhận cảnh báo nổi">
        <option value="STRONG_ALL">Cảnh báo: Bậc Mạnh</option>
        <option value="WATCHLIST_ONLY">Cảnh báo: Watchlist ★</option>
      </select>
    </div>
  </div>
  <div id="macro-popover" class="macro-popover hidden"></div>
  <div id="news-popover" class="macro-popover hidden" style="grid-template-columns: 1fr;"></div>

  <!-- TAB 1: RADAR REAL-TIME -->
  <div id="tab-radar">
    <div class="controls">
      <input type="text" id="search-sym" placeholder="Tìm mã / ngành (VD: FPT, Ngân hàng)..." oninput="renderRadarTable()">
      <select id="filter-sig" onchange="renderRadarTable()">
        <option value="ACTIONABLE_ALL">Tất cả Tín hiệu (Mạnh + TB + Yếu)</option>
        <option value="TIER_STRONG">🔥 Chỉ bậc MẠNH</option>
        <option value="TIER_STRONG_MED">⚡ Mạnh &amp; Trung bình</option>
        <option value="FAMILY_UPTREND">📈 Nhóm UPTREND (3 bậc)</option>
        <option value="FAMILY_BOTTOM">💎 Nhóm ĐÁY (3 bậc)</option>
        <option value="FAMILY_TAKE_PROFIT">🔴 Nhóm CHỐT LỜI / PHÂN PHỐI</option>
        <option value="UPTREND_STRONG">Uptrend Mạnh (UPTREND_STRONG)</option>
        <option value="UPTREND_MEDIUM">Uptrend Trung bình (UPTREND_MEDIUM)</option>
        <option value="UPTREND_WEAK">Uptrend Yếu (UPTREND_WEAK)</option>
        <option value="BOTTOM_STRONG">Đáy Mạnh (BOTTOM_STRONG)</option>
        <option value="BOTTOM_MEDIUM">Đáy Trung bình (BOTTOM_MEDIUM)</option>
        <option value="BOTTOM_WEAK">Đáy Yếu (BOTTOM_WEAK)</option>
        <option value="TAKE_PROFIT_STRONG">Chốt lời Mạnh (TAKE_PROFIT_STRONG)</option>
        <option value="TAKE_PROFIT_MEDIUM">Chốt lời TB (TAKE_PROFIT_MEDIUM)</option>
        <option value="WATCHLIST">★ Watchlist đã lưu</option>
      </select>
      <select id="sort-col" onchange="renderRadarTable()">
        <option value="tier_priority">Sắp xếp: Bậc Tín hiệu ↓</option>
        <option value="uptrend_score">Sắp xếp: Điểm Uptrend ↓</option>
        <option value="bottom_score">Sắp xếp: Điểm Đáy ↓</option>
        <option value="ml_uptrend_prob">Sắp xếp: Xác suất ML Uptrend ↓</option>
        <option value="ml_bottom_prob">Sắp xếp: Xác suất ML Đáy ↓</option>
        <option value="pct_change">Sắp xếp: % Thay đổi phiên ↓</option>
        <option value="vol_ratio_20d">Sắp xếp: KL / MA20 ↓</option>
        <option value="foreign_net_val_5d">Sắp xếp: NN Ròng 5D ↓</option>
      </select>
      <button class="btn-sec" id="view-mode-btn" onclick="toggleViewMode()">Thẻ / Bảng</button>
      <span id="radar-count" style="color:var(--muted); margin-left:auto; font-size:11.5px;"></span>
    </div>

    <div id="radar-cards" class="cards-grid hidden"></div>

    <div id="radar-table-wrap">
      <table>
        <colgroup>
          <col style="width:15%">
          <col style="width:14%">
          <col style="width:11%">
          <col style="width:12%">
          <col style="width:12%">
          <col style="width:14%">
          <col style="width:10%">
          <col style="width:12%">
        </colgroup>
        <thead>
          <tr>
            <th>Mã</th><th>Tín hiệu</th><th>Giá (%)</th><th>Điểm (Đáy | Up)</th>
            <th>KL | NN 5D</th><th>Vùng Mua</th><th>Cắt Lỗ</th><th>Mục Tiêu (R:R)</th>
          </tr>
        </thead>
        <tbody id="radar-tbody"></tbody>
      </table>
    </div>
  </div>

  <!-- TAB 2: BACKTEST DOC LAP -->
  <div id="tab-indep" class="hidden">
    <div class="macro-bar" id="indep-kpis"></div>
    <div class="card">
      <h3>Đánh Giá 3 Bậc Tín Hiệu (Mạnh / Trung bình / Yếu) — IS vs OOS</h3>
      <div class="table-wrap"><table id="indep-tier-tbl"></table></div>
    </div>
    <div class="card" id="indep-baseline-card">
      <h3>So Sánh Trước &amp; Sau Khi Tinh Chỉnh (Before vs After Tuning)</h3>
      <div id="indep-baseline-note" style="color:var(--muted); font-size:13px;"></div>
      <div class="table-wrap"><table id="indep-baseline-tbl"></table></div>
    </div>
    <div class="card">
      <h3>Đường Cong Vốn Danh Mục 500M VND — V10 (5 Core + 1 Super-Wave, HOSE T+2.5, Phí 0.55%)</h3>
      <svg id="indep-equity-svg" viewBox="0 0 900 260" style="width:100%; background:#090e1a; border:1px solid var(--border); border-radius:8px;"></svg>
    </div>
    <div class="section-grid">
      <div class="card">
        <h3>Kiểm Định Độ Lệch Khớp Lệnh (Same-Close vs T+1 Open)</h3>
        <div class="table-wrap"><table id="indep-bias-tbl"></table></div>
      </div>
      <div class="card">
        <h3>Kiểm Định Đa Chế Độ Thị Trường (2022 / 2023 / 2024 / 2025–2026 OOS)</h3>
        <div class="table-wrap"><table id="indep-regime-tbl"></table></div>
      </div>
    </div>
    <div class="card">
      <h3>Thống Kê Theo Từng Loại Tín Hiệu (Next-Open Thực Tế)</h3>
      <div class="table-wrap"><table id="indep-signal-tbl"></table></div>
    </div>
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
        <h3 style="margin:0;">Nhật Ký Lệnh Đã Kiểm Toán (Top 200)</h3>
        <select id="indep-trade-filter" onchange="renderIndepTrades()" style="background:var(--bg);color:var(--text);border:1px solid var(--border);padding:6px 10px;border-radius:7px;">
          <option value="ALL">Tất cả nguồn lệnh</option>
          <option value="PORTFOLIO">Chỉ lệnh Danh mục 500M (PORTFOLIO)</option>
          <option value="SIGNAL_AUDIT">Chỉ lệnh Signal Audit</option>
        </select>
      </div>
      <div class="table-wrap"><table id="indep-trades-tbl"></table></div>
    </div>
  </div>

  <!-- TAB 3: BOTTOMS -->
  <div id="tab-bottoms" class="hidden">
    <div class="sub-tabs">
      <button class="active" onclick="switchTab('bottoms')">Chu kỳ Đáy (2020–2026)</button>
      <button onclick="switchTab('uptrends')">Chu kỳ Uptrend &amp; OOS</button>
    </div>
    <div class="macro-bar" id="bottom-kpis"></div>
    <div class="section-grid">
      <div class="card"><h3>Vùng Định Giá &amp; RSI Đáy Theo Nhóm Ngành</h3><div class="table-wrap"><table id="bot-sec-tbl"></table></div></div>
      <div class="card"><h3>Các Nhịp Đáy Lớn &amp; Bối Cảnh Vĩ Mô (2020–2026)</h3><div class="table-wrap"><table id="bot-wave-tbl"></table></div></div>
    </div>
    <div class="card"><h3>Top Chỉ Số Phân Biệt Điểm Đáy (ROC-AUC)</h3><div class="table-wrap"><table id="bot-feat-tbl"></table></div></div>
  </div>

  <!-- TAB 4: UPTRENDS & BACKTEST -->
  <div id="tab-uptrends" class="hidden">
    <div class="sub-tabs">
      <button onclick="switchTab('bottoms')">Chu kỳ Đáy (2020–2026)</button>
      <button class="active" onclick="switchTab('uptrends')">Chu kỳ Uptrend &amp; OOS</button>
    </div>
    <div class="macro-bar" id="up-kpis"></div>
    <div class="card"><h3>Kết Quả Backtest Out-of-Sample (2025–2026, T+2.5 HOSE, phí 0.30%)</h3><div class="table-wrap"><table id="bt-tbl"></table></div></div>
    <div class="section-grid">
      <div class="card"><h3>Hiệu Suất Uptrend Theo Chế Độ Độ Rộng Thị Trường</h3><div class="table-wrap"><table id="up-reg-tbl"></table></div></div>
      <div class="card"><h3>Hiệu Suất Uptrend Theo Nhóm Ngành VN100</h3><div class="table-wrap"><table id="up-sec-tbl"></table></div></div>
    </div>
    <div class="card"><h3>Top Bộ Lọc Phân Biệt Uptrend Thật vs Bull Trap</h3><div class="table-wrap"><table id="up-feat-tbl"></table></div></div>
  </div>

  <!-- TAB 5: CHANNELS & ALERTS -->
  <div id="tab-alerts" class="hidden">
    <div class="card">
      <h3>🌐 URL Cố Định Dài Hạn (0đ / Chi Phí Rẻ) &amp; App Điện Thoại</h3>
      <div id="mobile-access-box" class="status-box" style="margin-bottom:10px;">
        <div><b>URL hiện tại:</b> <code id="current-origin-code"></code> &nbsp;|&nbsp; <b>Public URL:</b> <span id="public-url-display" style="color:var(--muted);">Đang kiểm tra...</span></div>
        <div id="tunnel-binaries-line" style="margin-top:6px; font-size:12px; color:var(--muted);"></div>
        <div style="margin-top:6px; color:var(--muted); font-size:12px;">
          Khởi chạy chế độ URL cố định bằng 1 lệnh: <code>python vn100_tool.py serve --permanent</code> (hoặc click đúp <code>start_permanent_radar.bat</code>).
        </div>
      </div>

      <div class="table-wrap" style="margin-bottom:12px;">
        <table>
          <thead><tr><th style="text-align:left;">Phương án URL Cố Định</th><th style="text-align:left;">Chi phí</th><th style="text-align:left;">Tên miền</th><th style="text-align:left;">Hoạt động</th><th style="text-align:left;">Lệnh / Ghi chú</th></tr></thead>
          <tbody>
            <tr><td><b>1. Render.com Free (Khuyên dùng)</b></td><td class="pos">0đ/tháng</td><td>Miễn phí (<code>*.onrender.com</code>)</td><td class="pos"><b>Cloud 24/7</b> (512MB RAM)</td><td>Đẩy GitHub → Blueprint <code>render.yaml</code> + ping UptimeRobot 5p trong giờ 09:00–15:00 (xem <code>docs/PERMANENT_URL_GUIDE.md</code>)</td></tr>
            <tr><td><b>2. Ngrok Static Domain</b></td><td class="pos">0đ vĩnh viễn</td><td>Miễn phí (<code>*.ngrok-free.app</code>)</td><td>Khi bật PC</td><td><code>serve --permanent --tunnel-mode ngrok-static</code></td></tr>
            <tr><td><b>3. Tailscale Funnel</b></td><td class="pos">0đ vĩnh viễn</td><td>Miễn phí (<code>*.ts.net</code>)</td><td>Khi bật PC</td><td><code>serve --permanent --tunnel-mode tailscale-funnel</code></td></tr>
            <tr><td><b>4. Cloudflare Named Tunnel</b></td><td class="pos">0đ hạ tầng</td><td>Tên miền riêng (VD <code>.id.vn</code>)</td><td>Khi bật PC</td><td><code>serve --permanent --tunnel-mode cloudflare-named</code></td></tr>
            <tr><td><b>5. Hugging Face Spaces (Docker)</b></td><td class="neg">HF PRO $9/tháng</td><td><code>*.hf.space</code></td><td>Cloud 24/7</td><td>Docker trên HF yêu cầu HF PRO (lỗi <code>402</code> ở gói Free; Static Space 0đ không quét live được)</td></tr>
          </tbody>
        </table>
      </div>

      <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:10px;">
        <button class="btn-sec" onclick="copyTextWithFeedback('python vn100_tool.py serve --permanent', this)">📋 Copy lệnh serve --permanent</button>
        <button class="btn-sec" onclick="toggleMobileQr()">📱 Hiện / Ẩn Mã QR Mở trên Điện thoại</button>
      </div>
      <div id="mobile-qr-wrap" class="hidden" style="margin-bottom:12px; display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
        <img id="mobile-qr-img" alt="QR Code VN100 Radar" style="width:150px; height:150px; border-radius:8px; border:1px solid var(--border); background:#fff; padding:4px;">
        <div style="font-size:12px; color:var(--muted); max-width:440px; line-height:1.5;">
          Quét mã QR bằng Camera điện thoại để mở Dashboard ngay.<br>
          Trên iOS Safari / Android Chrome, chọn <b>Add to Home Screen</b> để cài thành ứng dụng PWA và bật <b>🔔 Push Web/PWA</b>.
        </div>
      </div>

      <details style="margin-top:8px;" open>
        <summary style="cursor:pointer; font-weight:700; color:#fff; font-size:13px;">⚙️ Cấu hình URL Cố Định vào <code>.env</code> (Chỉ cho phép từ localhost 127.0.0.1)</summary>
        <div style="margin-top:8px;" class="controls">
          <input type="password" id="cfg-cf-token" placeholder="CLOUDFLARE_TUNNEL_TOKEN (tùy chọn)">
          <input type="text" id="cfg-public-url" placeholder="PUBLIC_DASHBOARD_URL (VD: https://radar.tenban.id.vn)">
          <input type="password" id="cfg-ngrok-token" placeholder="NGROK_AUTHTOKEN (0đ miễn phí)">
          <input type="text" id="cfg-ngrok-domain" placeholder="NGROK_DOMAIN (VD: vn100.ngrok-free.app)">
          <button class="btn-primary" type="button" onclick="saveTunnelConfig()">💾 Lưu cấu hình .env</button>
        </div>
        <div id="tunnel-config-result" class="status-box hidden"></div>
      </details>
    </div>

    <div class="card">
      <h3 style="margin-top:0;">Trạng Thái Kênh Đẩy Tín Hiệu Mobile (Telegram / Ntfy / Webhook / Zalo)</h3>
      <div class="channels-grid" id="channels-grid"></div>
      <div class="controls" style="margin-bottom:10px;">
        <button class="btn-primary" onclick="sendTestAlert()">Bắn Thử Tín Hiệu Mobile</button>
        <button class="btn-mini" onclick="copyEnvTemplate(this)">📋 Copy Mẫu .env</button>
        <button class="btn-mini" onclick="downloadEnvTemplate()">⬇ Tải file .env</button>
      </div>
      <div id="test-delivery-result" class="status-box hidden"></div>
      <pre class="env-pre" id="env-template-pre">CLOUDFLARE_TUNNEL_TOKEN=
PUBLIC_DASHBOARD_URL=
NGROK_AUTHTOKEN=
NGROK_DOMAIN=
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_CHAT_ID=your_telegram_chat_id
NTFY_TOPIC=vn100-radar-alerts
NTFY_SERVER=https://ntfy.sh
ALERT_WEBHOOK_URL=https://your-webhook.example.com/vn100</pre>

      <details style="margin-top:12px;">
        <summary style="cursor:pointer; color:var(--muted); font-size:12.5px; font-weight:600;">🤖 Cấu hình phụ: Tạo Bot Zalo &amp; Lấy Chat ID (Zalo Bot Platform — tạm gác lại, bấm để mở rộng)</summary>
        <div style="margin-top:10px;">
          <div class="guide-steps">
            <div class="guide-step"><b>Bước 1: Tạo Bot trên Zalo</b>Mở app Zalo trên điện thoại, tìm <b>Zalo Bot Manager</b> (hoặc vào <a href="https://bot.zaloplatforms.com" target="_blank" rel="noopener" style="color:#60a5fa;">bot.zaloplatforms.com</a>) → chọn <b>Tạo bot</b>, đặt tên bắt đầu bằng <code>Bot ...</code> (VD: <i>Bot VN100 Radar</i>).</div>
            <div class="guide-step"><b>Bước 2: Lấy Bot Token</b>Ngay khi tạo xong, Zalo Bot Manager sẽ gửi <b>Bot Token</b> (dạng <code>123456789:abc-xyz</code>) qua tin nhắn Zalo cho bạn.</div>
            <div class="guide-step"><b>Bước 3: Nhắn tin kích hoạt</b>Mở cuộc trò chuyện với Bot vừa tạo trên Zalo và gửi <b>1 tin nhắn bất kỳ</b> (VD: <code>hi</code>) để khởi tạo phiên chat.</div>
            <div class="guide-step"><b>Bước 4: Test Token &amp; Sinh .env</b>Dán <code>ZALO_BOT_TOKEN</code> vào ô dưới đây rồi bấm <b>Test Token &amp; Lấy Zalo Chat ID</b>.</div>
          </div>
          <div class="note-box">
            <b>Lưu ý thực tế (Zalo Bot Platform vs Zalo OA):</b>
            Zalo Bot Platform miễn phí, không cần GPKD hay OAuth2 Refresh Token như Zalo OA.
            Mỗi tin <code>sendMessage</code> tối đa 2.000 ký tự (tự chia ≤ 1.900 ký tự). <code>getUpdates</code> và <code>Webhook</code> loại trừ lẫn nhau.
          </div>
          <div class="controls" style="margin-bottom:10px;">
            <input type="password" id="zalo-token-input" placeholder="Dán ZALO_BOT_TOKEN để test trực tiếp (bỏ trống nếu đã đặt trong .env)..." oninput="syncEnvTemplatePreview()">
            <button class="btn-sec" type="button" onclick="toggleZaloTokenVisibility(this)">👁 Hiện</button>
            <button class="btn-amber" onclick="discoverZalo()">Test Token &amp; Lấy Zalo Chat ID</button>
          </div>
          <div id="zalo-discover-result" class="status-box hidden"></div>
        </div>
      </details>
    </div>

    <div id="alerts-cards" class="cards-grid hidden" style="margin-bottom:14px;"></div>

    <div class="table-wrap" id="alerts-table-wrap">
      <table>
        <thead><tr><th>Thời gian</th><th>Phiên</th><th>Mã</th><th>Loại tín hiệu</th><th>Giá</th><th>Đáy</th><th>Uptrend</th><th>Vùng Mua</th><th>Cắt Lỗ</th><th>Mục Tiêu</th><th>Lý do &amp; Copy</th></tr></thead>
        <tbody id="alerts-tbody"></tbody>
      </table>
    </div>
  </div>
</div>

<!-- STICKY BOTTOM MOBILE NAV -->
<nav class="mobile-bottom-nav" id="mobile-bottom-nav">
  <button class="active" data-tab="radar" onclick="switchTab('radar', this)"><span class="mb-ico">📡</span><span>Tín hiệu</span></button>
  <button data-tab="indep" onclick="switchTab('indep', this)"><span class="mb-ico">📊</span><span>Backtest Độc lập</span></button>
  <button data-tab="alerts" onclick="switchTab('alerts', this)"><span class="mb-ico">🔔</span><span>Kênh &amp; Cảnh báo</span></button>
  <button data-tab="cycles" onclick="switchTab('bottoms', this)"><span class="mb-ico">🧭</span><span>Chu kỳ</span></button>
</nav>

<!-- STOCK MODAL -->
<div class="modal-bg hidden" id="stock-modal" onclick="if(event.target===this) closeModal()">
  <div class="modal">
    <div class="modal-head">
      <h2 id="modal-title" style="margin:0; font-size:18px;">Chi tiết cổ phiếu</h2>
      <div style="display:flex; gap:8px; align-items:center;">
        <button class="btn-mini" id="modal-copy-btn" onclick="copyCurrentModalSignal(this)">📋 Copy Tín Hiệu</button>
        <button class="close-btn" onclick="closeModal()">Đóng</button>
      </div>
    </div>
    <div class="pill-grid" id="modal-scores"></div>
    <div class="pill-grid" id="modal-pillars"></div>
    <svg id="modal-chart" viewBox="0 0 900 280" style="width:100%; background:#090e1a; border:1px solid var(--border); border-radius:8px; margin:10px 0;"></svg>
    <div class="card" style="margin-top:10px;">
      <h3>Tin tức &amp; Sự kiện doanh nghiệp gần đây</h3>
      <ul id="modal-events" style="margin:6px 0 0 18px; color:var(--muted);"></ul>
    </div>
  </div>
</div>

<script>
let scanData = { macro: {}, stocks: [] };
let indepData = null;
let alertsData = [];
let viewModeOverride = null;
let seenStrongKeys = new Set();
let hasLoadedInitialScan = false;
let currentModalStock = null;

// SSE & Fallback Polling State
let evtSource = null;
let sseReconnectTimer = null;
let sseReconnectAttempt = 0;
let fallbackPollTimer = null;
let swRegistration = null;
let lastTickStr = '';
let lastSessionState = null;

const WATCHLIST_KEY = 'vn100_watchlist_v1';
const SOUND_KEY = 'vn100_sound_enabled_v1';
const SCOPE_KEY = 'vn100_alert_scope_v1';

const fmt = (v, d=1) => (v===null || v===undefined || Number.isNaN(Number(v))) ? '—' : Number(v).toLocaleString('en-US', {maximumFractionDigits:d, minimumFractionDigits:d});
const fmtInt = (v) => (v===null || v===undefined || Number.isNaN(Number(v))) ? '—' : Math.round(Number(v)).toLocaleString('en-US');
const fmtProb = (v) => (v===null || v===undefined || Number.isNaN(Number(v))) ? '—' : `${(Number(v)*100).toFixed(1)}%`;

function escHtml(str) {
  return String(str ?? '').replace(/[&<>"']/g, s => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]));
}

function getWatchlist() {
  try { return new Set(JSON.parse(localStorage.getItem(WATCHLIST_KEY) || '[]')); }
  catch (_) { return new Set(); }
}
function saveWatchlist(setObj) {
  try { localStorage.setItem(WATCHLIST_KEY, JSON.stringify([...setObj])); } catch (_) {}
}
function toggleWatch(sym) {
  const wl = getWatchlist();
  if (wl.has(sym)) wl.delete(sym); else wl.add(sym);
  saveWatchlist(wl);
  renderRadarTable();
}

function isSoundEnabled() {
  try {
    const val = localStorage.getItem(SOUND_KEY);
    return val === null ? true : val === '1';
  } catch (_) { return true; }
}
function updateSoundButton() {
  const btn = document.getElementById('sound-toggle-btn');
  if (!btn) return;
  const on = isSoundEnabled();
  btn.classList.toggle('active', on);
  btn.textContent = on ? '🔊 Âm' : '🔇 Tắt';
}
function toggleSoundAlert() {
  const next = !isSoundEnabled();
  try { localStorage.setItem(SOUND_KEY, next ? '1' : '0'); } catch (_) {}
  updateSoundButton();
  if (next) playAlertBeep('UPTREND_STRONG');
}

function getAlertScope() {
  try { return localStorage.getItem(SCOPE_KEY) || 'STRONG_ALL'; }
  catch (_) { return 'STRONG_ALL'; }
}
function saveAlertScope(val) {
  try { localStorage.setItem(SCOPE_KEY, val); } catch (_) {}
}

function updatePushButton() {
  const btn = document.getElementById('push-perm-btn');
  if (!btn) return;
  if (!('Notification' in window)) {
    btn.textContent = '🔕 Push';
    btn.disabled = true;
    return;
  }
  const p = Notification.permission;
  if (p === 'granted') {
    btn.classList.add('active');
    btn.textContent = '✔ Push';
  } else if (p === 'denied') {
    btn.classList.remove('active');
    btn.textContent = '✖ Push';
  } else {
    btn.classList.remove('active');
    btn.textContent = '🔔 Push';
  }
}

async function requestPushPermission() {
  if (!('Notification' in window)) return;
  try {
    const perm = await Notification.requestPermission();
    updatePushButton();
    if (perm === 'granted') {
      await showWebOrSwNotification('VN100 Radar đã sẵn sàng', 'Bạn sẽ nhận cảnh báo Đáy & Uptrend tức thì trên thiết bị này.', { symbol: '' });
    }
  } catch (_) {}
}

async function showWebOrSwNotification(title, body, data={}) {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  const opts = {
    body,
    icon: '/icon.svg',
    badge: '/icon.svg',
    tag: data.tag || `vn100-${data.symbol || 'alert'}`,
    renotify: true,
    data: { url: '/', symbol: data.symbol || '' },
  };
  try {
    if (swRegistration && swRegistration.showNotification) {
      await swRegistration.showNotification(title, opts);
      return;
    }
    if ('serviceWorker' in navigator) {
      const reg = await navigator.serviceWorker.getRegistration();
      if (reg && reg.showNotification) {
        swRegistration = reg;
        await reg.showNotification(title, opts);
        return;
      }
    }
  } catch (_) {}
  try { new Notification(title, opts); } catch (_) {}
}

function isCardMode() {
  if (viewModeOverride !== null) return viewModeOverride;
  return window.innerWidth < 860;
}
function toggleViewMode() {
  viewModeOverride = !isCardMode();
  renderRadarTable();
  renderAlertsView();
}
function updateViewModeButton() {
  const btn = document.getElementById('view-mode-btn');
  if (btn) btn.textContent = isCardMode() ? 'Đang xem: Thẻ Mobile (Đổi Bảng PC)' : 'Đang xem: Bảng PC (Đổi Thẻ Mobile)';
}

function switchTab(name, btn) {
  const mbKey = (name === 'bottoms' || name === 'uptrends') ? 'cycles' : name;
  document.querySelectorAll('.nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.mobile-bottom-nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === mbKey));
  ['radar', 'indep', 'bottoms', 'uptrends', 'alerts'].forEach(t => {
    const el = document.getElementById('tab-' + t);
    if (el) el.classList.toggle('hidden', t !== name);
  });
  if (name === 'indep') loadIndepBacktest();
  if (name === 'bottoms') loadBottoms();
  if (name === 'uptrends') loadUptrends();
  if (name === 'alerts') { loadChannels(); loadAlerts(); }
}

function playAlertBeep(signalType='') {
  if (!isSoundEnabled()) return;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const isBottom = String(signalType).includes('BOTTOM');
    const freqs = isBottom ? [660, 880] : [784, 1046];
    freqs.forEach((f, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const t0 = ctx.currentTime + idx * 0.13;
      osc.type = 'sine';
      osc.frequency.setValueAtTime(f, t0);
      gain.gain.setValueAtTime(0.08, t0);
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.22);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t0);
      osc.stop(t0 + 0.24);
    });
  } catch (_) {}
}

function buildCopyTextFromStock(r) {
  const px = r.close_raw ?? r.price ?? 0;
  const pct = r.pct_change != null ? ` (${r.pct_change >= 0 ? '+' : ''}${fmt(r.pct_change, 2)}%)` : '';
  const buyZone = (r.buy_zone_low != null && r.buy_zone_high != null)
    ? `${fmtInt(r.buy_zone_low)} - ${fmtInt(r.buy_zone_high)}`
    : (r.buy_zone || 'N/A');
  const isBot = String(r.action_signal || r.signal_type || '').includes('BOTTOM');
  const pKT = isBot ? r.bottom_tech : (r.uptrend_tech ?? r.bottom_tech);
  const pDT = isBot ? r.bottom_flow : (r.uptrend_flow ?? r.bottom_flow);
  const pCB = isBot ? r.bottom_fund : (r.uptrend_fund ?? r.bottom_fund);
  const pVM = isBot ? r.bottom_macro : (r.uptrend_macro ?? r.bottom_macro);
  const pilLine = (pKT != null)
    ? `4 Trụ cột (${isBot ? 'Đáy' : 'Uptrend'}): Kỹ thuật ${fmt(pKT,0)} | Dòng tiền ${fmt(pDT,0)} | Cơ bản ${fmt(pCB,0)} | Vĩ mô ${fmt(pVM,0)}\n`
    : '';
  const mlLine = (r.ml_bottom_prob != null || r.ml_uptrend_prob != null)
    ? ` | ML Đáy: ${fmtProb(r.ml_bottom_prob)} | ML Uptrend: ${fmtProb(r.ml_uptrend_prob)}`
    : '';
  return `[VN100 RADAR] ${r.symbol} — ${r.action_signal || r.signal_type || ''} (${r.trading_date || ''})\n` +
    `Giá: ${fmtInt(px)}${pct} | Điểm Đáy: ${fmt(r.bottom_score,1)} | Điểm Uptrend: ${fmt(r.uptrend_score,1)}${mlLine}\n` +
    pilLine +
    `Kế hoạch T+2.5: Vùng mua ${buyZone} | SL ${fmtInt(r.stop_loss)} | TP1 ${fmtInt(r.target_1)} | TP2 ${fmtInt(r.target_2)} | Trailing ${fmtInt(r.trail_trigger)} | R:R ${fmt(r.rr_ratio,2)}\n` +
    `Lý do: ${r.reasons || ''}`;
}

async function copyTextWithFeedback(text, btnEl=null) {
  let ok = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (_) {}
  if (!ok) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand('copy');
      document.body.removeChild(ta);
    } catch (_) {}
  }
  if (btnEl) {
    const old = btnEl.textContent;
    btnEl.classList.add('copied');
    btnEl.textContent = ok ? '✔ Đã copy' : '✖ Lỗi copy';
    setTimeout(() => {
      btnEl.classList.remove('copied');
      btnEl.textContent = old;
    }, 1800);
  }
}

function copyStockSignal(symbol, btnEl=null) {
  const row = (scanData.stocks || []).find(s => s.symbol === symbol) || (alertsData || []).find(a => a.symbol === symbol);
  if (!row) return;
  copyTextWithFeedback(buildCopyTextFromStock(row), btnEl);
}

function copyAlertSignal(idx, btnEl=null) {
  const a = alertsData[idx];
  if (!a) return;
  const enriched = (scanData.stocks || []).find(s => s.symbol === a.symbol);
  const merged = enriched ? { ...enriched, ...a } : a;
  copyTextWithFeedback(buildCopyTextFromStock(merged), btnEl);
}

function copyCurrentModalSignal(btnEl=null) {
  if (!currentModalStock) return;
  copyTextWithFeedback(buildCopyTextFromStock(currentModalStock), btnEl);
}

function copyEnvTemplate(btnEl=null) {
  const pre = document.getElementById('env-template-pre');
  if (pre) copyTextWithFeedback(pre.textContent, btnEl);
}

function showSignalToast(alertObj, isTest=false) {
  const container = document.getElementById('toast-container');
  if (!container) return;
  const sig = String(alertObj.signal_type || alertObj.action_signal || '');
  const isBottom = sig.includes('BOTTOM');
  const cls = isTest ? 'test' : (isBottom ? 'bottom' : '');
  const titleIcon = isTest ? '🧪 TEST' : (isBottom ? '🟡 VÙNG ĐÁY' : '🟢 MUA UPTREND');
  const px = alertObj.price ?? alertObj.close_raw;
  const buyZone = alertObj.buy_zone || (alertObj.buy_zone_low != null ? `${fmtInt(alertObj.buy_zone_low)}–${fmtInt(alertObj.buy_zone_high)}` : '—');
  const mlTxt = (alertObj.ml_uptrend_prob != null || alertObj.ml_bottom_prob != null)
    ? ` | ML: ${fmtProb(isBottom ? alertObj.ml_bottom_prob : alertObj.ml_uptrend_prob)}`
    : '';

  const card = document.createElement('div');
  card.className = `toast-card ${cls}`;
  card.innerHTML = `
    <div class="toast-head">
      <div><b>${titleIcon} • ${escHtml(alertObj.symbol)}</b> <span class="sig sig-${escHtml(sig)}">${escHtml(sig)}</span></div>
      <button class="btn-mini" onclick="this.closest('.toast-card').remove()">✕</button>
    </div>
    <div style="font-size:12px; line-height:1.45;">
      Giá <b>${fmtInt(px)}</b> | Đáy <b>${fmt(alertObj.bottom_score,1)}</b> | Uptrend <b>${fmt(alertObj.uptrend_score,1)}</b>${mlTxt}<br>
      Mua: ${escHtml(buyZone)} | SL: <b>${fmtInt(alertObj.stop_loss)}</b> | TP1: <b>${fmtInt(alertObj.target_1)}</b>
    </div>
    <div class="toast-actions">
      <button class="btn-mini" data-action="copy">📋 Copy</button>
      ${alertObj.symbol !== 'TEST_VN100' ? `<button class="btn-mini" data-action="open">📈 Xem chi tiết</button>` : ''}
    </div>
  `;
  const copyBtn = card.querySelector('[data-action="copy"]');
  if (copyBtn) copyBtn.onclick = () => copyTextWithFeedback(buildCopyTextFromStock(alertObj), copyBtn);
  const openBtn = card.querySelector('[data-action="open"]');
  if (openBtn) openBtn.onclick = () => openStock(alertObj.symbol);

  container.prepend(card);
  while (container.children.length > 4) {
    container.lastElementChild.remove();
  }
  setTimeout(() => { if (card.parentNode) card.remove(); }, 9500);
}

function shouldNotifySymbol(symbol, isTest=false) {
  if (isTest) return true;
  if (getAlertScope() === 'WATCHLIST_ONLY') {
    return getWatchlist().has(symbol);
  }
  return true;
}

function handleIncomingAlerts(alerts, isTest=false) {
  if (!alerts || !alerts.length) return;
  const stocksMap = new Map((scanData.stocks || []).map(s => [s.symbol, s]));
  const filtered = alerts.filter(a => shouldNotifySymbol(a.symbol, isTest));
  if (!filtered.length) return;

  filtered.slice(0, 3).forEach(a => {
    const extra = stocksMap.get(a.symbol);
    const enriched = extra ? { ...extra, ...a } : a;
    showSignalToast(enriched, isTest);
  });
  playAlertBeep(filtered[0].signal_type || '');
  const summary = filtered.slice(0, 4).map(a => `${a.symbol} (${a.signal_type || a.action_signal})`).join(', ');
  showWebOrSwNotification(
    isTest ? 'VN100 Radar: Cảnh báo thử nghiệm' : 'VN100 Radar: Tín hiệu mạnh mới!',
    summary,
    { symbol: filtered[0].symbol, tag: isTest ? 'vn100-test' : 'vn100-strong' }
  );

  // Merge into alertsData immediately for Alerts tab
  alertsData = [...filtered, ...alertsData].slice(0, 150);
  if (!document.getElementById('tab-alerts').classList.contains('hidden')) {
    renderAlertsView();
  }
}

function getSignalMeta(sigOrRow) {
  const raw = typeof sigOrRow === 'string'
    ? sigOrRow
    : String((sigOrRow && (sigOrRow.action_signal || sigOrRow.signal_type)) || '');
  const u = raw.toUpperCase();
  const map = {
    UPTREND_STRONG: { code: 'UPTREND_STRONG', family: 'UPTREND', tier: 'STRONG', priority: 6, label: 'Uptrend Mạnh', cls: 'sig-UPTREND_STRONG' },
    STRONG_UPTREND_BUY: { code: 'UPTREND_STRONG', family: 'UPTREND', tier: 'STRONG', priority: 6, label: 'Uptrend Mạnh', cls: 'sig-UPTREND_STRONG' },
    BOTTOM_STRONG: { code: 'BOTTOM_STRONG', family: 'BOTTOM', tier: 'STRONG', priority: 5, label: 'Đáy Mạnh', cls: 'sig-BOTTOM_STRONG' },
    STRONG_BOTTOM_ZONE: { code: 'BOTTOM_STRONG', family: 'BOTTOM', tier: 'STRONG', priority: 5, label: 'Đáy Mạnh', cls: 'sig-BOTTOM_STRONG' },
    UPTREND_MEDIUM: { code: 'UPTREND_MEDIUM', family: 'UPTREND', tier: 'MEDIUM', priority: 4, label: 'Uptrend TB', cls: 'sig-UPTREND_MEDIUM' },
    EARLY_UPTREND: { code: 'UPTREND_MEDIUM', family: 'UPTREND', tier: 'MEDIUM', priority: 4, label: 'Uptrend TB', cls: 'sig-UPTREND_MEDIUM' },
    BOTTOM_MEDIUM: { code: 'BOTTOM_MEDIUM', family: 'BOTTOM', tier: 'MEDIUM', priority: 3, label: 'Đáy TB', cls: 'sig-BOTTOM_MEDIUM' },
    UPTREND_WEAK: { code: 'UPTREND_WEAK', family: 'UPTREND', tier: 'WEAK', priority: 2, label: 'Uptrend Yếu', cls: 'sig-UPTREND_WEAK' },
    BOTTOM_WEAK: { code: 'BOTTOM_WEAK', family: 'BOTTOM', tier: 'WEAK', priority: 1, label: 'Đáy Yếu', cls: 'sig-BOTTOM_WEAK' },
    WATCH_BOTTOM_ZONE: { code: 'BOTTOM_WEAK', family: 'BOTTOM', tier: 'WEAK', priority: 1, label: 'Đáy Yếu', cls: 'sig-BOTTOM_WEAK' },
    TAKE_PROFIT_STRONG: { code: 'TAKE_PROFIT_STRONG', family: 'TAKE_PROFIT', tier: 'STRONG', priority: 5, label: 'Chốt lời Mạnh', cls: 'sig-TAKE_PROFIT_STRONG' },
    TAKE_PROFIT_MEDIUM: { code: 'TAKE_PROFIT_MEDIUM', family: 'TAKE_PROFIT', tier: 'MEDIUM', priority: 3, label: 'Chốt lời TB', cls: 'sig-TAKE_PROFIT_MEDIUM' },
    TEST_ALERT: { code: 'TEST_ALERT', family: 'TEST', tier: 'STRONG', priority: 0, label: 'TEST', cls: 'sig-TEST_ALERT' },
  };
  return map[u] || { code: 'NEUTRAL', family: 'NONE', tier: 'NONE', priority: 0, label: 'NEUTRAL', cls: 'sig-NEUTRAL' };
}

function isActionableSignal(r) {
  return getSignalMeta(r).tier !== 'NONE';
}

function notifyNewStrongSignals(stocks) {
  const strong = (stocks || []).filter(r => getSignalMeta(r).tier === 'STRONG');
  const currentKeys = new Set(strong.map(r => `${r.symbol}|${r.trading_date}|${r.action_signal}`));
  if (hasLoadedInitialScan) {
    const newlyArrived = strong.filter(r => !seenStrongKeys.has(`${r.symbol}|${r.trading_date}|${r.action_signal}`));
    if (newlyArrived.length > 0) {
      const mapped = newlyArrived.map(r => ({ ...r, signal_type: r.action_signal, price: r.close_raw }));
      handleIncomingAlerts(mapped, false);
    }
  }
  seenStrongKeys = currentKeys;
  hasLoadedInitialScan = true;
}

function updateStreamHeaderUI(mode, sessionObj=null) {
  if (sessionObj) {
    lastSessionState = sessionObj;
    if (sessionObj.tick_time) lastTickStr = sessionObj.tick_time;
  }
  const badge = document.getElementById('stream-status-badge');
  if (badge) {
    badge.classList.remove('reconnecting', 'polling');
    if (mode === 'live') {
      badge.innerHTML = '<span class="dot-pulse"></span> ● LIVE STREAM';
    } else if (mode === 'polling') {
      badge.classList.add('polling');
      badge.textContent = '● FALLBACK POLLING';
    } else {
      badge.classList.add('reconnecting');
      badge.textContent = '⟳ ĐANG KẾT NỐI LẠI...';
    }
  }
  const sessBadge = document.getElementById('hose-session-badge');
  if (sessBadge && lastSessionState) {
    sessBadge.classList.remove('trading', 'lunch');
    if (lastSessionState.is_trading) sessBadge.classList.add('trading');
    else if (lastSessionState.state === 'LUNCH_BREAK') sessBadge.classList.add('lunch');
    const tickPart = lastTickStr ? ` • Tick ${lastTickStr}` : '';
    sessBadge.textContent = `HOSE: ${lastSessionState.label || 'Ngoài giờ'}${tickPart}`;
  }
}

function startFallbackPolling() {
  if (fallbackPollTimer) return;
  updateStreamHeaderUI('polling');
  fallbackPollTimer = setInterval(() => loadScan(false), 30000);
}
function stopFallbackPolling() {
  if (fallbackPollTimer) {
    clearInterval(fallbackPollTimer);
    fallbackPollTimer = null;
  }
}

function connectSignalStream() {
  if (!('EventSource' in window)) {
    startFallbackPolling();
    loadScan(false);
    return;
  }
  if (evtSource) {
    evtSource.close();
    evtSource = null;
  }
  updateStreamHeaderUI('reconnecting');
  evtSource = new EventSource('/api/stream');

  evtSource.onopen = () => {
    sseReconnectAttempt = 0;
    stopFallbackPolling();
    updateStreamHeaderUI('live');
  };

  evtSource.addEventListener('snapshot', (ev) => {
    try {
      const d = JSON.parse(ev.data);
      if (d.scan) {
        scanData = d.scan;
        renderMacro();
        renderRadarTable();
        // Prime seenStrongKeys without alerting on initial snapshot
        const strong = (scanData.stocks || []).filter(r => getSignalMeta(r).tier === 'STRONG');
        seenStrongKeys = new Set(strong.map(r => `${r.symbol}|${r.trading_date}|${r.action_signal}`));
        hasLoadedInitialScan = true;
      }
      if (Array.isArray(d.alerts)) {
        alertsData = d.alerts;
        if (!document.getElementById('tab-alerts').classList.contains('hidden')) renderAlertsView();
      }
      updateStreamHeaderUI('live', d.session || null);
    } catch (_) {}
  });

  evtSource.addEventListener('scan_update', (ev) => {
    try {
      const d = JSON.parse(ev.data);
      scanData = { macro: d.macro || {}, stocks: d.stocks || [] };
      renderMacro();
      renderRadarTable();
      notifyNewStrongSignals(scanData.stocks);
      updateStreamHeaderUI('live', d.session || null);
    } catch (_) {}
  });

  evtSource.addEventListener('signal_alert', (ev) => {
    try {
      const d = JSON.parse(ev.data);
      handleIncomingAlerts(d.alerts || [], Boolean(d.is_test));
      updateStreamHeaderUI('live', { ...lastSessionState, tick_time: new Date().toTimeString().slice(0,8) });
    } catch (_) {}
  });

  evtSource.addEventListener('heartbeat', (ev) => {
    try {
      const d = JSON.parse(ev.data);
      updateStreamHeaderUI('live', d.session || null);
    } catch (_) {}
  });

  evtSource.onerror = () => {
    if (evtSource) {
      evtSource.close();
      evtSource = null;
    }
    startFallbackPolling();
    const delayMs = Math.min(30000, 1500 * Math.pow(1.6, sseReconnectAttempt));
    sseReconnectAttempt += 1;
    clearTimeout(sseReconnectTimer);
    sseReconnectTimer = setTimeout(connectSignalStream, delayMs);
  };
}

async function loadScan(refresh=false) {
  const url = refresh ? '/api/scan?refresh=1' : '/api/scan';
  const res = await fetch(url);
  if (!res.ok) return;
  scanData = await res.json();
  renderMacro();
  renderRadarTable();
  if (!evtSource || evtSource.readyState !== EventSource.OPEN) {
    notifyNewStrongSignals(scanData.stocks || []);
  }
}

function safeHttpUrl(u) {
  const s = String(u || '').trim();
  return /^https?:\/\//i.test(s) ? s : '';
}

function toggleNewsPopover() {
  const pop = document.getElementById('news-popover');
  const btn = document.getElementById('news-pop-btn');
  if (!pop) return;
  const hidden = pop.classList.toggle('hidden');
  if (btn) btn.textContent = hidden ? 'Tin ▾' : 'Tin ▴';
}

function toggleMacroPopover() {
  const pop = document.getElementById('macro-popover');
  const btn = document.getElementById('macro-pop-btn');
  if (!pop) return;
  const hidden = pop.classList.toggle('hidden');
  if (btn) btn.textContent = hidden ? 'Vĩ mô ▾' : 'Vĩ mô ▴';
}

function renderMacro() {
  const m = scanData.macro || {};
  document.getElementById('scan-time-badge').textContent = `${m.trading_date || ''} | ${m.scan_time || ''}`;
  const c = m.counts || {};
  const nStrong = (c.UPTREND_STRONG||0) + (c.BOTTOM_STRONG||0) + (c.STRONG_UPTREND_BUY||0) + (c.STRONG_BOTTOM_ZONE||0) + (c.TAKE_PROFIT_STRONG||0);
  const nMed = (c.UPTREND_MEDIUM||0) + (c.BOTTOM_MEDIUM||0) + (c.EARLY_UPTREND||0) + (c.TAKE_PROFIT_MEDIUM||0);
  const nWeak = (c.UPTREND_WEAK||0) + (c.BOTTOM_WEAK||0) + (c.WATCH_BOTTOM_ZONE||0);
  const vniCls = (m.vnindex_ret_1d || 0) >= 0 ? 'pos' : 'neg';
  const nnCls = (m.mkt_foreign_net_1d_bn || 0) >= 0 ? 'pos' : 'neg';

  const np = m.news_pulse || {};
  const moodLbl = np.mood_label || '';
  const moodCls = moodLbl === 'Tích cực' ? 'pos' : (moodLbl === 'Tiêu cực' ? 'neg' : '');
  const stripEl = document.getElementById('compact-macro-line');
  if (stripEl) {
    const items = [
      `<span class="strip-metric"><span class="lbl">VN-Index</span> <b class="${vniCls}">${fmt(m.vnindex_close,2)} (${(m.vnindex_ret_1d>=0?'+':'')}${fmt(m.vnindex_ret_1d,2)}%)</b></span>`,
      `<span class="strip-metric"><span class="lbl">&gt;MA20</span> <b>${fmt(m.mkt_pct_above_ma20,1)}%</b></span>`,
      `<span class="strip-metric"><span class="lbl">NN</span> <b class="${nnCls}">${(m.mkt_foreign_net_1d_bn>=0?'+':'')}${fmt(m.mkt_foreign_net_1d_bn,1)}t</b></span>`,
      `<span class="strip-metric"><span class="lbl">Tín hiệu:</span> <b class="pos">Mạnh ${nStrong}</b> · <b style="color:#22d3ee">TB ${nMed}</b> · <b style="color:#a5b4fc">Yếu ${nWeak}</b></span>`,
    ];
    if (moodLbl) {
      items.push(`<span class="strip-metric" title="${(np.sources_ok||[]).length} trang tin tài chính"><span class="lbl">Tin:</span> <b class="${moodCls}">${escHtml(moodLbl)} (${fmt(np.avg_score,1)})</b></span>`);
    }
    stripEl.innerHTML = items.join('');
  }

  const newsPop = document.getElementById('news-popover');
  if (newsPop) {
    const heads = np.top_headlines || [];
    if (!heads.length) {
      newsPop.innerHTML = '<div style="font-size:12px;color:var(--muted);">Chưa có dữ liệu RSS tin tức tài chính (bấm Quét live để tải từ 7 trang tin).</div>';
    } else {
      const hdr = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;">
        <span><b>Điểm tin thị trường (${(np.sources_ok||[]).length} nguồn)</b> · Tích cực: <b class="pos">${fmt(np.pct_positive,1)}%</b> · Tiêu cực: <b class="neg">${fmt(np.pct_negative,1)}%</b> · Stress/Hỗ trợ: <b>${np.macro_stress_cnt||0}/${np.macro_tailwind_cnt||0}</b></span>
        <span style="color:var(--muted);">${np.total_articles||0} bài 72h</span>
      </div>`;
      const list = heads.slice(0, 10).map(h => {
        const sCls = h.sentiment === 'Positive' ? 'pos' : (h.sentiment === 'Negative' ? 'neg' : '');
        const syms = (h.symbols||[]).length ? `<span class="ml-chip" style="margin-right:4px;">${escHtml(h.symbols.join(', '))}</span>` : '';
        const href = safeHttpUrl(h.url);
        const titleHtml = href ? `<a href="${escHtml(href)}" target="_blank" rel="noopener noreferrer" style="color:var(--text);text-decoration:none;">${escHtml(h.title)}</a>` : escHtml(h.title);
        return `<div style="font-size:12px;padding:4px 0;border-top:1px solid rgba(37,52,84,0.6);display:flex;gap:8px;justify-content:space-between;align-items:baseline;">
          <div style="min-width:0;overflow:hidden;text-overflow:ellipsis;">${syms}<b class="${sCls}">[${escHtml(h.source)}]</b> ${titleHtml}</div>
          <span style="color:var(--muted);white-space:nowrap;font-size:11px;">${escHtml((h.pub_date||'').slice(5))}</span>
        </div>`;
      }).join('');
      newsPop.innerHTML = hdr + list;
    }
  }

  const popEl = document.getElementById('macro-popover');
  if (popEl) {
    const cards = [
      ['VN-Index &amp; RSI14', `${fmt(m.vnindex_close,2)} | RSI ${fmt(m.vnindex_rsi_14,1)}`, vniCls],
      ['Độ rộng (&gt;MA20 / &gt;MA50)', `${fmt(m.mkt_pct_above_ma20,1)}% / ${fmt(m.mkt_pct_above_ma50,1)}%`, ''],
      ['USD/VND | DXY', `${fmtInt(m.usdvnd)} | ${fmt(m.dxy,2)}`, ''],
      ['US10Y | LS NHNN', `${fmt(m.us10y,2)}% | ${fmt(m.sbv_rate,2)}%`, ''],
      ['ERP (EY - SBV)', `${fmt(m.erp_pct,2)}%`, m.erp_pct>=2?'pos':''],
      ['Uptrend (M/TB/Y)', `${c.UPTREND_STRONG||c.STRONG_UPTREND_BUY||0} / ${c.UPTREND_MEDIUM||c.EARLY_UPTREND||0} / ${c.UPTREND_WEAK||0}`, 'pos'],
      ['Vùng Đáy (M/TB/Y)', `${c.BOTTOM_STRONG||c.STRONG_BOTTOM_ZONE||0} / ${c.BOTTOM_MEDIUM||0} / ${c.BOTTOM_WEAK||c.WATCH_BOTTOM_ZONE||0}`, ''],
      ['Chốt lời (M/TB)', `${c.TAKE_PROFIT_STRONG||0} / ${c.TAKE_PROFIT_MEDIUM||0}`, 'neg'],
    ];
    popEl.innerHTML = cards.map(([l,v,cls]) => `<div class="kpi"><div class="lbl">${l}</div><div class="val ${cls}">${v}</div></div>`).join('');
  }
}

function getPrimaryPillars(r) {
  const sig = String(r.action_signal || '');
  const useBot = sig.includes('BOTTOM') || (!sig.includes('UPTREND') && Number(r.bottom_score||0) > Number(r.uptrend_score||0));
  return {
    label: useBot ? '4 Trụ cột Đáy' : '4 Trụ cột Uptrend',
    isBot: useBot,
    kt: useBot ? r.bottom_tech : r.uptrend_tech,
    dt: useBot ? r.bottom_flow : r.uptrend_flow,
    cb: useBot ? r.bottom_fund : r.uptrend_fund,
    vm: useBot ? r.bottom_macro : r.uptrend_macro,
  };
}

function renderPillarBarsHtml(r) {
  const p = getPrimaryPillars(r);
  const fillCls = p.isBot ? 'pil-fill-bot' : 'pil-fill';
  const items = [
    ['Kỹ thuật', p.kt],
    ['Dòng tiền', p.dt],
    ['Cơ bản', p.cb],
    ['Vĩ mô', p.vm],
  ];
  return `
    <div style="font-size:10px; color:var(--muted); margin-bottom:4px; font-weight:600;">${p.label}</div>
    <div class="pillars-grid">
      ${items.map(([lbl, val]) => {
        const w = Math.max(0, Math.min(100, Number(val || 0)));
        return `<div class="pil-item">
          <div class="pil-lbl"><span>${lbl}</span><b>${fmt(val,0)}</b></div>
          <div class="pil-track"><div class="${fillCls}" style="width:${w}%"></div></div>
        </div>`;
      }).join('')}
    </div>
  `;
}

function fmtSignedPct(v, d=1) {
  if (v===null || v===undefined || Number.isNaN(Number(v))) return '—';
  const n = Number(v);
  const cls = n >= 0 ? 'pos' : 'neg';
  return `<span class="${cls}">${n>=0?'+':''}${fmt(n,d)}%</span>`;
}

function renderRadarTable() {
  updateViewModeButton();
  const q = document.getElementById('search-sym').value.trim().toLowerCase();
  const fs = document.getElementById('filter-sig').value;
  const sc = document.getElementById('sort-col').value;
  const wl = getWatchlist();
  const allStocks = scanData.stocks || [];
  const totalNeutral = allStocks.filter(r => !isActionableSignal(r)).length;

  // Hide NEUTRAL completely on Radar unless specifically in user's Watchlist filter
  let rows = allStocks.filter(r => fs === 'WATCHLIST' ? wl.has(r.symbol) : isActionableSignal(r));
  if (q) rows = rows.filter(r => (r.symbol||'').toLowerCase().includes(q) || (r.sector_vn||'').toLowerCase().includes(q));
  if (fs === 'TIER_STRONG') rows = rows.filter(r => getSignalMeta(r).tier === 'STRONG');
  else if (fs === 'TIER_STRONG_MED') rows = rows.filter(r => ['STRONG', 'MEDIUM'].includes(getSignalMeta(r).tier));
  else if (fs === 'FAMILY_UPTREND') rows = rows.filter(r => getSignalMeta(r).family === 'UPTREND');
  else if (fs === 'FAMILY_BOTTOM') rows = rows.filter(r => getSignalMeta(r).family === 'BOTTOM');
  else if (fs === 'FAMILY_TAKE_PROFIT') rows = rows.filter(r => getSignalMeta(r).family === 'TAKE_PROFIT');
  else if (!['ACTIONABLE_ALL', 'WATCHLIST'].includes(fs)) {
    rows = rows.filter(r => getSignalMeta(r).code === fs || r.action_signal === fs);
  }

  if (sc === 'tier_priority') {
    rows.sort((a, b) => {
      const pa = getSignalMeta(a).priority, pb = getSignalMeta(b).priority;
      if (pb !== pa) return pb - pa;
      return Math.max(Number(b.uptrend_score||0), Number(b.bottom_score||0)) - Math.max(Number(a.uptrend_score||0), Number(a.bottom_score||0));
    });
  } else {
    rows.sort((a,b) => (Number(b[sc] ?? -1e9) - Number(a[sc] ?? -1e9)));
  }

  document.getElementById('radar-count').textContent = `${rows.length} tín hiệu (ẩn ${totalNeutral} NEUTRAL)`;

  const cardMode = isCardMode();
  document.getElementById('radar-cards').classList.toggle('hidden', !cardMode);
  document.getElementById('radar-table-wrap').classList.toggle('hidden', cardMode);

  if (cardMode) {
    document.getElementById('radar-cards').innerHTML = rows.map(r => {
      const starred = wl.has(r.symbol);
      const meta = getSignalMeta(r);
      const chgCls = (r.pct_change || 0) >= 0 ? 'pos' : 'neg';
      const warnIco = r.fund_warning ? `<span class="warn-ico" title="${escHtml(r.fund_warning)}">⚠</span>` : '';
      return `
      <div class="sig-card" onclick="openStock('${r.symbol}')" style="padding:8px 10px;">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:4px;">
          <div style="display:flex; align-items:center; gap:5px; min-width:0;">
            <button class="star-btn ${starred ? 'starred' : ''}" style="font-size:15px;" onclick="event.stopPropagation(); toggleWatch('${r.symbol}')">${starred ? '★' : '☆'}</button>
            <b style="color:#fff; font-size:14.5px;">${r.symbol}</b>${warnIco}
            <span class="sig ${meta.cls}">${meta.label}</span>${(r.is_added_sw || r.is_superwave_up) ? '<span class="ml-chip" title="Siêu sóng Breakout 60D V10">⚡SW</span>' : ''}
          </div>
          <div style="white-space:nowrap; font-size:13px;">
            <b>${fmtInt(r.close_raw)}</b>
            <span class="${chgCls}" style="margin-left:3px; font-size:11.5px;">${(r.pct_change>=0?'+':'')}${fmt(r.pct_change,1)}%</span>
          </div>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; font-size:11.5px; color:var(--muted); flex-wrap:wrap;">
          <span>Đáy <b>${fmt(r.bottom_score,0)}</b> · Up <b>${fmt(r.uptrend_score,0)}</b></span>
          <span>Mua ${fmtInt(r.buy_zone_low)}–${fmtInt(r.buy_zone_high)} · <span class="neg">SL ${fmtInt(r.stop_loss)}</span> · <span class="pos">TP ${fmtInt(r.target_1)}</span></span>
        </div>
      </div>`;
    }).join('') || '<div class="card">Không có cổ phiếu tín hiệu phù hợp bộ lọc.</div>';
  }

  document.getElementById('radar-tbody').innerHTML = rows.map(r => {
    const starred = wl.has(r.symbol);
    const meta = getSignalMeta(r);
    const px = Number(r.close_raw || 0);
    const sl = Number(r.stop_loss || 0);
    const tp1 = Number(r.target_1 || 0);
    const rr = r.rr_ratio != null ? fmt(r.rr_ratio, 1) : (px > sl && tp1 > px ? fmt((tp1 - px) / (px - sl), 1) : '—');
    const warnIco = r.fund_warning ? `<span class="warn-ico" title="${escHtml(r.fund_warning)}">⚠</span>` : '';
    const chgCls = (r.pct_change || 0) >= 0 ? 'pos' : 'neg';
    const nnCls = (r.foreign_net_val_5d || 0) >= 0 ? 'pos' : 'neg';
    return `
    <tr onclick="openStock('${r.symbol}')">
      <td>
        <button class="star-btn ${starred ? 'starred' : ''}" style="font-size:14px;padding:0 2px;" onclick="event.stopPropagation(); toggleWatch('${r.symbol}')">${starred ? '★' : '☆'}</button>
        <b>${r.symbol}</b>${warnIco}<span class="sub-line">${escHtml(r.sector_vn||'')}</span>
      </td>
      <td><span class="sig ${meta.cls}" title="${escHtml(r.action_signal||'')}">${meta.label}</span>${(r.is_added_sw || r.is_superwave_up) ? ' <span class="ml-chip" title="Siêu sóng Breakout 60D V10">⚡SW</span>' : ''}</td>
      <td><b>${fmtInt(r.close_raw)}</b> <span class="${chgCls}" style="font-size:11px;">${(r.pct_change>=0?'+':'')}${fmt(r.pct_change,1)}%</span></td>
      <td><b>${fmt(r.bottom_score,0)}</b> <span style="color:var(--muted)">|</span> <b class="pos">${fmt(r.uptrend_score,0)}</b></td>
      <td>${fmt(r.vol_ratio_20d,1)}x <span style="color:var(--muted)">|</span> <span class="${nnCls}">${(r.foreign_net_val_5d>=0?'+':'')}${fmt(r.foreign_net_val_5d,1)}t</span></td>
      <td>${fmtInt(r.buy_zone_low)}–${fmtInt(r.buy_zone_high)}</td>
      <td class="neg">${fmtInt(r.stop_loss)}</td>
      <td><span class="pos">${fmtInt(r.target_1)}</span> <span style="color:var(--muted);font-size:11px;">(${rr})</span></td>
    </tr>`;
  }).join('') || '<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:16px;">Không có cổ phiếu tín hiệu phù hợp bộ lọc.</td></tr>';
}

async function openStock(sym) {
  const res = await fetch('/api/stock/' + sym);
  const d = await res.json();
  const s = d.latest || { symbol: sym };
  currentModalStock = s;
  document.getElementById('modal-title').textContent = `${sym} — ${s.sector_vn || ''} (${s.action_signal || ''})`;
  const warnBox = s.fund_warning ? `<div class="badge-warn" style="margin-top:6px;">⚠ ${escHtml(s.fund_warning)}</div>` : '';
  const rssHref = safeHttpUrl(s.rss_url);
  const rssCls = s.rss_sentiment === 'Positive' ? 'pos' : (s.rss_sentiment === 'Negative' ? 'neg' : '');
  const rssLine = s.rss_headline
    ? `<div style="margin-top:5px;font-size:12px;">Tin nóng <b class="${rssCls}">[${escHtml(s.rss_source||'RSS')}]</b>: ${rssHref ? `<a href="${escHtml(rssHref)}" target="_blank" rel="noopener noreferrer" style="color:var(--text);">${escHtml(s.rss_headline)}</a>` : escHtml(s.rss_headline)}</div>`
    : '';
  const newsChip = s.news_sent_mean_15d != null ? `<span class="ml-chip" style="margin-left:4px;">Tin 15D: ${Number(s.news_sent_mean_15d)>=0?'+':''}${fmt(s.news_sent_mean_15d,2)}</span>` : '';
  const qpStr = s.q_profit_bn != null ? `<span class="${Number(s.q_profit_bn)>=0?'pos':'neg'}">${fmt(s.q_profit_bn,1)} tỷ</span>` : '—';
  document.getElementById('modal-scores').innerHTML = [
    ['Điểm Đáy &amp; Xác suất ML', `<b>${fmt(s.bottom_score,1)}</b> / 100 &nbsp; <span class="ml-chip">ML Đáy: ${fmtProb(s.ml_bottom_prob)}</span>`],
    ['Điểm Uptrend &amp; Xác suất ML', `<b>${fmt(s.uptrend_score,1)}</b> / 100 &nbsp; <span class="ml-chip">ML Uptrend: ${fmtProb(s.ml_uptrend_prob)}</span> &nbsp; <span class="ml-chip">ML Sóng lớn: ${fmtProb(s.ml_multibagger_prob)}</span><br><span style="color:var(--muted);font-size:12px;">Điểm Chốt lời: <b>${fmt(s.take_profit_score,1)}</b> / 100 (${escHtml(s.take_profit_tier||'NONE')})</span>`],
    ['Kế hoạch T+2.5', `Mua: <b>${fmtInt(s.buy_zone_low)}–${fmtInt(s.buy_zone_high)}</b> | SL: <span class="neg">${fmtInt(s.stop_loss)}</span> | TP1: <span class="pos">${fmtInt(s.target_1)}</span> | TP2: <span class="pos">${fmtInt(s.target_2)}</span> | Trail: <b>${fmtInt(s.trail_trigger)}</b> | R:R <b>${fmt(s.rr_ratio,2)}</b><br><span style="color:var(--muted);font-size:12px;">RSI14: ${fmt(s.rsi_14,1)} | Mua CĐ: ${fmt(s.active_buy_pct,0)}% | KL/MA20: ${fmt(s.vol_ratio_20d,2)}x | NN5D: ${fmt(s.foreign_net_val_5d,1)}t</span>`],
    ['Định giá, Cơ bản &amp; Lý do', `P/E: <b>${fmt(s.pe_pit,1)}</b> | P/B: <b>${fmt(s.pb_pit,2)}</b> | ROE: <b>${fmt(s.roe_pct,1)}%</b> | Nợ/VCSH: <b>${fmt(s.debt_equity,2)}</b>${newsChip}<br>DT YoY: ${fmtSignedPct(s.rev_yoy_pct)} | LNST YoY: ${fmtSignedPct(s.profit_yoy_pct)} | LN Quý: ${qpStr} | QoQ: ${fmtSignedPct(s.profit_qoq_pct)} | Biên ròng: ${fmt(s.net_margin_pct,1)}%<br><span style="color:var(--muted);font-size:12px;">Lý do: ${escHtml(s.reasons||'')}</span>${warnBox}${rssLine}`],
  ].map(([k,v]) => `<div class="pill"><div class="lbl">${k}</div><div style="margin-top:4px;font-size:13px;line-height:1.45;">${v}</div></div>`).join('');

  const pillarHtml = (title, isBot, vals) => `
    <div class="pill">
      <div class="lbl">${title}</div>
      <div class="pillars-grid" style="margin-top:6px; margin-bottom:0;">
        ${vals.map(([lbl, val]) => {
          const w = Math.max(0, Math.min(100, Number(val || 0)));
          return `<div class="pil-item">
            <div class="pil-lbl"><span>${lbl}</span><b>${fmt(val,0)}</b></div>
            <div class="pil-track"><div class="${isBot?'pil-fill-bot':'pil-fill'}" style="width:${w}%"></div></div>
          </div>`;
        }).join('')}
      </div>
    </div>`;
  document.getElementById('modal-pillars').innerHTML =
    pillarHtml('4 Trụ cột Điểm Đáy (0–100)', true, [['Kỹ thuật', s.bottom_tech], ['Dòng tiền', s.bottom_flow], ['Cơ bản', s.bottom_fund], ['Vĩ mô', s.bottom_macro]]) +
    pillarHtml('4 Trụ cột Điểm Uptrend (0–100)', false, [['Kỹ thuật', s.uptrend_tech], ['Dòng tiền', s.uptrend_flow], ['Cơ bản', s.uptrend_fund], ['Vĩ mô', s.uptrend_macro]]);

  drawSvgChart(d.bars || []);
  document.getElementById('modal-events').innerHTML = (d.events||[]).length
    ? d.events.map(e => `<li><b>${e.date}</b>: ${escHtml(e.title)}</li>`).join('')
    : '<li>Chưa có sự kiện gần đây.</li>';
  document.getElementById('stock-modal').classList.remove('hidden');
}
function closeModal() { document.getElementById('stock-modal').classList.add('hidden'); }

function drawSvgChart(bars) {
  const svg = document.getElementById('modal-chart');
  if (!bars.length) { svg.innerHTML = ''; return; }
  const W=900, H=280, pad=26, n=bars.length;
  const highs = bars.map(b=>b.high), lows = bars.map(b=>b.low);
  const pMax = Math.max(...highs), pMin = Math.min(...lows), span = Math.max(1e-6, pMax-pMin);
  const yP = v => 14 + (1 - (v-pMin)/span)*(H-85);
  const xP = i => pad + (i/(n-1||1))*(W-2*pad);
  const vMax = Math.max(...bars.map(b=>b.volume||0), 1);
  let out = '';
  bars.forEach((b,i) => {
    const x = xP(i), col = b.close >= b.open ? '#10b981' : '#ef4444';
    out += `<line x1="${x}" y1="${yP(b.high)}" x2="${x}" y2="${yP(b.low)}" stroke="${col}" stroke-width="1"/>`;
    const yt = yP(Math.max(b.open,b.close)), yb = yP(Math.min(b.open,b.close));
    out += `<rect x="${x-2}" y="${yt}" width="4" height="${Math.max(1.5,yb-yt)}" fill="${col}"/>`;
    const vh = ((b.volume||0)/vMax)*45;
    out += `<rect x="${x-1.5}" y="${H-10-vh}" width="3" height="${vh}" fill="${col}" opacity="0.35"/>`;
  });
  const line = (key, color) => {
    const pts = bars.map((b,i) => b[key]!=null ? `${xP(i).toFixed(1)},${yP(b[key]).toFixed(1)}` : null).filter(Boolean).join(' ');
    return `<polyline fill="none" stroke="${color}" stroke-width="1.5" points="${pts}"/>`;
  };
  out += line('sma_20','#3b82f6') + line('sma_50','#f59e0b');
  out += `<text x="30" y="20" fill="#8ea0c0" font-size="11">Giá điều chỉnh &amp; MA20 (Xanh) / MA50 (Vàng) — ${bars[0].date_str} đến ${bars[n-1].date_str}</text>`;
  svg.innerHTML = out;
}

async function loadIndepBacktest() {
  const res = await fetch('/api/independent-backtest');
  if (!res.ok) {
    document.getElementById('indep-kpis').innerHTML = '<div class="kpi"><div class="lbl">Thông báo</div><div class="val">Chưa có dữ liệu kiểm toán độc lập. Chạy: python vn100_tool.py audit-backtest</div></div>';
    return;
  }
  indepData = await res.json();
  const p = indepData.portfolio || {};
  const cfg = indepData.config || {};
  document.getElementById('indep-kpis').innerHTML = [
    ['NAV Cuối (Vốn 500M)', `${fmtInt(p.final_nav)} đ`, p.total_return_pct >= 0 ? 'pos' : 'neg'],
    ['Lợi nhuận Danh mục', `${p.total_return_pct>=0?'+':''}${fmt(p.total_return_pct,2)}% (CAGR ${fmt(p.cagr_pct,1)}%)`, p.total_return_pct >= 0 ? 'pos' : 'neg'],
    ['Max Drawdown', `${fmt(p.max_drawdown_pct,2)}%`, 'neg'],
    ['Sharpe / Sortino / Calmar', `${fmt(p.sharpe,2)} / ${fmt(p.sortino,2)} / ${fmt(p.calmar,2)}`, p.sharpe >= 0.5 ? 'pos' : ''],
    ['Lệnh / Win% / PF', `${p.n_trades||0} | ${fmt(p.win_rate_pct,1)}% | ${fmt(p.profit_factor,2)}`, p.profit_factor >= 1.2 ? 'pos' : ''],
    ['VN-Index / VN100 EW', `${fmt(p.vnindex_return_pct,1)}% / ${fmt(p.vn100_ew_return_pct,1)}%`, ''],
    ['Chế độ khớp / Chi phí', `${cfg.exec_mode||''} | RT ${fmt(indepData.round_trip_cost_pct,2)}%`, ''],
  ].map(([l,v,cls]) => `<div class="kpi"><div class="lbl">${l}</div><div class="val ${cls}">${v}</div></div>`).join('');

  renderIndepTierTable(indepData);

  const bc = indepData.baseline_comparison;
  const baseTbl = document.getElementById('indep-baseline-tbl');
  const baseNote = document.getElementById('indep-baseline-note');
  if (bc && bc.before && bc.after) {
    baseNote.textContent = '';
    const bp = bc.before.portfolio || {}, ap = bc.after.portfolio || {}, dp = (bc.delta || {}).portfolio || {};
    const rows = [
      ['Danh mục: Tổng LN %', `${fmt(bp.total_return_pct,2)}%`, `${fmt(ap.total_return_pct,2)}%`, `${(dp.total_return_pct||0)>=0?'+':''}${fmt(dp.total_return_pct,2)}%`, (dp.total_return_pct||0)>=0],
      ['Danh mục: Max Drawdown %', `${fmt(bp.max_drawdown_pct,2)}%`, `${fmt(ap.max_drawdown_pct,2)}%`, `${(dp.max_drawdown_pct||0)>=0?'+':''}${fmt(dp.max_drawdown_pct,2)}%`, (dp.max_drawdown_pct||0)>=0],
      ['Danh mục: Sharpe Ratio', fmt(bp.sharpe,2), fmt(ap.sharpe,2), `${(dp.sharpe||0)>=0?'+':''}${fmt(dp.sharpe,2)}`, (dp.sharpe||0)>=0],
      ['Danh mục: Win Rate %', `${fmt(bp.win_rate_pct,1)}%`, `${fmt(ap.win_rate_pct,1)}%`, `${(dp.win_rate_pct||0)>=0?'+':''}${fmt(dp.win_rate_pct,1)}%`, (dp.win_rate_pct||0)>=0],
      ['Danh mục: Profit Factor', fmt(bp.profit_factor,2), fmt(ap.profit_factor,2), `${(dp.profit_factor||0)>=0?'+':''}${fmt(dp.profit_factor,2)}`, (dp.profit_factor||0)>=0],
      ['Danh mục: Số lệnh / Tỷ trọng TB', `${bp.n_trades} / ${fmt(bp.avg_exposure_pct,1)}%`, `${ap.n_trades} / ${fmt(ap.avg_exposure_pct,1)}%`, `${dp.n_trades>=0?'+':''}${dp.n_trades} lệnh`, true],
    ];
    Object.keys((bc.after || {}).signals || (bc.before || {}).signals || {}).forEach(sig => {
      const bs = (bc.before.signals || {})[sig] || {}, as = (bc.after.signals || {})[sig] || {}, ds = ((bc.delta || {}).signals || {})[sig] || {};
      rows.push([
        `${sig}: Win% | Mean | PF`,
        `${fmt(bs.win_rate_pct,1)}% | ${fmt(bs.mean_net_pct,2)}% | ${fmt(bs.profit_factor,2)} (${bs.executed_trades||0})`,
        `${fmt(as.win_rate_pct,1)}% | ${fmt(as.mean_net_pct,2)}% | ${fmt(as.profit_factor,2)} (${as.executed_trades||0})`,
        `${(ds.mean_net_pct||0)>=0?'+':''}${fmt(ds.mean_net_pct,2)}% / PF ${(ds.profit_factor||0)>=0?'+':''}${fmt(ds.profit_factor,2)}`,
        (ds.mean_net_pct||0) >= 0,
      ]);
    });
    baseTbl.innerHTML = '<tr><th>Chỉ tiêu (OOS 2025–2026)</th><th>Trước tinh chỉnh (Baseline)</th><th>Sau tinh chỉnh (Current)</th><th>Chênh lệch (Delta)</th></tr>' +
      rows.map(([k,b,a,d,good]) => `<tr><td><b>${k}</b></td><td>${b}</td><td><b>${a}</b></td><td class="${good?'pos':'neg'}">${d}</td></tr>`).join('');
  } else {
    baseTbl.innerHTML = '';
    baseNote.textContent = 'Chưa có snapshot baseline để so sánh (chạy `python backtest_audit.py --save-baseline` trước khi tinh chỉnh).';
  }

  const eq = indepData.equity && indepData.equity.length ? indepData.equity : ((indepData.portfolio || {}).equity_curve || []);
  drawIndepEquitySvg(eq);

  const bias = indepData.execution_bias_comparison || {};
  const biasRows = [];
  Object.keys(bias).forEach(sig => {
    const b = bias[sig] || {}, n = b.same_close_naive || {}, r = b.next_open_realistic || {}, dl = b.bias_delta || {};
    biasRows.push(`<tr>
      <td><b>${sig}</b></td>
      <td>${n.executed_trades||0}</td><td>${fmt(n.win_rate_pct,1)}%</td><td>${fmt(n.mean_net_pct,2)}%</td><td>${fmt(n.profit_factor,2)}</td>
      <td>${r.executed_trades||0}</td><td>${fmt(r.win_rate_pct,1)}%</td><td>${fmt(r.mean_net_pct,2)}%</td><td>${fmt(r.profit_factor,2)}</td>
      <td class="${(dl.mean_net_pct_diff||0)>=0?'pos':'neg'}">${fmt(dl.mean_net_pct_diff,2)}%</td>
    </tr>`);
  });
  document.getElementById('indep-bias-tbl').innerHTML =
    '<tr><th>Tín hiệu</th><th>Naive N</th><th>Naive Win%</th><th>Naive Mean</th><th>Naive PF</th><th>T+1 Open N</th><th>Real Win%</th><th>Real Mean</th><th>Real PF</th><th>Delta Mean</th></tr>' + biasRows.join('');

  const regMap = indepData.regime_walkforward || {};
  const regOrder = ['2022', '2023', '2024', '2025_2026_OOS'];
  document.getElementById('indep-regime-tbl').innerHTML =
    '<tr><th>Giai đoạn</th><th>Tập</th><th>LN Danh mục</th><th>MaxDD</th><th>Sharpe</th><th>Số lệnh</th><th>Win%</th><th>PF</th><th>VNI%</th></tr>' +
    regOrder.filter(k => regMap[k]).map(k => {
      const reg = regMap[k], rp = reg.portfolio || {};
      if (reg.status === 'NO_DATA') return `<tr><td><b>${k}</b></td><td>${reg.is_oos?'OOS':'IS'}</td><td colspan="7">Không có dữ liệu</td></tr>`;
      return `<tr>
        <td><b>${k}</b></td><td>${reg.is_oos?'OOS':'IS'}</td>
        <td class="${(rp.total_return_pct||0)>=0?'pos':'neg'}">${(rp.total_return_pct>=0?'+':'')}${fmt(rp.total_return_pct,2)}%</td>
        <td class="neg">${fmt(rp.max_drawdown_pct,2)}%</td>
        <td>${fmt(rp.sharpe,2)}</td><td>${rp.n_trades||0}</td>
        <td>${fmt(rp.win_rate_pct,1)}%</td><td>${fmt(rp.profit_factor,2)}</td>
        <td>${fmt(rp.vnindex_return_pct,1)}%</td>
      </tr>`;
    }).join('');

  const sa = indepData.signal_audit || {};
  document.getElementById('indep-signal-tbl').innerHTML =
    '<tr><th>Tín hiệu</th><th>Raw</th><th>/Ngày</th><th>Khớp</th><th>Cooldown</th><th>Skip Trần%</th><th>Skip Gap%</th><th>Win%</th><th>Mean Net%</th><th>Med Net%</th><th>MAE%</th><th>MFE%</th><th>PF</th><th>Khoá sàn</th></tr>' +
    Object.keys(sa).map(k => {
      const s = sa[k];
      return `<tr>
        <td><span class="sig sig-${k}">${k}</span></td>
        <td>${s.raw_count}</td><td>${fmt(s.signals_per_day,2)}</td><td>${s.executed_trades}</td><td>${s.cooldown_trades}</td>
        <td>${fmt(s.skipped_ceiling_pct,1)}%</td><td>${fmt(s.skipped_gap_pct,1)}%</td>
        <td>${fmt(s.win_rate_pct,1)}%</td>
        <td class="${(s.mean_net_pct||0)>=0?'pos':'neg'}">${fmt(s.mean_net_pct,2)}%</td>
        <td class="${(s.median_net_pct||0)>=0?'pos':'neg'}">${fmt(s.median_net_pct,2)}%</td>
        <td class="neg">${fmt(s.mae_median_pct,2)}%</td><td class="pos">${fmt(s.mfe_median_pct,2)}%</td>
        <td><b>${fmt(s.profit_factor,2)}</b></td><td>${s.floor_locked_exits||0}</td>
      </tr>`;
    }).join('');

  renderIndepTrades();
}

function renderIndepTierTable(data) {
  const tbl = document.getElementById('indep-tier-tbl');
  if (!tbl) return;
  const rows = [];
  const te = data.tier_evaluation;
  const pushRow = (winLabel, sig, m) => {
    if (!m || typeof m !== 'object') return;
    const meta = getSignalMeta(sig);
    rows.push(`<tr>
      <td><b>${escHtml(winLabel)}</b></td>
      <td><span class="sig ${meta.cls}">${meta.label}</span> <span style="font-size:11px;color:var(--muted)">(${escHtml(sig)})</span></td>
      <td>${m.executed_trades ?? m.n_trades ?? 0}</td>
      <td>${fmt(m.signals_per_day, 2)}</td>
      <td>${fmt(m.win_rate_pct, 1)}%</td>
      <td class="${(m.mean_net_pct||0)>=0?'pos':'neg'}">${fmt(m.mean_net_pct, 2)}%</td>
      <td class="${(m.median_net_pct||0)>=0?'pos':'neg'}">${fmt(m.median_net_pct, 2)}%</td>
      <td><span class="neg">${fmt(m.mae_median_pct,1)}%</span> / <span class="pos">${fmt(m.mfe_median_pct,1)}%</span></td>
      <td><b>${fmt(m.profit_factor, 2)}</b></td>
    </tr>`);
  };

  if (te && typeof te === 'object' && (te.in_sample || te.oos)) {
    [
      ['IS (2022–2024)', te.in_sample],
      ['OOS (2025–2026)', te.oos],
    ].forEach(([splitName, splitObj]) => {
      if (!splitObj || typeof splitObj !== 'object') return;
      ['UPTREND', 'BOTTOM'].forEach(fam => {
        const arr = splitObj[fam];
        if (Array.isArray(arr)) {
          arr.forEach(item => pushRow(`${splitName}`, item.signal_type || '', item));
        }
      });
    });
  } else if (Array.isArray(te)) {
    te.forEach(item => pushRow(item.window || item.split || 'OOS', item.signal_type || item.signal || '', item));
  } else if (te && typeof te === 'object') {
    Object.entries(te).forEach(([k1, v1]) => {
      if (k1 === 'monotonicity_check') return;
      if (v1 && typeof v1 === 'object' && ('executed_trades' in v1 || 'n_trades' in v1 || 'win_rate_pct' in v1)) {
        pushRow('OOS', k1, v1);
      } else if (v1 && typeof v1 === 'object') {
        Object.entries(v1).forEach(([k2, v2]) => {
          if (Array.isArray(v2)) {
            v2.forEach(item => pushRow(v1.window || k1, item.signal_type || '', item));
          } else if (v2 && typeof v2 === 'object' && ('executed_trades' in v2 || 'n_trades' in v2 || 'win_rate_pct' in v2)) {
            pushRow(k1, k2, v2);
          }
        });
      }
    });
  }

  if (!rows.length && data.signal_audit) {
    Object.entries(data.signal_audit).forEach(([sig, m]) => pushRow('OOS', sig, m));
  }
  tbl.innerHTML =
    '<tr><th style="text-align:left;">Giai đoạn</th><th style="text-align:left;">Bậc Tín hiệu</th><th>Số lệnh</th><th>/Ngày</th><th>Win%</th><th>Mean Net%</th><th>Med Net%</th><th>MAE / MFE</th><th>PF</th></tr>' +
    (rows.join('') || '<tr><td colspan="9" style="text-align:center;color:var(--muted);">Chưa có dữ liệu 3 bậc tín hiệu.</td></tr>');
}

function drawIndepEquitySvg(eq) {
  const svg = document.getElementById('indep-equity-svg');
  if (!eq || !eq.length) { svg.innerHTML = '<text x="20" y="30" fill="#8ea0c0" font-size="13">Chưa có đường cong vốn.</text>'; return; }
  const W=900, H=260, padL=56, padR=20, padT=28, padB=28;
  const navs = eq.map(d => Number(d.nav || 0));
  const vnis = eq.map(d => Number(d.vnindex_nav || d.nav || 0));
  const allVals = navs.concat(vnis);
  const vMin = Math.min(...allVals) * 0.97, vMax = Math.max(...allVals) * 1.03;
  const span = Math.max(1, vMax - vMin);
  const xP = i => padL + (i / Math.max(1, eq.length - 1)) * (W - padL - padR);
  const yP = v => padT + (1 - (v - vMin) / span) * (H - padT - padB);
  const ptsNav = eq.map((d,i) => `${xP(i).toFixed(1)},${yP(Number(d.nav||0)).toFixed(1)}`).join(' ');
  const ptsVni = eq.map((d,i) => `${xP(i).toFixed(1)},${yP(Number(d.vnindex_nav||d.nav||0)).toFixed(1)}`).join(' ');
  const y500 = yP(500000000).toFixed(1);
  const last = eq[eq.length - 1];
  svg.innerHTML = `
    <line x1="${padL}" y1="${y500}" x2="${W-padR}" y2="${y500}" stroke="#334155" stroke-dasharray="4 4" stroke-width="1"/>
    <text x="6" y="${y500}" fill="#8ea0c0" font-size="10" dominant-baseline="middle">500M</text>
    <polyline fill="none" stroke="#60a5fa" stroke-width="1.8" opacity="0.85" points="${ptsVni}"/>
    <polyline fill="none" stroke="#10b981" stroke-width="2.4" points="${ptsNav}"/>
    <text x="${padL}" y="16" fill="#10b981" font-size="11" font-weight="700">● Danh mục: ${(Number(last.nav)/1e6).toFixed(1)}M VND</text>
    <text x="${padL+185}" y="16" fill="#60a5fa" font-size="11" font-weight="700">● VN-Index: ${(Number(last.vnindex_nav)/1e6).toFixed(1)}M VND</text>
    <text x="${padL}" y="${H-8}" fill="#8ea0c0" font-size="10">${eq[0].date} → ${last.date}</text>
  `;
}

function renderIndepTrades() {
  if (!indepData) return;
  const f = document.getElementById('indep-trade-filter').value;
  let rows = indepData.trades || [];
  if (f !== 'ALL') rows = rows.filter(r => r.trade_source === f);
  document.getElementById('indep-trades-tbl').innerHTML =
    '<tr><th>Nguồn</th><th>Mã</th><th>Tín hiệu</th><th>Vào</th><th>Ra</th><th>Giá vào</th><th>Giá ra</th><th>LN Ròng%</th><th>MAE / MFE</th><th>Giữ</th><th>Lý do thoát</th></tr>' +
    rows.slice(0, 200).map(r => `<tr>
      <td>${r.trade_source}</td><td><b>${r.symbol}</b></td>
      <td><span class="sig sig-${r.signal_type}">${r.signal_type}</span></td>
      <td>${r.entry_date}</td><td>${r.exit_date}</td>
      <td>${fmtInt(r.entry_price)}</td><td>${fmtInt(r.exit_price)}</td>
      <td class="${(r.net_ret_pct||0)>=0?'pos':'neg'}">${(r.net_ret_pct>=0?'+':'')}${fmt(r.net_ret_pct,2)}%</td>
      <td><span class="neg">${fmt(r.mae_pct,1)}%</span> / <span class="pos">${fmt(r.mfe_pct,1)}%</span></td>
      <td>${r.hold_bars} ph</td><td>${r.exit_reason}</td>
    </tr>`).join('');
}

async function loadBottoms() {
  const res = await fetch('/api/analysis/bottoms');
  const d = await res.json();
  const s = d.summary || {};
  document.getElementById('bottom-kpis').innerHTML = [
    ['Tổng Điểm Đáy (2020–2026)', `${s.total_bottoms} (${s.major_bottoms} đáy lớn)`, ''],
    ['Hồi T+20 / T+60 / T+120 (TV)', `+${fmt(s.median_fwd_ret_20d,1)}% / +${fmt(s.median_fwd_ret_60d,1)}% / +${fmt(s.median_fwd_ret_120d,1)}%`, 'pos'],
    ['Đỉnh tối đa 60D (TV)', `+${fmt(s.median_fwd_max_gain_60d,1)}%`, 'pos'],
    ['Rủi ro giảm thêm 60D (TV)', `${fmt(s.median_fwd_max_dd_60d,1)}%`, 'neg'],
    ['Có tin nội bộ mua 15D', `${fmt(s.pct_insider_buy_15d,1)}%`, ''],
  ].map(([l,v,c])=>`<div class="kpi"><div class="lbl">${l}</div><div class="val ${c}">${v}</div></div>`).join('');

  document.getElementById('bot-sec-tbl').innerHTML = '<tr><th>Ngành</th><th>Số đáy</th><th>RSI14</th><th>DD 60D%</th><th>P/E</th><th>P/B</th><th>LN 60D%</th></tr>' +
    (d.sector_matrix||[]).map(r=>`<tr><td>${r.sector_vn}</td><td>${r.n_bottoms}</td><td>${fmt(r.med_rsi14,1)}</td><td>${fmt(r.med_dd60,1)}%</td><td>${fmt(r.med_pe,1)}</td><td><b>${fmt(r.med_pb,2)}</b></td><td class="pos">+${fmt(r.med_fwd_60d,1)}%</td></tr>`).join('');
  document.getElementById('bot-wave-tbl').innerHTML = '<tr><th>Tháng</th><th>Số CP</th><th>VNI</th><th>%>MA20</th><th>USD/VND</th><th>SBV%</th><th>ERP%</th><th>Hồi 60D</th></tr>' +
    (d.major_waves||[]).map(r=>`<tr><td>${r.ym}</td><td>${r.n_stocks}</td><td>${fmtInt(r.vnindex)}</td><td>${fmt(r.pct_above_ma20,1)}%</td><td>${fmtInt(r.usdvnd)}</td><td>${fmt(r.sbv_rate,2)}</td><td>${fmt(r.erp_pct,2)}</td><td class="pos">+${fmt(r.med_fwd_60d,1)}%</td></tr>`).join('');
  document.getElementById('bot-feat-tbl').innerHTML = '<tr><th>Chỉ số</th><th>Nhóm</th><th>P25 Đáy</th><th>Trung vị Đáy</th><th>P75 Đáy</th><th>TB Thị trường</th><th>AUC</th></tr>' +
    (s.top_discriminators||[]).map(r=>`<tr><td>${r.label}</td><td>${r.pillar}</td><td>${fmt(r.p25,2)}</td><td><b>${fmt(r.median,2)}</b></td><td>${fmt(r.p75,2)}</td><td>${fmt(r.baseline_median,2)}</td><td class="pos">${fmt(r.roc_auc,3)}</td></tr>`).join('');
}

async function loadUptrends() {
  const [ru, rb] = await Promise.all([fetch('/api/analysis/uptrends'), fetch('/api/backtest')]);
  const d = await ru.json(), bt = await rb.json();
  const s = d.summary || {};
  document.getElementById('up-kpis').innerHTML = [
    ['Tổng Điểm Kích Hoạt', `${s.total_triggers} (Thật: ${s.true_uptrends})`, ''],
    ['Win Rate Uptrend Thật', `${fmt(s.win_rate_pct,1)}%`, 'pos'],
    ['Trễ sau Đáy (TV)', `${fmt(s.median_sessions_after_bottom,0)} phiên`, ''],
    ['LN T+20 / T+60 (Uptrend thật)', `+${fmt(s.true_med_ret_20d,1)}% / +${fmt(s.true_med_ret_60d,1)}%`, 'pos'],
    ['OOS AUC (Bottom / Uptrend)', `${fmt(bt.oos_bottom_auc,3)} / ${fmt(bt.oos_uptrend_auc,3)}`, 'pos'],
  ].map(([l,v,c])=>`<div class="kpi"><div class="lbl">${l}</div><div class="val ${c}">${v}</div></div>`).join('');

  document.getElementById('bt-tbl').innerHTML = '<tr><th>Chiến lược (2025–2026 OOS)</th><th>Số lệnh</th><th>Win Rate</th><th>LN TB/lệnh</th><th>LN Trung vị</th><th>Profit Factor</th><th>Giữ TB</th></tr>' +
    (bt.strategies||[]).map(m=>`<tr><td><b>${m.strategy}</b></td><td>${m.n_trades}</td><td class="pos">${fmt(m.win_rate_pct,1)}%</td><td>${fmt(m.avg_return_pct,2)}%</td><td>${fmt(m.median_return_pct,2)}%</td><td><b>${fmt(m.profit_factor,2)}</b></td><td>${fmt(m.avg_hold_sessions,1)} ph</td></tr>`).join('');
  document.getElementById('up-reg-tbl').innerHTML = '<tr><th>Chế độ thị trường</th><th>Số lệnh</th><th>Win Rate</th><th>LN 20D</th><th>LN 60D</th></tr>' +
    (d.regime_matrix||[]).map(r=>`<tr><td>${r.mkt_regime}</td><td>${r.n_triggers}</td><td class="pos">${fmt(r.win_rate_pct,1)}%</td><td>${fmt(r.med_fwd_20d,1)}%</td><td class="pos">${fmt(r.med_fwd_60d,1)}%</td></tr>`).join('');
  document.getElementById('up-sec-tbl').innerHTML = '<tr><th>Ngành</th><th>Số lệnh</th><th>Win Rate</th><th>RS 20D</th><th>ROE%</th><th>LN 60D</th></tr>' +
    (d.sector_matrix||[]).map(r=>`<tr><td>${r.sector_vn}</td><td>${r.n_triggers}</td><td class="pos">${fmt(r.win_rate_pct,1)}%</td><td>${fmt(r.med_rs20,1)}%</td><td>${fmt(r.med_roe,1)}%</td><td class="pos">+${fmt(r.med_fwd_60d,1)}%</td></tr>`).join('');
  document.getElementById('up-feat-tbl').innerHTML = '<tr><th>Chỉ số</th><th>Nhóm</th><th>Uptrend Thật (TV)</th><th>Bull Trap (TV)</th><th>Thị trường (TV)</th><th>AUC vs Trap</th></tr>' +
    (s.top_trap_filters||[]).map(r=>`<tr><td>${r.label}</td><td>${r.pillar}</td><td class="pos"><b>${fmt(r.median,2)}</b></td><td class="neg">${fmt(r.compare_median,2)}</td><td>${fmt(r.baseline_median,2)}</td><td>${fmt(r.auc_vs_false_breakout,3)}</td></tr>`).join('');
}

let discoveredZaloChatId = '';
let activePublicDashboardUrl = '';

function toggleZaloTokenVisibility(btn) {
  const inp = document.getElementById('zalo-token-input');
  if (!inp) return;
  const isPwd = inp.type === 'password';
  inp.type = isPwd ? 'text' : 'password';
  if (btn) btn.textContent = isPwd ? '🙈 Ẩn' : '👁 Hiện';
}

function syncEnvTemplatePreview() {
  const pre = document.getElementById('env-template-pre');
  if (!pre) return;
  const pubUrl = activePublicDashboardUrl || ((document.getElementById('cfg-public-url') || {}).value || '').trim() || window.location.origin;
  const ngDom = ((document.getElementById('cfg-ngrok-domain') || {}).value || '').trim();
  const tok = ((document.getElementById('zalo-token-input') || {}).value || '').trim();
  const lines = [
    `CLOUDFLARE_TUNNEL_TOKEN=***`,
    `PUBLIC_DASHBOARD_URL=${pubUrl}`,
    `NGROK_AUTHTOKEN=***`,
    `NGROK_DOMAIN=${ngDom}`,
    `TELEGRAM_BOT_TOKEN=your_telegram_bot_token`,
    `TELEGRAM_CHAT_ID=your_telegram_chat_id`,
    `NTFY_TOPIC=vn100-radar-alerts`,
    `NTFY_SERVER=https://ntfy.sh`,
    `ALERT_WEBHOOK_URL=https://your-webhook.example.com/vn100`,
  ];
  if (tok || discoveredZaloChatId) {
    lines.push(`ZALO_BOT_TOKEN=${tok || 'your_zalo_bot_token'}`);
    lines.push(`ZALO_CHAT_ID=${discoveredZaloChatId || 'your_zalo_chat_id'}`);
  }
  pre.textContent = lines.join('\n');
}

function downloadEnvTemplate() {
  syncEnvTemplatePreview();
  const pre = document.getElementById('env-template-pre');
  if (!pre) return;
  const blob = new Blob([pre.textContent + '\n'], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = '.env';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(a.href);
}

function toggleMobileQr() {
  const wrap = document.getElementById('mobile-qr-wrap');
  const img = document.getElementById('mobile-qr-img');
  if (!wrap || !img) return;
  const targetUrl = activePublicDashboardUrl || window.location.origin;
  img.src = `https://api.qrserver.com/v1/create-qr-code/?size=240x240&data=${encodeURIComponent(targetUrl)}`;
  wrap.classList.toggle('hidden');
}

async function saveTunnelConfig() {
  const box = document.getElementById('tunnel-config-result');
  box.classList.remove('hidden');
  box.textContent = 'Đang lưu cấu hình URL cố định vào .env...';
  const payload = {};
  const cfTok = ((document.getElementById('cfg-cf-token') || {}).value || '').trim();
  const pubUrl = ((document.getElementById('cfg-public-url') || {}).value || '').trim();
  const ngTok = ((document.getElementById('cfg-ngrok-token') || {}).value || '').trim();
  const ngDom = ((document.getElementById('cfg-ngrok-domain') || {}).value || '').trim();
  if (cfTok) payload.CLOUDFLARE_TUNNEL_TOKEN = cfTok;
  if (pubUrl) payload.PUBLIC_DASHBOARD_URL = pubUrl;
  if (ngTok) payload.NGROK_AUTHTOKEN = ngTok;
  if (ngDom) payload.NGROK_DOMAIN = ngDom;

  const res = await fetch('/api/tunnel/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const d = await res.json();
  if (res.ok && d.ok) {
    box.innerHTML = `<span class="pos">✔ Đã lưu ${(d.saved_keys || []).join(', ') || 'cấu hình'} vào .env.</span> Chạy <code>python vn100_tool.py serve --permanent</code> để kích hoạt.`;
    loadChannels();
  } else {
    box.innerHTML = `<span class="neg">✖ ${escHtml(d.error || 'Không lưu được cấu hình')}</span>`;
  }
}

async function loadChannels() {
  const originEl = document.getElementById('current-origin-code');
  if (originEl) originEl.textContent = window.location.origin;

  const [resCh, resTun] = await Promise.all([fetch('/api/channels'), fetch('/api/tunnel/status')]);
  const ch = await resCh.json();
  const tun = resTun.ok ? await resTun.json() : null;

  const pub = ch.public_dashboard || {};
  activePublicDashboardUrl = (tun && tun.public_url) || (pub.configured ? pub.detail : '');
  const pubEl = document.getElementById('public-url-display');
  if (pubEl) {
    if (activePublicDashboardUrl) {
      pubEl.innerHTML = `<a href="${escHtml(activePublicDashboardUrl)}" target="_blank" rel="noopener" style="color:var(--green); font-weight:700;">${escHtml(activePublicDashboardUrl)}</a>`;
    } else {
      pubEl.textContent = 'Chưa cấu hình URL cố định (đang dùng chế độ quick/local)';
    }
  }
  const binLine = document.getElementById('tunnel-binaries-line');
  if (binLine && tun) {
    const b = tun.binaries || {};
    const fmtBin = (k, label) => `<span class="${(b[k]||{}).installed?'pos':'neg'}">${label}: ${(b[k]||{}).installed?'✔ Đã cài':'✖ Chưa cài'}</span>`;
    binLine.innerHTML = `<b>Chế độ ưu tiên:</b> <code>${escHtml(tun.active_mode || 'quick')}</code> &nbsp;|&nbsp; ${fmtBin('cloudflared','cloudflared')} &nbsp;•&nbsp; ${fmtBin('ngrok','ngrok')} &nbsp;•&nbsp; ${fmtBin('tailscale','tailscale')}`;
    const p = tun.providers || {};
    const cfInp = document.getElementById('cfg-cf-token');
    if (cfInp && (p.cloudflare_named||{}).configured) cfInp.placeholder = 'CLOUDFLARE_TUNNEL_TOKEN: Đã cấu hình (***)';
    const ngInp = document.getElementById('cfg-ngrok-token');
    if (ngInp && (p.ngrok_static||{}).configured) ngInp.placeholder = 'NGROK_AUTHTOKEN: Đã cấu hình (***)';
    const ngDomInp = document.getElementById('cfg-ngrok-domain');
    if (ngDomInp && (p.ngrok_static||{}).domain && !ngDomInp.value) ngDomInp.value = p.ngrok_static.domain;
    const pubInp = document.getElementById('cfg-public-url');
    if (pubInp && activePublicDashboardUrl && !pubInp.value) pubInp.value = activePublicDashboardUrl;
  }
  syncEnvTemplatePreview();

  const order = ['telegram', 'ntfy', 'webhook', 'public_dashboard', 'zalo_bot'];
  document.getElementById('channels-grid').innerHTML = order.filter(k => ch[k]).map(k => {
    const c = ch[k];
    return `<div class="ch-card">
      <div class="ch-head">
        <b>${escHtml(c.label || k)}</b>
        <span class="${c.configured ? 'pill-ok' : 'pill-off'}">${c.configured ? 'Đã cấu hình' : 'Chưa cấu hình'}</span>
      </div>
      <div style="font-size:12px; color:var(--muted); word-break:break-word;">${escHtml(c.detail || '')}</div>
    </div>`;
  }).join('');
}

async function discoverZalo() {
  const box = document.getElementById('zalo-discover-result');
  box.classList.remove('hidden');
  box.textContent = 'Đang kiểm tra token & dò tin nhắn gần nhất từ Zalo Bot API...';
  const tok = ((document.getElementById('zalo-token-input') || {}).value || '').trim();
  const res = await fetch('/api/channels/zalo-discover', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(tok ? { bot_token: tok } : {}),
  });
  const d = await res.json();
  if (d.ok) {
    discoveredZaloChatId = d.chat_id || '';
    syncEnvTemplatePreview();
    box.innerHTML = `<span class="pos">✔ ${escHtml(d.message)}</span> — Đã cập nhật sẵn vào mẫu <code>.env</code> bên dưới (<code>ZALO_CHAT_ID=${escHtml(d.chat_id)}</code>).`;
  } else {
    box.innerHTML = `<span class="neg">✖ ${escHtml(d.message)}</span>`;
  }
}

async function loadAlerts() {
  const res = await fetch('/api/alerts');
  const d = await res.json();
  alertsData = d.alerts || [];
  renderAlertsView();
}

function renderAlertsView() {
  const cardMode = isCardMode();
  document.getElementById('alerts-cards').classList.toggle('hidden', !cardMode);
  document.getElementById('alerts-table-wrap').classList.toggle('hidden', cardMode);

  if (cardMode) {
    document.getElementById('alerts-cards').innerHTML = alertsData.map((a, idx) => `
      <div class="sig-card" onclick="openStock('${a.symbol}')">
        <div class="sig-card-head">
          <div>
            <span class="sig-sym">${escHtml(a.symbol)}</span>
            <span class="sig-sector">${escHtml(a.created_at || a.trading_date)}</span>
          </div>
          <span class="sig sig-${escHtml(a.signal_type)}">${escHtml(a.signal_type)}</span>
        </div>
        <div class="sig-price-row">
          <span class="sig-price">${fmtInt(a.price)}</span>
          <span class="sig-meta">Đáy <b>${fmt(a.bottom_score,1)}</b> | Uptrend <b>${fmt(a.uptrend_score,1)}</b></span>
        </div>
        <div class="plan-strip">
          <div class="plan-item"><div class="pl-k">Mua</div><div class="pl-v">${escHtml(a.buy_zone || '—')}</div></div>
          <div class="plan-item"><div class="pl-k">Cắt lỗ</div><div class="pl-v neg">${fmtInt(a.stop_loss)}</div></div>
          <div class="plan-item"><div class="pl-k">TP1</div><div class="pl-v pos">${fmtInt(a.target_1)}</div></div>
          <div class="plan-item"><div class="pl-k">Phiên</div><div class="pl-v">${escHtml(a.trading_date)}</div></div>
        </div>
        <div class="sig-card-foot">
          <div class="sig-reasons" style="flex:1;">${escHtml(a.reasons || '')}</div>
          <button class="btn-mini" onclick="event.stopPropagation(); copyAlertSignal(${idx}, this)">📋 Copy</button>
        </div>
      </div>`).join('') || '<div class="card">Chưa có cảnh báo nào.</div>';
  }

  document.getElementById('alerts-tbody').innerHTML = alertsData.map((a, idx) => `
    <tr onclick="openStock('${a.symbol}')"><td>${escHtml(a.created_at)}</td><td>${escHtml(a.trading_date)}</td><td><b>${escHtml(a.symbol)}</b></td>
    <td><span class="sig sig-${escHtml(a.signal_type)}">${escHtml(a.signal_type)}</span></td>
    <td>${fmtInt(a.price)}</td><td>${fmt(a.bottom_score,1)}</td><td>${fmt(a.uptrend_score,1)}</td>
    <td>${escHtml(a.buy_zone)}</td><td class="neg">${fmtInt(a.stop_loss)}</td><td class="pos">${fmtInt(a.target_1)}</td>
    <td class="reasons-cell">
      <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:6px;">
        <span>${escHtml(a.reasons||'')}</span>
        <button class="btn-mini" onclick="event.stopPropagation(); copyAlertSignal(${idx}, this)">📋 Copy</button>
      </div>
    </td></tr>`).join('');
}

async function sendTestAlert() {
  const box = document.getElementById('test-delivery-result');
  box.classList.remove('hidden');
  box.textContent = 'Đang gửi cảnh báo thử tới các kênh đã cấu hình...';
  const res = await fetch('/api/alerts/test', { method: 'POST' });
  const d = await res.json();
  const delivery = d.delivery || (d.alert && d.alert.delivery) || {};
  const parts = Object.entries(delivery).map(([ch, info]) => {
    if (!info.configured) return `<span style="color:var(--muted)">${escHtml(ch)}: chưa cấu hình</span>`;
    if (info.sent) return `<span class="pos">${escHtml(ch)}: ✔ đã gửi</span>`;
    return `<span class="neg">${escHtml(ch)}: ✖ ${escHtml(info.error || 'lỗi')}</span>`;
  });
  box.innerHTML = `<b>Kết quả bắn thử (${escHtml((d.alert||{}).created_at || '')}):</b> ` + (parts.length ? parts.join(' | ') : 'Đã lưu SQLite');
  loadAlerts();
}

window.addEventListener('resize', () => {
  syncStickyHeaderOffset();
  if (viewModeOverride === null) {
    renderRadarTable();
    renderAlertsView();
  }
});

function syncStickyHeaderOffset() {
  const hdr = document.getElementById('app-header');
  if (hdr) {
    document.documentElement.style.setProperty('--header-offset', hdr.offsetHeight + 'px');
  }
}
if (typeof ResizeObserver !== 'undefined') {
  const hdrEl = document.getElementById('app-header');
  if (hdrEl) new ResizeObserver(syncStickyHeaderOffset).observe(hdrEl);
}
syncStickyHeaderOffset();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then((reg) => {
    swRegistration = reg;
    reg.update().catch(() => {});
  }).catch(() => {});
  navigator.serviceWorker.addEventListener('message', (event) => {
    if (event.data && event.data.type === 'OPEN_SYMBOL' && event.data.symbol) {
      openStock(event.data.symbol);
    }
  });
}

updateSoundButton();
updatePushButton();
const scopeSel = document.getElementById('alert-scope-filter');
if (scopeSel) scopeSel.value = getAlertScope();
connectSignalStream();
</script>
</body>
</html>
"""

app = Starlette(
    routes=[
        Route("/", index_page),
        Route("/manifest.webmanifest", manifest_webmanifest),
        Route("/icon.svg", icon_svg),
        Route("/sw.js", service_worker_js),
        Route("/api/stream", api_stream),
        Route("/api/stream/status", api_stream_status),
        Route("/api/scan", api_scan),
        Route("/api/stock/{symbol}", api_stock_detail),
        Route("/api/analysis/bottoms", api_bottoms),
        Route("/api/analysis/uptrends", api_uptrends),
        Route("/api/backtest", api_backtest),
        Route("/api/independent-backtest", api_independent_backtest),
        Route("/api/alerts", api_alerts),
        Route("/api/alerts/test", api_alerts_test, methods=["POST"]),
        Route("/api/channels", api_channels),
        Route("/api/news", api_news),
        Route("/api/channels/zalo-discover", api_zalo_discover, methods=["POST"]),
        Route("/api/tunnel/status", api_tunnel_status),
        Route("/api/tunnel/config", api_tunnel_config, methods=["POST"]),
    ],
    lifespan=_app_lifespan,
)
