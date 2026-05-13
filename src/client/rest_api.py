"""
Polymarket REST API client for market discovery and order management.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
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


@dataclass(frozen=True, slots=True)
class Market:
    """Represents a Polymarket prediction market."""

    slug: str
    condition_id: str
    question: str

    # Token IDs for outcomes
    token_id_up: str
    token_id_down: str

    # Timing
    end_date: datetime | None
    is_active: bool

    # Current prices (optional)
    price_up: Decimal | None = None
    price_down: Decimal | None = None

    @property
    def is_btc_15min(self) -> bool:
        """Check if this is a BTC 15-minute market."""
        return "btc-updown-15m" in self.slug.lower() or "bitcoin-up-or-down" in self.slug.lower()

    @property
    def is_eth_15min(self) -> bool:
        """Check if this is an ETH 15-minute market."""
        return "eth-updown-15m" in self.slug.lower()

    @property
    def time_to_close(self) -> float | None:
        """Seconds until market closes."""
        if not self.end_date:
            return None
        delta = self.end_date - datetime.now(UTC)
        return max(0, delta.total_seconds())


@dataclass
class PolymarketAPI:
    """
    Async REST API client for Polymarket.

    Handles market discovery and read-only operations.
    Order placement requires py-clob-client (not implemented here).
    """

    gamma_url: str = field(default_factory=lambda: get_settings().api.gamma_host)
    clob_url: str = field(default_factory=lambda: get_settings().api.clob_host)

    _session: aiohttp.ClientSession | None = field(default=None, init=False, repr=False)

    async def __aenter__(self) -> PolymarketAPI:
        """Async context manager entry."""
        self._session = aiohttp.ClientSession(
            headers={"Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=30),
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit."""
        if self._session:
            await self._session.close()
            self._session = None

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """Make GET request with retry logic."""
        if not self._session:
            raise RuntimeError("Session not initialized. Use async context manager.")

        async for attempt in AsyncRetrying(
            retry=retry_if_exception_type(aiohttp.ClientError),
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            reraise=True,
        ):
            with attempt:
                async with self._session.get(url, params=params) as resp:
                    resp.raise_for_status()
                    return await resp.json()

    async def get_active_markets(self) -> list[dict[str, Any]]:
        """Get all active (non-closed) markets."""
        url = f"{self.gamma_url}/events"
        params = {"active": "true", "closed": "false"}

        logger.debug("fetching_active_markets", url=url)
        data = await self._get(url, params)

        logger.info("fetched_markets", count=len(data) if isinstance(data, list) else 0)
        return data if isinstance(data, list) else []

    async def _fetch_15min_market_by_slug(self, slug: str) -> dict[str, Any] | None:
        """Fetch a single 15-minute market by exact slug."""
        url = f"{self.gamma_url}/events"
        params = {"slug": slug}

        try:
            data = await self._get(url, params)
            if isinstance(data, list) and len(data) > 0:
                return data[0]
        except Exception as e:
            logger.debug("failed_to_fetch_15min_market", slug=slug, error=str(e))

        return None

    async def _get_15min_markets(self, asset: str, num_windows: int = 4) -> list[Market]:
        """
        Get 15-minute markets by calculating slugs directly.

        The gamma API doesn't return 15m markets in /events listing,
        but they ARE accessible via direct slug query.

        Args:
            asset: 'btc' or 'eth'
            num_windows: Number of 15-minute windows to fetch (current + future)
        """
        now = int(time.time())
        current_window = now - (now % 900)  # Round down to 15-minute boundary

        # Build slugs for current and upcoming windows
        slugs = [f"{asset}-updown-15m-{current_window + (i * 900)}" for i in range(num_windows)]

        # Fetch all in parallel
        tasks = [self._fetch_15min_market_by_slug(slug) for slug in slugs]
        results = await asyncio.gather(*tasks)

        markets = []
        for event in results:
            if event is None:
                continue

            market = self._parse_15min_market(event)
            if market:
                markets.append(market)

        return markets

    def _parse_15min_market(self, event: dict[str, Any]) -> Market | None:
        """Parse 15-minute market event data."""
        import json

        try:
            slug = event.get("slug", "")
            condition_id = event.get("conditionId", "")
            question = event.get("title", event.get("question", ""))

            # Parse end date
            end_date_str = event.get("endDate")
            end_date = None
            if end_date_str:
                try:
                    end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

            # 15-min markets have single market with outcomes array
            markets_data = event.get("markets", [])
            if not markets_data:
                logger.debug("no_markets_in_event", slug=slug)
                return None

            m = markets_data[0]

            # Parse outcomes array (JSON string)
            outcomes = m.get("outcomes", "[]")
            if isinstance(outcomes, str):
                try:
                    outcomes = json.loads(outcomes)
                except Exception:
                    outcomes = []

            # Parse token IDs (JSON string)
            clob_ids = m.get("clobTokenIds", "[]")
            if isinstance(clob_ids, str):
                try:
                    clob_ids = json.loads(clob_ids)
                except Exception:
                    clob_ids = []

            # Parse prices (JSON string)
            prices = m.get("outcomePrices", "[]")
            if isinstance(prices, str):
                try:
                    prices = json.loads(prices)
                except Exception:
                    prices = []

            if len(outcomes) < 2 or len(clob_ids) < 2:
                logger.debug("invalid_outcomes_or_tokens", slug=slug)
                return None

            # Map outcomes to tokens: ["Up", "Down"] -> [token_up, token_down]
            token_id_up = ""
            token_id_down = ""
            price_up = None
            price_down = None

            for i, outcome in enumerate(outcomes):
                outcome_lower = outcome.lower() if isinstance(outcome, str) else ""
                token_id = clob_ids[i] if i < len(clob_ids) else ""
                price_str = prices[i] if i < len(prices) else None

                if "up" in outcome_lower:
                    token_id_up = token_id
                    if price_str:
                        try:
                            price_up = Decimal(str(price_str))
                        except (ValueError, TypeError):
                            pass
                elif "down" in outcome_lower:
                    token_id_down = token_id
                    if price_str:
                        try:
                            price_down = Decimal(str(price_str))
                        except (ValueError, TypeError):
                            pass

            if not token_id_up or not token_id_down:
                logger.debug("missing_token_ids_15min", slug=slug, outcomes=outcomes)
                return None

            return Market(
                slug=slug,
                condition_id=m.get("conditionId", condition_id),
                question=question,
                token_id_up=token_id_up,
                token_id_down=token_id_down,
                end_date=end_date,
                is_active=event.get("active", True),
                price_up=price_up,
                price_down=price_down,
            )

        except Exception as e:
            logger.warning("failed_to_parse_15min_market", error=str(e), slug=event.get("slug"))
            return None

    async def get_btc_15min_markets(self) -> list[Market]:
        """Get currently active BTC 15-minute markets."""
        markets = await self._get_15min_markets("btc", num_windows=4)
        logger.info("found_btc_15min_markets", count=len(markets))
        return markets

    async def get_binary_markets(self, limit: int = 10) -> list[Market]:
        """
        Get any active binary (Yes/No) markets for testing.

        These are NOT the 15-min markets but can be used for paper trading tests.
        """
        all_events = await self.get_active_markets()

        markets = []
        for event in all_events:
            # Look for simple binary markets
            event_markets = event.get("markets", [])
            if not event_markets:
                continue

            for m in event_markets:
                # Skip inactive markets
                if not m.get("active", False):
                    continue
                if m.get("closed", False):
                    continue

                # Check for binary outcomes
                outcomes = m.get("outcomes", "[]")
                if isinstance(outcomes, str):
                    import json
                    try:
                        outcomes = json.loads(outcomes)
                    except Exception:
                        continue

                if len(outcomes) != 2:
                    continue

                # Parse token IDs
                token_ids = m.get("clobTokenIds", "[]")
                if isinstance(token_ids, str):
                    import json
                    try:
                        token_ids = json.loads(token_ids)
                    except Exception:
                        continue

                if len(token_ids) != 2:
                    continue

                market = Market(
                    slug=m.get("slug", ""),
                    condition_id=m.get("conditionId", ""),
                    question=m.get("question", ""),
                    token_id_up=token_ids[0],  # Yes
                    token_id_down=token_ids[1],  # No
                    end_date=m.get("endDate"),
                    is_active=True,
                )
                markets.append(market)

                if len(markets) >= limit:
                    break

            if len(markets) >= limit:
                break

        logger.info("found_binary_markets", count=len(markets))
        return markets

    async def get_eth_15min_markets(self) -> list[Market]:
        """Get currently active ETH 15-minute markets."""
        markets = await self._get_15min_markets("eth", num_windows=4)
        logger.info("found_eth_15min_markets", count=len(markets))
        return markets

    async def get_sol_15min_markets(self) -> list[Market]:
        """Get currently active SOL 15-minute markets."""
        markets = await self._get_15min_markets("sol", num_windows=4)
        logger.info("found_sol_15min_markets", count=len(markets))
        return markets

    async def get_xrp_15min_markets(self) -> list[Market]:
        """Get currently active XRP 15-minute markets."""
        markets = await self._get_15min_markets("xrp", num_windows=4)
        logger.info("found_xrp_15min_markets", count=len(markets))
        return markets

    async def get_all_crypto_15min_markets(self) -> list[Market]:
        """Get all active crypto 15-minute markets.

        Currently BTC + ETH only - SOL/XRP have lower liquidity.
        To include all: use get_extended_crypto_15min_markets()
        """
        btc = await self.get_btc_15min_markets()
        eth = await self.get_eth_15min_markets()
        return btc + eth

    async def get_extended_crypto_15min_markets(self) -> list[Market]:
        """Get extended crypto 15-min markets including SOL/XRP (lower liquidity)."""
        btc = await self.get_btc_15min_markets()
        eth = await self.get_eth_15min_markets()
        sol = await self.get_sol_15min_markets()
        xrp = await self.get_xrp_15min_markets()
        return btc + eth + sol + xrp

    def _parse_market(self, event: dict[str, Any]) -> Market | None:
        """Parse event data into Market object."""
        try:
            slug = event.get("slug", "")
            condition_id = event.get("conditionId", "")
            question = event.get("title", event.get("question", ""))

            # Parse end date
            end_date_str = event.get("endDate")
            end_date = None
            if end_date_str:
                try:
                    end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

            # Find UP and DOWN tokens from markets array
            markets = event.get("markets", [])
            token_id_up = ""
            token_id_down = ""
            price_up = None
            price_down = None

            for m in markets:
                outcome = m.get("outcome", "").lower()
                clob_ids = m.get("clobTokenIds", [])

                if not clob_ids:
                    continue

                token_id = clob_ids[0] if clob_ids else ""
                price_str = m.get("outcomePrices", ["0"])[0] if m.get("outcomePrices") else None

                if "up" in outcome or "yes" in outcome:
                    token_id_up = token_id
                    if price_str:
                        try:
                            price_up = Decimal(price_str)
                        except (ValueError, TypeError):
                            pass
                elif "down" in outcome or "no" in outcome:
                    token_id_down = token_id
                    if price_str:
                        try:
                            price_down = Decimal(price_str)
                        except (ValueError, TypeError):
                            pass

            if not token_id_up or not token_id_down:
                logger.warning("missing_token_ids", slug=slug)
                return None

            return Market(
                slug=slug,
                condition_id=condition_id,
                question=question,
                token_id_up=token_id_up,
                token_id_down=token_id_down,
                end_date=end_date,
                is_active=event.get("active", True),
                price_up=price_up,
                price_down=price_down,
            )

        except Exception as e:
            logger.warning("failed_to_parse_market", error=str(e), slug=event.get("slug"))
            return None

    async def get_orderbook(self, token_id: str) -> dict[str, Any]:
        """Get current orderbook for a token."""
        url = f"{self.clob_url}/book"
        params = {"token_id": token_id}

        return await self._get(url, params)

    async def get_price(self, token_id: str) -> Decimal | None:
        """Get current mid price for a token."""
        try:
            book = await self.get_orderbook(token_id)
            bids = book.get("bids", [])
            asks = book.get("asks", [])

            if bids and asks:
                best_bid = Decimal(bids[0]["price"])
                best_ask = Decimal(asks[0]["price"])
                return (best_bid + best_ask) / 2
        except Exception as e:
            logger.warning("failed_to_get_price", token_id=token_id[:20], error=str(e))

        return None
