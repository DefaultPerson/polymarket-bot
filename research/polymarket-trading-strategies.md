# Polymarket Trading Strategies: Market Making & Arbitrage

**Date**: 2025-12-20
**Mode**: Technical Research
**Status**: Final

---

## Executive Summary

Polymarket operates as a prediction market where binary outcomes (YES/NO) trade on a Central Limit Order Book (CLOB). The strategy of buying both YES and NO positions while maintaining ~1:1 balance is a well-documented **market-neutral arbitrage** approach that has extracted over **$40 million in profits** between April 2024 and April 2025.

The core insight: In any binary market, `YES + NO = $1.00` at settlement. When market inefficiencies allow purchasing both sides for less than $1.00, guaranteed risk-free profit emerges. This is NOT gambling -- it is pure mechanical trading exploiting bid-ask spreads and emotional mispricings.

Top arbitrageurs achieved $496 average profit per transaction across 4,049 trades, generating $2.01M. The strategy scales through frequency, not position size, with typical returns of 1-5% per trade repeated dozens of times per hour on short-term markets.

---

## 1. Profitable Strategies on Polymarket

### 1.1 Market-Neutral Arbitrage (Primary Strategy)

**Core Principle**: Buy YES and NO shares when their combined cost < $1.00

```
Profit Formula:
Guaranteed_Profit = 1.00 - (YES_Price + NO_Price)

Example:
YES ask: $0.48
NO ask:  $0.51
Total:   $0.99
Profit:  $0.01/share (1.01% risk-free return)
```

**Real-World Case (Trader "gabagool")**:
- Invested: $1,237
- Cost per YES+NO pair: $0.966
- Market duration: 15 minutes
- Net profit: $58.52 (4.73% return in 30 minutes)
- Strategy: Asymmetric timing -- buy YES when cheap, buy NO when cheap, never predict direction

### 1.2 Market Making (Spread Capture)

**Revenue Streams**:
1. **Spread capture**: Buy at bid, sell at ask
2. **Liquidity rewards**: Platform incentives for tight spreads
3. **Holding rewards**: 4% annualized on eligible positions

**Profitability Benchmarks**:
| Capital Level | Expected Daily Return | Markets |
|---------------|----------------------|---------|
| $10,000 | $200-800/day | 10+ |
| $50,000 | $500-1,000/day | 20+ |
| $500,000+ | $2,000-5,000/day | 100+ |

**Formula**: Expect ~0.2% of market trading volume as profit.

### 1.3 Endgame/Tail-End Trading

Buy outcomes at 0.95-0.99 probability, hold until settlement.

```
Example:
Buy YES at $0.98 when outcome is near-certain
Settlement: $1.00
Profit: 2.04% (after 2% fee on winning)
```

Risk: Extremely low but not zero (upset outcomes possible).

### 1.4 Cross-Platform Arbitrage

Exploit price discrepancies between Polymarket, Kalshi, and PredictIt.

```
Example:
Kalshi YES ask:     $0.42
Polymarket NO ask:  $0.56
Total cost:         $0.98
Guaranteed payout:  $1.00
Net profit:         2.04%
```

During 2024 election cycle, 5-10% discrepancies appeared regularly, closing within 15-30 minutes.

---

## 2. "Synthetic Dollar" / Spread Arbitrage Mechanics

### 2.1 The Fundamental Identity

In any binary prediction market:

```
YES + NO = $1.00 (guaranteed at settlement)
```

This creates a "synthetic dollar" -- holding 1 YES share + 1 NO share = guaranteed $1.00 payout regardless of outcome.

### 2.2 Arbitrage Conditions

**Long Arbitrage (Most Common)**:
```
Condition: SUM(all_outcome_prices) < 1.00
Action:    Buy 1 share of each outcome
Profit:    1.00 - SUM(prices)
```

**Short Arbitrage (Rare, requires borrowing)**:
```
Condition: SUM(all_outcome_prices) > 1.00
Action:    Sell/short 1 share of each outcome
Profit:    SUM(prices) - 1.00
```

### 2.3 Fee-Adjusted Profitability

Polymarket International charges **2% on net winnings**.

```
Minimum Viable Arbitrage Spread = ~2.5-3%

Example Calculation:
YES cost: $0.50
NO cost:  $0.48
Total:    $0.98 (2% theoretical profit)

After fees (2% on $0.50 winning):
Actual profit: $0.01 (1% real return)
```

For Polymarket US (upcoming): 0.01% fee makes nearly all spreads viable.

### 2.4 Position Merging

When holding both YES and NO tokens:
```
100 YES + 100 NO = $100 USDC (recoverable via merge)
```

This frees capital for new positions, reducing locked collateral.

---

## 3. Mathematical Models for Position Sizing

### 3.1 Kelly Criterion for Binary Markets

**Standard Formula**:
```
f* = (bp - q) / b

Where:
f* = optimal fraction of bankroll to bet
b  = net odds (payout - 1)
p  = probability of winning
q  = probability of losing (1 - p)
```

**For Prediction Markets (price-based)**:
```
f* = (Q - P) / (1 + Q)

Where:
P = p/(1-p)  -- odds ratio for market price
Q = q/(1-q)  -- odds ratio for your subjective probability
```

**Example**:
```
Market price (p): 0.40 (YES at $0.40)
Your belief (q):  0.50 (you think it's 50/50)

P = 0.40/0.60 = 0.667
Q = 0.50/0.50 = 1.000

f* = (1.00 - 0.667) / (1 + 1.00) = 0.167 (16.7% of bankroll)
```

### 3.2 Fractional Kelly (Practical Implementation)

Full Kelly is too aggressive for real-world uncertainty.

| Fraction | Expected Return | Variance Reduction | Drawdown Risk |
|----------|----------------|-------------------|---------------|
| 100% Kelly | 100% | 1x | 33% chance of 50% drawdown |
| 50% Kelly | 75% | 4x reduction | 11% chance of 50% drawdown |
| 30% Kelly | 51% | 11x reduction | 0.47% chance of 50% drawdown |

**Recommendation**: Use 20-30% Kelly for prediction markets due to:
- Probability estimation uncertainty
- Fee structure impact
- Competition from bots

### 3.3 Avellaneda-Stoikov Market Making Model

For quote-based market making:

**Reservation Price**:
```
r(s,q,t) = s - q * gamma * sigma^2 * (T - t)

Where:
s     = mid-price
q     = current inventory
gamma = risk aversion parameter
sigma = volatility
T-t   = time remaining
```

**Optimal Spread**:
```
delta = gamma * sigma^2 * (T - t) + (2/gamma) * ln(1 + gamma/k)

Where:
k = market order arrival intensity
```

**Quote Skewing for Inventory Control**:
- Long inventory: Lower both bid and ask to encourage selling
- Short inventory: Raise both bid and ask to encourage buying

---

## 4. Kelly Criterion Application in Prediction Markets

### 4.1 Edge Detection

The Kelly formula requires knowing your "edge" -- the difference between market price and true probability.

```
Edge = Your_Probability - Market_Price

If Market shows YES at $0.55
And you believe true probability is 60%
Edge = 0.60 - 0.55 = 0.05 (5% edge)
```

### 4.2 Logarithmic Utility Function

Kelly maximizes expected log-wealth:

```
U(q,p,f) = (1-q) * log(1-f) + q * log(1 + f*(1-p)/p)
```

Optimal f* derived from dU/df = 0.

### 4.3 Practical Kelly for Arbitrage

For market-neutral arbitrage, Kelly becomes simpler:

```
Edge = 1.00 - (YES_cost + NO_cost) - fees
Probability of win = 100% (guaranteed)

f* = Edge / (1 - Edge) -- approaches 100% of available capital

Reality: Limited by liquidity, execution speed, and position limits
```

### 4.4 Multi-Outcome Markets

For markets with N outcomes:

```
Long Arbitrage Condition: SUM(i=1 to N) price_i < 1.00
Optimal position: Equal shares of each outcome
```

---

## 5. Short-Term (15-Minute) Market Inefficiencies

### 5.1 Why 15-Minute Markets Are Exploitable

Polymarket's 15-minute crypto price prediction markets exhibit:
- Higher emotional volatility
- Faster mispricing corrections needed
- Lower sophistication of average participant
- Predictable market reset cycles

### 5.2 The "Gabagool" Strategy (Documented)

**Execution Pattern**:
1. Never predict direction (up/down)
2. Wait for one side to become unusually cheap
3. Buy that side
4. Wait for the other side to become unusually cheap
5. Buy that side
6. Result: Balanced YES+NO position at average cost < $1.00

**Key Insight**: "These mispricings are small windows. He never needs to guess direction. He simply waits, identifies cheapness, and adds to his position while keeping averages in check."

### 5.3 Market Inefficiency Research Findings

Cornell University study findings:
- Arbitrage opportunities existed on 62 of 65 days before 2024 election
- National markets showed "short-term reversals rather than smooth convergence"
- "New information was rapidly but often overreactively priced in"

Cross-platform analysis:
- Polymarket accuracy: 67%
- Kalshi accuracy: 78%
- PredictIt accuracy: 93%
- Price divergences for identical contracts common

### 5.4 Execution Requirements

These opportunities exist for **seconds, not minutes**.

Required infrastructure:
- Polygon node access (low latency)
- WebSocket real-time order book monitoring
- Sub-second order execution
- 24/7 automated operation
- Multi-market simultaneous monitoring

---

## 6. Automation Tools for Polymarket Trading

### 6.1 Official Polymarket Tools

**Polymarket/agents** (Official Repository)
- URL: github.com/Polymarket/agents
- Features: API integration, market data retrieval, order execution
- CLI interface for manual and automated trading

### 6.2 Arbitrage Bots

**btc-polymarket-bot** (Bitcoin 15-min markets)
- Pure arbitrage strategy
- Configuration parameters:
  ```
  TARGET_PAIR_COST: 0.991  # Trigger threshold
  ORDER_SIZE: 5            # Shares per side
  DRY_RUN: true           # Simulation mode
  ```
- Auto-discovery of active markets
- Auto-switching at market close

**Polymarket-Kalshi-Arbitrage-bot**
- Cross-platform arbitrage detection
- Monitors both CLOBs simultaneously
- Calculates combined cost in real-time

### 6.3 Market Making Bots

**poly-maker** (warproxxx)
- Google Sheets configuration
- Real-time WebSocket monitoring
- Position merging for capital efficiency
- Dynamic spread adjustment

**polymarket-market-maker-bot** (lorine93s)
- Features:
  - Mirrored YES/NO positioning
  - 30% max inventory skew
  - Top-of-book quoting
  - 500ms cancel/replace cycles
  - Hard exposure caps

### 6.4 Copy Trading Bots

Multiple implementations exist for following successful wallets:
- Real-time blockchain event monitoring
- Proportional position sizing
- CLOB API execution

### 6.5 AI-Powered Bots

**polymarket-deep-trading-bot**
- Kelly Criterion position sizing
- Expected Value calculations
- Market inefficiency scanner
- ML-based prediction models

---

## 7. High Win Rate Traders Analysis

### 7.1 Notable Cases

**96%+ Win Rate Traders**:
- Trader "Axios": 96% win rate on mention markets (specialized focus)
- Strategy: Extreme specialization in narrow market types

**Top Earners**:
- "Theo4": $22M+ lifetime earnings
- "Fredi9999": $22M+ lifetime earnings
- Top 3 wallets: $4.2M combined from 10,200 bets (Apr 2024 - Apr 2025)

### 7.2 The Insider Trading Pattern

Nobel Prize Market Case Study:
- Odds jumped from 3.6% to 70% nine hours before announcement
- Wallet "6741" placed $50,000 bet (single trade, single market)
- Some traders achieved 20x returns

Detection signals:
- New wallet + large position + single market = suspicious
- Multiple wallets with identical positions
- Sudden coordinated price movements

### 7.3 Statistical Reality

Despite outliers:
- Only 16.8% of wallets show net gain
- Only 0.5% made more than $1,000 profit
- Only 1.7% had volume above $50,000

**Survivorship bias warning**: High win rates often reflect specialized strategies or information advantages, not replicable edge.

### 7.4 Tools for Tracking

- **Hashdive.com**: "Possible Insider Traders" section
- **PolymarketAnalytics.com**: Trader leaderboards, position tracking
- **Dune Dashboards**: Whale tracking, insider alerts
- **@polyburg**: Smart money movement alerts

---

## 8. Position Balance Strategy (1:1 YES/NO)

### 8.1 Why Maintain ~1:1 Balance?

The target trader profile (max 1.3 imbalance) suggests **market-neutral market making**:

```
Benefits:
1. Eliminates directional risk
2. Profit from spread, not prediction
3. Capital-efficient (positions can merge)
4. Consistent returns regardless of outcome

Risk Profile:
- Win rate: ~100% (if spread captured)
- Return per trade: 0.5-5%
- Frequency: High (dozens per hour possible)
```

### 8.2 Mathematical Model for Balanced Exposure

**Inventory Skew Formula**:
```
Skew = (YES_Position - NO_Position) / (YES_Position + NO_Position)

Target: |Skew| < 0.13 (for 1.3 max imbalance)

Rebalancing Trigger:
If Skew > +0.13: Reduce YES exposure or increase NO
If Skew < -0.13: Reduce NO exposure or increase YES
```

**Quote Adjustment**:
```
When long YES (positive skew):
- Lower YES bid (discourage buying more)
- Tighten NO bid (encourage NO purchases)

When long NO (negative skew):
- Lower NO bid
- Tighten YES bid
```

### 8.3 Capital Allocation

For market-neutral strategy:
```
Position_Size_YES = Position_Size_NO (target)
Max_Single_Market = 10% of portfolio
Capital_Per_Side = Total_Capital / (2 * Number_of_Markets)
```

---

## 9. Fee Structure Impact

### 9.1 Current Fees

| Platform | Fee Type | Amount |
|----------|----------|--------|
| Polymarket International | Net winnings | 2% |
| Polymarket US (upcoming) | Per contract | 0.01% |
| Kalshi | Taker fee | ~0.7-1.2% |

### 9.2 Arbitrage Viability After Fees

**Polymarket International**:
```
Minimum spread for profit: ~2.5-3%
Example:
- Total cost: $0.97
- Gross profit: $0.03 (3%)
- Fee on winning: $0.01 (2% of ~$0.50)
- Net profit: $0.02 (2%)
```

**Polymarket US**:
```
Minimum spread for profit: ~0.02%
Nearly all spreads become viable
Competitive advantage shifts to speed
```

---

## 10. Implementation Recommendations

### 10.1 For Market-Neutral Arbitrage

1. **Capital**: Start with $5,000-10,000 minimum
2. **Markets**: Focus on high-volume, short-duration (15-min, 1-hour)
3. **Threshold**: TARGET_PAIR_COST = 0.990 (1% minimum spread)
4. **Position Size**: 5-10 shares per side initially
5. **Automation**: Required (opportunities last seconds)

### 10.2 For Market Making

1. **Spread**: 0.5-2% for liquid markets, 5-10% for illiquid
2. **Inventory Limit**: Max 30% skew
3. **Markets**: 10+ simultaneously for diversification
4. **Quote Refresh**: Sub-second (500ms cycles)

### 10.3 Risk Management

```
Hard Rules:
- Max 10% capital per market
- Max 1.3 inventory imbalance
- Daily position merge to free capital
- Stop-loss at 5% portfolio drawdown
```

---

## Open Questions

1. **Latency requirements**: Exact node proximity needed for consistent execution?
2. **Slippage modeling**: How to account for order book depth in sizing?
3. **Regulatory status**: Will Polymarket US disrupt current arbitrage economics?
4. **Bot competition**: Are returns degrading as more automation enters?

---

## Sources

### Primary Research
- [Cornell University Polymarket Arbitrage Study (arXiv 2508.03474)](https://arxiv.org/abs/2508.03474)
- [Kelly Criterion for Prediction Markets (arXiv 2412.14144)](https://arxiv.org/html/2412.14144v1)

### Strategy Analysis
- [ChainCatcher: Silent Profits Through Arbitrage](https://www.chaincatcher.com/en/article/2212288)
- [Polymarket Arbitrage Guide - PolyTrack](https://www.polytrackhq.app/blog/polymarket-arbitrage-guide)
- [Polymarket Market Making Guide - PolyTrack](https://www.polytrackhq.app/blog/polymarket-market-making-guide)
- [How Polymarket Bots Generate Millions - InvestX](https://investx.fr/en/crypto-news/unveiling-polymarket-bots-how-they-generate-millions-through-arbitrage/)
- [BeInCrypto: Arbitrage Traders Turn Polymarket Into Precision Profit Engine](https://beincrypto.com/polymarket-arbitrage-risk-free-profit/)
- [QuantPedia: Systematic Edges in Prediction Markets](https://quantpedia.com/systematic-edges-in-prediction-markets/)

### Insider Trading Analysis
- [Odaily: Strategy Analysis for High Win Rates](https://www.odaily.news/en/post/5206875)
- [KuCoin: Identifying Insiders on Polymarket](https://www.kucoin.com/news/flash/how-to-identify-insiders-on-polymarket-for-high-win-rates)

### Technical Documentation
- [Polymarket CLOB Documentation](https://docs.polymarket.com/developers/CLOB/introduction)
- [Polymarket Trading Fees](https://docs.polymarket.com/polymarket-learn/trading/fees)

### GitHub Repositories
- [Polymarket/agents (Official)](https://github.com/Polymarket/agents)
- [btc-polymarket-bot](https://github.com/Jonmaa/btc-polymarket-bot)
- [poly-maker](https://github.com/warproxxx/poly-maker)
- [polymarket-market-maker-bot](https://github.com/lorine93s/polymarket-market-maker-bot)
- [Polymarket-Kalshi-Arbitrage-bot](https://github.com/CarlosIbCu/polymarket-kalshi-btc-arbitrage-bot)

### Analytics Platforms
- [PolymarketAnalytics.com](https://polymarketanalytics.com/)
- [Hashdive.com](https://hashdive.com)

### Mathematical Foundations
- [Kelly Criterion - Wikipedia](https://en.wikipedia.org/wiki/Kelly_criterion)
- [Fractional Kelly Analysis - Matthew Downey](https://matthewdowney.github.io/uncertainty-kelly-criterion-optimal-bet-size.html)
- [Avellaneda-Stoikov Market Making Model (Stanford)](https://stanford.edu/class/msande448/2018/Final/Reports/gr5.pdf)
