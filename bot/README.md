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
| `zalo_bot.py` | Zalo (Bot Platform, long polling) | [docs/guides/zalo.md](../docs/guides/zalo.md) | Unit tests only, not run against Zalo |

The state reactions, discussion and watched papers are on Discord and Slack only, progress updates
also in a private chat on Zalo. On Discord and Slack they were run live on 2026-12-24
([docs/tested.md](../docs/tested.md) says which parts); on Zalo they have unit tests only.

The reviewer also runs without a chat platform: [docs/guides/cli.md](../docs/guides/cli.md).
GitHub links, private repositories and the bot account are described under "GitHub links" in
the [main README](../docs/github-links.md).

## How the code is split

The four front ends have one shape. The shared rules (`decide` in `chat_logic.py`) decide what
a message asks for, from plain values. The shared handler (`Handler` in `chat_logic.py`) carries
that out: it fetches the repository, queues the task and writes the first reply. An adapter
supplies what its platform lets it see of a message and how to post there.

- `core.py`: the queue, the file checks, the inbox folders and their deletion. It re-exports
  what the front ends need from `backend/`. The queue reports each job's states and progress
  to callbacks given at submit; it knows nothing of reactions or threads. It can also say where
  a requester's job stands (running, at which stage and since when, or waiting behind how many),
  which is what "are you still there?" is answered from.
- `replies.py`: first replies and conversation replies. A small model writes them, with fixed text as the fallback;
  `ACK_STYLE=template` turns the model off, and a model call slower than `ACK_TIMEOUT_SECONDS`
  is dropped for the fixed text. The allowlist refusal is always fixed text. It also times each
  first reply for the Discord and Slack front ends and prints one line per reply.
- `context.py`: the conversation a reply is given, within a budget in tokens: the newest
  messages kept, the summary of the older ones (written by the small model, kept in memory per
  place), and the turns Teams and Zalo keep in memory because they cannot read earlier messages.
- `reactions.py`: turns a job's states into the one state reaction on the request (eyes,
  hourglass, check mark, warning). Each front end gives it its own emoji and add/remove calls.
- `progress.py`: the wording of progress updates and their limits: none in the first 60
  seconds of a run, then at most four per task.
- `discussion.py`: discussion replies. It builds the conversation text handed to
  `backend/discuss.py`, runs one reply at a time behind a lock, outside the queue, and deletes
  the paper fetched for the reply.
- `watching.py`: watched papers. `record_review`, `set_deadline`, `stop` and `tick(now)`, which
  returns the offers, reminders, digests and introductions that are due; the front end posts
  them and calls `confirm` for each one that was posted. It imports no chat
  SDK and reads no clock. Its state is one JSON file per front end, outside the repository
  (`WATCH_STATE_FILE`), with no text of a paper or a review.
- `chat_logic.py`: the shared rules and the shared handler. `decide` names what a message asks
  for: a task on a paper, a retry after an invitation, a discussion, a control word ("deadline
  <date>", "stop watching") or a fixed answer. `Handler.handle` decides and carries out in one
  call; Teams, Slack and Zalo use it. `RememberingHandler` is that handler with the turns kept in
  memory, for Teams and Zalo. It remembers two things per requester, in memory only: a link
  waiting on an invitation, and the text of the last successful review. `Handler.carry_out` is
  the carrying out alone; Discord uses it. `Edits` remembers which messages were handled and says
  whether an edited one is now to be handled as if it had just been sent.
- `discord_logic.py`, `slack_logic.py` and `teams_logic.py`: each platform's settings, wording
  and mention format for the shared rules. `slack_logic.py` also decides which Slack events are
  for the bot, and its `Front` posts the reactions, progress updates, discussion replies and
  what is due for the watched papers in the channels named in `SLACK_WATCH_CHANNEL_IDS`.
- `discord_bot.py`: the Discord adapter. Discord lets the bot read earlier messages, and each
  read costs a call, so the adapter reads only when the rules ask: it gives `decide` what the
  message itself shows, looks up what `decide` names (an earlier paper and its review, an earlier
  result, a link that was waiting before a restart) and asks again. It keeps the waiting link
  itself, opens a thread on a request for the progress updates and the result, and runs the
  timer for watched papers in the channels named in `DISCORD_WATCH_CHANNEL_IDS`. It ignores
  other bots except those in `DISCORD_TEST_BOT_IDS`.
- `zalo_logic.py`: the same for Zalo, and its `Front`. A file on Zalo carries no words, so `Front`
  puts a file and the message next to it together before it hands them on; what the words mean is
  decided by `chat_logic.meaning`, which `decide` uses too. It also reads the
  updates, remembers the address of the paper sent last, and posts a result as a message or a file.
- `teams_bot.py`, `slack_bot.py` and `zalo_bot.py`: thin adapters that connect to the platform.

`chat_logic.py` and the four `*_logic.py` files import no chat SDK, and the tests run them
without one. The Discord adapter is tested with fakes in place of Discord's messages.

Add a platform by giving `chat_logic.Platform` its settings and wording, and writing an adapter
that hands each message to `chat_logic.Handler.handle` with the callables that post there.
Reactions, progress updates, discussion and watched papers are optional for an adapter: Teams
passes none of the callbacks and works without them.
