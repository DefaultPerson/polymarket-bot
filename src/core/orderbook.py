"""
Orderbook state management for Polymarket markets.

Maintains efficient orderbook representation for UP and DOWN sides
of binary prediction markets.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sortedcontainers import SortedDict

if TYPE_CHECKING:
    from src.client.websocket import OrderbookUpdate


@dataclass(slots=True)
class Orderbook:
    """
    Efficient orderbook for a single asset.

    Uses SortedDict for O(log n) best price access.
    """

    asset_id: str
    side: str  # "UP" or "DOWN"

    # Bids sorted descending (highest first)
    # Asks sorted ascending (lowest first)
    _bids: SortedDict = field(default_factory=lambda: SortedDict(lambda x: -x))
    _asks: SortedDict = field(default_factory=SortedDict)

    last_update: datetime | None = field(default=None)
    last_trade_price: Decimal | None = field(default=None)
    update_count: int = field(default=0)

    def update_from_ws(self, update: OrderbookUpdate) -> None:
        """Update orderbook from WebSocket message."""
        self._bids.clear()
        self._asks.clear()

        for level in update.bids:
            if level.size > 0:
                self._bids[level.price] = level.size

        for level in update.asks:
            if level.size > 0:
                self._asks[level.price] = level.size

        self.last_update = update.received_at
        self.last_trade_price = update.last_trade_price
        self.update_count += 1

    def update_from_raw(
        self,
        bids: list,
        asks: list,
        timestamp: datetime | None = None,
        last_trade: Decimal | None = None,
    ) -> None:
        """
        Update from raw bid/ask data.

        Supports two formats:
        - Array: [["0.55", "1000"], ["0.54", "500"]]
        - Dict: [{"price": "0.55", "size": "1000"}, ...]
        """
        self._bids.clear()
        self._asks.clear()

        for bid in bids:
            if isinstance(bid, dict):
                price = Decimal(str(bid["price"]))
                size = Decimal(str(bid["size"]))
            else:
                # Array format: [price, size]
                price = Decimal(str(bid[0]))
                size = Decimal(str(bid[1]))
            if size > 0:
                self._bids[price] = size

        for ask in asks:
            if isinstance(ask, dict):
                price = Decimal(str(ask["price"]))
                size = Decimal(str(ask["size"]))
            else:
                # Array format: [price, size]
                price = Decimal(str(ask[0]))
                size = Decimal(str(ask[1]))
            if size > 0:
                self._asks[price] = size

        self.last_update = timestamp or datetime.now(UTC)
        self.last_trade_price = last_trade
        self.update_count += 1

    @property
    def best_bid(self) -> tuple[Decimal, Decimal] | None:
        """Returns (price, size) of best (highest) bid."""
        if not self._bids:
            return None
        price = self._bids.keys()[0]
        return (price, self._bids[price])

    @property
    def best_ask(self) -> tuple[Decimal, Decimal] | None:
        """Returns (price, size) of best (lowest) ask."""
        if not self._asks:
            return None
        price = self._asks.keys()[0]
        return (price, self._asks[price])

    @property
    def best_bid_price(self) -> Decimal | None:
        """Best bid price only."""
        bid = self.best_bid
        return bid[0] if bid else None

    @property
    def best_ask_price(self) -> Decimal | None:
        """Best ask price only."""
        ask = self.best_ask
        return ask[0] if ask else None

    @property
    def mid_price(self) -> Decimal | None:
        """Calculate mid price."""
        bid = self.best_bid_price
        ask = self.best_ask_price
        if bid is not None and ask is not None:
            return (bid + ask) / 2
        return None

    @property
    def spread(self) -> Decimal | None:
        """Calculate bid-ask spread."""
        bid = self.best_bid_price
        ask = self.best_ask_price
        if bid is not None and ask is not None:
            return ask - bid
        return None

    @property
    def spread_pct(self) -> Decimal | None:
        """Spread as percentage of mid price."""
        spread = self.spread
        mid = self.mid_price
        if spread is not None and mid is not None and mid > 0:
            return (spread / mid) * 100
        return None

    def depth_at_price(self, price: Decimal, side: str = "bid") -> Decimal:
        """Get total size available at or better than price."""
        total = Decimal("0")
        book = self._bids if side == "bid" else self._asks

        for p, size in book.items():
            if side == "bid" and p >= price:
                total += size
            elif side == "ask" and p <= price:
                total += size
            else:
                break
        return total

    def depth_within_bps(self, bps: int = 100) -> tuple[Decimal, Decimal]:
        """Get depth within N basis points of mid price."""
        mid = self.mid_price
        if mid is None:
            return (Decimal("0"), Decimal("0"))

        threshold = mid * Decimal(bps) / Decimal("10000")

        bid_depth = Decimal("0")
        for price, size in self._bids.items():
            if mid - price <= threshold:
                bid_depth += size
            else:
                break

        ask_depth = Decimal("0")
        for price, size in self._asks.items():
            if price - mid <= threshold:
                ask_depth += size
            else:
                break

        return (bid_depth, ask_depth)

    @property
    def is_valid(self) -> bool:
        """Check if orderbook has valid data."""
        return bool(self._bids) and bool(self._asks)

    @property
    def last_trade(self) -> Decimal | None:
        """Alias for last_trade_price."""
        return self.last_trade_price

    def bid_depth(self, levels: int = 1) -> Decimal:
        """Get total bid size for top N levels."""
        total = Decimal("0")
        for i, (_, size) in enumerate(self._bids.items()):
            if i >= levels:
                break
            total += size
        return total

    def ask_depth(self, levels: int = 1) -> Decimal:
        """Get total ask size for top N levels."""
        total = Decimal("0")
        for i, (_, size) in enumerate(self._asks.items()):
            if i >= levels:
                break
            total += size
        return total

    @property
    def bid_count(self) -> int:
        """Number of bid levels."""
        return len(self._bids)

    @property
    def ask_count(self) -> int:
        """Number of ask levels."""
        return len(self._asks)

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "asset_id": self.asset_id,
            "side": self.side,
            "best_bid": str(self.best_bid_price) if self.best_bid_price else None,
            "best_ask": str(self.best_ask_price) if self.best_ask_price else None,
            "mid_price": str(self.mid_price) if self.mid_price else None,
            "spread": str(self.spread) if self.spread else None,
            "bid_levels": self.bid_count,
            "ask_levels": self.ask_count,
            "last_update": self.last_update.isoformat() if self.last_update else None,
        }


@dataclass(slots=True)
class MarketOrderbooks:
    """
    Combined orderbooks for UP and DOWN sides of a market.

    This is the primary data structure for arbitrage detection.
    """

    market_slug: str
    up_book: Orderbook
    down_book: Orderbook

    @classmethod
    def create(cls, market_slug: str, up_asset_id: str, down_asset_id: str) -> MarketOrderbooks:
        """Create new MarketOrderbooks for a market."""
        return cls(
            market_slug=market_slug,
            up_book=Orderbook(asset_id=up_asset_id, side="UP"),
            down_book=Orderbook(asset_id=down_asset_id, side="DOWN"),
        )

    @property
    def combined_best_bids(self) -> Decimal | None:
        """Sum of best bid prices (for passive strategy)."""
        up_bid = self.up_book.best_bid_price
        down_bid = self.down_book.best_bid_price
        if up_bid is not None and down_bid is not None:
            return up_bid + down_bid
        return None

    @property
    def combined_best_asks(self) -> Decimal | None:
        """Sum of best ask prices."""
        up_ask = self.up_book.best_ask_price
        down_ask = self.down_book.best_ask_price
        if up_ask is not None and down_ask is not None:
            return up_ask + down_ask
        return None

    @property
    def arbitrage_margin_bids(self) -> Decimal | None:
        """Potential profit margin on bids (passive strategy)."""
        combined = self.combined_best_bids
        if combined is not None and combined < Decimal("1.0"):
            return Decimal("1.0") - combined
        return None

    @property
    def arbitrage_margin_asks(self) -> Decimal | None:
        """Potential profit margin on asks (aggressive strategy)."""
        combined = self.combined_best_asks
        if combined is not None and combined < Decimal("1.0"):
            return Decimal("1.0") - combined
        return None

    def has_arbitrage(self, threshold: Decimal = Decimal("0.99")) -> bool:
        """Check if arbitrage opportunity exists on bids."""
        combined = self.combined_best_bids
        return combined is not None and combined < threshold

    def has_valid_books(self) -> bool:
        """Check if both orderbooks have valid data."""
        return self.up_book.is_valid and self.down_book.is_valid

    @property
    def last_update(self) -> datetime | None:
        """Most recent update across both books."""
        up_update = self.up_book.last_update
        down_update = self.down_book.last_update

        if up_update and down_update:
            return max(up_update, down_update)
        return up_update or down_update

    @property
    def staleness_seconds(self) -> float | None:
        """Seconds since last update."""
        last = self.last_update
        if last:
            return (datetime.now(UTC) - last).total_seconds()
        return None

    # Aliases for convenience
    @property
    def combined_bid(self) -> Decimal | None:
        """Alias for combined_best_bids."""
        return self.combined_best_bids

    @property
    def arbitrage_margin(self) -> Decimal | None:
        """Alias for arbitrage_margin_bids."""
        return self.arbitrage_margin_bids

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "market_slug": self.market_slug,
            "up": self.up_book.to_dict(),
            "down": self.down_book.to_dict(),
            "combined_bids": str(self.combined_best_bids) if self.combined_best_bids else None,
            "combined_asks": str(self.combined_best_asks) if self.combined_best_asks else None,
            "arb_margin_bids": str(self.arbitrage_margin_bids) if self.arbitrage_margin_bids else None,
        }
