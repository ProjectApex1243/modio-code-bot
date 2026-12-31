"""Copies the bugs channel into the game's database, for whoever fixes the bugs. Not who wrote what."""

import logging
import re
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import tasks

from manage import Players

log = logging.getLogger("monke-roulette")
CHANNEL = 1584734596291895386
MOST = 200
OLDEST = timedelta(days=60)


async def _read(place, after: datetime) -> list[dict]:
    found = []
    async for m in place.history(limit=MOST, after=after, oldest_first=False):
        text = re.sub(r"<@!?\d+>", "@somebody", m.content)
        if text or m.attachments:
            found.append({"at": m.created_at.isoformat(), "text": text, "files": [a.url for a in m.attachments]})
    return found


async def collect(client: discord.Client) -> dict:
    """What the channel holds, or why it could not be read."""
    try:
        channel = client.get_channel(CHANNEL) or await client.fetch_channel(CHANNEL)
        after = datetime.now(timezone.utc) - OLDEST
        if isinstance(channel, discord.ForumChannel):
            threads = list(channel.threads) + [t async for t in channel.archived_threads(limit=50)]
            reports = [{"title": t.name, "tags": [tag.name for tag in t.applied_tags], "messages": await _read(t, after)} for t in threads[:100]]
        else:
            reports = await _read(channel, after)
        flags = (await client.application_info()).flags
        readable = flags.gateway_message_content or flags.gateway_message_content_limited
        return {"reports": reports, "error": "" if readable else "Message Content Intent is off in the developer portal"}
    except discord.Forbidden:
        return {"reports": [], "error": "The bot may not see the channel"}
    except discord.NotFound:
        return {"reports": [], "error": "There is no such channel, or the bot is not on its server"}


async def save(players: Players, data: dict) -> None:
    row = {"id": 1, "data": data, "updated_at": datetime.now(timezone.utc).isoformat()}
    await players._ask("POST", "bug_reports", {"on_conflict": "id"}, row, prefer="resolution=merge-duplicates")


def every_ten_minutes(client: discord.Client) -> tasks.Loop:
    @tasks.loop(minutes=10)
    async def copy() -> None:
        try:
            data = await collect(client)
            await save(client.players, data)
            log.info("Bugs channel copied: %d, %s", len(data["reports"]), data["error"] or "fine")
        except Exception:
            log.exception("The bugs channel could not be copied")

    @copy.before_loop
    async def wait() -> None:
        await client.wait_until_ready()
    return copy
