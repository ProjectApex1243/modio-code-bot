"""The commands of the managers. Who may use them is checked in main.OwnerOnly, before any of this runs."""

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands

import access
import tickets
from manage import COSMETICS, Players, Refused

log = logging.getLogger("monke-roulette")
ALL = "*"
FOR_MANAGERS = {"lookup", "give-cosmetic", "remove-cosmetic", "ban", "unban"}


def players(interaction: discord.Interaction) -> Players:
    return interaction.client.players


def by(interaction: discord.Interaction) -> str:
    return f"{interaction.user} ({interaction.user.id})"


def name(player: dict) -> str:
    return "**" + discord.utils.escape_markdown(player["username"]) + "**"


def when(stamp: str | None) -> str:
    return discord.utils.format_dt(datetime.fromisoformat(stamp), "R") if stamp else "never"


def owned(player: dict) -> list[str]:
    return [i for i in player["items"].split(", ") if i]


def is_banned(player: dict) -> bool:
    return player["banned"] and (not player["banned_until"] or datetime.fromisoformat(player["banned_until"]) > datetime.now(timezone.utc))


async def answer(interaction: discord.Interaction, work, private: bool) -> None:
    await interaction.response.defer(ephemeral=private)
    try:
        said = await work
    except Refused as e:
        said = str(e)
    except Exception:
        log.exception("A command failed")
        said = "That did not work: the game's database did not answer as it should. Check with /lookup before trying again."
    await interaction.followup.send(**(said if isinstance(said, dict) else {"content": said}), ephemeral=private)


def _choices(found: list[dict]) -> list[app_commands.Choice[str]]:
    made = []
    for p in found:
        played = datetime.fromisoformat(p["last_seen"]).strftime("%d %b %H:%M")
        made.append(app_commands.Choice(name=f"{p['username'][:40]} | {p['chips']:,} chips, {len(owned(p))} items, played {played} UTC"[:100], value=p["player"]))
    return made


async def pick_player(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    return _choices(await players(interaction).search(current))


async def pick_banned(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    return _choices(await players(interaction).search(current, banned=True))


async def pick_cosmetic(_: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    every = [app_commands.Choice(name="EVERY COSMETIC", value=ALL)] if current.lower() in "every cosmetic" else []
    return (every + [app_commands.Choice(name=title, value=i) for i, title in COSMETICS.items() if current.lower() in title.lower()])[:25]


def which(cosmetic: str) -> set[str]:
    if cosmetic == ALL:
        return set(COSMETICS)
    found = {i for i, title in COSMETICS.items() if cosmetic.lower() in (i, title.lower())}
    if not found:
        raise Refused("There is no such cosmetic. Pick one from the list.")
    return found


def called(items: set[str]) -> str:
    return COSMETICS[next(iter(items))] if len(items) == 1 else f"{len(items)} cosmetics"


@app_commands.command(name="lookup", description="A player's chips, cosmetics and ban.")
@app_commands.guild_only()
@app_commands.autocomplete(player=pick_player)
async def lookup(interaction: discord.Interaction, player: str) -> None:
    async def work():
        p = await players(interaction).one(player)
        embed = discord.Embed(title=discord.utils.escape_markdown(p["username"]), color=0xC62828)
        embed.add_field(name="Chips", value=f"{p['chips']:,}")
        embed.add_field(name="Cosmetics", value=f"{len(COSMETICS.keys() & set(owned(p)))} of {len(COSMETICS)}")
        embed.add_field(name="Last played", value=when(p["last_seen"]))
        embed.add_field(name="First played", value=when(p["first_seen"]))
        if titles := {"staff", "owner"} & set(owned(p)):
            embed.add_field(name="In the game", value=", ".join(sorted(titles)).title())
        if is_banned(p):
            ends = "ends " + when(p["banned_until"]) if p["banned_until"] else "for good"
            embed.add_field(name="Banned", value=f"{ends}: {discord.utils.escape_markdown(p['ban_reason']) or 'no reason given'}", inline=False)
        if 0 < len(owned(p)) < 25:
            embed.add_field(name="Has", value=", ".join(COSMETICS.get(i, i) for i in owned(p)), inline=False)
        embed.set_footer(text=p["player"])
        return {"embed": embed}
    await answer(interaction, work(), True)


@app_commands.command(name="give-cosmetic", description="Gives a player a cosmetic, or every one.")
@app_commands.guild_only()
@app_commands.autocomplete(player=pick_player, cosmetic=pick_cosmetic)
async def give(interaction: discord.Interaction, player: str, cosmetic: str) -> None:
    async def work():
        p, new = await players(interaction).change_items(player, give=which(cosmetic))
        if not new:
            return f"{name(p)} already has that."
        await players(interaction).note(p, "given " + called(new), by(interaction))
        return f"{name(p)} now has {called(new)}. They have to restart the game to see it."
    await answer(interaction, work(), False)


@app_commands.command(name="remove-cosmetic", description="Takes one cosmetic away from a player.")
@app_commands.guild_only()
@app_commands.autocomplete(player=pick_player, cosmetic=pick_cosmetic)
async def remove(interaction: discord.Interaction, player: str, cosmetic: str) -> None:
    async def work():
        if cosmetic == ALL and not access.is_owner(interaction):
            raise Refused("Only the bot's owner can take every cosmetic away.")
        p, gone = await players(interaction).change_items(player, take=which(cosmetic))
        if not gone:
            return f"{name(p)} does not have that."
        await players(interaction).note(p, "taken " + called(gone), by(interaction))
        return f"{called(gone)} taken from {name(p)}."
    await answer(interaction, work(), False)


@app_commands.command(name="ban", description="Bans a player from online play and the shop.")
@app_commands.guild_only()
@app_commands.describe(reason="They see this", hours="24 is a day, 168 a week, 0 is for good")
@app_commands.autocomplete(player=pick_player)
async def ban(interaction: discord.Interaction, player: str, reason: app_commands.Range[str, 1, 60], hours: app_commands.Range[int, 0, 8760]) -> None:
    async def work():
        p = await players(interaction).ban(player, reason, hours, datetime.now(timezone.utc), access.is_owner(interaction))
        await players(interaction).note(p, "banned " + (f"for {hours} hours" if hours else "for good"), by(interaction))
        return f"{name(p)} is banned " + (f"until {discord.utils.format_dt(datetime.fromisoformat(p['banned_until']))}." if hours else "for good.")
    await answer(interaction, work(), True)


@app_commands.command(name="unban", description="Lets a banned player back in.")
@app_commands.guild_only()
@app_commands.autocomplete(player=pick_banned)
async def unban(interaction: discord.Interaction, player: str) -> None:
    async def work():
        p, n = await players(interaction).unban(player)
        if not n:
            return f"{name(p)} is not banned."
        await players(interaction).note(p, "unbanned", by(interaction))
        return f"{name(p)} can play again." + (f" So can {n - 1} more account(s) on the same headset." if n > 1 else "")
    await answer(interaction, work(), True)


@app_commands.command(name="ticket-panel", description="Puts the ticket buttons in this channel.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def ticket_panel(interaction: discord.Interaction) -> None:
    if interaction.guild_id != access.HOME:
        await interaction.response.send_message("Tickets only work on the Monke Roulette server.", ephemeral=True)
        return
    problems = []
    may = interaction.guild.me.guild_permissions
    if not (may.manage_channels and may.view_channel and may.send_messages and may.embed_links and may.read_message_history and may.attach_files):
        problems.append(tickets.NEEDS + " Use the invite link from the README again.")
    if not access.manager_roles(interaction.guild):
        problems.append(f"Make a role called {access.ROLE} first.")
    if problems:
        await interaction.response.send_message("\n".join(problems), ephemeral=True)
        return
    embed = discord.Embed(title="Need help?", description="Press a button. Only you and the managers can see your ticket.", color=0xC62828)
    try:
        await interaction.channel.send(embed=embed, view=tickets.Panel())
    except discord.Forbidden:
        await interaction.response.send_message("I may not write in this channel.", ephemeral=True)
        return
    await interaction.response.send_message("The ticket buttons are up.", ephemeral=True)


COMMANDS = [lookup, give, remove, ban, unban, ticket_panel]
