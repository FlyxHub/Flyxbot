# Command reference

Every Flyxbot command, what it does, and who can use it. For setup and longer
explanations, see the [README](README.md).

- Run a command as `>command` or `/command`, unless it's marked as text only.
- `<this>` is required and `[this]` is optional.
- **You need** is the Discord permission the member running the command must have.
- **Bot needs** is what the bot's role must have, on top of View Channels, Send Messages,
  and Read Message History, which it needs everywhere.
- Commands only work in a server, except the ones marked with \*, which also work in a
  direct message to the bot.

## Fun and lookup

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `ping`\* | Shows the bot's current latency. | Nothing | Nothing extra |
| `poop`\* | Sends a joke message. | Nothing | Nothing extra |
| `coinflip`\* | Flips a coin. | Nothing | Nothing extra |
| `dice`\* | Rolls a six-sided die. | Nothing | Nothing extra |
| `number <num1> <num2>`\* | Picks a random number between two numbers. The first must be smaller. | Nothing | Nothing extra |
| `quickpoll <question>`\* | Posts a yes/no poll with reactions. | Nothing | Embed Links, Add Reactions |
| `av [member]`\* | Shows a member's avatar. Defaults to you. | Nothing | Embed Links |
| `whois [member]` | Shows when a member joined and made their account, plus their roles and ID. Defaults to you. | Nothing | Embed Links |
| `roulette kick` | One-in-six chance of kicking **you**. If you lose, the bot DMs you an invite, and gives your roles back if you rejoin within 7 days. | Nothing | Kick Members, plus Create Invite and Manage Roles for the way back |
| `roulette ban` | One-in-six chance of banning **you**. | Nothing | Ban Members |
| `>help [command]`\* | Lists the text commands, or explains one. Text only. | Nothing | Nothing extra |

## Levels

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `rank [member]` | Posts a card with a member's level, rank, and XP. Defaults to you. | Nothing | Attach Files |
| `levels [page]` | Shows the server's leaderboard, 10 members at a time. | Nothing | Embed Links |

## Music

These need ffmpeg on the machine that runs the bot; without it they're turned off.

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `play <query>` | Plays a song, or adds it to the queue. Takes a song name, or a YouTube or SoundCloud link. Start with `sc:` to search SoundCloud. | To be in a voice channel; the bot's, if it's already playing | Connect, Speak |
| `pause` | Pauses the music. | To be in the bot's voice channel | Nothing extra |
| `resume` | Resumes paused music. | To be in the bot's voice channel | Nothing extra |
| `skip` | Skips the current song. | To be in the bot's voice channel | Nothing extra |
| `stop` | Stops the music, clears the queue, and leaves. | To be in the bot's voice channel | Nothing extra |
| `nowplaying` | Shows the current song. | Nothing | Nothing extra |
| `queue` | Shows the next 10 songs. | Nothing | Nothing extra |

## Phoenem Wrapped

Only available when it's configured.

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `/wrapped me [member]` or `>wrapped [member]` | Shows a member's recap of the year. Defaults to you. That member needs the Phoenem role too. | The Phoenem role | Attach Files |
| `wrapped everyone [dm]` | Shows the whole group's year. Set `dm` to `true` to also DM every member their own recap. | The Phoenem role. For `dm`, also being the bot's owner. | Attach Files |

## Moderation

`kick`, `ban`, and `modroulette` only work on members whose highest role is below yours,
unless you own the server. The bot's own role has to be above theirs too.

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `kick <member> [reason]` | Kicks a member. | Kick Members | Kick Members |
| `ban <member> [reason]` | Bans a member. Their messages stay. | Ban Members | Ban Members |
| `unban <user> [reason]` | Unbans a user. Takes a user ID. | Ban Members | Ban Members |
| `modroulette <member> [kick]` | One-in-six chance of kicking the member. | Kick Members | Kick Members |
| `modroulette <member> ban` | One-in-six chance of banning the member. | Kick Members and Ban Members | Kick Members and Ban Members |
| `purge <count> [user]` | Deletes up to 100 recent messages in the current channel, or only that user's. Skips pinned messages and anything older than two weeks. Can't be undone. | Manage Messages | Manage Messages |
| `sm set <seconds>` | Sets slowmode in the current channel, up to 21600 seconds (6 hours). | Manage Channels | Manage Channels |
| `sm off` | Turns off slowmode in the current channel. | Manage Channels | Manage Channels |

## Role menus

You can only add roles below your own highest role, unless you own the server. The bot's
role has to be above them too. Anyone can press the buttons.

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `rolemenu create <text>` | Posts a role menu in the current channel. | Manage Roles | Manage Roles |
| `rolemenu add <menu> <role> <label> [emoji]` | Adds a button to a role menu. `menu` is a link to its message. As a text command, put the label in quotes. | Manage Roles | Manage Roles |

## Server owner

| Command | What it does | You need | Bot needs |
| --- | --- | --- | --- |
| `status [presence] [activity_type] [text]` | Sets the bot's status and activity, which show in every server it's in. Leave out `text` to clear the activity. | To own the server | Nothing extra |

- `presence` is `online`, `idle`, `dnd`, or `invisible`. It defaults to `online`.
- `activity_type` is `playing`, `watching`, `listening`, or `competing`. It defaults to
  `playing`.

## Bot owner

These are text only, and only the owner of the bot's Discord application can run them.

| Command | What it does | Bot needs |
| --- | --- | --- |
| `>sync` | Registers the slash commands in every server. | Nothing extra |
| `>sync ~` | Syncs commands registered only to this server. | Nothing extra |
| `>sync *` | Copies all the slash commands to this server. | Nothing extra |
| `>sync ^` | Clears this server's own copies. Fixes duplicate slash commands. | Nothing extra |
| `>sync !` | Clears the slash commands from every server. `>sync` brings them back. | Nothing extra |
| `>sync <server IDs>` | Syncs the servers with those IDs. | Nothing extra |
| `>reload <extension>`\* | Reloads one cog without restarting, for example `>reload cogs.fun`. | Nothing extra |
| `>wrapped scan` | Reads the year's messages for Phoenem Wrapped. Only available when it's configured. | Nothing extra |
| `>flashback`\* | Runs today's Channel Flashback now instead of waiting for 9AM. Only available when it's configured. | Embed Links |
