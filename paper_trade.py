#!/usr/bin/env python3
"""
Paper Trading CLI - Live simulation without real orders.

Usage:
    python paper_trade.py
    python paper_trade.py --duration 60 --order-size 100
"""

from __future__ import annotations

import asyncio
import sys
from decimal import Decimal
from pathlib import Path

import typer
from rich.console import Console

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from src.testing.paper_trader import run_paper_trading
from src.testing.fill_simulator import FillModel

app = typer.Typer(
    name="paper-trade",
    help="Paper trading with real market data",
    add_completion=False,
)
console = Console()


@app.command()
def main(
    duration: int = typer.Option(
        0,
        "--duration", "-d",
        help="Duration in minutes (0 = unlimited)",
    ),
    order_size: int = typer.Option(
        100,
        "--order-size", "-s",
        help="Order size in shares",
    ),
    max_combined: float = typer.Option(
        0.99,
        "--max-combined", "-m",
        help="Maximum combined price threshold",
    ),
    fill_model: str = typer.Option(
        "queue_position",
        "--fill-model", "-f",
        help="Fill simulation model: instant, queue_position, price_improvement",
    ),
) -> None:
    """
    Run paper trading session with real market data.

    Connects to Polymarket WebSocket, receives real orderbook updates,
    but trades virtually to validate strategy.
    """
    console.print()
    console.print("[bold cyan]╔══════════════════════════════════════════╗[/]")
    console.print("[bold cyan]║     POLYMARKET ARBITRAGE - PAPER MODE    ║[/]")
    console.print("[bold cyan]╚══════════════════════════════════════════╝[/]")
    console.print()

    # Validate fill model
    try:
        FillModel(fill_model)
    except ValueError:
        console.print(f"[red]Invalid fill model: {fill_model}[/]")
        console.print(f"Valid options: {', '.join(m.value for m in FillModel)}")
        raise typer.Exit(1)

    console.print("[dim]Configuration:[/]")
    console.print(f"  Duration: {'Unlimited' if duration == 0 else f'{duration} min'}")
    console.print(f"  Order Size: {order_size} shares")
    console.print(f"  Max Combined: ${max_combined}")
    console.print(f"  Fill Model: {fill_model}")
    console.print()

    try:
        asyncio.run(
            run_paper_trading(
                duration_minutes=duration,
                order_size=order_size,
                max_combined=max_combined,
                fill_model=fill_model,
            )
        )
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted by user[/]")
    except Exception as e:
        console.print(f"\n[red]Error: {e}[/]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
