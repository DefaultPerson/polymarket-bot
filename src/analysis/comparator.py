"""
Compare paper trading results with real trader (gabagool) performance.

Generates metrics for strategy calibration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from src.utils.logging import get_logger

if TYPE_CHECKING:
    from src.testing.fill_simulator import VirtualFill
    from src.tracking.trade_decoder import DecodedTrade
    from src.tracking.gabagool_tracker import TradeStats

logger = get_logger(__name__)


@dataclass
class ComparisonReport:
    """Comparison metrics between our trading and gabagool's."""

    # Time window
    start_time: datetime
    end_time: datetime
    duration_minutes: float

    # Trade counts
    our_trades: int = 0
    gab_trades: int = 0

    # Volume
    our_volume: Decimal = Decimal("0")
    gab_volume: Decimal = Decimal("0")

    # Cost/P&L
    our_cost: Decimal = Decimal("0")
    gab_cost: Decimal = Decimal("0")

    # Average prices
    our_avg_price: Decimal | None = None
    gab_avg_price: Decimal | None = None

    # Maker/Taker ratio
    our_maker_pct: float = 0.0
    gab_maker_pct: float = 0.0

    # Fill rate (if we have opportunity count)
    our_fill_rate: float = 0.0
    gab_fill_rate: float = 0.0

    # Per-market breakdown
    market_comparisons: dict[str, dict] = field(default_factory=dict)

    @property
    def trade_ratio(self) -> float:
        """Our trades as percentage of gabagool's."""
        if self.gab_trades > 0:
            return self.our_trades / self.gab_trades * 100
        return 0.0

    @property
    def volume_ratio(self) -> float:
        """Our volume as percentage of gabagool's."""
        if self.gab_volume > 0:
            return float(self.our_volume / self.gab_volume * 100)
        return 0.0

    @property
    def price_diff(self) -> Decimal | None:
        """Difference in average price (ours - gabagool's)."""
        if self.our_avg_price and self.gab_avg_price:
            return self.our_avg_price - self.gab_avg_price
        return None

    @property
    def price_diff_pct(self) -> float | None:
        """Price difference as percentage."""
        if self.gab_avg_price and self.gab_avg_price > 0:
            diff = self.price_diff
            if diff is not None:
                return float(diff / self.gab_avg_price * 100)
        return None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "duration_minutes": self.duration_minutes,
            "our_trades": self.our_trades,
            "gab_trades": self.gab_trades,
            "trade_ratio": f"{self.trade_ratio:.1f}%",
            "our_volume": str(self.our_volume),
            "gab_volume": str(self.gab_volume),
            "volume_ratio": f"{self.volume_ratio:.1f}%",
            "our_avg_price": str(self.our_avg_price) if self.our_avg_price else None,
            "gab_avg_price": str(self.gab_avg_price) if self.gab_avg_price else None,
            "price_diff": str(self.price_diff) if self.price_diff else None,
            "price_diff_pct": f"{self.price_diff_pct:.2f}%" if self.price_diff_pct else None,
            "our_maker_pct": f"{self.our_maker_pct:.1f}%",
            "gab_maker_pct": f"{self.gab_maker_pct:.1f}%",
        }


@dataclass
class Comparator:
    """
    Compare our paper trading vs gabagool's real trading.

    Generates reports to help calibrate simulation parameters.
    """

    # Tuning targets (based on gabagool's known metrics)
    target_combined_price: Decimal = Decimal("0.9727")  # From analysis
    target_maker_pct: float = 80.0  # Estimated from observation

    def compare(
        self,
        our_fills: list[VirtualFill],
        gab_trades: list[DecodedTrade],
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> ComparisonReport:
        """
        Compare our fills with gabagool's trades.

        Args:
            our_fills: Our virtual fills from paper trading
            gab_trades: Gabagool's decoded on-chain trades
            start_time: Start of comparison window
            end_time: End of comparison window
        """
        # Determine time window
        if not start_time:
            times = [f.timestamp for f in our_fills] + [t.timestamp for t in gab_trades]
            start_time = min(times) if times else datetime.now()

        if not end_time:
            times = [f.timestamp for f in our_fills] + [t.timestamp for t in gab_trades]
            end_time = max(times) if times else datetime.now()

        duration = (end_time - start_time).total_seconds() / 60

        # Filter to time window
        our_fills = [f for f in our_fills if start_time <= f.timestamp <= end_time]
        gab_trades = [t for t in gab_trades if start_time <= t.timestamp <= end_time]

        # Calculate our metrics
        our_volume = sum(f.size for f in our_fills)
        our_cost = sum(f.price * f.size for f in our_fills)
        our_avg_price = our_cost / our_volume if our_volume > 0 else None

        # Calculate gabagool's metrics
        gab_volume = sum(t.size for t in gab_trades)
        gab_cost = sum(t.cost for t in gab_trades)
        gab_avg_price = gab_cost / gab_volume if gab_volume > 0 else None
        gab_maker_count = sum(1 for t in gab_trades if t.is_maker)
        gab_maker_pct = gab_maker_count / len(gab_trades) * 100 if gab_trades else 0

        report = ComparisonReport(
            start_time=start_time,
            end_time=end_time,
            duration_minutes=duration,
            our_trades=len(our_fills),
            gab_trades=len(gab_trades),
            our_volume=our_volume,
            gab_volume=gab_volume,
            our_cost=our_cost,
            gab_cost=gab_cost,
            our_avg_price=our_avg_price,
            gab_avg_price=gab_avg_price,
            our_maker_pct=100.0,  # Paper trading is always "maker" style
            gab_maker_pct=gab_maker_pct,
        )

        logger.info(
            "comparison_generated",
            duration=f"{duration:.1f}m",
            our_trades=len(our_fills),
            gab_trades=len(gab_trades),
            trade_ratio=f"{report.trade_ratio:.1f}%",
        )

        return report

    def compare_with_stats(
        self,
        our_fills: list[VirtualFill],
        gab_stats: TradeStats,
        duration_minutes: float,
    ) -> ComparisonReport:
        """
        Compare our fills with pre-calculated gabagool stats.

        Useful when we don't have individual trade data.
        """
        from datetime import UTC

        now = datetime.now(UTC)
        start_time = now - timedelta(minutes=duration_minutes)

        # Calculate our metrics
        our_volume = sum(f.size for f in our_fills)
        our_cost = sum(f.price * f.size for f in our_fills)
        our_avg_price = our_cost / our_volume if our_volume > 0 else None

        # Use gabagool stats
        gab_maker_pct = (
            gab_stats.maker_trades / gab_stats.total_trades * 100
            if gab_stats.total_trades > 0
            else 0
        )

        return ComparisonReport(
            start_time=start_time,
            end_time=now,
            duration_minutes=duration_minutes,
            our_trades=len(our_fills),
            gab_trades=gab_stats.total_trades,
            our_volume=our_volume,
            gab_volume=gab_stats.total_volume,
            our_cost=our_cost,
            gab_cost=gab_stats.total_volume * (gab_stats.avg_combined_price or Decimal("0.5")),
            our_avg_price=our_avg_price,
            gab_avg_price=gab_stats.avg_combined_price,
            our_maker_pct=100.0,
            gab_maker_pct=gab_maker_pct,
        )

    def suggest_tuning(self, report: ComparisonReport) -> dict[str, float]:
        """
        Suggest parameter adjustments based on comparison.

        Returns dict of parameter -> suggested multiplier.
        """
        suggestions = {}

        # If we're trading more than gabagool, lower fill probability
        if report.trade_ratio > 120:
            suggestions["fill_prob"] = 0.9  # Reduce by 10%
            logger.info("suggest_lower_fill_prob", reason="trade_ratio_high", ratio=report.trade_ratio)

        elif report.trade_ratio < 80:
            suggestions["fill_prob"] = 1.1  # Increase by 10%
            logger.info("suggest_higher_fill_prob", reason="trade_ratio_low", ratio=report.trade_ratio)

        # If our prices are better than gabagool's, add more adverse selection
        price_diff = report.price_diff_pct
        if price_diff is not None and price_diff < -2:  # We're getting 2%+ better prices
            suggestions["adverse_selection"] = 1.2  # Increase by 20%
            logger.info("suggest_more_adverse_selection", reason="prices_too_good", diff=price_diff)

        elif price_diff is not None and price_diff > 2:  # Our prices are 2%+ worse
            suggestions["adverse_selection"] = 0.8  # Decrease by 20%
            logger.info("suggest_less_adverse_selection", reason="prices_too_bad", diff=price_diff)

        # If our volume is too high, we might be too aggressive
        if report.volume_ratio > 150:
            suggestions["latency_miss_rate"] = 1.1  # Miss more opportunities
            logger.info("suggest_higher_latency_miss", reason="volume_too_high", ratio=report.volume_ratio)

        return suggestions

    def print_report(self, report: ComparisonReport) -> None:
        """Print formatted comparison report."""
        print()
        print("=" * 60)
        print("TRADING COMPARISON REPORT")
        print("=" * 60)
        print(f"Duration: {report.duration_minutes:.1f} minutes")
        print(f"Period: {report.start_time.strftime('%H:%M')} - {report.end_time.strftime('%H:%M')}")
        print()
        print("-" * 40)
        print("TRADE COUNT")
        print("-" * 40)
        print(f"  Ours:      {report.our_trades:>8}")
        print(f"  Gabagool:  {report.gab_trades:>8}")
        print(f"  Ratio:     {report.trade_ratio:>7.1f}%")
        print()
        print("-" * 40)
        print("VOLUME (shares)")
        print("-" * 40)
        print(f"  Ours:      {report.our_volume:>8.0f}")
        print(f"  Gabagool:  {report.gab_volume:>8.0f}")
        print(f"  Ratio:     {report.volume_ratio:>7.1f}%")
        print()
        print("-" * 40)
        print("AVERAGE PRICE")
        print("-" * 40)
        if report.our_avg_price:
            print(f"  Ours:      ${report.our_avg_price:>7.4f}")
        if report.gab_avg_price:
            print(f"  Gabagool:  ${report.gab_avg_price:>7.4f}")
        if report.price_diff_pct:
            diff_str = f"+{report.price_diff_pct:.2f}%" if report.price_diff_pct > 0 else f"{report.price_diff_pct:.2f}%"
            print(f"  Diff:      {diff_str:>8}")
        print()
        print("-" * 40)
        print("MAKER/TAKER")
        print("-" * 40)
        print(f"  Ours:      {report.our_maker_pct:>7.1f}% maker")
        print(f"  Gabagool:  {report.gab_maker_pct:>7.1f}% maker")
        print("=" * 60)

        # Suggestions
        suggestions = self.suggest_tuning(report)
        if suggestions:
            print()
            print("TUNING SUGGESTIONS:")
            for param, mult in suggestions.items():
                direction = "increase" if mult > 1 else "decrease"
                pct = abs(mult - 1) * 100
                print(f"  - {param}: {direction} by {pct:.0f}%")
        print()
