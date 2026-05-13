"""
Decode Polymarket on-chain events into structured trade data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from src.utils.logging import get_logger

if TYPE_CHECKING:
    from src.tracking.polygon_client import RawLog

logger = get_logger(__name__)

# USDC has 6 decimals on Polygon
USDC_DECIMALS = 6


@dataclass(frozen=True, slots=True)
class DecodedTrade:
    """Decoded trade from on-chain OrderFilled event."""

    tx_hash: str
    block_number: int
    log_index: int
    timestamp: datetime

    # Addresses
    maker: str
    taker: str

    # Asset IDs (token IDs in CTF)
    maker_asset_id: str
    taker_asset_id: str

    # Amounts
    maker_amount: Decimal  # Shares (no decimals in CTF)
    taker_amount: Decimal  # USDC (6 decimals)
    fee: Decimal

    # Derived
    is_maker: bool  # True if tracked address is maker
    side: str | None = None  # "UP" or "DOWN" (set later when mapped)
    market_slug: str | None = None  # Set later when mapped

    @property
    def price(self) -> Decimal:
        """Calculate price per share (USDC/share)."""
        # maker_asset=0 means maker paid USDC, got shares
        # taker_asset=0 means taker paid USDC, maker got shares
        if self.maker_asset_id == "0":
            # Maker paid USDC (maker_amount), got shares (taker_amount)
            if self.taker_amount > 0:
                return self.maker_amount / self.taker_amount
        else:
            # Maker received USDC (taker_amount), gave shares (maker_amount)
            if self.maker_amount > 0:
                return self.taker_amount / self.maker_amount
        return Decimal("0")

    @property
    def size(self) -> Decimal:
        """Get trade size in shares."""
        if self.maker_asset_id == "0":
            # Maker paid USDC, taker_amount is shares
            return self.taker_amount
        else:
            # Maker gave shares
            return self.maker_amount

    @property
    def cost(self) -> Decimal:
        """Get trade cost in USDC."""
        if self.maker_asset_id == "0":
            # Maker paid USDC
            return self.maker_amount
        else:
            # Taker paid USDC
            return self.taker_amount

    @property
    def token_id(self) -> str:
        """Get the conditional token ID (non-USDC asset)."""
        if self.maker_asset_id == "0":
            return self.taker_asset_id
        return self.maker_asset_id

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "tx_hash": self.tx_hash,
            "block_number": self.block_number,
            "timestamp": self.timestamp.isoformat(),
            "maker": self.maker,
            "taker": self.taker,
            "maker_asset_id": self.maker_asset_id,
            "taker_asset_id": self.taker_asset_id,
            "maker_amount": str(self.maker_amount),
            "taker_amount": str(self.taker_amount),
            "fee": str(self.fee),
            "price": str(self.price),
            "size": str(self.size),
            "is_maker": self.is_maker,
            "side": self.side,
            "market_slug": self.market_slug,
        }


@dataclass
class TradeDecoder:
    """
    Decode OrderFilled events from Polymarket CTF Exchange.

    Event: OrderFilled(bytes32 orderHash, address maker, address taker,
                       uint256 makerAssetId, uint256 takerAssetId,
                       uint256 makerAmountFilled, uint256 takerAmountFilled, uint256 fee)
    """

    tracked_address: str = ""

    # Cache for block timestamps
    _block_timestamps: dict[int, int] = field(default_factory=dict)

    def decode_order_filled(
        self,
        log: RawLog,
        block_timestamp: int | None = None,
    ) -> DecodedTrade | None:
        """
        Decode OrderFilled event log.

        Args:
            log: Raw log from RPC
            block_timestamp: Unix timestamp of block (optional)
        """
        try:
            # Topics: [event_sig, orderHash, maker, taker]
            if len(log.topics) < 4:
                logger.debug("insufficient_topics", tx=log.transaction_hash)
                return None

            # Extract indexed parameters from topics
            order_hash = log.topics[1]
            maker = "0x" + log.topics[2][-40:]  # Last 20 bytes
            taker = "0x" + log.topics[3][-40:]

            # Decode non-indexed parameters from data
            # Data layout: makerAssetId, takerAssetId, makerAmountFilled, takerAmountFilled, fee
            # Each uint256 is 32 bytes = 64 hex chars
            data = log.data
            if data.startswith("0x"):
                data = data[2:]

            if len(data) < 320:  # 5 * 64 = 320 hex chars
                logger.debug("insufficient_data", tx=log.transaction_hash)
                return None

            maker_asset_id = str(int(data[0:64], 16))
            taker_asset_id = str(int(data[64:128], 16))
            maker_amount_raw = int(data[128:192], 16)
            taker_amount_raw = int(data[192:256], 16)
            fee_raw = int(data[256:320], 16)

            # Convert amounts - both USDC and conditional tokens have 6 decimals
            # Asset 0 = USDC, other assets = conditional tokens
            maker_amount = Decimal(maker_amount_raw) / Decimal(10**USDC_DECIMALS)
            taker_amount = Decimal(taker_amount_raw) / Decimal(10**USDC_DECIMALS)

            fee = Decimal(fee_raw) / Decimal(10**USDC_DECIMALS)

            # Determine if tracked address is maker
            is_maker = maker.lower() == self.tracked_address.lower()

            # Convert timestamp
            ts = block_timestamp or log.block_timestamp or 0
            timestamp = datetime.fromtimestamp(ts, tz=UTC) if ts else datetime.now(UTC)

            return DecodedTrade(
                tx_hash=log.transaction_hash,
                block_number=log.block_number,
                log_index=log.log_index,
                timestamp=timestamp,
                maker=maker,
                taker=taker,
                maker_asset_id=maker_asset_id,
                taker_asset_id=taker_asset_id,
                maker_amount=maker_amount,
                taker_amount=taker_amount,
                fee=fee,
                is_maker=is_maker,
            )

        except Exception as e:
            logger.warning(
                "failed_to_decode_order_filled",
                tx=log.transaction_hash,
                error=str(e),
            )
            return None

    def decode_logs(
        self,
        logs: list[RawLog],
        block_timestamps: dict[int, int] | None = None,
    ) -> list[DecodedTrade]:
        """
        Decode multiple OrderFilled logs.

        Args:
            logs: List of raw logs
            block_timestamps: Map of block_number -> unix timestamp
        """
        timestamps = block_timestamps or {}
        trades = []

        for log in logs:
            ts = timestamps.get(log.block_number)
            trade = self.decode_order_filled(log, ts)
            if trade:
                trades.append(trade)

        return trades


def map_trades_to_markets(
    trades: list[DecodedTrade],
    asset_to_market: dict[str, str],
    asset_to_side: dict[str, str],
) -> list[DecodedTrade]:
    """
    Map decoded trades to market slugs and sides.

    Args:
        trades: List of decoded trades
        asset_to_market: Map of asset_id -> market_slug
        asset_to_side: Map of asset_id -> "UP" or "DOWN"

    Returns:
        New list of trades with market_slug and side set
    """
    mapped = []

    for trade in trades:
        # Try to find market from maker asset
        asset_id = trade.maker_asset_id
        market_slug = asset_to_market.get(asset_id)
        side = asset_to_side.get(asset_id)

        if not market_slug:
            # Try taker asset
            asset_id = trade.taker_asset_id
            market_slug = asset_to_market.get(asset_id)
            side = asset_to_side.get(asset_id)

        if market_slug and side:
            # Create new trade with market info
            mapped.append(
                DecodedTrade(
                    tx_hash=trade.tx_hash,
                    block_number=trade.block_number,
                    log_index=trade.log_index,
                    timestamp=trade.timestamp,
                    maker=trade.maker,
                    taker=trade.taker,
                    maker_asset_id=trade.maker_asset_id,
                    taker_asset_id=trade.taker_asset_id,
                    maker_amount=trade.maker_amount,
                    taker_amount=trade.taker_amount,
                    fee=trade.fee,
                    is_maker=trade.is_maker,
                    side=side,
                    market_slug=market_slug,
                )
            )
        else:
            # Include unmapped trades too
            mapped.append(trade)

    return mapped
