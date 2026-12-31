"""Phoenem Wrapped: a yearly recap for members with the Phoenem role.

The owner's ``>wrapped scan`` reads the year's messages once and keeps what the recap
counts. It never stores what anyone wrote, only who, when, how many words, and who they
replied to.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import io
import logging
import re
import sqlite3
from collections import Counter
from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps

from cogs.flashback import TZ
from cogs.levels import (
    CARD_SCALE,
    DB_PATH,
    draw_avatar,
    open_db,
)
from config import settings

if TYPE_CHECKING:
    from bot import Flyxbot

log = logging.getLogger(__name__)

#: How often a running scan updates its progress message.
REPORT_SECONDS = 10
#: Discord limits how fast each channel can be read, so reading several at once is quicker.
CHANNELS_AT_ONCE = 5

#: About as tall as a picture can be before Discord shows it narrower than the chat.
CARD_SIZE = (1200, 760)
INK = "#120c18"
#: The background runs through these, corner to corner.
GRADIENT = ("#ff2f92", "#ff6a3d", "#ffc22e")
LIME = "#d8ff3e"
#: Fill, value, and small text for each block, in order.
BLOCKS = (
    (INK, LIME, "#c9c3d1"),
    ("#5a1fe0", "white", "#e2d6ff"),
    ("#fff4e6", INK, "#5b5260"),
    (LIME, INK, "#4a5218"),
    (INK, "#ff7ab8", "#c9c3d1"),
    ("#5a1fe0", LIME, "#e2d6ff"),
)
#: The hours that aren't the busiest one.
BAR = "#7b7285"

#: Word counts are the commonly published ones. Shortest first.
BOOKS = (
    ("The Cat in the Hat", 1_626),
    ("The Little Prince", 16_535),
    ("Animal Farm", 29_966),
    ("The Great Gatsby", 47_094),
    ("The Hobbit", 95_356),
    ("Dracula", 160_000),
    ("Moby-Dick", 209_117),
    ("The Lord of the Rings", 481_103),
    ("War and Peace", 587_287),
    ("all of Harry Potter", 1_084_170),
)


def count_words(content: str) -> int:
    """How many words someone typed, leaving out links, mentions, and custom emoji."""
    typed = re.sub(r"https?://\S+|<[^<>\s]+>", " ", content)
    return sum(any(char.isalnum() for char in word) for word in typed.split())


def compare_to_book(words: int) -> str:
    """How a number of words compares to the longest book it reaches."""
    title, length = next((book for book in reversed(BOOKS) if words >= book[1]), BOOKS[0])
    if words < length:
        # Never 100%, which would claim a book they haven't finished.
        return f"{100 * words // length}% of {title}"
    times = f"{words / length:.1f}"
    return f"as long as {title}" if times == "1.0" else f"{times}x {title}"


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
        "words INTEGER NOT NULL, PRIMARY KEY (channel_id, id)) WITHOUT ROWID"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS wrapped_quotes ("
        "message_id INTEGER, user_id INTEGER, PRIMARY KEY (message_id, user_id)) WITHOUT ROWID"
    )
    # The last message read in each channel, which is often a bot's and so isn't stored above.
    db.execute(
        "CREATE TABLE IF NOT EXISTS wrapped_progress ("
        "channel_id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL)"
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
            count_words(message.content),
        ),
    )


@dataclass
class Recap:
    """What a year's messages add up to, for one member or for everyone."""

    messages: int = 0
    hours: list[int] = field(default_factory=lambda: [0] * 24)
    days: Counter[dt.date] = field(default_factory=Counter)
    words: int = 0
    authors: Counter[int] = field(default_factory=Counter)
    replied_to: Counter[int] = field(default_factory=Counter)
    quoted: Counter[int] = field(default_factory=Counter)
    #: Every quote of the year, whoever it's of.
    quotes: int = 0


def summarize(path: Path | str, year: int, authors: Collection[int], group: set[int]) -> Recap:
    """Add up the messages by ``authors``, counting only replies to and quotes of ``group``.

    Meant for a thread, so it opens the database itself: SQLite connections can't be shared.
    """
    recap = Recap()
    start, end = year_bounds(year)
    marks = ", ".join("?" * len(authors))
    with contextlib.closing(sqlite3.connect(path)) as db:
        for message_id, author, reply_to, words in db.execute(
            "SELECT id, author_id, reply_to, words FROM wrapped_messages "
            f"WHERE id >= ? AND id < ? AND author_id IN ({marks})",
            (start, end, *authors),
        ):
            recap.messages += 1
            sent = discord.utils.snowflake_time(message_id).astimezone(TZ)
            recap.hours[sent.hour] += 1
            recap.days[sent.date()] += 1
            recap.words += words
            recap.authors[author] += 1
            if reply_to in group:
                recap.replied_to[reply_to] += 1
        for user_id, count in db.execute(
            "SELECT user_id, COUNT(*) FROM wrapped_quotes "
            "WHERE message_id >= ? AND message_id < ? GROUP BY user_id ORDER BY user_id",
            (start, end),
        ):
            if user_id in group:
                recap.quoted[user_id] = count
        # Not the sum of the above: one quote can mention several people.
        (recap.quotes,) = db.execute(
            "SELECT COUNT(DISTINCT message_id) FROM wrapped_quotes "
            "WHERE message_id >= ? AND message_id < ?",
            (start, end),
        ).fetchone()
    return recap


def hour_name(hour: int) -> str:
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def share(part: int, whole: int) -> str:
    percent = 100 * part / whole if whole else 0
    return "<0.1%" if 0 < percent < 0.1 else f"{percent:.1f}%"


def counted(count: int, unit: str) -> str:
    return f"{count:,} {unit}{'' if count == 1 else 's'}"


#: A label, a big value, and a smaller line under it.
Tile = tuple[str, str, str]


def render_recap(
    name: str,
    avatar: bytes | None,
    year: int,
    messages: int,
    hours: list[int],
    tiles: list[Tile],
) -> io.BytesIO:
    """Draw a recap card with six tiles as a PNG."""
    s = CARD_SCALE
    size = (CARD_SIZE[0] * s, CARD_SIZE[1] * s)
    down = Image.linear_gradient("L")
    diagonal = Image.blend(down, down.transpose(Image.Transpose.ROTATE_90), 0.6).resize(size)
    card = ImageOps.colorize(diagonal, GRADIENT[0], GRADIENT[2], GRADIENT[1]).convert("RGBA")

    # Rings spreading from behind the headline number.
    rings = Image.new("RGBA", size)
    ring = ImageDraw.Draw(rings)
    for radius in range(120, 1400, 120):
        box = [(c + side * radius) * s for side in (-1, 1) for c in (60, 250)]
        ring.ellipse(box, outline=(255, 255, 255, 38), width=44 * s)
    card.alpha_composite(rings)
    draw = ImageDraw.Draw(card)

    def text(
        x: float,
        y: float,
        content: str,
        size: float,
        fill: str,
        width: float,
        anchor: str = "ls",
        bold: bool = True,
    ) -> float:
        """Draw text on the baseline ``y``, shrunk to fit ``width``, and return its size."""
        while draw.textlength(content, ImageFont.load_default(size * s)) > width * s:
            size -= 1
        # The built-in font only comes in regular; an outline makes it heavy.
        stroke = size * s * 0.028 if bold else 0
        font = ImageFont.load_default(size * s)
        draw.text((x * s, y * s), content, fill, font, anchor, stroke_width=stroke)
        return size

    def block(x: float, y: float, width: float, height: float, fill: str) -> None:
        box = (x * s, y * s, (x + width) * s, (y + height) * s)
        draw.rounded_rectangle(box, 26 * s, fill)

    draw_avatar(card, avatar, (40 * s, 36 * s, 128 * s, 124 * s))
    text(148, 94, name, 42, INK, 560)
    block(736, 48, 424, 64, INK)
    text(948, 91, f"PHOENEM WRAPPED {year}", 29, LIME, 392, "ms")

    text(38, 288, f"{messages:,}", 176, INK, 590)
    text(44, 362, "message sent" if messages == 1 else "messages sent", 38, INK, 590)

    # Messages by hour of the day.
    block(660, 136, 500, 236, INK)
    text(688, 174, "MESSAGES BY HOUR", 20, "white", 440)
    left, base, height, slot = 686, 332, 136, 448 / 24
    busiest = hours.index(max(hours))
    for hour, count in enumerate(hours):
        x = left + hour * slot
        if count:
            # Rounded at the top only, and tall enough to see.
            top = base - max(4, height * count / max(hours))
            draw.rounded_rectangle(
                ((x + 1.5) * s, top * s, (x + slot - 1.5) * s, base * s),
                4 * s,
                LIME if hour == busiest else BAR,
                corners=(True, True, False, False),
            )
        if hour % 6 == 0:
            text(x + 1.5, base + 25, hour_name(hour), 18, "#c9c3d1", 100, bold=False)
    draw.line((left * s, base * s, (left + 448) * s, base * s), BAR, s)

    width, height, gap = 1088 / 3, 158, 16
    for n, ((label, value, note), (fill, strong, soft)) in enumerate(
        zip(tiles, BLOCKS, strict=True)
    ):
        x = 40 + n % 3 * (width + gap)
        y = 392 + n // 3 * (height + gap)
        block(x, y, width, height, fill)
        text(x + 24, y + 38, label, 20, soft, width - 48)
        text(x + 24, y + 101, value, 58, strong, width - 48)
        text(x + 24, y + 137, note, 22, soft, width - 48, bold=False)

    buffer = io.BytesIO()
    card.convert("RGB").resize(CARD_SIZE, Image.Resampling.LANCZOS).save(buffer, "PNG")
    buffer.seek(0)
    return buffer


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

    def phoenem(self, ctx: commands.Context) -> dict[int, discord.Member]:
        """Everyone with the role by ID, after checking that whoever is asking has it too."""
        role = ctx.guild.get_role(settings.wrapped_role_id)
        members = {m.id: m for m in role.members if not m.bot} if role else {}
        if ctx.author.id not in members:
            raise commands.UserInputError(
                "Phoenem Wrapped is only for members with the Phoenem role."
            )
        return members

    async def make_card(
        self,
        guild: discord.Guild,
        members: dict[int, discord.Member],
        member: discord.Member | None = None,
    ) -> discord.File:
        """The card for one member, or for everyone if there isn't one."""
        year = current_year(dt.datetime.now(TZ))
        authors = [member.id] if member else list(members)
        recap = await asyncio.to_thread(summarize, DB_PATH, year, authors, set(members))
        if not recap.messages:
            who = f"{member.display_name} has" if member else "Phoenem has"
            raise commands.UserInputError(
                f"{who} no messages from {year} yet. The bot's owner may need to run a scan."
            )

        def top_member(label: str, counts: Counter[int], unit: str) -> Tile:
            if not counts:
                return label, "Nobody", ""
            user_id, count = counts.most_common(1)[0]
            # Usernames, not display names: the built-in font has no emoji or fancy letters.
            return label, members[user_id].name, counted(count, unit)

        busiest = recap.hours.index(max(recap.hours))
        day, on_day = recap.days.most_common(1)[0]
        tiles: list[Tile] = [
            ("BUSIEST DAY", f"{day:%b} {day.day}", f"{counted(on_day, 'message')} in one day"),
            ("BUSIEST HOUR", hour_name(busiest), counted(recap.hours[busiest], "message")),
            ("WORDS TYPED", f"{recap.words:,}", compare_to_book(recap.words)),
        ]
        if member:
            quoted = recap.quoted[member.id]
            tiles += [
                top_member("REPLIES MOST TO", recap.replied_to, "time"),
                ("QUOTED", f"{quoted:,}", f"{'time' if quoted == 1 else 'times'} in #quotes"),
                ("SHARE OF QUOTES", share(quoted, recap.quotes), f"of all {year} quotes"),
            ]
        else:
            tiles += [
                top_member("MOST ACTIVE", recap.authors, "message"),
                top_member("MOST QUOTED", recap.quoted, "time"),
                ("QUOTES", f"{recap.quotes:,}", "in #quotes"),
            ]

        asset = member.display_avatar if member else guild.icon
        avatar = None
        if asset:
            with contextlib.suppress(discord.HTTPException, aiohttp.ClientError, TimeoutError):
                avatar = await asset.replace(size=256, format="png").read()
        card = await asyncio.to_thread(
            render_recap,
            member.name if member else "Everyone",
            avatar,
            year,
            recap.messages,
            recap.hours,
            tiles,
        )
        return discord.File(card, "wrapped.png")

    async def dm_cards(self, ctx: commands.Context, members: dict[int, discord.Member]) -> None:
        """DM every member their own card, then say how that went."""
        year = current_year(dt.datetime.now(TZ))
        sent, empty, failed = 0, 0, []
        # One at a time, because Discord blocks bots that open a lot of DMs at once.
        for member in members.values():
            try:
                card = await self.make_card(ctx.guild, members, member)
            except commands.UserInputError:
                empty += 1  # They have no messages to recap.
                continue
            try:
                await member.send(f"Your {year} Phoenem Wrapped is here! Check it out!", file=card)
            # One member's closed DMs mustn't stop the others.
            except (discord.HTTPException, aiohttp.ClientError, TimeoutError) as exc:
                log.warning("Couldn't DM %s their Wrapped: %s", member, exc)
                failed.append(member)
            else:
                sent += 1

        lines = [f"Sent {counted(sent, 'member')} their own Wrapped."]
        if empty:
            lines.append(f"Skipped {counted(empty, 'member')} with no messages to recap.")
        if failed:
            lines.append(f"I couldn't DM {counted(len(failed), 'member')}; the log has a list.")
        await ctx.send("\n".join(lines))

    @commands.hybrid_group(fallback="me", invoke_without_command=True)
    @commands.guild_only()
    @commands.bot_has_permissions(attach_files=True)
    @app_commands.describe(member="Whose recap to show. Defaults to you.")
    async def wrapped(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        """Shows a member's Phoenem Wrapped for the year"""
        members = self.phoenem(ctx)
        member = member or ctx.author
        if member.id not in members:
            raise commands.UserInputError(f"{member.display_name} doesn't have the Phoenem role.")
        # Making a card can outlast the three seconds Discord allows a slash command.
        await ctx.defer()
        await ctx.send(file=await self.make_card(ctx.guild, members, member))

    @wrapped.command(description="Shows Phoenem Wrapped for the whole group.")
    @commands.guild_only()
    @commands.bot_has_permissions(attach_files=True)
    @app_commands.describe(dm="Also DM every member their own recap. Only for the bot's owner.")
    async def everyone(self, ctx: commands.Context, dm: bool = False) -> None:
        members = self.phoenem(ctx)
        # Anyone in the group can ask for the card, but not have the bot message everybody.
        if dm and not await ctx.bot.is_owner(ctx.author):
            raise commands.UserInputError("Only the bot's owner can DM everyone their Wrapped.")
        await ctx.defer()
        await ctx.send(file=await self.make_card(ctx.guild, members))
        if dm:
            await self.dm_cards(ctx, members)

    @wrapped.command(with_app_command=False)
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

    def resume_point(self, channel_id: int, start: int, end: int) -> int:
        """The message to carry on after; channels are read oldest first, so nothing before
        it is missing."""
        # Quotes are always read from the start, so changing which channel they're in works.
        if channel_id == settings.wrapped_quotes_channel_id:
            return start - 1
        # The newest stored message covers a scan that was cut off before saving its position.
        (newest,) = self.db.execute(
            "SELECT MAX(id) FROM (SELECT MAX(id) AS id FROM wrapped_messages "
            "WHERE channel_id = ? AND id < ? "
            "UNION ALL SELECT message_id FROM wrapped_progress WHERE channel_id = ?)",
            (channel_id, end, channel_id),
        ).fetchone()
        return max(start - 1, newest or 0)

    async def run_scan(self, ctx: commands.Context) -> None:
        year = current_year(dt.datetime.now(TZ))
        start, end = year_bounds(year)
        status = await ctx.send(f"Scanning {year}. This can take a while.")
        read = done = 0
        skipped: list[discord.abc.GuildChannel] = []
        failed: list[discord.abc.MessageableChannel] = []
        slots = asyncio.Semaphore(CHANNELS_AT_ONCE)

        async def read_channel(channel: discord.abc.MessageableChannel) -> None:
            nonlocal read, done
            last = None
            async with slots:
                try:
                    async for message in channel.history(
                        limit=None,
                        after=discord.Object(self.resume_point(channel.id, start, end)),
                        before=discord.Object(end),
                        oldest_first=True,
                    ):
                        store(self.db, message)
                        last = message.id
                        read += 1
                # One channel's trouble mustn't stop the others.
                except (discord.HTTPException, aiohttp.ClientError, TimeoutError) as exc:
                    log.warning("Wrapped couldn't finish reading #%s: %s", channel, exc)
                    failed.append(channel)
                if last:
                    self.db.execute(
                        "INSERT OR REPLACE INTO wrapped_progress VALUES (?, ?)", (channel.id, last)
                    )
                done += 1

        async def report() -> None:
            while True:
                await asyncio.sleep(REPORT_SECONDS)
                with contextlib.suppress(discord.HTTPException, aiohttp.ClientError, TimeoutError):
                    await status.edit(
                        content=f"Scanning {year}: {read:,} new messages so far, "
                        f"{done} of {len(channels)} channels and threads done."
                    )

        # By ID, because a thread that gets archived meanwhile can turn up twice.
        since = discord.utils.snowflake_time(start)
        channels = {c.id: c async for c in readable_channels(ctx.guild, since, skipped)}
        reporter = asyncio.create_task(report())
        try:
            async with asyncio.TaskGroup() as group:
                for channel in channels.values():
                    group.create_task(read_channel(channel))
        finally:
            reporter.cancel()

        lines = [f"Scanned {year}: {read:,} messages in {done} channels and threads."]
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
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch

    assert count_words("") == count_words("<:pog:1> \U0001f602 <@10> - https://a.b/c") == 0
    assert count_words("don't stop, <@10>! see https://a.b/c?d=e ok<:pog:123>ok 100%") == 6
    assert [compare_to_book(n) for n in (0, 1_625, 1_626, 14_634, 48_210, 3_252_510)] == [
        "0% of The Cat in the Hat",
        "99% of The Cat in the Hat",
        "as long as The Cat in the Hat",
        "9.0x The Cat in the Hat",
        "as long as The Great Gatsby",
        "3.0x all of Harry Potter",
    ]
    assert [length for _, length in BOOKS] == sorted(length for _, length in BOOKS)
    assert [share(*n) for n in ((0, 0), (1, 3), (1, 5000), (3, 3))] == [
        "0.0%",
        "33.3%",
        "<0.1%",
        "100.0%",
    ]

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

    busy: set[int] = set()
    peak: list[int] = []

    def fake_channel(id: int, **allowed: bool) -> Mock:
        channel = Mock(spec=discord.TextChannel, id=id, threads=[], messages=[])
        permissions = {"read_messages": True, "read_message_history": True, **allowed}
        channel.permissions_for.return_value = discord.Permissions(**permissions)

        async def history(*, limit, after, before, oldest_first):
            # A real read waits on Discord, which is when the other channels get their turn.
            busy.add(channel.id)
            peak.append(len(busy))
            await asyncio.sleep(0.01)
            busy.discard(channel.id)
            if channel.broken:
                raise discord.HTTPException(Mock(status=500, reason=""), "broken")
            for message in channel.messages:
                if after.id < message.id < before.id:
                    channel.reads += 1
                    yield message

        async def archived_threads(*, limit):
            for thread in ():
                yield thread

        channel.reads, channel.broken = 0, False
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

        rows = "SELECT id, author_id, reply_to, words FROM wrapped_messages WHERE channel_id = ?"
        assert db.execute(rows, (CHAT,)).fetchall() == [
            (START + 1, 10, None, 1),
            (START + 2, 11, 10, 0),
            (START + 3, 10, None, 3),
        ]
        quoted = "SELECT user_id, COUNT(*) FROM wrapped_quotes GROUP BY user_id"
        assert db.execute(quoted).fetchall() == [(10, 2), (11, 1)]

        # Scanning again reads only what's new and counts nothing twice.
        chat.reads = 0
        chat.messages.insert(-1, fake_message(chat, START + 9, 10, "new"))
        await cog.run_scan(ctx)
        assert chat.reads == 1, "reread the channel, or the bot's message at its end"
        assert len(db.execute(rows, (CHAT,)).fetchall()) == 4
        assert db.execute(quoted).fetchall() == [(10, 2), (11, 1)]

        # Cut off before it saved its position, it carries on from the last stored message.
        db.execute("DELETE FROM wrapped_progress")
        assert cog.resume_point(CHAT, START, END) == START + 9
        assert cog.resume_point(CHAT, END, END + 9) == END - 1, "a new year starts at its start"

        quotes.permissions_for.return_value = discord.Permissions.none()
        await cog.run_scan(ctx)
        assert "quote counts are wrong" in ctx.send.await_args.args[0]

        # Several channels are read at once, but not too many, and one failing is on its own.
        many = [fake_channel(n) for n in range(100, 112)]
        for channel in many:
            channel.messages = [fake_message(channel, START + channel.id, 10, "hi")]
        many[3].broken = True
        guild.channels = many
        peak.clear()
        await cog.run_scan(ctx)
        summary = ctx.send.await_args.args[0]
        assert max(peak) == CHANNELS_AT_ONCE, peak
        assert "11 messages in 12 channels" in summary, summary
        assert "1 channel(s) stopped partway" in summary, summary

    async def cards() -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            db = open_db(path)
            create_tables(db)
            # 10 and 11 have the role; 12 doesn't, so nothing of theirs may show up.
            one_am = START + (3_600_000 << 22)
            db.executemany(
                "INSERT INTO wrapped_messages VALUES (?, ?, ?, ?, ?)",
                [
                    (CHAT, START - 1, 10, None, 100),
                    (CHAT, START, 10, 12, 1),
                    (CHAT, one_am, 10, 11, 2),
                    (CHAT, one_am + 1, 10, 12, 0),
                    (CHAT, one_am + 2, 11, 10, 1),
                    (CHAT, one_am + 3, 12, 10, 1),
                    (CHAT, END, 10, None, 100),
                ],
            )
            db.executemany(
                "INSERT INTO wrapped_quotes VALUES (?, ?)",
                [(START - 1, 10), (START, 10), (START, 11), (START + 1, 10), (START + 2, 12)],
            )
            mine = summarize(path, YEAR, [10], {10, 11})
            assert (mine.messages, mine.hours[:3]) == (3, [1, 2, 0])
            assert mine.words == 3
            assert mine.replied_to == {11: 1}, "counted a reply to someone without the role"
            assert mine.quoted == {10: 2, 11: 1}
            assert mine.quotes == 3, "a quote of two people is one quote"
            assert mine.days == {dt.date(YEAR, 1, 1): 3}
            everyone = summarize(path, YEAR, [10, 11], {10, 11})
            assert everyone.authors == {10: 3, 11: 1}

            def person(id: int, name: str) -> Mock:
                avatar = Mock()
                avatar.replace.return_value.read = AsyncMock(return_value=None)
                member = Mock(spec=discord.Member, id=id, bot=False, display_avatar=avatar)
                member.name = member.display_name = name
                return member

            # The longest username Discord allows still has to fit.
            ten, eleven, outsider = person(10, "w" * 32), person(11, "eleven"), person(12, "x")
            role = Mock(members=[ten, eleven])
            guild = Mock(spec=discord.Guild, icon=None, get_role={ROLE: role}.get)
            cog = Wrapped(None, db)

            async def run(command: str, author: Mock, *args: Mock) -> Image.Image:
                ctx = Mock(guild=guild, author=author, defer=AsyncMock(), send=AsyncMock())
                await getattr(cog, command).callback(cog, ctx, *args)
                return Image.open(ctx.send.await_args.kwargs["file"].fp)

            with patch(f"{__name__}.DB_PATH", path):
                assert (await run("wrapped", ten)).size == CARD_SIZE
                assert (await run("wrapped", ten, eleven)).size == CARD_SIZE
                assert (await run("everyone", eleven)).size == CARD_SIZE
                for command, author, *args in (
                    ("wrapped", outsider),
                    ("wrapped", outsider, ten),
                    ("wrapped", ten, outsider),
                    ("everyone", outsider),
                ):
                    try:
                        await run(command, author, *args)
                    except commands.UserInputError as exc:
                        assert "Phoenem role" in str(exc)
                    else:
                        raise AssertionError(f"{command} worked without the role")

                # Eleven's DMs are closed, which mustn't keep twelve from getting a card.
                # Thirteen has no messages, so there's nothing to send.
                thirteen = person(13, "thirteen")
                role.members = [eleven, ten, outsider, thirteen]
                eleven.send.side_effect = discord.Forbidden(Mock(status=403, reason=""), "no")
                ctx = Mock(guild=guild, author=ten, defer=AsyncMock(), send=AsyncMock())
                ctx.bot.is_owner = AsyncMock(return_value=False)
                try:
                    await cog.everyone.callback(cog, ctx, True)
                except commands.UserInputError as exc:
                    assert "owner" in str(exc)
                else:
                    raise AssertionError("someone other than the owner sent the DMs")
                assert not ctx.send.called and not ten.send.called

                ctx.bot.is_owner.return_value = True
                await cog.everyone.callback(cog, ctx)
                assert ctx.send.await_count == 1 and not ten.send.called, "DMed without dm"
                await cog.everyone.callback(cog, ctx, True)
                for member in (ten, outsider):
                    member.send.assert_awaited_once()
                    assert f"Your {YEAR} Phoenem" in member.send.await_args.args[0]
                    card = Image.open(member.send.await_args.kwargs["file"].fp)
                    assert card.size == CARD_SIZE
                assert not thirteen.send.called
                assert ctx.send.await_args.args[0].splitlines() == [
                    "Sent 2 members their own Wrapped.",
                    "Skipped 1 member with no messages to recap.",
                    "I couldn't DM 1 member; the log has a list.",
                ]
            db.close()

    settings = SimpleNamespace(wrapped_role_id=ROLE, wrapped_quotes_channel_id=QUOTES)
    asyncio.run(scenario())
    asyncio.run(cards())
    print("ok")
