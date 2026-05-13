# Implementation Guide: Polymarket Spread Arbitrage Bot

**Based on**: gabagool22 strategy reverse engineering
**Status**: Reference implementation outline

---

## Architecture Overview

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Market Monitor │────▶│  Arbitrage Calc  │────▶│ Order Executor  │
│  (WebSocket)    │     │  (Spread Check)  │     │ (CLOB API)      │
└─────────────────┘     └──────────────────┘     └─────────────────┘
         │                       │                        │
         ▼                       ▼                        ▼
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Orderbook      │     │  Position        │     │  Balance        │
│  State          │     │  Calculator      │     │  Manager        │
└─────────────────┘     └──────────────────┘     └─────────────────┘
```

---

## 1. Core Components

### 1.1 Market Monitor

```python
import asyncio
import json
from websockets import connect

class MarketMonitor:
    POLYMARKET_WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    def __init__(self, market_ids: list[str]):
        self.market_ids = market_ids
        self.orderbooks = {}
        self.callbacks = []

    async def connect(self):
        async with connect(self.POLYMARKET_WS) as ws:
            # Subscribe to markets
            for market_id in self.market_ids:
                await ws.send(json.dumps({
                    "type": "subscribe",
                    "channel": "book",
                    "market": market_id
                }))

            async for message in ws:
                data = json.loads(message)
                await self._handle_message(data)

    async def _handle_message(self, data: dict):
        if data.get("event_type") == "book":
            market_id = data["market"]
            self.orderbooks[market_id] = {
                "bids": data["bids"],
                "asks": data["asks"],
                "timestamp": data["timestamp"]
            }
            for callback in self.callbacks:
                await callback(market_id, self.orderbooks[market_id])

    def on_update(self, callback):
        self.callbacks.append(callback)
```

### 1.2 Arbitrage Calculator

```python
from dataclasses import dataclass
from decimal import Decimal

@dataclass
class ArbitrageOpportunity:
    yes_price: Decimal
    no_price: Decimal
    combined: Decimal
    profit_margin: Decimal
    max_size: Decimal
    expected_profit: Decimal

class ArbitrageCalculator:
    FEE_RATE = Decimal("0.02")  # 2% on winning positions
    MIN_PROFIT_MARGIN = Decimal("0.025")  # 2.5% minimum to cover fees

    def calculate(
        self,
        yes_book: dict,
        no_book: dict,
        max_position: Decimal = Decimal("10000")
    ) -> ArbitrageOpportunity | None:
        """
        Calculate arbitrage opportunity from orderbooks
        """
        if not yes_book["asks"] or not no_book["asks"]:
            return None

        # Best ask prices
        yes_price = Decimal(yes_book["asks"][0]["price"])
        no_price = Decimal(no_book["asks"][0]["price"])
        combined = yes_price + no_price

        # Check if arbitrage exists
        if combined >= Decimal("1.0"):
            return None

        profit_margin = Decimal("1.0") - combined

        # Need margin > fee to profit
        if profit_margin < self.MIN_PROFIT_MARGIN:
            return None

        # Calculate max size based on available liquidity
        yes_liquidity = self._get_depth(yes_book["asks"], yes_price + Decimal("0.02"))
        no_liquidity = self._get_depth(no_book["asks"], no_price + Decimal("0.02"))
        max_size = min(yes_liquidity, no_liquidity, max_position)

        # Expected profit (gross, before fees)
        expected_profit = max_size * profit_margin

        return ArbitrageOpportunity(
            yes_price=yes_price,
            no_price=no_price,
            combined=combined,
            profit_margin=profit_margin,
            max_size=max_size,
            expected_profit=expected_profit
        )

    def _get_depth(self, asks: list, max_price: Decimal) -> Decimal:
        """Sum available size at prices <= max_price"""
        total = Decimal("0")
        for level in asks:
            if Decimal(level["price"]) <= max_price:
                total += Decimal(level["size"])
            else:
                break
        return total
```

### 1.3 Balance Manager

```python
from dataclasses import dataclass, field

@dataclass
class Position:
    yes_shares: Decimal = Decimal("0")
    no_shares: Decimal = Decimal("0")
    yes_cost: Decimal = Decimal("0")
    no_cost: Decimal = Decimal("0")

    @property
    def balance_ratio(self) -> Decimal:
        if self.no_shares == 0:
            return Decimal("inf")
        return self.yes_shares / self.no_shares

    @property
    def total_cost(self) -> Decimal:
        return self.yes_cost + self.no_cost

    @property
    def balanced_pairs(self) -> Decimal:
        return min(self.yes_shares, self.no_shares)

class BalanceManager:
    MAX_IMBALANCE = Decimal("1.3")

    def __init__(self):
        self.positions: dict[str, Position] = {}

    def get_position(self, market_id: str) -> Position:
        if market_id not in self.positions:
            self.positions[market_id] = Position()
        return self.positions[market_id]

    def should_buy_yes(self, market_id: str) -> bool:
        pos = self.get_position(market_id)
        # Buy YES if we have more NO (ratio < 1/1.3)
        return pos.balance_ratio < (1 / self.MAX_IMBALANCE)

    def should_buy_no(self, market_id: str) -> bool:
        pos = self.get_position(market_id)
        # Buy NO if we have more YES (ratio > 1.3)
        return pos.balance_ratio > self.MAX_IMBALANCE

    def can_buy_both(self, market_id: str) -> bool:
        pos = self.get_position(market_id)
        # Can buy both if within balance
        return (1 / self.MAX_IMBALANCE) <= pos.balance_ratio <= self.MAX_IMBALANCE

    def update_position(
        self,
        market_id: str,
        side: str,
        shares: Decimal,
        cost: Decimal
    ):
        pos = self.get_position(market_id)
        if side == "yes":
            pos.yes_shares += shares
            pos.yes_cost += cost
        else:
            pos.no_shares += shares
            pos.no_cost += cost
```

### 1.4 Order Executor

```python
from py_clob_client import ClobClient
from py_clob_client.order_builder import OrderBuilder

class OrderExecutor:
    def __init__(self, private_key: str):
        self.client = ClobClient(
            host="https://clob.polymarket.com",
            key=private_key,
            chain_id=137  # Polygon mainnet
        )

    async def execute_market_buy(
        self,
        token_id: str,
        size: Decimal,
        max_price: Decimal
    ) -> dict:
        """
        Execute market buy up to max_price
        """
        order = OrderBuilder(self.client).market_order(
            token_id=token_id,
            amount=float(size),
            is_buy=True
        )

        # Submit order
        result = self.client.create_order(order)
        return result

    async def execute_arbitrage(
        self,
        yes_token: str,
        no_token: str,
        size: Decimal,
        yes_price: Decimal,
        no_price: Decimal
    ) -> tuple[dict, dict]:
        """
        Execute balanced buy on both sides
        """
        # Execute both orders (not atomic, but fast)
        yes_result = await self.execute_market_buy(
            yes_token, size, yes_price + Decimal("0.02")
        )
        no_result = await self.execute_market_buy(
            no_token, size, no_price + Decimal("0.02")
        )
        return yes_result, no_result
```

---

## 2. Main Bot Loop

```python
import asyncio
from decimal import Decimal

class ArbitrageBot:
    def __init__(
        self,
        private_key: str,
        markets: list[dict]  # [{"id": "...", "yes_token": "...", "no_token": "..."}]
    ):
        self.monitor = MarketMonitor([m["id"] for m in markets])
        self.calculator = ArbitrageCalculator()
        self.balance_mgr = BalanceManager()
        self.executor = OrderExecutor(private_key)
        self.markets = {m["id"]: m for m in markets}

    async def run(self):
        # Register callback for orderbook updates
        self.monitor.on_update(self._on_orderbook_update)

        # Start monitoring
        await self.monitor.connect()

    async def _on_orderbook_update(self, market_id: str, book: dict):
        market = self.markets.get(market_id)
        if not market:
            return

        # Get both orderbooks
        yes_book = self.monitor.orderbooks.get(market["yes_token"])
        no_book = self.monitor.orderbooks.get(market["no_token"])

        if not yes_book or not no_book:
            return

        # Check for arbitrage
        opp = self.calculator.calculate(yes_book, no_book)
        if not opp:
            return

        # Determine what to buy based on balance
        if self.balance_mgr.can_buy_both(market_id):
            await self._execute_balanced_buy(market, opp)
        elif self.balance_mgr.should_buy_yes(market_id):
            await self._execute_single_buy(market, "yes", opp)
        elif self.balance_mgr.should_buy_no(market_id):
            await self._execute_single_buy(market, "no", opp)

    async def _execute_balanced_buy(self, market: dict, opp: ArbitrageOpportunity):
        print(f"Arbitrage found! Combined: {opp.combined}, Margin: {opp.profit_margin}")

        yes_result, no_result = await self.executor.execute_arbitrage(
            yes_token=market["yes_token"],
            no_token=market["no_token"],
            size=opp.max_size,
            yes_price=opp.yes_price,
            no_price=opp.no_price
        )

        # Update positions
        self.balance_mgr.update_position(
            market["id"], "yes",
            Decimal(str(yes_result.get("filled", 0))),
            Decimal(str(yes_result.get("cost", 0)))
        )
        self.balance_mgr.update_position(
            market["id"], "no",
            Decimal(str(no_result.get("filled", 0))),
            Decimal(str(no_result.get("cost", 0)))
        )

    async def _execute_single_buy(
        self,
        market: dict,
        side: str,
        opp: ArbitrageOpportunity
    ):
        token = market["yes_token"] if side == "yes" else market["no_token"]
        price = opp.yes_price if side == "yes" else opp.no_price

        result = await self.executor.execute_market_buy(
            token, opp.max_size, price + Decimal("0.02")
        )

        self.balance_mgr.update_position(
            market["id"], side,
            Decimal(str(result.get("filled", 0))),
            Decimal(str(result.get("cost", 0)))
        )


# Usage
if __name__ == "__main__":
    bot = ArbitrageBot(
        private_key="YOUR_PRIVATE_KEY",
        markets=[
            {
                "id": "btc-updown-15m-TIMESTAMP",
                "yes_token": "YES_TOKEN_ID",
                "no_token": "NO_TOKEN_ID"
            }
        ]
    )
    asyncio.run(bot.run())
```

---

## 3. Market Discovery

### Finding Active 15-min Markets

```python
import requests

def get_active_btc_markets():
    """Find currently active BTC 15-min markets"""
    response = requests.get(
        "https://clob.polymarket.com/markets",
        params={"active": True}
    )
    markets = response.json()

    btc_15min = []
    for market in markets:
        if "btc-updown-15m" in market.get("condition_id", "").lower():
            btc_15min.append(market)

    return btc_15min
```

---

## 4. Optimization Tips

### 4.1 Latency Optimization
- Use WebSocket instead of polling REST API
- Pre-sign orders using EIP-712
- Deploy on server close to Polymarket infrastructure

### 4.2 Position Sizing
- Start with small sizes to test
- Increase based on available liquidity
- Monitor slippage and adjust

### 4.3 Risk Management
- Set max position per market
- Track cumulative P&L
- Stop if too many failed executions

### 4.4 Competition Awareness
- Monitor other large traders (on-chain)
- Adjust timing if getting front-run
- Consider different market types if BTC too crowded

---

## 5. Estimated Costs & Returns

### Capital Requirements:
```
Minimum: $10,000 (for meaningful returns)
Optimal: $100,000+ (scale arbitrage)
```

### Expected Returns (based on gabagool22 data):
```
Gross margin: 2-3% per market
Fee drag: ~1.5-2%
Net margin: 0.5-1% per market

With $100k capital, 10 markets/day:
Daily profit: $500-1000
Monthly: $15k-30k
```

### Infrastructure Costs:
```
VPS (low-latency): $50-200/month
Polygon gas: ~$50-100/month
Data feeds: Included in API
```

---

## 6. Legal & Compliance Notes

- Polymarket operates on Polygon (decentralized)
- US users may face regulatory restrictions
- This is informational/educational only
- DYOR and consult legal counsel

---

## Sources

- Polymarket CLOB Docs: https://docs.polymarket.com/developers/CLOB/
- py-clob-client: https://github.com/Polymarket/py-clob-client
- WebSocket API: https://docs.polymarket.com/developers/CLOB/websocket/
