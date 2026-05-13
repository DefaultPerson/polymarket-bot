# Polymarket CLOB Mechanics: BTC/ETH 15-Minute Up/Down Markets

**Date**: 2025-12-20
**Mode**: Technical Research
**Status**: Final

---

## Executive Summary

Polymarket operates a hybrid-decentralized Central Limit Order Book (CLOB) where off-chain matching is combined with on-chain settlement via EIP712-signed orders on Polygon. The 15-minute BTC/ETH Up/Down markets are binary prediction markets that settle using Chainlink oracle price feeds, creating unique arbitrage opportunities.

The key insight for understanding high win-rate traders: **The platform's binary outcome structure (YES + NO = $1) creates mathematical arbitrage when combined prices fall below $1.00.** Traders like "gabagool" exploit temporary mispricings by buying both sides asymmetrically, guaranteeing profit regardless of outcome. This is not prediction — it is pure market making and arbitrage.

Zero trading fees on the global platform (0.01% taker fee on US platform only) make micro-arbitrage viable. The 15-minute markets experience higher emotional volatility, creating more frequent mispricing windows.

---

## 1. How the Orderbook Works

### Architecture: Hybrid-Decentralized CLOB

Polymarket's CLOB combines:
- **Off-chain operator**: Tracks, matches, and orders trades
- **On-chain settlement**: Atomic swaps via smart contracts on Polygon
- **Non-custodial**: User private keys control funds; operator never has custody

### Order Matching Mechanics

| Component | Description |
|-----------|-------------|
| **Central** | All orders collected in single book per market |
| **Limit** | Orders have specific price/time constraints |
| **Matching** | Price-time priority; takers receive price improvements |
| **Settlement** | EIP712-signed orders executed atomically on-chain |

### Trade Types

1. **Direct Match**: User-to-user, no minting/burning
2. **Minting**: New shares created when opposite outcome orders match
3. **Merging**: Shares burned when opposite sell orders match

### Order Structure

Orders are EIP712-signed structured data containing:
- Token ID (outcome identifier)
- Side (BUY/SELL)
- Price (0.00-1.00)
- Size (number of shares)
- Expiration timestamp

---

## 2. Settlement Mechanism for 15-Minute Markets

### Chainlink Oracle Integration

The 15-minute Up/Down markets use Chainlink's decentralized oracle network for deterministic resolution:

**Resolution Source**: `https://data.chain.link/streams/btc-usd`

**Settlement Logic**:
```
IF price_at_end >= price_at_start:
    resolve("UP")
ELSE:
    resolve("DOWN")
```

### Key Features

- **Automatic Resolution**: Chainlink Automation triggers on-chain settlement at preset times
- **No Human Intervention**: Replaces legacy "social voting" UMA oracle system
- **Tamper-Proof**: Cryptographic guarantees via decentralized oracle consensus
- **Near-Instant Settlement**: Resolution occurs within seconds of market close

### Market Lifecycle

```
T+0:00  - Market opens, trading begins
T+14:59 - Last trades accepted
T+15:00 - Market closes, Chainlink delivers final price
T+15:01 - Automatic settlement, winning shares pay $1.00
```

---

## 3. Price Determination (YES + NO = $1)

### Core Invariant

**1 YES + 1 NO = $1.00** (always, by construction)

This creates a unified order book where:
- BUY YES @ $0.40 = SELL NO @ $0.60
- BUY NO @ $0.35 = SELL YES @ $0.65

### Price Discovery

| Mechanism | Description |
|-----------|-------------|
| **Initial** | First matched orders mint shares and establish price |
| **Mid-Market** | Midpoint of best bid/ask (if tight spread) |
| **Last Trade** | Used when spread is wide |
| **Implied Probability** | Price directly maps to probability (e.g., $0.60 = 60% chance) |

### Complementary Token Structure

Each market has exactly two tokens:
- **Token A** (YES/UP): Pays $1 if outcome occurs
- **Token B** (NO/DOWN): Pays $1 if outcome does not occur

The operator automatically converts orders between equivalent representations, creating deeper apparent liquidity.

---

## 4. Typical Spreads and Liquidity Patterns

### 15-Minute Market Characteristics

| Metric | Typical Range | Notes |
|--------|---------------|-------|
| Bid-Ask Spread | 1-5% | Tighter during high activity |
| Liquidity Depth | $5k-50k | Per side, varies by market |
| Arbitrage Windows | 30-60 seconds | During news/volatility |
| Mispricing Frequency | Higher than long-dated | Emotional trading effect |

### Liquidity Concentration Patterns

- **High liquidity**: Near market close, trending markets
- **Wide spreads**: Early in market window, low-activity periods
- **Mispricing events**: News events, sharp BTC/ETH price moves

### Rewards-Driven Liquidity

Market makers receive rewards based on:
```
Score = ((max_spread - order_spread) / max_spread)^2 * order_size
```

Two-sided liquidity scores ~3x higher than single-sided.

---

## 5. API for Orderbook Data

### Base URL

```
https://clob.polymarket.com
```

### REST Endpoints

#### Get Order Book (Single Token)
```bash
GET /book?token_id={token_id}
```

**Response**:
```json
{
  "market": "0x1b6f...",
  "asset_id": "1234567890",
  "timestamp": "2023-10-01T12:00:00Z",
  "bids": [{"price": "0.48", "size": "1000"}],
  "asks": [{"price": "0.52", "size": "1500"}],
  "min_order_size": "5",
  "tick_size": "0.01",
  "neg_risk": false
}
```

#### Get Multiple Order Books
```bash
GET /books
```

#### Get Price
```bash
GET /price?token_id={token_id}&side={BUY|SELL}
```

#### Get Midpoint
```bash
GET /midpoint?token_id={token_id}
```

### WebSocket Endpoints

**Market Channel**: `wss://ws-subscriptions-clob.polymarket.com/ws/market`
**User Channel**: `wss://ws-subscriptions-clob.polymarket.com/ws/user`

**Subscribe Message**:
```json
{
  "assets_ids": ["token_id_1", "token_id_2"],
  "type": "market"
}
```

**Event Types**: `book`, `price_change`, `tick_size_change`, `last_trade_price`

### Python SDK

```python
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import BookParams

# Read-only client
client = ClobClient("https://clob.polymarket.com")

# Get orderbook
book = client.get_order_book(token_id)

# Get multiple books
books = client.get_order_books([BookParams(token_id=tid) for tid in token_ids])

# Get prices
mid = client.get_midpoint(token_id)
price = client.get_price(token_id, "BUY")
```

### Rate Limits

| Tier | Limit | Notes |
|------|-------|-------|
| Free | ~100 req/min, 1000/hour | Non-trading queries |
| Order endpoint | 3000/10 min | Trading operations |
| Premium ($99/mo) | Higher + WebSocket | Algo traders |
| Enterprise ($500+/mo) | Dedicated nodes | No throttling |

---

## 6. "Negative Vig" Arbitrage Strategy

### The Core Concept

When **YES_ask + NO_ask < $1.00**, buying both sides locks in guaranteed profit.

### The "Gabagool" Strategy

Trader "gabagool" runs a mechanical arbitrage strategy on 15-minute BTC markets:

**Key Mechanics**:
1. **Never predicts direction** — purely exploits mispricing
2. **Waits for one side to drop below $0.35** — signals emotional selling
3. **Buys asymmetrically** at different timestamps
4. **Ensures combined average < $0.99** — locks in profit
5. **Repeats across dozens of 15-minute windows** per hour

### Example Trade (Real Data)

```
Window: BTC 15-minute market
Action 1: Buy 1,266.72 YES @ avg $0.517 = $655.18
Action 2: Buy 1,294.98 NO  @ avg $0.449 = $581.27
Total Investment: $1,236.45
Guaranteed Payout: ~$1,280 (at least 1,266 shares pay $1)
Net Profit: $58.52 (4.7% in 15 minutes)
```

### Why It Works

| Factor | Impact |
|--------|--------|
| Short time window | Emotions run hotter, mispricings more frequent |
| Zero fees (global) | Micro-spreads remain profitable |
| Binary outcomes | Mathematical certainty of $1 payout |
| Human traders | Make mistakes under time pressure |
| Continuous markets | 96 opportunities per day (15-min windows) |

### Execution Requirements

- **Real-time monitoring**: WebSocket feeds for instant detection
- **Sub-second execution**: Opportunities disappear in seconds
- **Capital efficiency**: Large positions to make small % meaningful
- **Market discovery**: Auto-find next 15-minute market

### Open Source Implementation

GitHub: `github.com/Jonmaa/btc-polymarket-bot`

```python
# Core logic
if price_up + price_down < threshold:  # e.g., 0.991
    buy(UP, size)
    buy(DOWN, size)
    # Guaranteed profit = (1 - (price_up + price_down)) * size
```

---

## 7. Fee Structure

### Global Platform (Non-US)

| Fee Type | Amount |
|----------|--------|
| Trading fees | **$0** |
| Maker fees | **$0** |
| Taker fees | **$0** |
| Deposit fees | **$0** |
| Withdrawal fees | **$0** |

**Only costs**: Polygon gas fees (~$0.01-0.10) + third-party on-ramp fees

### US Platform (Polymarket US)

| Fee Type | Amount |
|----------|--------|
| Maker fees | $0 |
| Taker fees | **0.01% (1 basis point)** |

**Formula**: `Taker Fee = Contracts × Price × 0.0001`

**Example**: $1,000 trade = $0.10 fee

### Fee Calculation for Binary Markets

Fees apply symmetrically to preserve market integrity:
```
Fee = baseRate × min(price, 1-price) × size
```

Selling YES @ $0.99 pays same fee as buying NO @ $0.01.

### Comparison with Competitors

| Platform | Typical Fee |
|----------|-------------|
| Polymarket (Global) | 0% |
| Polymarket (US) | 0.01% |
| Kalshi | ~1.2% |
| Traditional bookmakers | 5-10% |

---

## 8. Understanding 100% Win Rate Traders

### How It's Possible

A trader with 100% win rate on 15-minute markets is almost certainly running **arbitrage, not prediction**:

1. **Mathematical Guarantee**: When YES + NO < $1, profit is locked regardless of outcome
2. **No Directional Risk**: Both sides are owned
3. **Execution Risk Only**: The only failure mode is failing to complete both legs

### Key Success Factors

| Factor | Requirement |
|--------|-------------|
| Speed | Sub-second execution via API |
| Capital | $10k+ to make micro-profits meaningful |
| Automation | Impossible to execute manually at scale |
| Monitoring | 24/7 scanning for opportunities |
| Market Selection | Focus on high-volatility 15-min windows |

### Realistic Profit Expectations

| Capital | Avg Spread | Daily Trades | Daily Profit |
|---------|------------|--------------|--------------|
| $10,000 | 1.5% | 20 | ~$200-300 |
| $50,000 | 1.5% | 20 | ~$1,000-1,500 |
| $100,000 | 1.0% | 50 | ~$2,000-5,000 |

Top market makers earned **$20+ million in 2024** according to ecosystem data.

### Risks

1. **Execution Risk**: Price moves before second leg completes
2. **Liquidity Risk**: Slippage on large orders
3. **Smart Contract Risk**: Theoretical protocol failure
4. **Black Swan Events**: Oracle failures, market manipulation

---

## Recommendations

### Primary Strategy for Analysis

Monitor for wallets that:
- Trade exclusively 15-minute BTC/ETH Up/Down markets
- Always buy both YES and NO (check trade history)
- Execute within seconds of mispricing events
- Show consistent 1-3% returns per market

### Technical Implementation Path

1. **Connect to WebSocket** for real-time orderbook
2. **Calculate combined ask** (YES + NO) continuously
3. **Trigger when below threshold** (e.g., 0.99)
4. **Execute paired orders** via CLOB API
5. **Track cumulative P&L** and auto-transition to next market

### Open Questions

1. What's the minimum capital for viable arbitrage after gas?
2. How many competing bots exist and what's the alpha decay?
3. Are there latency advantages from running nodes on Polygon?
4. Can cross-platform (Polymarket/Kalshi) arbitrage add edge?

---

## Sources

- [Polymarket CLOB Documentation](https://docs.polymarket.com/developers/CLOB/introduction)
- [Polymarket Trading Fees](https://docs.polymarket.com/polymarket-learn/trading/fees)
- [Polymarket WebSocket Overview](https://docs.polymarket.com/developers/CLOB/websocket/wss-overview)
- [Polymarket Liquidity Rewards](https://docs.polymarket.com/developers/rewards/overview)
- [Polymarket Get Book API](https://docs.polymarket.com/developers/CLOB/prices-books/get-book)
- [Polymarket API Rate Limits](https://docs.polymarket.com/quickstart/introduction/rate-limits)
- [py-clob-client GitHub](https://github.com/Polymarket/py-clob-client)
- [btc-polymarket-bot GitHub](https://github.com/Jonmaa/btc-polymarket-bot)
- [Polymarket 15-Minute Markets Launch - Cryptopolitan](https://www.cryptopolitan.com/polymarkets-15-minute-up-down/)
- [Polymarket Chainlink Integration - The Block](https://www.theblock.co/post/370444/polymarket-turns-to-chainlink-oracles-for-resolution-of-price-focused-bets)
- [Chainlink BTC/USD Data Stream](https://data.chain.link/streams/btc-usd)
- [Gabagool Strategy Analysis - InvestX](https://investx.fr/en/crypto-news/unveiling-polymarket-bots-how-they-generate-millions-through-arbitrage/)
- [Polymarket Arbitrage Analysis - ChainCatcher](https://www.chaincatcher.com/en/article/2212288)
- [Arbitrage in Polymarket - Jeremy Whittaker](https://medium.com/@jeremywhittaker/arbitrage-in-polymarket-com-5429a4f59c3a)
- [Polymarket Arbitrage Guide - PolyTrack](https://www.polytrackhq.app/blog/polymarket-arbitrage-guide)
- [Polymarket Market Making Guide](https://www.polytrackhq.app/blog/polymarket-market-making-guide)
