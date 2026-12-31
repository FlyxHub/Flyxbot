# Flyxbot

Flyxbot is a moderation and entertainment bot for a single Discord server. It
provides kick, ban, purge, and slowmode commands for
moderators, music, levels, games, and lookup commands for everyone, and direct-message
alerts when someone edits or deletes a message that mentions you.

Every command works two ways: as a text command with the `>` prefix, and as a
slash command.

Flyxbot is built on [discord.py](https://discordpy.readthedocs.io/) 2.7 and runs
on Python 3.11 or later.

## Contents

- [Before you begin](#before-you-begin)
- [Create the Discord application](#create-the-discord-application)
- [Invite the bot to your server](#invite-the-bot-to-your-server)
- [Run with Docker](#run-with-docker)
- [Install on Linux](#install-on-linux)
- [Install on Windows](#install-on-windows)
- [Configure the bot](#configure-the-bot)
- [Start the bot](#start-the-bot)
- [Register the slash commands](#register-the-slash-commands)
- [Command reference](#command-reference)
- [Update to a new version](#update-to-a-new-version)
- [Troubleshoot](#troubleshoot)
- [Uninstall](#uninstall)
- [Modify the bot](#modify-the-bot)

## Before you begin

You need the following:

| Requirement | Notes |
| --- | --- |
| A Discord account with **Manage Server** permission | You need it on the server that hosts the bot. |
| Ubuntu 22.04 or later, or Windows 10 or later | Other Linux distributions work if they use `apt`. Docker works on any host, including macOS. |
| Git | Used to clone this repository. |
| An internet connection | The installer downloads Python and the bot's dependencies. |

You don't need to install Python yourself. The installers do it for you if a
suitable version is missing, and the Docker image brings its own.

If you're redeploying and already have a bot token, skip to
[Install on Linux](#install-on-linux) or
[Install on Windows](#install-on-windows).

## Create the Discord application

Do this once per bot. If you already have a token, go to
[Install on Linux](#install-on-linux).

1. Sign in to the
   [Discord Developer Portal](https://discord.com/developers/applications).
1. Select **New Application**, enter a name, accept the terms, and select
   **Create**.
1. In the left sidebar, select **Bot**.
1. Under **Privileged Gateway Intents**, turn on both of the following:
   - **Server Members Intent**. The bot uses it to look members up.
   - **Message Content Intent**. The bot uses it to read `>` commands and to
     report edited or deleted messages.
1. Select **Save Changes**.
1. Under the bot's username, select **Reset Token**, confirm, and then select
   **Copy**.

> [!IMPORTANT]
> The token is a password for your bot. Anyone who has it can control the bot.
> Store it only in the `.env` file described in
> [Configure the bot](#configure-the-bot), which Git ignores. Never commit it. If
> you leak it, return to this page and select **Reset Token** to invalidate the
> old one.

Paste the token somewhere safe for now. You need it during installation.

## Invite the bot to your server

1. Copy the following URL and replace `YOUR_CLIENT_ID` with the **Application ID**
   from the portal's **General Information** page:

   ```text
   https://discord.com/oauth2/authorize?client_id=YOUR_CLIENT_ID&permissions=271707223&scope=bot+applications.commands
   ```

1. Open the URL in a browser.
1. Select your server, and then select **Authorize**.

The `permissions=271707223` value grants exactly what Flyxbot's commands need:

| Permission | Required by |
| --- | --- |
| View Channels, Send Messages, Read Message History | Every command |
| Embed Links | `whois`, `av`, `quickpoll`, the DM alerts, and the action log |
| Attach Files | `rank`, `wrapped`, and the action log to keep copies of deleted images and bulk-deleted text |
| Add Reactions | `quickpoll` |
| Kick Members | `kick`, `modroulette`, `roulette kick` |
| Ban Members | `ban`, `unban`, `modroulette`, `roulette ban` |
| Manage Channels | `sm set`, `sm off` |
| Manage Messages | `purge` |
| Manage Roles | The [role menus](#role-menus), and giving roles back after `roulette kick` |
| Create Invite | `roulette kick`, to invite the loser back |
| Connect, Speak | The [music commands](#music) |

> [!CAUTION]
> Discord permissions aren't enough on their own. In **Server Settings > Roles**,
> drag the bot's role *above* every role it needs to act on. A bot can't kick or
> ban a member whose highest role sits above its own, even with Administrator.
> This is the most common cause of "I don't have permission to do that" after a
> working install.

## Run with Docker

Docker is the shortest path. You don't need the installers, and you don't need
Python on the host - the image brings its own. Skip to
[Install on Linux](#install-on-linux) if you'd rather run the bot directly.

You need [Docker Engine](https://docs.docker.com/engine/install/) 23 or later, or
[Docker Desktop](https://docs.docker.com/desktop/). Both include Compose v2, which
is the `docker compose` command used below.

On Ubuntu or Debian, the installer can do that part for you:

```sh
git clone https://github.com/FlyxHub/Flyxbot.git
cd Flyxbot
./scripts/install.sh --docker
```

That adds Docker's apt repository, installs Docker Engine and Compose v2, puts you
in the `docker` group, and creates `.env`. It installs no Python and creates no
virtualenv - the image carries its own. Then set your token and skip to step 4
below. Add `--start` to build and launch the container in the same run, once your
token is in place.

> [!CAUTION]
> Membership in the `docker` group is equivalent to root: anyone in it can start a
> container that mounts the whole host filesystem. That's the normal trade for not
> typing `sudo` in front of every command, but it is a real one. Log out and back
> in afterwards, or the group won't apply to your current shell.

Otherwise, install Docker yourself and continue here:

1. Clone the repository and enter it:

   ```sh
   git clone https://github.com/FlyxHub/Flyxbot.git
   cd Flyxbot
   ```

1. Create the `.env` file from the example:

   ```sh
   cp .env.example .env      # Linux and macOS
   copy .env.example .env    # Windows
   ```

1. Open `.env`, set `DISCORD_TOKEN` to the token you copied earlier, and save it.
   See [Settings](#settings) for what else you can put in there.

1. Build the image and start the bot:

   ```sh
   docker compose up -d
   ```

   The first build takes a minute or two. After that, only a change to
   `pyproject.toml` makes it reinstall dependencies.

1. Confirm that it connected:

   ```sh
   docker compose logs -f
   ```

   Look for `Connected as YourBot#1234`. Press <kbd>Ctrl</kbd>+<kbd>C</kbd> to
   stop following the log - the bot keeps running.

Now go to [Register the slash commands](#register-the-slash-commands).

### Manage the container

Run these from the repository folder.

| Task | Command |
| --- | --- |
| Follow the logs | `docker compose logs -f` |
| Read the last 50 lines | `docker compose logs --tail 50` |
| Restart after changing `.env` | `docker compose restart` |
| Stop the bot | `docker compose stop` |
| Start it again | `docker compose start` |
| Rebuild after changing the code | `docker compose up -d --build` |
| Stop and remove the container | `docker compose down` |

`restart: unless-stopped` in `docker-compose.yml` means the bot comes back after
a crash and starts again when the host reboots. It stays down after
`docker compose stop` until you start it again.

> [!IMPORTANT]
> The container reads `.env` when it starts, so `docker compose restart` is what
> applies a setting change. The file is never copied into the image, which is why
> the token can't leak into a layer you push somewhere.

> [!TIP]
> To edit a cog without rebuilding, add a bind mount to the `flyxbot` service in
> `docker-compose.yml`:
>
> ```yaml
>     volumes:
>       - ./cogs:/app/cogs:ro
> ```
>
> Then `>reload cogs.fun` picks up a change to that cog without restarting
> anything. Take the mount back out before you deploy.

### What the image does

| Choice | Reason |
| --- | --- |
| `python:3.13-slim`, two stages | Only the finished virtualenv is copied forward, so pip and the build tools don't ship. |
| Dependencies read from `pyproject.toml` | One dependency list in the repo instead of two that drift apart. |
| Runs as the `flyxbot` user, read-only filesystem | The bot only writes to `/tmp`, which is held in memory, and to its database. |
| A `data` volume | It holds the database, so everyone's XP survives a rebuild. |
| `init: true` | Python installs no `SIGTERM` handler, and PID 1 ignores signals with a default disposition. Without an init to forward it, every `docker compose stop` would wait out the 10-second grace period and then kill the bot. |
| Log rotation at 10 MB x 3 | A bot that runs for months otherwise fills the disk with JSON logs. |

## Install on Linux

These steps target Ubuntu. They also work on Debian and other `apt`-based
distributions.

1. Install Git if it's missing:

   ```sh
   sudo apt-get update && sudo apt-get install -y git
   ```

1. Clone the repository and change into it:

   ```sh
   git clone https://github.com/FlyxHub/Flyxbot.git
   cd Flyxbot
   ```

1. Run the installer:

   ```sh
   ./scripts/install.sh
   ```

   The installer finds a Python 3.11 or later interpreter, or installs one from
   `apt`, along with `ffmpeg` for the music commands. It then creates a virtual
   environment in `.venv`, installs the bot's
   dependencies, and creates `.env` from `.env.example`.

1. Continue to [Configure the bot](#configure-the-bot).

To preview the installation without changing anything, run
`./scripts/install.sh --dry-run` first. It prints every command it would run.

### install.sh options

| Option | Description |
| --- | --- |
| `--systemd` | Also creates a `systemd` service so the bot starts at boot. The installer writes the service but doesn't start it, so you can add your token first. |
| `--service-user NAME` | Sets the user the service runs as. Defaults to the user running the installer. |
| `--docker` | Installs Docker Engine and Compose v2 instead of Python and a virtualenv. See [Run with Docker](#run-with-docker). |
| `--start` | With `--docker`, builds the image and starts the container. Refuses to start while `DISCORD_TOKEN` is still empty. |
| `--dry-run` | Prints each command instead of running it. Changes nothing. |
| `--help` | Prints usage and exits. |

`--docker` and `--systemd` are alternatives, and the installer says so rather than
doing half of each: with Docker, Compose's `restart: unless-stopped` is what brings
the bot back after a reboot, so there's no unit to write.

> [!NOTE]
> The installer is safe to run again. It reuses an existing `.venv` if the
> version is new enough, it never overwrites an existing `.env`, and `--docker`
> leaves Docker alone if a working Compose v2 is already installed.

### If your distribution ships an old Python

Ubuntu 22.04 ships Python 3.10, which is older than this bot requires. The
installer handles this: it installs a newer Python from `apt`, and if the release
offers nothing new enough, it adds the
[deadsnakes PPA](https://launchpad.net/~deadsnakes/+archive/ubuntu/ppa) and
installs from there. No action is needed from you.

## Install on Windows

1. Install [Git for Windows](https://git-scm.com/install/windows) if it's missing.
   Alternatively, run `winget install --id Git.Git -e`.
1. Open PowerShell.
1. Clone the repository and change into it:

   ```powershell
   git clone https://github.com/FlyxHub/Flyxbot.git
   cd Flyxbot
   ```

1. Run the installer:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
   ```

   The installer finds a Python 3.11 or later interpreter, or installs one with
   `winget`, along with `ffmpeg` for the music commands. It then creates a virtual
   environment in `.venv`, installs the bot's
   dependencies, and creates `.env` from `.env.example`.

1. Continue to [Configure the bot](#configure-the-bot).

> [!NOTE]
> `-ExecutionPolicy Bypass` applies only to that one command. It doesn't change
> your system's script policy. Without it, PowerShell refuses to run the
> installer and reports that "running scripts is disabled on this system".

### install.ps1 options

| Option | Description |
| --- | --- |
| `-Force` | Deletes and recreates `.venv`. Use it if the environment is broken. |
| `-DryRun` | Prints each command instead of running it. Changes nothing. |

If `winget` isn't available, the installer downloads the Python installer from
[python.org](https://www.python.org/downloads/) instead.

## Configure the bot

The bot reads its settings from a `.env` file in the repository root. The
installer creates this file for you; with Docker you copy `.env.example` to
`.env` yourself.

1. Open `.env` in a text editor:

   ```sh
   nano .env          # Linux
   notepad .env       # Windows
   ```

1. Set `DISCORD_TOKEN` to the token you copied earlier:

   ```ini
   DISCORD_TOKEN=your-token-here
   ```

1. Save the file and close the editor.

Only `DISCORD_TOKEN` is required. Every other setting has a working default.

### Settings

| Variable | Default | Description |
| --- | --- | --- |
| `DISCORD_TOKEN` | *(none)* | The bot token. Required. |
| `COMMAND_PREFIX` | `>` | The prefix for text commands. Mentioning the bot always works as a prefix too. |
| `OWNER_USER_ID` | `307688449811415041` | The user who receives DM alerts about edited and deleted messages that mention them. |
| `FLASHBACK_CHANNEL_ID` | *(none)* | Channel Flashback reads old messages from this channel. |
| `FLASHBACK_TARGET_CHANNEL_ID` | *(none)* | Channel Flashback posts to this channel. |
| `FLASHBACK_TIMEZONE` | `UTC` | The timezone for Channel Flashback and Phoenem Wrapped, for example `America/Chicago`. |
| `LOG_CHANNEL_ID` | *(none)* | The action log posts to this channel. |
| `WRAPPED_ROLE_ID` | *(none)* | Phoenem Wrapped is for members with this role. |
| `WRAPPED_QUOTES_CHANNEL_ID` | *(none)* | Phoenem Wrapped counts who gets quoted in this channel. |

Every command works in any server as soon as the bot is invited - they all gate on
Discord permissions and read their targets from the invocation. `OWNER_USER_ID`
names a user rather than anything in your server, so set it to your own account if
you want the DM alerts.

**Channel Flashback** is off until both `FLASHBACK_*_CHANNEL_ID` settings are set.
Every day at 9AM in `FLASHBACK_TIMEZONE`, the bot picks one random message sent on
today's date in each earlier year, and posts each one as an embed in the target
channel. Messages from bots are skipped. The bot needs **Read Message History** in
the source channel, and **Send Messages** and **Embed Links** in the target.

**The action log** is off until `LOG_CHANNEL_ID` is set. It covers only the server
that channel is in, and posts an embed when any of these happen:

| About | Events |
| --- | --- |
| Messages | Deleted (with a copy of any images Discord still has), edited, and bulk deleted (with a text file of what they said, but no images). Messages from bots are skipped. |
| Members | Joined, left, banned, unbanned, timed out, nickname changed, and roles added or removed. |
| Roles | Created, deleted, and updated. |
| Channels | Created and deleted. |
| Voice | Joined, left, and moved between channels. |

The bot remembers the last 1,000 messages it saw since it started. It can't show an
older message that gets deleted, and it doesn't notice edits to one.

> [!CAUTION]
> The log includes messages deleted from private channels. Only let people see the
> log channel if they may see every channel the bot can.

**Phoenem Wrapped** is off until both `WRAPPED_*` settings are set. See
[Phoenem Wrapped](#phoenem-wrapped) for how to use it.

> [!TIP]
> To find an ID, turn on **User Settings > Advanced > Developer Mode** in Discord.
> You can then right-click any user and select **Copy ID**.

## Start the bot

### Run it in a terminal

Use this to test a new install, because you see errors immediately.

On Linux:

```sh
.venv/bin/python bot.py
```

On Windows:

```powershell
.venv\Scripts\python.exe bot.py
```

A working start logs a line like this:

```text
[2026-08-27 10:43:19] [INFO    ] flyxbot: Connected as Flyxbot (id=946718954217299999)
```

To stop the bot, press `Ctrl+C`.

> [!NOTE]
> Always start the bot with the interpreter inside `.venv`. A bare `python bot.py`
> uses your system Python, which doesn't have discord.py installed and fails with
> `ModuleNotFoundError: No module named 'discord'`.

### Run it as a service on Linux

A `systemd` service restarts the bot if it crashes and starts it at boot. This is
the recommended way to run Flyxbot long term.

1. If you didn't use `--systemd` during installation, run the installer again
   with that option:

   ```sh
   ./scripts/install.sh --systemd
   ```

1. Start the service and enable it at boot:

   ```sh
   sudo systemctl enable --now flyxbot
   ```

1. Confirm that it's running:

   ```sh
   systemctl status flyxbot
   ```

Manage the service with these commands:

| Task | Command |
| --- | --- |
| Follow the logs | `journalctl -u flyxbot -f` |
| Read recent errors | `journalctl -u flyxbot -p err -n 50` |
| Restart after a change | `sudo systemctl restart flyxbot` |
| Stop the bot | `sudo systemctl stop flyxbot` |
| Stop it starting at boot | `sudo systemctl disable flyxbot` |

The service reads `.env` when it starts, so restart it after you change any
setting.

### Run it at sign-in on Windows

Windows has no direct equivalent of `systemd`. To start the bot when you sign in,
create a scheduled task:

1. Open **Task Scheduler** and select **Create Task**.
1. On the **General** tab, enter `Flyxbot` as the name.
1. On the **Triggers** tab, select **New**, and then set **Begin the task** to
   **At log on**.
1. On the **Actions** tab, select **New**, and then set the following:
   - **Program/script**: the full path to `.venv\Scripts\python.exe`
   - **Add arguments**: `bot.py`
   - **Start in**: the full path to the repository folder
1. Select **OK**.

> [!NOTE]
> **Start in** is required. Without it, the bot can't find its `.env` file or its
> `cogs` folder.

## Register the slash commands

Text commands work as soon as the bot starts. Slash commands need to be
registered with Discord once.

Flyxbot doesn't register them automatically, because doing so on every start
wastes Discord's rate limits.

1. Start the bot.
1. In any channel on your server, send:

   ```text
   >sync
   ```

The bot replies with the number of commands it registered, and the slash
commands become available on every server the bot is in. If they don't show up
right away, restart Discord to refresh its command list.

> [!NOTE]
> Only the bot's owner can run `>sync`. Discord treats the owner as the account
> or team that owns the application in the Developer Portal.

Run `>sync` again whenever you add a command or change a command's name or
options. You don't need it after other code changes.

| Command | Effect |
| --- | --- |
| `>sync` | Registers commands on every server. |
| `>sync *` | Copies the commands onto the current server only, for testing. Run `>sync ^` when you're done, or every command shows up twice. |
| `>sync ^` | Removes the commands registered to the current server. |
| `>sync !` | Removes the commands registered on every server. Run `>sync` to bring them back. |

If every slash command shows up twice, run `>sync ^` and then `>sync`.

## Command reference

Run each of these as `>command` or `/command`. For every command's permissions in one
place, see the [command reference](Command%20Reference.md).

### Everyone

| Command | Description |
| --- | --- |
| `ping` | Shows the bot's current latency. |
| `poop` | Sends a joke message. |
| `coinflip` | Flips a coin. |
| `dice` | Rolls a six-sided die. |
| `number <num1> <num2>` | Returns a random number between two numbers. |
| `quickpoll <question>` | Posts a yes/no poll with reactions. |
| `av [member]` | Shows a member's avatar. Defaults to you. |
| `whois [member]` | Shows a member's join date, roles, and ID. Defaults to you. |
| `roulette kick` | One-in-six chance of kicking you, with an invite back. |
| `roulette ban` | One-in-six chance of banning you. |

If you lose `roulette kick`, the bot sends you a direct message with an invite that works
once, for 7 days. Rejoin in that time and you get your roles back, except any the bot can't
give out, like ones above its own. `modroulette` and `roulette ban` have no way back.

### Levels

| Command | Description |
| --- | --- |
| `rank [member]` | Posts a picture card with a member's level, rank, and XP. Defaults to you. |
| `levels [page]` | Shows the server's leaderboard, 10 members at a time. |

Members earn 15 to 25 XP for a message, at most once a minute, in every channel the
bot can read. The bot congratulates them in that channel when they reach a new level.
Each server has its own XP. Members who leave drop off the leaderboard, but get their
XP back if they return.

The XP is in one SQLite file, `data/flyxbot.db`, along with Phoenem Wrapped's data and the roles waiting for `roulette kick` losers. With Docker it's in the
`flyxbot_data` volume. To back it up while the bot runs, don't copy the file; ask
SQLite for a copy instead:

```sh
docker compose exec -T flyxbot python -c "import sqlite3; sqlite3.connect('data/flyxbot.db').execute(\"VACUUM INTO '/tmp/backup.db'\")"
docker compose exec -T flyxbot cat /tmp/backup.db > flyxbot-backup.db
docker compose exec -T flyxbot rm /tmp/backup.db
```

### Phoenem Wrapped

A picture card that sums up the year. Only members with the role in `WRAPPED_ROLE_ID`
can use these commands, get a card, or count towards the group's card.

| Command | Description |
| --- | --- |
| `/wrapped me [member]` or `>wrapped [member]` | Shows a member's messages, busiest day and hour, words typed, who they reply to most, how many times they were quoted, and their share of the year's quotes. Defaults to you. |
| `wrapped everyone [dm]` | Shows the whole group's year, with its most active and most quoted members. The bot's owner can add `true` to also DM every member their own card. |

Someone's quotes are the messages in `WRAPPED_QUOTES_CHANNEL_ID` that mention them. A
message that mentions two people counts once for each, so everyone's shares can add up to
more than 100%.

The numbers come from a scan, not from live counting, so the bot's owner has to run
`>wrapped scan` first. It reads every channel and public thread the bot can read, five at
a time, which can take a while on a busy server. Run it again at any time to pick up newer messages;
it carries on from where it stopped. Until the end of January the commands cover the
year that just ended, so run it once more after New Year to include the last days.

The scan covers everyone, so a member who gets the role later has a card right away. It
stores who sent each message and when, how many words it had, and who it replied to, but
not the text. Links, mentions, and emoji don't count as words.

### Music

Join a voice channel first. Everything except `nowplaying` and `queue` only works
from the channel the bot is playing in.

| Command | Description |
| --- | --- |
| `play <query>` | Plays a song, or adds it to the queue. Takes a song name, or a YouTube or SoundCloud link. |
| `pause`, `resume` | Pauses and resumes the music. |
| `skip` | Skips the current song. |
| `stop` | Stops the music, clears the queue, and leaves the channel. |
| `nowplaying` | Shows the current song. |
| `queue` | Shows the next 10 songs. |

Names are searched on YouTube. Start with `sc:` to search SoundCloud instead, for
example `play sc: some song`. A playlist link queues its first 50 songs.

The bot leaves after a minute alone in the channel, or after five minutes with
nothing to play. The queue isn't saved, so restarting the bot clears it.

> [!NOTE]
> YouTube sometimes refuses to serve a song. The bot says so and moves on, and it
> clears the queue after three refusals in a row. If that starts happening to every
> song, [update yt-dlp](#troubleshoot) first.

### Moderators

The **Who can run it** column lists the Discord permission a member needs.
`kick`, `ban`, and `modroulette` also only work on members whose highest role is below
yours, unless you own the server.

`purge` can't be undone. It skips pinned messages, and looks through the channel's last
1,000 messages from the past two weeks. If the user has left the server, use their user ID.

| Command | Description | Who can run it |
| --- | --- | --- |
| `kick <member> [reason]` | Kicks a member. | Kick Members |
| `ban <member> [reason]` | Bans a member. | Ban Members |
| `unban <user> [reason]` | Unbans a user. Accepts a user ID. | Ban Members |
| `modroulette <member> [kick\|ban]` | One-in-six chance of kicking or banning the member. | Kick Members, plus Ban Members to pick `ban` |
| `purge <count> [user]` | Deletes up to 100 recent messages in the current channel, or only that user's. | Manage Messages |
| `sm set <seconds>` | Sets slowmode in the current channel, up to 21600 seconds. | Manage Channels |
| `sm off` | Turns off slowmode in the current channel. | Manage Channels |
| `rolemenu create <text>` | Posts a [role menu](#role-menus) in the current channel. | Manage Roles |
| `rolemenu add <menu> <role> <label> [emoji]` | Adds a button to a role menu. | Manage Roles |

#### Role menus

A role menu is a message with buttons that members press to get a role, or to give it
back. To make one:

1. In the channel you want it in, run `/rolemenu create` with the message's text.
1. Right-click the message the bot posted and select **Copy Message Link**.
1. For each role, run `/rolemenu add` with that link, the role, and the button's label.

As a text command, put the label in quotes:

```text
>rolemenu add https://discord.com/channels/1/2/3 @Pings "Ping me" 👍
```

You can only add roles below your own highest role, and the bot's role has to be above
them too. To take a button away, delete the message and make a new menu.

### Server owner

| Command | Description |
| --- | --- |
| `status [presence] [activity_type] [text]` | Sets the bot's online status and activity, e.g. `status idle watching the door`. Omit `text` to clear the activity. |

### Bot owner

These are text commands only. They have no slash equivalent.

| Command | Description |
| --- | --- |
| `>sync [*\|^\|!]` | Registers slash commands. See [Register the slash commands](#register-the-slash-commands). |
| `>reload <extension>` | Reloads one cog without restarting, for example `>reload cogs.fun`. |
| `>wrapped scan` | Reads the year's messages for [Phoenem Wrapped](#phoenem-wrapped). Only available when it's configured. |
| `>flashback` | Runs today's Channel Flashback now instead of waiting for 9AM. Only available when Channel Flashback is configured. |

## Update to a new version

On Linux:

```sh
cd Flyxbot
git pull
.venv/bin/python -m pip install --upgrade -e .
sudo systemctl restart flyxbot        # omit if you run it in a terminal
```

On Windows:

```powershell
cd Flyxbot
git pull
.venv\Scripts\python.exe -m pip install --upgrade -e .
```

With Docker:

```sh
cd Flyxbot
git pull
docker compose up -d --build
```

Run `>sync` afterwards if the update added or renamed a command.

If you installed the `systemd` service before the bot had levels, run
`./scripts/install.sh --systemd` again. Without that, the service can't write its
database, and the level and roulette commands don't load.

## Troubleshoot

| Symptom | Cause | Fix |
| --- | --- | --- |
| `No bot token found` | `.env` is missing or `DISCORD_TOKEN` is empty. | Follow [Configure the bot](#configure-the-bot). |
| `Discord rejected the token` | The token is wrong, or it was reset in the portal. | Reset the token in the Developer Portal and update `.env`. |
| `This bot needs the Server Members and Message Content intents` | The privileged intents are off. | Turn both on, as described in [Create the Discord application](#create-the-discord-application). |
| `ModuleNotFoundError: No module named 'discord'` | You started the bot with the system Python. | Use the interpreter in `.venv`. See [Start the bot](#start-the-bot). |
| Slash commands don't appear in Discord | They were never registered. | Run `>sync`. See [Register the slash commands](#register-the-slash-commands). |
| `>` commands do nothing, but slash commands work | The Message Content intent is off. | Turn it on in the Developer Portal, then restart the bot. |
| The bot replies "I don't have permission to do that" | The bot's role sits below the target member's role. | Move the bot's role higher in **Server Settings > Roles**. |
| The bot replies "You don't have permission to do that" | Your account is missing the Discord permission the command needs. | Check the **Who can run it** column in [Commands](#commands), then grant that permission to one of your roles. |
| The music commands don't exist, and the log says `ffmpeg isn't installed` | The bot can't find `ffmpeg`. | Rerun the installer, or install `ffmpeg` yourself, then restart the bot. |
| The level commands don't exist, and the log says `Failed to load extension cogs.levels` | The bot can't write to its `data` folder. | With `systemd`, rerun `./scripts/install.sh --systemd`. Otherwise give the user the bot runs as write access to `data`. |
| Every YouTube song fails | YouTube changed and the installed yt-dlp is out of date. | In Docker, run `docker compose build --no-cache`, then `docker compose up -d`. Otherwise run `pip install --upgrade "yt-dlp[default,deno]"` with the `pip` in `.venv`, then restart the bot. |
| `bad interpreter: /usr/bin/env bash^M` | The script has Windows line endings, usually from copying files instead of cloning. | Clone the repository with Git instead of copying it, or run `sed -i 's/\r$//' scripts/install.sh`. |
| `running scripts is disabled on this system` | PowerShell's execution policy blocks the installer. | Start it with `powershell -ExecutionPolicy Bypass -File scripts\install.ps1`. |
| `error: externally-managed-environment` | You ran `pip` outside the virtual environment. | Use `.venv/bin/pip`, or rerun `./scripts/install.sh`. |
| `env file /path/.env not found` from Compose | You never created `.env`. | Run `cp .env.example .env` and set the token. |
| Code changes don't take effect in Docker | The container still runs the image built from the old code. | Run `docker compose up -d --build`. A plain `restart` only rereads `.env`. |
| `unknown flag: --mount` while building | Docker is old enough to be using the pre-BuildKit builder. | Upgrade to Docker Engine 23 or later, or build with `DOCKER_BUILDKIT=1 docker compose build`. |
| `Improper token has been passed` in Docker | `.env` has Windows (CRLF) line endings, leaving a trailing `\r` on the token value. | Recreate `.env` with LF endings (e.g. `dos2unix .env`), or edit it directly on the Linux host. |

To see what the bot is doing, read its log output. In a terminal it prints to the
screen. As a service, read it with `journalctl -u flyxbot -f`. In Docker, read it
with `docker compose logs -f`.

## Uninstall

1. Stop and remove the service, if you created one:

   ```sh
   sudo systemctl disable --now flyxbot
   sudo rm /etc/systemd/system/flyxbot.service
   sudo systemctl daemon-reload
   ```

1. Or, if you ran it in Docker, remove the container and its image:

   ```sh
   docker compose down --rmi local
   ```

   Add `--volumes` to delete everyone's XP too. That can't be undone.

1. Delete the repository folder.
1. In the Developer Portal, delete the application, or select **Reset Token** so
   the old token stops working.

Removing the bot from a server without deleting it: in Discord, open
**Server Settings > Members**, find the bot, and remove it.

## Modify the bot

### Project layout

| Path | Contents |
| --- | --- |
| `bot.py` | Startup, cog loading, and the global error handler. |
| `config.py` | Settings, read from the environment. |
| `cogs/fun.py` | Commands available to everyone. |
| `cogs/roulette.py` | `roulette`, and the way back in after losing. |
| `cogs/moderation.py` | Moderator commands. |
| `cogs/music.py` | The music commands and the player behind them. |
| `cogs/admin.py` | `status`, gated on the server owner. |
| `cogs/listeners.py` | The owner's DM alerts. |
| `cogs/actionlog.py` | The action log. |
| `cogs/rolemenu.py` | The role menus. |
| `cogs/levels.py` | XP, levels, and the leaderboard. |
| `cogs/wrapped.py` | Phoenem Wrapped: the scan and the cards. |
| `cogs/owner.py` | `sync` and `reload`. |
| `scripts/` | The installers. |
| `Dockerfile` | The two-stage build for the container image. |
| `docker-compose.yml` | How that image is run: `.env`, restart policy, log rotation, and the `data` volume. |

### Add a command

1. Create a `.py` file in `cogs/`.
1. Define a `commands.Cog` subclass that holds your commands.
1. Add an `async def setup(bot)` function that calls `await bot.add_cog(...)`.
1. Restart the bot, or run `>reload cogs.yourfile`.
1. Run `>sync` to register the slash version.

The bot loads every file in `cogs/` at startup, so there's no list to update.
Your command doesn't need its own error handler; the global handler in `bot.py`
reports the common failures.

### Check your changes

Install the development dependencies once:

```sh
.venv/bin/python -m pip install -e ".[dev]"
```

Then run the linter and formatter:

```sh
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format .
```
