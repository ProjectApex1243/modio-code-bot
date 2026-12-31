"""Tickets: a panel of buttons, a private channel for each, closed by deleting it."""

import logging

import discord

import access

log = logging.getLogger("monke-roulette")
KINDS = {"items": ("Missing items", "What are you missing, and since when?"),
         "report": ("Report a player", "Who, and what did they do?"),
         "other": ("Something else", "What do you need help with?")}
NEEDS = "I need the permissions View Channels, Send Messages, Embed Links, Read Message History and Manage Channels here."
opening: set[int] = set()


def topic(user: int) -> str:
    return f"Ticket of {user}"


class Form(discord.ui.Modal):
    game_name = discord.ui.TextInput(label="Your name in the game", max_length=40)
    details = discord.ui.TextInput(label="Details", style=discord.TextStyle.paragraph, max_length=1000)

    def __init__(self, kind: str) -> None:
        super().__init__(title=KINDS[kind][0])
        self.kind = kind
        self.details.label = KINDS[kind][1]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        guild, user = interaction.guild, interaction.user
        mine = next((c for c in guild.text_channels if c.topic == topic(user.id)), None)
        if mine or user.id in opening:
            await interaction.followup.send("You already have a ticket" + (f": {mine.mention}" if mine else "."), ephemeral=True)
            return
        managers = access.manager_roles(guild)
        if not managers:
            await interaction.followup.send(f"Tickets are not ready: this server has no role called {access.ROLE}.", ephemeral=True)
            return
        opening.add(user.id)
        try:
            inside = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
            channel = await guild.create_text_channel(
                f"{self.kind}-{user.name}"[:90], category=interaction.channel.category, topic=topic(user.id),
                overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False), guild.me: inside, user: inside, **{r: inside for r in managers}})
            embed = discord.Embed(title=KINDS[self.kind][0], description=str(self.details), color=0xC62828)
            embed.add_field(name="Name in the game", value=discord.utils.escape_markdown(str(self.game_name)))
            await channel.send(" ".join([user.mention, *(r.mention for r in managers)]), embed=embed, view=Close(),
                               allowed_mentions=discord.AllowedMentions(users=[user], roles=managers))
        except discord.Forbidden:
            log.warning("A ticket could not be made: a permission is missing")
            await interaction.followup.send("The ticket could not be made. Tell staff: " + NEEDS, ephemeral=True)
            return
        finally:
            opening.discard(user.id)
        await interaction.followup.send(f"Your ticket: {channel.mention}", ephemeral=True)


class Panel(discord.ui.View):
    """Works after a restart too: the buttons are known by their custom_id."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        for kind, (title, _) in KINDS.items():
            button = discord.ui.Button(label=title, custom_id="ticket:" + kind, style=discord.ButtonStyle.primary)
            button.callback = self.ask(kind)
            self.add_item(button)

    @staticmethod
    def ask(kind: str):
        async def pressed(interaction: discord.Interaction) -> None:
            if interaction.guild_id == access.HOME:
                await interaction.response.send_modal(Form(kind))
        return pressed


class Close(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Close ticket", custom_id="ticket:close", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not may_close(interaction):
            await interaction.response.send_message("Only the player who opened it or a manager can close this.", ephemeral=True)
            return
        await interaction.response.send_message("Close it? The whole channel is deleted, for good.", view=Sure(), ephemeral=True)


class Sure(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=60)

    @discord.ui.button(label="Delete it", style=discord.ButtonStyle.danger)
    async def delete(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if may_close(interaction):
            await interaction.response.defer()
            await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")


def may_close(interaction: discord.Interaction) -> bool:
    is_ticket = (getattr(interaction.channel, "topic", None) or "").startswith("Ticket of ")
    return is_ticket and (access.is_manager(interaction) or interaction.channel.topic == topic(interaction.user.id))
