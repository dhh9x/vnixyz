"""Standalone CLI for running the independent HOSE T+2.5 backtest & audit."""

from __future__ import annotations

import click
from tabulate import tabulate

from vn100.config import OUTPUTS_DIR
from vn100.independent_backtest import (
    AuditConfig,
    HIGH_CONVICTION_SIGNALS,
    REGIME_WINDOWS,
    SIGNAL_TYPES,
    VALID_EXEC_MODES,
    VALID_EXIT_MODES,
    run_independent_audit,
)


@click.command()
@click.option("--start", "start_date", default="2025-01-01", show_default=True, help="Start date (YYYY-MM-DD).")
@click.option("--end", "end_date", default="2026-10-15", show_default=True, help="End date (YYYY-MM-DD).")
@click.option(
    "--exec-mode",
    default="next_open",
    show_default=True,
    type=click.Choice(list(VALID_EXEC_MODES), case_sensitive=False),
    help="Execution timing & realism mode.",
)
@click.option(
    "--exit-mode",
    default="trade_plan_trailing",
    show_default=True,
    type=click.Choice(list(VALID_EXIT_MODES), case_sensitive=False),
    help="Stop/target & trailing exit mode.",
)
@click.option("--capital", default=500_000_000.0, show_default=True, type=float, help="Initial capital in VND.")
@click.option("--max-positions", default=8, show_default=True, type=int, help="Maximum concurrent positions.")
@click.option("--save-baseline", is_flag=True, default=False, help="Save results as baseline snapshot.")
@click.option(
    "--compare-baseline/--no-compare-baseline",
    default=True,
    show_default=True,
    help="Compare against existing baseline snapshot if present.",
)
def main(
    start_date: str,
    end_date: str,
    exec_mode: str,
    exit_mode: str,
    capital: float,
    max_positions: int,
    save_baseline: bool,
    compare_baseline: bool,
) -> None:
    """Run independent HOSE T+2.5 backtest & audit on VN100."""
    cfg = AuditConfig(
        start_date=start_date,
        end_date=end_date,
        exec_mode=exec_mode.lower(),
        exit_mode=exit_mode.lower(),
        initial_capital=capital,
        max_positions=max_positions,
    )
    summary = run_independent_audit(
        config=cfg,
        save=True,
        save_as_baseline=save_baseline,
        compare_baseline=compare_baseline,
    )

    click.echo(f"\n=== INDEPENDENT HOSE T+2.5 BACKTEST AUDIT ({cfg.start_date} .. {cfg.end_date}) ===")
    click.echo(
        f"Mode: exec={cfg.exec_mode}, exit={cfg.exit_mode}, cost={summary['round_trip_cost_pct']:.2f}% RT, "
        f"capital={cfg.initial_capital:,.0f} VND, max_pos={cfg.max_positions}, max_sec={cfg.max_per_sector}"
    )

    sig_rows = []
    for s in SIGNAL_TYPES:
        d = summary["signal_audit"][s]
        sig_rows.append([
            s,
            d["raw_count"],
            d["signals_per_day"],
            f"{d['skipped_ceiling_pct']:.1f}%",
            f"{d['skipped_gap_pct']:.1f}%",
            f"{d['skipped_illiquid_pct']:.1f}%",
            d["executed_trades"],
            d["cooldown_trades"],
            f"{d['win_rate_pct']:.1f}%",
            f"{d['mean_net_pct']:+.2f}%",
            f"{d['median_net_pct']:+.2f}%",
            f"{d['mae_median_pct']:.2f}%",
            f"{d['mfe_median_pct']:.2f}%",
            f"{d['profit_factor']:.2f}",
            d["floor_locked_exits"],
        ])
    click.echo("\n--- Signal Audit ---")
    click.echo(
        tabulate(
            sig_rows,
            headers=[
                "Signal", "Raw", "/Day", "SkipCeil", "SkipGap", "SkipIlliq",
                "Exec", "Cooldown", "Win%", "MeanNet", "MedNet", "MAE", "MFE", "PF", "FloorLk",
            ],
            tablefmt="github",
        )
    )

    tier_eval = summary.get("tier_evaluation", {})
    if tier_eval:
        for split_key, title in (("in_sample", "IS 2022-2024"), ("oos", "OOS")):
            sp = tier_eval.get(split_key, {})
            if not sp:
                continue
            t_rows = []
            for fam in ("UPTREND", "BOTTOM"):
                for r in sp.get(fam, []):
                    t_rows.append([
                        fam,
                        r["tier_vi"],
                        r["signal_type"],
                        r["raw_count"],
                        r["signals_per_day"],
                        r["executed_trades"],
                        r["cooldown_trades"],
                        f"{r['win_rate_pct']:.1f}%",
                        f"{r['mean_net_pct']:+.2f}%",
                        f"{r['median_net_pct']:+.2f}%",
                        f"{r['mae_median_pct']:.2f}%",
                        f"{r['mfe_median_pct']:.2f}%",
                        f"{r['profit_factor']:.2f}",
                        f"{r['cooldown_profit_factor']:.2f}",
                    ])
            click.echo(f"\n--- Tier Evaluation ({title}) ---")
            click.echo(
                tabulate(
                    t_rows,
                    headers=[
                        "Family", "Tier", "Signal", "Raw", "/Day", "Exec", "CD",
                        "Win%", "MeanNet", "MedNet", "MAE", "MFE", "PF", "CD_PF",
                    ],
                    tablefmt="github",
                )
            )

    bias_rows = []
    for s in HIGH_CONVICTION_SIGNALS:
        b = summary["execution_bias_comparison"][s]
        n = b["same_close_naive"]
        r = b["next_open_realistic"]
        d = b["bias_delta"]
        bias_rows.append([
            s,
            n["executed_trades"],
            f"{n['win_rate_pct']:.1f}%",
            f"{n['mean_net_pct']:+.2f}%",
            f"{n['profit_factor']:.2f}",
            r["executed_trades"],
            f"{r['win_rate_pct']:.1f}%",
            f"{r['mean_net_pct']:+.2f}%",
            f"{r['profit_factor']:.2f}",
            f"{d['mean_net_pct_diff']:+.2f}%",
        ])
    click.echo("\n--- Execution Bias Comparison (same_close_naive vs next_open) ---")
    click.echo(
        tabulate(
            bias_rows,
            headers=[
                "Signal", "NaiveN", "NaiveWin%", "NaiveMean", "NaivePF",
                "RealN", "RealWin%", "RealMean", "RealPF", "MeanDelta",
            ],
            tablefmt="github",
        )
    )

    port = summary["portfolio"]
    port_rows = [[
        f"{port['final_nav']:,.0f}",
        f"{port['total_return_pct']:+.2f}%",
        f"{port['cagr_pct']:+.2f}%",
        f"{port['max_drawdown_pct']:.2f}%",
        f"{port['sharpe']:.2f}",
        f"{port['sortino']:.2f}",
        f"{port['calmar']:.2f}",
        f"{port['avg_exposure_pct']:.1f}%",
        port["n_trades"],
        f"{port['win_rate_pct']:.1f}%",
        f"{port['profit_factor']:.2f}",
        f"{port['vnindex_return_pct']:+.2f}%",
        f"{port['vn100_ew_return_pct']:+.2f}%",
    ]]
    click.echo("\n--- Portfolio Simulation ---")
    click.echo(
        tabulate(
            port_rows,
            headers=[
                "FinalNAV", "Ret%", "CAGR%", "MaxDD%", "Sharpe", "Sortino",
                "Calmar", "Exp%", "Trades", "Win%", "PF", "VNI%", "VN100_EW%",
            ],
            tablefmt="github",
        )
    )

    reg_rows = []
    for name, _, _, _ in REGIME_WINDOWS:
        reg = summary["regime_walkforward"].get(name, {})
        if reg.get("status") == "NO_DATA":
            reg_rows.append([name, "OOS" if reg.get("is_oos") else "IS", "NO_DATA", "-", "-", 0, "-", "-", "-", "-"])
            continue
        rp = reg["portfolio"]
        reg_rows.append([
            name,
            "OOS" if reg["is_oos"] else "IS",
            f"{rp['total_return_pct']:+.2f}%",
            f"{rp['max_drawdown_pct']:.2f}%",
            f"{rp['sharpe']:.2f}",
            rp["n_trades"],
            f"{rp['win_rate_pct']:.1f}%",
            f"{rp['profit_factor']:.2f}",
            f"{rp['vnindex_return_pct']:+.2f}%",
            f"{rp['vn100_ew_return_pct']:+.2f}%",
        ])
    click.echo("\n--- Regime Walk-Forward ---")
    click.echo(
        tabulate(
            reg_rows,
            headers=["Regime", "Split", "PortRet%", "MaxDD%", "Sharpe", "Trades", "Win%", "PF", "VNI%", "VN100_EW%"],
            tablefmt="github",
        )
    )

    al = summary["alerts_db_audit"]
    click.echo(
        f"\n--- Alerts DB Audit ---\n"
        f"Status={al.get('status')} | Total={al.get('total_alerts', 0)} | "
        f"LatestMkt={al.get('latest_market_date')} | ForwardTracked={al.get('forward_tracked_count', 0)} | "
        f"MeanMTM={al.get('mean_mtm_pct', 0.0):+.2f}%"
    )

    if "baseline_comparison" in summary:
        dp = summary["baseline_comparison"]["delta"]["portfolio"]
        click.echo(
            f"\n--- Baseline Comparison (Delta) ---\n"
            f"Ret={dp.get('total_return_pct', 0.0):+.2f}% | MaxDD={dp.get('max_drawdown_pct', 0.0):+.2f}% | "
            f"Sharpe={dp.get('sharpe', 0.0):+.2f} | Win%={dp.get('win_rate_pct', 0.0):+.2f}% | "
            f"PF={dp.get('profit_factor', 0.0):+.2f}"
        )

    diag = summary.get("diagnostics", {})
    exit_bd = diag.get("exit_reason_breakdown", {}).get("portfolio", {})
    if exit_bd:
        exit_rows = [
            [
                reason,
                st["count"],
                f"{st.get('pct_of_trades', 0.0):.1f}%",
                f"{st['win_rate_pct']:.1f}%",
                f"{st['mean_net_pct']:+.2f}%",
                f"{st['sum_net_pct']:+.2f}%",
                f"{st['avg_hold_bars']:.1f}",
            ]
            for reason, st in exit_bd.items()
        ]
        click.echo("\n--- Portfolio Exit Reason Breakdown ---")
        click.echo(
            tabulate(
                exit_rows,
                headers=["ExitReason", "Trades", "Share%", "Win%", "MeanNet", "SumNet", "AvgHold"],
                tablefmt="github",
            )
        )

    sec_bd = diag.get("sector_breakdown", {}).get("portfolio", [])
    if sec_bd:
        sec_rows = [
            [
                sr["sector"],
                sr["count"],
                f"{sr['win_rate_pct']:.1f}%",
                f"{sr['mean_net_pct']:+.2f}%",
                f"{sr['sum_net_pct']:+.2f}%",
                f"{sr['profit_factor']:.2f}",
                f"{sr['stop_loss_rate_pct']:.1f}%",
            ]
            for sr in sec_bd
        ]
        click.echo("\n--- Portfolio Sector Breakdown ---")
        click.echo(
            tabulate(
                sec_rows,
                headers=["Sector", "Trades", "Win%", "MeanNet", "SumNet", "PF", "SL%"],
                tablefmt="github",
            )
        )

    oos_yr_sig = diag.get("is_vs_oos_breakdown", {}).get("oos_by_year_and_signal", {})
    if oos_yr_sig:
        yr_rows = []
        for yr, sig_map in oos_yr_sig.items():
            for sig_name, st in sig_map.items():
                yr_rows.append([
                    yr,
                    sig_name,
                    st["count"],
                    f"{st['win_rate_pct']:.1f}%",
                    f"{st['mean_net_pct']:+.2f}%",
                    f"{st['sum_net_pct']:+.2f}%",
                    f"{st['profit_factor']:.2f}",
                    f"{st['stop_loss_rate_pct']:.1f}%",
                ])
        click.echo("\n--- OOS Yearly x Signal Breakdown ---")
        click.echo(
            tabulate(
                yr_rows,
                headers=["Year", "Signal", "Trades", "Win%", "MeanNet", "SumNet", "PF", "SL%"],
                tablefmt="github",
            )
        )

    click.echo(f"\nSaved artifacts in: {OUTPUTS_DIR}")
    if save_baseline:
        click.echo(f"Saved baseline snapshot: {OUTPUTS_DIR / 'independent_backtest_baseline.json'}")


if __name__ == "__main__":
    main()
