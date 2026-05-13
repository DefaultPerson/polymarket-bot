#!/usr/bin/env python3
"""
Analyze gabagool22's trading to find which markets he trades.

Uses Polymarket profile API and gamma API.
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import httpx
from rich.console import Console
from rich.table import Table

sys.path.insert(0, str(Path(__file__).parent))

console = Console()

GABAGOOL_ADDRESS = "0x6031b6eed1c97e853c6e0f03ad3ce3529351f96d"


async def fetch_gabagool_activity() -> dict:
    """Fetch gabagool's activity from Polymarket profile API."""
    # Try to get profile info
    profile_url = f"https://polymarket.com/api/profile/{GABAGOOL_ADDRESS}"

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            # Try direct profile API
            resp = await client.get(profile_url)
            if resp.status_code == 200:
                return resp.json()
        except Exception as e:
            console.print(f"[dim]Profile API error: {e}[/]")

    return {}


async def fetch_all_15min_markets() -> list[dict]:
    """Fetch all active 15-min crypto markets."""
    markets = []

    async with httpx.AsyncClient(timeout=30) as client:
        # BTC 15-min markets
        btc_url = "https://gamma-api.polymarket.com/markets?tag=btc-15-minute&active=true&closed=false"
        try:
            resp = await client.get(btc_url)
            if resp.status_code == 200:
                markets.extend(resp.json())
        except Exception as e:
            console.print(f"[dim]BTC API error: {e}[/]")

        # ETH 15-min markets
        eth_url = "https://gamma-api.polymarket.com/markets?tag=eth-15-minute&active=true&closed=false"
        try:
            resp = await client.get(eth_url)
            if resp.status_code == 200:
                markets.extend(resp.json())
        except Exception as e:
            console.print(f"[dim]ETH API error: {e}[/]")

        # SOL, DOGE, etc. 15-min markets
        for tag in ["sol-15-minute", "doge-15-minute", "xrp-15-minute"]:
            url = f"https://gamma-api.polymarket.com/markets?tag={tag}&active=true&closed=false"
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    if data:
                        markets.extend(data)
            except Exception:
                pass

    return markets


async def fetch_market_orderbook(token_id: str) -> dict:
    """Fetch orderbook for a token."""
    url = f"https://clob.polymarket.com/book?token_id={token_id}"

    async with httpx.AsyncClient(timeout=10) as client:
        try:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
    return {}


async def analyze_markets() -> None:
    """Analyze all 15-min markets to find which ones are active."""
    console.print("\n[bold cyan]Analyzing 15-minute Crypto Markets[/]\n")

    # Fetch all active 15-min markets
    markets = await fetch_all_15min_markets()
    console.print(f"[green]Found {len(markets)} active 15-min markets[/]\n")

    if not markets:
        console.print("[red]No markets found[/]")
        return

    # Group by crypto type
    by_crypto: dict[str, list] = defaultdict(list)
    for market in markets:
        question = market.get("question", "").lower()
        if "btc" in question or "bitcoin" in question:
            by_crypto["BTC"].append(market)
        elif "eth" in question or "ethereum" in question:
            by_crypto["ETH"].append(market)
        elif "sol" in question:
            by_crypto["SOL"].append(market)
        elif "doge" in question:
            by_crypto["DOGE"].append(market)
        else:
            by_crypto["Other"].append(market)

    # Display counts
    console.print("[bold]Market counts by crypto:[/]")
    for crypto, mlist in sorted(by_crypto.items(), key=lambda x: -len(x[1])):
        console.print(f"  {crypto}: {len(mlist)} markets")

    # Check orderbook activity for a sample
    console.print("\n[bold]Checking orderbook activity...[/]")

    active_markets = []
    for market in markets[:20]:  # Check first 20
        tokens = market.get("clobTokenIds", [])
        if not tokens:
            continue

        # Check if orderbook has activity
        book = await fetch_market_orderbook(tokens[0])
        bids = book.get("bids", [])
        asks = book.get("asks", [])

        total_liquidity = sum(float(b.get("size", 0)) for b in bids) + sum(float(a.get("size", 0)) for a in asks)

        if total_liquidity > 100:  # At least 100 shares of liquidity
            active_markets.append({
                "market": market,
                "liquidity": total_liquidity,
            })

        await asyncio.sleep(0.1)  # Rate limit

    console.print(f"\n[green]Found {len(active_markets)} markets with active orderbooks[/]")

    # Display active markets
    table = Table(title="Active 15-min Markets")
    table.add_column("#", style="dim")
    table.add_column("Market", style="cyan", max_width=60)
    table.add_column("Liquidity", justify="right")
    table.add_column("Token ID", style="dim", max_width=25)

    for i, item in enumerate(sorted(active_markets, key=lambda x: -x["liquidity"])[:15], 1):
        market = item["market"]
        tokens = market.get("clobTokenIds", ["?"])
        table.add_row(
            str(i),
            market.get("question", "?")[:60],
            f"{item['liquidity']:.0f}",
            f"{tokens[0][:22]}..." if tokens else "?",
        )

    console.print(table)

    # Show configuration snippet
    console.print("\n[bold yellow]To trade these markets, add to rest_api.py:[/]")
    console.print("The bot already tracks all BTC and ETH 15-min markets.")
    console.print("\n[bold]Key insight:[/]")
    console.print("Gabagool likely trades ALL available 15-min markets (BTC, ETH, SOL, DOGE, XRP, etc.)")
    console.print("Our bot currently only tracks BTC + ETH. Adding more cryptos would increase trade volume.")


async def check_gabagool_profile() -> None:
    """Check gabagool's public profile on Polymarket."""
    console.print("\n[bold cyan]Checking Gabagool's Profile[/]\n")

    async with httpx.AsyncClient(timeout=30) as client:
        # Try CLOB API for user info
        url = f"https://clob.polymarket.com/profile/{GABAGOOL_ADDRESS}"
        try:
            resp = await client.get(url)
            console.print(f"CLOB Profile API: {resp.status_code}")
            if resp.status_code == 200:
                data = resp.json()
                console.print(f"Data: {data}")
        except Exception as e:
            console.print(f"Error: {e}")

        # Try gamma API for positions
        url2 = f"https://gamma-api.polymarket.com/users/{GABAGOOL_ADDRESS}/positions"
        try:
            resp = await client.get(url2)
            console.print(f"Gamma Positions API: {resp.status_code}")
            if resp.status_code == 200:
                data = resp.json()
                console.print(f"Positions: {len(data) if isinstance(data, list) else data}")
        except Exception as e:
            console.print(f"Error: {e}")


async def main() -> None:
    """Main analysis."""
    await check_gabagool_profile()
    await analyze_markets()

    console.print("\n" + "=" * 60)
    console.print("[bold]RECOMMENDATION[/]")
    console.print("=" * 60)
    console.print("""
To match gabagool's trading volume, add support for:
1. SOL 15-min markets
2. DOGE 15-min markets
3. XRP 15-min markets
4. Any other crypto 15-min markets

This can be done by updating rest_api.py to fetch more market tags.
    """)


if __name__ == "__main__":
    asyncio.run(main())
