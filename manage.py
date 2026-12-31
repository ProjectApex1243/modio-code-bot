"""Changes to a player's row in the game's database. A trigger there carries them over to their account."""

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import aiohttp

from stats import LIVE, SUPABASE_URL

log = logging.getLogger("monke-roulette")
COSMETICS: dict[str, str] = json.loads((Path(__file__).parent / "cosmetics.json").read_text(encoding="utf-8"))
SHOWN = "player,username,chips,items,first_seen,last_seen,banned,ban_reason,banned_until,device"
STAFF = {"staff", "owner"}  # neither is in cosmetics.json: nobody can be made staff from Discord


class Refused(Exception):
    """Something to tell whoever asked."""


class Players:
    def __init__(self, http: aiohttp.ClientSession, key: str, url: str = SUPABASE_URL) -> None:
        self.http, self.url = http, url + "/rest/v1/"
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):
            self.headers["Authorization"] = "Bearer " + key

    async def _ask(self, method: str, path: str, params: dict | None = None, body: dict | None = None, prefer: str = "return=representation"):
        async with self.http.request(method, self.url + path, params=params, json=body, headers={**self.headers, "Prefer": prefer}) as answer:
            if answer.status >= 300:
                raise RuntimeError(f"Supabase answered {answer.status} to {method} {path}")
            text = await answer.text()
            return json.loads(text) if text else None

    async def _get(self, **which) -> list[dict]:
        return await self._ask("GET", "players", {"env": "eq." + LIVE, "select": SHOWN, "order": "last_seen.desc", "limit": "25", **which})

    async def _set(self, change: dict, **which) -> list[dict]:
        assert which  # never every player
        return await self._ask("PATCH", "players", {"env": "eq." + LIVE, "select": SHOWN, **which}, change)

    async def search(self, text: str, banned: bool = False) -> list[dict]:
        which = {"username": "ilike.*" + re.sub(r"[*%\\]", "", text) + "*"}
        if banned:
            which["banned"] = "is.true"
        return await self._get(**which)

    async def one(self, text: str) -> dict:
        """By the ID that picking from the list sends, or by a name only one account has."""
        text = text.strip()
        if re.fullmatch(r"[A-Za-z0-9]{28}", text) and (found := await self._get(player="eq." + text)):
            return found[0]
        found = [p for p in await self.search(text) if p["username"].lower() == text.lower()] if text else []
        if not found:
            raise Refused("No player has that name. Start typing it and pick them from the list.")
        if len(found) > 1:
            raise Refused(f"{len(found)} accounts have that name. Pick the right one from the list: it shows when each last played.")
        return found[0]

    async def change_items(self, who: str, give: set[str] = frozenset(), take: set[str] = frozenset()) -> tuple[dict, set[str]]:
        """The player as they are now, and what really changed."""
        if (give | take) - COSMETICS.keys():
            raise Refused("There is no such cosmetic. Pick one from the list.")
        for _ in range(4):
            player = await self.one(who)
            has = [i for i in player["items"].split(", ") if i]
            changed = (give - set(has)) | (take & set(has))
            if not changed:
                return player, changed
            now = ", ".join([i for i in has if i not in take] + sorted(give - set(has)))
            # only if it is still what was read: the game may have sold them something meanwhile
            if done := await self._set({"items": now}, player="eq." + player["player"], items="eq." + player["items"]):
                return done[0], changed
        raise Refused("That player's account keeps changing. Try again in a moment.")

    async def ban(self, who: str, reason: str, hours: int, now: datetime, by_owner: bool) -> dict:
        player = await self.one(who)
        if not by_owner and STAFF & set(player["items"].split(", ")):
            raise Refused("Staff can only be banned by the bot's owner.")
        until = (now + timedelta(hours=hours)).isoformat() if hours else None
        reason = " ".join("".join(c for c in reason if c.isprintable()).split())[:60]  # the game shows no more
        return (await self._set({"banned": True, "ban_reason": reason, "banned_until": until}, player="eq." + player["player"]))[0]

    async def unban(self, who: str) -> tuple[dict, int]:
        """A ban holds for the whole headset, so every account on it is let back in."""
        player = await self.one(who)
        free = {"banned": False, "ban_reason": "", "banned_until": None}
        done = await self._set(free, player="eq." + player["player"], banned="is.true")
        if player["device"]:
            done += await self._set(free, device="eq." + player["device"], banned="is.true")
        return player, len(done)

    async def note(self, player: dict, what: str, by: str) -> None:
        """Into the game's cheat log, where it is kept for 90 days. It must not undo what was done."""
        log.info("%s: %s (%s), by %s", what, player["username"], player["player"], by)
        try:
            await self._ask("POST", "rpc/suspect", body={"p_env": LIVE, "p_player": player["player"], "p_what": what[:80], "p_details": "on Discord by " + by})
        except Exception:
            log.exception("Could not write to the cheat log")
