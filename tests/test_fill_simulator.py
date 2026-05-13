"""Tests for fill simulation."""

from decimal import Decimal

import pytest

from src.testing.fill_simulator import FillSimulator, FillModel, VirtualOrder


class TestFillSimulator:
    """Tests for fill simulator."""

    def test_place_order(self) -> None:
        """Test virtual order placement."""
        sim = FillSimulator(model=FillModel.INSTANT)

        order = sim.place_order(
            market_slug="test-market",
            side="UP",
            price=Decimal("0.55"),
            size=Decimal("100"),
            queue_size=Decimal("500"),
        )

        assert order.order_id.startswith("virtual_")
        assert order.market_slug == "test-market"
        assert order.side == "UP"
        assert order.price == Decimal("0.55")
        assert order.size == Decimal("100")
        assert order.status == "OPEN"
        assert order.queue_ahead == Decimal("250")  # 50% of queue

    def test_cancel_all(self) -> None:
        """Test canceling all orders."""
        sim = FillSimulator()

        sim.place_order("market1", "UP", Decimal("0.55"), Decimal("100"))
        sim.place_order("market1", "DOWN", Decimal("0.42"), Decimal("100"))
        sim.place_order("market2", "UP", Decimal("0.60"), Decimal("100"))

        # Cancel all for market1
        cancelled = sim.cancel_all("market1")
        assert cancelled == 2
        assert sim.pending_count == 1

        # Cancel remaining
        cancelled = sim.cancel_all()
        assert cancelled == 1
        assert sim.pending_count == 0

    def test_pnl_summary(self) -> None:
        """Test P&L calculation from fills."""
        sim = FillSimulator()

        # Manually add fills for testing
        from datetime import UTC, datetime
        from src.testing.fill_simulator import VirtualFill

        sim.fills = [
            VirtualFill(
                order_id="v1",
                market_slug="test",
                side="UP",
                price=Decimal("0.55"),
                size=Decimal("100"),
                timestamp=datetime.now(UTC),
            ),
            VirtualFill(
                order_id="v2",
                market_slug="test",
                side="DOWN",
                price=Decimal("0.42"),
                size=Decimal("100"),
                timestamp=datetime.now(UTC),
            ),
        ]

        summary = sim.get_pnl_summary()

        assert summary["up_fills"] == 1
        assert summary["down_fills"] == 1
        assert summary["up_cost"] == Decimal("55")
        assert summary["down_cost"] == Decimal("42")
        assert summary["total_cost"] == Decimal("97")
        assert summary["matched_pairs"] == Decimal("100")
        assert summary["gross_pnl"] == Decimal("3")


class TestVirtualOrder:
    """Tests for VirtualOrder dataclass."""

    def test_remaining_size(self) -> None:
        """Test remaining size calculation."""
        from datetime import UTC, datetime

        order = VirtualOrder(
            order_id="v1",
            market_slug="test",
            side="UP",
            price=Decimal("0.55"),
            size=Decimal("100"),
            placed_at=datetime.now(UTC),
            filled_size=Decimal("30"),
        )

        assert order.remaining == Decimal("70")

    def test_is_filled(self) -> None:
        """Test fill status check."""
        from datetime import UTC, datetime

        order = VirtualOrder(
            order_id="v1",
            market_slug="test",
            side="UP",
            price=Decimal("0.55"),
            size=Decimal("100"),
            placed_at=datetime.now(UTC),
        )

        assert not order.is_filled

        order.filled_size = Decimal("100")
        assert order.is_filled

    def test_avg_fill_price(self) -> None:
        """Test average fill price calculation."""
        from datetime import UTC, datetime

        order = VirtualOrder(
            order_id="v1",
            market_slug="test",
            side="UP",
            price=Decimal("0.55"),
            size=Decimal("100"),
            placed_at=datetime.now(UTC),
            filled_size=Decimal("50"),
            filled_cost=Decimal("27"),  # avg = 0.54
        )

        assert order.avg_fill_price == Decimal("0.54")
