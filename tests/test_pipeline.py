"""Automated verification tests for zero look-ahead, unit parity, intraday scaling, cycles, and API."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import httpx

import numpy as np
import pandas as pd
from starlette.testclient import TestClient

from vn100.config import DATA_DIR, ICT_TZ, OUTPUTS_DIR
from vn100.indicators import (
    attach_breadth_macro_events,
    attach_fundamentals_pit,
    compute_stock_technicals_and_flow,
)
from vn100.realtime_scanner import (
    AlertManager,
    _apply_live_microstructure_and_signals,
    compute_intraday_volume_projection,
    fetch_realtime_vn100_snapshot,
    merge_live_snapshot_onto_history,
)
from vn100.scoring_model import compute_trade_plan, score_dataframe
from vn100.web_app import (
    _SCAN_EXPORT_COLS,
    SignalStreamHub,
    app,
    get_hose_session_status,
    resolve_tunnel_plan,
    stream_hub,
    upsert_env_file,
)
from vn100_tool import (
    build_hf_space_readme,
    build_tunnel_command,
    deploy_to_huggingface,
    extract_trycloudflare_url,
    find_cloudflared_binary,
    start_cloudflared_tunnel,
)


class TestVN100Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.stocks_path = DATA_DIR / "daily_stocks.parquet"
        cls.fund_path = DATA_DIR / "fundamentals.parquet"
        cls.idx_path = DATA_DIR / "daily_indices.parquet"
        cls.macro_path = DATA_DIR / "macro_daily.parquet"
        if not cls.stocks_path.exists():
            raise unittest.SkipTest("Run `python vn100_tool.py pipeline` before running tests.")
        cls.stocks = pd.read_parquet(cls.stocks_path)
        cls.fund = pd.read_parquet(cls.fund_path)
        cls.indices = pd.read_parquet(cls.idx_path)
        cls.macro = pd.read_parquet(cls.macro_path)

    def test_01_zero_lookahead_bias(self) -> None:
        """Corrupting future prices (> t=250) and future fundamentals must NOT alter features or scores at t=250."""
        fpt = self.stocks[self.stocks["symbol"] == "FPT"].sort_values("date").head(400).copy().reset_index(drop=True)
        fpt_fund = self.fund[self.fund["symbol"] == "FPT"].copy()

        def _pipeline(df_px: pd.DataFrame, df_fn: pd.DataFrame) -> pd.Series:
            t_df = compute_stock_technicals_and_flow(df_px)
            t_df = attach_fundamentals_pit(t_df, df_fn)
            t_df = attach_breadth_macro_events(t_df, self.indices, self.macro)
            scored = score_dataframe(t_df)
            return scored.iloc[250]

        base_row = _pipeline(fpt, fpt_fund)

        # Corrupt all rows strictly AFTER index 250
        cutoff_dt = pd.to_datetime(fpt.loc[250, "date"])
        fpt_corrupt = fpt.copy()
        fut_mask = pd.to_datetime(fpt_corrupt["date"]) > cutoff_dt
        for c in ("open", "high", "low", "close", "open_raw", "high_raw", "low_raw", "close_raw", "volume", "foreign_net_val"):
            if c in fpt_corrupt.columns:
                fpt_corrupt.loc[fut_mask, c] = fpt_corrupt.loc[fut_mask, c] * 10.0

        fund_corrupt = fpt_fund.copy()
        fut_f = pd.to_datetime(fund_corrupt["available_date"]) > cutoff_dt
        fund_corrupt.loc[fut_f, "ttm_profit"] = fund_corrupt.loc[fut_f, "ttm_profit"] * 0.1
        fund_corrupt.loc[fut_f, "roe_pct"] = 99.0

        corrupt_row = _pipeline(fpt_corrupt, fund_corrupt)

        check_cols = [
            "rsi_14", "sma_20", "sma_200", "macd_hist", "atr_14", "bb_pct_b",
            "vol_ratio_20d", "mfi_14", "cmf_20", "obv", "foreign_net_val_5d",
            "pe_pit", "pb_pit", "pe_pct_rank_3y", "roe_pct",
            "bottom_score", "uptrend_score",
        ]
        for col in check_cols:
            v1, v2 = base_row[col], corrupt_row[col]
            if pd.isna(v1) and pd.isna(v2):
                continue
            self.assertAlmostEqual(float(v1), float(v2), places=6, msg=f"Look-ahead leak in {col}")

    def test_02_unit_parity_and_no_duplicate_live_merge(self) -> None:
        """Live prices must match 1-VND historical scale (<15% diff) and merging same date must not duplicate rows."""
        live = fetch_realtime_vn100_snapshot()
        self.assertGreaterEqual(len(live), 95)

        latest_hist = self.stocks.sort_values("date").groupby("symbol", as_index=False).tail(1)
        chk = pd.merge(live[["symbol", "close_raw"]], latest_hist[["symbol", "close_raw"]], on="symbol", suffixes=("_live", "_hist"))
        rel_diff = ((chk["close_raw_live"] - chk["close_raw_hist"]).abs() / chk["close_raw_hist"]).median()
        self.assertLess(rel_diff, 0.15, f"Unit mismatch detected! median rel diff={rel_diff}")

        # Merge same-day snapshot (simulate live_date == last_hist_date)
        fpt_hist = self.stocks[self.stocks["symbol"] == "FPT"].sort_values("date").tail(300).copy()
        last_dt = pd.to_datetime(fpt_hist["date"].iloc[-1]).normalize()
        fake_live = live[live["symbol"] == "FPT"].copy()
        fake_live["date"] = last_dt
        merged = merge_live_snapshot_onto_history(fpt_hist, fake_live, trailing_sessions=300)
        self.assertEqual(len(merged), len(fpt_hist), "Same-date live merge created duplicate date row!")

    def test_03_intraday_volume_projection(self) -> None:
        """At 10:00 AM ICT (60m elapsed), scale=255/60=4.25; at 15:30 ICT (outside session), scale=1.0."""
        morning = datetime(2026, 12, 4, 10, 0, 0, tzinfo=ICT_TZ)  # Friday 10:00
        proj_m, scale_m = compute_intraday_volume_projection(1_000_000.0, now_ict=morning)
        self.assertAlmostEqual(scale_m, 255.0 / 60.0, places=4)
        self.assertAlmostEqual(proj_m, 4_250_000.0, places=1)

        after_hrs = datetime(2026, 12, 4, 15, 30, 0, tzinfo=ICT_TZ)  # Friday 15:30
        proj_a, scale_a = compute_intraday_volume_projection(5_000_000.0, now_ict=after_hrs)
        self.assertAlmostEqual(scale_a, 1.0, places=6)
        self.assertAlmostEqual(proj_a, 5_000_000.0, places=1)

    def test_04_historical_cycles_detected(self) -> None:
        """Confirmed historical bottoms must capture 2020-03 & 2022-11 cycles and produce real uptrends."""
        b_df = pd.read_csv(OUTPUTS_DIR / "bottom_events_2020_2026.csv")
        u_df = pd.read_csv(OUTPUTS_DIR / "uptrend_events_2020_2026.csv")
        self.assertGreaterEqual(len(b_df), 150)
        self.assertGreaterEqual(len(u_df), 150)

        b_ym = pd.to_datetime(b_df["date"]).dt.to_period("M").astype(str)
        self.assertGreaterEqual((b_ym == "2020-03").sum(), 20, "Missing 2020-03 COVID crash bottoms")
        self.assertGreaterEqual((b_ym == "2022-11").sum(), 20, "Missing 2022-11 liquidity crisis bottoms")

    def test_05_web_app_endpoints(self) -> None:
        """Verify Starlette web dashboard and all JSON API routes return HTTP 200 with valid payloads."""
        with TestClient(app) as client:
            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            self.assertIn("VN100 Bottom", r_home.text)

            for path in ("/api/scan", "/api/stock/FPT", "/api/analysis/bottoms", "/api/analysis/uptrends", "/api/backtest", "/api/alerts"):
                resp = client.get(path)
                self.assertEqual(resp.status_code, 200, f"Endpoint {path} failed: {resp.text}")
                data = resp.json()
                self.assertIsInstance(data, dict)
                self.assertGreater(len(data), 0)

    def test_06_mobile_pwa_and_audit_endpoints(self) -> None:
        """Verify PWA assets, independent backtest API, and mobile notification channel endpoints."""
        with TestClient(app) as client:
            r_manifest = client.get("/manifest.webmanifest")
            self.assertEqual(r_manifest.status_code, 200)
            manifest = r_manifest.json()
            self.assertEqual(manifest.get("display"), "standalone")
            self.assertEqual(manifest.get("start_url"), "/")
            self.assertTrue(manifest.get("icons"))

            r_icon = client.get("/icon.svg")
            self.assertEqual(r_icon.status_code, 200)
            self.assertIn("image/svg+xml", r_icon.headers.get("content-type", ""))
            self.assertIn("<svg", r_icon.text)

            r_sw = client.get("/sw.js")
            self.assertEqual(r_sw.status_code, 200)
            self.assertIn("javascript", r_sw.headers.get("content-type", ""))
            self.assertIn("CACHE_NAME", r_sw.text)

            r_indep = client.get("/api/independent-backtest")
            self.assertEqual(r_indep.status_code, 200, r_indep.text)
            indep = r_indep.json()
            for key in ("portfolio", "signal_audit", "execution_bias_comparison", "regime_walkforward", "trades", "equity"):
                self.assertIn(key, indep)
            self.assertLessEqual(len(indep["trades"]), 200)

            r_channels = client.get("/api/channels")
            self.assertEqual(r_channels.status_code, 200)
            ch = r_channels.json()
            for name in ("zalo_bot", "telegram", "ntfy", "webhook"):
                self.assertIn(name, ch)
                self.assertIn("configured", ch[name])

    def test_07_alert_manager_delivery_and_live_microstructure(self) -> None:
        """Verify AlertManager macro/delivery contract and bounded ±4 pt live microstructure guard."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = AlertManager(db_path=Path(tmpdir) / "alerts_test.db")
            test_res = mgr.send_test_alert()
            self.assertIn("delivery", test_res)
            self.assertIn("zalo_bot", test_res["delivery"])

            sample_df = compute_trade_plan(
                pd.DataFrame(
                    [
                        {
                            "symbol": "TEST1",
                            "trading_date": "2026-12-04",
                            "close": 20000.0,
                            "close_raw": 20000.0,
                            "sma_20": 19500.0,
                            "atr_14": 500.0,
                            "low_20d_prev": 18800.0,
                            "rsi_14": 58.0,
                            "ret_1d": 1.5,
                            "ret_5d": 3.0,
                            "dist_ma20_pct": 2.5,
                            "close_pos_in_bar": 0.8,
                            "rs_20d_vs_vnindex": 2.0,
                            "mkt_pct_above_ma20": 45.0,
                            "ceiling_hit_flag": 0.0,
                            "floor_hit_flag": 0.0,
                            "active_buy_pct": 100.0,
                            "uptrend_score": 70.0,
                            "bottom_score": 40.0,
                            "action_signal": "EARLY_UPTREND",
                            "_in_up_cooldown": False,
                            "_adtv_20d_bn": 50.0,
                            "reasons": "Test signal",
                        }
                    ]
                )
            )
            adjusted = _apply_live_microstructure_and_signals(sample_df)
            self.assertAlmostEqual(float(adjusted.loc[0, "uptrend_score"]), 74.0, places=4)
            self.assertEqual(adjusted.loc[0, "action_signal"], "UPTREND_STRONG")
            self.assertEqual(adjusted.loc[0, "uptrend_tier"], "STRONG")
            adjusted["trading_date"] = "2026-12-04"
            adjusted["reasons"] = "Test signal"
            new_alerts = mgr.process_scan(adjusted, macro={"vnindex_close": 1650.0})
            self.assertEqual(len(new_alerts), 1)
            self.assertEqual(new_alerts[0]["symbol"], "TEST1")

    def test_08_sse_stream_once_status_and_hose_session(self) -> None:
        """Verify /api/stream?once=1, /api/stream/status, HOSE session states, and real-time UI markers."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "alerts_sse_test.db"
            with patch("vn100.web_app.AlertManager", lambda: AlertManager(db_path=tmp_db)):
                with TestClient(app) as client:
                    r_home = client.get("/")
                    self.assertEqual(r_home.status_code, 200)
                    self.assertIn("EventSource('/api/stream')", r_home.text)
                    self.assertIn("LIVE STREAM", r_home.text)
                    self.assertIn("ml_uptrend_prob", r_home.text)
                    self.assertIn("4 Trụ cột", r_home.text)
                    self.assertIn("serve --permanent", r_home.text)
                    self.assertIn("fund_warning", r_home.text)
                    self.assertIn("overflow-x: clip", r_home.text)
                    self.assertIn("position: sticky", r_home.text)
                    self.assertIn("--header-offset", r_home.text)
                    self.assertIn("ResizeObserver", r_home.text)
                    self.assertIn("table-layout: fixed", r_home.text)
                    self.assertIn("ACTIONABLE_ALL", r_home.text)
                    self.assertIn("UPTREND_STRONG", r_home.text)
                    self.assertIn("BOTTOM_WEAK", r_home.text)
                    self.assertIn("indep-tier-tbl", r_home.text)
                    self.assertIn("Render.com Free", r_home.text)
                    self.assertIn("HF PRO", r_home.text)
                    self.assertIn("Zalo Bot Manager", r_home.text)
                    self.assertIn("zalo-token-input", r_home.text)

                    r_sw = client.get("/sw.js")
                    self.assertEqual(r_sw.status_code, 200)
                    self.assertIn("notificationclick", r_sw.text)

                    r_status = client.get("/api/stream/status")
                    self.assertEqual(r_status.status_code, 200)
                    st = r_status.json()
                    for k in ("active_subscribers", "background_running", "scan_in_progress", "session", "intervals_sec"):
                        self.assertIn(k, st)

                    r_stream = client.get("/api/stream?once=1")
                    self.assertEqual(r_stream.status_code, 200)
                    self.assertIn("text/event-stream", r_stream.headers.get("content-type", ""))
                    self.assertIn("event: snapshot", r_stream.text)
                    data_lines = [ln[6:] for ln in r_stream.text.splitlines() if ln.startswith("data: ")]
                    self.assertTrue(data_lines, "Missing SSE data payload")
                    snap = json.loads(data_lines[0])
                    self.assertEqual(snap.get("type"), "snapshot")
                    for k in ("scan", "alerts", "session", "hub"):
                        self.assertIn(k, snap)

        # Verify HOSE session schedule logic (Mon-Fri 09:00-15:00 ICT)
        s_morn = get_hose_session_status(datetime(2026, 12, 4, 10, 0, 0, tzinfo=ICT_TZ))
        self.assertTrue(s_morn["is_trading"])
        self.assertEqual(s_morn["state"], "TRADING_MORNING")
        s_lunch = get_hose_session_status(datetime(2026, 12, 4, 12, 0, 0, tzinfo=ICT_TZ))
        self.assertFalse(s_lunch["is_trading"])
        self.assertEqual(s_lunch["state"], "LUNCH_BREAK")
        s_aft = get_hose_session_status(datetime(2026, 12, 4, 14, 0, 0, tzinfo=ICT_TZ))
        self.assertTrue(s_aft["is_trading"])
        self.assertEqual(s_aft["state"], "TRADING_AFTERNOON")
        s_off = get_hose_session_status(datetime(2026, 12, 6, 10, 0, 0, tzinfo=ICT_TZ))  # Sunday
        self.assertFalse(s_off["is_trading"])
        self.assertEqual(s_off["state"], "AFTER_HOURS")

    def test_09_zalo_discover_token_param_and_tunnel_helpers(self) -> None:
        """Verify POST /api/channels/zalo-discover forwards bot_token and cloudflared helpers behave safely."""
        with patch("vn100.web_app.discover_zalo_chat_id") as mock_disc:
            mock_disc.return_value = {
                "ok": True,
                "chat_id": "84909998888",
                "sender": "Tester",
                "message": "Tìm thấy chat_id=84909998888 (Tester)",
            }
            with TestClient(app) as client:
                r1 = client.post("/api/channels/zalo-discover", json={"bot_token": "custom:tok123"})
                self.assertEqual(r1.status_code, 200)
                self.assertTrue(r1.json()["ok"])
                self.assertEqual(r1.json()["chat_id"], "84909998888")
                mock_disc.assert_called_with("custom:tok123")

                r2 = client.post("/api/channels/zalo-discover")
                self.assertEqual(r2.status_code, 200)
                mock_disc.assert_called_with(None)

        self.assertEqual(
            extract_trycloudflare_url("INF | +--- https://demo-vn100-radar.trycloudflare.com ---+"),
            "https://demo-vn100-radar.trycloudflare.com",
        )
        self.assertIsNone(extract_trycloudflare_url("no tunnel url here"))

        with patch("vn100_tool.find_cloudflared_binary", return_value=None):
            proc, pub_url, err = start_cloudflared_tunnel(8000, timeout_sec=1.0)
            self.assertIsNone(proc)
            self.assertIsNone(pub_url)
            self.assertIn("cloudflared", err or "")
        # Binary should be discoverable after installation on this host
        self.assertIsNotNone(find_cloudflared_binary())

    def test_10_tunnel_status_masking_and_loopback_security(self) -> None:
        """Verify GET /api/tunnel/status masks secrets and POST /api/tunnel/config blocks proxy/remote calls with 403."""
        secret_cf = "super-secret-cf-token-xyz"
        secret_ng = "super-secret-ngrok-token-abc"
        env_patch = {
            "CLOUDFLARE_TUNNEL_TOKEN": secret_cf,
            "PUBLIC_DASHBOARD_URL": "https://radar.vn100.id.vn",
            "NGROK_AUTHTOKEN": secret_ng,
            "NGROK_DOMAIN": "vn100-demo.ngrok-free.app",
        }
        with patch.dict(os.environ, env_patch, clear=False):
            with TestClient(app) as client:
                r_st = client.get("/api/tunnel/status")
                self.assertEqual(r_st.status_code, 200)
                raw_txt = r_st.text
                self.assertNotIn(secret_cf, raw_txt)
                self.assertNotIn(secret_ng, raw_txt)
                st = r_st.json()
                self.assertTrue(st["providers"]["cloudflare_named"]["configured"])
                self.assertEqual(st["providers"]["cloudflare_named"]["token_masked"], "***")
                self.assertTrue(st["providers"]["ngrok_static"]["configured"])
                self.assertEqual(st["providers"]["ngrok_static"]["token_masked"], "***")
                self.assertIn("binaries", st)

            # Non-loopback client host -> 403
            with TestClient(app, client=("203.0.113.42", 50000)) as remote_client:
                r_rem = remote_client.post("/api/tunnel/config", json={"PUBLIC_DASHBOARD_URL": "https://evil.example.com"})
                self.assertEqual(r_rem.status_code, 403)

            # Loopback client host BUT with proxy headers -> 403
            with TestClient(app, client=("127.0.0.1", 50000)) as proxy_client:
                for hdr_name, hdr_val in (
                    ("X-Forwarded-For", "198.51.100.7"),
                    ("Cf-Connecting-Ip", "198.51.100.8"),
                    ("Forwarded", "for=198.51.100.9"),
                ):
                    r_px = proxy_client.post(
                        "/api/tunnel/config",
                        headers={hdr_name: hdr_val},
                        json={"PUBLIC_DASHBOARD_URL": "https://evil.example.com"},
                    )
                    self.assertEqual(r_px.status_code, 403, f"Expected 403 when {hdr_name} is set")

            # Direct loopback (127.0.0.1) without proxy headers -> 200, writes safely to temp .env
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_env = Path(tmpdir) / ".env"
                with (
                    patch("vn100.web_app.upsert_env_file", side_effect=lambda u: upsert_env_file(u, env_path=tmp_env)),
                    TestClient(app, client=("127.0.0.1", 50000)) as local_client,
                ):
                    r_ok = local_client.post(
                        "/api/tunnel/config",
                        json={"NGROK_AUTHTOKEN": "ng-test-tok", "NGROK_DOMAIN": "my-vn100.ngrok-free.app"},
                    )
                    self.assertEqual(r_ok.status_code, 200)
                    body = r_ok.json()
                    self.assertTrue(body["ok"])
                    self.assertNotIn("ng-test-tok", r_ok.text)
                    self.assertTrue(tmp_env.exists())
                    content = tmp_env.read_text(encoding="utf-8")
                    self.assertIn("NGROK_DOMAIN=my-vn100.ngrok-free.app", content)
                    self.assertIn("PUBLIC_DASHBOARD_URL=https://my-vn100.ngrok-free.app", content)

    def test_11_permanent_tunnel_modes_and_fundamental_fields(self) -> None:
        """Verify multi-mode tunnel plan/commands and normalized fundamental fields in _SCAN_EXPORT_COLS."""
        for col in ("rev_yoy_pct", "profit_yoy_pct", "q_profit_bn", "profit_qoq_pct", "net_margin_pct", "debt_equity", "fund_warning"):
            self.assertIn(col, _SCAN_EXPORT_COLS)

        with (
            patch("vn100.web_app.find_tunnel_binary", side_effect=lambda n: f"/usr/bin/{n}"),
            patch("vn100.web_app.get_tailscale_funnel_url", return_value="https://pc-vn100.tailnet.ts.net"),
        ):
            p_cf = resolve_tunnel_plan(
                "auto",
                env={"CLOUDFLARE_TUNNEL_TOKEN": "cf-tok", "PUBLIC_DASHBOARD_URL": "https://radar.id.vn"},
            )
            self.assertEqual(p_cf["mode"], "cloudflare-named")
            self.assertTrue(p_cf["ready"])
            cmd_cf, _, url_cf = build_tunnel_command(
                "cloudflare-named", 8000, env={"CLOUDFLARE_TUNNEL_TOKEN": "cf-tok", "PUBLIC_DASHBOARD_URL": "https://radar.id.vn"}
            )
            self.assertIn("--token", cmd_cf)
            self.assertEqual(url_cf, "https://radar.id.vn")

            p_ng = resolve_tunnel_plan(
                "auto",
                env={"NGROK_AUTHTOKEN": "ng-tok", "NGROK_DOMAIN": "free-vn100.ngrok-free.app"},
            )
            self.assertEqual(p_ng["mode"], "ngrok-static")
            self.assertEqual(p_ng["public_url"], "https://free-vn100.ngrok-free.app")
            cmd_ng, env_ng, url_ng = build_tunnel_command(
                "ngrok-static", 8000, env={"NGROK_AUTHTOKEN": "ng-tok", "NGROK_DOMAIN": "free-vn100.ngrok-free.app"}
            )
            self.assertIn("--url=free-vn100.ngrok-free.app", cmd_ng)
            self.assertEqual(env_ng.get("NGROK_AUTHTOKEN"), "ng-tok")
            self.assertEqual(url_ng, "https://free-vn100.ngrok-free.app")

            p_ts = resolve_tunnel_plan("auto", env={})
            self.assertEqual(p_ts["mode"], "tailscale-funnel")
            self.assertEqual(p_ts["public_url"], "https://pc-vn100.tailnet.ts.net")

        with (
            patch("vn100.web_app.find_tunnel_binary", side_effect=lambda n: "/usr/bin/cloudflared" if n == "cloudflared" else None),
            patch("vn100.web_app.get_tailscale_funnel_url", return_value=None),
        ):
            p_qk = resolve_tunnel_plan("auto", env={})
            self.assertEqual(p_qk["mode"], "quick")
            self.assertTrue(p_qk["ready"])

    def test_12_six_tier_cols_and_deploy_hf_mock(self) -> None:
        """Verify 6-tier export cols, Space README YAML frontmatter, and deploy_to_huggingface workflow."""
        for col in ("bottom_tier", "uptrend_tier", "signal_family", "signal_tier"):
            self.assertIn(col, _SCAN_EXPORT_COLS)

        readme = build_hf_space_readme()
        self.assertIn("sdk: docker", readme)
        self.assertIn("app_port: 7860", readme)
        self.assertTrue(readme.startswith("---\n"))

        from unittest.mock import MagicMock

        mock_api = MagicMock()
        mock_api.whoami.return_value = {"name": "alice"}
        mock_rt = MagicMock()
        mock_rt.stage = "RUNNING"
        mock_api.get_space_runtime.return_value = mock_rt

        with patch("huggingface_hub.HfApi", return_value=mock_api):
            res = deploy_to_huggingface(
                token="hf_test_token",
                space="vn100-radar",
                wait=True,
                poll_interval=0.01,
            )

        self.assertEqual(res["repo_id"], "alice/vn100-radar")
        self.assertEqual(res["app_url"], "https://alice-vn100-radar.hf.space")
        self.assertEqual(res["stage"], "RUNNING")
        mock_api.create_repo.assert_called_once()
        self.assertEqual(mock_api.create_repo.call_args.kwargs["space_sdk"], "docker")
        mock_api.add_space_variable.assert_called_once_with(
            repo_id="alice/vn100-radar",
            key="PUBLIC_DASHBOARD_URL",
            value="https://alice-vn100-radar.hf.space",
        )
        mock_api.upload_file.assert_called_once()
        self.assertEqual(mock_api.upload_file.call_args.kwargs["path_in_repo"], "README.md")
        mock_api.upload_folder.assert_called_once()
        ign = mock_api.upload_folder.call_args.kwargs["ignore_patterns"]
        self.assertIn("data/raw_stocks/**", ign)
        self.assertIn("data/alerts.db*", ign)
        self.assertIn(".env*", ign)
        self.assertIn("graphify-out/**", ign)

    def test_13_api_stock_detail_fallback_without_feature_panel(self) -> None:
        """Verify /api/stock/{symbol} falls back to daily_stocks + fundamentals when feature_panel is absent."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_data = Path(tmpdir)
            self.assertFalse((tmp_data / "feature_panel_2020_2026.parquet").exists())
            fpt_px = self.stocks[self.stocks["symbol"] == "FPT"].sort_values("date").tail(320).copy()
            fpt_fn = self.fund[self.fund["symbol"] == "FPT"].copy()
            fpt_px.to_parquet(tmp_data / "daily_stocks.parquet", index=False)
            fpt_fn.to_parquet(tmp_data / "fundamentals.parquet", index=False)

            with (
                patch("vn100.web_app.DATA_DIR", tmp_data),
                TestClient(app) as client,
            ):
                resp = client.get("/api/stock/FPT")
                self.assertEqual(resp.status_code, 200, resp.text)
                data = resp.json()
                self.assertEqual(data["symbol"], "FPT")
                bars = data["bars"]
                self.assertEqual(len(bars), 180)
                last_bar = bars[-1]
                for col in ("date_str", "open", "high", "low", "close", "close_raw", "volume", "ema_10", "sma_20", "sma_50", "sma_200", "rsi_14", "mfi_14", "pe_pit", "pb_pit"):
                    self.assertIn(col, last_bar)
                    self.assertIsNotNone(last_bar[col], f"Expected non-null {col} in fallback bar")

    def test_14_vietcap_fallback_on_ssi_403(self) -> None:
        """Verify SSI 403 triggers Vietcap 1-VND live quote fallback and skips empty pre-open future bars."""
        import requests

        with patch("vn100.realtime_scanner._fetch_ssi_vn100_snapshot", side_effect=requests.HTTPError("403 Forbidden")):
            live = fetch_realtime_vn100_snapshot()

        self.assertGreaterEqual(len(live), 95)
        self.assertEqual(str(live["quote_source"].iloc[0]), "vietcap")

        latest_hist = self.stocks.sort_values("date").groupby("symbol", as_index=False).tail(1)
        chk = pd.merge(live[["symbol", "close_raw"]], latest_hist[["symbol", "close_raw"]], on="symbol", suffixes=("_live", "_hist"))
        rel_diff = ((chk["close_raw_live"] - chk["close_raw_hist"]).abs() / chk["close_raw_hist"]).median()
        self.assertLess(rel_diff, 0.15, f"Vietcap unit mismatch! median rel diff={rel_diff}")

        fpt_hist = self.stocks[self.stocks["symbol"] == "FPT"].sort_values("date").tail(100).copy()
        next_dt = pd.to_datetime(fpt_hist["date"].iloc[-1]).normalize() + pd.Timedelta(days=3)
        preopen_row = live[live["symbol"] == "FPT"].copy()
        preopen_row["date"] = next_dt
        preopen_row["has_live_match"] = False
        merged_skip = merge_live_snapshot_onto_history(fpt_hist, preopen_row, trailing_sessions=100)
        self.assertEqual(len(merged_skip), len(fpt_hist), "Pre-open empty bar must not extend history")

        active_row = preopen_row.copy()
        active_row["has_live_match"] = True
        merged_add = merge_live_snapshot_onto_history(fpt_hist, active_row, trailing_sessions=100)
        self.assertEqual(len(merged_add), len(fpt_hist) + 1)


class TestSignalStreamHubAsync(unittest.IsolatedAsyncioTestCase):
    async def test_hub_broadcasts_scan_and_alerts_without_touching_real_db(self) -> None:
        """Verify SignalStreamHub lock serialization, worker-thread scan, and <1s SSE broadcast."""
        hub = SignalStreamHub()
        q = await hub.subscribe(start_background=False)

        active_calls = 0
        max_concurrent = 0
        call_threads: list[int] = []

        def _fake_scan(save_outputs: bool = True, dispatch_alerts: bool = True) -> dict:
            nonlocal active_calls, max_concurrent
            active_calls += 1
            max_concurrent = max(max_concurrent, active_calls)
            call_threads.append(threading.get_ident())
            time.sleep(0.05)
            active_calls -= 1
            return {
                "macro": {"vnindex_close": 1660.0, "trading_date": "2026-12-04", "counts": {"STRONG_UPTREND_BUY": 1}},
                "stocks": pd.DataFrame([
                    {
                        "symbol": "FPT",
                        "sector_vn": "Công nghệ",
                        "trading_date": "2026-12-04",
                        "action_signal": "STRONG_UPTREND_BUY",
                        "bottom_score": 52.0,
                        "uptrend_score": 86.0,
                        "ml_bottom_prob": 0.22,
                        "ml_uptrend_prob": 0.78,
                        "close_raw": 130000.0,
                    }
                ]),
                "new_alerts": [
                    {
                        "created_at": "2026-12-04 10:15:00 ICT",
                        "trading_date": "2026-12-04",
                        "symbol": "FPT",
                        "signal_type": "STRONG_UPTREND_BUY",
                        "price": 130000.0,
                        "bottom_score": 52.0,
                        "uptrend_score": 86.0,
                        "buy_zone": "128,050 - 131,950",
                        "stop_loss": 120900.0,
                        "target_1": 148200.0,
                        "reasons": "Test broadcast",
                    }
                ],
            }

        try:
            with patch("vn100.web_app.run_realtime_scan", side_effect=_fake_scan):
                # Trigger two concurrent scans; asyncio.Lock must prevent overlap & run off main thread
                await asyncio.gather(
                    hub.run_scan(dispatch_alerts=True, source="manual"),
                    hub.run_scan(dispatch_alerts=True, source="manual"),
                )
            self.assertEqual(max_concurrent, 1)
            main_tid = threading.get_ident()
            self.assertTrue(all(tid != main_tid for tid in call_threads), "Scan must run in worker thread")

            ev1 = await asyncio.wait_for(q.get(), timeout=1.0)
            ev2 = await asyncio.wait_for(q.get(), timeout=1.0)
            self.assertEqual(ev1["event"], "scan_update")
            self.assertEqual(ev2["event"], "signal_alert")
            self.assertEqual(ev2["data"]["alerts"][0]["symbol"], "FPT")
            self.assertFalse(ev2["data"]["is_test"])
        finally:
            await hub.unsubscribe(q)
            await hub.shutdown()

    async def test_api_alerts_test_and_scan_refresh_push_to_stream_hub(self) -> None:
        """Verify POST /api/alerts/test and GET /api/scan?refresh=1 push SSE events <1s using temp DB."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "alerts_async_test.db"
            mgr = AlertManager(db_path=tmp_db)
            q = await stream_hub.subscribe(start_background=False)
            try:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    with (
                        patch("vn100.web_app.AlertManager", return_value=mgr),
                        patch.object(mgr, "_dispatch_external", return_value={"zalo_bot": {"configured": False, "sent": False, "error": None}}),
                    ):
                        r_test = await client.post("/api/alerts/test")
                        self.assertEqual(r_test.status_code, 200)
                        msg = await asyncio.wait_for(q.get(), timeout=1.0)
                        self.assertEqual(msg["event"], "signal_alert")
                        self.assertTrue(msg["data"]["is_test"])
                        self.assertEqual(msg["data"]["alerts"][0]["symbol"], "TEST_VN100")

                    fake_res = {
                        "macro": {"vnindex_close": 1665.0, "trading_date": "2026-12-04"},
                        "stocks": [{"symbol": "MWG", "action_signal": "STRONG_BOTTOM_ZONE", "bottom_score": 81.0, "uptrend_score": 44.0}],
                        "new_alerts": [{"symbol": "MWG", "signal_type": "STRONG_BOTTOM_ZONE", "price": 55000.0}],
                    }
                    with patch("vn100.web_app.run_realtime_scan", return_value=fake_res):
                        r_scan = await client.get("/api/scan?refresh=1")
                        self.assertEqual(r_scan.status_code, 200)
                        ev_scan = await asyncio.wait_for(q.get(), timeout=1.0)
                        ev_alert = await asyncio.wait_for(q.get(), timeout=1.0)
                        self.assertEqual(ev_scan["event"], "scan_update")
                        self.assertEqual(ev_alert["event"], "signal_alert")
                        self.assertEqual(ev_alert["data"]["alerts"][0]["symbol"], "MWG")
            finally:
                await stream_hub.unsubscribe(q)
                await stream_hub.shutdown()

    def test_needs_immediate_scan_and_ci_seed_sync(self) -> None:
        from vn100.data_fetcher import fetch_symbol_daily_history

        hub = SignalStreamHub()
        hub._cached_scan = {"macro": {"trading_date": "2026-12-25"}, "stocks": []}
        self.assertTrue(hub._needs_immediate_scan(now_ict=datetime(2026, 12, 29, 21, 0, tzinfo=ICT_TZ)))
        self.assertFalse(hub._needs_immediate_scan(now_ict=datetime(2026, 12, 27, 10, 0, tzinfo=ICT_TZ)))
        hub._scan_count = 1
        self.assertFalse(hub._needs_immediate_scan(now_ict=datetime(2026, 12, 29, 21, 0, tzinfo=ICT_TZ)))

        seed = pd.DataFrame({
            "date": pd.to_datetime(["2026-12-24", "2026-12-25"]),
            "symbol": ["ZZTEST", "ZZTEST"],
            "open": [10.0, 10.5], "high": [10.5, 11.0], "low": [9.8, 10.2], "close": [10.4, 10.8],
            "open_raw": [10.0, 10.5], "high_raw": [10.5, 11.0], "low_raw": [9.8, 10.2], "close_raw": [10.4, 10.8],
            "volume": [1000.0, 1200.0],
        })
        captured: dict[str, str] = {}
        def _fake_fetch(_sess, _sym, frm, _end):
            captured["from"] = frm
            return seed.iloc[1:].assign(date=pd.to_datetime(["2026-12-29"]))

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("vn100.data_fetcher.RAW_STOCKS_DIR", Path(tmp)),
                patch("vn100.data_fetcher._fetch_ssi_or_dnse_range", side_effect=_fake_fetch),
            ):
                out = fetch_symbol_daily_history(None, "ZZTEST", "30/12/2026", force=False, existing_df=seed)
        self.assertEqual(captured["from"], "20/12/2026")
        self.assertEqual(len(out), 3)


if __name__ == "__main__":
    unittest.main()
