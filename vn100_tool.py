"""CLI entrypoint for VN100 Historical Bottom/Uptrend Analysis & Real-Time Radar."""

from __future__ import annotations

import logging
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

import click
import uvicorn
from dotenv import load_dotenv

from vn100.config import BASE_DIR, DATA_DIR, OUTPUTS_DIR
from vn100.web_app import (
    find_tunnel_binary,
    get_tunnel_status,
    resolve_tunnel_plan,
    upsert_env_file,
)
from vn100.data_fetcher import sync_all_data
from vn100.events_analyzer import (
    analyze_historical_bottoms,
    analyze_historical_uptrends,
    compute_expost_outcomes,
)
from vn100.independent_backtest import AuditConfig, SIGNAL_TYPES, run_independent_audit
from vn100.indicators import build_full_feature_panel
from vn100.notifier import discover_zalo_chat_id
from vn100.realtime_scanner import AlertManager, print_scan_summary, run_realtime_scan
from vn100.scoring_model import run_oos_backtest, train_hybrid_models

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@click.group()
def cli() -> None:
    """VN100 Bottom & Uptrend Research + Real-Time Alert Tool (2020-2026)."""


@cli.command()
@click.option("--force", is_flag=True, help="Re-download full history instead of incremental update.")
@click.option("--daily-only", is_flag=True, help="Chi dong bo gia, chi so va vi mo (bo qua BCTC/su kien).")
def sync(force: bool, daily_only: bool) -> None:
    """1. Tai du lieu lich su VN100 (2020-2026): Gia, Dong tien, BCTC, Vi mo, Su kien."""
    res = sync_all_data(force=force, daily_only=daily_only)
    if daily_only:
        click.echo(
            f"Sync daily-only hoan tat: {res['universe'].shape[0]} ma VN100 | "
            f"{len(res['stocks']):,} dong giao dich ngay | "
            f"{len(res['indices']):,} chi so | {len(res['macro']):,} vi mo."
        )
    else:
        click.echo(
            f"Sync hoan tat: {res['universe'].shape[0]} ma VN100 | "
            f"{len(res['stocks']):,} dong giao dich ngay | "
            f"{len(res['fundamentals']):,} quy BCTC | "
            f"{len(res['events']):,} su kien."
        )


@cli.command()
def analyze() -> None:
    """2 & 3. Tinh chi so, phan tich lich su Day & Uptrend, huan luyen model & Backtest."""
    panel = build_full_feature_panel(save=True)
    panel_fwd = compute_expost_outcomes(panel)

    bot_res = analyze_historical_bottoms(panel_fwd, save=True)
    up_res = analyze_historical_uptrends(panel_fwd, bottoms_df=bot_res["bottoms"], save=True)

    bundle = train_hybrid_models(panel_fwd, bottoms_df=bot_res["bottoms"], split_date="2024-12-31")
    bt_res = run_oos_backtest(panel_fwd, bundle, save=True)

    bs = bot_res["summary"]
    us = up_res["summary"]
    click.echo(
        f"\n[DAY 2020-2026] {bs['total_bottoms']} diem day ({bs['major_bottoms']} day lon) | "
        f"Hoi TB T+60: +{bs['median_fwd_ret_60d']:.1f}%"
    )
    click.echo(
        f"[UPTREND 2020-2026] {us['total_triggers']} diem kich hoat -> {us['true_uptrends']} Uptrend that "
        f"({us['win_rate_pct']:.1f}%) | Tre sau day: {us['median_sessions_after_bottom']:.0f} phien"
    )
    click.echo(
        f"[OOS MODEL 2025-2026] AUC Bottom={bundle['oos_bottom_auc']:.3f} | "
        f"AUC Uptrend={bundle['oos_uptrend_auc']:.3f} | "
        f"Strategies={[ (s['strategy'], s['n_trades'], round(s['win_rate_pct'],1), s['profit_factor']) for s in bt_res['summary']['strategies'] ]}"
    )


@cli.command(name="sync-news")
@click.option("--multisource", is_flag=True, help="Lam day corporate_events.parquet tu nhieu trang tin (VNDirect, VietnamBiz, DTCK, VnExpress, VCI).")
@click.option("--with-vci", is_flag=True, help="Dong bo them Vietcap AI News (nhe nhang 2 luong).")
@click.option("--force-vci", is_flag=True, help="Tai lai toan bo Vietcap AI News.")
def sync_news(multisource: bool, with_vci: bool, force_vci: bool) -> None:
    """Cap nhat tin tuc tai chinh da nguon (7 trang RSS + tuy chon lich su da nguon / Vietcap AI)."""
    from vn100.news_fetcher import fetch_live_rss_news, sync_market_news, sync_primary_multisource_news

    rss_df, pulse = fetch_live_rss_news(timeout=5.0, save_cache=True)
    click.echo(
        f"[RSS LIVE] {len(rss_df)} bai tu {len(pulse['sources_ok'])} nguon ({', '.join(pulse['sources_ok'])}) | "
        f"Tam ly: {pulse['mood_label']} ({pulse['avg_score']}/10) | "
        f"Stress/Tailwind: {pulse['macro_stress_cnt']}/{pulse['macro_tailwind_cnt']} | "
        f"Ma duoc nhac: {len(pulse['symbol_hits'])}"
    )
    if with_vci or force_vci:
        df_m = sync_market_news(force=force_vci, max_workers=2, page_delay=0.25)
        click.echo(f"[VCI AI NEWS] {len(df_m):,} bai | {df_m['symbol'].nunique() if not df_m.empty else 0} ma.")
    if multisource:
        df_all = sync_primary_multisource_news(max_workers=5)
        click.echo(
            f"[MULTI-SOURCE] {len(df_all):,} bai | {df_all['symbol'].nunique() if not df_all.empty else 0} ma | "
            f"{df_all['source'].nunique() if 'source' in df_all.columns else 1} nguon."
        )


@cli.command()
@click.option("--top", default=25, show_default=True, help="So ma top hien thi.")
@click.option("--no-alert", is_flag=True, help="Chi quet va in bang, khong luu/gui canh bao.")
def scan(top: int, no_alert: bool) -> None:
    """4. Quet real-time VN100 tu SSI iBoard va phat canh bao Day / Uptrend."""
    res = run_realtime_scan(save_outputs=True, dispatch_alerts=not no_alert)
    print_scan_summary(res, top=top)
    if res["new_alerts"]:
        click.echo(f"\n>>> Da ghi nhan {len(res['new_alerts'])} canh bao moi vao data/alerts.db.")


@cli.command()
@click.option("--interval", default=60, show_default=True, help="Chu ky quet (giay).")
@click.option("--top", default=15, show_default=True, help="So ma top hien thi moi chu ky.")
def watch(interval: int, top: int) -> None:
    """Theo doi real-time lien tuc va ban canh bao khi co ma dat nguong."""
    click.echo(f"Dang chay che do giam sat real-time VN100 (chu ky {interval}s). Nhan Ctrl+C de dung.")
    while True:
        try:
            res = run_realtime_scan(save_outputs=True, dispatch_alerts=True)
            print_scan_summary(res, top=top)
            if res["new_alerts"]:
                click.echo(f"!!! CANH BAO MOI: {[ (a['symbol'], a['signal_type']) for a in res['new_alerts'] ]}")
        except KeyboardInterrupt:
            break
        except Exception as exc:
            logging.exception("Loi trong chu ky watch: %s", exc)
        time.sleep(interval)


def _detect_lan_ipv4() -> str:
    """Detect the primary LAN IPv4 address for mobile Wi-Fi access."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


_TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


def find_cloudflared_binary() -> str | None:
    """Locate cloudflared executable from PATH or standard Windows install directories."""
    return find_tunnel_binary("cloudflared")


def extract_trycloudflare_url(text: str) -> str | None:
    """Extract https://*.trycloudflare.com URL from cloudflared output line."""
    m = _TRYCLOUDFLARE_RE.search(text or "")
    return m.group(0) if m else None


def build_tunnel_command(
    mode: str,
    port: int,
    env: Mapping[str, str] | None = None,
) -> tuple[list[str], dict[str, str], str | None]:
    """Build subprocess command, extra env, and expected public URL for a tunnel mode."""
    src = env if env is not None else os.environ
    norm_mode = (mode or "quick").strip().lower()
    if norm_mode == "cloudflare-named":
        cf_bin = find_tunnel_binary("cloudflared")
        cf_tok = (src.get("CLOUDFLARE_TUNNEL_TOKEN") or "").strip()
        pub_url = (src.get("PUBLIC_DASHBOARD_URL") or "").strip() or None
        if not cf_bin or not cf_tok:
            raise ValueError("Missing cloudflared binary or CLOUDFLARE_TUNNEL_TOKEN")
        return [cf_bin, "tunnel", "--no-autoupdate", "run", "--token", cf_tok], {}, pub_url

    if norm_mode == "ngrok-static":
        ng_bin = find_tunnel_binary("ngrok")
        ng_tok = (src.get("NGROK_AUTHTOKEN") or "").strip()
        ng_dom = (src.get("NGROK_DOMAIN") or "").strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        if not ng_bin or not ng_tok or not ng_dom:
            raise ValueError("Missing ngrok binary, NGROK_AUTHTOKEN, or NGROK_DOMAIN")
        return [ng_bin, "http", f"--url={ng_dom}", str(port)], {"NGROK_AUTHTOKEN": ng_tok}, f"https://{ng_dom}"

    if norm_mode == "tailscale-funnel":
        ts_bin = find_tunnel_binary("tailscale")
        if not ts_bin:
            raise ValueError("Missing tailscale binary")
        plan = resolve_tunnel_plan("tailscale-funnel", env=src)
        return [ts_bin, "funnel", str(port)], {}, plan.get("public_url")

    cf_bin = find_tunnel_binary("cloudflared")
    if not cf_bin:
        raise ValueError("Missing cloudflared binary")
    return [cf_bin, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"], {}, None


def start_permanent_tunnel(
    port: int,
    tunnel_mode: str = "auto",
    timeout_sec: float = 20.0,
    env: Mapping[str, str] | None = None,
) -> tuple[subprocess.Popen[str] | None, str | None, str, str | None]:
    """Start a permanent tunnel (Cloudflare Named / Tailscale Funnel / Ngrok Static) or fallback Quick Tunnel.

    Returns (process, public_url, resolved_mode, error_message).
    """
    src = env if env is not None else os.environ
    plan = resolve_tunnel_plan(tunnel_mode, env=src)
    resolved_mode = plan["mode"]
    if resolved_mode == "quick":
        proc, url, err = start_cloudflared_tunnel(port, timeout_sec=timeout_sec)
        return proc, url, "quick", err

    if not plan["ready"]:
        return None, None, resolved_mode, f"Thieu cau hinh cho {resolved_mode}: {', '.join(plan['missing'])}"

    cmd, extra_env, expected_url = build_tunnel_command(resolved_mode, port, env=src)
    proc_env = os.environ.copy()
    proc_env.update(extra_env)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=proc_env,
    )
    recent_lines: list[str] = []

    def _drain() -> None:
        if proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                clean = line.strip()
                if clean:
                    recent_lines.append(clean)
                    if len(recent_lines) > 25:
                        recent_lines.pop(0)
        except Exception:
            pass

    threading.Thread(target=_drain, daemon=True).start()
    time.sleep(1.8)
    if proc.poll() is not None:
        tail = " | ".join(recent_lines[-3:]) if recent_lines else f"exit code {proc.returncode}"
        return None, None, resolved_mode, f"{resolved_mode} thoat som: {tail}"

    return proc, expected_url, resolved_mode, None


def start_cloudflared_tunnel(
    port: int, timeout_sec: float = 20.0
) -> tuple[subprocess.Popen[str] | None, str | None, str | None]:
    """Start a Cloudflare Quick Tunnel pointing to http://127.0.0.1:<port>.

    Returns (process, public_url, error_message).
    """
    binary = find_cloudflared_binary()
    if not binary:
        return None, None, "Chưa cài `cloudflared` (chạy `winget install Cloudflare.cloudflared`)."

    cmd = [binary, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    url_holder: dict[str, str | None] = {"url": None}
    recent_lines: list[str] = []
    ready_evt = threading.Event()

    def _reader() -> None:
        if proc.stdout is None:
            ready_evt.set()
            return
        try:
            for line in proc.stdout:
                clean = line.strip()
                if clean:
                    recent_lines.append(clean)
                    if len(recent_lines) > 25:
                        recent_lines.pop(0)
                if not url_holder["url"]:
                    u = extract_trycloudflare_url(clean)
                    if u:
                        url_holder["url"] = u
                        ready_evt.set()
        except Exception:
            pass
        finally:
            ready_evt.set()

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    ready_evt.wait(timeout=timeout_sec)

    if url_holder["url"]:
        return proc, url_holder["url"], None

    if proc.poll() is not None:
        tail = " | ".join(recent_lines[-3:]) if recent_lines else f"exit code {proc.returncode}"
        return None, None, f"cloudflared thoát sớm: {tail}"

    proc.terminate()
    return None, None, f"Quá thời gian {timeout_sec:.0f}s chờ URL trycloudflare.com."


@cli.command(name="audit-backtest")
@click.option("--start", "start_date", default="2025-01-01", show_default=True)
@click.option("--end", "end_date", default="2026-10-15", show_default=True)
@click.option("--exec-mode", default="next_open", show_default=True)
@click.option("--exit-mode", default="trade_plan_trailing", show_default=True)
@click.option("--save-baseline", is_flag=True, default=False)
@click.option("--compare-baseline/--no-compare-baseline", default=True, show_default=True)
def audit_backtest(
    start_date: str,
    end_date: str,
    exec_mode: str,
    exit_mode: str,
    save_baseline: bool,
    compare_baseline: bool,
) -> None:
    """Chay kiem toan backtest doc lap chuan HOSE T+2.5 (500M VND, gap/tran/san)."""
    cfg = AuditConfig(
        start_date=start_date,
        end_date=end_date,
        exec_mode=exec_mode,
        exit_mode=exit_mode,
    )
    summary = run_independent_audit(
        config=cfg,
        save=True,
        save_as_baseline=save_baseline,
        compare_baseline=compare_baseline,
    )
    p = summary["portfolio"]
    click.echo(
        f"\n[KIEM TOAN DOC LAP {cfg.start_date}..{cfg.end_date} | {cfg.exec_mode}/{cfg.exit_mode}]\n"
        f"Danh muc 500M VND -> Final NAV: {p['final_nav']:,.0f} VND ({p['total_return_pct']:+.2f}%) | "
        f"MaxDD: {p['max_drawdown_pct']:.2f}% | Sharpe: {p['sharpe']:.2f} | "
        f"Trades: {p['n_trades']} (Win {p['win_rate_pct']:.1f}%, PF {p['profit_factor']:.2f}) | "
        f"VN-Index: {p['vnindex_return_pct']:+.2f}%"
    )
    for sig in SIGNAL_TYPES:
        s = summary["signal_audit"].get(sig, {})
        click.echo(
            f"  - {sig:20s}: raw={s.get('raw_count', 0):4d} ({s.get('signals_per_day', 0):.2f}/ngay) | "
            f"exec={s.get('executed_trades', 0):4d} | Win={s.get('win_rate_pct', 0):.1f}% | "
            f"Mean={s.get('mean_net_pct', 0):+.2f}% | PF={s.get('profit_factor', 0):.2f}"
        )
    click.echo(f"Da luu ket qua tai: {OUTPUTS_DIR / 'independent_backtest_summary.json'}")


@cli.command(name="discover-zalo")
def discover_zalo() -> None:
    """Huong dan lay ZALO_CHAT_ID tu Zalo Bot Platform (getUpdates)."""
    click.echo("Huong dan thiet lap Zalo Bot:")
    click.echo("  1. Tao bot tai Zalo Bot Manager va dan ZALO_BOT_TOKEN vao file .env.")
    click.echo("  2. Mo Zalo tren dien thoai, tim bot cua ban va nhan 1 tin bat ky (VD: 'hi').")
    click.echo("  3. Chay lenh nay de tu dong do chat_id.\n")
    res = discover_zalo_chat_id()
    if res.get("ok"):
        click.echo(f"[OK] {res['message']}")
        click.echo(f"Them dong sau vao .env:\nZALO_CHAT_ID={res['chat_id']}")
    else:
        click.echo(f"[CHUA TIM THAY] {res.get('message')}")


@cli.command(name="setup-url")
@click.option(
    "--mode",
    "tunnel_mode",
    type=click.Choice(["cloudflare-named", "ngrok-static", "tailscale-funnel"], case_sensitive=False),
    default=None,
    help="Chon phuong an URL co dinh muon cau hinh.",
)
@click.option("--cf-token", default="", help="Cloudflare Named Tunnel Token.")
@click.option("--public-url", default="", help="URL co dinh (VD: https://radar.tenban.id.vn).")
@click.option("--ngrok-token", default="", help="Ngrok Authtoken (mien phi 0d).")
@click.option("--ngrok-domain", default="", help="Ngrok Free Static Domain (VD: vn100.ngrok-free.app).")
@click.option("--create-startup", is_flag=True, help="Tao shortcut tu dong chay khi khoi dong Windows.")
@click.option("--non-interactive", is_flag=True, help="Khong hoi nhap tu ban phim.")
def setup_url(
    tunnel_mode: str | None,
    cf_token: str,
    public_url: str,
    ngrok_token: str,
    ngrok_domain: str,
    create_startup: bool,
    non_interactive: bool,
) -> None:
    """Kiem tra cong cu tunnel va cau hinh URL co dinh dai han vao .env."""
    load_dotenv(override=False)
    st = get_tunnel_status()
    click.echo("=== TRANG THAI CONG CU URL CO DINH ===")
    for name, info in st["binaries"].items():
        click.echo(f"  - {name:12s}: {'DA CAI' if info['installed'] else 'CHUA CAI'}")
    click.echo(f"  - Che do uu tien hien tai: {st['active_mode']} | Public URL: {st.get('public_url') or 'Chua dat'}")

    updates: dict[str, str] = {}
    if cf_token.strip():
        updates["CLOUDFLARE_TUNNEL_TOKEN"] = cf_token.strip()
    if public_url.strip():
        updates["PUBLIC_DASHBOARD_URL"] = public_url.strip()
    if ngrok_token.strip():
        updates["NGROK_AUTHTOKEN"] = ngrok_token.strip()
    if ngrok_domain.strip():
        dom = ngrok_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        updates["NGROK_DOMAIN"] = dom
        if "PUBLIC_DASHBOARD_URL" not in updates:
            updates["PUBLIC_DASHBOARD_URL"] = f"https://{dom}"

    if not non_interactive and not updates:
        chosen = tunnel_mode
        if not chosen:
            click.echo("\nChon phuong an URL co dinh (hoac Enter de bo qua):")
            click.echo("  1) ngrok-static     (0d vinh vien, 1 domain tinh mien phi)")
            click.echo("  2) cloudflare-named (0d ha tang, can ten mien rieng VD .id.vn)")
            click.echo("  3) tailscale-funnel (0d vinh vien, dang nhap app Tailscale)")
            raw_choice = click.prompt("Nhap so [1/2/3] hoac Enter de bo qua", default="", show_default=False).strip()
            chosen = {"1": "ngrok-static", "2": "cloudflare-named", "3": "tailscale-funnel"}.get(raw_choice)

        if chosen == "ngrok-static":
            tok = click.prompt("NGROK_AUTHTOKEN", default="", hide_input=True, show_default=False).strip()
            dom = click.prompt("NGROK_DOMAIN (VD: vn100-radar.ngrok-free.app)", default="", show_default=False).strip()
            if tok:
                updates["NGROK_AUTHTOKEN"] = tok
            if dom:
                dom = dom.removeprefix("https://").removeprefix("http://").rstrip("/")
                updates["NGROK_DOMAIN"] = dom
                updates["PUBLIC_DASHBOARD_URL"] = f"https://{dom}"
        elif chosen == "cloudflare-named":
            tok = click.prompt("CLOUDFLARE_TUNNEL_TOKEN", default="", hide_input=True, show_default=False).strip()
            url = click.prompt("PUBLIC_DASHBOARD_URL (VD: https://radar.tenban.id.vn)", default="", show_default=False).strip()
            if tok:
                updates["CLOUDFLARE_TUNNEL_TOKEN"] = tok
            if url:
                updates["PUBLIC_DASHBOARD_URL"] = url
        elif chosen == "tailscale-funnel":
            ts_url = st["providers"]["tailscale_funnel"].get("dns_url")
            if ts_url:
                updates["PUBLIC_DASHBOARD_URL"] = ts_url
                click.echo(f"Da phat hien Tailscale DNS URL: {ts_url}")
            else:
                click.echo("Hay dang nhap app Tailscale va bat HTTPS/Funnel trong Admin Console truoc.")

    if updates:
        saved = upsert_env_file(updates, env_path=BASE_DIR / ".env")
        click.echo(f"\n[OK] Da luu {', '.join(saved)} vao {BASE_DIR / '.env'}")
        click.echo("Chay ngay: `python vn100_tool.py serve --permanent` hoac click dup `start_permanent_radar.bat`.")

    if create_startup:
        startup_dir = Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        if startup_dir.exists():
            bat_path = BASE_DIR / "start_permanent_radar.bat"
            cmd_file = startup_dir / "VN100RadarPermanent.cmd"
            cmd_file.write_text(f'@echo off\nstart "" "{bat_path}"\n', encoding="utf-8")
            click.echo(f"[OK] Da tao Startup launcher tai: {cmd_file}")
        else:
            click.echo("Khong tim thay thu muc Windows Startup.")


@cli.command()
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8000, show_default=True)
@click.option("--mobile", is_flag=True, help="Mo rong 0.0.0.0 de truy cap tu dien thoai qua Wi-Fi / Tunnel.")
@click.option("--public", is_flag=True, help="Tu dong mo Cloudflare Quick Tunnel (https://*.trycloudflare.com) truy cap 4G/5G.")
@click.option("--permanent", is_flag=True, help="Mo URL co dinh dai han (Cloudflare Named / Tailscale Funnel / Ngrok Static, fallback Quick Tunnel).")
@click.option(
    "--tunnel-mode",
    type=click.Choice(["auto", "cloudflare-named", "tailscale-funnel", "ngrok-static", "quick"], case_sensitive=False),
    default="auto",
    show_default=True,
    help="Chon che do tunnel khi dung --permanent hoac --public.",
)
def serve(host: str, port: int, mobile: bool, public: bool, permanent: bool, tunnel_mode: str) -> None:
    """Khoi dong giao dien Web Dashboard VN100 tai http://127.0.0.1:8000."""
    load_dotenv(override=False)
    if not (DATA_DIR / "feature_panel_2020_2026.parquet").exists():
        click.echo("Canh bao: Chua thay feature_panel_2020_2026.parquet. Hay chay `python vn100_tool.py pipeline` truoc.")
    use_tunnel = public or permanent
    bind_host = "0.0.0.0" if (mobile or use_tunnel) else host
    lan_ip = _detect_lan_ipv4()
    if mobile or use_tunnel or bind_host == "0.0.0.0":
        click.echo(f"Mo tren dien thoai cung Wi-Fi: http://{lan_ip}:{port}")

    tunnel_proc: subprocess.Popen[str] | None = None
    if use_tunnel:
        req_mode = tunnel_mode if permanent else ("quick" if tunnel_mode == "auto" else tunnel_mode)
        click.echo(f"Dang khoi tao Tunnel ({req_mode})...")
        tunnel_proc, public_url, resolved_mode, err = start_permanent_tunnel(port, tunnel_mode=req_mode)
        if err is None:
            if public_url and not os.getenv("PUBLIC_DASHBOARD_URL"):
                os.environ["PUBLIC_DASHBOARD_URL"] = public_url
            eff_url = public_url or os.getenv("PUBLIC_DASHBOARD_URL") or f"http://{lan_ip}:{port}"
            qr_link = f"https://api.qrserver.com/v1/create-qr-code/?size=240x240&data={quote(eff_url, safe='')}"
            click.echo("\n" + "=" * 68)
            click.echo(f"  TUNNEL MODE:        {resolved_mode}")
            click.echo(f"  PUBLIC URL (4G/5G): {eff_url}")
            click.echo(f"  QR Code de quet:    {qr_link}")
            click.echo("  Goi y PWA: Mo URL tren Safari/Chrome -> Add to Home Screen")
            if resolved_mode == "quick":
                click.echo("  [LUU Y] Day la Quick Tunnel tam thoi. De co URL CO DINH vinh vien 0d:")
                click.echo("          Chay `python vn100_tool.py setup-url` (xem docs/PERMANENT_URL_GUIDE.md).")
            click.echo("=" * 68 + "\n")
        else:
            click.echo(f"[CANH BAO] Khong mo duoc Tunnel ({resolved_mode}): {err}")
            click.echo(
                f"Fallback: dung Wi-Fi LAN http://{lan_ip}:{port}, hoac chay `python vn100_tool.py setup-url`."
            )
    elif mobile or bind_host == "0.0.0.0":
        click.echo(
            "Truy cap tu xa 4G/5G (URL co dinh): chay `python vn100_tool.py serve --permanent` "
            "(hoac `python vn100_tool.py serve --public` cho URL tam thoi)."
        )

    try:
        uvicorn.run("vn100.web_app:app", host=bind_host, port=port, log_level="info")
    finally:
        if tunnel_proc is not None and tunnel_proc.poll() is None:
            tunnel_proc.terminate()
            try:
                tunnel_proc.wait(timeout=5)
            except Exception:
                tunnel_proc.kill()


_HF_ALLOW_PATTERNS = [
    "Dockerfile",
    ".dockerignore",
    "requirements.txt",
    "vn100_tool.py",
    "backtest_audit.py",
    "vn100/**",
    "data/*.parquet",
    "outputs/**",
]

_HF_IGNORE_PATTERNS = [
    "data/raw_stocks/**",
    "data/alerts.db*",
    ".env*",
    "graphify-out/**",
    "tests/**",
    "**/__pycache__/**",
    "**/*.pyc",
    "**/*.pyo",
    ".git/**",
    ".venv/**",
    "venv/**",
    "scratch_*",
    "*.log",
]


def build_hf_space_readme(title: str = "VN100 Bottom & Uptrend Radar") -> str:
    """Build README.md with Hugging Face Docker Space YAML frontmatter."""
    return (
        "---\n"
        f"title: {title}\n"
        "emoji: 📡\n"
        "colorFrom: blue\n"
        "colorTo: green\n"
        "sdk: docker\n"
        "app_port: 7860\n"
        "pinned: false\n"
        "---\n\n"
        "# VN100 Bottom & Uptrend Radar\n\n"
        "Real-time VN100 stock signal dashboard with 6-tier signals (Uptrend & Bottom), "
        "HOSE T+2.5 independent backtest, and SSE live stream.\n"
    )


def deploy_to_huggingface(
    token: str,
    space: str = "vn100-radar",
    wait: bool = True,
    private: bool = False,
    poll_interval: float = 8.0,
    timeout_sec: float = 360.0,
) -> dict[str, Any]:
    """Create/update a Docker Space on Hugging Face Spaces and optionally wait until RUNNING."""
    from huggingface_hub import HfApi

    clean_tok = (token or "").strip()
    if not clean_tok:
        raise ValueError("Thieu Hugging Face token (--token hoac HF_TOKEN).")

    api = HfApi(token=clean_tok)
    clean_space = (space or "vn100-radar").strip().strip("/")
    if "/" in clean_space:
        repo_id = clean_space
    else:
        who = api.whoami(token=clean_tok)
        username = (who.get("name") or who.get("fullname") or "").strip()
        if not username:
            raise RuntimeError("Khong lay duoc username tu HfApi.whoami().")
        repo_id = f"{username}/{clean_space}"

    subdomain = repo_id.replace("/", "-").replace("_", "-").lower()
    app_url = f"https://{subdomain}.hf.space"
    space_url = f"https://huggingface.co/spaces/{repo_id}"

    api.create_repo(
        repo_id=repo_id,
        repo_type="space",
        space_sdk="docker",
        private=private,
        exist_ok=True,
    )
    api.add_space_variable(repo_id=repo_id, key="PUBLIC_DASHBOARD_URL", value=app_url)
    api.upload_file(
        path_or_fileobj=build_hf_space_readme().encode("utf-8"),
        path_in_repo="README.md",
        repo_id=repo_id,
        repo_type="space",
        commit_message="Configure Space Docker README frontmatter",
    )
    api.upload_folder(
        repo_id=repo_id,
        folder_path=str(BASE_DIR),
        repo_type="space",
        allow_patterns=_HF_ALLOW_PATTERNS,
        ignore_patterns=_HF_IGNORE_PATTERNS,
        commit_message="Deploy VN100 Radar app, data, and models",
    )

    stage = "BUILDING"
    if wait:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            rt = api.get_space_runtime(repo_id=repo_id)
            stage = str(getattr(rt, "stage", "") or "")
            if stage == "RUNNING":
                break
            if stage in ("BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "STOPPED"):
                raw = getattr(rt, "raw", None)
                raise RuntimeError(f"HF Space build/runtime failed (stage={stage}): {raw}")
            time.sleep(poll_interval)
    else:
        rt = api.get_space_runtime(repo_id=repo_id)
        stage = str(getattr(rt, "stage", "") or "BUILDING")

    return {
        "repo_id": repo_id,
        "space_url": space_url,
        "app_url": app_url,
        "stage": stage,
    }


@cli.command(name="deploy-hf")
@click.option("--token", envvar="HF_TOKEN", required=True, help="Hugging Face Access Token (quyen Write).")
@click.option("--space", default="vn100-radar", show_default=True, help="Ten Space (<user/vn100-radar> hoac <vn100-radar>).")
@click.option("--wait/--no-wait", default=True, show_default=True, help="Cho build xong toi trang thai RUNNING.")
@click.option("--private", is_flag=True, default=False, help="Tao Space o che do Private.")
def deploy_hf(token: str, space: str, wait: bool, private: bool) -> None:
    """Tu dong tao va deploy VN100 Radar len Hugging Face Spaces (Docker 24/7 mien phi)."""
    click.echo(f"Dang trien khai len Hugging Face Spaces ({space})...")
    res = deploy_to_huggingface(token=token, space=space, wait=wait, private=private)
    click.echo("\n" + "=" * 68)
    click.echo(f"  HF Space Repo: {res['repo_id']} ({res['stage']})")
    click.echo(f"  Space Manage:  {res['space_url']}")
    click.echo(f"  PUBLIC URL:    {res['app_url']}")
    click.echo("=" * 68)


@cli.command(name="test-alert")
def test_alert() -> None:
    """Gui va luu thu 1 canh bao de kiem tra SQLite / Zalo / Telegram / Ntfy / Webhook."""
    sample = AlertManager().send_test_alert()
    delivery = sample.get("delivery") or {}
    click.echo(f"Da ghi nhan test alert: {sample['symbol']} ({sample['created_at']})")
    for ch, info in delivery.items():
        if not info.get("configured"):
            status = "CHUA CAU HINH"
        elif info.get("sent"):
            status = "THANH CONG"
        else:
            status = f"LOI: {info.get('error')}"
        click.echo(f"  - {ch:10s}: {status}")


@cli.command()
@click.option("--force", is_flag=True)
def pipeline(force: bool) -> None:
    """Chay tron bo: sync -> analyze -> scan."""
    ctx = click.get_current_context()
    ctx.invoke(sync, force=force)
    ctx.invoke(analyze)
    ctx.invoke(scan, top=25, no_alert=False)


if __name__ == "__main__":
    cli()
