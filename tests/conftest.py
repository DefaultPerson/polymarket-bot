"""Pytest configuration and fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def reset_settings() -> None:
    """Reset settings singleton between tests."""
    from config.settings import get_settings

    # Clear cached settings
    get_settings.cache_clear()


@pytest.fixture
def sample_orderbook_data() -> dict:
    """Sample orderbook data for testing."""
    return {
        "event_slug": "test-btc-market",
        "asset_id_up": "up_123456",
        "asset_id_down": "down_789012",
        "messages": [
            {
                "asset_id": "up_123456",
                "timestamp": 1703089500000,
                "bids": [["0.55", "1000"], ["0.54", "500"]],
                "asks": [["0.56", "800"], ["0.57", "300"]],
                "last_trade_price": "0.55",
            },
            {
                "asset_id": "down_789012",
                "timestamp": 1703089500100,
                "bids": [["0.42", "1000"], ["0.41", "500"]],
                "asks": [["0.43", "800"], ["0.44", "300"]],
                "last_trade_price": "0.42",
            },
        ],
    }
