"""
Track gabagool22's on-chain trading activity.

Fetches historical trades and provides real-time stats for comparison.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from config.settings import get_settings
from src.tracking.polygon_client import PolygonClient
from src.tracking.trade_decoder import DecodedTrade, TradeDecoder, map_trades_to_markets
from src.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass
class TradeStats:
    """Statistics for a set of trades."""

    total_trades: int = 0
    up_trades: int = 0
    down_trades: int = 0

    total_volume: Decimal = Decimal("0")
    up_volume: Decimal = Decimal("0")
    down_volume: Decimal = Decimal("0")

    avg_up_price: Decimal | None = None
    avg_down_price: Decimal | None = None
    avg_combined_price: Decimal | None = None

    maker_trades: int = 0
    taker_trades: int = 0

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "total_trades": self.total_trades,
            "up_trades": self.up_trades,
            "down_trades": self.down_trades,
            "total_volume": str(self.total_volume),
            "up_volume": str(self.up_volume),
            "down_volume": str(self.down_volume),
            "avg_up_price": str(self.avg_up_price) if self.avg_up_price else None,
            "avg_down_price": str(self.avg_down_price) if self.avg_down_price else None,
            "avg_combined_price": str(self.avg_combined_price) if self.avg_combined_price else None,
            "maker_trades": self.maker_trades,
            "taker_trades": self.taker_trades,
        }


@dataclass
class GabagoolTracker:
    """
    Track gabagool22's on-chain trading activity.

    Fetches historical trades and calculates statistics
    for comparison with our paper trading.
    """

    address: str = field(
        default_factory=lambda: get_settings().api.gabagool_address
    )
    polygon_rpc: str = field(
        default_factory=lambda: get_settings().api.polygon_rpc
    )

    # Trade history
    trades: list[DecodedTrade] = field(default_factory=list)

    # Asset mapping (populated by caller)
    asset_to_market: dict[str, str] = field(default_factory=dict)
    asset_to_side: dict[str, str] = field(default_factory=dict)

    # Client instances
    _client: PolygonClient | None = field(default=None, init=False, repr=False)
    _decoder: TradeDecoder = field(default_factory=TradeDecoder, init=False, repr=False)

    def __post_init__(self) -> None:
        """Initialize decoder with tracked address."""
        self._decoder = TradeDecoder(tracked_address=self.address)

    async def __aenter__(self) -> GabagoolTracker:
        """Async context manager entry."""
        self._client = PolygonClient(rpc_url=self.polygon_rpc)
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.__aexit__(*args)
            self._client = None

    async def fetch_history(
        self,
        hours: int = 24,
        map_markets: bool = True,
    ) -> list[DecodedTrade]:
        """
        Fetch historical trades for the tracked address.

        Args:
            hours: Number of hours to look back
            map_markets: Whether to map trades to market slugs

        Returns:
            List of decoded trades
        """
        if not self._client:
            raise RuntimeError("Client not initialized. Use async context manager.")

        start_time = datetime.now(UTC) - timedelta(hours=hours)
        from_block, to_block = await self._client.get_blocks_for_time_range(start_time)

        logger.info(
            "fetching_gabagool_history",
            address=self.address[:10],
            from_block=from_block,
            to_block=to_block,
            hours=hours,
        )

        # Fetch OrderFilled logs
        logs = await self._client.get_order_filled_logs(
            address=self.address,
            from_block=from_block,
            to_block=to_block,
        )

        logger.info("fetched_order_filled_logs", count=len(logs))

        if not logs:
            return []

        # Get block timestamps for accurate timing
        block_numbers = list({log.block_number for log in logs})
        timestamps = {}

        # Batch fetch timestamps (limit concurrent requests)
        batch_size = 10
        for i in range(0, len(block_numbers), batch_size):
            batch = block_numbers[i : i + batch_size]
            tasks = [self._client.get_block_timestamp(bn) for bn in batch]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for bn, ts in zip(batch, results):
                if isinstance(ts, int):
                    timestamps[bn] = ts

        # Decode logs
        trades = self._decoder.decode_logs(logs, timestamps)

        logger.info("decoded_trades", count=len(trades))

        # Map to markets if requested and mappings available
        if map_markets and self.asset_to_market:
            trades = map_trades_to_markets(
                trades, self.asset_to_market, self.asset_to_side
            )

        # Store and return
        self.trades = trades
        return trades

    async def fetch_recent(
        self,
        minutes: int = 15,
    ) -> list[DecodedTrade]:
        """
        Fetch recent trades (last N minutes).

        Useful for real-time tracking.
        """
        if not self._client:
            raise RuntimeError("Client not initialized. Use async context manager.")

        start_time = datetime.now(UTC) - timedelta(minutes=minutes)
        from_block, to_block = await self._client.get_blocks_for_time_range(start_time)

        logs = await self._client.get_order_filled_logs(
            address=self.address,
            from_block=from_block,
            to_block=to_block,
        )

        if not logs:
            return []

        # Get timestamps
        block_numbers = list({log.block_number for log in logs})
        timestamps = {}
        for bn in block_numbers:
            try:
                timestamps[bn] = await self._client.get_block_timestamp(bn)
            except Exception:
                pass

        # Decode
        trades = self._decoder.decode_logs(logs, timestamps)

        # Map markets
        if self.asset_to_market:
            trades = map_trades_to_markets(
                trades, self.asset_to_market, self.asset_to_side
            )

        # Merge with existing trades (avoid duplicates)
        existing_keys = {(t.tx_hash, t.log_index) for t in self.trades}
        for trade in trades:
            if (trade.tx_hash, trade.log_index) not in existing_keys:
                self.trades.append(trade)
                existing_keys.add((trade.tx_hash, trade.log_index))

        return trades

    def get_stats(
        self,
        market_slug: str | None = None,
        since: datetime | None = None,
    ) -> TradeStats:
        """
        Calculate trading statistics.

        Args:
            market_slug: Filter by market (optional)
            since: Only include trades after this time (optional)
        """
        trades = self.trades

        # Filter by market
        if market_slug:
            trades = [t for t in trades if t.market_slug == market_slug]

        # Filter by time
        if since:
            trades = [t for t in trades if t.timestamp >= since]

        if not trades:
            return TradeStats()

        # Calculate stats
        up_trades = [t for t in trades if t.side == "UP"]
        down_trades = [t for t in trades if t.side == "DOWN"]

        # Total volume (regardless of side mapping)
        total_volume = sum(t.size for t in trades)
        total_cost = sum(t.cost for t in trades)

        up_volume = sum(t.size for t in up_trades) if up_trades else Decimal("0")
        down_volume = sum(t.size for t in down_trades) if down_trades else Decimal("0")
        up_cost = sum(t.cost for t in up_trades) if up_trades else Decimal("0")
        down_cost = sum(t.cost for t in down_trades) if down_trades else Decimal("0")

        avg_up = up_cost / up_volume if up_volume > 0 else None
        avg_down = down_cost / down_volume if down_volume > 0 else None
        avg_combined = None
        if avg_up is not None and avg_down is not None:
            avg_combined = avg_up + avg_down

        maker_count = sum(1 for t in trades if t.is_maker)
        taker_count = len(trades) - maker_count

        # Calculate average price across all trades
        avg_price = total_cost / total_volume if total_volume > 0 else None

        return TradeStats(
            total_trades=len(trades),
            up_trades=len(up_trades),
            down_trades=len(down_trades),
            total_volume=total_volume,
            up_volume=up_volume,
            down_volume=down_volume,
            avg_up_price=avg_up,
            avg_down_price=avg_down,
            avg_combined_price=avg_combined if avg_combined else avg_price,
            maker_trades=maker_count,
            taker_trades=taker_count,
        )

    def get_market_stats(self) -> dict[str, TradeStats]:
        """Get stats breakdown by market."""
        markets = {t.market_slug for t in self.trades if t.market_slug}
        return {slug: self.get_stats(market_slug=slug) for slug in markets}

    def get_trades_for_market(self, market_slug: str) -> list[DecodedTrade]:
        """Get all trades for a specific market."""
        return [t for t in self.trades if t.market_slug == market_slug]

    def print_summary(self) -> None:
        """Print summary to console."""
        stats = self.get_stats()

        print()
        print("=" * 50)
        print("GABAGOOL22 TRADE SUMMARY")
        print("=" * 50)
        print(f"Address: {self.address[:10]}...{self.address[-8:]}")
        print(f"Total Trades: {stats.total_trades}")
        print(f"  UP: {stats.up_trades} | DOWN: {stats.down_trades}")
        print(f"  Maker: {stats.maker_trades} | Taker: {stats.taker_trades}")
        print()
        print(f"Volume: {stats.total_volume} shares")
        print(f"  UP: {stats.up_volume} | DOWN: {stats.down_volume}")
        print()
        if stats.avg_up_price:
            print(f"Avg UP Price: ${stats.avg_up_price:.4f}")
        if stats.avg_down_price:
            print(f"Avg DOWN Price: ${stats.avg_down_price:.4f}")
        if stats.avg_combined_price:
            print(f"Avg Combined: ${stats.avg_combined_price:.4f}")
        print("=" * 50)


async def test_tracker() -> None:
    """Test the tracker with gabagool's address."""
    from rich.console import Console

    console = Console()

    console.print("[bold cyan]Testing Gabagool Tracker...[/]")

    async with GabagoolTracker() as tracker:
        console.print(f"Tracking: {tracker.address}")

        # Fetch last 15 minutes (less data for test)
        trades = await tracker.fetch_recent(minutes=15)

        console.print(f"[green]Found {len(trades)} trades[/]")

        for trade in trades[:10]:  # Show first 10
            console.print(
                f"  {trade.timestamp.strftime('%H:%M:%S')} | "
                f"{'MAKER' if trade.is_maker else 'TAKER'} | "
                f"{trade.size:.0f} shares @ ${trade.price:.4f} = ${trade.cost:.2f} | "
                f"token={trade.token_id[:15]}..."
            )

        if len(trades) > 5:
            console.print(f"  ... and {len(trades) - 5} more")

        # Print summary
        tracker.print_summary()


if __name__ == "__main__":
    asyncio.run(test_tracker())
