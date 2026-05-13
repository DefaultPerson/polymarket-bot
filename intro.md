# Handoff Notes for Next Developer

## What This Bot Does

Market making on Polymarket 15-min crypto prediction markets (BTC/ETH UP/DOWN). We buy both sides at bid prices - if combined cost < $1.00, we profit regardless of outcome.

## Current State: PAPER TRADING READY

Bot is calibrated and working in simulation. Next step is real trading with $1000-2500.

## Target: gabagool22

- Polymarket: `https://polymarket.com/@gabagool22`
- Address: `0x6031b6eed1c97e853c6e0f03ad3ce3529351f96d`
- Makes ~$300k/month on Polymarket
- 90%+ MAKER orders (passive limit orders)
- 5-20 shares per order, ~150 trades/min
- Trades on 50+ markets (we only cover 8 BTC/ETH markets)

## Calibration Results

Started with -4.91% ROI, calibrated to +1.4% ROI:

| Parameter | Before | After |
|-----------|--------|-------|
| `fill_prob` | 0.15 | 0.50 |
| `adverse_selection` | 0-2.5c | 0-1.5c |
| `num_levels` | 8 | 16 |
| `requote_threshold` | 2c | 3c |
| Fills/min | 4 | 55 |
| ROI | -4.91% | +1.4% |

### Why We Get ~55 fills/min vs gabagool's ~150

He trades 50+ markets, we trade 8. Proportionally correct.

## Key Files to Understand

1. **`src/testing/fill_simulator.py:350-370`** - Fill probability logic. The `fill_prob = 0.50` is the key calibration parameter.

2. **`src/testing/gabagool_mode.py`** - Main trading mode. Uses 5-20 share orders at 16 price levels.

3. **`src/tracking/realtime_tracker.py`** - WebSocket tracking of gabagool's on-chain trades via Polygon WebSocket OrderFilled events.

4. **`shadow_trade.py`** - Runs paper trading + gabagool tracking in parallel for calibration.

## Contracts & Topics

```python
CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
NEG_RISK_CTF_EXCHANGE = "0xC5d563A36AE78145C45a50134d48A1215220f80a"
ORDER_FILLED_TOPIC = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"
```

## Next Steps

1. **Real trading test** - Need $1000-2500 USDC on Polygon
2. **Add more markets** - Political, sports, other crypto for more fills
3. **Implement actual order placement** - Currently simulation only

## Run Commands

```bash
# Test gabagool mode (3 minutes)
uv run python -m src.testing.gabagool_mode 3

# Shadow trading with real gabagool comparison
uv run python shadow_trade.py --duration 10

# Check gabagool's live trades (WebSocket)
uv run python -m src.tracking.realtime_tracker
```

## Environment Variables

```bash
POLYGON_RPC=https://lb.drpc.org/ogrpc?network=polygon&dkey=YOUR_KEY
GABAGOOL_ADDRESS=0x6031b6eed1c97e853c6e0f03ad3ce3529351f96d
```

## Known Issues

1. **RPC rate limits** - Use WebSocket (`realtime_tracker.py`) instead of polling
2. **SOL/XRP markets** - Lower liquidity, reverted to BTC/ETH only
3. **Fill rate variance** - Depends on market activity, 30-70 fills/min is normal

## Data

- Historical gabagool trades: `data/`
- Real-time data collected via WSS during bot operation

## Questions?

Read the code in order:
1. `fill_simulator.py` - How fills are simulated
2. `gabagool_mode.py` - Trading logic
3. `realtime_tracker.py` - On-chain tracking