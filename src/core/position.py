"""
Position tracking for arbitrage strategy.

Tracks UP/DOWN positions per market and calculates P&L.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from src.utils.logging import get_logger

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)


@dataclass(slots=True)
class Fill:
    """Record of a single fill (execution)."""

    fill_id: str
    market_slug: str
    side: str  # "UP" or "DOWN"
    price: Decimal
    size: Decimal
    timestamp: datetime
    is_virtual: bool = True  # True for paper trading

    @property
    def cost(self) -> Decimal:
        """Total cost of this fill."""
        return self.price * self.size


@dataclass
class Position:
    """Position in a single market (UP + DOWN sides)."""

    market_slug: str

    # Shares held
    up_shares: Decimal = Decimal("0")
    down_shares: Decimal = Decimal("0")

    # Total cost basis
    up_cost: Decimal = Decimal("0")
    down_cost: Decimal = Decimal("0")

    # Fill history
    fills: list[Fill] = field(default_factory=list)

    @property
    def up_avg_price(self) -> Decimal | None:
        """Average price paid for UP shares."""
        if self.up_shares > 0:
            return self.up_cost / self.up_shares
        return None

    @property
    def down_avg_price(self) -> Decimal | None:
        """Average price paid for DOWN shares."""
        if self.down_shares > 0:
            return self.down_cost / self.down_shares
        return None

    @property
    def combined_avg_price(self) -> Decimal | None:
        """Average combined price per pair."""
        matched = self.matched_pairs
        if matched > 0:
            return self.total_cost / matched
        return None

    @property
    def total_cost(self) -> Decimal:
        """Total cost across both sides."""
        return self.up_cost + self.down_cost

    @property
    def matched_pairs(self) -> Decimal:
        """Number of complete UP+DOWN pairs."""
        return min(self.up_shares, self.down_shares)

    @property
    def imbalance_ratio(self) -> Decimal | None:
        """Ratio of UP to DOWN shares."""
        if self.down_shares > 0:
            return self.up_shares / self.down_shares
        elif self.up_shares > 0:
            return Decimal("inf")
        return None

    @property
    def is_balanced(self) -> bool:
        """Check if position is within acceptable balance."""
        ratio = self.imbalance_ratio
        if ratio is None:
            return True
        return Decimal("0.77") <= ratio <= Decimal("1.3")  # 1/1.3 to 1.3

    @property
    def gross_pnl(self) -> Decimal:
        """
        Gross P&L assuming market resolution.

        Each matched pair pays $1.00.
        No fees on Polymarket International.
        Only counts MATCHED pairs (unmatched shares have unrealized value).
        """
        matched = self.matched_pairs
        if matched <= 0:
            return Decimal("0")

        # Calculate matched cost using average prices
        up_avg = self.up_cost / self.up_shares if self.up_shares > 0 else Decimal("0")
        down_avg = self.down_cost / self.down_shares if self.down_shares > 0 else Decimal("0")
        matched_cost = (matched * up_avg) + (matched * down_avg)

        return matched - matched_cost

    @property
    def matched_cost(self) -> Decimal:
        """Cost of matched pairs only."""
        matched = self.matched_pairs
        if matched <= 0:
            return Decimal("0")
        up_avg = self.up_cost / self.up_shares if self.up_shares > 0 else Decimal("0")
        down_avg = self.down_cost / self.down_shares if self.down_shares > 0 else Decimal("0")
        return (matched * up_avg) + (matched * down_avg)

    @property
    def gross_roi_pct(self) -> Decimal:
        """Gross ROI as percentage (on matched capital only)."""
        mc = self.matched_cost
        if mc > 0:
            return (self.gross_pnl / mc) * 100
        return Decimal("0")

    def add_fill(self, fill: Fill) -> None:
        """Record a new fill."""
        self.fills.append(fill)

        if fill.side == "UP":
            self.up_shares += fill.size
            self.up_cost += fill.cost
        else:
            self.down_shares += fill.size
            self.down_cost += fill.cost

        logger.debug(
            "fill_recorded",
            market=self.market_slug,
            side=fill.side,
            price=str(fill.price),
            size=str(fill.size),
            gross_pnl=str(self.gross_pnl),
        )

    def settle(self, winning_side: str) -> dict:
        """
        Settle position at market expiration.

        Args:
            winning_side: "UP" or "DOWN" - which outcome won

        Returns:
            Settlement details including realized P&L
        """
        matched = self.matched_pairs
        unmatched_up = self.up_shares - matched
        unmatched_down = self.down_shares - matched

        # Matched pairs: guaranteed $1.00 payout
        matched_payout = matched * Decimal("1.00")
        matched_cost = self.matched_cost
        matched_pnl = matched_payout - matched_cost

        # Unmatched shares: depend on outcome
        if winning_side == "UP":
            # UP wins: unmatched UP pays $1.00, unmatched DOWN pays $0
            unmatched_payout = unmatched_up * Decimal("1.00")
            unmatched_cost = unmatched_up * (self.up_avg_price or Decimal("0"))
        else:
            # DOWN wins: unmatched DOWN pays $1.00, unmatched UP pays $0
            unmatched_payout = unmatched_down * Decimal("1.00")
            unmatched_cost = unmatched_down * (self.down_avg_price or Decimal("0"))

        unmatched_pnl = unmatched_payout - unmatched_cost

        # Lost unmatched shares (the losing side)
        if winning_side == "UP":
            lost_cost = unmatched_down * (self.down_avg_price or Decimal("0"))
        else:
            lost_cost = unmatched_up * (self.up_avg_price or Decimal("0"))

        total_pnl = matched_pnl + unmatched_pnl - lost_cost

        logger.info(
            "position_settled",
            market=self.market_slug,
            winner=winning_side,
            matched_pairs=str(matched),
            matched_pnl=str(matched_pnl),
            unmatched_pnl=str(unmatched_pnl),
            lost_cost=str(lost_cost),
            total_pnl=str(total_pnl),
        )

        return {
            "market_slug": self.market_slug,
            "winning_side": winning_side,
            "matched_pairs": matched,
            "matched_pnl": matched_pnl,
            "unmatched_up": unmatched_up,
            "unmatched_down": unmatched_down,
            "unmatched_pnl": unmatched_pnl,
            "lost_cost": lost_cost,
            "total_pnl": total_pnl,
        }

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "market_slug": self.market_slug,
            "up_shares": str(self.up_shares),
            "down_shares": str(self.down_shares),
            "up_cost": str(self.up_cost),
            "down_cost": str(self.down_cost),
            "up_avg_price": str(self.up_avg_price) if self.up_avg_price else None,
            "down_avg_price": str(self.down_avg_price) if self.down_avg_price else None,
            "combined_avg_price": str(self.combined_avg_price) if self.combined_avg_price else None,
            "matched_pairs": str(self.matched_pairs),
            "imbalance_ratio": str(self.imbalance_ratio) if self.imbalance_ratio else None,
            "gross_pnl": str(self.gross_pnl),
            "gross_roi_pct": f"{self.gross_roi_pct:.2f}%",
            "fill_count": len(self.fills),
        }


@dataclass
class PositionTracker:
    """
    Track positions across multiple markets.

    Aggregates P&L and manages position lifecycle.
    """

    positions: dict[str, Position] = field(default_factory=dict)
    all_fills: list[Fill] = field(default_factory=list)

    # Settlement tracking
    settlements: list[dict] = field(default_factory=list)
    realized_pnl: Decimal = Decimal("0")

    # Session stats
    session_start: datetime = field(default_factory=lambda: datetime.now(UTC))
    opportunities_seen: int = 0
    orders_placed: int = 0

    def get_position(self, market_slug: str) -> Position:
        """Get or create position for market."""
        if market_slug not in self.positions:
            self.positions[market_slug] = Position(market_slug=market_slug)
        return self.positions[market_slug]

    def record_fill(
        self,
        market_slug: str,
        side: str,
        price: Decimal,
        size: Decimal,
        fill_id: str | None = None,
        timestamp: datetime | None = None,
        is_virtual: bool = True,
    ) -> Fill:
        """Record a fill for a market."""
        fill = Fill(
            fill_id=fill_id or f"fill_{len(self.all_fills) + 1}",
            market_slug=market_slug,
            side=side,
            price=price,
            size=size,
            timestamp=timestamp or datetime.now(UTC),
            is_virtual=is_virtual,
        )

        self.all_fills.append(fill)
        position = self.get_position(market_slug)
        position.add_fill(fill)

        return fill

    def settle_market(self, market_slug: str, winning_side: str) -> dict | None:
        """
        Settle a market at expiration.

        Args:
            market_slug: Market to settle
            winning_side: "UP" or "DOWN"

        Returns:
            Settlement details or None if no position
        """
        if market_slug not in self.positions:
            return None

        position = self.positions[market_slug]
        if position.up_shares == 0 and position.down_shares == 0:
            return None

        settlement = position.settle(winning_side)
        self.settlements.append(settlement)
        self.realized_pnl += settlement["total_pnl"]

        # Remove settled position
        del self.positions[market_slug]

        return settlement

    @property
    def total_up_shares(self) -> Decimal:
        """Total UP shares across all markets."""
        return sum(p.up_shares for p in self.positions.values())

    @property
    def total_down_shares(self) -> Decimal:
        """Total DOWN shares across all markets."""
        return sum(p.down_shares for p in self.positions.values())

    @property
    def total_up_cost(self) -> Decimal:
        """Total UP cost across all markets."""
        return sum(p.up_cost for p in self.positions.values())

    @property
    def total_down_cost(self) -> Decimal:
        """Total DOWN cost across all markets."""
        return sum(p.down_cost for p in self.positions.values())

    @property
    def total_cost(self) -> Decimal:
        """Total cost across all positions."""
        return self.total_up_cost + self.total_down_cost

    @property
    def total_matched_pairs(self) -> Decimal:
        """Total matched pairs across all markets."""
        return sum(p.matched_pairs for p in self.positions.values())

    @property
    def total_gross_pnl(self) -> Decimal:
        """Total gross P&L."""
        return sum(p.gross_pnl for p in self.positions.values())

    @property
    def total_matched_cost(self) -> Decimal:
        """Total matched cost across all positions."""
        return sum(p.matched_cost for p in self.positions.values())

    @property
    def total_gross_roi_pct(self) -> Decimal:
        """Total gross ROI percentage (on matched capital only)."""
        tmc = self.total_matched_cost
        if tmc > 0:
            return (self.total_gross_pnl / tmc) * 100
        return Decimal("0")

    @property
    def session_duration(self) -> float:
        """Session duration in seconds."""
        return (datetime.now(UTC) - self.session_start).total_seconds()

    @property
    def session_duration_hours(self) -> float:
        """Session duration in hours."""
        return self.session_duration / 3600

    @property
    def hourly_pnl(self) -> Decimal:
        """Projected hourly P&L."""
        hours = Decimal(str(self.session_duration_hours))
        if hours > 0:
            return self.total_gross_pnl / hours
        return Decimal("0")

    @property
    def daily_pnl(self) -> Decimal:
        """Projected daily P&L (24h)."""
        return self.hourly_pnl * 24

    @property
    def fill_rate(self) -> float:
        """Percentage of placed orders that filled."""
        if self.orders_placed > 0:
            return len(self.all_fills) / self.orders_placed * 100
        return 0.0

    def summary(self) -> dict:
        """Get summary statistics."""
        return {
            "session_duration": f"{self.session_duration_hours:.2f}h",
            "markets_traded": len(self.positions),
            "total_fills": len(self.all_fills),
            "orders_placed": self.orders_placed,
            "fill_rate": f"{self.fill_rate:.1f}%",
            "total_up_shares": str(self.total_up_shares),
            "total_down_shares": str(self.total_down_shares),
            "total_cost": f"${self.total_cost:.2f}",
            "matched_pairs": str(self.total_matched_pairs),
            "gross_pnl": f"${self.total_gross_pnl:.2f}",
            "gross_roi": f"{self.total_gross_roi_pct:.2f}%",
            "hourly_pnl": f"${self.hourly_pnl:.2f}/hr",
            "daily_pnl": f"${self.daily_pnl:.2f}/day",
        }

    def print_summary(self) -> None:
        """Print formatted summary to console."""
        summary = self.summary()

        print("\n" + "=" * 60)
        print("POSITION SUMMARY")
        print("=" * 60)
        print(f"Session Duration: {summary['session_duration']}")
        print(f"Markets Traded: {summary['markets_traded']}")
        print(f"Total Fills: {summary['total_fills']}")
        print(f"Fill Rate: {summary['fill_rate']}")
        print()
        print(f"UP Shares: {summary['total_up_shares']}")
        print(f"DOWN Shares: {summary['total_down_shares']}")
        print(f"Total Cost: {summary['total_cost']}")
        print(f"Matched Pairs: {summary['matched_pairs']}")
        print()
        print(f"GROSS P&L: {summary['gross_pnl']}")
        print(f"ROI: {summary['gross_roi']}")
        print(f"Hourly: {summary['hourly_pnl']}")
        print(f"Projected Daily: {summary['daily_pnl']}")
        print("=" * 60)
