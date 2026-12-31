"""Roulette: a one-in-six chance of a kick or a ban, with a way back in after a kick."""

from __future__ import annotations

import logging
import random
import sqlite3
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Literal

import discord
from discord.ext import commands

from cogs.levels import DB_PATH, open_db

if TYPE_CHECKING:
    from bot import Flyxbot

log = logging.getLogger(__name__)

#: A roulette round loses on exactly one of these faces.
ROULETTE_SIDES = 6

#: How long a loser's invite works, and how long their roles wait for them.
RETURN_SECONDS = 7 * 24 * 60 * 60


async def play_roulette(
    ctx: commands.Context,
    member: discord.Member,
    action: Literal["kick", "ban"],
    before_removal: Callable[[], Awaitable[None]] | None = None,
) -> bool:
    """Spin once; on the losing face, kick or ban ``member``. Returns whether they lost."""
    if random.randint(1, ROULETTE_SIDES) != ROULETTE_SIDES:
        await ctx.send(f"*click* - {member.mention} lives to see another day.")
        return False

    done = {"kick": "kicked", "ban": "banned"}[action]
    await ctx.send(f"{member.mention} lost {action} roulette and was {done}.")
    if before_removal is not None:
        await before_removal()
    if action == "kick":
        await member.kick(reason="Lost kick roulette.")
    else:
        await member.ban(reason="Lost ban roulette.", delete_message_seconds=0)
    return True


def create_table(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS roulette_roles ("
        "guild_id INTEGER, user_id INTEGER, kicked_at INTEGER NOT NULL, role_ids TEXT NOT NULL, "
        "PRIMARY KEY (guild_id, user_id)) WITHOUT ROWID"
    )


def save_roles(db: sqlite3.Connection, member: discord.Member) -> None:
    db.execute(
        "INSERT OR REPLACE INTO roulette_roles VALUES (?, ?, ?, ?)",
        (
            member.guild.id,
            member.id,
            int(time.time()),
            " ".join(str(role.id) for role in member.roles),
        ),
    )


def take_roles(db: sqlite3.Connection, guild_id: int, user_id: int) -> list[int]:
    """The role IDs waiting for someone, forgetting them so they're only given back once."""
    row = db.execute(
        "DELETE FROM roulette_roles WHERE guild_id = ? AND user_id = ? "
        "RETURNING kicked_at, role_ids",
        (guild_id, user_id),
    ).fetchone()
    if row is None or time.time() - row[0] > RETURN_SECONDS:
        return []
    return [int(role_id) for role_id in row[1].split()]


class Roulette(commands.Cog):
    def __init__(self, bot: Flyxbot, db: sqlite3.Connection) -> None:
        self.bot = bot
        self.db = db

    async def cog_unload(self) -> None:
        self.db.close()

    async def send_invite(self, ctx: commands.Context) -> None:
        """DM the loser a way back in. The kick goes ahead even if this doesn't work."""
        member, guild = ctx.author, ctx.guild
        if member.id == guild.owner_id or member.top_role >= guild.me.top_role:
            return  # The kick is about to fail, so they won't need one.

        # Threads can't have invites of their own.
        is_thread = isinstance(ctx.channel, discord.Thread)
        channel = ctx.channel.parent if is_thread else ctx.channel
        try:
            invite = await channel.create_invite(
                max_age=RETURN_SECONDS, max_uses=1, reason=f"{member} lost kick roulette"
            )
            # This has to come before the kick: bots can't DM people they share no server with.
            await member.send(
                f"You lost kick roulette in {guild.name}. Come back within 7 days and you'll "
                f"get your roles back: {invite.url}"
            )
        except discord.HTTPException as exc:
            log.info("Couldn't send %s an invite after roulette: %s", member, exc)
            await ctx.send("I couldn't DM them an invite, so somebody else will have to.")

    @commands.hybrid_group(invoke_without_command=True)
    @commands.guild_only()
    async def roulette(self, ctx: commands.Context) -> None:
        """Games of chance with consequences"""
        await ctx.send("Roulette. Try `roulette kick` or `roulette ban`.")

    @roulette.command(description="Play a game of kick roulette.")
    @commands.guild_only()
    async def kick(self, ctx: commands.Context) -> None:
        if await play_roulette(ctx, ctx.author, "kick", lambda: self.send_invite(ctx)):
            # Only after the kick worked. Roles saved for a kick that failed would still be
            # waiting if a moderator kicked them later.
            save_roles(self.db, ctx.author)

    @roulette.command(description="Play a game of ban roulette.")
    @commands.guild_only()
    async def ban(self, ctx: commands.Context) -> None:
        await play_roulette(ctx, ctx.author, "ban")

    # ponytail: misses anyone who rejoins while the bot is offline. Check everyone still in
    # roulette_roles from on_ready if that ever matters.
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        role_ids = take_roles(self.db, member.guild.id, member.id)
        # Leaves out roles that are gone, too high for the bot, or run by an integration.
        roles = [
            role
            for role_id in role_ids
            if (role := member.guild.get_role(role_id)) and role.is_assignable()
        ]
        if not roles:
            return
        try:
            # All in one request, so the action log gets one entry instead of one per role.
            await member.add_roles(*roles, reason="Came back from kick roulette", atomic=False)
        except discord.HTTPException as exc:
            log.warning("Couldn't give %s their roles back %s: %s", member, role_ids, exc)


async def setup(bot: Flyxbot) -> None:
    DB_PATH.parent.mkdir(exist_ok=True)
    db = open_db(DB_PATH)
    create_table(db)
    await bot.add_cog(Roulette(bot, db))


if __name__ == "__main__":
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch

    db = open_db(":memory:")
    create_table(db)
    cog = Roulette(None, db)

    def role(role_id: int, *, assignable: bool = True) -> SimpleNamespace:
        return SimpleNamespace(id=role_id, is_assignable=lambda: assignable)

    # 5 was deleted while they were gone.
    server_roles = {1: role(1, assignable=False), 2: role(2), 3: role(3)}
    guild = SimpleNamespace(
        id=1, name="Home", owner_id=99, me=SimpleNamespace(top_role=9), get_role=server_roles.get
    )
    refused = discord.Forbidden(Mock(status=403, reason=""), "no")

    def person(user_id: int = 7, rank: int = 1) -> Mock:
        roles = [role(i) for i in (1, 2, 3, 5)]
        return Mock(
            id=user_id, guild=guild, top_role=rank, roles=roles, mention="@x",
            kick=AsyncMock(), ban=AsyncMock(), send=AsyncMock(), add_roles=AsyncMock(),
        )  # fmt: skip

    def spin(member: Mock, face: int = 6, command: str = "kick") -> SimpleNamespace:
        order = Mock()
        order.attach_mock(member.send, "dm")
        order.attach_mock(member.kick, "kick")
        invite = SimpleNamespace(url="https://discord.gg/x")
        channel = SimpleNamespace(create_invite=AsyncMock(return_value=invite))
        ctx = SimpleNamespace(author=member, guild=guild, channel=channel, send=AsyncMock())
        with patch("random.randint", return_value=face):
            asyncio.run(getattr(Roulette, command).callback(cog, ctx))
        ctx.order = [call[0] for call in order.mock_calls]
        return ctx

    def returned(user_id: int = 7, *, days: float = 0) -> list[int]:
        """Rejoin after ``days`` and return the IDs of the roles given back."""
        member = person(user_id)
        later = time.time() + days * 86400
        with patch("time.time", return_value=later):
            asyncio.run(cog.on_member_join(member))
        return [r.id for call in member.add_roles.await_args_list for r in call.args]

    spin(person(), face=5)
    assert returned() == [], "a survivor had roles saved"

    assert spin(person()).order == ["dm", "kick"], "a DM after the kick wouldn't arrive"
    assert returned() == [2, 3]
    assert returned() == [], "roles came back twice"

    spin(person())
    assert returned(8) == [], "someone else got the roles"
    assert returned(days=8) == [], "roles outlasted the invite"

    ctx = spin(person(), command="ban")
    assert ctx.author.ban.await_count == 1
    assert ctx.order == [] and returned() == [], "ban roulette has no way back"

    closed = person()
    closed.send.side_effect = refused
    ctx = spin(closed)
    assert closed.kick.await_count == 1, "closed DMs saved them from the kick"
    assert ctx.send.await_count == 2 and returned() == [2, 3]

    boss = person(rank=9)
    boss.kick.side_effect = refused
    try:
        spin(boss)
    except discord.Forbidden:
        assert boss.send.await_count == 0, "invited someone who can't be kicked"
        assert returned() == [], "a kick that failed left roles waiting"
    else:
        raise AssertionError("the failed kick was hidden")
    print("ok")
