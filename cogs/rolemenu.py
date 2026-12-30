"""Role menus: messages with buttons that give or remove a role.

Nothing is stored. Each button's custom ID holds its role's ID, so menus keep working
after a restart, and deleting the message is all it takes to remove one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from bot import Flyxbot

CUSTOM_ID_PREFIX = "rolemenu:"

#: Discord's limit for one message.
MAX_BUTTONS = 25


def check_can_offer(author: discord.Member, role: discord.Role) -> None:
    """Raise unless ``author`` could hand out ``role`` themselves and the bot can too.

    Without the first half, anyone with Manage Roles could make a button for a role above
    their own and press it.
    """
    if author.id != role.guild.owner_id and role >= author.top_role:
        raise commands.UserInputError("You can only add roles below your own highest role.")
    if not role.is_assignable():
        raise commands.UserInputError(
            "I can't give out that role. Move my role above it, and note that roles "
            "managed by Discord or another bot can't be given out at all."
        )


class RoleMenu(commands.Cog):
    def __init__(self, bot: Flyxbot) -> None:
        self.bot = bot

    @commands.hybrid_group(invoke_without_command=True)
    @commands.guild_only()
    async def rolemenu(self, ctx: commands.Context) -> None:
        """Buttons that let members pick their own roles"""
        await ctx.send("Role menus. Try `rolemenu create <text>`, then `rolemenu add`.")

    @rolemenu.command(description="Post a new role menu in this channel.")
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    @app_commands.describe(text="The message to show above the buttons.")
    async def create(self, ctx: commands.Context, *, text: commands.Range[str, 1, 2000]) -> None:
        # Not ctx.send: as a slash command that would show the menu as a reply to its author.
        menu = await ctx.channel.send(text)
        await ctx.send(
            f"Posted. Add buttons with `rolemenu add {menu.jump_url} <role> <label> [emoji]`.",
            ephemeral=True,
        )

    @rolemenu.command(description="Add a button to a role menu.")
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    @app_commands.describe(
        menu="A link to the role menu's message.",
        role="The role the button gives and removes.",
        label="The button's text. As a text command, put it in quotes.",
        emoji="An emoji to show on the button.",
    )
    async def add(
        self,
        ctx: commands.Context,
        menu: discord.Message,
        role: discord.Role,
        label: commands.Range[str, 1, 80],
        emoji: str | None = None,
    ) -> None:
        # A message link can point at any server the bot is in.
        if menu.guild != ctx.guild or menu.author != ctx.me:
            raise commands.UserInputError("That isn't one of my messages in this server.")
        check_can_offer(ctx.author, role)

        view = discord.ui.View.from_message(menu)
        custom_id = f"{CUSTOM_ID_PREFIX}{role.id}"
        if any(getattr(item, "custom_id", None) == custom_id for item in view.children):
            raise commands.UserInputError("That menu already has a button for that role.")
        if len(view.children) >= MAX_BUTTONS:
            raise commands.UserInputError(f"A menu can't have more than {MAX_BUTTONS} buttons.")

        view.add_item(discord.ui.Button(label=label, emoji=emoji, custom_id=custom_id))
        try:
            await menu.edit(view=view)
        except discord.HTTPException as exc:
            if exc.status != 400:
                raise
            raise commands.UserInputError(
                "Discord rejected that button. Check that the emoji is a real one."
            ) from exc
        await ctx.send(f"Added a button for **{role.name}**.", ephemeral=True)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Handle a press on any role menu, including ones posted before a restart."""
        custom_id = (interaction.data or {}).get("custom_id", "")
        if interaction.type is not discord.InteractionType.component:
            return
        if interaction.guild is None or not custom_id.startswith(CUSTOM_ID_PREFIX):
            return

        # Changing roles can outlast the three seconds Discord allows for a first response.
        await interaction.response.defer()
        member = interaction.user
        role = interaction.guild.get_role(int(custom_id.removeprefix(CUSTOM_ID_PREFIX)))
        if role is None:
            message = "That role doesn't exist anymore."
        else:
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason="Role menu")
                    message = f"Removed **{role.name}**."
                else:
                    await member.add_roles(role, reason="Role menu")
                    message = f"You now have **{role.name}**."
            except discord.Forbidden:
                message = "I'm not allowed to change that role. Let a server admin know."
        await interaction.followup.send(message, ephemeral=True)


async def setup(bot: Flyxbot) -> None:
    await bot.add_cog(RoleMenu(bot))


if __name__ == "__main__":
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    guild = SimpleNamespace(owner_id=1)

    def role_at(position: int, *, assignable: bool = True) -> Mock:
        role = Mock(guild=guild, position=position, is_assignable=lambda: assignable)
        role.__ge__ = lambda self, other: self.position >= other.position
        return role

    def allowed(author_id: int, role: Mock) -> bool:
        try:
            check_can_offer(SimpleNamespace(id=author_id, top_role=role_at(5)), role)
        except commands.UserInputError:
            return False
        return True

    assert allowed(2, role_at(4))
    assert not allowed(2, role_at(5)), "a mod could give themselves their peers' role"
    assert not allowed(2, role_at(6)), "a mod could give themselves a higher role"
    assert allowed(1, role_at(6)), "the server's owner outranks every role"
    assert not allowed(1, role_at(4, assignable=False))

    def press(custom_id: str, *, has_role: bool = False, exists: bool = True) -> SimpleNamespace:
        role = SimpleNamespace(name="Pings")
        interaction = SimpleNamespace(
            type=discord.InteractionType.component,
            data={"custom_id": custom_id},
            guild=SimpleNamespace(get_role=lambda i: role if exists and i == 7 else None),
            user=SimpleNamespace(
                roles=[role] if has_role else [], add_roles=AsyncMock(), remove_roles=AsyncMock()
            ),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        asyncio.run(RoleMenu(None).on_interaction(interaction))
        return interaction

    pressed = press("rolemenu:7")
    assert pressed.user.add_roles.await_count == 1
    assert pressed.user.remove_roles.await_count == 0
    pressed = press("rolemenu:7", has_role=True)
    assert pressed.user.add_roles.await_count == 0
    assert pressed.user.remove_roles.await_count == 1
    pressed = press("rolemenu:7", exists=False)
    assert pressed.user.add_roles.await_count == 0
    assert "doesn't exist" in pressed.followup.send.await_args.args[0]
    assert press("something else").response.defer.await_count == 0
    print("ok")
