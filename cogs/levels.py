"""Levels: members earn XP by chatting, with a rank command and a leaderboard.

The XP per message, the cooldown, and the level formula all match MEE6's, so XP brought
over from it gives everyone the level they already had.
"""

from __future__ import annotations

import contextlib
import random
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from bot import Flyxbot

DB_PATH = Path(__file__).parent.parent / "data" / "flyxbot.db"

XP_PER_MESSAGE = (15, 25)
#: Only one message in this many seconds earns XP, so spamming doesn't pay.
COOLDOWN_SECONDS = 60
PAGE_SIZE = 10


def progress(xp: int) -> tuple[int, int, int]:
    """``(level, XP earned since reaching it, XP needed from it to the next)``."""
    level = 0
    while xp >= (needed := 5 * level**2 + 50 * level + 100):
        xp -= needed
        level += 1
    return level, xp, needed


# ponytail: SQLite blocks the event loop, against this repo's usual rule. A write takes well
# under a millisecond in WAL mode and the cooldown limits how many there are; move it to a
# thread if the bot ever joins servers big enough to notice.
def open_db(path: Path | str) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute(
        "CREATE TABLE IF NOT EXISTS xp ("
        "guild_id INTEGER, user_id INTEGER, xp INTEGER NOT NULL, "
        "PRIMARY KEY (guild_id, user_id)) WITHOUT ROWID"
    )
    return db


def add_xp(db: sqlite3.Connection, guild_id: int, user_id: int, amount: int) -> int:
    """Add XP and return the member's new total."""
    (total,) = db.execute(
        "INSERT INTO xp VALUES (?, ?, ?) "
        "ON CONFLICT DO UPDATE SET xp = xp + excluded.xp RETURNING xp",
        (guild_id, user_id, amount),
    ).fetchone()
    return total


class Levels(commands.Cog):
    def __init__(self, bot: Flyxbot, db: sqlite3.Connection) -> None:
        self.bot = bot
        self.db = db
        self.cooldown = commands.CooldownMapping.from_cooldown(
            1, COOLDOWN_SECONDS, commands.BucketType.member
        )

    async def cog_unload(self) -> None:
        self.db.close()

    def standings(self, guild: discord.Guild) -> list[tuple[discord.Member, int]]:
        """Everyone with XP who's still in the server, highest first.

        People who left keep their XP in the database in case they come back.
        """
        rows = self.db.execute(
            "SELECT user_id, xp FROM xp WHERE guild_id = ? ORDER BY xp DESC, user_id", (guild.id,)
        )
        return [(member, xp) for user_id, xp in rows if (member := guild.get_member(user_id))]

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        author = message.author
        # Webhooks and DMs have a User as their author, not a Member.
        if not isinstance(author, discord.Member) or author.bot or message.is_system():
            return
        if self.cooldown.update_rate_limit(message):
            return

        gained = random.randint(*XP_PER_MESSAGE)
        total = add_xp(self.db, message.guild.id, author.id, gained)
        level = progress(total)[0]
        if level > progress(total - gained)[0]:
            # The bot can read some channels it can't post in.
            with contextlib.suppress(discord.Forbidden):
                await message.channel.send(
                    f"GG {author.mention}, you just advanced to level {level}!"
                )

    @commands.hybrid_command()
    @commands.guild_only()
    @app_commands.describe(member="Whose rank to show. Defaults to you.")
    async def rank(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        """Shows a member's level and rank"""
        member = member or ctx.author
        standings = self.standings(ctx.guild)
        place = next((n for n, (other, _) in enumerate(standings, 1) if other.id == member.id), 0)
        if not place:
            raise commands.UserInputError(f"{member.display_name} hasn't earned any XP yet.")

        xp = standings[place - 1][1]
        level, current, needed = progress(xp)
        embed = discord.Embed(
            title=f"Level {level}", description=f"{current:,} / {needed:,} XP to level {level + 1}"
        )
        embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
        embed.add_field(name="Rank", value=f"#{place}")
        embed.add_field(name="Total XP", value=f"{xp:,}")
        await ctx.send(embed=embed)

    @commands.hybrid_command()
    @commands.guild_only()
    @app_commands.describe(page="Which page of the leaderboard to show.")
    async def levels(self, ctx: commands.Context, page: commands.Range[int, 1] = 1) -> None:
        """Shows the server's leaderboard"""
        standings = self.standings(ctx.guild)
        if not standings:
            raise commands.UserInputError("Nobody has earned any XP yet.")
        pages = -(-len(standings) // PAGE_SIZE)
        if page > pages:
            raise commands.UserInputError(f"The leaderboard only has {pages} page(s).")

        start = (page - 1) * PAGE_SIZE
        lines = [
            f"**{place}.** {discord.utils.escape_markdown(member.display_name)} - "
            f"level {progress(xp)[0]} ({xp:,} XP)"
            for place, (member, xp) in enumerate(standings[start : start + PAGE_SIZE], start + 1)
        ]
        embed = discord.Embed(title=f"{ctx.guild.name} leaderboard", description="\n".join(lines))
        embed.set_footer(text=f"Page {page} of {pages}")
        await ctx.send(embed=embed)


async def setup(bot: Flyxbot) -> None:
    DB_PATH.parent.mkdir(exist_ok=True)
    await bot.add_cog(Levels(bot, open_db(DB_PATH)))


if __name__ == "__main__":
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch

    # Totals and levels as MEE6 reported them; its numbers have to keep meaning the same thing.
    assert progress(0) == (0, 0, 100)
    assert progress(99) == (0, 99, 100)
    assert progress(100) == (1, 0, 155)
    assert progress(1302) == (5, 152, 475)
    assert progress(206648) == (45, 5798, 12475)

    db = open_db(":memory:")
    assert add_xp(db, 1, 7, 20) == 20
    assert add_xp(db, 1, 7, 20) == 40
    assert add_xp(db, 2, 7, 20) == 20, "XP leaked between servers"

    async def scenario() -> None:
        cog = Levels(None, db)

        async def send(author: Mock, at: float) -> int:
            """Send a message ``at`` seconds in and return how many level-ups it posted."""
            message = SimpleNamespace(
                author=author,
                guild=SimpleNamespace(id=3),
                channel=SimpleNamespace(send=AsyncMock()),
                is_system=lambda: False,
            )
            with patch("time.time", lambda: 1000 + at):
                await cog.on_message(message)
            return message.channel.send.await_count

        def xp_of(user_id: int) -> int:
            return add_xp(db, 3, user_id, 0)

        person = Mock(spec=discord.Member, id=7, bot=False, mention="@x")
        assert await send(person, 0) == 0
        first = xp_of(7)
        assert XP_PER_MESSAGE[0] <= first <= XP_PER_MESSAGE[1]
        await send(person, 40)
        assert xp_of(7) == first, "a second message inside the cooldown earned XP"
        await send(person, 61)
        assert xp_of(7) > first, "chatting during the cooldown made it longer"

        await send(Mock(spec=discord.Member, id=8, bot=True), 0)
        await send(Mock(spec=discord.User, id=9, bot=False), 0)
        assert xp_of(8) == xp_of(9) == 0, "a bot or webhook earned XP"

        add_xp(db, 3, 10, 99)
        almost = Mock(spec=discord.Member, id=10, bot=False, mention="@y")
        assert await send(almost, 0) == 1
        assert await send(almost, 61) == 0

    asyncio.run(scenario())

    members = {i: SimpleNamespace(id=i) for i in (1, 3)}
    for user_id, xp in ((1, 50), (2, 90), (3, 70)):
        add_xp(db, 4, user_id, xp)
    standings = Levels(None, db).standings(SimpleNamespace(id=4, get_member=members.get))
    assert [(m.id, xp) for m, xp in standings] == [(3, 70), (1, 50)], "2 has left the server"
    print("ok")
