"""python test_manage.py"""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import aiohttp
import discord
from aiohttp import web

import access
import bugs
import main
import manager_commands as mc
import tickets
from manage import COSMETICS, Players, Refused

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)
ID = {n: (n * 28)[:28] for n in "abcs"}


def fresh() -> list[dict]:
    row = dict(chips=100, first_seen=NOW.isoformat(), last_seen=NOW.isoformat(), banned=False, ban_reason="", banned_until=None, env="eq")
    return [dict(row, player=ID["a"], username="Monke_1", items="og", device="one"), dict(row, player=ID["b"], username="Monke_1", items="og, frog", device="one"),
            dict(row, player=ID["c"], username="solo", items="", device=""), dict(row, player=ID["s"], username="boss", items="og, staff", device="two")]


DB = fresh()
LOG: list[dict] = []
race = []


def fits(row: dict, query) -> bool:
    for key, test in query.items():
        if key in ("env", "select", "order", "limit"):
            continue
        how, _, value = test.partition(".")
        if how == "eq" and row[key] != value or how == "is" and row[key] is not True or how == "ilike" and value.strip("*").lower() not in row[key].lower():
            return False
    return True


async def table(request: web.Request) -> web.Response:
    if request.method == "PATCH":
        assert "player" in request.query or request.query.get("device", "eq.") != "eq.", "would change everybody"
        change = await request.json()
        if race:
            next(r for r in DB if r["player"] == race.pop())["items"] += ", cap"
    found = [r for r in DB if fits(r, request.query)]
    if request.method == "PATCH":
        for r in found:
            r.update(change)
    return web.json_response(found)


async def note(request: web.Request) -> web.Response:
    LOG.append(await request.json())
    return web.Response(status=204)


async def refused(work) -> str:
    try:
        await work
    except Refused as e:
        return str(e)
    raise AssertionError("was let through")


def row(who: str) -> dict:
    return next(r for r in DB if r["player"] == ID[who])


async def test_players(p: Players) -> None:
    assert "2 accounts" in await refused(p.one("monke_1"))
    assert "No player" in await refused(p.one("")) and "No player" in await refused(p.one("nobody"))
    race.append(ID["a"])                                    # something is bought in the same moment: nothing is lost
    _, new = await p.change_items(ID["a"], give={"frog"})
    assert new == {"frog"} and row("a")["items"] == "og, cap, frog", row("a")
    _, new = await p.change_items("solo", give=set(COSMETICS))
    assert len(new) == 172 and len(row("c")["items"].split(", ")) == 172
    _, gone = await p.change_items("boss", take={"og"})
    assert gone == {"og"} and row("s")["items"] == "staff"
    for wrong in ("staff", "owner", "champion"):
        await refused(p.change_items("solo", give={wrong}))
        await refused(p.change_items("boss", take={wrong}))
    await refused(p.ban("boss", "x", 1, NOW, by_owner=False))
    assert not row("s")["banned"]
    await p.ban("boss", "x", 0, NOW, by_owner=True)
    assert row("s")["banned"] and row("s")["banned_until"] is None
    for who in "ab":
        await p.ban(ID[who], " too\nrude ", 24, NOW, by_owner=False)
    assert row("a")["ban_reason"] == "toorude" and row("a")["banned_until"].startswith("2027-01-01")
    _, n = await p.unban(ID["a"])
    assert n == 2 and not row("a")["banned"] and not row("b")["banned"] and row("s")["banned"]
    await p.note(row("a"), "given Frog", "x")
    assert LOG[-1]["p_player"] == ID["a"]


def press(bot, user: int, command: str, options: dict | None = None, role: str = "", guild: int = access.HOME, auto: bool = False, role_id: int = 1):
    roles = [N(name=role, id=role_id)] if role else []
    kind = discord.InteractionType.autocomplete if auto else discord.InteractionType.application_command
    return N(user=N(id=user, roles=roles), client=bot, guild_id=guild, guild=N(roles=roles), type=kind, data={"id": "1", "name": command, "type": 1, "options": []},
             response=N(send_message=AsyncMock(), defer=AsyncMock()), followup=N(send=AsyncMock()))


async def test_access(bot) -> None:
    async def let_in(*a, **k):
        i = press(bot, *a, **k)
        ok = await bot.tree.interaction_check(i)
        assert ok or k.get("auto") or i.response.send_message.called
        assert not (k.get("auto") and i.response.send_message.called)
        return ok
    for c in ("stats", "revenue", "ticket-panel", *mc.FOR_MANAGERS):
        manager = c in mc.FOR_MANAGERS
        for auto in (False, True):
            assert await let_in(1, c, auto=auto)
            assert not await let_in(2, c, auto=auto)
            assert not await let_in(2, c, role="Moderator", auto=auto)
            assert await let_in(2, c, role="supa managers", auto=auto) == manager
            assert not await let_in(2, c, role="Supa Manager", guild=5, auto=auto), "somebody else's server"
            for only in access.COMMANDS_ONLY:
                assert await let_in(2, c, role="any name", role_id=only, auto=auto) == manager
                assert not await let_in(2, c, role="any name", role_id=only, guild=5, auto=auto)
                assert not access.is_manager(press(bot, 2, c, role="any name", role_id=only)), "no tickets"


async def test_commands(bot) -> None:
    DB[:] = fresh()

    async def run(command, user=2, **options) -> str:
        i = press(bot, user, command.name, role="Supa Manager")
        await command.callback(i, **options)
        sent = i.followup.send.call_args.kwargs
        return sent.get("content") or str(sent["embed"].to_dict())
    assert "already" in await run(mc.give, player=ID["b"], cosmetic="frog")
    assert "172" in await run(mc.give, player="solo", cosmetic=mc.ALL)
    assert "no such" in await run(mc.give, player="solo", cosmetic="staff")
    assert "owner" in await run(mc.remove, player="solo", cosmetic=mc.ALL)
    assert "taken" in await run(mc.remove, player="solo", cosmetic="frog")
    assert "owner" in await run(mc.ban, player="boss", reason="x", hours=1)
    assert "until" in await run(mc.ban, player="solo", reason="rude", hours=1)
    assert "rude" not in await run(mc.lookup, player="boss")
    assert "171 of 172" in await run(mc.lookup, player="solo")
    assert "can play again" in await run(mc.unban, player="solo")
    assert "not banned" in await run(mc.unban, player="solo")
    i = press(bot, 2, "give-cosmetic", role="Supa Manager")
    assert len(await mc.pick_player(i, "monke")) == 2 and await mc.pick_banned(i, "") == []
    assert (await mc.pick_cosmetic(i, ""))[0].value == mc.ALL and len(await mc.pick_cosmetic(i, "")) == 25
    assert all(len(c.name) <= 100 for c in await mc.pick_cosmetic(i, "a"))
    assert len(LOG) == 5, LOG                               # one of the first test, then give, take, ban, unban


async def test_tickets(bot) -> None:
    role = N(name="Supa Manager", mention="@m", id=9)
    made = N(mention="#new", send=AsyncMock())
    everyone, me = N(name="@everyone"), N(name="bot")
    H = type("H", (N,), {"__hash__": object.__hash__, "__eq__": object.__eq__})
    role, everyone, me, user = (H(**vars(x)) for x in (role, everyone, me, N(id=7, name="kid", mention="@kid", roles=[])))
    guild = N(text_channels=[], roles=[role], default_role=everyone, me=me, create_text_channel=AsyncMock(return_value=made))
    i = N(user=user, client=bot, guild=guild, guild_id=access.HOME, channel=N(category=None, topic=None), response=N(defer=AsyncMock()), followup=N(send=AsyncMock()))
    form = tickets.Form("items")
    assert form.details.label.startswith("What are you missing") and tickets.Form("report").details.label.startswith("Who")
    await form.on_submit(i)
    who = guild.create_text_channel.call_args.kwargs["overwrites"]
    assert who[everyone].view_channel is False and who[user].view_channel and who[role].view_channel and len(who) == 4
    assert made.send.called and not tickets.opening
    guild.text_channels = [N(topic=tickets.topic(7), mention="#old")]
    guild.create_text_channel.reset_mock()
    await tickets.Form("items").on_submit(i)
    assert not guild.create_text_channel.called and "#old" in i.followup.send.call_args.args[0]
    assert not tickets.may_close(i)                         # an ordinary channel is never deleted
    i.channel.topic = tickets.topic(7)
    assert tickets.may_close(i)
    i.channel.topic = tickets.topic(8)
    assert not tickets.may_close(i)
    assert tickets.Panel().is_persistent() and tickets.Close().is_persistent()


SAVED = []


async def reports(request: web.Request) -> web.Response:
    assert request.headers["Prefer"] == "resolution=merge-duplicates"
    SAVED.append(await request.json())
    return web.Response(status=201)


async def test_bugs(bot) -> None:
    async def history(**_):
        yield N(content="<@123> the table is stuck", attachments=[N(url="u")], created_at=NOW, author="kid")
        yield N(content="", attachments=[], created_at=NOW)

    def client(channel, on=True):
        info = N(flags=N(gateway_message_content=False, gateway_message_content_limited=on))
        return N(get_channel=lambda _: channel, application_info=AsyncMock(return_value=info), players=bot.players)
    got = await bugs.collect(client(N(history=history)))
    assert got["error"] == "" and got["reports"] == [{"at": NOW.isoformat(), "text": "@somebody the table is stuck", "files": ["u"]}], got
    assert "Intent" in (await bugs.collect(client(N(history=history), on=False)))["error"]
    await bugs.save(bot.players, got)
    assert SAVED[0]["id"] == 1 and "kid" not in str(SAVED)


async def run() -> None:
    app = web.Application()
    app.router.add_route("*", "/rest/v1/players", table)
    app.router.add_post("/rest/v1/rpc/suspect", note)
    app.router.add_post("/rest/v1/bug_reports", reports)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    async with aiohttp.ClientSession() as http:
        bot = main.Bot()
        bot.owners = {1}
        bot.players = Players(http, "sb_secret_x", "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1])
        for command in mc.COMMANDS:
            bot.tree.add_command(command)
            command.to_dict(bot.tree)
        await test_players(bot.players)
        await test_access(bot)
        await test_commands(bot)
        await test_tickets(bot)
        await test_bugs(bot)
    await runner.cleanup()
    print("ok")


asyncio.run(run())
