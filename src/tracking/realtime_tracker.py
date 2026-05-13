"""
Real-time tracking of gabagool's trades via WebSocket.

Uses Polygon WebSocket subscription to OrderFilled events - no rate limits!
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, AsyncIterator

import websockets
from websockets.asyncio.client import ClientConnection

from config.settings import get_settings
from src.tracking.trade_decoder import DecodedTrade, TradeDecoder, USDC_DECIMALS
from src.utils.logging import get_logger

logger = get_logger(__name__)

# Polymarket CTF Exchange contracts
CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
NEG_RISK_CTF_EXCHANGE = "0xC5d563A36AE78145C45a50134d48A1215220f80a"

# OrderFilled event signature
ORDER_FILLED_TOPIC = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"


@dataclass
class RealtimeGabagoolTracker:
    """
    Real-time tracker for gabagool's on-chain trades.

    Uses WebSocket subscription to OrderFilled events.
    No rate limits, instant updates.
    """

    address: str = field(
        default_factory=lambda: get_settings().api.gabagool_address
    )

    # WebSocket URL (convert RPC to WS)
    ws_url: str = field(default="")

    # State
    trades: list[DecodedTrade] = field(default_factory=list)
    _decoder: TradeDecoder = field(default_factory=TradeDecoder, init=False)
    _ws: ClientConnection | None = field(default=None, init=False)
    _running: bool = field(default=False, init=False)
    _subscription_id: str | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        """Initialize decoder and WebSocket URL."""
        self._decoder = TradeDecoder(tracked_address=self.address)

        # Convert RPC URL to WebSocket URL if not provided
        if not self.ws_url:
            rpc_url = get_settings().api.polygon_rpc
            # dRPC format: https://lb.drpc.org/ogrpc -> wss://lb.drpc.org/ogws
            if "drpc.org/ogrpc" in rpc_url:
                self.ws_url = rpc_url.replace("https://", "wss://").replace("/ogrpc", "/ogws")
            elif "polygon-rpc.com" in rpc_url:
                # Public endpoint doesn't have reliable WS
                self.ws_url = "wss://polygon-bor-rpc.publicnode.com"
            else:
                self.ws_url = rpc_url.replace("https://", "wss://").replace("http://", "ws://")

    async def __aenter__(self) -> RealtimeGabagoolTracker:
        """Connect to WebSocket."""
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Disconnect from WebSocket."""
        await self.disconnect()

    async def connect(self) -> None:
        """Connect to Polygon WebSocket and subscribe to events."""
        logger.info("connecting_to_polygon_ws", url=self.ws_url[:50])

        try:
            self._ws = await websockets.connect(
                self.ws_url,
                ping_interval=30,
                ping_timeout=10,
                close_timeout=5,
            )
            self._running = True
            logger.info("polygon_ws_connected")

            # Subscribe to OrderFilled events for both exchanges
            await self._subscribe_to_events()

        except Exception as e:
            logger.error("polygon_ws_connection_failed", error=str(e))
            raise

    async def disconnect(self) -> None:
        """Disconnect from WebSocket."""
        self._running = False
        if self._ws:
            await self._ws.close()
            self._ws = None
        logger.info("polygon_ws_disconnected")

    async def _subscribe_to_events(self) -> None:
        """Subscribe to OrderFilled events."""
        if not self._ws:
            return

        # Subscribe to logs for both CTF exchanges
        # Filter by OrderFilled topic and gabagool's address in topics
        subscribe_request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "eth_subscribe",
            "params": [
                "logs",
                {
                    "address": [CTF_EXCHANGE, NEG_RISK_CTF_EXCHANGE],
                    "topics": [
                        ORDER_FILLED_TOPIC,
                        None,  # orderHash - any
                        None,  # maker - will filter client-side
                        None,  # taker - will filter client-side
                    ]
                }
            ]
        }

        await self._ws.send(json.dumps(subscribe_request))

        # Wait for subscription confirmation
        response = await self._ws.recv()
        data = json.loads(response)

        if "result" in data:
            self._subscription_id = data["result"]
            logger.info("subscribed_to_order_filled", subscription_id=self._subscription_id)
        else:
            logger.warning("subscription_failed", response=data)

    async def stream_trades(self) -> AsyncIterator[DecodedTrade]:
        """Stream decoded trades in real-time."""
        if not self._ws:
            raise RuntimeError("Not connected. Use async context manager.")

        while self._running:
            try:
                message = await asyncio.wait_for(self._ws.recv(), timeout=60)
                data = json.loads(message)

                # Check if it's a log event
                if data.get("method") == "eth_subscription":
                    params = data.get("params", {})
                    result = params.get("result", {})

                    trade = self._decode_log_event(result)
                    if trade:
                        self.trades.append(trade)
                        yield trade

            except asyncio.TimeoutError:
                # Send ping to keep connection alive
                continue
            except websockets.ConnectionClosed:
                logger.warning("polygon_ws_connection_closed")
                break
            except Exception as e:
                logger.warning("ws_stream_error", error=str(e))
                continue

    def _decode_log_event(self, log: dict) -> DecodedTrade | None:
        """Decode a log event from WebSocket."""
        try:
            topics = log.get("topics", [])
            if len(topics) < 4:
                return None

            # Check if gabagool is maker or taker
            maker = "0x" + topics[2][-40:].lower()
            taker = "0x" + topics[3][-40:].lower()

            gabagool_lower = self.address.lower()
            if maker != gabagool_lower and taker != gabagool_lower:
                return None  # Not gabagool's trade

            # Decode the event
            data = log.get("data", "")
            if data.startswith("0x"):
                data = data[2:]

            if len(data) < 320:
                return None

            maker_asset_id = str(int(data[0:64], 16))
            taker_asset_id = str(int(data[64:128], 16))
            maker_amount_raw = int(data[128:192], 16)
            taker_amount_raw = int(data[192:256], 16)
            fee_raw = int(data[256:320], 16)

            # Convert amounts (both USDC and tokens have 6 decimals)
            maker_amount = Decimal(maker_amount_raw) / Decimal(10**USDC_DECIMALS)
            taker_amount = Decimal(taker_amount_raw) / Decimal(10**USDC_DECIMALS)
            fee = Decimal(fee_raw) / Decimal(10**USDC_DECIMALS)

            is_maker = maker == gabagool_lower

            trade = DecodedTrade(
                tx_hash=log.get("transactionHash", ""),
                block_number=int(log.get("blockNumber", "0x0"), 16),
                log_index=int(log.get("logIndex", "0x0"), 16),
                timestamp=datetime.now(UTC),  # Real-time, use current time
                maker=maker,
                taker=taker,
                maker_asset_id=maker_asset_id,
                taker_asset_id=taker_asset_id,
                maker_amount=maker_amount,
                taker_amount=taker_amount,
                fee=fee,
                is_maker=is_maker,
            )

            logger.debug(
                "gabagool_trade_detected",
                is_maker=is_maker,
                size=str(trade.size),
                price=str(trade.price),
            )

            return trade

        except Exception as e:
            logger.warning("failed_to_decode_ws_log", error=str(e))
            return None

    def get_stats(self) -> dict:
        """Get current trading stats."""
        if not self.trades:
            return {
                "total_trades": 0,
                "total_volume": Decimal("0"),
                "maker_trades": 0,
                "avg_price": None,
            }

        total_volume = sum(t.size for t in self.trades)
        total_cost = sum(t.cost for t in self.trades)
        maker_count = sum(1 for t in self.trades if t.is_maker)

        return {
            "total_trades": len(self.trades),
            "total_volume": total_volume,
            "maker_trades": maker_count,
            "avg_price": total_cost / total_volume if total_volume > 0 else None,
        }


async def test_realtime_tracker() -> None:
    """Test the real-time tracker."""
    from rich.console import Console

    console = Console()
    console.print("[bold cyan]Testing Real-time Gabagool Tracker...[/]")

    async with RealtimeGabagoolTracker() as tracker:
        console.print(f"[green]Connected to WebSocket[/]")
        console.print(f"Tracking: {tracker.address}")
        console.print("[dim]Waiting for gabagool's trades...[/]")

        trade_count = 0
        async for trade in tracker.stream_trades():
            trade_count += 1
            role = "MAKER" if trade.is_maker else "TAKER"
            console.print(
                f"[green]TRADE #{trade_count}[/] | {role} | "
                f"{trade.size:.0f} shares @ ${trade.price:.4f} = ${trade.cost:.2f}"
            )

            if trade_count >= 20:  # Stop after 20 trades for test
                break

        stats = tracker.get_stats()
        console.print(f"\n[bold]Stats:[/] {stats}")


if __name__ == "__main__":
    asyncio.run(test_realtime_tracker())
