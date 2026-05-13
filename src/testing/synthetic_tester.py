"""
Synthetic Tester - Backtest on historical orderbook data.

Replays recorded orderbook snapshots to validate strategy
without any network connection.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from config.settings import get_settings
from src.core.orderbook import Orderbook, MarketOrderbooks
from src.core.arbitrage import ArbitrageCalculator, ArbitrageOpportunity
from src.core.position import PositionTracker
from src.testing.fill_simulator import FillSimulator, FillModel
from src.utils.logging import get_logger

logger = get_logger(__name__)
console = Console()


@dataclass(slots=True)
class BacktestResult:
    """Results from a backtest run."""

    start_time: datetime
    end_time: datetime
    duration_seconds: float

    # Input
    markets_tested: int
    messages_processed: int
    fill_model: str

    # Output
    opportunities_detected: int
    orders_placed: int
    orders_filled: int
    fill_rate: float

    # P&L
    total_up_cost: Decimal
    total_down_cost: Decimal
    total_cost: Decimal
    matched_pairs: Decimal
    gross_pnl: Decimal
    gross_roi_pct: Decimal

    # Per-market breakdown
    market_results: list[dict] = field(default_factory=list)

    # Benchmark comparison
    gabagool_pnl: Decimal = Decimal("619.53")
    gabagool_hours: float = 3.2


@dataclass
class SyntheticTester:
    """
    Backtest arbitrage strategy on historical orderbook data.

    Usage:
        tester = SyntheticTester()
        result = tester.run(orderbook_files)
        tester.print_report(result)
    """

    fill_model: FillModel = FillModel.QUEUE_POSITION
    starting_capital: Decimal = Decimal("7500")

    # Components (created per run)
    _arb_calc: ArbitrageCalculator | None = field(default=None, init=False)
    _fill_sim: FillSimulator | None = field(default=None, init=False)
    _positions: PositionTracker | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        """Load settings."""
        settings = get_settings()
        self.starting_capital = settings.synthetic.starting_capital

    def run(
        self,
        orderbook_files: list[Path],
        gabagool_fills_file: Path | None = None,
    ) -> BacktestResult:
        """
        Run backtest on orderbook files.

        Args:
            orderbook_files: List of orderbook JSON files
            gabagool_fills_file: Optional file with gabagool's actual fills

        Returns:
            BacktestResult with performance metrics
        """
        start_time = datetime.now(UTC)

        # Initialize components
        self._arb_calc = ArbitrageCalculator()
        self._fill_sim = FillSimulator(model=self.fill_model)
        self._positions = PositionTracker()

        total_messages = 0
        total_opportunities = 0
        market_results = []

        console.print(f"[bold]Running backtest with {self.fill_model.value} fill model[/]")
        console.print(f"Processing {len(orderbook_files)} orderbook files...")
        console.print()

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            task = progress.add_task("Processing...", total=len(orderbook_files))

            for ob_file in orderbook_files:
                progress.update(task, description=f"Processing {ob_file.name[:40]}...")

                result = self._process_orderbook_file(ob_file)
                market_results.append(result)

                total_messages += result["messages_processed"]
                total_opportunities += len(result["opportunities"])

                progress.advance(task)

        end_time = datetime.now(UTC)
        duration = (end_time - start_time).total_seconds()

        # Calculate aggregate P&L
        pnl_summary = self._fill_sim.get_pnl_summary()

        return BacktestResult(
            start_time=start_time,
            end_time=end_time,
            duration_seconds=duration,
            markets_tested=len(orderbook_files),
            messages_processed=total_messages,
            fill_model=self.fill_model.value,
            opportunities_detected=total_opportunities,
            orders_placed=self._positions.orders_placed,
            orders_filled=pnl_summary["total_fills"],
            fill_rate=(
                pnl_summary["total_fills"] / max(1, self._positions.orders_placed) * 100
            ),
            total_up_cost=pnl_summary["up_cost"],
            total_down_cost=pnl_summary["down_cost"],
            total_cost=pnl_summary["total_cost"],
            matched_pairs=pnl_summary["matched_pairs"],
            gross_pnl=pnl_summary["gross_pnl"],
            gross_roi_pct=pnl_summary["gross_pnl_pct"],
            market_results=market_results,
        )

    def _check_fills_raw(
        self,
        market_slug: str,
        side: str,
        bids: list,
        asks: list,
        last_trade: Decimal | None,
    ) -> list:
        """
        Check for fills using raw orderbook data.

        Simplified fill logic for backtesting:
        - INSTANT: Fill if best ask <= our order price
        - QUEUE_POSITION: Fill with probability based on trade through
        - PRICE_IMPROVEMENT: Fill with variable probability and price improvement
        """
        from datetime import UTC, datetime
        from src.testing.fill_simulator import VirtualFill, FillModel
        import random

        fills = []

        # Get best ask from raw data (lowest ask price)
        # Data might be sorted ascending or descending, so find the minimum
        best_ask_price = None
        if asks:
            ask_prices = []
            for a in asks:
                if isinstance(a, dict):
                    ask_prices.append(Decimal(str(a["price"])))
                else:
                    ask_prices.append(Decimal(str(a[0])))
            best_ask_price = min(ask_prices) if ask_prices else None

        for order_id, order in list(self._fill_sim.pending_orders.items()):
            if order.market_slug != market_slug or order.side != side:
                continue
            if order.is_filled:
                continue

            should_fill = False
            fill_price = order.price

            if self.fill_model == FillModel.INSTANT:
                # Instant fill if ask crosses our bid
                if best_ask_price and best_ask_price <= order.price:
                    should_fill = True
                    fill_price = order.price

            elif self.fill_model == FillModel.QUEUE_POSITION:
                # Fill if trade price <= our order (meaning trades happened at or below our level)
                if last_trade and last_trade <= order.price:
                    # Probability decreases with queue size
                    fill_prob = 0.3 / (1 + float(order.queue_ahead) / 500)
                    should_fill = random.random() < fill_prob
                    fill_price = min(order.price, last_trade)
                elif best_ask_price and best_ask_price <= order.price:
                    should_fill = True
                    fill_price = best_ask_price

            else:  # PRICE_IMPROVEMENT
                # Most realistic - uses gabagool calibration
                if best_ask_price and best_ask_price <= order.price:
                    fill_prob = 0.8
                    should_fill = random.random() < fill_prob
                    # Price improvement: fill between order price and ask
                    improvement = Decimal(str(random.uniform(-0.02, 0.05)))
                    fill_price = max(order.price * Decimal("0.95"), order.price + improvement)
                elif last_trade and last_trade <= order.price:
                    fill_prob = 0.2 / (1 + float(order.queue_ahead) / 200)
                    should_fill = random.random() < fill_prob
                    fill_price = last_trade

            if should_fill:
                fill_size = order.remaining
                order.filled_size += fill_size
                order.filled_cost += fill_size * fill_price
                order.status = "FILLED"

                fills.append(VirtualFill(
                    order_id=order.order_id,
                    market_slug=order.market_slug,
                    side=order.side,
                    price=fill_price,
                    size=fill_size,
                    timestamp=datetime.now(UTC),
                ))
                self._fill_sim.fills.append(fills[-1])

                # Remove from pending
                del self._fill_sim.pending_orders[order_id]

        return fills

    def _process_orderbook_file(self, ob_file: Path) -> dict[str, Any]:
        """Process single orderbook file."""
        with open(ob_file) as f:
            data = json.load(f)

        market_slug = data.get("event_slug", ob_file.stem)
        asset_id_up = data.get("asset_id_up", "")
        asset_id_down = data.get("asset_id_down", "")
        messages = data.get("messages", [])

        # Create orderbooks
        up_book = Orderbook(asset_id=asset_id_up, side="UP")
        down_book = Orderbook(asset_id=asset_id_down, side="DOWN")
        market_books = MarketOrderbooks(
            market_slug=market_slug,
            up_book=up_book,
            down_book=down_book,
        )

        opportunities: list[ArbitrageOpportunity] = []
        order_count = 0

        # Sort messages by timestamp
        sorted_messages = sorted(messages, key=lambda x: x.get("timestamp", 0))

        for msg in sorted_messages:
            asset_id = msg.get("asset_id", "")
            bids = msg.get("bids", [])
            asks = msg.get("asks", [])
            timestamp = msg.get("timestamp", 0)
            last_trade = msg.get("last_trade_price")

            # Update appropriate book
            side = None
            if asset_id == asset_id_up:
                up_book.update_from_raw(
                    bids, asks,
                    last_trade=Decimal(last_trade) if last_trade else None,
                )
                side = "UP"
            elif asset_id == asset_id_down:
                down_book.update_from_raw(
                    bids, asks,
                    last_trade=Decimal(last_trade) if last_trade else None,
                )
                side = "DOWN"
            else:
                continue

            # Check for fills on pending orders
            fills = self._check_fills_raw(
                market_slug, side, bids, asks,
                Decimal(last_trade) if last_trade else None,
            )
            for fill in fills:
                self._positions.record_fill(
                    market_slug=fill.market_slug,
                    side=fill.side,
                    price=fill.price,
                    size=fill.size,
                    fill_id=fill.order_id,
                    timestamp=fill.timestamp,
                    is_virtual=True,
                )

            # Check for arbitrage
            if not market_books.has_valid_books():
                continue

            position = self._positions.get_position(market_slug)
            opp = self._arb_calc.calculate(
                market_books,
                position.up_shares,
                position.down_shares,
            )

            if opp and opp.is_profitable:
                opportunities.append(opp)

                # Place simulated orders
                up_bid = market_books.up_book.best_bid
                down_bid = market_books.down_book.best_bid

                if up_bid:
                    self._fill_sim.place_order(
                        market_slug=market_slug,
                        side="UP",
                        price=up_bid[0],
                        size=opp.recommended_size,
                        queue_size=up_bid[1],
                    )
                    self._positions.orders_placed += 1
                    order_count += 1

                if down_bid:
                    self._fill_sim.place_order(
                        market_slug=market_slug,
                        side="DOWN",
                        price=down_bid[0],
                        size=opp.recommended_size,
                        queue_size=down_bid[1],
                    )
                    self._positions.orders_placed += 1
                    order_count += 1

        return {
            "market_slug": market_slug,
            "messages_processed": len(messages),
            "opportunities": opportunities,
            "orders_placed": order_count,
        }

    def print_report(self, result: BacktestResult) -> None:
        """Print formatted backtest report."""
        console.print()
        console.print("=" * 60)
        console.print("[bold]SYNTHETIC BACKTEST REPORT[/]")
        console.print("=" * 60)
        console.print()

        console.print(f"Fill Model: {result.fill_model}")
        console.print(f"Duration: {result.duration_seconds:.1f}s")
        console.print(f"Markets Tested: {result.markets_tested}")
        console.print(f"Messages Processed: {result.messages_processed:,}")
        console.print()

        console.print("-" * 40)
        console.print("[bold]EXECUTION METRICS[/]")
        console.print("-" * 40)
        console.print(f"Opportunities Detected: {result.opportunities_detected}")
        console.print(f"Orders Placed: {result.orders_placed}")
        console.print(f"Orders Filled: {result.orders_filled}")
        console.print(f"Fill Rate: {result.fill_rate:.1f}%")
        console.print()

        console.print("-" * 40)
        console.print("[bold]P&L SUMMARY[/]")
        console.print("-" * 40)
        console.print(f"Total UP Cost: ${result.total_up_cost:.2f}")
        console.print(f"Total DOWN Cost: ${result.total_down_cost:.2f}")
        console.print(f"Total Cost: ${result.total_cost:.2f}")
        console.print(f"Matched Pairs: {result.matched_pairs}")
        console.print()
        console.print(f"[bold green]GROSS P&L: ${result.gross_pnl:.2f}[/]")
        console.print(f"ROI: {result.gross_roi_pct:.2f}%")
        console.print()

        console.print("-" * 40)
        console.print("[bold]GABAGOOL COMPARISON[/]")
        console.print("-" * 40)
        console.print(f"His P&L ({result.gabagool_hours}h): ${result.gabagool_pnl:.2f}")

        if result.gross_pnl > 0:
            ratio = result.gross_pnl / result.gabagool_pnl
            console.print(f"Your P&L: ${result.gross_pnl:.2f}")
            console.print(f"Performance: {ratio*100:.1f}% of gabagool")
        console.print()

        # Pass/Fail assessment
        console.print("-" * 40)
        console.print("[bold]ASSESSMENT[/]")
        console.print("-" * 40)

        if result.gross_pnl > 0 and result.fill_rate > 30:
            console.print("[bold green]✓ PASS[/] - Profitable with good fill rate")
        elif result.gross_pnl > 0:
            console.print("[yellow]⚠ WARNING[/] - Profitable but low fill rate")
        else:
            console.print("[red]✗ FAIL[/] - Not profitable")

        console.print("=" * 60)


def run_backtest(
    data_dir: str | Path,
    fill_model: str = "queue_position",
    compare_gabagool: bool = True,
) -> BacktestResult:
    """
    Run backtest from command line.

    Args:
        data_dir: Directory containing orderbook JSON files
        fill_model: Fill simulation model
        compare_gabagool: Whether to load gabagool fills for comparison
    """
    data_path = Path(data_dir)

    if not data_path.exists():
        raise FileNotFoundError(f"Data directory not found: {data_path}")

    orderbook_files = list(data_path.glob("orderbook_*.json"))
    if not orderbook_files:
        raise FileNotFoundError(f"No orderbook files found in {data_path}")

    console.print(f"Found {len(orderbook_files)} orderbook files")

    gabagool_file = None
    if compare_gabagool:
        gabagool_file = data_path / "gabagool_fills_backup.json"
        if not gabagool_file.exists():
            gabagool_file = None

    tester = SyntheticTester(fill_model=FillModel(fill_model))
    result = tester.run(orderbook_files, gabagool_file)
    tester.print_report(result)

    return result
