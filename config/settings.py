"""
Configuration settings using Pydantic Settings.

All config is loaded from environment variables or .env file.
"""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TradingSettings(BaseSettings):
    """Trading strategy parameters based on gabagool22 analysis."""

    model_config = SettingsConfigDict(env_prefix="TRADING_")

    # Arbitrage thresholds (gabagool avg combined: $0.9727 = 2.73% margin)
    # Increased to 0.98 after shadow test calibration - gabagool trades at 2.73%
    min_combined_threshold: Decimal = Field(
        default=Decimal("0.98"),
        description="Maximum combined UP+DOWN price for arbitrage entry (2% min margin)",
    )
    target_combined_threshold: Decimal = Field(
        default=Decimal("0.95"),
        description="Ideal combined price for aggressive entry (5% margin)",
    )

    # Position sizing
    order_size_shares: int = Field(default=100, description="Default order size in shares")
    max_position_per_market: Decimal = Field(
        default=Decimal("2000"),
        description="Maximum position value per market in USD",
    )
    max_imbalance_ratio: Decimal = Field(
        default=Decimal("1.5"),
        description="Maximum UP/DOWN position ratio before rebalancing (increased from 1.3)",
    )

    # Timing (seconds)
    entry_delay_seconds: int = Field(
        default=20,
        description="Wait time after market open before placing orders",
    )
    exit_buffer_seconds: int = Field(
        default=60,
        description="Stop placing orders this many seconds before market close",
    )

    # Risk limits
    max_concurrent_markets: int = Field(default=5, description="Max markets to trade simultaneously")
    max_daily_loss: Decimal = Field(default=Decimal("500"), description="Stop trading after this loss")

    # Order management
    order_refresh_ms: int = Field(default=500, description="Order cancel/replace cycle in ms")
    max_orders_per_second: int = Field(default=10, description="Rate limit for order placement")


class APISettings(BaseSettings):
    """Polymarket API configuration."""

    model_config = SettingsConfigDict(env_prefix="POLYMARKET_")

    # CLOB endpoints
    clob_host: str = Field(default="https://clob.polymarket.com")
    ws_host: str = Field(default="wss://ws-subscriptions-clob.polymarket.com/ws/market")
    gamma_host: str = Field(default="https://gamma-api.polymarket.com")

    # Polygon RPC (for on-chain tracking)
    polygon_rpc: str = Field(default="https://polygon-rpc.com")
    polygon_ws: str = Field(default="")  # WebSocket URL for real-time events
    chain_id: int = Field(default=137)

    # Tracked addresses
    gabagool_address: str = Field(
        default="0x6031b6eed1c97e853c6e0f03ad3ce3529351f96d",
        description="Gabagool22's wallet address for tracking",
    )

    # Authentication (optional for read-only)
    private_key: str | None = Field(default=None, description="Wallet private key for trading")
    api_key: str | None = Field(default=None, description="Polymarket API key")
    api_secret: str | None = Field(default=None, description="Polymarket API secret")


class SyntheticSettings(BaseSettings):
    """Synthetic testing / backtesting configuration."""

    model_config = SettingsConfigDict(env_prefix="BACKTEST_")

    # Data paths
    orderbook_data_path: str = Field(default="data/orderbooks")
    fills_data_path: str = Field(default="data/fills")
    results_path: str = Field(default="data/results")

    # Simulation parameters
    simulated_latency_ms: int = Field(default=50, description="Assumed network latency")
    fill_model: Literal["instant", "queue_position", "price_improvement"] = Field(
        default="queue_position",
        description="How to simulate order fills",
    )
    initial_queue_pct: float = Field(
        default=0.5,
        description="Assumed position in queue (0.5 = middle)",
    )

    # Capital
    starting_capital: Decimal = Field(
        default=Decimal("7500"),
        description="Starting capital for simulation (matches gabagool)",
    )


class LoggingSettings(BaseSettings):
    """Logging configuration."""

    model_config = SettingsConfigDict(env_prefix="LOG_")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(default="INFO")
    format: Literal["json", "console"] = Field(default="console")
    file_path: str | None = Field(default="logs/polymarket-arb.log")


class Settings(BaseSettings):
    """Root settings combining all config sections."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    trading: TradingSettings = Field(default_factory=TradingSettings)
    api: APISettings = Field(default_factory=APISettings)
    synthetic: SyntheticSettings = Field(default_factory=SyntheticSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    # Runtime mode
    dry_run: bool = Field(default=True, description="If True, no real orders are placed")
    debug: bool = Field(default=False, description="Enable debug mode")


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
