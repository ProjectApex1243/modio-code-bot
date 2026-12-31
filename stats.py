"""Reads the numbers from Monke Roulette's database (Supabase) and adds them up."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import aiohttp

SUPABASE_URL = "https://tmkvqscicjiisdwguhjk.supabase.co"
LIVE = "d59c1bbe-5f32-41c7-b6df-7786c3944b92"  # the live game: rows of the test one are left out
PAGE = 1000  # the most rows Supabase gives at once
ONLINE = timedelta(minutes=5)  # in a room the game asks the server something every two minutes
OWN_CODE = "roulette-room-"  # Room.IdFor in the game: a room with a code of its host's own is called by it
META_KEEPS = 30  # percent
PRICES = json.loads((Path(__file__).parent / "prices.json").read_text(encoding="utf-8"))


async def rows(http: aiohttp.ClientSession, key: str, table: str, url: str = SUPABASE_URL, **query) -> list[dict]:
    """Every row, page after page."""
    # shortcut: fetches all players to count them, move it into a database function past about 50,000 of them
    headers = {"apikey": key}
    if key.startswith("eyJ"):  # the older kind of key goes in both places
        headers["Authorization"] = "Bearer " + key
    found: list[dict] = []
    while True:
        params = {"env": "eq." + LIVE, "limit": str(PAGE), "offset": str(len(found)), **query}
        async with http.get(f"{url}/rest/v1/{table}", params=params, headers=headers) as answer:
            if answer.status >= 300:
                raise RuntimeError(f"Supabase answered {answer.status} for {table}")
            page = await answer.json()
        found += page
        if len(page) < PAGE:
            return found


def count_players(players: list[dict], now: datetime) -> dict:
    """One headset can have several accounts, so headsets come closest to people who downloaded the game."""
    seen = [(p["device"] or p["player"], datetime.fromisoformat(p["first_seen"]), datetime.fromisoformat(p["last_seen"])) for p in players]
    first: dict[str, datetime] = {}
    for who, came, _ in seen:
        first[who] = min(came, first.get(who, came))
    day = now - timedelta(days=1)
    return {
        "online": len({who for who, _, last in seen if last > now - ONLINE}),
        "today": len({who for who, _, last in seen if last > day}),
        "headsets": len(first),
        "new": sum(came > day for came in first.values()),
        "accounts": len(seen),
    }


def add_up(purchases: list[dict], owners: set[str], now: datetime) -> dict:
    """In cents, at the US price of each thing. What the game's owners bought themselves is left out."""
    day = now - timedelta(days=1)
    total = today = sales = unknown = 0
    items: dict[str, list[int]] = {}
    for p in purchases:
        if p["player"] in owners:
            continue
        sales += 1
        if p["sku"] not in PRICES:
            unknown += 1
            continue
        name, cents = PRICES[p["sku"]]
        total += cents
        if datetime.fromisoformat(p["paid_at"]) > day:
            today += cents
        sold = items.setdefault(name, [0, 0])
        sold[0] += 1
        sold[1] += cents
    return {
        "total": total, "today": today, "sales": sales, "unknown": unknown, "own": len(purchases) - sales,
        "yours": total * (100 - META_KEEPS) // 100,
        "best": sorted(((name, n, cents) for name, (n, cents) in items.items()), key=lambda i: -i[2])[:5],
    }


def sort_rooms(passes: list[dict], online: list[dict]) -> list[dict]:
    """Rooms by who is in them, the fullest first. A pass says which room somebody last went into, not that they are still there."""
    names = {p["player"]: p["username"] for p in online}
    found: dict[str, list[str]] = {}
    for p in passes:
        if p["player"] in names:
            found.setdefault(p["room"], []).append(names[p["player"]])
    return sorted(({"code": room.removeprefix(OWN_CODE) if room.startswith(OWN_CODE) else "", "players": sorted(who, key=str.lower)}
                   for room, who in found.items()), key=lambda r: (-len(r["players"]), r["code"]))


async def rooms(http: aiohttp.ClientSession, key: str, now: datetime, url: str = SUPABASE_URL) -> dict:
    online = await rows(http, key, "players", url, select="player,username", last_seen="gt." + (now - ONLINE).isoformat(), order="player")
    return {"rooms": sort_rooms(await rows(http, key, "passes", url, select="player,room", order="player"), online)}


async def player_stats(http: aiohttp.ClientSession, key: str, now: datetime, url: str = SUPABASE_URL) -> dict:
    return count_players(await rows(http, key, "players", url, select="player,device,first_seen,last_seen", order="player"), now)


async def revenue(http: aiohttp.ClientSession, key: str, now: datetime, url: str = SUPABASE_URL) -> dict:
    purchases = await rows(http, key, "purchases", url, select="player,sku,paid_at", order="id")
    given = await rows(http, key, "players", url, select="player,items", items="like.*owner*", order="player")
    owners = {p["player"] for p in given if "owner" in p["items"].split(", ")}
    return add_up(purchases, owners, now)
