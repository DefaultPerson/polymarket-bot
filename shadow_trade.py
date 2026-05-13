#!/usr/bin/env python3
"""
Shadow Trading CLI - Track gabagool and compare with our strategy.

Runs paper trading while monitoring gabagool's on-chain activity,
then generates comparison reports for strategy calibration.

Usage:
    python shadow_trade.py
    python shadow_trade.py --duration 30 --compare-interval 5
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import typer
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from src.testing.paper_trader import PaperTrader
from src.testing.fill_simulator import FillModel
from src.tracking.gabagool_tracker import GabagoolTracker, TradeStats
from src.tracking.realtime_tracker import RealtimeGabagoolTracker
from src.analysis.comparator import Comparator

app = typer.Typer(
    name="shadow-trade",
    help="Shadow trading with gabagool comparison",
    add_completion=False,
)
console = Console()


class ShadowTrader:
    """
    Shadow trading engine.

    Runs paper trader and gabagool tracker in parallel,
    periodically comparing results.
    """

    def __init__(
        self,
        duration_minutes: int = 30,
        compare_interval: int = 5,
        order_size: int = 100,
        use_realtime: bool = True,  # Use WebSocket for real-time tracking
    ):
        self.duration_minutes = duration_minutes
        self.compare_interval = compare_interval
        self.order_size = order_size
        self.use_realtime = use_realtime

        self.paper_trader = PaperTrader(
            order_size=order_size,
            fill_model=FillModel.QUEUE_POSITION,
            use_taker_orders=True,
            use_multilevel=True,
        )
        self.gabagool_tracker: GabagoolTracker | None = None
        self.realtime_tracker: RealtimeGabagoolTracker | None = None
        self.comparator = Comparator()

        self.start_time = datetime.now(UTC)
        self.comparisons: list = []
        self.gab_trades_count = 0

    async def run(self) -> None:
        """Run shadow trading session."""
        console.print(Panel.fit(
            "[bold magenta]SHADOW TRADING MODE[/]\n"
            "[dim]Tracking gabagool22 + Paper Trading[/]",
            title="Polymarket Arbitrage Bot",
        ))

        console.print(f"Duration: {self.duration_minutes} minutes")
        console.print(f"Compare interval: {self.compare_interval} minutes")
        console.print(f"Order size: {self.order_size} shares")
        console.print(f"Tracking mode: {'WebSocket (real-time)' if self.use_realtime else 'RPC (polling)'}")
        console.print()

        if self.use_realtime:
            await self._run_with_realtime_tracker()
        else:
            await self._run_with_rpc_tracker()

    async def _run_with_realtime_tracker(self) -> None:
        """Run with WebSocket real-time tracking (no rate limits!)."""
        console.print("[cyan]Connecting to Polygon WebSocket...[/]")

        try:
            async with RealtimeGabagoolTracker() as tracker:
                self.realtime_tracker = tracker
                console.print("[green]WebSocket connected! Streaming gabagool's trades in real-time.[/]")
                console.print()

                # Run paper trader with real-time gabagool tracking
                try:
                    await asyncio.gather(
                        self._run_paper_trader(),
                        self._periodic_comparison_realtime(),
                        self._stream_gabagool_trades(),
                    )
                except asyncio.CancelledError:
                    pass
                finally:
                    self._final_report_realtime()

        except Exception as e:
            console.print(f"[red]WebSocket error: {e}[/]")
            console.print("[yellow]Falling back to RPC mode...[/]")
            await self._run_with_rpc_tracker()

    async def _run_with_rpc_tracker(self) -> None:
        """Run with RPC polling (original mode)."""
        async with GabagoolTracker() as tracker:
            self.gabagool_tracker = tracker

            console.print("[cyan]Fetching gabagool's recent trades...[/]")
            await tracker.fetch_history(hours=1)
            console.print(f"[green]Found {len(tracker.trades)} historical trades[/]")
            console.print()

            try:
                await asyncio.gather(
                    self._run_paper_trader(),
                    self._periodic_comparison(),
                    self._periodic_gabagool_fetch(),
                )
            except asyncio.CancelledError:
                pass
            finally:
                self._final_report()

    async def _stream_gabagool_trades(self) -> None:
        """Stream gabagool's trades from WebSocket."""
        if not self.realtime_tracker:
            return

        async for trade in self.realtime_tracker.stream_trades():
            self.gab_trades_count += 1
            role = "MAKER" if trade.is_maker else "TAKER"
            console.print(
                f"[dim][GAB #{self.gab_trades_count}][/] {role} | "
                f"{trade.size:.0f} @ ${trade.price:.4f}"
            )

    async def _periodic_comparison_realtime(self) -> None:
        """Periodically compare results (real-time mode)."""
        while True:
            await asyncio.sleep(self.compare_interval * 60)

            if not self.realtime_tracker:
                continue

            # Get stats from real-time tracker
            gab_stats = self.realtime_tracker.get_stats()
            our_fills = self.paper_trader._fill_sim.fills
            duration = (datetime.now(UTC) - self.start_time).total_seconds() / 60

            # Create comparison stats
            gab_trade_stats = TradeStats(
                total_trades=gab_stats["total_trades"],
                total_volume=gab_stats["total_volume"],
                maker_trades=gab_stats["maker_trades"],
                avg_combined_price=gab_stats["avg_price"],
            )

            report = self.comparator.compare_with_stats(
                our_fills=our_fills,
                gab_stats=gab_trade_stats,
                duration_minutes=duration,
            )

            self.comparisons.append(report)

            # Print comparison
            console.print()
            console.print("-" * 50)
            console.print(f"[bold cyan]COMPARISON @ {duration:.0f}m[/]")
            console.print(f"  Trades: Ours {report.our_trades} vs Gab {report.gab_trades} ({report.trade_ratio:.0f}%)")
            console.print(f"  Volume: Ours {report.our_volume:.0f} vs Gab {report.gab_volume:.0f} ({report.volume_ratio:.0f}%)")
            if report.our_avg_price and report.gab_avg_price:
                console.print(f"  Avg Price: Ours ${report.our_avg_price:.4f} vs Gab ${report.gab_avg_price:.4f}")
            console.print("-" * 50)

            # Tuning suggestions
            suggestions = self.comparator.suggest_tuning(report)
            if suggestions:
                console.print("[yellow]Tuning suggestions:[/]")
                for param, mult in suggestions.items():
                    direction = "+" if mult > 1 else ""
                    pct = (mult - 1) * 100
                    console.print(f"  {param}: {direction}{pct:.0f}%")
            console.print()

    def _final_report_realtime(self) -> None:
        """Generate final report for real-time mode."""
        if not self.realtime_tracker:
            return

        console.print()
        console.print("=" * 60)
        console.print("[bold]FINAL SHADOW TRADING REPORT (REAL-TIME)[/]")
        console.print("=" * 60)

        duration = (datetime.now(UTC) - self.start_time).total_seconds() / 60

        # Our stats
        our_fills = self.paper_trader._fill_sim.fills
        our_summary = self.paper_trader._positions.summary()

        console.print()
        console.print("[bold cyan]OUR PAPER TRADING:[/]")
        console.print(f"  Duration: {duration:.1f} minutes")
        console.print(f"  Fills: {len(our_fills)}")
        console.print(f"  UP: {our_summary['total_up_shares']} | DOWN: {our_summary['total_down_shares']}")
        console.print(f"  Gross P&L: {our_summary['gross_pnl']}")
        console.print(f"  ROI: {our_summary['gross_roi']}")

        # Gabagool stats from real-time
        gab_stats = self.realtime_tracker.get_stats()

        console.print()
        console.print("[bold magenta]GABAGOOL22 REAL-TIME:[/]")
        console.print(f"  Trades: {gab_stats['total_trades']}")
        console.print(f"  Volume: {gab_stats['total_volume']:.0f} shares")
        if gab_stats["total_trades"] > 0:
            maker_pct = gab_stats["maker_trades"] / gab_stats["total_trades"] * 100
            console.print(f"  Maker %: {maker_pct:.1f}%")
        if gab_stats["avg_price"]:
            console.print(f"  Avg Price: ${gab_stats['avg_price']:.4f}")

        console.print()
        console.print("=" * 60)

    async def _run_paper_trader(self) -> None:
        """Run paper trader for the specified duration."""
        try:
            await asyncio.wait_for(
                self.paper_trader.start(),
                timeout=self.duration_minutes * 60,
            )
        except TimeoutError:
            console.print(f"\n[yellow]Duration limit reached ({self.duration_minutes} min)[/]")
        except asyncio.CancelledError:
            pass

    async def _periodic_comparison(self) -> None:
        """Periodically compare results."""
        while True:
            await asyncio.sleep(self.compare_interval * 60)

            if not self.gabagool_tracker:
                continue

            # Generate comparison
            our_fills = self.paper_trader._fill_sim.fills
            gab_stats = self.gabagool_tracker.get_stats(
                since=self.start_time
            )

            duration = (datetime.now(UTC) - self.start_time).total_seconds() / 60

            report = self.comparator.compare_with_stats(
                our_fills=our_fills,
                gab_stats=gab_stats,
                duration_minutes=duration,
            )

            self.comparisons.append(report)

            # Print mini comparison
            console.print()
            console.print("-" * 50)
            console.print(f"[bold cyan]COMPARISON @ {duration:.0f}m[/]")
            console.print(f"  Trades: Ours {report.our_trades} vs Gab {report.gab_trades} ({report.trade_ratio:.0f}%)")
            console.print(f"  Volume: Ours {report.our_volume:.0f} vs Gab {report.gab_volume:.0f} ({report.volume_ratio:.0f}%)")
            if report.our_avg_price and report.gab_avg_price:
                console.print(f"  Avg Price: Ours ${report.our_avg_price:.4f} vs Gab ${report.gab_avg_price:.4f}")
            console.print("-" * 50)

            # Suggest tuning
            suggestions = self.comparator.suggest_tuning(report)
            if suggestions:
                console.print("[yellow]Tuning suggestions:[/]")
                for param, mult in suggestions.items():
                    direction = "+" if mult > 1 else ""
                    pct = (mult - 1) * 100
                    console.print(f"  {param}: {direction}{pct:.0f}%")
            console.print()

    async def _periodic_gabagool_fetch(self) -> None:
        """Periodically fetch gabagool's latest trades."""
        while True:
            await asyncio.sleep(60)  # Every minute

            if self.gabagool_tracker:
                try:
                    new_trades = await self.gabagool_tracker.fetch_recent(minutes=5)
                    if new_trades:
                        console.print(f"[dim]Fetched {len(new_trades)} new gabagool trades[/]")
                except Exception as e:
                    console.print(f"[red]Error fetching gabagool trades: {e}[/]")

    def _final_report(self) -> None:
        """Generate and print final comparison report."""
        if not self.gabagool_tracker:
            return

        console.print()
        console.print("=" * 60)
        console.print("[bold]FINAL SHADOW TRADING REPORT[/]")
        console.print("=" * 60)

        duration = (datetime.now(UTC) - self.start_time).total_seconds() / 60

        # Our stats
        our_fills = self.paper_trader._fill_sim.fills
        our_summary = self.paper_trader._positions.summary()

        console.print()
        console.print("[bold cyan]OUR PAPER TRADING:[/]")
        console.print(f"  Duration: {duration:.1f} minutes")
        console.print(f"  Fills: {len(our_fills)}")
        console.print(f"  UP: {our_summary['total_up_shares']} | DOWN: {our_summary['total_down_shares']}")
        console.print(f"  Gross P&L: {our_summary['gross_pnl']}")
        console.print(f"  ROI: {our_summary['gross_roi']}")

        # Gabagool stats
        gab_stats = self.gabagool_tracker.get_stats(since=self.start_time)

        console.print()
        console.print("[bold magenta]GABAGOOL22 REAL TRADING:[/]")
        console.print(f"  Trades: {gab_stats.total_trades}")
        console.print(f"  Volume: {gab_stats.total_volume:.0f} shares")
        console.print(f"  Maker %: {gab_stats.maker_trades / gab_stats.total_trades * 100:.1f}%")
        if gab_stats.avg_combined_price:
            console.print(f"  Avg Price: ${gab_stats.avg_combined_price:.4f}")

        # Final comparison
        report = self.comparator.compare_with_stats(
            our_fills=our_fills,
            gab_stats=gab_stats,
            duration_minutes=duration,
        )

        console.print()
        console.print("[bold yellow]COMPARISON:[/]")
        console.print(f"  Trade Ratio: {report.trade_ratio:.1f}% of gabagool")
        console.print(f"  Volume Ratio: {report.volume_ratio:.1f}% of gabagool")
        if report.price_diff_pct:
            diff_str = f"+{report.price_diff_pct:.2f}%" if report.price_diff_pct > 0 else f"{report.price_diff_pct:.2f}%"
            console.print(f"  Price Diff: {diff_str}")

        # Tuning suggestions
        suggestions = self.comparator.suggest_tuning(report)
        if suggestions:
            console.print()
            console.print("[bold]RECOMMENDED PARAMETER ADJUSTMENTS:[/]")
            for param, mult in suggestions.items():
                direction = "increase" if mult > 1 else "decrease"
                pct = abs(mult - 1) * 100
                console.print(f"  - {param}: {direction} by {pct:.0f}%")

        console.print()
        console.print("=" * 60)


@app.command()
def main(
    duration: int = typer.Option(
        30,
        "--duration", "-d",
        help="Duration in minutes",
    ),
    compare_interval: int = typer.Option(
        5,
        "--compare-interval", "-c",
        help="Comparison interval in minutes",
    ),
    order_size: int = typer.Option(
        100,
        "--order-size", "-s",
        help="Order size in shares",
    ),
) -> None:
    """
    Run shadow trading session.

    Tracks gabagool22's real trading while running paper trading,
    then compares results to help calibrate strategy parameters.
    """
    console.print()
    console.print("[bold cyan]========================================[/]")
    console.print("[bold cyan]   POLYMARKET SHADOW TRADING MODE      [/]")
    console.print("[bold cyan]========================================[/]")
    console.print()

    shadow = ShadowTrader(
        duration_minutes=duration,
        compare_interval=compare_interval,
        order_size=order_size,
    )

    try:
        asyncio.run(shadow.run())
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted by user[/]")
    except Exception as e:
        console.print(f"\n[red]Error: {e}[/]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
