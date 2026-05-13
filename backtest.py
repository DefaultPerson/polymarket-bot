#!/usr/bin/env python3
"""
Backtest CLI - Synthetic testing on historical data.

Usage:
    python backtest.py ./data
    python backtest.py ./data --fill-model price_improvement
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.console import Console

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from src.testing.synthetic_tester import run_backtest
from src.testing.fill_simulator import FillModel

app = typer.Typer(
    name="backtest",
    help="Backtest strategy on historical orderbook data",
    add_completion=False,
)
console = Console()


@app.command()
def main(
    data_dir: Path = typer.Argument(
        ...,
        help="Directory containing orderbook_*.json files",
        exists=True,
        file_okay=False,
        dir_okay=True,
    ),
    fill_model: str = typer.Option(
        "queue_position",
        "--fill-model", "-f",
        help="Fill simulation model: instant, queue_position, price_improvement",
    ),
    compare: bool = typer.Option(
        True,
        "--compare/--no-compare",
        help="Compare with gabagool's actual results",
    ),
    output: Path | None = typer.Option(
        None,
        "--output", "-o",
        help="Output JSON file for results",
    ),
) -> None:
    """
    Run backtest on historical orderbook data.

    Replays recorded orderbook snapshots to validate strategy
    without any network connection.
    """
    console.print()
    console.print("[bold cyan]╔══════════════════════════════════════════╗[/]")
    console.print("[bold cyan]║    POLYMARKET ARBITRAGE - BACKTEST       ║[/]")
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
    console.print(f"  Data Dir: {data_dir}")
    console.print(f"  Fill Model: {fill_model}")
    console.print(f"  Compare: {compare}")
    if output:
        console.print(f"  Output: {output}")
    console.print()

    try:
        result = run_backtest(
            data_dir=data_dir,
            fill_model=fill_model,
            compare_gabagool=compare,
        )

        # Save results if requested
        if output:
            import json
            from dataclasses import asdict

            output.parent.mkdir(parents=True, exist_ok=True)

            # Convert Decimals to strings for JSON
            result_dict = asdict(result)
            for key, value in result_dict.items():
                if hasattr(value, "__str__") and not isinstance(value, (str, int, float, bool, list, dict)):
                    result_dict[key] = str(value)

            with open(output, "w") as f:
                json.dump(result_dict, f, indent=2, default=str)

            console.print(f"\n[green]Results saved to {output}[/]")

    except FileNotFoundError as e:
        console.print(f"[red]Error: {e}[/]")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Error: {e}[/]")
        raise typer.Exit(1)


@app.command("compare-models")
def compare_models(
    data_dir: Path = typer.Argument(
        ...,
        help="Directory containing orderbook_*.json files",
        exists=True,
        file_okay=False,
        dir_okay=True,
    ),
) -> None:
    """
    Compare all fill models on the same data.

    Runs backtest with each fill model and shows comparison.
    """
    console.print()
    console.print("[bold]Comparing Fill Models[/]")
    console.print("=" * 60)
    console.print()

    results = {}

    for model in FillModel:
        console.print(f"\n[cyan]Running {model.value}...[/]")
        try:
            result = run_backtest(
                data_dir=data_dir,
                fill_model=model.value,
                compare_gabagool=False,
            )
            results[model.value] = result
        except Exception as e:
            console.print(f"[red]Error with {model.value}: {e}[/]")
            continue

    # Summary comparison
    console.print()
    console.print("=" * 60)
    console.print("[bold]MODEL COMPARISON SUMMARY[/]")
    console.print("=" * 60)
    console.print()

    console.print(f"{'Model':<20} {'Fills':<10} {'Fill Rate':<12} {'P&L':<15} {'ROI':<10}")
    console.print("-" * 60)

    for model, result in results.items():
        console.print(
            f"{model:<20} "
            f"{result.orders_filled:<10} "
            f"{result.fill_rate:>8.1f}%   "
            f"${result.gross_pnl:>10.2f}   "
            f"{result.gross_roi_pct:>6.2f}%"
        )

    console.print()
    console.print("[dim]Lower fill models = more conservative estimates[/]")
    console.print("[dim]price_improvement = most realistic based on gabagool data[/]")


if __name__ == "__main__":
    app()
