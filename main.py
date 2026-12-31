"""Monke Roulette's Discord bot: numbers for its owner, players and tickets for the managers."""

import logging
import os
from datetime import datetime, timezone

import aiohttp
import discord
from aiohttp import web
from discord import app_commands
from dotenv import load_dotenv

import access
import bugs
import manage
import manager_commands
import stats
import tickets

load_dotenv()
TOKEN = os.environ.get("DISCORD_TOKEN")
KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
PORT = int(os.environ.get("PORT", "8080"))  # Render sets it, and wants something to answer there
RED = 0xC62828

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("monke-roulette")


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class OwnerOnly(app_commands.CommandTree):
    """Every command is the owner's, but for those in FOR_MANAGERS."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if access.is_owner(interaction):
            return True
        if (interaction.data or {}).get("name") in manager_commands.FOR_MANAGERS and access.may_command(interaction):
            return True
        if interaction.type is not discord.InteractionType.autocomplete:        # there is no answering that one in words
            await interaction.response.send_message(f"You may not use this. Your user ID is {interaction.user.id}.", ephemeral=True)
        return False


class Bot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
        self.tree = OwnerOnly(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.owners: set[int] = set()

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
        app = await self.application_info()
        self.owners = {m.id for m in app.team.members} if app.team else {app.owner.id}
        self.tree.add_command(show_stats)
        self.tree.add_command(show_revenue)
        self.tree.add_command(show_rooms)
        for command in manager_commands.COMMANDS:
            self.tree.add_command(command)
        self.players = manage.Players(self.http_session, KEY)
        self.add_view(tickets.Panel())
        self.add_view(tickets.Close())
        self.copying = bugs.every_ten_minutes(self)     # kept, or it would be thrown away while it runs
        self.copying.start()
        await self.tree.sync()
        # The bot this one replaced put its commands on the server itself, where they would stay beside these
        async for guild in self.fetch_guilds():
            try:
                await self.tree.sync(guild=guild)
            except discord.HTTPException as e:
                log.warning("Could not clear the old commands of a server: %s", e)
        web_app = web.Application()
        web_app.router.add_get("/", lambda _: web.Response(text="ok"))
        runner = web.AppRunner(web_app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", PORT).start()

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)

    async def close(self) -> None:
        if self.http_session:
            await self.http_session.close()
        await super().close()


async def ask(interaction: discord.Interaction, what, private: bool):
    """The answer, or None once they have been told that there is none."""
    await interaction.response.defer(ephemeral=private)
    try:
        return await what(interaction.client.http_session, KEY, datetime.now(timezone.utc))
    except Exception:
        log.exception("Could not read the numbers")
        await interaction.followup.send("Could not read the numbers. Try again in a minute.", ephemeral=private)


@app_commands.command(name="stats", description="How many are playing Monke Roulette, and how many have it.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.cooldown(1, 10)
async def show_stats(interaction: discord.Interaction) -> None:
    if not (n := await ask(interaction, stats.player_stats, False)):
        return
    embed = discord.Embed(title="Monke Roulette", color=RED, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="Online now", value=f"{n['online']:,}")
    embed.add_field(name="Played today", value=f"{n['today']:,}")
    embed.add_field(name="New today", value=f"{n['new']:,}")
    embed.add_field(name="Headsets with the game", value=f"{n['headsets']:,}")
    embed.add_field(name="Accounts", value=f"{n['accounts']:,}")
    embed.set_footer(text="Online: active in the last 5 minutes. Today: the last 24 hours")
    await interaction.followup.send(embed=embed)


@app_commands.command(name="revenue", description="What the game has earned.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def show_revenue(interaction: discord.Interaction) -> None:
    if not (r := await ask(interaction, stats.revenue, True)):
        return
    embed = discord.Embed(title="Monke Roulette revenue", color=RED, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="Sold in total", value=dollars(r["total"]))
    embed.add_field(name=f"After Meta's {stats.META_KEEPS}%", value=dollars(r["yours"]))
    embed.add_field(name="Sold today", value=dollars(r["today"]))
    embed.add_field(name="Sales", value=f"{r['sales']:,}")
    if r["best"]:
        embed.add_field(name="Best sellers", value="\n".join(f"{name}: {n} for {dollars(c)}" for name, n, c in r["best"]), inline=False)
    notes = ["An estimate at US prices, without refunds and taxes. Meta's dashboard has the real payout"]
    if r["own"]:
        notes.append(f"{r['own']} bought by the game's own Owner accounts not counted")
    if r["unknown"]:
        notes.append(f"{r['unknown']} sales have no price in prices.json and are missing here")
    embed.set_footer(text=". ".join(notes))
    await interaction.followup.send(embed=embed, ephemeral=True)


def room_lines(rooms: list[dict]) -> str:
    """One paragraph a room, as many as fit in one message."""
    text = ""
    for i, room in enumerate(rooms):
        title = f"Room {discord.utils.escape_markdown(room['code'])}" if room["code"] else "Room without a custom code"
        block = f"**{title}** ({len(room['players'])})\n" + ", ".join(discord.utils.escape_markdown(p) for p in room["players"]) + "\n\n"
        if len(text) + len(block) > 4000:       # Discord takes 4096
            return text + f"And {len(rooms) - i} more rooms"
        text += block
    return text or "Nobody is in a room right now."


@app_commands.command(name="rooms", description="Which rooms have players in them, and who.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def show_rooms(interaction: discord.Interaction) -> None:
    if not (r := await ask(interaction, stats.rooms, True)):
        return
    embed = discord.Embed(title=f"Rooms: {len(r['rooms'])}", description=room_lines(r["rooms"]), color=RED, timestamp=datetime.now(timezone.utc))
    embed.set_footer(text="The last room of everyone active in the last 5 minutes. Somebody who just left can still be listed")
    await interaction.followup.send(embed=embed, ephemeral=True)


@show_stats.error
async def too_soon(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    if isinstance(error, app_commands.CommandOnCooldown):
        await interaction.response.send_message(f"Try again in {error.retry_after:.0f} seconds.", ephemeral=True)
    else:
        log.error("/stats failed", exc_info=error)


if __name__ == "__main__":
    if not TOKEN or not KEY:
        raise SystemExit("Set DISCORD_TOKEN and SUPABASE_SERVICE_ROLE_KEY first (see README.md)")
    Bot().run(TOKEN, log_handler=None)
