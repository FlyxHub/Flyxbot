"""Music: play YouTube and SoundCloud audio in a voice channel."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from bot import Flyxbot

log = logging.getLogger(__name__)

#: Seconds to stay in voice with nothing queued, or with nobody listening.
IDLE_TIMEOUT = 300
EMPTY_TIMEOUT = 60
#: Most tracks one playlist link can queue.
PLAYLIST_LIMIT = 50
#: Give up on the queue after this many failures in a row, rather than hammering a
#: site that has started refusing us.
MAX_FAILURES = 3

#: Anyone can pass a link to `play`. Without this list yt-dlp fetches any URL it's given,
#: including addresses on the network the bot is hosted on.
EXTRACTORS = [r"youtube(:.*)?", r"soundcloud(:.*)?"]

LOOKUP_OPTIONS: dict[str, Any] = {
    "allowed_extractors": EXTRACTORS,
    "extract_flat": "in_playlist",  # titles only, without opening every track
    "noplaylist": True,  # a video opened from a playlist means just that video
    "playlistend": PLAYLIST_LIMIT,
    "cachedir": False,  # the container's filesystem is read-only
    "socket_timeout": 10,
    "color": "never",
    "quiet": True,
    "logger": log,
}

#: Writes a track's audio to stdout. The URL goes on the end.
STREAM_COMMAND = [
    *(sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir", "--quiet"),
    *("--color", "never", "--ies", ",".join(EXTRACTORS), "--socket-timeout", "10"),
    *("--no-playlist", "--playlist-items", "1"),
    *("--format", "bestaudio[acodec=opus]/bestaudio/best", "--output", "-", "--"),
]


class NoAudioError(Exception):
    """yt-dlp gave us nothing to play; its own log line says why."""


@dataclass(slots=True)
class Track:
    title: str
    url: str
    duration: float | None
    requester: str

    def __str__(self) -> str:
        title = discord.utils.escape_markdown(discord.utils.escape_mentions(self.title[:100]))
        length = ""
        if self.duration:
            minutes, seconds = divmod(int(self.duration), 60)
            length = f" ({minutes}:{seconds:02})"
        return f"**{title}**{length}"


@dataclass(eq=False, slots=True)
class Player:
    """Everything playing in one guild."""

    voice: discord.VoiceClient
    #: Where "now playing" messages go: wherever `play` was last used.
    channel: discord.abc.Messageable
    queue: deque[Track] = field(default_factory=deque)
    current: Track | None = None
    #: Set when a track is queued.
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    #: Set when the current track ends or is skipped; replaced for every track.
    done: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None

    async def say(self, message: str) -> None:
        with contextlib.suppress(discord.HTTPException):
            await self.channel.send(message)


def to_query(text: str) -> str:
    """Turn what the user typed into something yt-dlp can look up."""
    text = text.strip().strip("<>")  # <link> is how Discord users hide a preview
    if re.match(r"https?://", text, re.IGNORECASE):
        return text
    if text[:3].lower() == "sc:":
        return f"scsearch1:{text[3:].strip()}"
    return f"ytsearch1:{text}"


def find_tracks(query: str, requester: str) -> list[Track]:
    """Look up titles only. Blocking; run it in a thread."""
    with yt_dlp.YoutubeDL(LOOKUP_OPTIONS) as ydl:
        # The SoundCloud app shares short links that only yt-dlp's generic extractor follows.
        if query.startswith("https://on.soundcloud.com/"):
            query = ydl.urlopen(query).url
        info = ydl.extract_info(query, download=False) or {}
        entries = list(info["entries"]) if "entries" in info else [info]
    tracks = []
    for entry in filter(None, entries):
        url = entry.get("webpage_url") or entry.get("url")
        if url:
            title = entry.get("title") or "Untitled track"
            tracks.append(Track(title, url, entry.get("duration"), requester))
    return tracks


@contextlib.contextmanager
def open_stream(track: Track) -> Iterator[discord.FFmpegOpusAudio]:
    """Download a track through ffmpeg as it plays.

    yt-dlp does the downloading, because YouTube refuses most of its stream URLs when
    they're handed to ffmpeg to fetch.
    """
    # SoundCloud streams come in pieces, which yt-dlp keeps in its working directory.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        ytdl = subprocess.Popen([*STREAM_COMMAND, track.url], stdout=subprocess.PIPE, cwd=scratch)
        try:
            yield discord.FFmpegOpusAudio(ytdl.stdout, pipe=True, options="-vn")
        finally:
            ytdl.kill()
            ytdl.wait()


class Music(commands.Cog):
    def __init__(self, bot: Flyxbot) -> None:
        self.bot = bot
        self.players: dict[int, Player] = {}
        # ponytail: one lock for every guild; make it per-guild if the bot joins many.
        self.connecting = asyncio.Lock()

    async def cog_unload(self) -> None:
        for player in list(self.players.values()):
            await self.leave(player)

    # ------------------------------------------------------------ playback ----

    async def leave(self, player: Player) -> None:
        """Stop, drop the queue, and disconnect."""
        player.task.cancel()
        await asyncio.wait([player.task])

    async def run(self, guild_id: int, player: Player) -> None:
        """Play the queue until it stays empty, then leave. One task per guild."""
        failures = 0
        try:
            while player.voice.is_connected():
                if not player.queue:
                    player.wake.clear()
                    try:
                        await asyncio.wait_for(player.wake.wait(), IDLE_TIMEOUT)
                    except TimeoutError:
                        return
                    continue

                track = player.current = player.queue.popleft()
                try:
                    await self.play_track(player, track)
                    failures = 0
                except (NoAudioError, discord.ClientException) as exc:
                    log.warning("Couldn't play %s: %s", track.url, exc)
                    failures += 1
                    await player.say(f"I couldn't play {track}, so I'm skipping it.")
                    if failures >= MAX_FAILURES and player.queue:
                        player.queue.clear()
                        await player.say("Too many tracks failed in a row. I cleared the queue.")
                finally:
                    player.current = None
        except Exception:
            log.exception("Music player crashed")
        finally:
            # Locked so that a `play` arriving now reconnects instead of joining a dead queue.
            async with self.connecting:
                await player.voice.disconnect(force=True)
                self.players.pop(guild_id, None)

    async def play_track(self, player: Player, track: Track) -> None:
        # Bound locally: a skipped track reports in late, and must not end the next one.
        done = player.done = asyncio.Event()
        loop = asyncio.get_running_loop()

        def after(error: Exception | None) -> None:
            if error:
                log.error("Playback of %s failed", track.url, exc_info=error)
            loop.call_soon_threadsafe(done.set)

        with open_stream(track) as source:
            # Costs the first 20ms, and is the only way to tell a refused track from a short one.
            if not await asyncio.to_thread(source.read):
                raise NoAudioError("no audio")
            if done.is_set():  # skipped while it was loading
                return
            player.voice.play(source, after=after)
            await player.say(f"Now playing {track}, requested by {track.requester}.")
            await done.wait()

    # ------------------------------------------------------------- helpers ----

    def listening_player(self, ctx: commands.Context) -> Player:
        """The guild's player, if whoever is asking is in the channel with it."""
        player = self.players.get(ctx.guild.id)
        if player is None:
            raise commands.UserInputError("I'm not playing anything.")
        if ctx.author.voice is None or ctx.author.voice.channel != player.voice.channel:
            raise commands.UserInputError(f"Join {player.voice.channel.mention} first.")
        return player

    async def player_for(self, ctx: commands.Context) -> Player:
        """Like `listening_player`, but joins the author's channel if nothing is playing."""
        async with self.connecting:
            if ctx.guild.id in self.players:
                return self.listening_player(ctx)

            channel = ctx.author.voice and ctx.author.voice.channel
            if not isinstance(channel, discord.VoiceChannel):
                raise commands.UserInputError("Join a voice channel first.")
            # Discord never answers a connection it won't allow, so ask beforehand.
            allowed = channel.permissions_for(ctx.guild.me)
            missing = [p for p in ("view_channel", "connect", "speak") if not getattr(allowed, p)]
            if missing:
                raise commands.BotMissingPermissions(missing)

            player = Player(await channel.connect(self_deaf=True), ctx.channel)
            self.players[ctx.guild.id] = player
            player.task = asyncio.create_task(self.run(ctx.guild.id, player))
            return player

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        """Leave once nobody has been listening for a while."""
        player = self.players.get(member.guild.id)

        def is_empty() -> bool:
            return all(m.bot for m in player.voice.channel.members)

        if player is None or before.channel == after.channel or not is_empty():
            return
        await asyncio.sleep(EMPTY_TIMEOUT)
        if self.players.get(member.guild.id) is player and is_empty():
            await self.leave(player)

    # ------------------------------------------------------------ commands ----

    @commands.hybrid_command()
    @commands.guild_only()
    @app_commands.describe(query="A song name, or a YouTube or SoundCloud link.")
    async def play(self, ctx: commands.Context, *, query: str) -> None:
        """Plays a song, or adds it to the queue"""
        if ctx.author.voice is None:
            raise commands.UserInputError("Join a voice channel first.")
        async with ctx.typing():
            try:
                name = ctx.author.display_name
                requester = discord.utils.escape_markdown(discord.utils.escape_mentions(name))
                tracks = await asyncio.to_thread(find_tracks, to_query(query), requester)
            except yt_dlp.utils.YoutubeDLError as exc:
                log.warning("Lookup of %r failed: %s", query, exc)
                tracks = []
            if not tracks:
                raise commands.UserInputError(
                    "I couldn't find that. Give me a song name, or a YouTube or SoundCloud link."
                )
            player = await self.player_for(ctx)
            player.channel = ctx.channel
            player.queue.extend(tracks)
            player.wake.set()
            await ctx.send(f"Queued {tracks[0] if len(tracks) == 1 else f'{len(tracks)} tracks'}.")

    @commands.hybrid_command()
    @commands.guild_only()
    async def pause(self, ctx: commands.Context) -> None:
        """Pauses the music"""
        self.listening_player(ctx).voice.pause()
        await ctx.send("Paused.")

    @commands.hybrid_command()
    @commands.guild_only()
    async def resume(self, ctx: commands.Context) -> None:
        """Resumes paused music"""
        self.listening_player(ctx).voice.resume()
        await ctx.send("Resumed.")

    @commands.hybrid_command()
    @commands.guild_only()
    async def skip(self, ctx: commands.Context) -> None:
        """Skips the current song"""
        player = self.listening_player(ctx)
        if player.current is None:
            raise commands.UserInputError("I'm not playing anything.")
        skipped = player.current
        player.done.set()
        player.voice.stop()
        await ctx.send(f"Skipped {skipped}.")

    @commands.hybrid_command()
    @commands.guild_only()
    async def stop(self, ctx: commands.Context) -> None:
        """Stops the music, clears the queue, and leaves"""
        await self.leave(self.listening_player(ctx))
        await ctx.send("Stopped.")

    @commands.hybrid_command()
    @commands.guild_only()
    async def nowplaying(self, ctx: commands.Context) -> None:
        """Shows the current song"""
        player = self.players.get(ctx.guild.id)
        if player is None or player.current is None:
            raise commands.UserInputError("I'm not playing anything.")
        track = player.current
        await ctx.send(f"{track}, requested by {track.requester}\n<{track.url}>")

    @commands.hybrid_command()
    @commands.guild_only()
    async def queue(self, ctx: commands.Context) -> None:
        """Shows what's coming up"""
        player = self.players.get(ctx.guild.id)
        if player is None or not player.queue:
            raise commands.UserInputError("The queue is empty.")
        lines = [f"{n}. {t}" for n, t in enumerate(itertools.islice(player.queue, 10), 1)]
        if len(player.queue) > 10:
            lines.append(f"...and {len(player.queue) - 10} more.")
        await ctx.send("\n".join(lines))


async def setup(bot: Flyxbot) -> None:
    if shutil.which("ffmpeg") is None:
        log.warning("ffmpeg isn't installed, so the music commands are off")
        return
    await bot.add_cog(Music(bot))


if __name__ == "__main__":
    assert to_query(" <https://youtu.be/x> ") == "https://youtu.be/x"
    assert to_query("sc: some song") == "scsearch1:some song"
    assert to_query("file:///etc/passwd") == "ytsearch1:file:///etc/passwd"
    # Only YouTube and SoundCloud; anything else would let a member probe the LAN.
    for bad in ("http://127.0.0.1/a.mp3", "https://vimeo.com/76979871"):
        try:
            find_tracks(bad, "me")
        except yt_dlp.utils.DownloadError as exc:
            assert "No suitable extractor" in str(exc)
        else:
            raise AssertionError(f"{bad} was fetched")
    assert str(Track("a*b", "", 61, "me")).endswith("(1:01)")
    ping = "<@307688449811415041>"
    assert ping not in str(Track(ping, "", None, "me"))
    print("ok")
