"""Moderation commands.

Everything here gates on Discord's own permissions rather than on a configured role
ID, and resolves its targets from ``ctx``, so the whole cog works in a server it has
never seen before with no setup beyond inviting the bot.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands

from cogs.roulette import play_roulette

if TYPE_CHECKING:
    from bot import Flyxbot

#: Discord's own ceiling for per-channel slowmode.
MAX_SLOWMODE_SECONDS = 21600

#: Discord bulk-deletes at most 100 messages at a time, none older than two weeks. The hour
#: is slack, because one message over the line makes it refuse the whole batch.
MAX_PURGE = 100
MAX_PURGE_AGE = dt.timedelta(days=14) - dt.timedelta(hours=1)
#: How far back to look, so purging someone who hasn't posted lately doesn't read forever.
PURGE_SEARCH_LIMIT = 1000


def check_outranks(author: discord.Member, member: discord.Member) -> None:
    """Raise unless ``author`` could kick or ban ``member`` themselves.

    Discord only compares the target with the bot's role, so without this a moderator could
    use the bot on anyone ranked between the two of them.
    """
    if author.id != author.guild.owner_id and member.top_role >= author.top_role:
        raise commands.UserInputError(
            "You can only do that to members whose highest role is below yours."
        )


class Moderation(commands.Cog):
    def __init__(self, bot: Flyxbot) -> None:
        self.bot = bot

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    @app_commands.describe(member="Who to kick.", reason="Why they're being kicked.")
    async def kick(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "No reason given",
    ) -> None:
        """Kicks a member"""
        check_outranks(ctx.author, member)
        await member.kick(reason=reason)
        await ctx.send(f"{member.mention} was kicked. Reason: `{reason}`")

    @commands.hybrid_command(description="Used to ban a member.")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    @app_commands.describe(
        member="The user you want to ban.",
        reason="The reason you're banning them.",
    )
    async def ban(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "No reason given",
    ) -> None:
        check_outranks(ctx.author, member)
        await member.ban(reason=reason, delete_message_seconds=0)
        await ctx.send(f"{member.mention} has been banned. Reason: `{reason}`")

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    @app_commands.describe(user="The user (or user ID) to unban.", reason="Why they're unbanned.")
    async def unban(
        self,
        ctx: commands.Context,
        user: discord.User,
        *,
        reason: str = "No reason given",
    ) -> None:
        """Unbans a member from the server"""
        try:
            await ctx.guild.unban(user, reason=reason)
        except discord.NotFound:
            await ctx.send("That user isn't banned. Make sure you have the right ID.")
            return
        await ctx.send(f"{user.mention} was unbanned.")

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    @app_commands.describe(member="Who to gamble with.", action="What happens if they lose.")
    async def modroulette(
        self,
        ctx: commands.Context,
        member: discord.Member,
        action: Literal["kick", "ban"] = "kick",
    ) -> None:
        """1 in 6 chance of getting a user kicked/banned"""
        check_outranks(ctx.author, member)
        # Kick permission gets you in the door; banning is a separate, bigger stick, so
        # it needs its own permission rather than being reachable through an argument.
        if action == "ban":
            for label, actor in (("You", ctx.author), ("I", ctx.me)):
                if not actor.guild_permissions.ban_members:
                    await ctx.send(f"{label} need the Ban Members permission to play ban roulette.")
                    return

        await play_roulette(ctx, member, action)

    # `user` isn't a Member so that this works on someone who was just banned or left.
    @commands.hybrid_command()
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True, read_message_history=True)
    @app_commands.describe(
        count="How many messages to delete, up to 100.",
        user="Only delete messages from this user.",
    )
    async def purge(
        self,
        ctx: commands.Context,
        count: commands.Range[int, 1, MAX_PURGE],
        user: discord.User | None = None,
    ) -> None:
        """Deletes recent messages in this channel, except pinned ones"""
        # Searching can take longer than the three seconds a slash command has to answer.
        await ctx.defer()
        messages = []
        async for message in ctx.channel.history(
            limit=PURGE_SEARCH_LIMIT,
            before=ctx.message,
            after=discord.utils.utcnow() - MAX_PURGE_AGE,
            oldest_first=False,
        ):
            if message.pinned or not message.type.is_deletable():
                continue
            if user is None or message.author.id == user.id:
                messages.append(message)
                if len(messages) == count:
                    break

        if not messages:
            await ctx.send("I didn't find any messages to delete.")
            return
        await ctx.channel.delete_messages(messages, reason=f"Purge by {ctx.author}")
        await ctx.send(f"Deleted {len(messages)} message{'s' if len(messages) != 1 else ''}.")

    @commands.hybrid_group(invoke_without_command=True)
    @commands.guild_only()
    async def sm(self, ctx: commands.Context) -> None:
        """Channel slowmode"""
        await ctx.send("Slowmode. Try `sm set <seconds>` or `sm off`.")

    @sm.command(description="Set the slowmode in the current channel.")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    @app_commands.describe(seconds="Slowmode interval in seconds.")
    async def set(
        self, ctx: commands.Context, seconds: commands.Range[int, 0, MAX_SLOWMODE_SECONDS]
    ) -> None:
        await ctx.channel.edit(slowmode_delay=seconds, reason=f"Slowmode by {ctx.author}")
        await ctx.send(f"Channel slowmode set to {seconds} seconds.")

    @sm.command(description="Disable slowmode in the current channel.")
    @commands.guild_only()
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def off(self, ctx: commands.Context) -> None:
        await ctx.channel.edit(slowmode_delay=0, reason=f"Slowmode off by {ctx.author}")
        await ctx.send("Channel slowmode disabled.")


async def setup(bot: Flyxbot) -> None:
    await bot.add_cog(Moderation(bot))


if __name__ == "__main__":
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    guild = SimpleNamespace(owner_id=1)

    def person(user_id: int, rank: int) -> SimpleNamespace:
        return SimpleNamespace(
            id=user_id,
            guild=guild,
            top_role=rank,
            mention="@x",
            guild_permissions=discord.Permissions.all(),
            kick=AsyncMock(),
            ban=AsyncMock(),
        )

    def punished(command: str, author: SimpleNamespace, member: SimpleNamespace, *args) -> bool:
        """Run a command, losing any roulette, and return whether it kicked or banned."""
        ctx = SimpleNamespace(author=author, me=person(99, 9), send=AsyncMock())
        with patch("random.randint", return_value=6):
            try:
                asyncio.run(
                    getattr(Moderation, command).callback(Moderation(None), ctx, member, *args)
                )
            except commands.UserInputError:
                assert ctx.send.await_count == 0
        return bool(member.kick.await_count + member.ban.await_count)

    for command, *args in (("kick",), ("ban",), ("modroulette",), ("modroulette", "ban")):
        assert punished(command, person(2, 5), person(3, 4), *args)
        assert not punished(command, person(2, 5), person(3, 5), *args), "hit a peer"
        assert not punished(command, person(2, 5), person(3, 6), *args), "hit a superior"
        assert punished(command, person(1, 0), person(3, 6), *args), "the owner outranks all"

    def purged(count: int, user_id: int | None = None) -> list[int]:
        """Run purge on a made-up channel and return the IDs it deleted."""

        async def history(*, limit: int, oldest_first: bool, **_: object):
            assert not oldest_first, "would delete the oldest messages instead of the newest"
            # Newest first: (ID, author, pinned, type).
            for message_id, author_id, pinned, kind in (
                (6, 10, False, discord.MessageType.default),
                (5, 11, False, discord.MessageType.reply),
                (4, 10, True, discord.MessageType.default),
                (3, 11, False, discord.MessageType.thread_starter_message),
                (2, 10, False, discord.MessageType.default),
                (1, 11, False, discord.MessageType.default),
            )[:limit]:
                author = SimpleNamespace(id=author_id)
                yield SimpleNamespace(id=message_id, author=author, pinned=pinned, type=kind)

        channel = SimpleNamespace(history=history, delete_messages=AsyncMock())
        ctx = SimpleNamespace(
            author="mod", channel=channel, message=None, defer=AsyncMock(), send=AsyncMock()
        )
        user = SimpleNamespace(id=user_id) if user_id else None
        asyncio.run(Moderation.purge.callback(Moderation(None), ctx, count, user))
        assert ctx.send.await_count == 1
        if not channel.delete_messages.await_count:
            return []
        return [message.id for message in channel.delete_messages.await_args.args[0]]

    assert purged(2) == [6, 5]
    assert purged(100) == [6, 5, 2, 1], "pinned and undeletable messages stay"
    assert purged(1, 11) == [5]
    assert purged(100, 10) == [6, 2]
    assert purged(100, 12) == []
    print("ok")
