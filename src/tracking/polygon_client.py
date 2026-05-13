"""
Polygon RPC client for on-chain event tracking.

Fetches logs and transactions from Polygon network.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import aiohttp
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from config.settings import get_settings
from src.utils.logging import get_logger

logger = get_logger(__name__)

# Polymarket contract addresses on Polygon
CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
NEG_RISK_CTF_EXCHANGE = "0xC5d563A36AE78145C45a50134d48A1215220f80a"
CONDITIONAL_TOKENS = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"

# Event signatures (keccak256 hash of event signature)
# OrderFilled(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)
ORDER_FILLED_TOPIC = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"

# Transfer event for ERC1155 (conditional tokens)
# TransferSingle(address,address,address,uint256,uint256)
TRANSFER_SINGLE_TOPIC = "0xc3d58168c5ae7397731d063d5bbf3d657854427343f4c083240f7aacaa2d0f62"


@dataclass
class RawLog:
    """Raw log from Polygon RPC."""

    address: str
    topics: list[str]
    data: str
    block_number: int
    transaction_hash: str
    log_index: int
    block_timestamp: int | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RawLog:
        """Parse from RPC response."""
        return cls(
            address=d.get("address", ""),
            topics=d.get("topics", []),
            data=d.get("data", "0x"),
            block_number=int(d.get("blockNumber", "0x0"), 16),
            transaction_hash=d.get("transactionHash", ""),
            log_index=int(d.get("logIndex", "0x0"), 16),
        )


@dataclass
class PolygonClient:
    """
    Async client for Polygon RPC.

    Fetches logs and block data for on-chain analysis.
    """

    rpc_url: str = field(default_factory=lambda: get_settings().api.polygon_rpc)

    _session: aiohttp.ClientSession | None = field(default=None, init=False, repr=False)
    _request_id: int = field(default=0, init=False, repr=False)

    async def __aenter__(self) -> PolygonClient:
        """Async context manager entry."""
        self._session = aiohttp.ClientSession(
            headers={"Content-Type": "application/json"},
            timeout=aiohttp.ClientTimeout(total=30),
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit."""
        if self._session:
            await self._session.close()
            self._session = None

    async def _rpc_call(self, method: str, params: list[Any]) -> Any:
        """Make JSON-RPC call with retry logic."""
        if not self._session:
            raise RuntimeError("Session not initialized. Use async context manager.")

        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": self._request_id,
        }

        async for attempt in AsyncRetrying(
            retry=retry_if_exception_type((aiohttp.ClientError, asyncio.TimeoutError)),
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            reraise=True,
        ):
            with attempt:
                async with self._session.post(self.rpc_url, json=payload) as resp:
                    resp.raise_for_status()
                    result = await resp.json()

                    if "error" in result:
                        error = result["error"]
                        raise RuntimeError(f"RPC error: {error.get('message', error)}")

                    return result.get("result")

    async def get_block_number(self) -> int:
        """Get current block number."""
        result = await self._rpc_call("eth_blockNumber", [])
        return int(result, 16)

    async def get_block(self, block_number: int | str = "latest") -> dict[str, Any]:
        """Get block by number."""
        if isinstance(block_number, int):
            block_number = hex(block_number)
        return await self._rpc_call("eth_getBlockByNumber", [block_number, False])

    async def get_block_timestamp(self, block_number: int) -> int:
        """Get timestamp for a block."""
        block = await self.get_block(block_number)
        return int(block.get("timestamp", "0x0"), 16)

    async def get_logs(
        self,
        address: str | list[str],
        topics: list[str | list[str] | None] | None = None,
        from_block: int | str = "latest",
        to_block: int | str = "latest",
    ) -> list[RawLog]:
        """
        Fetch logs matching filter criteria.

        Args:
            address: Contract address(es) to filter
            topics: Event topics to filter
            from_block: Start block (number or 'latest')
            to_block: End block (number or 'latest')
        """
        filter_params: dict[str, Any] = {}

        if isinstance(address, list):
            filter_params["address"] = address
        else:
            filter_params["address"] = address

        if topics:
            filter_params["topics"] = topics

        if isinstance(from_block, int):
            filter_params["fromBlock"] = hex(from_block)
        else:
            filter_params["fromBlock"] = from_block

        if isinstance(to_block, int):
            filter_params["toBlock"] = hex(to_block)
        else:
            filter_params["toBlock"] = to_block

        result = await self._rpc_call("eth_getLogs", [filter_params])

        logs = []
        for log_data in result or []:
            logs.append(RawLog.from_dict(log_data))

        return logs

    async def get_order_filled_logs(
        self,
        address: str | None = None,
        from_block: int | str = "latest",
        to_block: int | str = "latest",
        chunk_size: int = 50,  # Max blocks per query (dRPC free tier limit)
    ) -> list[RawLog]:
        """
        Get OrderFilled events from CTF Exchange.

        Args:
            address: Filter by maker or taker address (optional)
            from_block: Start block
            to_block: End block
            chunk_size: Max blocks per RPC call (to avoid "range too large" errors)
        """
        # Convert to integers if needed
        if from_block == "latest":
            from_block = await self.get_block_number()
        if to_block == "latest":
            to_block = await self.get_block_number()

        from_block = int(from_block)
        to_block = int(to_block)

        # Query each contract separately to avoid RPC limits
        contracts = [CTF_EXCHANGE, NEG_RISK_CTF_EXCHANGE]
        all_logs: list[RawLog] = []

        for contract in contracts:
            # Split into chunks to avoid RPC limits
            current_from = from_block
            while current_from <= to_block:
                current_to = min(current_from + chunk_size - 1, to_block)

                if address:
                    # Pad address to 32 bytes for topic filtering
                    padded = "0x" + address.lower().replace("0x", "").zfill(64)

                    # Get logs where address is maker
                    maker_topics: list[str | list[str] | None] = [
                        ORDER_FILLED_TOPIC,
                        None,  # orderHash - any
                        padded,  # maker
                    ]
                    logs = await self.get_logs(
                        address=contract,
                        topics=maker_topics,
                        from_block=current_from,
                        to_block=current_to,
                    )

                    # Get logs where address is taker
                    taker_topics: list[str | list[str] | None] = [
                        ORDER_FILLED_TOPIC,
                        None,  # orderHash - any
                        None,  # maker - any
                        padded,  # taker
                    ]
                    taker_logs = await self.get_logs(
                        address=contract,
                        topics=taker_topics,
                        from_block=current_from,
                        to_block=current_to,
                    )

                    # Combine and dedupe
                    seen = {(log.transaction_hash, log.log_index) for log in logs}
                    for log in taker_logs:
                        if (log.transaction_hash, log.log_index) not in seen:
                            logs.append(log)
                else:
                    logs = await self.get_logs(
                        address=contract,
                        topics=[ORDER_FILLED_TOPIC],
                        from_block=current_from,
                        to_block=current_to,
                    )

                all_logs.extend(logs)
                current_from = current_to + 1

        return all_logs

    async def get_transfer_logs(
        self,
        address: str,
        from_block: int | str = "latest",
        to_block: int | str = "latest",
    ) -> list[RawLog]:
        """
        Get ERC1155 TransferSingle events for an address.

        Args:
            address: Wallet address to track
            from_block: Start block
            to_block: End block
        """
        padded = "0x" + address.lower().replace("0x", "").zfill(64)

        # TransferSingle(operator, from, to, id, value)
        # Topics: [event_sig, operator, from, to]
        # Get transfers TO this address
        to_logs = await self.get_logs(
            address=CONDITIONAL_TOKENS,
            topics=[TRANSFER_SINGLE_TOPIC, None, None, padded],
            from_block=from_block,
            to_block=to_block,
        )

        # Get transfers FROM this address
        from_logs = await self.get_logs(
            address=CONDITIONAL_TOKENS,
            topics=[TRANSFER_SINGLE_TOPIC, None, padded, None],
            from_block=from_block,
            to_block=to_block,
        )

        # Combine
        all_logs = to_logs + from_logs

        # Sort by block number
        all_logs.sort(key=lambda x: (x.block_number, x.log_index))

        return all_logs

    async def get_blocks_for_time_range(
        self,
        start_time: datetime,
        end_time: datetime | None = None,
    ) -> tuple[int, int]:
        """
        Estimate block range for a time period.

        Polygon averages ~2 second block time.
        """
        if end_time is None:
            end_time = datetime.now(UTC)

        current_block = await self.get_block_number()
        current_time = datetime.now(UTC)

        # Estimate blocks based on ~2 second block time
        seconds_ago_start = (current_time - start_time).total_seconds()
        seconds_ago_end = (current_time - end_time).total_seconds()

        blocks_per_second = 0.5  # ~2 second blocks

        from_block = max(0, int(current_block - seconds_ago_start * blocks_per_second))
        to_block = max(from_block, int(current_block - seconds_ago_end * blocks_per_second))

        return from_block, to_block
