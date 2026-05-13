"""
Paper Trading Engine - Live simulation without real orders.

Connects to real WebSocket, processes real orderbook data,
but places virtual orders and simulates fills.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.panel import Panel

from config.settings import get_settings
from src.client.rest_api import PolymarketAPI, Market
from src.client.websocket import PolymarketWebSocket, OrderbookUpdate
from src.core.orderbook import Orderbook, MarketOrderbooks
from src.core.arbitrage import ArbitrageCalculator
from src.core.position import PositionTracker
from src.testing.fill_simulator import FillSimulator, FillModel
from src.utils.logging import get_logger

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)
console = Console()


@dataclass
class PaperTraderStats:
    """Paper trading session statistics."""

    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    opportunities_detected: int = 0
    orders_placed: int = 0
    messages_received: int = 0


@dataclass
class PaperTrader:
    """
    Paper Trading Engine.

    Uses real market data but trades virtually.
    Perfect for strategy validation before risking real capital.
    """

    # Configuration
    order_size: int = 100
    max_combined: Decimal = Decimal("0.99")
    fill_model: FillModel = FillModel.QUEUE_POSITION
    markets_filter: str = "all"  # "btc", "eth", "sol", "xrp", or "all" (btc+eth+sol+xrp)

    # Advanced trading options (gabagool-style)
    # Gabagool is 90%+ MAKER - he gets better prices via passive limit orders
    use_taker_orders: bool = True  # Enable aggressive taker orders
    use_multilevel: bool = True  # Enable multi-level market making
    taker_threshold: Decimal = Decimal("0.94")  # Use taker only for EXCELLENT opportunities (4%+ margin)
    num_price_levels: int = 3  # Number of price levels for multilevel
    size_per_level: int = 50  # Order size per level (total = size_per_level * num_levels)

    # Components
    _ws: PolymarketWebSocket = field(default_factory=PolymarketWebSocket)
    _api: PolymarketAPI | None = field(default=None, init=False)
    _arb_calc: ArbitrageCalculator = field(default_factory=ArbitrageCalculator)
    _fill_sim: FillSimulator = field(default_factory=lambda: FillSimulator())
    _positions: PositionTracker = field(default_factory=PositionTracker)

    # Market state
    _markets: dict[str, Market] = field(default_factory=dict)
    _orderbooks: dict[str, MarketOrderbooks] = field(default_factory=dict)
    _asset_to_market: dict[str, str] = field(default_factory=dict)
    _asset_to_side: dict[str, str] = field(default_factory=dict)
    _market_expiry: dict[str, int] = field(default_factory=dict)  # slug -> unix timestamp
    _last_prices: dict[str, Decimal] = field(default_factory=dict)  # slug -> last UP price

    # Stats
    _stats: PaperTraderStats = field(default_factory=PaperTraderStats)

    # Control
    _running: bool = field(default=False, init=False)
    _status_interval: int = field(default=30, init=False)  # seconds

    def __post_init__(self) -> None:
        """Initialize fill simulator with configured model."""
        self._fill_sim = FillSimulator(model=self.fill_model)

        settings = get_settings()
        self.order_size = settings.trading.order_size_shares
        self.max_combined = settings.trading.min_combined_threshold

    async def start(self) -> None:
        """Start paper trading session."""
        console.print(Panel.fit(
            "[bold green]PAPER TRADING MODE[/]\n"
            "[dim]No real money at risk[/]",
            title="Polymarket Arbitrage Bot",
        ))

        console.print(f"Order size: {self.order_size} shares")
        console.print(f"Max combined price: ${self.max_combined}")
        console.print(f"Fill model: {self.fill_model.value}")
        console.print()

        self._running = True
        self._stats = PaperTraderStats()

        try:
            await self._run_with_market_discovery()
        except KeyboardInterrupt:
            console.print("\n[yellow]Stopping paper trading...[/]")
        except Exception as e:
            logger.exception("paper_trading_error", error=str(e))
            console.print(f"[red]Error: {e}[/]")
        finally:
            self._running = False
            self._print_final_report()

    async def _run_with_market_discovery(self) -> None:
        """Run with continuous market discovery."""
        market_poll_interval = 30  # seconds
        last_market_check = datetime.min.replace(tzinfo=UTC)

        while self._running:
            now = datetime.now(UTC)

            # Check for new markets periodically
            if (now - last_market_check).total_seconds() >= market_poll_interval:
                await self._discover_markets()
                last_market_check = now

            # If no markets, wait and retry
            if not self._markets:
                console.print(
                    f"[yellow]No active BTC 15-min markets. "
                    f"Waiting {market_poll_interval}s...[/]"
                )
                await asyncio.sleep(market_poll_interval)
                continue

            # Connect and run
            try:
                async with self._ws as ws:
                    asset_ids = list(self._asset_to_market.keys())
                    if asset_ids:
                        await ws.subscribe(asset_ids)
                        console.print(f"[green]Subscribed to {len(asset_ids)} assets[/]")
                        await self._run_loop()
            except Exception as e:
                logger.warning("ws_error_retrying", error=str(e))
                console.print(f"[yellow]WebSocket error: {e}. Retrying...[/]")
                await asyncio.sleep(5)

    async def _discover_markets(self) -> None:
        """Discover and setup new markets."""
        try:
            async with PolymarketAPI() as api:
                # Get markets based on filter
                if self.markets_filter == "btc":
                    markets = await api.get_btc_15min_markets()
                elif self.markets_filter == "eth":
                    markets = await api.get_eth_15min_markets()
                elif self.markets_filter == "sol":
                    markets = await api.get_sol_15min_markets()
                elif self.markets_filter == "xrp":
                    markets = await api.get_xrp_15min_markets()
                else:  # "all" = btc + eth + sol + xrp
                    markets = await api.get_all_crypto_15min_markets()

                # Fallback to any binary markets for testing
                if not markets:
                    markets = await api.get_binary_markets(limit=5)
                    if markets:
                        console.print("[yellow]No 15-min markets. Using other binary markets for testing.[/]")

            if markets:
                new_count = 0
                for market in markets:
                    if market.slug not in self._markets:
                        self._setup_market(market)
                        new_count += 1

                if new_count > 0:
                    console.print(f"[green]Found {new_count} new markets (total: {len(self._markets)})[/]")
            else:
                # Clear stale markets
                if self._markets:
                    console.print("[dim]Markets expired, clearing...[/]")
                    self._markets.clear()
                    self._orderbooks.clear()
                    self._asset_to_market.clear()
                    self._asset_to_side.clear()

        except Exception as e:
            logger.warning("market_discovery_error", error=str(e))

    def _setup_market(self, market: Market) -> None:
        """Setup tracking for a market."""
        self._markets[market.slug] = market

        # Create orderbooks
        self._orderbooks[market.slug] = MarketOrderbooks.create(
            market_slug=market.slug,
            up_asset_id=market.token_id_up,
            down_asset_id=market.token_id_down,
        )

        # Map assets to market/side
        self._asset_to_market[market.token_id_up] = market.slug
        self._asset_to_market[market.token_id_down] = market.slug
        self._asset_to_side[market.token_id_up] = "UP"
        self._asset_to_side[market.token_id_down] = "DOWN"

        # Parse expiry time from slug (e.g., "btc-updown-15m-1766265300")
        # Market expires 15 minutes (900 seconds) after the start timestamp
        try:
            parts = market.slug.split("-")
            start_ts = int(parts[-1])
            expiry_ts = start_ts + 900  # 15 minutes
            self._market_expiry[market.slug] = expiry_ts
        except (ValueError, IndexError):
            # Default to 15 minutes from now if can't parse
            self._market_expiry[market.slug] = int(time.time()) + 900

        logger.info("tracking_market", slug=market.slug, expiry=self._market_expiry[market.slug])

    async def _refresh_markets(self) -> None:
        """Refresh markets - discover new ones and subscribe."""
        old_assets = set(self._asset_to_market.keys())

        await self._discover_markets()

        # Subscribe to any new assets
        new_assets = set(self._asset_to_market.keys()) - old_assets
        if new_assets and self._ws.is_connected:
            await self._ws.subscribe(list(new_assets))
            logger.info("subscribed_new_assets", count=len(new_assets))

    def _check_expired_markets(self) -> None:
        """Check for and settle expired markets."""
        now_ts = int(time.time())
        expired_slugs = []

        for slug, expiry_ts in list(self._market_expiry.items()):
            if now_ts >= expiry_ts:
                expired_slugs.append(slug)

        for slug in expired_slugs:
            self._settle_expired_market(slug)

    def _settle_expired_market(self, market_slug: str) -> None:
        """Settle an expired market with simulated outcome."""
        # Determine winner based on last known UP price
        # If UP price > 0.5, UP likely won; else DOWN likely won
        last_up_price = self._last_prices.get(market_slug, Decimal("0.5"))

        # Simulate outcome: use price as probability
        # Higher UP price = higher chance UP wins
        up_prob = float(last_up_price)
        winning_side = "UP" if random.random() < up_prob else "DOWN"

        # Settle position
        settlement = self._positions.settle_market(market_slug, winning_side)

        if settlement:
            console.print(
                f"[yellow]MARKET EXPIRED[/] {market_slug} | "
                f"Winner: {winning_side} | "
                f"Matched P&L: ${settlement['matched_pnl']:.2f} | "
                f"Unmatched P&L: ${settlement['unmatched_pnl'] - settlement['lost_cost']:.2f} | "
                f"[bold]Total: ${settlement['total_pnl']:.2f}[/]"
            )
            logger.info(
                "market_settled",
                slug=market_slug,
                winner=winning_side,
                total_pnl=str(settlement['total_pnl']),
                realized_pnl=str(self._positions.realized_pnl),
            )

        # Clean up market tracking
        if market_slug in self._markets:
            market = self._markets[market_slug]
            # Remove asset mappings
            if market.token_id_up in self._asset_to_market:
                del self._asset_to_market[market.token_id_up]
                del self._asset_to_side[market.token_id_up]
            if market.token_id_down in self._asset_to_market:
                del self._asset_to_market[market.token_id_down]
                del self._asset_to_side[market.token_id_down]
            del self._markets[market_slug]

        if market_slug in self._orderbooks:
            del self._orderbooks[market_slug]
        if market_slug in self._market_expiry:
            del self._market_expiry[market_slug]
        if market_slug in self._last_prices:
            del self._last_prices[market_slug]

    async def _run_loop(self) -> None:
        """Main processing loop."""
        last_status = datetime.now(UTC)
        last_market_refresh = datetime.now(UTC)
        last_expiry_check = datetime.now(UTC)
        market_refresh_interval = 60  # Check for new markets every 60 seconds
        expiry_check_interval = 10  # Check for expired markets every 10 seconds

        async for update in self._ws.updates():
            if not self._running:
                break

            self._stats.messages_received += 1

            # Process update
            await self._process_update(update)

            # Periodic status
            now = datetime.now(UTC)
            if (now - last_status).total_seconds() >= self._status_interval:
                self._print_status()
                last_status = now

            # Check for expired markets
            if (now - last_expiry_check).total_seconds() >= expiry_check_interval:
                self._check_expired_markets()
                last_expiry_check = now

            # Periodic market refresh - discover new 15-min markets
            if (now - last_market_refresh).total_seconds() >= market_refresh_interval:
                await self._refresh_markets()
                last_market_refresh = now

    async def _process_update(self, update: OrderbookUpdate) -> None:
        """Process orderbook update."""
        asset_id = update.asset_id

        if asset_id not in self._asset_to_market:
            return

        market_slug = self._asset_to_market[asset_id]
        side = self._asset_to_side[asset_id]
        market_books = self._orderbooks[market_slug]

        # Update orderbook
        if side == "UP":
            market_books.up_book.update_from_ws(update)
            # Track last UP price for settlement outcome simulation
            best_bid = market_books.up_book.best_bid
            if best_bid:
                self._last_prices[market_slug] = best_bid[0]
        else:
            market_books.down_book.update_from_ws(update)

        # Check for fills on pending orders
        fills = self._fill_sim.process_update(market_slug, side, update)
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
            self._log_fill(fill)

        # Check for new arbitrage opportunities
        self._check_arbitrage(market_slug)

    def _check_arbitrage(self, market_slug: str) -> None:
        """Check for arbitrage opportunity in market."""
        market_books = self._orderbooks[market_slug]

        if not market_books.has_valid_books():
            return

        # Latency simulation: opportunity may disappear before our order arrives
        # In fast markets, ~100ms latency means ~15-20% of opportunities are stale
        # Reduced from 25% after shadow test calibration - gabagool trades more aggressively
        latency_miss_rate = 0.18  # 18% of opportunities missed due to latency
        if random.random() < latency_miss_rate:
            return  # Opportunity disappeared before our order could arrive

        # Cancel stale orders before checking for new opportunities
        self._cancel_stale_orders(market_slug, market_books)

        # Get current position
        position = self._positions.get_position(market_slug)

        # Calculate opportunity
        opp = self._arb_calc.calculate(
            market_books,
            position.up_shares,
            position.down_shares,
        )

        if not opp or not opp.is_profitable:
            return

        # Check if we already have pending orders
        has_pending_up = any(
            o.market_slug == market_slug and o.side == "UP"
            for o in self._fill_sim.pending_orders.values()
        )
        has_pending_down = any(
            o.market_slug == market_slug and o.side == "DOWN"
            for o in self._fill_sim.pending_orders.values()
        )

        if has_pending_up and has_pending_down:
            return

        self._stats.opportunities_detected += 1
        self._log_opportunity(opp)

        # Place virtual orders
        up_bid = market_books.up_book.best_bid
        down_bid = market_books.down_book.best_bid
        up_ask = market_books.up_book.best_ask
        down_ask = market_books.down_book.best_ask

        # Check position balance before placing orders
        can_buy_up = self._arb_calc.should_buy_side(
            "UP", position.up_shares, position.down_shares
        )
        can_buy_down = self._arb_calc.should_buy_side(
            "DOWN", position.up_shares, position.down_shares
        )

        # Decide strategy based on opportunity quality
        use_taker = (
            self.use_taker_orders
            and opp.combined_price <= self.taker_threshold
        )

        # === TAKER STRATEGY ===
        # For excellent opportunities, cross the spread immediately
        if use_taker:
            if not has_pending_up and up_ask and can_buy_up:
                fill = self._fill_sim.place_taker_order(
                    market_slug=market_slug,
                    side="UP",
                    price=up_bid[0] if up_bid else up_ask[0],
                    size=Decimal(self.order_size),
                    ask_price=up_ask[0],
                )
                if fill:
                    self._positions.record_fill(
                        market_slug=fill.market_slug,
                        side=fill.side,
                        price=fill.price,
                        size=fill.size,
                        fill_id=fill.order_id,
                        timestamp=fill.timestamp,
                        is_virtual=True,
                    )
                    self._stats.orders_placed += 1
                    self._positions.orders_placed += 1
                    console.print(
                        f"[magenta][TAKER FILL][/] UP {fill.size} @ ${fill.price:.4f}"
                    )

            if not has_pending_down and down_ask and can_buy_down:
                fill = self._fill_sim.place_taker_order(
                    market_slug=market_slug,
                    side="DOWN",
                    price=down_bid[0] if down_bid else down_ask[0],
                    size=Decimal(self.order_size),
                    ask_price=down_ask[0],
                )
                if fill:
                    self._positions.record_fill(
                        market_slug=fill.market_slug,
                        side=fill.side,
                        price=fill.price,
                        size=fill.size,
                        fill_id=fill.order_id,
                        timestamp=fill.timestamp,
                        is_virtual=True,
                    )
                    self._stats.orders_placed += 1
                    self._positions.orders_placed += 1
                    console.print(
                        f"[magenta][TAKER FILL][/] DOWN {fill.size} @ ${fill.price:.4f}"
                    )
            return  # Taker orders are done, no need for maker orders

        # === MULTILEVEL MAKER STRATEGY ===
        # Place orders at multiple price levels
        if self.use_multilevel:
            if not has_pending_up and up_bid and can_buy_up:
                orders = self._fill_sim.place_multilevel_orders(
                    market_slug=market_slug,
                    side="UP",
                    best_bid=up_bid[0],
                    size_per_level=Decimal(self.size_per_level),
                    num_levels=self.num_price_levels,
                    queue_size=up_bid[1],
                )
                self._stats.orders_placed += len(orders)
                self._positions.orders_placed += len(orders)
                logger.info(
                    "multilevel_orders_placed",
                    side="UP",
                    count=len(orders),
                    best_price=str(up_bid[0]),
                )

            if not has_pending_down and down_bid and can_buy_down:
                orders = self._fill_sim.place_multilevel_orders(
                    market_slug=market_slug,
                    side="DOWN",
                    best_bid=down_bid[0],
                    size_per_level=Decimal(self.size_per_level),
                    num_levels=self.num_price_levels,
                    queue_size=down_bid[1],
                )
                self._stats.orders_placed += len(orders)
                self._positions.orders_placed += len(orders)
                logger.info(
                    "multilevel_orders_placed",
                    side="DOWN",
                    count=len(orders),
                    best_price=str(down_bid[0]),
                )
            return

        # === SINGLE MAKER ORDER (fallback) ===
        if not has_pending_up and up_bid and can_buy_up:
            self._fill_sim.place_order(
                market_slug=market_slug,
                side="UP",
                price=up_bid[0],
                size=Decimal(self.order_size),
                queue_size=up_bid[1],
            )
            self._stats.orders_placed += 1
            self._positions.orders_placed += 1
            logger.info(
                "order_placed",
                side="UP",
                price=str(up_bid[0]),
                size=self.order_size,
            )

        if not has_pending_down and down_bid and can_buy_down:
            self._fill_sim.place_order(
                market_slug=market_slug,
                side="DOWN",
                price=down_bid[0],
                size=Decimal(self.order_size),
                queue_size=down_bid[1],
            )
            self._stats.orders_placed += 1
            self._positions.orders_placed += 1
            logger.info(
                "order_placed",
                side="DOWN",
                price=str(down_bid[0]),
                size=self.order_size,
            )

    def _log_opportunity(self, opp) -> None:
        """Log detected opportunity."""
        console.print(
            f"[cyan][OPPORTUNITY][/] {opp.market_slug[:40]} | "
            f"UP: ${opp.up_bid_price:.2f} + DOWN: ${opp.down_bid_price:.2f} = "
            f"${opp.combined_price:.4f} | "
            f"Margin: {opp.gross_margin_pct:.2f}%"
        )

    def _log_fill(self, fill) -> None:
        """Log virtual fill."""
        pnl = self._positions.total_gross_pnl
        console.print(
            f"[green][FILL][/] {fill.side} {fill.size} @ ${fill.price:.4f} | "
            f"P&L: ${pnl:.2f}"
        )

    def _cancel_stale_orders(self, market_slug: str, market_books) -> None:
        """
        Cancel orders that are too far from current best bid.

        When market moves significantly, old orders become stale and
        block new orders at competitive prices.
        """
        stale_threshold = Decimal("0.05")  # 5% price difference = stale (was 8%)

        up_bid = market_books.up_book.best_bid
        down_bid = market_books.down_book.best_bid

        orders_to_cancel = []

        for order_id, order in self._fill_sim.pending_orders.items():
            if order.market_slug != market_slug:
                continue

            # Get current bid for this side
            if order.side == "UP":
                if not up_bid:
                    continue
                current_bid = up_bid[0]
            else:
                if not down_bid:
                    continue
                current_bid = down_bid[0]

            # Check if order price is stale (too far from current bid)
            price_diff = abs(order.price - current_bid)
            if price_diff > stale_threshold:
                orders_to_cancel.append(order_id)
                logger.info(
                    "cancelling_stale_order",
                    order_id=order_id,
                    side=order.side,
                    order_price=str(order.price),
                    current_bid=str(current_bid),
                    diff=str(price_diff),
                )

        # Cancel stale orders
        for order_id in orders_to_cancel:
            if order_id in self._fill_sim.pending_orders:
                del self._fill_sim.pending_orders[order_id]

    def _print_status(self) -> None:
        """Print current status."""
        duration = datetime.now(UTC) - self._stats.started_at
        hours = duration.total_seconds() / 3600

        summary = self._positions.summary()

        console.print()
        console.print("-" * 50)
        console.print(f"[bold]PAPER TRADING STATUS[/] | Runtime: {duration}")
        console.print("-" * 50)
        console.print(f"Messages: {self._stats.messages_received:,}")
        console.print(f"Opportunities: {self._stats.opportunities_detected}")
        console.print(f"Orders Placed: {self._stats.orders_placed}")
        console.print(f"Fills: {summary['total_fills']}")
        console.print(f"Fill Rate: {summary['fill_rate']}")
        console.print()
        console.print(f"UP: {summary['total_up_shares']} shares")
        console.print(f"DOWN: {summary['total_down_shares']} shares")
        console.print(f"Matched: {summary['matched_pairs']} pairs")
        console.print()
        console.print(f"[bold]UNREALIZED P&L: {summary['gross_pnl']}[/]")
        console.print(f"[bold green]REALIZED P&L: ${self._positions.realized_pnl:.2f}[/]")
        console.print(f"Settlements: {len(self._positions.settlements)}")
        console.print(f"ROI: {summary['gross_roi']}")
        if hours > 0:
            console.print(f"Hourly: {summary['hourly_pnl']}")
        console.print("-" * 50)
        console.print()

    def _print_final_report(self) -> None:
        """Print final session report."""
        duration = datetime.now(UTC) - self._stats.started_at
        hours = duration.total_seconds() / 3600

        console.print()
        console.print("=" * 60)
        console.print("[bold]PAPER TRADING FINAL REPORT[/]")
        console.print("=" * 60)
        console.print(f"Session Duration: {duration}")
        console.print(f"Markets Tracked: {len(self._markets)}")
        console.print()

        console.print("-" * 40)
        console.print("[bold]EXECUTION STATS[/]")
        console.print("-" * 40)
        console.print(f"Messages Received: {self._stats.messages_received:,}")
        console.print(f"Opportunities Detected: {self._stats.opportunities_detected}")
        console.print(f"Orders Placed: {self._stats.orders_placed}")

        summary = self._positions.summary()
        console.print(f"Orders Filled: {summary['total_fills']}")
        console.print(f"Fill Rate: {summary['fill_rate']}")
        console.print()

        console.print("-" * 40)
        console.print("[bold]POSITION SUMMARY[/]")
        console.print("-" * 40)
        console.print(f"Total UP Shares: {summary['total_up_shares']}")
        console.print(f"Total DOWN Shares: {summary['total_down_shares']}")
        console.print(f"Total Cost: {summary['total_cost']}")
        console.print(f"Matched Pairs: {summary['matched_pairs']}")
        console.print()

        console.print("-" * 40)
        console.print("[bold]P&L SUMMARY[/]")
        console.print("-" * 40)
        console.print(f"[bold green]GROSS P&L: {summary['gross_pnl']}[/]")
        console.print(f"ROI: {summary['gross_roi']}")
        if hours > 0:
            console.print(f"Hourly Rate: {summary['hourly_pnl']}")
            console.print(f"Projected Daily: {summary['daily_pnl']}")
        console.print()

        console.print("-" * 40)
        console.print("[bold]GABAGOOL COMPARISON[/]")
        console.print("-" * 40)
        console.print("[dim]His stats (3.2 hours):[/]")
        console.print("  Gross P&L: $619.53")
        console.print("  Hourly: $193/hr")
        console.print("  Combined Avg: $0.9727")
        console.print()

        if hours > 0:
            hourly = self._positions.hourly_pnl
            gabagool_hourly = Decimal("193")
            ratio = hourly / gabagool_hourly if gabagool_hourly > 0 else Decimal("0")
            console.print(f"Your hourly: ${hourly:.2f}/hr")
            console.print(f"Performance vs Gabagool: {ratio*100:.1f}%")

        console.print("=" * 60)


async def run_paper_trading(
    duration_minutes: int = 0,
    order_size: int = 100,
    max_combined: float = 0.99,
    fill_model: str = "queue_position",
) -> None:
    """
    Run paper trading session.

    Args:
        duration_minutes: Session duration (0 = unlimited)
        order_size: Order size in shares
        max_combined: Max combined price threshold
        fill_model: Fill simulation model
    """
    trader = PaperTrader(
        order_size=order_size,
        max_combined=Decimal(str(max_combined)),
        fill_model=FillModel(fill_model),
    )

    if duration_minutes > 0:
        try:
            await asyncio.wait_for(
                trader.start(),
                timeout=duration_minutes * 60,
            )
        except TimeoutError:
            console.print(f"\n[yellow]Duration limit reached ({duration_minutes} min)[/]")
    else:
        await trader.start()
