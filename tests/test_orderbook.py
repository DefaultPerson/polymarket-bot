"""Tests for orderbook management."""

from decimal import Decimal

import pytest

from src.core.orderbook import Orderbook, MarketOrderbooks


class TestOrderbook:
    """Tests for single-side orderbook."""

    def test_update_from_raw(self) -> None:
        """Test orderbook update from raw data."""
        book = Orderbook(asset_id="test_123", side="UP")

        book.update_from_raw(
            bids=[["0.55", "1000"], ["0.54", "500"]],
            asks=[["0.56", "800"], ["0.57", "300"]],
        )

        assert book.best_bid == (Decimal("0.55"), Decimal("1000"))
        assert book.best_ask == (Decimal("0.56"), Decimal("800"))
        assert book.spread == Decimal("0.01")

    def test_empty_book(self) -> None:
        """Test empty orderbook."""
        book = Orderbook(asset_id="test_123", side="UP")

        assert book.best_bid is None
        assert book.best_ask is None
        assert book.spread is None
        assert not book.is_valid

    def test_bid_depth(self) -> None:
        """Test bid depth calculation."""
        book = Orderbook(asset_id="test_123", side="UP")

        book.update_from_raw(
            bids=[["0.55", "1000"], ["0.54", "500"], ["0.53", "200"]],
            asks=[],
        )

        # Depth at 1 tick = first level only
        assert book.bid_depth(1) == Decimal("1000")

        # Depth at 3 ticks = all levels
        assert book.bid_depth(3) == Decimal("1700")

    def test_mid_price(self) -> None:
        """Test mid-price calculation."""
        book = Orderbook(asset_id="test_123", side="UP")

        book.update_from_raw(
            bids=[["0.55", "1000"]],
            asks=[["0.57", "800"]],
        )

        assert book.mid_price == Decimal("0.56")

    def test_last_trade_tracking(self) -> None:
        """Test last trade price tracking."""
        book = Orderbook(asset_id="test_123", side="UP")

        book.update_from_raw(
            bids=[["0.55", "1000"]],
            asks=[["0.57", "800"]],
            last_trade=Decimal("0.56"),
        )

        assert book.last_trade == Decimal("0.56")


class TestMarketOrderbooks:
    """Tests for combined UP/DOWN orderbooks."""

    def test_create_factory(self) -> None:
        """Test factory method."""
        books = MarketOrderbooks.create(
            market_slug="test-market",
            up_asset_id="up_123",
            down_asset_id="down_456",
        )

        assert books.market_slug == "test-market"
        assert books.up_book.asset_id == "up_123"
        assert books.down_book.asset_id == "down_456"

    def test_has_valid_books(self) -> None:
        """Test validity check."""
        books = MarketOrderbooks.create(
            market_slug="test-market",
            up_asset_id="up_123",
            down_asset_id="down_456",
        )

        # Initially invalid (empty)
        assert not books.has_valid_books()

        # Update UP book only
        books.up_book.update_from_raw(
            bids=[["0.55", "1000"]],
            asks=[["0.56", "800"]],
        )
        assert not books.has_valid_books()

        # Update DOWN book
        books.down_book.update_from_raw(
            bids=[["0.42", "1000"]],
            asks=[["0.43", "800"]],
        )
        assert books.has_valid_books()

    def test_combined_bid(self) -> None:
        """Test combined bid calculation."""
        books = MarketOrderbooks.create(
            market_slug="test-market",
            up_asset_id="up_123",
            down_asset_id="down_456",
        )

        books.up_book.update_from_raw(
            bids=[["0.55", "1000"]],
            asks=[["0.56", "800"]],
        )
        books.down_book.update_from_raw(
            bids=[["0.42", "1000"]],
            asks=[["0.43", "800"]],
        )

        assert books.combined_bid == Decimal("0.97")

    def test_arbitrage_margin(self) -> None:
        """Test arbitrage margin calculation."""
        books = MarketOrderbooks.create(
            market_slug="test-market",
            up_asset_id="up_123",
            down_asset_id="down_456",
        )

        books.up_book.update_from_raw(
            bids=[["0.55", "1000"]],
            asks=[],
        )
        books.down_book.update_from_raw(
            bids=[["0.42", "1000"]],
            asks=[],
        )

        # Margin = 1.00 - 0.97 = 0.03
        assert books.arbitrage_margin == Decimal("0.03")
