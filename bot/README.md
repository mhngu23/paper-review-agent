# bot/

Chat front ends for the reviewer. All share `core.py`: the file checks
(.pdf/.docx/.tex/.zip, 20 MB max), a queue that runs one review at a time (one review per
requester, and up to five waiting behind the one that is running), and deletion of the paper
once the review is done or fails. Each front end checks its own allowlist.

Setup, settings, usage and troubleshooting for each one are in its guide:

| File | Platform | Guide | Status |
|---|---|---|---|
| `discord_bot.py` | Discord | [docs/guides/discord.md](../docs/guides/discord.md) | Verified live in a server channel |
| `slack_bot.py` | Slack (Socket Mode) | [docs/guides/slack.md](../docs/guides/slack.md) | Verified live in a public channel |
| `teams_bot.py` | Microsoft Teams | [docs/guides/teams.md](../docs/guides/teams.md) | Unit tests only, not run against a tenant |

The reviewer also runs without a chat platform: [docs/guides/cli.md](../docs/guides/cli.md).
GitHub links, private repositories and the bot account are described under "GitHub links" in
the [main README](../docs/github-links.md).

## How the code is split

- `core.py`: the queue, the file checks, the inbox folders and their deletion. It re-exports
  what the front ends need from `backend/`.
- `replies.py`: first replies. A small model writes them, with fixed text as the fallback;
  `ACK_STYLE=template` turns the model off, and a model call slower than `ACK_TIMEOUT_SECONDS`
  is dropped for the fixed text. The allowlist refusal is always fixed text. It also times each
  first reply for the Discord and Slack front ends and prints one line per reply.
- `discord_bot.py`: the Discord adapter and its `Handler`. Discord lets the bot read the
  chat, so a re-review finds the earlier paper and review there. It ignores other bots except
  those in `DISCORD_TEST_BOT_IDS`.
- `chat_logic.py`: shared by Teams and Slack, which don't read chat history. It decides what
  a message means, writes the first replies and remembers two things per requester, in
  memory only: a link waiting on an invitation, and the text of the last successful review.
- `teams_logic.py` and `slack_logic.py`: each platform's settings, wording and mention
  format. `slack_logic.py` also decides which Slack events are for the bot.
- `teams_bot.py` and `slack_bot.py`: thin adapters that connect to the platform.

`chat_logic.py`, `teams_logic.py` and `slack_logic.py` import no chat SDK, and they are what
the Teams and Slack tests run.

Add a platform by writing a new adapter that downloads the attachment into
`core.new_inbox()` and calls `core.ReviewQueue.submit()`.
