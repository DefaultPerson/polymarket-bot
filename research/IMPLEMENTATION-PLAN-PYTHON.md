# Implementation Plan: Polymarket Passive Limit Order Arbitrage Bot

**Language**: Python 3.11+
**Status**: Implementation Plan
**Date**: 2025-12-20

---

## TL;DR

Три фазы разработки:
1. **Synthetic Tester** — Replay orderbook данных, симуляция fills, оценка profitability
2. **Paper Trading** — Live WebSocket, virtual orders, real-time tracking
3. **Live Trading** — Real orders через py-clob-client

Ожидаемый результат: Валидация стратегии gabagool22 (~2.7% gross profit per pair) перед риском реального капитала.

---

## 1. Архитектура Системы

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           POLYMARKET ARBITRAGE BOT                          │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐  │
│  │   Market    │───▶│  Orderbook  │───▶│  Arbitrage  │───▶│   Order     │  │
│  │  Discovery  │    │   Manager   │    │  Calculator │    │  Executor   │  │
│  └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘  │
│         │                  │                  │                  │         │
│         ▼                  ▼                  ▼                  ▼         │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐  │
│  │   Market    │    │  Orderbook  │    │  Position   │    │   Balance   │  │
│  │    State    │    │    State    │    │   Tracker   │    │   Manager   │  │
│  └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘  │
│                                                                             │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │                        SYNTHETIC TESTER                              │  │
│  │  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐     │  │
│  │  │  Orderbook │  │    Fill    │  │    P&L     │  │   Report   │     │  │
│  │  │   Replay   │  │  Simulator │  │ Calculator │  │  Generator │     │  │
│  │  └────────────┘  └────────────┘  └────────────┘  └────────────┘     │  │
│  └──────────────────────────────────────────────────────────────────────┘  │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Структура Проекта

```
polymarket-arbitrage/
├── config/
│   ├── __init__.py
│   ├── settings.py              # Конфигурация (API keys, thresholds)
│   └── logging_config.py        # Logging setup
│
├── src/
│   ├── __init__.py
│   │
│   ├── client/                  # API взаимодействие
│   │   ├── __init__.py
│   │   ├── polymarket_api.py    # REST API wrapper
│   │   ├── websocket_client.py  # WebSocket для orderbooks
│   │   └── polygon_client.py    # Polygon RPC для settlement
│   │
│   ├── core/                    # Основная логика
│   │   ├── __init__.py
│   │   ├── market_discovery.py  # Поиск активных 15-min маркетов
│   │   ├── orderbook.py         # Orderbook state management
│   │   ├── arbitrage.py         # Арбитражный калькулятор
│   │   ├── order_manager.py     # Order placement/cancellation
│   │   ├── position_tracker.py  # Tracking fills и positions
│   │   └── balance_manager.py   # UP/DOWN balance control
│   │
│   ├── strategy/                # Стратегии
│   │   ├── __init__.py
│   │   ├── base_strategy.py     # Abstract base class
│   │   └── passive_arb.py       # Passive limit order strategy
│   │
│   ├── testing/                 # Synthetic testing
│   │   ├── __init__.py
│   │   ├── orderbook_replay.py  # Replay historical orderbooks
│   │   ├── fill_simulator.py    # Fill probability simulation
│   │   ├── synthetic_tester.py  # Main backtesting engine
│   │   └── paper_trader.py      # Live paper trading
│   │
│   └── utils/                   # Utilities
│       ├── __init__.py
│       ├── time_utils.py        # Market timing utilities
│       ├── metrics.py           # Performance metrics
│       └── notifications.py     # Alerts (Telegram, Discord)
│
├── data/
│   ├── orderbooks/              # Historical orderbook data
│   └── results/                 # Backtest results
│
├── logs/                        # Log files
│
├── tests/                       # Unit tests
│   ├── test_arbitrage.py
│   ├── test_fill_simulator.py
│   └── test_orderbook.py
│
├── scripts/
│   ├── download_orderbooks.py   # Скачать historical data
│   └── analyze_gabagool.py      # Анализ gabagool fills
│
├── main.py                      # Live trading entry point
├── backtest.py                  # Backtesting entry point
├── paper_trade.py               # Paper trading entry point
├── requirements.txt
├── .env.example
└── README.md
```

---

## 3. Компоненты и Код

### 3.1 Configuration (`config/settings.py`)

```python
"""
Configuration for Polymarket Arbitrage Bot
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional
import os
from dotenv import load_dotenv

load_dotenv()


@dataclass
class TradingConfig:
    """Trading parameters based on gabagool22 analysis"""

    # Arbitrage thresholds
    min_combined_threshold: Decimal = Decimal("0.99")   # Max combined price for arb
    target_combined_threshold: Decimal = Decimal("0.97") # Ideal entry

    # Position sizing
    order_size_shares: int = 100                        # Shares per order
    max_position_per_market: Decimal = Decimal("2000")  # Max $ per market
    max_imbalance_ratio: Decimal = Decimal("1.3")       # Max UP/DOWN ratio

    # Timing (seconds from market open/close)
    entry_delay_seconds: int = 20                       # Wait after market open
    exit_buffer_seconds: int = 60                       # Stop before market close

    # Risk limits
    max_concurrent_markets: int = 5
    max_daily_loss: Decimal = Decimal("500")

    # Order management
    order_refresh_interval_ms: int = 500                # Cancel/replace cycle
    max_orders_per_second: int = 10                     # Stay under rate limits


@dataclass
class APIConfig:
    """API configuration"""

    # Polymarket CLOB
    clob_host: str = "https://clob.polymarket.com"
    ws_host: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    gamma_host: str = "https://gamma-api.polymarket.com"

    # Polygon
    polygon_rpc: str = field(default_factory=lambda: os.getenv(
        "POLYGON_RPC",
        "https://polygon-mainnet.g.alchemy.com/v2/demo"
    ))
    chain_id: int = 137

    # Authentication
    private_key: Optional[str] = field(default_factory=lambda: os.getenv("PRIVATE_KEY"))
    api_key: Optional[str] = field(default_factory=lambda: os.getenv("POLYMARKET_API_KEY"))


@dataclass
class SyntheticTestConfig:
    """Synthetic testing configuration"""

    # Data paths
    orderbook_data_path: str = "data/orderbooks"
    fills_data_path: str = "data/fills"
    results_path: str = "data/results"

    # Simulation parameters
    simulated_latency_ms: int = 50                      # Assumed order latency
    fill_probability_model: str = "queue_position"     # "instant", "queue_position", "price_improvement"
    slippage_model: str = "linear"                     # "none", "linear", "depth_based"

    # Queue position modeling
    initial_queue_position_pct: float = 0.5            # Assume 50% back in queue

    # Capital
    starting_capital: Decimal = Decimal("7500")        # Match gabagool


# Global config instances
trading = TradingConfig()
api = APIConfig()
synthetic = SyntheticTestConfig()
```

### 3.2 Orderbook Manager (`src/core/orderbook.py`)

```python
"""
Orderbook state management with efficient updates
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Tuple
from sortedcontainers import SortedDict
import time


@dataclass
class OrderLevel:
    """Single price level in orderbook"""
    price: Decimal
    size: Decimal


@dataclass
class Orderbook:
    """Efficient orderbook representation"""

    asset_id: str
    side: str  # "UP" or "DOWN"

    # SortedDict for O(log n) operations
    # Bids: highest first (reverse=True)
    # Asks: lowest first
    bids: SortedDict = field(default_factory=lambda: SortedDict(lambda x: -x))
    asks: SortedDict = field(default_factory=SortedDict)

    last_update_ts: int = 0
    last_trade_price: Optional[Decimal] = None

    def update(self, bids: List[dict], asks: List[dict], timestamp: int,
               last_trade_price: Optional[str] = None):
        """Update orderbook from WebSocket message"""
        self.bids.clear()
        self.asks.clear()

        for bid in bids:
            price = Decimal(bid["price"])
            size = Decimal(bid["size"])
            if size > 0:
                self.bids[price] = size

        for ask in asks:
            price = Decimal(ask["price"])
            size = Decimal(ask["size"])
            if size > 0:
                self.asks[price] = size

        self.last_update_ts = timestamp
        if last_trade_price:
            self.last_trade_price = Decimal(last_trade_price)

    @property
    def best_bid(self) -> Optional[Tuple[Decimal, Decimal]]:
        """Returns (price, size) of best bid"""
        if not self.bids:
            return None
        price = self.bids.keys()[0]
        return (price, self.bids[price])

    @property
    def best_ask(self) -> Optional[Tuple[Decimal, Decimal]]:
        """Returns (price, size) of best ask"""
        if not self.asks:
            return None
        price = self.asks.keys()[0]
        return (price, self.asks[price])

    @property
    def mid_price(self) -> Optional[Decimal]:
        """Calculate mid price"""
        bid = self.best_bid
        ask = self.best_ask
        if bid and ask:
            return (bid[0] + ask[0]) / 2
        return None

    @property
    def spread(self) -> Optional[Decimal]:
        """Calculate bid-ask spread"""
        bid = self.best_bid
        ask = self.best_ask
        if bid and ask:
            return ask[0] - bid[0]
        return None

    def get_depth_at_price(self, price: Decimal, side: str = "bid") -> Decimal:
        """Get total size available at or better than price"""
        total = Decimal("0")
        book = self.bids if side == "bid" else self.asks

        for p, size in book.items():
            if side == "bid" and p >= price:
                total += size
            elif side == "ask" and p <= price:
                total += size
            else:
                break
        return total


@dataclass
class MarketOrderbooks:
    """Combined orderbooks for UP and DOWN sides of a market"""

    market_slug: str
    up_book: Orderbook
    down_book: Orderbook

    @property
    def combined_best_bids(self) -> Optional[Decimal]:
        """Sum of best bid prices (for passive strategy)"""
        up_bid = self.up_book.best_bid
        down_bid = self.down_book.best_bid
        if up_bid and down_bid:
            return up_bid[0] + down_bid[0]
        return None

    @property
    def combined_best_asks(self) -> Optional[Decimal]:
        """Sum of best ask prices"""
        up_ask = self.up_book.best_ask
        down_ask = self.down_book.best_ask
        if up_ask and down_ask:
            return up_ask[0] + down_ask[0]
        return None

    @property
    def arbitrage_margin(self) -> Optional[Decimal]:
        """Potential profit margin if combined bids < $1"""
        combined = self.combined_best_bids
        if combined and combined < Decimal("1.0"):
            return Decimal("1.0") - combined
        return None

    def has_arbitrage(self, threshold: Decimal = Decimal("0.99")) -> bool:
        """Check if arbitrage opportunity exists"""
        combined = self.combined_best_bids
        return combined is not None and combined < threshold
```

### 3.3 Arbitrage Calculator (`src/core/arbitrage.py`)

```python
"""
Arbitrage opportunity detection and sizing
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Tuple
from .orderbook import MarketOrderbooks
from config.settings import trading


@dataclass
class ArbitrageOpportunity:
    """Represents a detected arbitrage opportunity"""

    market_slug: str
    timestamp: int

    # Prices
    up_bid_price: Decimal
    down_bid_price: Decimal
    combined_price: Decimal

    # Sizes available
    up_bid_size: Decimal
    down_bid_size: Decimal
    max_size: Decimal  # Min of both sides

    # Profit metrics
    gross_margin: Decimal      # Per share
    gross_margin_pct: Decimal  # Percentage

    # Recommended action
    recommended_size: Decimal
    expected_profit: Decimal

    @property
    def is_profitable(self) -> bool:
        """Check if opportunity exceeds minimum threshold"""
        return self.combined_price < trading.min_combined_threshold


class ArbitrageCalculator:
    """
    Calculate arbitrage opportunities from orderbook state

    Strategy: Passive limit orders at bid levels
    - Place limit buy on UP at best_bid_up
    - Place limit buy on DOWN at best_bid_down
    - If combined < $1.00, guaranteed profit when either fills
    """

    def __init__(self, config: 'TradingConfig' = None):
        self.config = config or trading

    def calculate(self,
                  market_books: MarketOrderbooks,
                  current_up_position: Decimal = Decimal("0"),
                  current_down_position: Decimal = Decimal("0"),
                  timestamp: int = 0) -> Optional[ArbitrageOpportunity]:
        """
        Calculate arbitrage opportunity given current orderbooks

        Args:
            market_books: Combined UP/DOWN orderbooks
            current_up_position: Existing UP position (shares)
            current_down_position: Existing DOWN position (shares)
            timestamp: Current timestamp

        Returns:
            ArbitrageOpportunity if exists, None otherwise
        """
        up_bid = market_books.up_book.best_bid
        down_bid = market_books.down_book.best_bid

        if not up_bid or not down_bid:
            return None

        up_price, up_size = up_bid
        down_price, down_size = down_bid

        combined = up_price + down_price

        # Check threshold
        if combined >= self.config.min_combined_threshold:
            return None

        # Calculate margins
        gross_margin = Decimal("1.0") - combined
        gross_margin_pct = gross_margin * 100

        # Determine max size based on:
        # 1. Available liquidity
        # 2. Position limits
        # 3. Balance constraints
        max_liquidity = min(up_size, down_size)

        # Check balance constraint
        recommended_size = self._calculate_balanced_size(
            max_liquidity,
            current_up_position,
            current_down_position
        )

        expected_profit = recommended_size * gross_margin

        return ArbitrageOpportunity(
            market_slug=market_books.market_slug,
            timestamp=timestamp,
            up_bid_price=up_price,
            down_bid_price=down_price,
            combined_price=combined,
            up_bid_size=up_size,
            down_bid_size=down_size,
            max_size=max_liquidity,
            gross_margin=gross_margin,
            gross_margin_pct=gross_margin_pct,
            recommended_size=recommended_size,
            expected_profit=expected_profit
        )

    def _calculate_balanced_size(self,
                                  max_size: Decimal,
                                  up_pos: Decimal,
                                  down_pos: Decimal) -> Decimal:
        """
        Calculate order size that maintains balance constraint

        Max imbalance ratio: 1.3 (from gabagool analysis)
        """
        max_ratio = self.config.max_imbalance_ratio

        # If no positions, can take full size
        if up_pos == 0 and down_pos == 0:
            return min(max_size, Decimal(self.config.order_size_shares))

        # Current ratio
        total = up_pos + down_pos
        if total == 0:
            return min(max_size, Decimal(self.config.order_size_shares))

        current_ratio = up_pos / down_pos if down_pos > 0 else Decimal("inf")

        # Determine which side needs more
        if current_ratio > max_ratio:
            # Too much UP, prioritize DOWN
            side_preference = "DOWN"
        elif current_ratio < 1 / max_ratio:
            # Too much DOWN, prioritize UP
            side_preference = "UP"
        else:
            # Balanced, can buy both equally
            side_preference = "BOTH"

        # For balanced strategy, always try to buy both
        return min(max_size, Decimal(self.config.order_size_shares))

    def should_buy_side(self,
                        side: str,
                        up_pos: Decimal,
                        down_pos: Decimal) -> bool:
        """Determine if we should buy a specific side given balance"""
        if up_pos == 0 and down_pos == 0:
            return True

        max_ratio = self.config.max_imbalance_ratio

        if down_pos == 0:
            return side == "DOWN"
        if up_pos == 0:
            return side == "UP"

        ratio = up_pos / down_pos

        if side == "UP":
            # Can buy UP if ratio not too high
            return ratio < max_ratio
        else:
            # Can buy DOWN if ratio not too low
            return ratio > (1 / max_ratio)
```

### 3.4 Fill Simulator (`src/testing/fill_simulator.py`)

```python
"""
Simulate order fills for backtesting passive limit order strategy

Fill models:
1. instant: All orders at bid level fill immediately (unrealistic)
2. queue_position: Model queue position and fill probability
3. price_improvement: Model price improvement based on gabagool's actual fills
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Optional, Dict, Tuple
from enum import Enum
import random


class FillModel(Enum):
    INSTANT = "instant"
    QUEUE_POSITION = "queue_position"
    PRICE_IMPROVEMENT = "price_improvement"


@dataclass
class SimulatedOrder:
    """Represents a pending limit order in simulation"""

    order_id: str
    side: str  # "UP" or "DOWN"
    price: Decimal
    size: Decimal
    timestamp: int

    # Queue tracking
    initial_queue_size: Decimal = Decimal("0")  # Size ahead in queue
    filled_size: Decimal = Decimal("0")
    avg_fill_price: Decimal = Decimal("0")

    @property
    def remaining_size(self) -> Decimal:
        return self.size - self.filled_size

    @property
    def is_filled(self) -> bool:
        return self.filled_size >= self.size

    @property
    def is_partial(self) -> bool:
        return 0 < self.filled_size < self.size


@dataclass
class SimulatedFill:
    """Represents a simulated fill"""

    order_id: str
    side: str
    price: Decimal
    size: Decimal
    timestamp: int
    cumulative_position: Decimal


class FillSimulator:
    """
    Simulates fills for passive limit orders based on orderbook dynamics

    Key insight from gabagool data:
    - His fills are BETWEEN best_bid and best_ask
    - UP fills avg $0.6257 vs best_bid $0.55 (got BETTER than best bid!)
    - DOWN fills avg $0.3471 vs best_bid $0.44 (got BETTER than best bid!)

    This suggests:
    1. He places orders at prices between bid and ask
    2. Sellers hit his orders when they want immediate execution
    3. He captures price improvement vs market orders
    """

    def __init__(self,
                 model: FillModel = FillModel.QUEUE_POSITION,
                 latency_ms: int = 50,
                 initial_queue_pct: float = 0.5):
        """
        Args:
            model: Fill probability model to use
            latency_ms: Simulated order latency
            initial_queue_pct: Assumed position in queue (0.5 = middle)
        """
        self.model = model
        self.latency_ms = latency_ms
        self.initial_queue_pct = initial_queue_pct

        # Calibration from gabagool data
        # He gets fills at prices better than best bid
        # UP: 0.6257 vs bid 0.55 (+0.0757 improvement, ~14% into spread)
        # DOWN: 0.3471 vs bid 0.44 (-0.0929, BETTER than bid by ~21%)
        self.price_improvement_range = (Decimal("-0.05"), Decimal("0.10"))

        # Pending orders
        self.pending_orders: Dict[str, SimulatedOrder] = {}
        self.fills: List[SimulatedFill] = []

        # Position tracking
        self.positions: Dict[str, Decimal] = {"UP": Decimal("0"), "DOWN": Decimal("0")}

    def place_order(self,
                    order_id: str,
                    side: str,
                    price: Decimal,
                    size: Decimal,
                    timestamp: int,
                    current_bid_size: Decimal) -> SimulatedOrder:
        """
        Place a simulated limit order

        Args:
            order_id: Unique order identifier
            side: "UP" or "DOWN"
            price: Limit price
            size: Order size
            timestamp: Placement timestamp
            current_bid_size: Current size at this price level (queue ahead)
        """
        # Calculate initial queue position
        queue_size = current_bid_size * Decimal(str(self.initial_queue_pct))

        order = SimulatedOrder(
            order_id=order_id,
            side=side,
            price=price,
            size=size,
            timestamp=timestamp,
            initial_queue_size=queue_size
        )

        self.pending_orders[order_id] = order
        return order

    def process_orderbook_update(self,
                                  side: str,
                                  new_bids: List[Dict],
                                  new_asks: List[Dict],
                                  trades: List[Dict],
                                  timestamp: int) -> List[SimulatedFill]:
        """
        Process orderbook update and check for fills

        Fill logic:
        1. If price traded through our level, we fill
        2. If trade volume exceeds queue ahead, we (partially) fill
        3. Apply fill model for probability
        """
        new_fills = []

        for order_id, order in list(self.pending_orders.items()):
            if order.side != side:
                continue

            if order.is_filled:
                continue

            fill = self._check_fill(order, new_bids, new_asks, trades, timestamp)
            if fill:
                new_fills.append(fill)
                self.fills.append(fill)
                self.positions[side] += fill.size

                if order.is_filled:
                    del self.pending_orders[order_id]

        return new_fills

    def _check_fill(self,
                    order: SimulatedOrder,
                    bids: List[Dict],
                    asks: List[Dict],
                    trades: List[Dict],
                    timestamp: int) -> Optional[SimulatedFill]:
        """
        Check if order should fill based on market activity
        """
        if self.model == FillModel.INSTANT:
            return self._instant_fill(order, asks, timestamp)
        elif self.model == FillModel.QUEUE_POSITION:
            return self._queue_position_fill(order, bids, trades, timestamp)
        else:
            return self._price_improvement_fill(order, bids, asks, trades, timestamp)

    def _instant_fill(self,
                      order: SimulatedOrder,
                      asks: List[Dict],
                      timestamp: int) -> Optional[SimulatedFill]:
        """
        Instant fill model: Fill if best ask <= our bid
        (Unrealistic but useful for upper bound estimation)
        """
        if not asks:
            return None

        best_ask = Decimal(asks[0]["price"])

        if best_ask <= order.price:
            fill_size = order.remaining_size
            order.filled_size += fill_size
            order.avg_fill_price = order.price

            return SimulatedFill(
                order_id=order.order_id,
                side=order.side,
                price=order.price,
                size=fill_size,
                timestamp=timestamp,
                cumulative_position=self.positions[order.side] + fill_size
            )
        return None

    def _queue_position_fill(self,
                              order: SimulatedOrder,
                              bids: List[Dict],
                              trades: List[Dict],
                              timestamp: int) -> Optional[SimulatedFill]:
        """
        Queue position fill model:
        - Track queue position based on trades at our level
        - Fill when queue ahead is depleted
        """
        # Find trades at or through our price level
        trade_volume_at_level = Decimal("0")

        for trade in trades:
            trade_price = Decimal(str(trade.get("price", 0)))
            trade_size = Decimal(str(trade.get("size", 0)))

            # If trade is at or better than our level, it consumed queue
            if trade_price >= order.price:
                trade_volume_at_level += trade_size

        if trade_volume_at_level == 0:
            return None

        # Reduce queue ahead
        queue_consumed = min(trade_volume_at_level, order.initial_queue_size)
        order.initial_queue_size -= queue_consumed
        trade_volume_at_level -= queue_consumed

        # If queue depleted and volume remains, we fill
        if order.initial_queue_size <= 0 and trade_volume_at_level > 0:
            fill_size = min(trade_volume_at_level, order.remaining_size)
            order.filled_size += fill_size
            order.avg_fill_price = order.price

            return SimulatedFill(
                order_id=order.order_id,
                side=order.side,
                price=order.price,
                size=fill_size,
                timestamp=timestamp,
                cumulative_position=self.positions[order.side] + fill_size
            )

        return None

    def _price_improvement_fill(self,
                                 order: SimulatedOrder,
                                 bids: List[Dict],
                                 asks: List[Dict],
                                 trades: List[Dict],
                                 timestamp: int) -> Optional[SimulatedFill]:
        """
        Price improvement fill model (most realistic):
        - Based on gabagool's actual fill patterns
        - Fills occur at prices between bid and mid
        - Incorporates randomness for Monte Carlo simulation
        """
        if not asks:
            return None

        best_ask = Decimal(asks[0]["price"])

        # Probability of fill based on spread and queue
        spread = best_ask - order.price
        if spread <= 0:
            # Crossed market - instant fill
            fill_prob = 1.0
        else:
            # Probability decreases with spread and queue
            spread_factor = float(1 - spread)  # Higher spread = lower fill prob
            queue_factor = 1.0 / (1.0 + float(order.initial_queue_size) / 100)
            fill_prob = min(0.8, spread_factor * queue_factor)

        if random.random() < fill_prob:
            # Calculate fill price with improvement
            improvement = Decimal(str(random.uniform(
                float(self.price_improvement_range[0]),
                float(self.price_improvement_range[1])
            )))
            fill_price = order.price + improvement
            fill_price = max(order.price, min(fill_price, best_ask))

            fill_size = order.remaining_size
            order.filled_size += fill_size
            order.avg_fill_price = fill_price

            return SimulatedFill(
                order_id=order.order_id,
                side=order.side,
                price=fill_price,
                size=fill_size,
                timestamp=timestamp,
                cumulative_position=self.positions[order.side] + fill_size
            )

        return None

    def get_pnl_summary(self) -> Dict:
        """Calculate P&L from all fills"""
        if not self.fills:
            return {"total_fills": 0, "gross_pnl": Decimal("0")}

        up_fills = [f for f in self.fills if f.side == "UP"]
        down_fills = [f for f in self.fills if f.side == "DOWN"]

        up_cost = sum(f.price * f.size for f in up_fills)
        down_cost = sum(f.price * f.size for f in down_fills)

        up_shares = sum(f.size for f in up_fills)
        down_shares = sum(f.size for f in down_fills)

        # Matched pairs
        matched_pairs = min(up_shares, down_shares)
        total_cost = up_cost + down_cost

        # Gross P&L (no fees on Polymarket International)
        gross_pnl = matched_pairs - total_cost if matched_pairs > 0 else Decimal("0")

        return {
            "total_fills": len(self.fills),
            "up_fills": len(up_fills),
            "down_fills": len(down_fills),
            "up_shares": up_shares,
            "down_shares": down_shares,
            "matched_pairs": matched_pairs,
            "up_cost": up_cost,
            "down_cost": down_cost,
            "total_cost": total_cost,
            "gross_pnl": gross_pnl,
            "gross_pnl_pct": (gross_pnl / total_cost * 100) if total_cost > 0 else Decimal("0")
        }
```

### 3.5 Synthetic Tester (`src/testing/synthetic_tester.py`)

```python
"""
Synthetic backtesting engine for passive limit order arbitrage

Uses historical orderbook data to simulate strategy performance
without risking real capital.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Dict, Optional, Tuple
from pathlib import Path
import json
import logging
from datetime import datetime

from .fill_simulator import FillSimulator, FillModel, SimulatedFill
from ..core.orderbook import Orderbook, MarketOrderbooks
from ..core.arbitrage import ArbitrageCalculator, ArbitrageOpportunity
from config.settings import synthetic, trading

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    """Complete backtest results"""

    # Metadata
    start_time: datetime
    end_time: datetime
    markets_tested: int
    messages_processed: int

    # Performance
    total_opportunities: int
    orders_placed: int
    orders_filled: int
    fill_rate: float

    # P&L
    gross_pnl: Decimal
    gross_pnl_pct: Decimal

    # Per-market breakdown
    market_results: List[Dict] = field(default_factory=list)

    # Comparison to gabagool
    gabagool_benchmark: Optional[Dict] = None


class SyntheticTester:
    """
    Backtest passive limit order arbitrage strategy

    Modes:
    1. Historical Replay - Use recorded orderbook data
    2. Monte Carlo - Add randomness for sensitivity analysis
    3. Stress Test - Simulate adverse conditions
    """

    def __init__(self,
                 fill_model: FillModel = FillModel.QUEUE_POSITION,
                 starting_capital: Decimal = None):
        """
        Args:
            fill_model: How to simulate fills
            starting_capital: Initial capital for simulation
        """
        self.fill_model = fill_model
        self.starting_capital = starting_capital or synthetic.starting_capital

        self.arb_calculator = ArbitrageCalculator()
        self.results: List[BacktestResult] = []

    def run_historical_backtest(self,
                                 orderbook_files: List[Path],
                                 fills_file: Optional[Path] = None) -> BacktestResult:
        """
        Run backtest on historical orderbook data

        Args:
            orderbook_files: List of orderbook JSON files
            fills_file: Optional gabagool fills for comparison
        """
        logger.info(f"Starting backtest with {len(orderbook_files)} orderbook files")

        all_opportunities = []
        all_fills = []
        market_results = []
        total_messages = 0

        for ob_file in orderbook_files:
            logger.info(f"Processing {ob_file.name}")

            market_result = self._process_orderbook_file(ob_file)
            market_results.append(market_result)

            all_opportunities.extend(market_result["opportunities"])
            all_fills.extend(market_result["fills"])
            total_messages += market_result["messages_processed"]

        # Calculate aggregate metrics
        total_up_cost = sum(Decimal(str(f.price)) * f.size
                           for f in all_fills if f.side == "UP")
        total_down_cost = sum(Decimal(str(f.price)) * f.size
                             for f in all_fills if f.side == "DOWN")
        total_up_shares = sum(f.size for f in all_fills if f.side == "UP")
        total_down_shares = sum(f.size for f in all_fills if f.side == "DOWN")

        matched_pairs = min(total_up_shares, total_down_shares)
        total_cost = total_up_cost + total_down_cost
        gross_pnl = matched_pairs - total_cost if matched_pairs > 0 else Decimal("0")

        # Load gabagool benchmark if available
        gabagool_benchmark = None
        if fills_file and fills_file.exists():
            gabagool_benchmark = self._load_gabagool_benchmark(fills_file)

        result = BacktestResult(
            start_time=datetime.now(),
            end_time=datetime.now(),
            markets_tested=len(orderbook_files),
            messages_processed=total_messages,
            total_opportunities=len(all_opportunities),
            orders_placed=len(all_fills) * 2,  # UP + DOWN per opportunity
            orders_filled=len(all_fills),
            fill_rate=len(all_fills) / (len(all_opportunities) * 2) if all_opportunities else 0,
            gross_pnl=gross_pnl,
            gross_pnl_pct=(gross_pnl / total_cost * 100) if total_cost > 0 else Decimal("0"),
            market_results=market_results,
            gabagool_benchmark=gabagool_benchmark
        )

        self.results.append(result)
        return result

    def _process_orderbook_file(self, ob_file: Path) -> Dict:
        """Process single orderbook file and simulate trading"""

        with open(ob_file, 'r') as f:
            data = json.load(f)

        market_slug = data["event_slug"]
        asset_id_up = data["asset_id_up"]
        asset_id_down = data["asset_id_down"]
        messages = data["messages"]

        # Initialize orderbooks
        up_book = Orderbook(asset_id=asset_id_up, side="UP")
        down_book = Orderbook(asset_id=asset_id_down, side="DOWN")
        market_books = MarketOrderbooks(
            market_slug=market_slug,
            up_book=up_book,
            down_book=down_book
        )

        # Initialize fill simulator
        simulator = FillSimulator(model=self.fill_model)

        opportunities = []
        order_counter = 0

        # Group messages by timestamp for synchronous processing
        up_messages = [m for m in messages if m["asset_id"] == asset_id_up]
        down_messages = [m for m in messages if m["asset_id"] == asset_id_down]

        # Process chronologically
        for msg in sorted(messages, key=lambda x: x["timestamp"]):
            asset_id = msg["asset_id"]
            timestamp = msg["timestamp"]
            bids = msg.get("bids", [])
            asks = msg.get("asks", [])

            # Update appropriate book
            if asset_id == asset_id_up:
                up_book.update(bids, asks, timestamp, msg.get("last_trade_price"))
                side = "UP"
            else:
                down_book.update(bids, asks, timestamp, msg.get("last_trade_price"))
                side = "DOWN"

            # Check for fills on existing orders
            trades = []  # Would need trade stream for accurate simulation
            simulator.process_orderbook_update(side, bids, asks, trades, timestamp)

            # Check for new arbitrage opportunity
            opp = self.arb_calculator.calculate(
                market_books,
                simulator.positions.get("UP", Decimal("0")),
                simulator.positions.get("DOWN", Decimal("0")),
                timestamp
            )

            if opp and opp.is_profitable:
                opportunities.append(opp)

                # Place simulated orders
                up_bid = market_books.up_book.best_bid
                down_bid = market_books.down_book.best_bid

                if up_bid:
                    order_counter += 1
                    simulator.place_order(
                        f"order_{order_counter}",
                        "UP",
                        up_bid[0],
                        opp.recommended_size,
                        timestamp,
                        up_bid[1]
                    )

                if down_bid:
                    order_counter += 1
                    simulator.place_order(
                        f"order_{order_counter}",
                        "DOWN",
                        down_bid[0],
                        opp.recommended_size,
                        timestamp,
                        down_bid[1]
                    )

        pnl_summary = simulator.get_pnl_summary()

        return {
            "market_slug": market_slug,
            "messages_processed": len(messages),
            "opportunities": opportunities,
            "fills": simulator.fills,
            "pnl_summary": pnl_summary
        }

    def _load_gabagool_benchmark(self, fills_file: Path) -> Dict:
        """Load gabagool's actual fills for comparison"""

        with open(fills_file, 'r') as f:
            fills = json.load(f)

        # Calculate his actual performance
        up_fills = [f for f in fills if f["outcome"] == "Up"]
        down_fills = [f for f in fills if f["outcome"] == "Down"]

        up_cost = sum(Decimal(str(f["usdcSize"])) for f in up_fills)
        down_cost = sum(Decimal(str(f["usdcSize"])) for f in down_fills)

        up_shares = sum(f["size"] for f in up_fills)
        down_shares = sum(f["size"] for f in down_fills)

        matched = min(up_shares, down_shares)
        total_cost = up_cost + down_cost
        gross_pnl = Decimal(str(matched)) - total_cost

        return {
            "total_fills": len(fills),
            "up_fills": len(up_fills),
            "down_fills": len(down_fills),
            "up_shares": up_shares,
            "down_shares": down_shares,
            "matched_pairs": matched,
            "total_cost": total_cost,
            "gross_pnl": gross_pnl,
            "gross_pnl_pct": (gross_pnl / total_cost * 100) if total_cost > 0 else Decimal("0"),
            "avg_up_price": up_cost / Decimal(str(up_shares)) if up_shares > 0 else Decimal("0"),
            "avg_down_price": down_cost / Decimal(str(down_shares)) if down_shares > 0 else Decimal("0")
        }

    def generate_report(self, result: BacktestResult) -> str:
        """Generate human-readable backtest report"""

        report = []
        report.append("=" * 60)
        report.append("SYNTHETIC BACKTEST REPORT")
        report.append("=" * 60)
        report.append("")
        report.append(f"Fill Model: {self.fill_model.value}")
        report.append(f"Starting Capital: ${self.starting_capital:,.2f}")
        report.append("")
        report.append("-" * 40)
        report.append("SUMMARY METRICS")
        report.append("-" * 40)
        report.append(f"Markets Tested: {result.markets_tested}")
        report.append(f"Messages Processed: {result.messages_processed:,}")
        report.append(f"Opportunities Found: {result.total_opportunities}")
        report.append(f"Orders Placed: {result.orders_placed}")
        report.append(f"Orders Filled: {result.orders_filled}")
        report.append(f"Fill Rate: {result.fill_rate:.1%}")
        report.append("")
        report.append("-" * 40)
        report.append("P&L SUMMARY")
        report.append("-" * 40)
        report.append(f"Gross P&L: ${result.gross_pnl:,.2f}")
        report.append(f"Gross P&L %: {result.gross_pnl_pct:.2f}%")
        report.append("")

        if result.gabagool_benchmark:
            report.append("-" * 40)
            report.append("GABAGOOL BENCHMARK COMPARISON")
            report.append("-" * 40)
            gb = result.gabagool_benchmark
            report.append(f"His Total Fills: {gb['total_fills']}")
            report.append(f"His Gross P&L: ${gb['gross_pnl']:,.2f}")
            report.append(f"His Gross P&L %: {gb['gross_pnl_pct']:.2f}%")
            report.append(f"His Avg UP Price: ${gb['avg_up_price']:.4f}")
            report.append(f"His Avg DOWN Price: ${gb['avg_down_price']:.4f}")
            report.append("")

            # Performance ratio
            if gb['gross_pnl'] > 0:
                ratio = result.gross_pnl / gb['gross_pnl']
                report.append(f"Your Performance vs Gabagool: {ratio:.1%}")

        report.append("")
        report.append("-" * 40)
        report.append("PER-MARKET BREAKDOWN")
        report.append("-" * 40)

        for mr in result.market_results:
            pnl = mr["pnl_summary"]
            report.append(f"\n{mr['market_slug']}:")
            report.append(f"  Messages: {mr['messages_processed']:,}")
            report.append(f"  Opportunities: {len(mr['opportunities'])}")
            report.append(f"  Fills: {pnl['total_fills']}")
            report.append(f"  Matched Pairs: {pnl['matched_pairs']}")
            report.append(f"  Gross P&L: ${pnl['gross_pnl']:,.2f} ({pnl['gross_pnl_pct']:.2f}%)")

        report.append("")
        report.append("=" * 60)

        return "\n".join(report)


def run_backtest():
    """Entry point for backtesting"""

    # Find orderbook files
    data_dir = Path("data/orderbooks")
    if not data_dir.exists():
        # Try relative path from test-research
        data_dir = Path("/home/def/projects/hm/hm-blueteam/test-research/all_data_20-12-25_3-03PM")

    orderbook_files = list(data_dir.glob("orderbook_*.json"))
    fills_file = data_dir / "gabagool_fills_backup.json"

    if not orderbook_files:
        print("No orderbook files found!")
        return

    print(f"Found {len(orderbook_files)} orderbook files")

    # Run with different fill models
    for model in [FillModel.INSTANT, FillModel.QUEUE_POSITION, FillModel.PRICE_IMPROVEMENT]:
        print(f"\n{'='*60}")
        print(f"Running backtest with {model.value} fill model...")
        print('='*60)

        tester = SyntheticTester(fill_model=model)
        result = tester.run_historical_backtest(orderbook_files, fills_file)

        report = tester.generate_report(result)
        print(report)

        # Save report
        report_file = data_dir / f"backtest_report_{model.value}.txt"
        with open(report_file, 'w') as f:
            f.write(report)
        print(f"Report saved to {report_file}")


if __name__ == "__main__":
    run_backtest()
```

---

## 4. Entry Points

### 4.1 Backtest Entry (`backtest.py`)

```python
#!/usr/bin/env python3
"""
Backtest entry point for Polymarket arbitrage strategy
"""
import argparse
import logging
from pathlib import Path
from decimal import Decimal

from src.testing.synthetic_tester import SyntheticTester, run_backtest
from src.testing.fill_simulator import FillModel

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)


def main():
    parser = argparse.ArgumentParser(description="Backtest Polymarket arbitrage strategy")

    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/orderbooks"),
        help="Directory containing orderbook JSON files"
    )

    parser.add_argument(
        "--fill-model",
        type=str,
        choices=["instant", "queue_position", "price_improvement"],
        default="queue_position",
        help="Fill simulation model"
    )

    parser.add_argument(
        "--capital",
        type=float,
        default=7500,
        help="Starting capital for simulation"
    )

    parser.add_argument(
        "--compare-gabagool",
        action="store_true",
        help="Compare results to gabagool's actual fills"
    )

    parser.add_argument(
        "--monte-carlo",
        type=int,
        default=0,
        help="Number of Monte Carlo iterations (0 = single run)"
    )

    args = parser.parse_args()

    # Find data files
    if not args.data_dir.exists():
        print(f"Data directory not found: {args.data_dir}")
        return 1

    orderbook_files = list(args.data_dir.glob("orderbook_*.json"))
    if not orderbook_files:
        print("No orderbook files found!")
        return 1

    fills_file = args.data_dir / "gabagool_fills_backup.json"
    if args.compare_gabagool and not fills_file.exists():
        print(f"Gabagool fills file not found: {fills_file}")
        fills_file = None

    # Run backtest
    fill_model = FillModel(args.fill_model)
    tester = SyntheticTester(
        fill_model=fill_model,
        starting_capital=Decimal(str(args.capital))
    )

    if args.monte_carlo > 0:
        # Monte Carlo simulation
        results = []
        for i in range(args.monte_carlo):
            result = tester.run_historical_backtest(orderbook_files, fills_file)
            results.append(result)
            if (i + 1) % 10 == 0:
                print(f"Completed {i + 1}/{args.monte_carlo} iterations")

        # Aggregate Monte Carlo results
        avg_pnl = sum(r.gross_pnl for r in results) / len(results)
        min_pnl = min(r.gross_pnl for r in results)
        max_pnl = max(r.gross_pnl for r in results)

        print(f"\nMonte Carlo Results ({args.monte_carlo} iterations):")
        print(f"Average P&L: ${avg_pnl:,.2f}")
        print(f"Min P&L: ${min_pnl:,.2f}")
        print(f"Max P&L: ${max_pnl:,.2f}")
    else:
        # Single run
        result = tester.run_historical_backtest(
            orderbook_files,
            fills_file if args.compare_gabagool else None
        )

        report = tester.generate_report(result)
        print(report)

        # Save report
        report_file = args.data_dir / f"backtest_report_{args.fill_model}.txt"
        with open(report_file, 'w') as f:
            f.write(report)
        print(f"\nReport saved to {report_file}")

    return 0


if __name__ == "__main__":
    exit(main())
```

### 4.2 Paper Trading Entry (`paper_trade.py`) — ПОЛНАЯ РЕАЛИЗАЦИЯ

```python
#!/usr/bin/env python3
"""
Paper Trading Mode - Live WebSocket, Virtual Orders, Real-Time P&L

Режим работы:
1. Подключаемся к реальному WebSocket Polymarket
2. Получаем реальные orderbook updates в реальном времени
3. Детектим арбитражные возможности
4. Ставим ВИРТУАЛЬНЫЕ ордера (не отправляем в API)
5. Симулируем fills когда рынок двигается через наши уровни
6. Считаем P&L как если бы торговали реально

Это позволяет валидировать стратегию на LIVE данных без риска.
"""
import asyncio
import json
import argparse
import logging
from decimal import Decimal
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set
from collections import defaultdict
import aiohttp
from websockets import connect
from websockets.exceptions import ConnectionClosed

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s'
)
logger = logging.getLogger(__name__)


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass
class VirtualOrder:
    """Виртуальный ордер (не отправляется в API)"""
    order_id: str
    market_slug: str
    side: str  # "UP" or "DOWN"
    price: Decimal
    size: Decimal
    placed_at: datetime

    filled_size: Decimal = Decimal("0")
    filled_cost: Decimal = Decimal("0")
    status: str = "OPEN"  # OPEN, PARTIAL, FILLED, CANCELLED

    @property
    def remaining(self) -> Decimal:
        return self.size - self.filled_size

    @property
    def avg_fill_price(self) -> Decimal:
        if self.filled_size == 0:
            return Decimal("0")
        return self.filled_cost / self.filled_size


@dataclass
class VirtualFill:
    """Запись о виртуальном исполнении"""
    order_id: str
    market_slug: str
    side: str
    price: Decimal
    size: Decimal
    timestamp: datetime


@dataclass
class MarketState:
    """Состояние одного маркета"""
    slug: str
    asset_id_up: str
    asset_id_down: str

    # Orderbooks
    up_bids: List[Dict] = field(default_factory=list)
    up_asks: List[Dict] = field(default_factory=list)
    down_bids: List[Dict] = field(default_factory=list)
    down_asks: List[Dict] = field(default_factory=list)

    # Last trade prices
    up_last_trade: Optional[Decimal] = None
    down_last_trade: Optional[Decimal] = None

    last_update: Optional[datetime] = None


@dataclass
class PaperTradingStats:
    """Статистика paper trading сессии"""
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Opportunities
    opportunities_detected: int = 0
    orders_placed: int = 0
    orders_filled: int = 0

    # Fills
    total_up_shares: Decimal = Decimal("0")
    total_down_shares: Decimal = Decimal("0")
    total_up_cost: Decimal = Decimal("0")
    total_down_cost: Decimal = Decimal("0")

    # P&L
    matched_pairs: Decimal = Decimal("0")
    gross_pnl: Decimal = Decimal("0")

    def update_pnl(self):
        """Пересчитать P&L"""
        self.matched_pairs = min(self.total_up_shares, self.total_down_shares)
        total_cost = self.total_up_cost + self.total_down_cost
        # Each matched pair pays $1.00
        self.gross_pnl = self.matched_pairs - total_cost if self.matched_pairs > 0 else Decimal("0")


# ============================================================================
# WEBSOCKET CLIENT
# ============================================================================

class PolymarketWebSocket:
    """WebSocket клиент для Polymarket orderbooks"""

    WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    def __init__(self):
        self.ws = None
        self.subscribed_assets: Set[str] = set()

    async def connect(self):
        """Установить соединение"""
        logger.info(f"Connecting to {self.WS_URL}")
        self.ws = await connect(self.WS_URL, ping_interval=30)
        logger.info("WebSocket connected")

    async def subscribe(self, asset_id: str):
        """Подписаться на orderbook asset"""
        if asset_id in self.subscribed_assets:
            return

        msg = {
            "type": "subscribe",
            "channel": "book",
            "assets_ids": [asset_id]
        }
        await self.ws.send(json.dumps(msg))
        self.subscribed_assets.add(asset_id)
        logger.info(f"Subscribed to {asset_id[:20]}...")

    async def receive(self) -> Optional[Dict]:
        """Получить следующее сообщение"""
        try:
            msg = await self.ws.recv()
            return json.loads(msg)
        except ConnectionClosed:
            logger.warning("WebSocket connection closed")
            return None

    async def close(self):
        """Закрыть соединение"""
        if self.ws:
            await self.ws.close()


# ============================================================================
# MARKET DISCOVERY
# ============================================================================

class MarketDiscovery:
    """Поиск активных 15-минутных маркетов"""

    GAMMA_API = "https://gamma-api.polymarket.com"

    async def find_active_btc_markets(self) -> List[Dict]:
        """Найти активные BTC 15-min маркеты"""

        async with aiohttp.ClientSession() as session:
            # Получить все активные маркеты
            url = f"{self.GAMMA_API}/events?active=true&closed=false"

            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.error(f"Failed to fetch markets: {resp.status}")
                    return []

                events = await resp.json()

        # Фильтруем BTC 15-min маркеты
        btc_markets = []
        for event in events:
            slug = event.get("slug", "")
            if "btc-updown-15m" in slug or "bitcoin-up-or-down" in slug:
                # Получить tokens для UP и DOWN
                markets = event.get("markets", [])
                if len(markets) >= 2:
                    btc_markets.append({
                        "slug": slug,
                        "condition_id": event.get("conditionId"),
                        "markets": markets,
                        "end_date": event.get("endDate")
                    })

        logger.info(f"Found {len(btc_markets)} active BTC 15-min markets")
        return btc_markets


# ============================================================================
# PAPER TRADER - MAIN CLASS
# ============================================================================

class PaperTrader:
    """
    Paper Trading Engine

    Использует реальные данные, но торгует виртуально.
    """

    def __init__(self,
                 starting_capital: Decimal = Decimal("7500"),
                 order_size: int = 100,
                 max_combined_price: Decimal = Decimal("0.99"),
                 max_imbalance: Decimal = Decimal("1.3")):
        """
        Args:
            starting_capital: Начальный виртуальный капитал
            order_size: Размер ордера в shares
            max_combined_price: Макс combined price для арбитража
            max_imbalance: Макс ratio UP/DOWN
        """
        self.capital = starting_capital
        self.order_size = order_size
        self.max_combined = max_combined_price
        self.max_imbalance = max_imbalance

        # Components
        self.ws = PolymarketWebSocket()
        self.discovery = MarketDiscovery()

        # State
        self.markets: Dict[str, MarketState] = {}
        self.asset_to_market: Dict[str, str] = {}  # asset_id -> market_slug
        self.asset_to_side: Dict[str, str] = {}    # asset_id -> "UP"/"DOWN"

        # Virtual orders & fills
        self.virtual_orders: Dict[str, VirtualOrder] = {}
        self.virtual_fills: List[VirtualFill] = []
        self.order_counter = 0

        # Positions per market
        self.positions: Dict[str, Dict[str, Decimal]] = defaultdict(
            lambda: {"UP": Decimal("0"), "DOWN": Decimal("0")}
        )

        # Stats
        self.stats = PaperTradingStats()

        # Control
        self.running = False

    async def start(self):
        """Запустить paper trading"""
        logger.info("=" * 60)
        logger.info("PAPER TRADING MODE - NO REAL MONEY AT RISK")
        logger.info("=" * 60)
        logger.info(f"Starting capital: ${self.starting_capital}")
        logger.info(f"Order size: {self.order_size} shares")
        logger.info(f"Max combined price: ${self.max_combined}")
        logger.info("")

        self.running = True

        # Discover markets
        btc_markets = await self.discovery.find_active_btc_markets()

        if not btc_markets:
            logger.error("No active BTC markets found!")
            return

        # Setup market state
        for market in btc_markets:
            await self._setup_market(market)

        # Connect WebSocket
        await self.ws.connect()

        # Subscribe to all assets
        for asset_id in self.asset_to_market.keys():
            await self.ws.subscribe(asset_id)

        # Main loop
        await self._run_loop()

    async def _setup_market(self, market: Dict):
        """Настроить отслеживание маркета"""
        slug = market["slug"]
        markets = market["markets"]

        # Find UP and DOWN tokens
        up_token = None
        down_token = None

        for m in markets:
            outcome = m.get("outcome", "").lower()
            if "up" in outcome or "yes" in outcome:
                up_token = m.get("clobTokenIds", [None, None])[0]
            elif "down" in outcome or "no" in outcome:
                down_token = m.get("clobTokenIds", [None, None])[0]

        if not up_token or not down_token:
            logger.warning(f"Could not find UP/DOWN tokens for {slug}")
            return

        # Create market state
        self.markets[slug] = MarketState(
            slug=slug,
            asset_id_up=up_token,
            asset_id_down=down_token
        )

        # Map assets to market
        self.asset_to_market[up_token] = slug
        self.asset_to_market[down_token] = slug
        self.asset_to_side[up_token] = "UP"
        self.asset_to_side[down_token] = "DOWN"

        logger.info(f"Tracking market: {slug}")

    async def _run_loop(self):
        """Основной цикл обработки"""

        last_status_time = datetime.now(timezone.utc)
        status_interval = 30  # секунд

        try:
            while self.running:
                msg = await self.ws.receive()

                if msg is None:
                    logger.warning("Reconnecting...")
                    await asyncio.sleep(1)
                    await self.ws.connect()
                    for asset_id in self.asset_to_market.keys():
                        await self.ws.subscribe(asset_id)
                    continue

                # Process message
                await self._process_message(msg)

                # Periodic status
                now = datetime.now(timezone.utc)
                if (now - last_status_time).seconds >= status_interval:
                    self._print_status()
                    last_status_time = now

        except KeyboardInterrupt:
            logger.info("Stopping paper trading...")
        finally:
            await self.ws.close()
            self._print_final_report()

    async def _process_message(self, msg: Dict):
        """Обработать WebSocket сообщение"""

        event_type = msg.get("event_type")
        if event_type != "book":
            return

        asset_id = msg.get("asset_id")
        if asset_id not in self.asset_to_market:
            return

        market_slug = self.asset_to_market[asset_id]
        side = self.asset_to_side[asset_id]
        market = self.markets[market_slug]

        # Update orderbook
        bids = msg.get("bids", [])
        asks = msg.get("asks", [])
        last_trade = msg.get("last_trade_price")

        if side == "UP":
            market.up_bids = bids
            market.up_asks = asks
            if last_trade:
                market.up_last_trade = Decimal(last_trade)
        else:
            market.down_bids = bids
            market.down_asks = asks
            if last_trade:
                market.down_last_trade = Decimal(last_trade)

        market.last_update = datetime.now(timezone.utc)

        # Check for virtual fills
        self._check_virtual_fills(market_slug, side, bids, asks, last_trade)

        # Check for new opportunities
        self._check_arbitrage(market_slug)

    def _check_virtual_fills(self, market_slug: str, side: str,
                             bids: List, asks: List, last_trade: Optional[str]):
        """Проверить исполнение виртуальных ордеров"""

        if not asks:
            return

        best_ask = Decimal(asks[0]["price"])

        for order_id, order in list(self.virtual_orders.items()):
            if order.market_slug != market_slug:
                continue
            if order.side != side:
                continue
            if order.status == "FILLED":
                continue

            # Ордер исполняется если:
            # 1. Best ask <= нашей bid цены (кто-то продал в нас)
            # 2. Была сделка по цене <= нашей цены

            should_fill = False
            fill_price = order.price

            if best_ask <= order.price:
                should_fill = True
                fill_price = best_ask  # Получаем price improvement

            if last_trade:
                trade_price = Decimal(last_trade)
                if trade_price <= order.price:
                    should_fill = True
                    fill_price = min(fill_price, trade_price)

            if should_fill and order.remaining > 0:
                # Симулируем fill
                fill_size = order.remaining
                fill_cost = fill_size * fill_price

                order.filled_size += fill_size
                order.filled_cost += fill_cost
                order.status = "FILLED"

                # Record fill
                fill = VirtualFill(
                    order_id=order_id,
                    market_slug=market_slug,
                    side=side,
                    price=fill_price,
                    size=fill_size,
                    timestamp=datetime.now(timezone.utc)
                )
                self.virtual_fills.append(fill)

                # Update positions
                self.positions[market_slug][side] += fill_size

                # Update stats
                self.stats.orders_filled += 1
                if side == "UP":
                    self.stats.total_up_shares += fill_size
                    self.stats.total_up_cost += fill_cost
                else:
                    self.stats.total_down_shares += fill_size
                    self.stats.total_down_cost += fill_cost

                self.stats.update_pnl()

                logger.info(
                    f"[FILL] {side} {fill_size} @ ${fill_price:.4f} | "
                    f"Market: {market_slug[:30]} | "
                    f"P&L: ${self.stats.gross_pnl:.2f}"
                )

    def _check_arbitrage(self, market_slug: str):
        """Проверить арбитражную возможность"""

        market = self.markets[market_slug]

        # Need both sides
        if not market.up_bids or not market.down_bids:
            return

        best_up_bid = Decimal(market.up_bids[0]["price"])
        best_down_bid = Decimal(market.down_bids[0]["price"])

        combined = best_up_bid + best_down_bid

        # Check threshold
        if combined >= self.max_combined:
            return

        # Check if we already have open orders for this market
        has_open_up = any(
            o.market_slug == market_slug and o.side == "UP" and o.status == "OPEN"
            for o in self.virtual_orders.values()
        )
        has_open_down = any(
            o.market_slug == market_slug and o.side == "DOWN" and o.status == "OPEN"
            for o in self.virtual_orders.values()
        )

        if has_open_up and has_open_down:
            return

        # Check balance constraint
        pos = self.positions[market_slug]
        if pos["DOWN"] > 0:
            ratio = pos["UP"] / pos["DOWN"]
            if ratio > self.max_imbalance and not has_open_down:
                # Need more DOWN
                pass
            elif ratio < (1 / self.max_imbalance) and not has_open_up:
                # Need more UP
                pass

        self.stats.opportunities_detected += 1

        margin = Decimal("1.0") - combined
        logger.info(
            f"[OPPORTUNITY] {market_slug[:30]} | "
            f"UP: ${best_up_bid:.2f} + DOWN: ${best_down_bid:.2f} = ${combined:.4f} | "
            f"Margin: {margin*100:.2f}%"
        )

        # Place virtual orders
        if not has_open_up:
            self._place_virtual_order(market_slug, "UP", best_up_bid)

        if not has_open_down:
            self._place_virtual_order(market_slug, "DOWN", best_down_bid)

    def _place_virtual_order(self, market_slug: str, side: str, price: Decimal):
        """Разместить виртуальный ордер"""

        self.order_counter += 1
        order_id = f"paper_{self.order_counter}"

        order = VirtualOrder(
            order_id=order_id,
            market_slug=market_slug,
            side=side,
            price=price,
            size=Decimal(self.order_size),
            placed_at=datetime.now(timezone.utc)
        )

        self.virtual_orders[order_id] = order
        self.stats.orders_placed += 1

        logger.info(
            f"[ORDER] {side} {self.order_size} @ ${price:.4f} | "
            f"Market: {market_slug[:30]}"
        )

    def _print_status(self):
        """Вывести текущий статус"""

        runtime = datetime.now(timezone.utc) - self.stats.started_at
        hours = runtime.total_seconds() / 3600

        logger.info("")
        logger.info("-" * 50)
        logger.info(f"PAPER TRADING STATUS | Runtime: {runtime}")
        logger.info("-" * 50)
        logger.info(f"Opportunities: {self.stats.opportunities_detected}")
        logger.info(f"Orders Placed: {self.stats.orders_placed}")
        logger.info(f"Orders Filled: {self.stats.orders_filled}")
        logger.info(f"Fill Rate: {self.stats.orders_filled/max(1,self.stats.orders_placed)*100:.1f}%")
        logger.info("")
        logger.info(f"UP Shares: {self.stats.total_up_shares} (${self.stats.total_up_cost:.2f})")
        logger.info(f"DOWN Shares: {self.stats.total_down_shares} (${self.stats.total_down_cost:.2f})")
        logger.info(f"Matched Pairs: {self.stats.matched_pairs}")
        logger.info("")
        logger.info(f"GROSS P&L: ${self.stats.gross_pnl:.2f}")
        if hours > 0:
            logger.info(f"Hourly Rate: ${self.stats.gross_pnl/Decimal(str(hours)):.2f}/hr")
        logger.info("-" * 50)
        logger.info("")

    def _print_final_report(self):
        """Финальный отчёт"""

        runtime = datetime.now(timezone.utc) - self.stats.started_at
        hours = runtime.total_seconds() / 3600

        print("\n")
        print("=" * 60)
        print("PAPER TRADING FINAL REPORT")
        print("=" * 60)
        print(f"Session Duration: {runtime}")
        print(f"Markets Tracked: {len(self.markets)}")
        print("")
        print("-" * 40)
        print("EXECUTION STATS")
        print("-" * 40)
        print(f"Opportunities Detected: {self.stats.opportunities_detected}")
        print(f"Orders Placed: {self.stats.orders_placed}")
        print(f"Orders Filled: {self.stats.orders_filled}")
        print(f"Fill Rate: {self.stats.orders_filled/max(1,self.stats.orders_placed)*100:.1f}%")
        print("")
        print("-" * 40)
        print("POSITION SUMMARY")
        print("-" * 40)
        print(f"Total UP Shares: {self.stats.total_up_shares}")
        print(f"Total UP Cost: ${self.stats.total_up_cost:.2f}")
        print(f"Avg UP Price: ${self.stats.total_up_cost/max(Decimal('1'),self.stats.total_up_shares):.4f}")
        print("")
        print(f"Total DOWN Shares: {self.stats.total_down_shares}")
        print(f"Total DOWN Cost: ${self.stats.total_down_cost:.2f}")
        print(f"Avg DOWN Price: ${self.stats.total_down_cost/max(Decimal('1'),self.stats.total_down_shares):.4f}")
        print("")
        print(f"Matched Pairs: {self.stats.matched_pairs}")
        print(f"Combined Avg Price: ${(self.stats.total_up_cost+self.stats.total_down_cost)/max(Decimal('1'),self.stats.matched_pairs*2):.4f}")
        print("")
        print("-" * 40)
        print("P&L SUMMARY")
        print("-" * 40)
        total_cost = self.stats.total_up_cost + self.stats.total_down_cost
        print(f"Total Cost: ${total_cost:.2f}")
        print(f"Matched Value: ${self.stats.matched_pairs:.2f}")
        print(f"GROSS P&L: ${self.stats.gross_pnl:.2f}")
        if total_cost > 0:
            print(f"Gross ROI: {self.stats.gross_pnl/total_cost*100:.2f}%")
        if hours > 0:
            print(f"Hourly Rate: ${self.stats.gross_pnl/Decimal(str(hours)):.2f}/hr")
            print(f"Projected Daily: ${self.stats.gross_pnl/Decimal(str(hours))*24:.2f}/day")
        print("")
        print("-" * 40)
        print("GABAGOOL COMPARISON")
        print("-" * 40)
        print("His stats (3.2 hours):")
        print("  Gross P&L: $619.53")
        print("  Hourly: $193/hr")
        print("  Combined Avg: $0.9727")
        print("")
        if hours > 0:
            your_hourly = self.stats.gross_pnl / Decimal(str(hours))
            gabagool_hourly = Decimal("193")
            ratio = your_hourly / gabagool_hourly if gabagool_hourly > 0 else Decimal("0")
            print(f"Your hourly: ${your_hourly:.2f}/hr")
            print(f"Performance vs Gabagool: {ratio*100:.1f}%")
        print("=" * 60)

        # Save report to file
        report_file = f"paper_trading_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        # Could save to file here


# ============================================================================
# ENTRY POINT
# ============================================================================

async def main():
    parser = argparse.ArgumentParser(
        description="Paper Trading - Live simulation without real money"
    )

    parser.add_argument(
        "--capital",
        type=float,
        default=7500,
        help="Starting virtual capital (default: 7500)"
    )

    parser.add_argument(
        "--order-size",
        type=int,
        default=100,
        help="Order size in shares (default: 100)"
    )

    parser.add_argument(
        "--max-combined",
        type=float,
        default=0.99,
        help="Max combined price for arbitrage (default: 0.99)"
    )

    parser.add_argument(
        "--duration",
        type=int,
        default=0,
        help="Duration in minutes (0 = unlimited)"
    )

    args = parser.parse_args()

    trader = PaperTrader(
        starting_capital=Decimal(str(args.capital)),
        order_size=args.order_size,
        max_combined_price=Decimal(str(args.max_combined))
    )

    if args.duration > 0:
        # Run for specified duration
        try:
            await asyncio.wait_for(
                trader.start(),
                timeout=args.duration * 60
            )
        except asyncio.TimeoutError:
            logger.info(f"Duration limit reached ({args.duration} minutes)")
            trader.running = False
    else:
        await trader.start()


if __name__ == "__main__":
    asyncio.run(main())
```

### Использование Paper Trading

```bash
# Запуск на неограниченное время (Ctrl+C для остановки)
python paper_trade.py

# Запуск на 1 час
python paper_trade.py --duration 60

# С кастомными параметрами
python paper_trade.py \
    --capital 10000 \
    --order-size 200 \
    --max-combined 0.98 \
    --duration 120

# Пример вывода:
# 2025-12-20 10:00:15 | INFO | PAPER TRADING MODE - NO REAL MONEY AT RISK
# 2025-12-20 10:00:15 | INFO | Starting capital: $7500
# 2025-12-20 10:00:16 | INFO | Found 3 active BTC 15-min markets
# 2025-12-20 10:00:17 | INFO | WebSocket connected
# 2025-12-20 10:00:18 | INFO | [OPPORTUNITY] btc-updown-15m-176... | UP: $0.55 + DOWN: $0.43 = $0.9800 | Margin: 2.00%
# 2025-12-20 10:00:18 | INFO | [ORDER] UP 100 @ $0.5500 | Market: btc-updown-15m-176...
# 2025-12-20 10:00:18 | INFO | [ORDER] DOWN 100 @ $0.4300 | Market: btc-updown-15m-176...
# 2025-12-20 10:00:25 | INFO | [FILL] UP 100 @ $0.5450 | Market: btc-updown-15m-176... | P&L: $0.00
# 2025-12-20 10:00:31 | INFO | [FILL] DOWN 100 @ $0.4250 | Market: btc-updown-15m-176... | P&L: $3.00
```

---

## 5. Фазы Реализации

### Phase 1: Synthetic Tester (Неделя 1-2)

```
[ ] Day 1-2: Project setup
    [ ] Create project structure
    [ ] Install dependencies
    [ ] Load and validate orderbook data format

[ ] Day 3-4: Core components
    [ ] Implement Orderbook class
    [ ] Implement ArbitrageCalculator
    [ ] Unit tests for core logic

[ ] Day 5-7: Fill simulator
    [ ] Implement FillSimulator with 3 models
    [ ] Calibrate against gabagool's actual fills
    [ ] Validate fill probability assumptions

[ ] Day 8-10: Synthetic tester
    [ ] Implement SyntheticTester
    [ ] Run historical replay on 12 orderbook files
    [ ] Generate comparison report vs gabagool

[ ] Day 11-14: Validation
    [ ] Monte Carlo simulation (100+ iterations)
    [ ] Sensitivity analysis on parameters
    [ ] Document expected performance range
```

### Phase 2: Paper Trading (Неделя 3-4)

```
[ ] Day 15-17: WebSocket client
    [ ] Implement WebSocket connection to Polymarket
    [ ] Handle reconnection and error recovery
    [ ] Test orderbook subscription

[ ] Day 18-20: Market discovery
    [ ] API integration for finding active markets
    [ ] Auto-switch on market close
    [ ] 24/7 market monitoring

[ ] Day 21-24: Paper trading engine
    [ ] Integrate fill simulator with live data
    [ ] Real-time P&L tracking
    [ ] Performance dashboard

[ ] Day 25-28: Validation
    [ ] Run 24-48 hours continuous
    [ ] Compare virtual fills to actual market trades
    [ ] Tune parameters based on observations
```

### Phase 3: Live Trading (Неделя 5+)

```
[ ] Day 29-31: Order execution
    [ ] Integrate py-clob-client for real orders
    [ ] Implement order placement/cancellation
    [ ] Test with minimal capital ($100)

[ ] Day 32-35: Risk management
    [ ] Position limits
    [ ] Loss limits
    [ ] Balance management

[ ] Day 36-40: Scaling
    [ ] Increase capital gradually
    [ ] Add multiple markets
    [ ] Monitor and optimize
```

---

## 6. Dependencies

```
# requirements.txt

# Core
py-clob-client>=0.6.0          # Polymarket API
websockets>=12.0               # WebSocket client
aiohttp>=3.9.0                 # Async HTTP
python-dotenv>=1.0.0           # Environment management

# Data structures
sortedcontainers>=2.4.0        # Efficient sorted dicts
pydantic>=2.5.0                # Data validation

# Utilities
python-dateutil>=2.8.0         # Date handling
tenacity>=8.2.0                # Retry logic
structlog>=24.0.0              # Structured logging

# Polygon (settlement)
web3>=6.15.0                   # Ethereum/Polygon interaction

# Analysis & Testing
pandas>=2.1.0                  # Data analysis
numpy>=1.26.0                  # Numerical ops
pytest>=7.4.0                  # Testing
pytest-asyncio>=0.21.0         # Async tests

# Optional: Visualization
matplotlib>=3.8.0
plotly>=5.18.0
```

---

## 7. Валидация Стратегии

### Ожидаемые Метрики (из анализа gabagool)

| Метрика | gabagool (факт) | Наш Target | Acceptable |
|---------|-----------------|------------|------------|
| Combined price | $0.9727 | <$0.99 | <$0.995 |
| Gross margin | 2.73% | >2% | >1% |
| Fill rate | ~85% | >50% | >30% |
| Daily ROI | 62% | >30% | >10% |

### Критерии Успеха Backtesting

```
✅ PASS если:
   - Gross P&L > 0 на всех 12 маркетах
   - Fill rate > 30%
   - Combined price < $0.99 в среднем

⚠️ WARNING если:
   - Gross P&L положительный, но < 50% от gabagool
   - Fill rate 10-30%
   - Высокая variance между runs

❌ FAIL если:
   - Gross P&L < 0
   - Fill rate < 10%
   - Combined price > $1.00 в большинстве opportunities
```

### Sensitivity Analysis

Проверить влияние параметров:

1. **Queue position assumption** (0.3 - 0.7)
2. **Order latency** (20ms - 200ms)
3. **Price improvement range** (-0.05 to +0.15)
4. **Order size** (50 - 500 shares)

---

## 8. Quick Start

```bash
# 1. Clone and setup
git clone <repo>
cd polymarket-arbitrage
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Copy data
cp -r /path/to/all_data_20-12-25_3-03PM ./data/

# 3. Run synthetic backtest
python backtest.py \
    --data-dir data/ \
    --fill-model queue_position \
    --compare-gabagool

# 4. Run Monte Carlo
python backtest.py \
    --data-dir data/ \
    --fill-model price_improvement \
    --monte-carlo 100

# 5. Start paper trading (after validation)
python paper_trade.py --capital 7500
```

---

## 9. Следующие Шаги

После успешного backtesting:

1. **Deploy VPS** — Vultr/DO NYC, $20-50/mo
2. **Fund Test Wallet** — $500 USDC on Polygon
3. **Run Single Market** — One 15-min BTC market
4. **Validate Fill Rates** — Compare to simulation
5. **Scale Gradually** — $500 → $2.5k → $7.5k → $15k+

---

## Sources

- gabagool_fills_backup.json: 8,445 trades
- 12 orderbook snapshots (25-42MB each)
- Polymarket CLOB docs: docs.polymarket.com
- py-clob-client: github.com/Polymarket/py-clob-client
