# Reverse Engineering gabagool22 Polymarket Strategy

**Date**: 2025-12-20 (UPDATED with extended data)
**Trader**: gabagool22 (Grown-Cantaloupe)
**Wallet**: `0x6031b6eed1c97e853c6e0f03ad3ce3529351f96d`
**Data**:
- Original: 41,000 trades across 6 markets
- Extended: 8,445 trades across 28 markets (3.2 hours)
- Orderbook snapshots: 12 markets with full depth

---

## TL;DR

**gabagool22 использует PASSIVE LIMIT ORDER ARBITRAGE:**
- Ставит LIMIT BUY orders на bid levels (НЕ покупает по asks!)
- Покупает ОБЕ стороны (Up и Down) когда sellers hit его orders
- Combined cost ~$0.97 (при asks $0.99+$0.99 = $1.98!)
- **Реальный капитал: ~$7,500** (не $100k!)
- **Net profit: ~$83/час после fees** (~$2k/день при 24/7)
- ROI: ~0.6% на rotated capital, но 26%/день на starting capital

---

## 0. КРИТИЧЕСКОЕ ОБНОВЛЕНИЕ: Extended Data Analysis

### Реальная экономика (из 3.2 часов данных):

```
Max concurrent capital:     $7,614 (его реальный размер!)
Total capital rotated:      $45,509 за 3.2 часа
Capital turnover:           6.1x

Gross profit:               $619.53
Fees (2% on winning):       $353.02 (57% от gross!)
NET PROFIT:                 $266.51

Hourly net:                 $83.28
Daily net (24h):            $1,998.81
Monthly net (24/7):         $59,964
```

### КЛЮЧЕВОЕ ОТКРЫТИЕ: Passive Limit Orders

Orderbook analysis показал:
- **Best asks**: $0.99 UP + $0.99 DOWN = $1.98 (НЕТ арбитража на asks!)
- **Best bids**: $0.55 UP + $0.44 DOWN = $0.99 (ЕСТЬ арбитраж на bids!)

**Он НЕ покупает по asks!** Он ставит limit buy orders на bid levels и ждёт пока impatient sellers продают в него.

```
Orderbook at market middle:

UP ASKS (дорого):    $0.99 x 3,788 shares
UP BIDS (дёшево):    $0.55 x 13, $0.54 x 235, $0.53 x 321...

DOWN ASKS (дорого):  $0.99 x 3,758 shares
DOWN BIDS (дёшево):  $0.44 x 63, $0.43 x 143, $0.42 x 298...

Его fills:
- UP:   avg $0.6257 (between bid $0.55 and ask $0.99)
- DOWN: avg $0.3471 (BETTER than best bid $0.44!)
- Combined: $0.9727 = 2.73% gross profit
```

### Timing Pattern:

```
Entry:    +20 seconds from market open (почти сразу!)
Exit:     -48 seconds before market close
Duration: Активен весь 15-мин период
Balance:  Постоянно держит ~1:1 ratio
```

---

## 1. Доказательство: Это НЕ Prediction

### Статистика из данных:
```
Outcomes: Down: 21,068 | Up: 19,932
Sides: BUY: 41,000 (100% покупки)
```

Если бы это была prediction стратегия:
- Трейдер выбирал бы ОДНУ сторону (Up ИЛИ Down)
- Соотношение было бы ~100% на одну сторону

**Факт**: Он покупает ОБЕ стороны примерно 50/50 → это АРБИТРАЖ.

---

## 2. Механика Spread Arbitrage

### Polymarket Binary Markets:
- YES + NO outcomes = один из них ОБЯЗАТЕЛЬНО выиграет
- Выигравшая позиция платит $1.00

### Арбитражное условие:
```
IF (Price_UP + Price_DOWN) < $1.00
THEN profit_per_pair = $1.00 - (Price_UP + Price_DOWN)
```

### Реальные данные из трейдов:

| Market | Avg UP | Avg DOWN | Combined | Profit % |
|--------|--------|----------|----------|----------|
| btc-updown-15m-1766089800 | $0.6484 | $0.3268 | $0.9752 | **2.48%** |
| eth-updown-15m-1766089800 | $0.5886 | $0.3803 | $0.9690 | **3.10%** |
| bitcoin-up-or-down-december-18-3pm-et | $0.9369 | $0.0558 | $0.9927 | 0.73% |
| eth-updown-15m-1766090700 | $0.3934 | $0.5748 | $0.9682 | **3.18%** |

### Общий P&L:
```
Total Arbitrage Profit: $5,417.68
Total Capital Deployed: $218,059.25
ROI: 2.48%
```

---

## 3. Алгоритм Входа

### Timing Pattern:
```
Market Duration: 15 minutes (900 seconds)
Entry Start: +7.5 minutes (459s after market open)
Entry End: -11 seconds before close
Trading Window: ~7 minutes (430s)
```

**Почему ждёт 7.5 минут?**
- Ликвидность накапливается в orderbook
- Цены стабилизируются после начальной волатильности
- Spread сужается → лучшие цены

### Entry Phases (68 фаз за 7 минут):
```
Phase 1: UP    | 550 shares
Phase 2: DOWN | 391 shares
Phase 3: UP    | 95 shares
...
Phase 68: ...
```

Быстро переключается между UP/DOWN чтобы:
1. Ловить лучшие цены на каждой стороне
2. Поддерживать баланс ~1:1

---

## 4. Position Sizing Model

### Balance Management:
```
Max Imbalance Ratio: 1.3 (из визуализации)
Target Balance: 1.0 (50% UP / 50% DOWN)
```

### Timing Analysis (30-sec buckets):
```
+7:30:  Balance 1.57 (UP heavy)
+8:00:  Balance 1.81 (UP heavy)
+8:30:  Balance 0.66 (DOWN heavy) ← ребалансировка
+9:00:  Balance 0.88
+9:30:  Balance 1.58
+10:00: Balance 0.85
+11:30: Balance 1.00 ← perfect balance
```

**Паттерн**: Агрессивно набирает одну сторону когда цена хорошая, потом ребалансирует.

### Size vs Combined Price:
```
Combined < $0.95:   avg size 4,756 shares ← БОЛЬШЕ
Combined $0.95-$1:  avg size 2,936 shares
Combined >= $1.00:  avg size 5,217 shares
```

**Логика**: Чем ниже combined price (больший арбитраж), тем агрессивнее набирает.

---

## 5. Execution Infrastructure

### Transaction Analysis:
```
Unique Transactions: 254
Trades per TX: ~96 fills average
Multi-fill TXs: 235 (92%)
Mixed UP+DOWN in same TX: 0 ← НЕ атомарный хедж
```

**Вывод**: Использует market orders, hitting existing liquidity.

### Speed Requirements:
```
Trades per second: avg 116, max 1,360
Total execution: 41,000 trades / 7 min ≈ 98 trades/sec sustained
```

**Требования к инфраструктуре**:
- Low-latency connection to Polymarket CLOB
- Pre-signed orders (EIP-712)
- Likely dedicated server near Polymarket infrastructure
- WebSocket for real-time orderbook monitoring

---

## 6. Математическая Модель

### Core Algorithm (псевдокод):

```python
def calculate_position(orderbook_yes, orderbook_no, current_balance):
    """
    Determine optimal position given current orderbook state
    """
    # Calculate best available prices
    best_yes_ask = get_best_ask(orderbook_yes)
    best_no_ask = get_best_ask(orderbook_no)

    combined = best_yes_ask + best_no_ask

    # Only trade if arbitrage exists
    if combined >= 1.0:
        return None

    # Calculate profit margin
    profit_margin = 1.0 - combined

    # Size based on:
    # 1. Available liquidity at good prices
    # 2. Current balance (maintain < 1.3 ratio)
    # 3. Profit margin (more aggressive at better margins)

    max_size_from_liquidity = min(
        get_depth(orderbook_yes, best_yes_ask + 0.02),
        get_depth(orderbook_no, best_no_ask + 0.02)
    )

    # Balance constraint
    if current_balance['yes'] / current_balance['no'] > 1.2:
        side = 'no'  # Need more NO
    elif current_balance['no'] / current_balance['yes'] > 1.2:
        side = 'yes'  # Need more YES
    else:
        side = 'both'  # Balanced, take both

    return {
        'side': side,
        'size': max_size_from_liquidity,
        'expected_profit': max_size_from_liquidity * profit_margin
    }
```

### Fee Consideration:
```
Polymarket fee: 2% on WINNING positions
Actual profit = profit_margin - (0.02 * winning_side_cost)

Example:
- Buy 1000 UP @ $0.65 = $650
- Buy 1000 DOWN @ $0.33 = $330
- Total cost: $980
- Winner pays: $1000
- Gross profit: $20 (2.04%)
- Fee on winner (~$650): $13
- Net profit: $7 (0.71%)
```

**Важно**: При 2% fee, нужен combined < $0.98 чтобы быть в профите после fees.

---

## 7. Почему 100% Winrate

### Это НЕ предсказание направления!

**Механика гарантированного профита:**
1. Покупает 1000 UP за $650
2. Покупает 1000 DOWN за $330
3. Total investment: $980
4. Outcome:
   - Если BTC идёт вверх: UP выигрывает → получает $1000
   - Если BTC идёт вниз: DOWN выигрывает → получает $1000
5. ЛЮБОЙ исход = $1000 возврат
6. Profit = $1000 - $980 = $20 (минус fees)

**100% winrate потому что обе стороны покрыты!**

---

## 8. Реплицирование Стратегии

### Необходимые компоненты:

1. **Data Feed**:
   - WebSocket к Polymarket CLOB
   - Мониторинг orderbooks обоих outcomes
   - Sub-second latency

2. **Signal Detection**:
   ```
   IF best_ask_yes + best_ask_no < 0.98 THEN signal = TRUE
   ```

3. **Execution Engine**:
   - Pre-signed EIP-712 orders
   - Parallel order submission
   - Balance tracking

4. **Risk Management**:
   - Max position per market
   - Imbalance limits (1.3x)
   - Fee accounting

### Примерный код инициализации:

```python
from py_clob_client import ClobClient

client = ClobClient(
    host="https://clob.polymarket.com",
    key=PRIVATE_KEY,
    chain_id=137  # Polygon
)

# Monitor 15-min BTC markets
while True:
    # Get current books
    yes_book = client.get_order_book(token_id=YES_TOKEN)
    no_book = client.get_order_book(token_id=NO_TOKEN)

    best_yes = float(yes_book['asks'][0]['price'])
    best_no = float(no_book['asks'][0]['price'])

    if best_yes + best_no < 0.98:
        # Execute arbitrage
        execute_balanced_buy(yes_book, no_book)
```

---

## 9. Риски и Ограничения

### Execution Risk:
- Цены могут измениться пока исполняешь
- Нет атомарного исполнения обеих сторон
- Конкуренция с другими арбитражёрами

### Liquidity Risk:
- Не всегда есть depth по хорошим ценам
- Крупные позиции двигают цену

### Fee Risk:
- 2% fee съедает большую часть профита
- Нужен spread > 2% чтобы быть в плюсе

### Competition:
- Много людей знают про эту стратегию
- Спреды сужаются со временем
- Нужна лучшая инфраструктура чтобы конкурировать

---

## 10. Выводы

### Стратегия gabagool22:
1. **Тип**: Pure spread arbitrage (не prediction)
2. **Edge**: Находит моменты когда YES + NO < $1.00
3. **Execution**: ~100 trades/sec, dedicated infrastructure
4. **Risk**: Zero directional risk (both sides covered)
5. **Profit**: ~2.5% per market (before fees), ~0.7% after fees
6. **Scale**: $218k deployed за 16 минут → ~$5.4k profit

### Для репликации нужно:
1. Low-latency connection к Polymarket
2. Automated orderbook monitoring
3. Fast execution engine
4. Значительный капитал (profit в % маленький)
5. Готовность конкурировать с другими ботами

### Альтернативные подходы:
1. **Front-running**: Мониторить mempool на Polygon, копировать его сделки
2. **Co-location**: Сервер рядом с Polymarket для latency edge
3. **Bigger fish**: Найти другие неэффективные маркеты

---

## Sources

- Polymarket CLOB API: https://docs.polymarket.com/developers/CLOB/introduction
- py-clob-client: https://github.com/Polymarket/py-clob-client
- Данные трейдов: user_trades.json (41,000 trades)
- Визуализация: image.png (Inventory Imbalance Analysis)
