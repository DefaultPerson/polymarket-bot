# Polymarket HFT Infrastructure Requirements

**Date**: 2025-12-20
**Mode**: Technical Research
**Status**: Final

---

## Executive Summary

Polymarket operates a hybrid-decentralized CLOB (Central Limit Order Book) with off-chain order matching and on-chain settlement on Polygon. Competitive arbitrage requires sub-100ms execution latency, WebSocket-based price streaming, and proximity to either Polymarket's Cloudflare-fronted infrastructure or Polygon RPC nodes. The platform uses Cloudflare throttling (not rejection), with rate limits of 3,500 orders/10s burst. Arbitrage traders have extracted over $40 million in profits (April 2024-April 2025), but opportunities last only seconds and are captured almost exclusively by bots. Sports markets have a mandatory 3-second delay on marketable orders. For competitive limit order arbitrage, expect to invest $50-200/month on VPS infrastructure with sub-50ms latency to Polygon nodes and Polymarket endpoints.

---

## 1. Latency Requirements for Queue Position Competition

### Order Matching Mechanics
- **Model**: Price-time priority (FIFO) - oldest order at a price level fills first
- **Architecture**: Off-chain matching engine, on-chain settlement
- **Critical insight**: Standard arbitrage opportunities exist for only seconds and are captured by bots, not humans

### Competitive Latency Thresholds

| Strategy Type | Latency Target | Notes |
|---------------|----------------|-------|
| Cross-platform arbitrage | Sub-millisecond | Top arbitrage bots claim <1ms detection |
| Intra-market arbitrage | Sub-100ms | Polyflare sniper claims sub-100ms |
| Market making | Sub-second | Adequate for spread capture |
| News-based trading | 1-5 seconds | Human-competitive with automation |

### Sports Markets Exception
- **3-second delay** on placement of marketable orders in sports markets
- Order books cleared at game start time
- This creates a different competitive dynamic vs political/crypto markets

---

## 2. Polymarket Server Infrastructure

### Known Infrastructure Details
- **CDN/WAF**: Cloudflare (confirmed via API error responses)
- **API Endpoint**: `https://clob.polymarket.com`
- **WebSocket**: `wss://ws-subscriptions-clob.polymarket.com`
- **RTDS WebSocket**: `wss://ws-live-data.polymarket.com`
- **Blockchain**: Polygon PoS (chain_id = 137)

### Server Location [Speculation]
- **Not officially disclosed**
- Cloudflare masks origin server IPs
- Likely candidates based on industry patterns:
  - AWS us-east-1 (N. Virginia) - most common for US crypto apps
  - AWS eu-west-1 (Ireland) - for EU compliance
- VPS providers recommend Netherlands-based servers for "proximity to Polymarket"

### How to Determine Location
Run traceroute/ping tests from multiple regions:
```bash
traceroute clob.polymarket.com
ping -c 100 clob.polymarket.com
```
Note: Results will show Cloudflare edge locations, not origin

---

## 3. Round-Trip Time for Order Placement

### Expected Latencies

| Component | Latency Range | Notes |
|-----------|---------------|-------|
| Cloudflare edge | 1-20ms | Depends on your location to nearest PoP |
| Origin processing | Unknown | Not publicly documented |
| WebSocket price updates | <50ms | Per Polymarket documentation |
| REST API call | 50-200ms | Higher than WebSocket |
| Polygon tx confirmation | ~2-5 seconds | Post-Heimdall v2 upgrade |

### End-to-End Estimates
- **Optimized setup**: 20-50ms round-trip to CLOB
- **Standard cloud VPS**: 50-150ms round-trip
- **Consumer internet**: 100-300ms round-trip

### VPS Provider Claims
- QuantVPS: "<0.52ms" execution (likely internal processing only)
- TradingFXVPS: "0.3-0.5ms" to co-located brokers

---

## 4. WebSocket vs REST API Latency

### WebSocket Advantages
| Aspect | WebSocket | REST |
|--------|-----------|------|
| Connection | Persistent | Per-request |
| Price updates | Push-based, real-time | Polling required |
| Latency | Lower (no connection overhead) | Higher (HTTP overhead) |
| Rate limit impact | More efficient | Consumes more quota |

### Recommended Approach
1. **Use WebSocket for**: Order book streaming, price monitoring
2. **Use REST for**: Order placement, account queries
3. **Critical**: Never poll REST for prices - use WebSocket channels

### WebSocket Endpoints
- **CLOB WebSocket**: Level 2 order book data, trade execution notifications
- **RTDS**: Broader market data, activity feeds

---

## 5. Polygon Network Latency and Gas Requirements

### Block Time & Finality (Post-Heimdall v2)
- **Target block time**: 1 second (post-Madhugiri hardfork)
- **Transaction finality**: ~5 seconds (down from 90 seconds)
- **Reorg depth cap**: 2 blocks maximum

### Gas Costs (December 2025)

| Transaction Type | Gas Cost (USD) |
|------------------|----------------|
| Simple transfer | $0.0005 - $0.002 |
| Smart contract interaction | $0.01 - $0.10 |
| Complex swap/trade | $0.05 - $0.20 |
| Average gas fee | ~$0.0009 |

### RPC Provider Latency Benchmarks

| Provider | Avg Response Time | US Latency | Notes |
|----------|-------------------|------------|-------|
| QuickNode | 86ms global, 45ms US | 45ms | Self-reported fastest |
| Chainstack | Competitive | Similar | 99.99% uptime SLA |
| Alchemy | 207ms global | 115ms | Reliable under load |
| Ankr | 164ms global | - | Decentralized option |
| Dwellir | Sub-50ms claimed | - | Newer provider |

### Recommendation
- **Production**: QuickNode or Chainstack dedicated nodes
- **Development**: Public endpoints acceptable
- **Cost**: ~$2.45-12/million requests depending on provider

---

## 6. VPS/Server Specifications

### Minimum Viable Setup

| Spec | Requirement | Notes |
|------|-------------|-------|
| CPU | 4+ cores @ 3.5GHz+ | Single-thread performance critical |
| RAM | 8GB minimum, 16GB recommended | For orderbook caching |
| Storage | NVMe SSD | Low I/O latency |
| Network | 100 Mbps minimum, 1 Gbps preferred | WebSocket stability |
| OS | Linux (Ubuntu 22.04 LTS) | Lower overhead than Windows |

### Recommended HFT Configuration

| Spec | Requirement |
|------|-------------|
| CPU | 8+ cores @ 4.3GHz+ (Xeon, EPYC) |
| RAM | 32GB+ |
| Storage | 500GB NVMe |
| Network | 1 Gbps dedicated |
| Uptime SLA | 99.99% |

### Estimated Monthly Costs

| Tier | Config | Monthly Cost |
|------|--------|--------------|
| Entry | 4 vCPU, 8GB RAM, shared | $30-50 |
| Competitive | 8 vCPU, 16GB RAM, dedicated | $80-150 |
| Professional | Bare metal, colocated | $200-500 |
| Enterprise | Multiple regions, failover | $500+ |

---

## 7. Colocation and Hosting Options

### Tier 1: Trading-Optimized VPS

| Provider | Location | Polymarket Relevance | Est. Cost |
|----------|----------|---------------------|-----------|
| QuantVPS | Multiple US/EU | Claims Polymarket optimization | $50-150/mo |
| TradingVPS.io | Netherlands | Recommended for Polymarket | $30-100/mo |
| TradingFXVPS | Equinix NY4/LD4 | Financial-grade | $50-200/mo |

### Tier 2: Major Cloud Providers

| Provider | Best Region | Latency to US East | Est. Cost |
|----------|-------------|-------------------|-----------|
| AWS | us-east-1 (N. Virginia) | <5ms internal | $50-300/mo |
| DigitalOcean | NYC1, NYC3 | 10-30ms | $20-80/mo |
| Vultr | New Jersey | 10-30ms | $20-80/mo |
| Hetzner | Virginia/Ashburn | 20-50ms | $15-50/mo |

### Tier 3: Colocation (Enterprise)

| Facility | Location | Use Case |
|----------|----------|----------|
| Equinix NY5 | Secaucus, NJ | AWS Direct Connect available |
| Equinix NY4 | Secaucus, NJ | Traditional finance trading |
| CoreSite NY1 | New York | Cloud exchange connectivity |

**Note**: True colocation only makes sense at >$10k/month trading volume

---

## 8. Polymarket API Rate Limits

### Rate Limit Architecture
- **Mechanism**: Cloudflare throttling (queuing, not rejection)
- **Behavior**: Requests over limit are delayed, not dropped
- **Burst allowances**: Available on some endpoints
- **Window type**: Sliding window (likely, not officially confirmed)

### Detailed Limits by Endpoint

#### General Limits
| Endpoint Category | Limit | Window |
|-------------------|-------|--------|
| Global | 15,000 requests | 10 seconds |
| OK/Health check | 100 requests | 10 seconds |

#### Data API
| Endpoint | Limit | Window |
|----------|-------|--------|
| General | 1,000 requests | 10 seconds |
| /trades | 200 requests | 10 seconds |
| /positions | 150 requests | 10 seconds |

#### GAMMA API
| Endpoint | Limit | Window |
|----------|-------|--------|
| General | 4,000 requests | 10 seconds |
| /events, /markets | 300 requests | 10 seconds |

#### CLOB API (Trading)
| Endpoint | Burst (10s) | Sustained (10min) |
|----------|-------------|-------------------|
| General | 9,000 | - |
| Market data | 1,500 | - |
| POST /order | 3,500 (500/s burst) | 36,000 (60/s avg) |
| DELETE /order | 3,000 (300/s burst) | 30,000 (50/s avg) |
| DELETE /cancel-all | 250 (25/s burst) | 6,000 (10/s avg) |

### Rate Limit Handling
```python
# Recommended: Exponential backoff on 429
import time

def place_order_with_retry(order, max_retries=3):
    for attempt in range(max_retries):
        response = client.create_order(order)
        if response.status_code == 429:
            wait_time = 2 ** attempt  # 1, 2, 4 seconds
            time.sleep(wait_time)
            continue
        return response
    raise Exception("Rate limit exceeded after retries")
```

### Key Insight
**Rate limits are uniform** - "Rate limits are the same for all users, nobody has priority or increased limits."

---

## 9. Known Latency Benchmarks from Traders/Bots

### Documented Performance Claims

| Source | Claimed Latency | Strategy |
|--------|-----------------|----------|
| Polyflare sniper | Sub-100ms | Order sniping |
| Kalshi-Polymarket arbitrage bot | Sub-millisecond | Cross-platform arb |
| CryptoStruct API | "Several milliseconds advantage" | Data feed |
| Market maker bots | Sub-second | Spread capture |

### Arbitrage Profitability Data (April 2024 - April 2025)

| Metric | Value |
|--------|-------|
| Total arbitrage profits extracted | >$40 million |
| Top 3 wallets profit | $4.2 million (10,200+ bets) |
| Typical trade gain | 1-5% |
| Best documented trade | $59,000 (YES+NO < $0.02 each) |
| Profitable traders (>$1000) | 0.5% of users |
| High-volume traders (>$50k volume) | 1.7% of users |

### Market-Specific Insights
- **Political markets**: Largest arbitrage profits, especially during 2024 US elections
- **Sports markets**: More frequent opportunities, smaller per-trade profits
- **Competition level**: "Maybe one or two other bots providing liquidity" - relatively underdeveloped vs traditional crypto

---

## Implementation Recommendations

### For Limit Order Arbitrage Bot

#### Phase 1: Foundation
1. **VPS**: Start with DigitalOcean/Vultr NYC ($50/mo)
2. **RPC**: QuickNode or Chainstack dedicated Polygon node
3. **API**: WebSocket for prices, REST for orders
4. **Language**: Python (py-clob-client) or Rust (rs-clob-client for lower latency)

#### Phase 2: Optimization
1. **Upgrade VPS**: TradingVPS.io Netherlands or QuantVPS
2. **Add monitoring**: Latency tracking, fill rate analysis
3. **Implement**: Lock-free orderbook caching, SIMD price comparison

#### Phase 3: Scale
1. **Multi-region**: Deploy in US-East and EU for redundancy
2. **Colocation**: Consider Equinix if volume justifies
3. **Custom RPC**: Self-hosted Polygon node for lowest latency

### Critical Success Factors
1. **WebSocket stability** - Handle reconnection gracefully
2. **Rate limit awareness** - Stay under 60 orders/second sustained
3. **Gas management** - Pre-fund accounts, monitor POL balance
4. **Position tracking** - Real-time P&L, risk limits
5. **Edge case handling** - Sports 3-second delay, market resolution

### Expected Infrastructure Costs

| Component | Monthly Cost |
|-----------|--------------|
| VPS (competitive tier) | $80-150 |
| RPC provider | $50-100 |
| Monitoring/logging | $20-50 |
| Gas fees (active trading) | $10-50 |
| **Total** | **$160-350** |

---

## Open Questions for Further Research

1. **Exact server location**: Need to run distributed latency tests post-Cloudflare
2. **Order matching priority**: Is there any advantage beyond FIFO within same millisecond?
3. **Cloudflare edge selection**: Can we force specific PoP for lower latency?
4. **Rate limit reset behavior**: Fixed-window or sliding-window confirmed?
5. **Polygon node proximity**: Does self-hosted node in same datacenter help vs. premium RPC?

---

## Sources

### Polymarket Official
- [Polymarket Rate Limits Documentation](https://docs.polymarket.com/quickstart/introduction/rate-limits)
- [CLOB Introduction](https://docs.polymarket.com/developers/CLOB/introduction)
- [Limit Orders Documentation](https://docs.polymarket.com/polymarket-learn/trading/limit-orders)
- [Polymarket Status Page](https://status.polymarket.com/)

### Technical Resources
- [py-clob-client GitHub](https://github.com/Polymarket/py-clob-client)
- [rs-clob-client (Rust)](https://github.com/Polymarket/rs-clob-client)
- [poly-market-maker](https://github.com/Polymarket/poly-market-maker)
- [Polymarket Spike Bot v1](https://github.com/Trust412/Polymarket-spike-bot-v1)

### Trading Infrastructure
- [QuantVPS Polymarket VPS](https://www.quantvps.com/polymarket-vps)
- [Equinix NY5 Data Center](https://www.equinix.com/data-centers/americas-colocation/united-states-colocation/new-york-data-centers/ny5)
- [AWS Local Zones NYC](https://aws.amazon.com/blogs/industries/new-aws-local-zones-deliver-lower-latency-in-chicago-and-new-york-city/)

### Performance & Benchmarks
- [QuickNode Response Time Comparison](https://blog.quicknode.com/justifying-quick-in-quicknode-response-time-comparison-of-various-blockchain-node-providers/)
- [Chainstack Provider Comparison](https://chainstack.com/alchemy-vs-quicknode-end-to-end-comparison-chainstack/)
- [Polygon Gas Estimator](https://www.blocknative.com/gas-estimator/polygon)

### Arbitrage Analysis
- [DL News: $40M Arbitrage Report](https://www.dlnews.com/articles/markets/polymarket-users-lost-millions-of-dollars-to-bot-like-bettors-over-the-past-year/)
- [PolyTrack Arbitrage Guide](https://www.polytrackhq.app/blog/polymarket-arbitrage-bot-guide)
- [Polyflare Sniper](https://polyflare.org/)
- [Kalshi-Polymarket Arbitrage Bot](https://github.com/terauss/Polymarket-Kalshi-Arbitrage-bot)

### Polygon Network
- [Polygon Heimdall v2 Upgrade](https://cryptoapis.io/blog/350-polygon-heimdall-v2-hard-fork-advancing-performance-and-finality-on-the-pos-network)
- [Polygon Madhugiri Hardfork](https://polygon.technology/blog/polygon-speeds-up-by-33-with-madhugiri-hardfork)
- [Polygon vs Ethereum Statistics 2025](https://coinlaw.io/polygon-vs-ethereum-statistics/)
