"""
Gabagool Mode - Aggressive Market Making.

Mimics gabagool22's trading style:
- Many small orders (5-20 shares)
- Multiple price levels (5-10 levels deep)
- Continuous quoting (no waiting for "opportunities")
- 90%+ maker orders
- Fast requoting when prices move
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from rich.console import Console

from config.settings import get_settings
from src.client.rest_api import PolymarketAPI, Market
from src.client.websocket import PolymarketWebSocket, OrderbookUpdate
from src.core.orderbook import Orderbook, MarketOrderbooks
from src.testing.fill_simulator import FillSimulator, FillModel, VirtualFill, OrderType
from src.core.position import PositionTracker
from src.utils.logging import get_logger

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)
console = Console()


@dataclass
class GabagoolStats:
    """Trading statistics for gabagool mode."""

    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    messages_received: int = 0
    orders_placed: int = 0
    orders_cancelled: int = 0
    fills: int = 0
    requotes: int = 0


@dataclass
class GabagoolMode:
    """
    Aggressive Market Making - Gabagool Style.

    Key differences from normal paper trading:
    1. Places orders continuously, not just on "opportunities"
    2. Uses many small orders (5-20 shares) at multiple price levels
    3. No pending order blocking - always placing new orders
    4. Fast requoting when prices move (every update)
    5. Targets combined price of 0.97-0.98 (2-3% margin)
    """

    # Order sizing (gabagool uses 5-20 shares per order)
    min_order_size: int = 5
    max_order_size: int = 20

    # Price levels (gabagool quotes many levels deep - maximize fill opportunities)
    num_levels: int = 16
    level_spacing: Decimal = Decimal("0.01")  # 1 cent between levels

    # Quoting parameters
    max_spread_to_quote: Decimal = Decimal("0.15")  # Don't quote if spread > 15%
    min_price: Decimal = Decimal("0.02")  # Don't quote below 2 cents
    max_price: Decimal = Decimal("0.98")  # Don't quote above 98 cents

    # Risk limits
    max_position_per_side: Decimal = Decimal("5000")  # Max shares per side
    max_orders_per_side: int = 20  # Max pending orders per side per market

    # Timing - keep orders alive longer for more fills
    requote_threshold: Decimal = Decimal("0.03")  # Requote if price moved 3+ cents

    # Components
    _ws: PolymarketWebSocket = field(default_factory=PolymarketWebSocket)
    _fill_sim: FillSimulator = field(default_factory=lambda: FillSimulator(model=FillModel.QUEUE_POSITION))
    _positions: PositionTracker = field(default_factory=PositionTracker)

    # Market state
    _markets: dict[str, Market] = field(default_factory=dict)
    _orderbooks: dict[str, MarketOrderbooks] = field(default_factory=dict)
    _asset_to_market: dict[str, str] = field(default_factory=dict)
    _asset_to_side: dict[str, str] = field(default_factory=dict)

    # Order tracking
    _last_quoted_prices: dict[str, dict[str, Decimal]] = field(default_factory=dict)  # market -> side -> price

    # Stats
    _stats: GabagoolStats = field(default_factory=GabagoolStats)
    _running: bool = field(default=False, init=False)
    _status_interval: int = field(default=15, init=False)

    def __post_init__(self) -> None:
        """Initialize fill simulator for aggressive trading."""
        self._fill_sim = FillSimulator(
            model=FillModel.QUEUE_POSITION,
            initial_queue_pct=0.5,  # Better queue position with many small orders
        )

    async def start(self) -> None:
        """Start gabagool mode trading."""
        console.print("\n[bold magenta]═══════════════════════════════════════[/]")
        console.print("[bold magenta]   GABAGOOL MODE - AGGRESSIVE MM       [/]")
        console.print("[bold magenta]═══════════════════════════════════════[/]\n")

        console.print(f"Order size: {self.min_order_size}-{self.max_order_size} shares")
        console.print(f"Price levels: {self.num_levels}")
        console.print(f"Level spacing: {self.level_spacing}")
        console.print()

        self._running = True

        # Main trading loop with reconnection
        while self._running:
            try:
                await self._discover_markets()

                if not self._markets:
                    console.print("[yellow]No markets found. Waiting...[/]")
                    await asyncio.sleep(30)
                    continue

                async with self._ws:
                    assets = list(self._asset_to_market.keys())
                    if assets:
                        await self._ws.subscribe(assets)
                        console.print(f"[green]Subscribed to {len(assets)} assets[/]")

                    # Run trading loop
                    await asyncio.gather(
                        self._run_loop(),
                        self._periodic_status(),
                        self._periodic_market_refresh(),
                    )
            except Exception as e:
                logger.warning("trading_error", error=str(e))
                console.print(f"[yellow]Error: {e}. Reconnecting...[/]")
                await asyncio.sleep(5)

    async def _discover_markets(self) -> None:
        """Discover 15-minute markets."""
        try:
            async with PolymarketAPI() as api:
                markets = await api.get_all_crypto_15min_markets()

            if markets:
                for market in markets:
                    if market.slug not in self._markets:
                        self._setup_market(market)

                console.print(f"[green]Tracking {len(self._markets)} markets[/]")

        except Exception as e:
            logger.warning("market_discovery_error", error=str(e))

    def _setup_market(self, market: Market) -> None:
        """Setup tracking for a market."""
        self._markets[market.slug] = market
        self._orderbooks[market.slug] = MarketOrderbooks.create(
            market_slug=market.slug,
            up_asset_id=market.token_id_up,
            down_asset_id=market.token_id_down,
        )
        self._asset_to_market[market.token_id_up] = market.slug
        self._asset_to_market[market.token_id_down] = market.slug
        self._asset_to_side[market.token_id_up] = "UP"
        self._asset_to_side[market.token_id_down] = "DOWN"
        self._last_quoted_prices[market.slug] = {"UP": Decimal("0"), "DOWN": Decimal("0")}

    async def _run_loop(self) -> None:
        """Main trading loop - process every orderbook update."""
        async for update in self._ws.updates():
            if not self._running:
                break

            self._stats.messages_received += 1

            # Process update
            await self._process_update(update)

    async def _process_update(self, update: OrderbookUpdate) -> None:
        """Process orderbook update and manage quotes."""
        asset_id = update.asset_id

        if asset_id not in self._asset_to_market:
            return

        market_slug = self._asset_to_market[asset_id]
        side = self._asset_to_side[asset_id]
        market_books = self._orderbooks[market_slug]

        # Update orderbook
        if side == "UP":
            market_books.up_book.update_from_ws(update)
        else:
            market_books.down_book.update_from_ws(update)

        # Check for fills
        fills = self._fill_sim.process_update(market_slug, side, update)
        for fill in fills:
            self._record_fill(fill)

        # Manage quotes for this side
        await self._manage_quotes(market_slug, side, market_books)

    async def _manage_quotes(
        self,
        market_slug: str,
        side: str,
        market_books: MarketOrderbooks,
    ) -> None:
        """Manage quotes for a side - gabagool style."""
        book = market_books.up_book if side == "UP" else market_books.down_book
        best_bid = book.best_bid

        if not best_bid:
            return

        bid_price, bid_size = best_bid

        # Skip if price is out of range
        if bid_price < self.min_price or bid_price > self.max_price:
            return

        # Check if we need to requote (price moved significantly)
        last_price = self._last_quoted_prices[market_slug][side]
        price_diff = abs(bid_price - last_price)

        if price_diff >= self.requote_threshold or last_price == 0:
            # Cancel old orders for this side
            cancelled = self._cancel_orders_for_side(market_slug, side)
            if cancelled > 0:
                self._stats.orders_cancelled += cancelled
                self._stats.requotes += 1

            # Place new orders at multiple levels
            await self._place_multilevel_quotes(market_slug, side, bid_price, bid_size)
            self._last_quoted_prices[market_slug][side] = bid_price

    async def _place_multilevel_quotes(
        self,
        market_slug: str,
        side: str,
        best_bid: Decimal,
        queue_size: Decimal,
    ) -> None:
        """Place orders at multiple price levels - gabagool style."""
        # Check position limits
        position = self._positions.get_position(market_slug)
        current_pos = position.up_shares if side == "UP" else position.down_shares

        if current_pos >= self.max_position_per_side:
            return

        # Count existing orders for this side
        existing_count = sum(
            1 for o in self._fill_sim.pending_orders.values()
            if o.market_slug == market_slug and o.side == side
        )

        if existing_count >= self.max_orders_per_side:
            return

        # Place orders at multiple levels
        orders_to_place = min(
            self.num_levels,
            self.max_orders_per_side - existing_count
        )

        for level in range(orders_to_place):
            price = best_bid - (self.level_spacing * level)

            if price < self.min_price:
                break

            # Random order size (gabagool style: 5-20 shares)
            size = Decimal(random.randint(self.min_order_size, self.max_order_size))

            # Queue gets better at deeper levels
            queue_factor = max(0.3, 0.7 - (level * 0.1))
            queue_ahead = queue_size * Decimal(str(queue_factor))

            self._fill_sim._order_counter += 1
            order_id = f"gab_{self._fill_sim._order_counter}"

            from src.testing.fill_simulator import VirtualOrder
            order = VirtualOrder(
                order_id=order_id,
                market_slug=market_slug,
                side=side,
                price=price,
                size=size,
                placed_at=datetime.now(UTC),
                order_type=OrderType.MAKER,
                price_level=level,
                queue_ahead=queue_ahead,
            )

            self._fill_sim.pending_orders[order_id] = order
            self._stats.orders_placed += 1

        logger.debug(
            "multilevel_quotes_placed",
            market=market_slug,
            side=side,
            levels=orders_to_place,
            best_price=str(best_bid),
        )

    def _cancel_orders_for_side(self, market_slug: str, side: str) -> int:
        """Cancel all orders for a market/side."""
        to_cancel = [
            oid for oid, o in self._fill_sim.pending_orders.items()
            if o.market_slug == market_slug and o.side == side
        ]

        for oid in to_cancel:
            del self._fill_sim.pending_orders[oid]

        return len(to_cancel)

    def _record_fill(self, fill: VirtualFill) -> None:
        """Record a fill and update positions."""
        self._positions.record_fill(
            market_slug=fill.market_slug,
            side=fill.side,
            price=fill.price,
            size=fill.size,
            fill_id=fill.order_id,
            timestamp=fill.timestamp,
            is_virtual=True,
        )
        self._stats.fills += 1

        # Log fill
        pnl = self._positions.total_gross_pnl
        console.print(
            f"[green][FILL][/] {fill.side} {fill.size:.0f} @ ${fill.price:.4f} | "
            f"P&L: ${pnl:.2f}"
        )

    async def _periodic_status(self) -> None:
        """Print periodic status updates."""
        while self._running:
            await asyncio.sleep(self._status_interval)
            self._print_status()

    def _print_status(self) -> None:
        """Print current status."""
        duration = datetime.now(UTC) - self._stats.started_at
        minutes = duration.total_seconds() / 60

        summary = self._positions.summary()
        fills_per_min = self._stats.fills / minutes if minutes > 0 else 0

        console.print()
        console.print("─" * 50)
        console.print(f"[bold cyan]GABAGOOL MODE STATUS | {duration}[/]")
        console.print("─" * 50)
        console.print(f"Messages: {self._stats.messages_received:,}")
        console.print(f"Orders Placed: {self._stats.orders_placed:,}")
        console.print(f"Requotes: {self._stats.requotes:,}")
        console.print(f"Fills: {self._stats.fills:,} ({fills_per_min:.1f}/min)")
        console.print(f"Pending: {len(self._fill_sim.pending_orders)}")
        console.print()
        console.print(f"UP: {summary['total_up_shares']} | DOWN: {summary['total_down_shares']}")
        console.print(f"Matched: {summary['matched_pairs']} pairs")
        console.print(f"Gross P&L: {summary['gross_pnl']}")
        console.print(f"ROI: {summary['gross_roi']}")
        console.print("─" * 50)

    async def _periodic_market_refresh(self) -> None:
        """Refresh markets periodically."""
        while self._running:
            await asyncio.sleep(60)
            await self._discover_markets()

    def stop(self) -> None:
        """Stop trading."""
        self._running = False
        console.print("\n[yellow]Stopping gabagool mode...[/]")


async def run_gabagool_mode(duration_minutes: int = 10) -> None:
    """Run gabagool mode for specified duration."""
    trader = GabagoolMode()

    try:
        await asyncio.wait_for(trader.start(), timeout=duration_minutes * 60)
    except asyncio.TimeoutError:
        console.print(f"\n[yellow]Duration limit reached ({duration_minutes} min)[/]")
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted by user[/]")
    finally:
        trader.stop()
        trader._print_status()


if __name__ == "__main__":
    import sys

    duration = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    asyncio.run(run_gabagool_mode(duration))
