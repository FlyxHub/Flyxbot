"""Action log: post what happens in the server to one channel."""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from cogs.listeners import field_value
from config import settings

if TYPE_CHECKING:
    from bot import Flyxbot

log = logging.getLogger(__name__)

#: Role attributes worth logging. Position is left out on purpose: moving one role
#: makes Discord send an update for every role it passes.
ROLE_ATTRIBUTES = {
    "name": "Name",
    "colour": "Color",
    "hoist": "Shown separately",
    "mentionable": "Mentionable",
}


def role_changes(before: discord.Role, after: discord.Role) -> list[str]:
    """One line per difference between two versions of a role."""
    changes = [
        f"{label}: {getattr(before, name)} \N{RIGHTWARDS ARROW} {getattr(after, name)}"
        for name, label in ROLE_ATTRIBUTES.items()
        if getattr(before, name) != getattr(after, name)
    ]
    # Iterating Permissions gives (name, allowed) pairs.
    for permission, allowed in sorted(set(after.permissions) - set(before.permissions)):
        changes.append(f"{'Granted' if allowed else 'Removed'}: {permission.replace('_', ' ')}")
    return changes


class ActionLog(commands.Cog):
    def __init__(self, bot: Flyxbot) -> None:
        self.bot = bot

    def channel_for(self, guild_id: int | None) -> discord.TextChannel | None:
        """The log channel, but only for its own server, so no other server's events leak in."""
        channel = self.bot.get_channel(settings.log_channel_id)
        if isinstance(channel, discord.TextChannel) and channel.guild.id == guild_id:
            return channel
        return None

    async def record(
        self,
        guild: discord.Guild,
        title: str,
        description: str = "",
        *,
        user: discord.abc.User | None = None,
        fields: dict[str, str] | None = None,
        files: list[discord.File] | None = None,
    ) -> None:
        channel = self.channel_for(guild.id)
        if channel is None:
            return

        embed = discord.Embed(
            title=title, description=description[:4096], timestamp=discord.utils.utcnow()
        )
        if user is not None:
            embed.set_author(name=str(user), icon_url=user.display_avatar.url)
            embed.set_footer(text=f"User ID: {user.id}")
        for name, value in (fields or {}).items():
            embed.add_field(name=name, value=field_value(value))

        try:
            await channel.send(embed=embed, files=files or [])
        except discord.HTTPException as exc:
            log.warning("Couldn't post %r to the action log: %s", title, exc)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if not isinstance(self.bot.get_channel(settings.log_channel_id), discord.TextChannel):
            log.warning("Action log channel not found; check LOG_CHANNEL_ID in .env")

    # Messages

    async def deleted_images(self, message: discord.Message) -> list[discord.File]:
        """Copies of a deleted message's images, as far as Discord still has them."""
        channel = self.channel_for(message.guild.id)
        if channel is None or not channel.permissions_for(message.guild.me).attach_files:
            return []

        files = []
        budget = message.guild.filesize_limit
        for attachment in message.attachments:
            is_image = (attachment.content_type or "").startswith("image/")
            if not is_image or attachment.size > budget:
                continue
            with contextlib.suppress(discord.HTTPException):
                files.append(
                    await attachment.to_file(use_cached=True, spoiler=attachment.is_spoiler())
                )
                budget -= attachment.size
        return files

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        if self.channel_for(payload.guild_id) is None:
            return
        if payload.channel_id == settings.log_channel_id:
            return

        fields = {"Channel": f"<#{payload.channel_id}>"}
        message = payload.cached_message
        if message is None:
            await self.record(
                self.bot.get_guild(payload.guild_id),
                "Message deleted",
                "*I no longer had a copy of this message, so I can't show it.*",
                fields=fields,
            )
            return
        if message.author.bot:
            return

        if message.attachments:
            fields["Attachments"] = "\n".join(a.filename for a in message.attachments)
        await self.record(
            message.guild,
            "Message deleted",
            message.content or "*(no text content)*",
            user=message.author,
            fields=fields,
            files=await self.deleted_images(message),
        )

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        if self.channel_for(payload.guild_id) is None:
            return
        await self.record(
            self.bot.get_guild(payload.guild_id),
            "Messages bulk deleted",
            f"{len(payload.message_ids)} messages deleted in <#{payload.channel_id}>",
        )

    # ponytail: only sees messages still in discord.py's cache (the last 1000 since startup),
    # because nothing else knows the old text. Raise max_messages in bot.py if edits go missing.
    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        # Edit events also fire for embed/attachment updates, where nothing was typed.
        if before.guild is None or before.author.bot or before.content == after.content:
            return
        await self.record(
            before.guild,
            "Message edited",
            f"In {before.channel.mention}. [Jump to message]({after.jump_url})",
            user=before.author,
            fields={"Before": before.content, "After": after.content},
        )

    # Members

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        created = discord.utils.format_dt(member.created_at, "R")
        await self.record(
            member.guild,
            "Member joined",
            member.mention,
            user=member,
            fields={"Account created": created},
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self.record(member.guild, "Member left", member.mention, user=member)

    @commands.Cog.listener()
    async def on_member_ban(
        self, guild: discord.Guild, user: discord.User | discord.Member
    ) -> None:
        await self.record(guild, "Member banned", user.mention, user=user)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        await self.record(guild, "Member unbanned", user.mention, user=user)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        guild = after.guild
        if before.nick != after.nick:
            await self.record(
                guild,
                "Nickname changed",
                after.mention,
                user=after,
                fields={"Before": before.nick or "None", "After": after.nick or "None"},
            )

        for title, roles in (
            ("Role added", set(after.roles) - set(before.roles)),
            ("Role removed", set(before.roles) - set(after.roles)),
        ):
            if roles:
                names = ", ".join(role.mention for role in roles)
                await self.record(guild, title, f"{after.mention}: {names}", user=after)

        # is_timed_out() is already false for a timeout that ran out by itself, so a later,
        # unrelated update doesn't get reported as someone lifting it.
        if after.is_timed_out() and before.timed_out_until != after.timed_out_until:
            until = discord.utils.format_dt(after.timed_out_until, "f")
            await self.record(
                guild, "Member timed out", f"{after.mention} until {until}", user=after
            )
        elif before.is_timed_out() and not after.is_timed_out():
            await self.record(guild, "Timeout removed", after.mention, user=after)

    # Roles and channels

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        await self.record(role.guild, "Role created", role.mention)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await self.record(role.guild, "Role deleted", role.name)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        if changes := role_changes(before, after):
            await self.record(after.guild, "Role updated", "\n".join([after.mention, *changes]))

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        await self.record(channel.guild, "Channel created", f"{channel.mention} ({channel.name})")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        await self.record(channel.guild, "Channel deleted", channel.name)

    # Voice

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        # Muting, deafening, and streaming fire this too, without a channel change.
        if before.channel == after.channel:
            return
        if before.channel is None:
            title, where = "Joined voice", after.channel.mention
        elif after.channel is None:
            title, where = "Left voice", before.channel.mention
        else:
            title = "Moved voice channel"
            where = f"{before.channel.mention} \N{RIGHTWARDS ARROW} {after.channel.mention}"
        await self.record(member.guild, title, f"{member.mention}: {where}", user=member)


async def setup(bot: Flyxbot) -> None:
    if settings.log_channel_id:
        await bot.add_cog(ActionLog(bot))


if __name__ == "__main__":
    import asyncio
    import datetime as dt
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    def role(**changes: object) -> SimpleNamespace:
        values = {
            "name": "Mod",
            "colour": "#000000",
            "hoist": False,
            "mentionable": False,
            "position": 1,
            "permissions": discord.Permissions(kick_members=True),
        }
        return SimpleNamespace(**values | changes)

    assert role_changes(role(), role(position=2)) == []
    assert role_changes(role(), role(name="Admin")) == ["Name: Mod \N{RIGHTWARDS ARROW} Admin"]
    swapped = role(permissions=discord.Permissions(ban_members=True))
    assert role_changes(role(), swapped) == ["Granted: ban members", "Removed: kick members"]

    def member(*, nick: str | None = None, roles: tuple = (), timeout: int = 0) -> SimpleNamespace:
        """``timeout`` is how many minutes from now it ends; 0 is none, negative is expired."""
        until = discord.utils.utcnow() + dt.timedelta(minutes=timeout) if timeout else None
        return SimpleNamespace(
            nick=nick,
            roles=[SimpleNamespace(mention=r) if isinstance(r, str) else r for r in roles],
            timed_out_until=until,
            is_timed_out=lambda: timeout > 0,
            guild=None,
            mention="@x",
        )

    def titles(listener: str, *args: object) -> list[str]:
        cog = ActionLog(None)
        cog.record = AsyncMock()
        asyncio.run(getattr(cog, listener)(*args))
        return [call.args[1] for call in cog.record.await_args_list]

    fan = type("R", (), {"mention": "@fan"})()
    assert titles("on_member_update", member(), member(nick="Al")) == ["Nickname changed"]
    assert titles("on_member_update", member(), member(roles=(fan,))) == ["Role added"]
    assert titles("on_member_update", member(roles=(fan,)), member()) == ["Role removed"]
    assert titles("on_member_update", member(), member(timeout=5)) == ["Member timed out"]
    assert titles("on_member_update", member(timeout=5), member()) == ["Timeout removed"]
    assert titles("on_member_update", member(timeout=-5), member()) == []

    here, there = (SimpleNamespace(channel=SimpleNamespace(mention=m)) for m in ("#a", "#b"))
    nowhere = SimpleNamespace(channel=None)
    person = member()
    assert titles("on_voice_state_update", person, nowhere, here) == ["Joined voice"]
    assert titles("on_voice_state_update", person, here, nowhere) == ["Left voice"]
    assert titles("on_voice_state_update", person, here, there) == ["Moved voice channel"]
    assert titles("on_voice_state_update", person, here, here) == []

    # Another server's events must never reach the log channel.
    channel = Mock(spec=discord.TextChannel, guild=SimpleNamespace(id=1), send=AsyncMock())
    cog = ActionLog(SimpleNamespace(get_channel=lambda _: channel))
    asyncio.run(cog.record(SimpleNamespace(id=2), "secret"))
    channel.send.assert_not_awaited()
    asyncio.run(cog.record(SimpleNamespace(id=1), "hello", fields={"Empty": ""}))
    channel.send.assert_awaited_once()
    print("ok")
