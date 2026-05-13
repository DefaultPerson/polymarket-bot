"""Tests for arbitrage calculation."""

from decimal import Decimal

import pytest

from src.core.arbitrage import ArbitrageCalculator, ArbitrageOpportunity
from src.core.orderbook import Orderbook, MarketOrderbooks


@pytest.fixture
def calculator() -> ArbitrageCalculator:
    """Create calculator with test settings."""
    calc = ArbitrageCalculator()
    calc.min_combined = Decimal("0.99")
    calc.target_combined = Decimal("0.97")
    calc.max_imbalance = Decimal("1.3")
    calc.default_order_size = 100
    return calc


@pytest.fixture
def profitable_books() -> MarketOrderbooks:
    """Create orderbooks with arbitrage opportunity."""
    up_book = Orderbook(asset_id="up_123", side="UP")
    down_book = Orderbook(asset_id="down_456", side="DOWN")

    # Combined = 0.55 + 0.42 = 0.97 (3% margin)
    up_book.update_from_raw(
        bids=[["0.55", "1000"], ["0.54", "500"]],
        asks=[["0.56", "800"]],
    )
    down_book.update_from_raw(
        bids=[["0.42", "1000"], ["0.41", "500"]],
        asks=[["0.43", "800"]],
    )

    return MarketOrderbooks(
        market_slug="test-market",
        up_book=up_book,
        down_book=down_book,
    )


@pytest.fixture
def unprofitable_books() -> MarketOrderbooks:
    """Create orderbooks without arbitrage opportunity."""
    up_book = Orderbook(asset_id="up_123", side="UP")
    down_book = Orderbook(asset_id="down_456", side="DOWN")

    # Combined = 0.55 + 0.50 = 1.05 (no opportunity)
    up_book.update_from_raw(
        bids=[["0.55", "1000"]],
        asks=[["0.60", "800"]],
    )
    down_book.update_from_raw(
        bids=[["0.50", "1000"]],
        asks=[["0.55", "800"]],
    )

    return MarketOrderbooks(
        market_slug="test-market",
        up_book=up_book,
        down_book=down_book,
    )


class TestArbitrageCalculator:
    """Tests for ArbitrageCalculator."""

    def test_detects_profitable_opportunity(
        self,
        calculator: ArbitrageCalculator,
        profitable_books: MarketOrderbooks,
    ) -> None:
        """Should detect opportunity when combined < threshold."""
        opp = calculator.calculate(profitable_books)

        assert opp is not None
        assert opp.combined_price == Decimal("0.97")
        assert opp.gross_margin == Decimal("0.03")
        assert opp.gross_margin_pct == Decimal("3")
        assert opp.is_profitable

    def test_no_opportunity_when_unprofitable(
        self,
        calculator: ArbitrageCalculator,
        unprofitable_books: MarketOrderbooks,
    ) -> None:
        """Should return None when combined >= threshold."""
        opp = calculator.calculate(unprofitable_books)
        assert opp is None

    def test_respects_imbalance_ratio(
        self,
        calculator: ArbitrageCalculator,
        profitable_books: MarketOrderbooks,
    ) -> None:
        """Should limit size when position imbalanced."""
        # Heavily imbalanced position
        opp = calculator.calculate(
            profitable_books,
            current_up_pos=Decimal("500"),
            current_down_pos=Decimal("100"),  # 5:1 ratio
        )

        # Should return 0 size due to imbalance
        assert opp is not None
        assert opp.recommended_size == Decimal("0")

    def test_should_buy_side_logic(
        self,
        calculator: ArbitrageCalculator,
    ) -> None:
        """Test side-specific buy decisions."""
        # No position - buy both
        assert calculator.should_buy_side("UP", Decimal("0"), Decimal("0"))
        assert calculator.should_buy_side("DOWN", Decimal("0"), Decimal("0"))

        # Balanced position - buy both
        assert calculator.should_buy_side("UP", Decimal("100"), Decimal("100"))
        assert calculator.should_buy_side("DOWN", Decimal("100"), Decimal("100"))

        # Too much UP - only buy DOWN
        assert not calculator.should_buy_side("UP", Decimal("200"), Decimal("100"))
        assert calculator.should_buy_side("DOWN", Decimal("200"), Decimal("100"))

        # Too much DOWN - only buy UP
        assert calculator.should_buy_side("UP", Decimal("100"), Decimal("200"))
        assert not calculator.should_buy_side("DOWN", Decimal("100"), Decimal("200"))

    def test_opportunity_quality_evaluation(
        self,
        calculator: ArbitrageCalculator,
        profitable_books: MarketOrderbooks,
    ) -> None:
        """Test opportunity quality classification."""
        opp = calculator.calculate(profitable_books)
        assert opp is not None

        # 0.97 combined should be excellent
        quality = calculator.evaluate_opportunity_quality(opp)
        assert quality == "excellent"


class TestProfitCalculation:
    """Tests for profit calculation."""

    def test_basic_profit(self) -> None:
        """Test P&L calculation for matched pairs."""
        result = ArbitrageCalculator.calculate_profit(
            up_cost=Decimal("55"),      # 100 shares @ $0.55
            down_cost=Decimal("42"),    # 100 shares @ $0.42
            matched_shares=Decimal("100"),
            fee_rate=Decimal("0"),      # International = no fees
        )

        assert result["total_cost"] == Decimal("97")
        assert result["payout"] == Decimal("100")
        assert result["gross_pnl"] == Decimal("3")
        assert result["net_pnl"] == Decimal("3")

    def test_profit_with_fees(self) -> None:
        """Test P&L calculation with fees (US version)."""
        result = ArbitrageCalculator.calculate_profit(
            up_cost=Decimal("55"),
            down_cost=Decimal("42"),
            matched_shares=Decimal("100"),
            fee_rate=Decimal("0.002"),  # 0.2% fee
        )

        # Fee on winning side (roughly half of payout)
        expected_fee = Decimal("100") * Decimal("0.002") / 2
        assert result["fee"] == expected_fee
        assert result["net_pnl"] == Decimal("3") - expected_fee
