"""Phoenem Wrapped: a yearly recap for members with the Phoenem role.

The owner's ``>wrapped scan`` reads the year's messages once and keeps what the recap
counts. It never stores what anyone wrote, only who, when, the emoji, and who they replied to.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import re
import sqlite3
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from cogs.flashback import TZ
from cogs.levels import DB_PATH, open_db
from config import settings

if TYPE_CHECKING:
    from bot import Flyxbot

log = logging.getLogger(__name__)

#: How often a running scan updates its progress message.
REPORT_SECONDS = 10

#: One picture: a symbol with its skin tone and tags.
_SYMBOL = (
    r"[\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\U0001F000-\U0001FAFF]"
    r"[\uFE0F\U0001F3FB-\U0001F3FF]*[\U000E0020-\U000E007F]*"
)
#: A custom emoji (its ID is the group), a flag, a keycap, or symbols joined into one emoji.
EMOJI = re.compile(
    r"<a?:\w+:(\d+)>"
    r"|[\U0001F1E6-\U0001F1FF]{2}"
    r"|[0-9#*]\uFE0F?\u20E3"
    rf"|{_SYMBOL}(?:\u200D{_SYMBOL})*"
)


def find_emoji(content: str) -> set[str]:
    """Every emoji in a message, once each, with custom ones as their ID."""
    found = set()
    for match in EMOJI.finditer(content):
        emoji = match[1] or match[0]
        # Whether a plain emoji carries this invisible mark depends on the device that sent it.
        found.add(emoji if "\u200d" in emoji else emoji.replace("\ufe0f", ""))
    return found


def current_year(now: dt.datetime) -> int:
    """The year to recap. January still shows the one that just ended."""
    return now.year - (now.month == 1)


def year_bounds(year: int) -> tuple[int, int]:
    """The message IDs a year starts and ends at; the end isn't part of it."""
    start, end = (
        discord.utils.time_snowflake(dt.datetime(y, 1, 1, tzinfo=TZ)) for y in (year, year + 1)
    )
    return start, end


def create_tables(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS wrapped_messages ("
        "channel_id INTEGER, id INTEGER, author_id INTEGER NOT NULL, reply_to INTEGER, "
        "emoji TEXT NOT NULL, PRIMARY KEY (channel_id, id)) WITHOUT ROWID"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS wrapped_quotes ("
        "message_id INTEGER, user_id INTEGER, PRIMARY KEY (message_id, user_id)) WITHOUT ROWID"
    )


def store(db: sqlite3.Connection, message: discord.Message) -> None:
    """Keep what the recap needs from one message. Storing it again changes nothing."""
    if message.channel.id == settings.wrapped_quotes_channel_id:
        # Not message.mentions, which also has whoever a reply pinged.
        db.executemany(
            "INSERT OR IGNORE INTO wrapped_quotes VALUES (?, ?)",
            [(message.id, user_id) for user_id in set(message.raw_mentions)],
        )

    author = message.author
    if author.bot or message.webhook_id or message.is_system():
        return
    reply_to = None
    if message.type is discord.MessageType.reply:
        original = message.reference and message.reference.resolved
        if isinstance(original, discord.Message) and original.author.id != author.id:
            reply_to = original.author.id
    db.execute(
        "INSERT OR IGNORE INTO wrapped_messages VALUES (?, ?, ?, ?, ?)",
        (
            message.channel.id,
            message.id,
            author.id,
            reply_to,
            " ".join(sorted(find_emoji(message.content))),
        ),
    )


async def readable_channels(
    guild: discord.Guild, since: dt.datetime, skipped: list[discord.abc.GuildChannel]
) -> AsyncIterator[discord.abc.MessageableChannel]:
    """Every channel and public thread the bot can read; the rest end up in ``skipped``."""
    for channel in guild.channels:
        if isinstance(channel, discord.CategoryChannel):
            continue
        allowed = channel.permissions_for(guild.me)
        # Discord answers with no messages, not an error, when only the history is off limits.
        readable = allowed.read_messages and allowed.read_message_history
        if isinstance(channel, discord.VoiceChannel | discord.StageChannel):
            readable = readable and allowed.connect
        if not readable:
            skipped.append(channel)
            continue

        if not isinstance(channel, discord.ForumChannel):
            yield channel
        if isinstance(channel, discord.TextChannel | discord.ForumChannel):
            for thread in channel.threads:
                if not thread.is_private():
                    yield thread
            async for thread in channel.archived_threads(limit=None):
                # Newest first, and nothing gets posted in a thread once it's archived.
                if thread.archive_timestamp < since:
                    break
                yield thread


class Wrapped(commands.Cog):
    def __init__(self, bot: Flyxbot, db: sqlite3.Connection) -> None:
        self.bot = bot
        self.db = db
        self.scanning = asyncio.Lock()

    async def cog_unload(self) -> None:
        self.db.close()

    @commands.group(invoke_without_command=True)
    @commands.guild_only()
    async def wrapped(self, ctx: commands.Context) -> None:
        """Phoenem Wrapped"""

    @wrapped.command()
    @commands.guild_only()
    @commands.is_owner()
    async def scan(self, ctx: commands.Context) -> None:
        """Read this year's messages for Phoenem Wrapped. Run it again to pick up new ones."""
        if ctx.guild.get_role(settings.wrapped_role_id) is None:
            raise commands.UserInputError("The Phoenem role isn't in this server.")
        if self.scanning.locked():
            raise commands.UserInputError("A scan is already running.")
        async with self.scanning:
            await self.run_scan(ctx)

    async def run_scan(self, ctx: commands.Context) -> None:
        year = current_year(dt.datetime.now(TZ))
        start, end = year_bounds(year)
        status = await ctx.send(f"Scanning {year}. This can take a while.")
        read = channels = 0
        skipped: list[discord.abc.GuildChannel] = []
        failed: list[discord.abc.MessageableChannel] = []
        next_report = time.monotonic() + REPORT_SECONDS

        since = discord.utils.snowflake_time(start)
        async for channel in readable_channels(ctx.guild, since, skipped):
            after = start - 1
            # Quotes are always read from the start, so changing which channel they're in works.
            if channel.id != settings.wrapped_quotes_channel_id:
                # Oldest first, so whatever an interrupted scan stored has no gaps before it.
                (newest,) = self.db.execute(
                    "SELECT MAX(id) FROM wrapped_messages WHERE channel_id = ? AND id < ?",
                    (channel.id, end),
                ).fetchone()
                after = max(after, newest or 0)
            try:
                async for message in channel.history(
                    limit=None,
                    after=discord.Object(after),
                    before=discord.Object(end),
                    oldest_first=True,
                ):
                    store(self.db, message)
                    read += 1
                    if time.monotonic() >= next_report:
                        with contextlib.suppress(discord.HTTPException):
                            await status.edit(
                                content=f"Scanning {year}: {read:,} new messages so far, "
                                f"{channels} channels and threads done."
                            )
                        next_report = time.monotonic() + REPORT_SECONDS
            except discord.HTTPException as exc:
                log.warning("Wrapped couldn't finish reading #%s: %s", channel, exc)
                failed.append(channel)
            channels += 1

        lines = [f"Scanned {year}: {read:,} messages in {channels} channels and threads."]
        if skipped:
            log.info("Wrapped can't read: %s", ", ".join(f"#{c}" for c in skipped))
            lines.append(f"I'm not allowed to read {len(skipped)} channel(s); the log has a list.")
        if failed:
            lines.append(f"{len(failed)} channel(s) stopped partway. Run it again to finish them.")
        # Without this, a quotes channel the bot can't see would look like nobody was quoted.
        quotes = ctx.guild.get_channel(settings.wrapped_quotes_channel_id)
        if quotes is None or quotes in skipped or quotes in failed:
            lines.append("**I couldn't read the quotes channel, so quote counts are wrong.**")
        await ctx.send("\n".join(lines))


async def setup(bot: Flyxbot) -> None:
    if settings.wrapped_role_id and settings.wrapped_quotes_channel_id:
        DB_PATH.parent.mkdir(exist_ok=True)
        db = open_db(DB_PATH)
        create_tables(db)
        await bot.add_cog(Wrapped(bot, db))


if __name__ == "__main__":
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    assert find_emoji("no emoji: 12, #1, :)") == set()
    assert find_emoji("\U0001f602\U0001f602 <:pog:123> <a:dance:456>") == {
        "\U0001f602",
        "123",
        "456",
    }
    assert find_emoji("\u2764\ufe0f") == find_emoji("\u2764") == {"\u2764"}
    # A flag, a keycap, a skin tone, and joined symbols are each one emoji.
    for whole in (
        "\U0001f1fa\U0001f1f8",
        "1\u20e3",
        "\U0001f44d\U0001f3fd",
        "\u2764\ufe0f\u200d\U0001f525",
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",
    ):
        assert find_emoji(f"a{whole}b") == {whole}, ascii(whole)

    assert current_year(dt.datetime(2026, 12, 29)) == 2026
    assert current_year(dt.datetime(2027, 1, 31)) == 2026
    assert current_year(dt.datetime(2027, 2, 1)) == 2027
    assert year_bounds(2026)[1] == year_bounds(2027)[0]

    ROLE, QUOTES, CHAT = 1, 2, 3
    PEOPLE = {n: SimpleNamespace(id=n, bot=n == 99) for n in (10, 11, 12, 99)}
    YEAR = current_year(dt.datetime.now(TZ))
    START, END = year_bounds(YEAR)

    def fake_message(channel: Mock, id: int, author: int, content: str = "", **extra) -> Mock:
        return Mock(
            spec=discord.Message,
            **{
                "id": id,
                "channel": channel,
                "author": PEOPLE[author],
                "content": content,
                "raw_mentions": [int(n) for n in re.findall(r"<@!?(\d+)>", content)],
                "webhook_id": None,
                "is_system": lambda: False,
                "type": discord.MessageType.default,
                "reference": None,
                **extra,
            },
        )

    def fake_channel(id: int, **allowed: bool) -> Mock:
        channel = Mock(spec=discord.TextChannel, id=id, threads=[], messages=[])
        permissions = {"read_messages": True, "read_message_history": True, **allowed}
        channel.permissions_for.return_value = discord.Permissions(**permissions)

        async def history(*, limit, after, before, oldest_first):
            for message in channel.messages:
                if after.id < message.id < before.id:
                    channel.reads += 1
                    yield message

        async def archived_threads(*, limit):
            for thread in ():
                yield thread

        channel.reads = 0
        channel.history = history
        channel.archived_threads = archived_threads
        return channel

    async def scenario() -> None:
        db = open_db(":memory:")
        create_tables(db)
        cog = Wrapped(None, db)
        chat, quotes, private = fake_channel(CHAT), fake_channel(QUOTES), fake_channel(4)
        private.permissions_for.return_value = discord.Permissions(read_messages=True)
        guild = Mock(spec=discord.Guild, channels=[chat, quotes, private])
        guild.get_channel = {QUOTES: quotes}.get
        ctx = SimpleNamespace(guild=guild, send=AsyncMock())

        first = fake_message(chat, START + 1, 10, "hi")
        reply = {"type": discord.MessageType.reply, "reference": Mock(resolved=first)}
        chat.messages = [
            fake_message(chat, START - 1, 10, "last year"),
            first,
            fake_message(chat, START + 2, 11, "\U0001f602", **reply),
            fake_message(chat, START + 3, 10, "replying to myself", **reply),
            fake_message(chat, START + 4, 99, "a bot"),
            fake_message(chat, END, 10, "next year"),
        ]
        quotes.messages = [
            # Twice in one message is one quote, and a bot can post a quote too.
            fake_message(quotes, START + 5, 12, '"a" <@10> "b" <@10> <@!11>'),
            fake_message(quotes, START + 6, 99, '"c" <@10>'),
            # Replying pings its author, but doesn't quote them.
            fake_message(quotes, START + 7, 12, "lol", mentions=[PEOPLE[11]]),
        ]
        await cog.run_scan(ctx)
        summary = ctx.send.await_args.args[0]
        assert "7 messages in 2 channels" in summary, summary
        assert "1 channel(s)" in summary and "quote counts" not in summary, summary

        rows = "SELECT id, author_id, reply_to, emoji FROM wrapped_messages WHERE channel_id = ?"
        assert db.execute(rows, (CHAT,)).fetchall() == [
            (START + 1, 10, None, ""),
            (START + 2, 11, 10, "\U0001f602"),
            (START + 3, 10, None, ""),
        ]
        quoted = "SELECT user_id, COUNT(*) FROM wrapped_quotes GROUP BY user_id"
        assert db.execute(quoted).fetchall() == [(10, 2), (11, 1)]

        # Scanning again reads only what's new and counts nothing twice.
        chat.reads = 0
        chat.messages.insert(-1, fake_message(chat, START + 9, 10, "new"))
        await cog.run_scan(ctx)
        assert chat.reads == 2, "reread the channel instead of carrying on"
        assert len(db.execute(rows, (CHAT,)).fetchall()) == 4
        assert db.execute(quoted).fetchall() == [(10, 2), (11, 1)]

        quotes.permissions_for.return_value = discord.Permissions.none()
        await cog.run_scan(ctx)
        assert "quote counts are wrong" in ctx.send.await_args.args[0]

    settings = SimpleNamespace(wrapped_role_id=ROLE, wrapped_quotes_channel_id=QUOTES)
    asyncio.run(scenario())
    print("ok")
