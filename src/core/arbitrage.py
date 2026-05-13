"""
Arbitrage opportunity detection and calculation.

Implements passive limit order arbitrage strategy based on gabagool22 analysis:
- Place limit buys at bid levels for both UP and DOWN
- Wait for impatient sellers to hit orders
- Combined cost < $1.00 = guaranteed profit
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from config.settings import get_settings
from src.utils.logging import get_logger

if TYPE_CHECKING:
    from src.core.orderbook import MarketOrderbooks

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ArbitrageOpportunity:
    """Represents a detected arbitrage opportunity."""

    market_slug: str
    detected_at: datetime

    # Prices
    up_bid_price: Decimal
    down_bid_price: Decimal
    combined_price: Decimal

    # Available liquidity
    up_bid_size: Decimal
    down_bid_size: Decimal
    max_size: Decimal  # Min of both sides

    # Profit metrics
    gross_margin: Decimal      # Per share ($1.00 - combined)
    gross_margin_pct: Decimal  # As percentage

    # Recommended action
    recommended_size: Decimal
    expected_profit: Decimal

    @property
    def is_profitable(self) -> bool:
        """Check if opportunity exceeds minimum threshold."""
        settings = get_settings()
        return self.combined_price < settings.trading.min_combined_threshold

    def to_dict(self) -> dict:
        """Convert to dictionary for logging/serialization."""
        return {
            "market_slug": self.market_slug,
            "detected_at": self.detected_at.isoformat(),
            "up_bid": str(self.up_bid_price),
            "down_bid": str(self.down_bid_price),
            "combined": str(self.combined_price),
            "margin_pct": f"{self.gross_margin_pct:.2f}%",
            "max_size": str(self.max_size),
            "recommended_size": str(self.recommended_size),
            "expected_profit": str(self.expected_profit),
        }


@dataclass
class ArbitrageCalculator:
    """
    Calculate arbitrage opportunities from orderbook state.

    Strategy: Passive limit orders at bid levels
    - Place limit buy on UP at best_bid_up
    - Place limit buy on DOWN at best_bid_down
    - If combined < $1.00, guaranteed profit when fills complete
    """

    # Thresholds
    min_combined: Decimal = Decimal("0.99")
    target_combined: Decimal = Decimal("0.97")

    # Price range filter (gabagool pattern: trades only when both sides in ~0.30-0.70)
    min_side_price: Decimal = Decimal("0.20")  # Don't trade if either side < 20%
    max_side_price: Decimal = Decimal("0.80")  # Don't trade if either side > 80%

    # Position constraints
    max_imbalance: Decimal = Decimal("1.3")
    default_order_size: int = 100

    def __post_init__(self) -> None:
        """Load settings."""
        settings = get_settings()
        self.min_combined = settings.trading.min_combined_threshold
        self.target_combined = settings.trading.target_combined_threshold
        self.max_imbalance = settings.trading.max_imbalance_ratio
        self.default_order_size = settings.trading.order_size_shares

    def calculate(
        self,
        market_books: MarketOrderbooks,
        current_up_pos: Decimal = Decimal("0"),
        current_down_pos: Decimal = Decimal("0"),
    ) -> ArbitrageOpportunity | None:
        """
        Calculate arbitrage opportunity from current orderbooks.

        Args:
            market_books: Combined UP/DOWN orderbooks for market
            current_up_pos: Current UP position in shares
            current_down_pos: Current DOWN position in shares

        Returns:
            ArbitrageOpportunity if exists and meets thresholds, None otherwise
        """
        # Get best bids
        up_bid = market_books.up_book.best_bid
        down_bid = market_books.down_book.best_bid

        if not up_bid or not down_bid:
            return None

        up_price, up_size = up_bid
        down_price, down_size = down_bid

        # Price range filter: skip near-resolved markets
        # gabagool pattern: trades when both sides in ~$0.30-$0.70 range
        if up_price < self.min_side_price or up_price > self.max_side_price:
            return None
        if down_price < self.min_side_price or down_price > self.max_side_price:
            return None

        combined = up_price + down_price

        # Check threshold
        if combined >= self.min_combined:
            return None

        # Calculate metrics
        gross_margin = Decimal("1.0") - combined
        gross_margin_pct = gross_margin * 100

        # Max size based on liquidity
        max_liquidity = min(up_size, down_size)

        # Calculate balanced size
        recommended_size = self._calculate_balanced_size(
            max_liquidity,
            current_up_pos,
            current_down_pos,
        )

        expected_profit = recommended_size * gross_margin

        return ArbitrageOpportunity(
            market_slug=market_books.market_slug,
            detected_at=datetime.now(UTC),
            up_bid_price=up_price,
            down_bid_price=down_price,
            combined_price=combined,
            up_bid_size=up_size,
            down_bid_size=down_size,
            max_size=max_liquidity,
            gross_margin=gross_margin,
            gross_margin_pct=gross_margin_pct,
            recommended_size=recommended_size,
            expected_profit=expected_profit,
        )

    def _calculate_balanced_size(
        self,
        max_size: Decimal,
        up_pos: Decimal,
        down_pos: Decimal,
    ) -> Decimal:
        """
        Calculate order size that maintains balance constraint.

        Max imbalance ratio: 1.3 (from gabagool analysis)
        """
        default = Decimal(self.default_order_size)

        # If no positions, use default size
        if up_pos == 0 and down_pos == 0:
            return min(max_size, default)

        # Calculate current ratio
        total = up_pos + down_pos
        if total == 0:
            return min(max_size, default)

        # Check balance
        if down_pos > 0:
            ratio = up_pos / down_pos
            if ratio > self.max_imbalance:
                # Too much UP, reduce UP orders
                return Decimal("0")  # Or prioritize DOWN
            elif ratio < (1 / self.max_imbalance):
                # Too much DOWN, reduce DOWN orders
                return Decimal("0")  # Or prioritize UP

        return min(max_size, default)

    def should_buy_side(
        self,
        side: str,
        up_pos: Decimal,
        down_pos: Decimal,
    ) -> bool:
        """
        Determine if we should place order on a specific side.

        Args:
            side: "UP" or "DOWN"
            up_pos: Current UP position
            down_pos: Current DOWN position
        """
        # No positions = buy both
        if up_pos == 0 and down_pos == 0:
            return True

        # Calculate ratio
        if down_pos == 0:
            # All UP, need DOWN
            return side == "DOWN"
        if up_pos == 0:
            # All DOWN, need UP
            return side == "UP"

        ratio = up_pos / down_pos

        if side == "UP":
            # Can buy UP if ratio not too high
            return ratio < self.max_imbalance
        else:
            # Can buy DOWN if ratio not too low
            return ratio > (1 / self.max_imbalance)

    def evaluate_opportunity_quality(
        self,
        opp: ArbitrageOpportunity,
    ) -> str:
        """
        Evaluate quality of opportunity.

        Returns:
            "excellent", "good", "marginal", or "skip"
        """
        if opp.combined_price <= self.target_combined:
            return "excellent"
        elif opp.combined_price <= Decimal("0.98"):
            return "good"
        elif opp.combined_price < self.min_combined:
            return "marginal"
        else:
            return "skip"

    @staticmethod
    def calculate_profit(
        up_cost: Decimal,
        down_cost: Decimal,
        matched_shares: Decimal,
        fee_rate: Decimal = Decimal("0"),
    ) -> dict:
        """
        Calculate P&L from completed positions.

        Args:
            up_cost: Total cost of UP shares
            down_cost: Total cost of DOWN shares
            matched_shares: Number of matched pairs (min of UP, DOWN)
            fee_rate: Fee rate on winning side (0 for International)

        Returns:
            Dict with P&L metrics
        """
        total_cost = up_cost + down_cost
        payout = matched_shares  # Each pair pays $1.00

        # Fee on winning side (assuming roughly equal split)
        fee = payout * fee_rate / 2

        gross_pnl = payout - total_cost
        net_pnl = gross_pnl - fee

        return {
            "total_cost": total_cost,
            "payout": payout,
            "gross_pnl": gross_pnl,
            "fee": fee,
            "net_pnl": net_pnl,
            "roi_pct": (net_pnl / total_cost * 100) if total_cost > 0 else Decimal("0"),
        }
