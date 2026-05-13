"""
Fill simulation for paper trading and backtesting.

Models how passive limit orders would fill based on market activity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING
import random

from src.utils.logging import get_logger

if TYPE_CHECKING:
    from src.client.websocket import OrderbookUpdate

logger = get_logger(__name__)


class FillModel(str, Enum):
    """Fill probability models."""

    INSTANT = "instant"  # Fill immediately at bid (unrealistic upper bound)
    QUEUE_POSITION = "queue_position"  # Model queue position
    PRICE_IMPROVEMENT = "price_improvement"  # Model based on gabagool data


class OrderType(str, Enum):
    """Order execution type."""

    MAKER = "maker"  # Passive limit order (provides liquidity)
    TAKER = "taker"  # Aggressive order (crosses spread, takes liquidity)


@dataclass(slots=True)
class VirtualOrder:
    """Virtual limit order for paper trading."""

    order_id: str
    market_slug: str
    side: str  # "UP" or "DOWN"
    price: Decimal
    size: Decimal
    placed_at: datetime

    # Order type
    order_type: OrderType = OrderType.MAKER
    price_level: int = 0  # 0 = best bid, 1 = best bid - 1 cent, etc.

    # Queue tracking
    queue_ahead: Decimal = Decimal("0")

    # Fill state
    filled_size: Decimal = Decimal("0")
    filled_cost: Decimal = Decimal("0")
    status: str = "OPEN"  # OPEN, PARTIAL, FILLED, CANCELLED

    @property
    def remaining(self) -> Decimal:
        return self.size - self.filled_size

    @property
    def is_filled(self) -> bool:
        return self.filled_size >= self.size

    @property
    def avg_fill_price(self) -> Decimal | None:
        if self.filled_size > 0:
            return self.filled_cost / self.filled_size
        return None


@dataclass(slots=True)
class VirtualFill:
    """Record of virtual fill."""

    order_id: str
    market_slug: str
    side: str
    price: Decimal
    size: Decimal
    timestamp: datetime
    is_taker: bool = False  # True if this was a taker (aggressive) fill
    price_level: int = 0  # Which price level this fill came from


@dataclass
class FillSimulator:
    """
    Simulate fills for passive limit orders.

    Based on gabagool22 analysis:
    - Fills occur BETWEEN best_bid and best_ask
    - He gets price improvement (better than his limit price)
    - UP avg $0.6257 vs bid $0.55 (+14% into spread)
    - DOWN avg $0.3471 vs bid $0.44 (-21% better than bid)
    """

    model: FillModel = FillModel.QUEUE_POSITION
    latency_ms: int = 100  # Realistic latency in ms
    initial_queue_pct: float = 0.7  # Assume back of queue (HFT ahead of us)

    # Price improvement range (from gabagool calibration)
    min_improvement: Decimal = Decimal("-0.05")
    max_improvement: Decimal = Decimal("0.10")

    # State
    pending_orders: dict[str, VirtualOrder] = field(default_factory=dict)
    fills: list[VirtualFill] = field(default_factory=list)
    _order_counter: int = field(default=0, repr=False)

    def place_order(
        self,
        market_slug: str,
        side: str,
        price: Decimal,
        size: Decimal,
        queue_size: Decimal = Decimal("0"),
    ) -> VirtualOrder:
        """Place a virtual limit order."""
        self._order_counter += 1
        order_id = f"virtual_{self._order_counter}"

        # Estimate queue position
        queue_ahead = queue_size * Decimal(str(self.initial_queue_pct))

        order = VirtualOrder(
            order_id=order_id,
            market_slug=market_slug,
            side=side,
            price=price,
            size=size,
            placed_at=datetime.now(UTC),
            queue_ahead=queue_ahead,
        )

        self.pending_orders[order_id] = order
        logger.debug(
            "virtual_order_placed",
            order_id=order_id,
            side=side,
            price=str(price),
            size=str(size),
            queue_ahead=str(queue_ahead),
        )

        return order

    def place_taker_order(
        self,
        market_slug: str,
        side: str,
        price: Decimal,
        size: Decimal,
        ask_price: Decimal,
    ) -> VirtualFill | None:
        """
        Place a taker (aggressive) order that crosses the spread.

        Returns immediate fill at ask price (plus slippage).
        Taker orders have ~0.02% fee on Polymarket.
        """
        self._order_counter += 1
        order_id = f"taker_{self._order_counter}"

        # Taker fills immediately at ask price (or slightly worse due to slippage)
        slippage = Decimal(str(random.uniform(0, 0.005)))  # 0-0.5% slippage
        fill_price = ask_price + slippage

        # Taker fee simulation (~0.02%)
        taker_fee = fill_price * Decimal("0.0002")
        effective_price = fill_price + taker_fee

        fill = VirtualFill(
            order_id=order_id,
            market_slug=market_slug,
            side=side,
            price=effective_price,
            size=size,
            timestamp=datetime.now(UTC),
            is_taker=True,
        )

        self.fills.append(fill)
        logger.debug(
            "taker_order_filled",
            order_id=order_id,
            side=side,
            price=str(effective_price),
            size=str(size),
            ask_price=str(ask_price),
        )

        return fill

    def place_multilevel_orders(
        self,
        market_slug: str,
        side: str,
        best_bid: Decimal,
        size_per_level: Decimal,
        num_levels: int = 3,
        level_spacing: Decimal = Decimal("0.01"),
        queue_size: Decimal = Decimal("0"),
    ) -> list[VirtualOrder]:
        """
        Place orders at multiple price levels (market making style).

        Args:
            market_slug: Market identifier
            side: "UP" or "DOWN"
            best_bid: Current best bid price
            size_per_level: Order size at each level
            num_levels: Number of price levels (default 3)
            level_spacing: Price spacing between levels (default 1 cent)
            queue_size: Size at best bid for queue estimation

        Returns:
            List of placed orders
        """
        orders = []

        for level in range(num_levels):
            price = best_bid - (level_spacing * level)

            # Don't place orders below reasonable price
            if price <= Decimal("0.01"):
                break

            self._order_counter += 1
            order_id = f"virtual_{self._order_counter}"

            # Queue position improves at deeper levels (less competition)
            queue_factor = max(0.3, self.initial_queue_pct - (level * 0.15))
            queue_ahead = queue_size * Decimal(str(queue_factor))

            order = VirtualOrder(
                order_id=order_id,
                market_slug=market_slug,
                side=side,
                price=price,
                size=size_per_level,
                placed_at=datetime.now(UTC),
                order_type=OrderType.MAKER,
                price_level=level,
                queue_ahead=queue_ahead,
            )

            self.pending_orders[order_id] = order
            orders.append(order)

            logger.debug(
                "multilevel_order_placed",
                order_id=order_id,
                side=side,
                price=str(price),
                level=level,
            )

        return orders

    def process_update(
        self,
        market_slug: str,
        side: str,
        update: OrderbookUpdate,
    ) -> list[VirtualFill]:
        """
        Process orderbook update and check for fills.

        Args:
            market_slug: Market identifier
            side: "UP" or "DOWN"
            update: Orderbook update from WebSocket
        """
        new_fills = []

        for order_id, order in list(self.pending_orders.items()):
            if order.market_slug != market_slug or order.side != side:
                continue
            if order.is_filled:
                continue

            fill = self._check_fill(order, update)
            if fill:
                new_fills.append(fill)
                self.fills.append(fill)

                if order.is_filled:
                    del self.pending_orders[order_id]

        return new_fills

    def _check_fill(
        self,
        order: VirtualOrder,
        update: OrderbookUpdate,
    ) -> VirtualFill | None:
        """Check if order should fill based on update."""
        if self.model == FillModel.INSTANT:
            return self._instant_fill(order, update)
        elif self.model == FillModel.QUEUE_POSITION:
            return self._queue_fill(order, update)
        else:
            return self._price_improvement_fill(order, update)

    def _instant_fill(
        self,
        order: VirtualOrder,
        update: OrderbookUpdate,
    ) -> VirtualFill | None:
        """Instant fill if best ask <= our bid."""
        best_ask = update.best_ask
        if not best_ask:
            return None

        if best_ask.price <= order.price:
            # Fill at our price (conservative)
            fill_size = order.remaining
            fill_price = order.price

            order.filled_size += fill_size
            order.filled_cost += fill_size * fill_price
            order.status = "FILLED"

            return VirtualFill(
                order_id=order.order_id,
                market_slug=order.market_slug,
                side=order.side,
                price=fill_price,
                size=fill_size,
                timestamp=update.received_at,
            )
        return None

    def _queue_fill(
        self,
        order: VirtualOrder,
        update: OrderbookUpdate,
    ) -> VirtualFill | None:
        """Queue position based fill."""
        best_ask = update.best_ask
        if not best_ask:
            return None

        # If price traded through our level
        last_trade = update.last_trade_price
        if last_trade and last_trade <= order.price:
            # Assume some fill
            # Calibrated: gabagool does ~150/min across 50+ markets
            # We do ~50/min on 8 markets = proportionally realistic
            # Conservative estimate for real trading
            fill_prob = 0.50

            if random.random() < fill_prob:
                # Gabagool style: small partial fills (5-20 shares)
                max_partial = min(order.remaining, Decimal("20"))
                fill_size = max(Decimal("5"), max_partial)

                # Adverse selection: reduced for maker-style trading
                # Gabagool gets good fills as passive maker
                # Model as 0-1.5 cents worse (reduced from 2.5)
                adverse_selection = Decimal(str(random.uniform(0, 0.015)))
                fill_price = min(order.price + adverse_selection, last_trade + adverse_selection)

                order.filled_size += fill_size
                order.filled_cost += fill_size * fill_price

                if order.filled_size >= order.size:
                    order.status = "FILLED"
                else:
                    order.status = "PARTIAL"

                return VirtualFill(
                    order_id=order.order_id,
                    market_slug=order.market_slug,
                    side=order.side,
                    price=fill_price,
                    size=fill_size,
                    timestamp=update.received_at,
                )

        # If spread collapsed to our level
        if best_ask.price <= order.price:
            fill_size = order.remaining
            fill_price = best_ask.price  # Price improvement

            order.filled_size += fill_size
            order.filled_cost += fill_size * fill_price
            order.status = "FILLED"

            return VirtualFill(
                order_id=order.order_id,
                market_slug=order.market_slug,
                side=order.side,
                price=fill_price,
                size=fill_size,
                timestamp=update.received_at,
            )

        return None

    def _price_improvement_fill(
        self,
        order: VirtualOrder,
        update: OrderbookUpdate,
    ) -> VirtualFill | None:
        """
        Price improvement model based on gabagool data.

        Most realistic: accounts for typical fill patterns.
        """
        best_ask = update.best_ask
        if not best_ask:
            return None

        # Probability based on spread
        spread = best_ask.price - order.price
        if spread <= 0:
            # Crossed market - fill immediately
            fill_prob = 1.0
        else:
            # Lower probability with wider spread
            spread_factor = float(1 - spread)
            queue_factor = 1.0 / (1.0 + float(order.queue_ahead) / 100)
            fill_prob = min(0.7, max(0.1, spread_factor * queue_factor))

        if random.random() >= fill_prob:
            return None

        # Calculate fill price with improvement
        improvement = Decimal(
            str(random.uniform(float(self.min_improvement), float(self.max_improvement)))
        )
        fill_price = order.price + improvement
        fill_price = max(order.price * Decimal("0.95"), min(fill_price, best_ask.price))

        fill_size = order.remaining

        order.filled_size += fill_size
        order.filled_cost += fill_size * fill_price
        order.status = "FILLED"

        return VirtualFill(
            order_id=order.order_id,
            market_slug=order.market_slug,
            side=order.side,
            price=fill_price,
            size=fill_size,
            timestamp=update.received_at,
        )

    def cancel_all(self, market_slug: str | None = None) -> int:
        """Cancel all pending orders, optionally for specific market."""
        cancelled = 0

        for order_id, order in list(self.pending_orders.items()):
            if market_slug and order.market_slug != market_slug:
                continue
            order.status = "CANCELLED"
            del self.pending_orders[order_id]
            cancelled += 1

        return cancelled

    @property
    def total_fills(self) -> int:
        return len(self.fills)

    @property
    def pending_count(self) -> int:
        return len(self.pending_orders)

    def get_pnl_summary(self) -> dict:
        """Calculate P&L from all fills."""
        up_fills = [f for f in self.fills if f.side == "UP"]
        down_fills = [f for f in self.fills if f.side == "DOWN"]

        up_cost = sum(f.price * f.size for f in up_fills)
        down_cost = sum(f.price * f.size for f in down_fills)

        up_shares = sum(f.size for f in up_fills)
        down_shares = sum(f.size for f in down_fills)

        matched = min(up_shares, down_shares)
        total_cost = up_cost + down_cost

        # Calculate average fill prices
        up_avg = up_cost / up_shares if up_shares > 0 else Decimal("0")
        down_avg = down_cost / down_shares if down_shares > 0 else Decimal("0")
        combined_avg = up_avg + down_avg

        # P&L only for matched pairs (unmatched shares have unrealized value)
        matched_cost = (matched * up_avg) + (matched * down_avg) if matched > 0 else Decimal("0")
        gross_pnl = matched - matched_cost if matched > 0 else Decimal("0")

        # Unmatched shares value (at avg price - still have value)
        unmatched_up = up_shares - matched
        unmatched_down = down_shares - matched
        unmatched_value = (unmatched_up * up_avg) + (unmatched_down * down_avg)

        return {
            "total_fills": len(self.fills),
            "up_fills": len(up_fills),
            "down_fills": len(down_fills),
            "up_shares": up_shares,
            "down_shares": down_shares,
            "up_cost": up_cost,
            "down_cost": down_cost,
            "up_avg": up_avg,
            "down_avg": down_avg,
            "combined_avg": combined_avg,
            "total_cost": total_cost,
            "matched_pairs": matched,
            "matched_cost": matched_cost,
            "gross_pnl": gross_pnl,
            "gross_pnl_pct": (gross_pnl / matched_cost * 100) if matched_cost > 0 else Decimal("0"),
            "unmatched_value": unmatched_value,
        }
