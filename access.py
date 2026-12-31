"""Who may do what."""

import os

import discord

HOME = 1584178968477700240  # the Monke Roulette server. Anybody can make a role of this name on a server of their own
ROLE = os.environ.get("MANAGER_ROLE_NAME", "Supa Manager")
COMMANDS_ONLY = {1584328675359461466}  # the managers' commands and nothing else of theirs: no tickets. IDs of roles or people


def manager_roles(guild: discord.Guild) -> list[discord.Role]:
    return [r for r in guild.roles if r.name.lower() in (ROLE.lower(), ROLE.lower() + "s")]


def is_owner(interaction: discord.Interaction) -> bool:
    return interaction.user.id in interaction.client.owners


def is_manager(interaction: discord.Interaction) -> bool:
    if is_owner(interaction):
        return True
    return interaction.guild_id == HOME and any(r in manager_roles(interaction.guild) for r in interaction.user.roles)


def may_command(interaction: discord.Interaction) -> bool:
    if is_manager(interaction):
        return True
    return interaction.guild_id == HOME and not COMMANDS_ONLY.isdisjoint({interaction.user.id, *(r.id for r in interaction.user.roles)})
