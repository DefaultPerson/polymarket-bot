"""
Polymarket WebSocket client for real-time orderbook data.

Connects to wss://ws-subscriptions-clob.polymarket.com/ws/market
and streams orderbook updates for subscribed assets.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

import orjson
import websockets
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from websockets import WebSocketClientProtocol
from websockets.exceptions import ConnectionClosed, WebSocketException

from src.utils.logging import get_logger

logger = get_logger(__name__)


class MessageType(str, Enum):
    """WebSocket message types."""

    BOOK = "book"
    PRICE_CHANGE = "price_change"
    TRADE = "trade"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"


@dataclass(frozen=True, slots=True)
class PriceLevel:
    """Single price level in orderbook."""

    price: Decimal
    size: Decimal


@dataclass(slots=True)
class OrderbookUpdate:
    """Parsed orderbook update from WebSocket."""

    asset_id: str
    event_type: str
    timestamp: int
    received_at: datetime

    bids: list[PriceLevel]
    asks: list[PriceLevel]

    last_trade_price: Decimal | None = None
    market_id: str | None = None
    event_slug: str | None = None

    @classmethod
    def from_message(cls, data: dict[str, Any]) -> OrderbookUpdate:
        """Parse raw WebSocket message into OrderbookUpdate."""
        bids = [
            PriceLevel(price=Decimal(b["price"]), size=Decimal(b["size"]))
            for b in data.get("bids", [])
        ]
        asks = [
            PriceLevel(price=Decimal(a["price"]), size=Decimal(a["size"]))
            for a in data.get("asks", [])
        ]

        last_trade = data.get("last_trade_price")

        return cls(
            asset_id=data["asset_id"],
            event_type=data.get("event_type", "book"),
            timestamp=data.get("timestamp", 0),
            received_at=datetime.now(UTC),
            bids=bids,
            asks=asks,
            last_trade_price=Decimal(last_trade) if last_trade else None,
            market_id=data.get("market"),
            event_slug=data.get("event_slug"),
        )

    @property
    def best_bid(self) -> PriceLevel | None:
        """Get best (highest) bid."""
        if not self.bids:
            return None
        return max(self.bids, key=lambda x: x.price)

    @property
    def best_ask(self) -> PriceLevel | None:
        """Get best (lowest) ask."""
        if not self.asks:
            return None
        return min(self.asks, key=lambda x: x.price)

    @property
    def mid_price(self) -> Decimal | None:
        """Calculate mid price."""
        if self.best_bid and self.best_ask:
            return (self.best_bid.price + self.best_ask.price) / 2
        return None

    @property
    def spread(self) -> Decimal | None:
        """Calculate bid-ask spread."""
        if self.best_bid and self.best_ask:
            return self.best_ask.price - self.best_bid.price
        return None


@dataclass
class PolymarketWebSocket:
    """
    Async WebSocket client for Polymarket CLOB.

    Usage:
        async with PolymarketWebSocket() as ws:
            await ws.subscribe(["asset_id_1", "asset_id_2"])
            async for update in ws.updates():
                print(update)
    """

    url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    ping_interval: int = 30
    ping_timeout: int = 10
    max_reconnect_attempts: int = 5

    _ws: WebSocketClientProtocol | None = field(default=None, init=False, repr=False)
    _subscribed_assets: set[str] = field(default_factory=set, init=False, repr=False)
    _running: bool = field(default=False, init=False, repr=False)
    _message_queue: asyncio.Queue[OrderbookUpdate] = field(
        default_factory=asyncio.Queue, init=False, repr=False
    )
    _recv_task: asyncio.Task[None] | None = field(default=None, init=False, repr=False)

    async def __aenter__(self) -> PolymarketWebSocket:
        """Async context manager entry."""
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit."""
        await self.close()

    async def connect(self) -> None:
        """Establish WebSocket connection with retry logic."""
        logger.info("connecting_to_websocket", url=self.url)

        async for attempt in AsyncRetrying(
            retry=retry_if_exception_type(WebSocketException),
            stop=stop_after_attempt(self.max_reconnect_attempts),
            wait=wait_exponential(multiplier=1, min=1, max=30),
            reraise=True,
        ):
            with attempt:
                self._ws = await websockets.connect(
                    self.url,
                    ping_interval=self.ping_interval,
                    ping_timeout=self.ping_timeout,
                    max_size=10 * 1024 * 1024,  # 10MB for large orderbooks
                )
                self._running = True
                logger.info("websocket_connected")

                # Resubscribe to previously subscribed assets
                if self._subscribed_assets:
                    await self._send_subscribe(list(self._subscribed_assets))

                # Start background receiver
                self._recv_task = asyncio.create_task(self._receive_loop())

    async def close(self) -> None:
        """Close WebSocket connection."""
        self._running = False

        if self._recv_task:
            self._recv_task.cancel()
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass

        if self._ws:
            await self._ws.close()
            self._ws = None

        logger.info("websocket_closed")

    async def subscribe(self, asset_ids: list[str]) -> None:
        """Subscribe to orderbook updates for assets."""
        new_assets = set(asset_ids) - self._subscribed_assets
        if not new_assets:
            return

        await self._send_subscribe(list(new_assets))
        self._subscribed_assets.update(new_assets)
        logger.info("subscribed_to_assets", count=len(new_assets))

    async def unsubscribe(self, asset_ids: list[str]) -> None:
        """Unsubscribe from orderbook updates."""
        to_remove = set(asset_ids) & self._subscribed_assets
        if not to_remove:
            return

        msg = {
            "type": "unsubscribe",
            "channel": "book",
            "assets_ids": list(to_remove),
        }
        await self._send(msg)
        self._subscribed_assets -= to_remove
        logger.info("unsubscribed_from_assets", count=len(to_remove))

    async def updates(self) -> AsyncIterator[OrderbookUpdate]:
        """Async iterator yielding orderbook updates."""
        while self._running:
            try:
                update = await asyncio.wait_for(
                    self._message_queue.get(),
                    timeout=60.0,  # Heartbeat timeout
                )
                yield update
            except TimeoutError:
                if self._running:
                    logger.warning("no_updates_received", timeout=60)

    async def _send_subscribe(self, asset_ids: list[str]) -> None:
        """Send subscribe message."""
        msg = {
            "type": "subscribe",
            "channel": "book",
            "assets_ids": asset_ids,
        }
        await self._send(msg)

    async def _send(self, msg: dict[str, Any]) -> None:
        """Send JSON message."""
        if not self._ws:
            raise RuntimeError("WebSocket not connected")
        await self._ws.send(orjson.dumps(msg))

    async def _receive_loop(self) -> None:
        """Background task receiving and parsing messages."""
        if not self._ws:
            return

        try:
            async for raw_msg in self._ws:
                if not self._running:
                    break

                try:
                    data = orjson.loads(raw_msg)

                    # Handle array of updates
                    if isinstance(data, list):
                        updates = data
                    else:
                        updates = [data]

                    for item in updates:
                        # Skip non-book messages
                        if item.get("event_type") != "book":
                            continue

                        update = OrderbookUpdate.from_message(item)
                        await self._message_queue.put(update)

                except (orjson.JSONDecodeError, KeyError, ValueError) as e:
                    logger.warning("failed_to_parse_message", error=str(e))

        except ConnectionClosed as e:
            logger.warning("websocket_connection_closed", code=e.code, reason=e.reason)
            if self._running:
                # Attempt reconnection
                await self._reconnect()

        except Exception as e:
            logger.exception("websocket_error", error=str(e))
            if self._running:
                await self._reconnect()

    async def _reconnect(self) -> None:
        """Attempt to reconnect."""
        logger.info("attempting_reconnect")
        await asyncio.sleep(1)
        try:
            await self.connect()
        except Exception as e:
            logger.error("reconnect_failed", error=str(e))
            self._running = False

    @property
    def is_connected(self) -> bool:
        """Check if WebSocket is connected."""
        return self._ws is not None and self._running

    @property
    def subscribed_count(self) -> int:
        """Number of subscribed assets."""
        return len(self._subscribed_assets)
