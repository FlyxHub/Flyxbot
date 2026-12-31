# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Flyxbot is a Discord bot on `discord.py` 2.7 (Python 3.11+). It's run for one server
but works in any. The whole project is `bot.py`, `config.py`, and the cogs in `cogs/`.
There is no test suite; `ruff` is the only tooling (configured in `pyproject.toml`).
Cogs with real logic carry a self-check instead: `python -m cogs.flashback`,
`python -m cogs.music`, `python -m cogs.actionlog`,
`python -m cogs.rolemenu`, `python -m cogs.moderation`, `python -m cogs.levels`, `python -m cogs.wrapped`, `python -m cogs.roulette`. It runs from a virtualenv on the host or in a container; both
paths are documented in `README.md`.

See `README.md` for setup, required privileged intents, and the env-var table.

## Running

```
./scripts/install.sh                        # Ubuntu; --systemd also writes a unit
powershell -File scripts\install.ps1        # Windows
.venv/bin/python bot.py

./scripts/install.sh --docker               # installs Docker instead of Python
docker compose up -d --build                # or run it in a container
```

Both installers are idempotent and support `--dry-run` / `-DryRun`, which prints
every command instead of running it — use that when changing them. `install.sh`
is pinned to LF by `.gitattributes`, as are the Docker files; a CRLF shebang breaks
it on Linux.

**Docker.** The `Dockerfile` is two stages: the first builds `/opt/venv`, the second
copies it next to the source at `/app` and runs as the unprivileged `flyxbot` user.
Dependencies are read out of `pyproject.toml` with `tomllib` at build time rather
than duplicated into a `requirements.txt` — keep it that way, and note that only
`pyproject.toml` is copied before the install step, so a cog edit doesn't invalidate
that layer. `.env` is in `.dockerignore` and reaches the container through
`env_file:` at run time, so the token never lands in a layer. `init: true` in the
compose file is load-bearing: Python installs no `SIGTERM` handler and PID 1 ignores
signals with a default disposition, so without an init `docker compose stop` sits
through the full grace period and then SIGKILLs the bot. The container runs
`read_only` with a tmpfs on `/tmp`, so scratch files have to go there. The only other
writable place is the `data` volume on `/app/data`, which holds the database. The
Dockerfile creates that folder as the `flyxbot` user because a new volume copies its
owner; without that the bot can't write to it.

`install.sh --docker` is a third mode alongside the default and `--systemd`, not an
addition to them: it installs Docker Engine from Docker's own apt repository and
skips Python, the virtualenv, and the unit file entirely. Distro detection lives in
`docker_repo_target`, which maps a derivative to its upstream suite through
`UBUNTU_CODENAME` - Mint's own `VERSION_CODENAME` (`vanessa`) is not a suite Docker
publishes. Ubuntu's `docker.io` package is deliberately not used: it predates
BuildKit-by-default, which the Dockerfile's cache mount needs, and it ships no
Compose v2. Both installers must keep working under `--dry-run`, so anything that
touches the system goes through `run`, and a bare command substitution outside it
(`dpkg --print-architecture`) still executes - keep those side-effect free.

The bot needs `DISCORD_TOKEN` in the environment or in a `.env` file. `config.py`
loads `.env` automatically; `bot.py` exits with a
readable message if no token is found.

## Architecture

**Startup.** `Flyxbot.setup_hook` loads every non-underscore `.py` in `cogs/` via
`Path.glob`, so it works on both Windows and POSIX and runs exactly once per process
(unlike an `on_ready` handler, which re-fires on every reconnect).

**Command tree is never auto-synced.** Syncing globally on each startup wastes rate
limits, so `cogs/owner.py` owns a prefix-only, owner-gated `sync` command. Any change to
a command signature needs a manual `>sync`.

**Configuration.** All guild IDs live in `config.py` as a frozen `Settings` dataclass
read from the environment. Never hardcode a snowflake in a cog — add a field to
`Settings` and a line to `.env.example`.

**Prefer a per-guild default to a configured ID.** `Settings` holds one snowflake shared
by every guild the bot is in, so it can only ever be correct in one of them. Resolve from
`ctx`/`guild` wherever Discord already gives an answer (`guild.default_role`, `ctx.channel`,
`ctx.me`). Gate commands on Discord permissions (`@commands.has_permissions`), never on a
configured role ID: a `commands.has_role(id)` check is bound at import time and locks the
command out of every other guild, including for its owner. `status` checks for the
guild's owner instead, because no Discord permission covers a bot's presence.

`owner_user_id` names a user rather than anything inside a guild, so the bot works in
any server with no setup beyond the invite. The three deliberate exceptions are Channel
Flashback (`cogs/flashback.py`) and the action log (`cogs/actionlog.py`): a scheduled task
or a gateway event has no `ctx` to resolve a channel from, so theirs come from `.env`, and
neither cog loads until they're set. The action log also ignores every server but its
channel's own, so nothing leaks between servers. The third is Phoenem Wrapped
(`cogs/wrapped.py`), which the owner asked to limit to one role in one server; it checks
that role inside the command, not with `has_role`. Don't add another setting that names a
role, channel, or guild without that same reason.

**Command surface.** Prefix is `>` (or a bot mention) and nearly everything is a
`commands.hybrid_command`, reachable both as `>name` and as a slash command. The
`roulette` and `sm` groups are `hybrid_group(invoke_without_command=True)` —
without that flag the parent callback fires *in addition to* the subcommand on prefix
invocations. Owner commands (`sync`, `reload`, `flashback`) are prefix-only by design.

**Error handling is global.** `bot.py` has one `on_command_error` plus a `tree.on_error`,
both routed through `friendly_error()`, which pattern-matches the discord.py error
hierarchy and returns a user-facing string (or `None` for "unexpected", which gets
logged with a traceback). Ordering inside that `match` matters: subclasses must come
before their bases (`MemberNotFound` before `UserInputError`, `MissingPermissions` before
`CheckFailure`). New commands should not add their own `@cmd.error` handler — the global
handler still runs too, so the user would get two replies.

**Music.** `cogs/music.py` runs one task per guild that plays its queue, and leaves
voice when that task ends, however it ends. A few things there look removable and aren't:

- `EXTRACTORS` is a security boundary. `play` takes links from any member, and without
  it yt-dlp would fetch any URL, including ones on the host's own network.
- yt-dlp downloads and pipes to ffmpeg. Handing ffmpeg the stream URL is simpler, but
  YouTube answers most of those with a 403.
- `play` joins voice, looks the song up, and loads yt-dlp all at once, and the lookup's
  result is reused for playback. What's left of the wait on YouTube is mostly the time
  its ads would take, which yt-dlp sits out; leave that alone.
- If YouTube starts refusing the bot, update yt-dlp. Don't add cookies, proxies, or
  tokens to get past its bot checks; the owner decided against that.

yt-dlp has no upper version bound on purpose, but Docker caches the install layer, so
picking up a new release takes `docker compose build --no-cache`. discord.py's `voice`
extra brings `davey`, the encryption Discord requires for voice; it's held below 0.2,
which discord.py 2.7.1 sends silence with. yt-dlp's `deno` extra is the JavaScript
runtime YouTube needs. ffmpeg is a system package: the Dockerfile and both
installers add it, and the cog doesn't load without it.

**Levels.** `cogs/levels.py` keeps XP in SQLite at `data/flyxbot.db`, the only file the
bot keeps. The XP range, cooldown, and formula in `progress` match MEE6's, and members' XP was
carried over from it, so changing the formula changes everyone's level. In the `systemd`
unit, `ReadWritePaths` is what lets the bot write there; `ProtectHome` blocks it otherwise.

**Phoenem Wrapped.** `cogs/wrapped.py` counts nothing live. `>wrapped scan` reads the year
from Discord into the same database as levels, five channels at a time
because Discord's limit is per channel. Each channel resumes from the last message read, so
it has to keep reading oldest first. It stores everyone and filters by
role when a card is made. It stores no message text; keep it that way. Quotes are counted
from `raw_mentions`, because `mentions` includes whoever a reply pinged.

**Roulette.** Only `roulette kick`, which people run on themselves, has a way back in. Don't
extend it to `modroulette` or `kick`: a moderator's kick shouldn't hand someone's roles back.
The order matters too. The DM goes out before the kick, because a bot can't DM someone it
shares no server with, and the roles are saved only once the kick has worked.

**Role menus.** `cogs/rolemenu.py` stores nothing: a button's custom ID is `rolemenu:` plus
the role's ID, so changing that prefix breaks every menu already posted. `check_can_offer`
is a security boundary: without it, anyone with Manage Roles could make a button for a role
above their own.

**Adding a command** means dropping a `.py` file in `cogs/` with a `commands.Cog`
subclass and an `async def setup(bot)`. No registration list to update, but list the
command in `Command Reference.md` and the README, along with any permission it checks.

## Conventions

- `from __future__ import annotations` at the top of every module; `Flyxbot` is imported
  under `TYPE_CHECKING` in cogs to avoid a circular import.
- Gate destructive commands with both `@commands.has_permissions(...)` and
  `@commands.bot_has_permissions(...)`, plus `@commands.guild_only()` wherever `ctx.guild`
  is dereferenced. Where an argument escalates what a command does (`modroulette`'s
  `ban`), check the extra permission in the body — the decorator only sees the floor.
- Pass `reason=` on every audit-logged action (kick, ban, role change, channel edit).
- Use `app_commands.describe(...)` so slash options get help text.
- Nothing blocking in a coroutine — no `time.sleep`, no sync HTTP. Ruff's `ASYNC` rules
  are enabled to catch this.

## Git

Work happens on `Dev`; `main` is what PRs target. The live bot deploys from `main`. Deploy
`Dev` only to test something, and put the bot back on `main` afterwards.

**Commit continuously, not in one batch at the end.** Every completed unit of work is a
commit, and the tree should import and pass `ruff check` at each one. Batching a whole
session into a single commit loses the reasoning, and anything built and then reworked
later in the same session never reaches the log at all.

- Run `ruff check .` and `ruff format --check .` before staging. A commit that fails
  lint is one someone else has to bisect through later.
- Keep a commit to one logical change. Reach for a second commit rather than a subject
  line with "and" in it.
- Stage deliberately: read `git status` and `git diff --stat` first. Drop line-ending
  churn — a file that shows as modified but has an empty `git diff` is CRLF noise, not
  a change, and `git checkout --` it.
- Subject in the imperative mood ("Remove the lockdown commands", not "Removed"). Use
  the body for *why*; the diff already covers *what*.
- Prefer a new commit to amending or force-pushing one that has been pushed.
- Never commit `.env` — it holds the token and is gitignored. `.env.example` is where a
  new setting gets recorded.
- Removing a command changes its slash-command registration too: note that the change
  needs a manual `>sync` (see **Command tree is never auto-synced**).
