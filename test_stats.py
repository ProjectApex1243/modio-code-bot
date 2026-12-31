"""python test_stats.py"""

import asyncio
from datetime import datetime, timedelta, timezone

import aiohttp
from aiohttp import web

import stats

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)


def ago(**time) -> str:
    return (NOW - timedelta(**time)).isoformat()


def player(name, device, first, last, items="og"):
    return {"player": name, "device": device, "first_seen": first, "last_seen": last, "items": items}


PLAYERS = [
    player("a", "one", ago(days=9), ago(days=2)),
    player("b", "one", ago(hours=2), ago(minutes=1)),  # the same headset again: not a new one
    player("c", "two", ago(hours=3), ago(hours=1)),
    player("d", "", ago(days=5), ago(days=5)),
    player("boss", "three", ago(days=9), ago(days=9), "og, owner"),
] + [player(f"p{i}", f"h{i}", ago(days=30), ago(days=30)) for i in range(1200)]
PASSES = [
    {"player": "b", "room": "roulette-room-DO7"},
    {"player": "c", "room": "roulette-room-DO7"},   # not seen for an hour
    {"player": "p1", "room": "x1"},
]
SALES = [
    {"player": "a", "sku": "bundle_pet", "paid_at": ago(days=3)},
    {"player": "b", "sku": "chips_500", "paid_at": ago(hours=1)},
    {"player": "boss", "sku": "chips_40000", "paid_at": ago(hours=1)},
    {"player": "c", "sku": "not_known", "paid_at": ago(hours=1)},
]


async def main() -> None:
    async def table(request: web.Request) -> web.Response:
        assert request.headers["apikey"] == "sb_secret_x" and "Authorization" not in request.headers
        q = request.query
        assert q["env"] == "eq." + stats.LIVE
        found = {"purchases": SALES, "passes": PASSES, "players": PLAYERS}[request.match_info["name"]]
        if "last_seen" in q:
            since = datetime.fromisoformat(q["last_seen"].removeprefix("gt."))
            found = [p | {"username": p["player"].upper()} for p in found if datetime.fromisoformat(p["last_seen"]) > since]
        if "items" in q:
            found = [p for p in found if "owner" in p["items"]]
        return web.json_response(found[int(q["offset"]):][:int(q["limit"])])

    app = web.Application()
    app.router.add_get("/rest/v1/{name}", table)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    url = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    async with aiohttp.ClientSession() as http:
        n = await stats.player_stats(http, "sb_secret_x", NOW, url)
        assert n == {"online": 1, "today": 2, "new": 1, "headsets": 1204, "accounts": 1205}, n
        r = await stats.revenue(http, "sb_secret_x", NOW, url)
        assert (r["total"], r["today"], r["yours"]) == (299, 199, 209), r
        assert (r["sales"], r["own"], r["unknown"]) == (3, 1, 1), r
        found = await stats.rooms(http, "sb_secret_x", NOW, url)
        assert found == {"rooms": [{"code": "DO7", "players": ["B"]}]}, found
        two = stats.sort_rooms(PASSES + [{"player": "p2", "room": "x1"}], [{"player": p, "username": p} for p in ("b", "p1", "p2")])
        assert two == [{"code": "", "players": ["p1", "p2"]}, {"code": "DO7", "players": ["b"]}], two
    await runner.cleanup()
    print("ok")


asyncio.run(main())
