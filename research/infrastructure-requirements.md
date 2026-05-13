# Infrastructure Requirements: Polymarket Limit Order Arbitrage

**Date**: 2025-12-20
**Target**: Replicate gabagool22 strategy
**Budget Focus**: Minimum viable vs optimal

---

## TL;DR

| Component | Minimum | Optimal | Cost/month |
|-----------|---------|---------|------------|
| VPS | 2 vCPU, 4GB RAM | 4 vCPU, 8GB | $20-100 |
| Location | US East (Virginia) | Same DC as Polymarket | +$50 |
| RPC | Free tier | QuickNode Pro | $0-50 |
| **Total** | **~$20/mo** | **~$200/mo** | |

**Key Insight**: Polymarket uses Cloudflare + off-chain CLOB. Latency to `clob.polymarket.com` matters more than Polygon RPC latency.

---

## 1. Rate Limits (Critical!)

### Polymarket CLOB API Limits

| Endpoint | Burst (10s) | Sustained | Per Second |
|----------|-------------|-----------|------------|
| POST /order | 3,500 | 36,000/10min | **60/s** |
| DELETE /order | 3,000 | 30,000/10min | **50/s** |
| POST /orders (batch) | 1,000 | 15,000/10min | **25/s** |
| /book, /price | 1,500/10s | - | **150/s** |

**Вывод**: 60 orders/sec достаточно для стратегии (gabagool делает ~10-20 orders/sec).

### Rate Limit Enforcement
- Uses **Cloudflare throttling** (not hard reject)
- Requests slow down, not fail
- No authentication tiers - same limits for all

---

## 2. Latency Requirements

### From Orderbook Analysis

```
Orderbook update frequency:
  - 85.9% updates arrive <10ms apart
  - Average gap: 178ms
  - Median gap: 0ms (burst updates)

Fill gaps:
  - Min: 0ms (same second)
  - Avg: 1,127ms
  - Max: 30,000ms
```

### Target Latencies

| Operation | Target | Acceptable | Notes |
|-----------|--------|------------|-------|
| Order placement | <50ms | <200ms | Queue priority |
| Order cancel | <100ms | <300ms | Risk management |
| Book subscription | <10ms | <50ms | WebSocket only |
| Market data | <100ms | <500ms | REST polling |

### Why Latency Matters

```
Queue priority = FIFO (first in, first out)

Scenario:
- Best bid: $0.55 with 200 shares queued
- You place order at $0.55
- You're #201 in queue
- Need 200 shares of sells before your fill

Faster placement = earlier queue position = more fills
```

---

## 3. Server Requirements

### Minimum Viable Setup (~$20/mo)

```
Provider: Vultr, DigitalOcean, Linode
Location: New York or Virginia (US East)
Specs:
  - 2 vCPU
  - 4 GB RAM
  - 80 GB SSD
  - 2 TB bandwidth

Est. latency to Polymarket: 20-50ms
```

### Optimal Setup (~$100-200/mo)

```
Provider: AWS EC2, Vultr High Frequency
Location: us-east-1 (Virginia)
Specs:
  - 4 vCPU (high frequency)
  - 8 GB RAM
  - NVMe SSD
  - Dedicated bandwidth

Est. latency to Polymarket: 5-20ms
```

### Premium Setup (if profitable)

```
Provider: Equinix Metal, AWS Direct Connect
Location: Ashburn, VA (major IX)
Specs:
  - Bare metal
  - 10 Gbps dedicated
  - Direct peering

Est. latency: <5ms
Cost: $500-2000/mo
```

---

## 4. Network Architecture

### Polymarket Infrastructure

```
┌─────────────────┐
│   Your Bot      │
└────────┬────────┘
         │ HTTPS/WSS
         ▼
┌─────────────────┐
│   Cloudflare    │ ◄── Rate limiting here
│   (CDN/WAF)     │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ clob.polymarket │ ◄── CLOB matching engine
│     .com        │     (NOT on-chain!)
└────────┬────────┘
         │ Settlement only
         ▼
┌─────────────────┐
│    Polygon      │ ◄── On-chain settlement
│   Blockchain    │     (after market close)
└─────────────────┘
```

**Key Insight**:
- Order matching is OFF-CHAIN (fast!)
- Only settlement is on-chain
- Latency to Cloudflare edge > latency to Polygon

### Recommended Connections

```python
# WebSocket for real-time data (critical)
wss://ws-subscriptions-clob.polymarket.com/ws/market

# REST for orders (use sparingly)
https://clob.polymarket.com

# Polygon RPC (only for wallet/settlement)
https://polygon-mainnet.g.alchemy.com/v2/YOUR_KEY
```

---

## 5. RPC Provider Comparison

### For Polygon (Settlement Only)

| Provider | Latency | Free Tier | Paid |
|----------|---------|-----------|------|
| Alchemy | 39-50ms | 300M CU/mo | $49/mo |
| QuickNode | 26-86ms | Limited | $49/mo |
| Infura | 50-100ms | 100k/day | $50/mo |
| DRPC | 30-60ms | 25M/mo | $29/mo |
| Public RPCs | 100-500ms | Unlimited | Free |

**Recommendation**:
- Start with free Alchemy (enough for settlement)
- Only upgrade if settlement becomes bottleneck

---

## 6. Software Stack

### Required Components

```
1. WebSocket Client
   - Real-time orderbook subscription
   - Low-level async (asyncio, tokio)

2. Order Manager
   - Queue tracking
   - Balance management
   - Rate limit handling

3. Strategy Engine
   - Spread calculation
   - Position sizing
   - Entry/exit logic

4. Wallet Manager
   - Polygon wallet
   - USDC balance tracking
   - Position merging
```

### Recommended Languages

| Language | Latency | Dev Speed | Libraries |
|----------|---------|-----------|-----------|
| **Python** | Medium | Fast | py-clob-client |
| Rust | Lowest | Slow | Custom |
| Go | Low | Medium | Custom |
| Node.js | Medium | Fast | Custom |

**Start with Python** (official client), optimize later if needed.

---

## 7. Cost Breakdown

### Minimum Viable ($20-50/mo)

```
VPS (Vultr 2CPU/4GB):     $20/mo
Domain + SSL:              $0 (not needed)
Polygon RPC:               $0 (free tier)
Monitoring:                $0 (basic logging)
─────────────────────────────────
Total:                     $20/mo
```

### Recommended ($100-150/mo)

```
VPS (AWS t3.medium):       $50/mo
Polygon RPC (Alchemy):     $49/mo
Monitoring (Grafana):      $0 (self-hosted)
Alerts (PagerDuty free):   $0
Backup VPS:                $20/mo
─────────────────────────────────
Total:                     $119/mo
```

### Professional ($300-500/mo)

```
VPS (Dedicated/Metal):     $200/mo
Polygon RPC (Pro):         $99/mo
Monitoring Stack:          $50/mo
Redundancy:                $100/mo
─────────────────────────────────
Total:                     $449/mo
```

---

## 8. Latency Optimization Checklist

### Quick Wins (Free)

- [ ] Use WebSocket instead of REST polling
- [ ] Enable TCP keepalive
- [ ] Use connection pooling
- [ ] Batch orders where possible
- [ ] Pre-sign orders (EIP-712)

### Medium Effort ($50-100)

- [ ] Deploy to US East region
- [ ] Use high-frequency VPS
- [ ] Optimize DNS resolution
- [ ] Enable HTTP/2

### Advanced ($200+)

- [ ] Colocate near Cloudflare edge
- [ ] Direct peering agreements
- [ ] Custom TCP tuning
- [ ] Bare metal servers

---

## 9. Realistic Expectations

### Based on gabagool22 Data

```
His performance:
  - ~100 fills/minute average
  - 739 fills per market
  - $3,500 capital per market
  - ~2.7% gross profit per market

Infrastructure likely:
  - Simple VPS ($20-50/mo)
  - Python bot
  - Basic monitoring
  - 24/7 uptime

NOT needed:
  - Colocation
  - Bare metal
  - Sub-ms latency
  - Expensive RPC
```

### Why Simple Setup Works

```
This is NOT HFT in traditional sense:
- Markets last 15 minutes (not milliseconds)
- Queue position matters, but seconds not microseconds
- Competition is limited (niche market)
- Profit comes from PATIENCE not SPEED

Key edge:
1. Being active when others aren't (24/7)
2. Consistent execution (no missed markets)
3. Good price discovery (monitoring both sides)
4. Capital efficiency (quick position merging)
```

---

## 10. Getting Started

### Day 1: Setup ($20)

```bash
# 1. Spin up Vultr VPS (New York)
# 2. Install Python 3.11+
pip install py-clob-client websockets

# 3. Get Polymarket API key
# (Follow docs.polymarket.com)

# 4. Get free Alchemy key
# (For Polygon settlement)

# 5. Fund wallet with USDC on Polygon
# Start with $100-500 for testing
```

### Week 1: Paper Trading

```python
# Monitor orderbooks
# Track theoretical fills
# Calculate theoretical P&L
# NO real orders yet
```

### Week 2-4: Live Testing

```python
# Start with $500 capital
# Single market at a time
# Verify fill rates match theory
# Monitor slippage
```

### Month 2+: Scale Up

```python
# Increase to $5,000+
# Run multiple markets
# Add redundancy
# Optimize based on data
```

---

## Sources

- [Polymarket Rate Limits](https://docs.polymarket.com/quickstart/introduction/rate-limits)
- [py-clob-client](https://github.com/Polymarket/py-clob-client)
- [Alchemy vs QuickNode](https://www.alchemy.com/overviews/alchemy-vs-quicknode)
- [QuickNode Latency Benchmarks](https://blog.quicknode.com/justifying-quick-in-quicknode-response-time-comparison-of-various-blockchain-node-providers/)
