# Login, usage caps and settings

[← Back to the README](../README.md)

The reviewer uses this PC's Claude Code login (a Claude subscription) unless
`ANTHROPIC_API_KEY` is set, in which case reviews are billed to that key with no code change.

Each review is capped by `REVIEW_MAX_BUDGET_USD` and `REVIEW_MAX_TURNS`. The dollar figure is
the SDK's estimate at API prices, not a charge: on a subscription nothing is billed, but
reviews count against the plan's usage limits. A review that hits a cap is cut short and says
what it didn't cover.

A discussion reply (an answer to a question about a result, on Discord and Slack) has its own
caps: `DISCUSSION_MAX_BUDGET_USD` and `DISCUSSION_MAX_TURNS`. Watching a paper uses no
Claude usage: the bot only asks GitHub for the repository's latest commit.

> [!TIP]
> In one test, a full review of a LaTeX folder took 52 turns and about 3 dollars
> API-equivalent. The example values (2 dollars, 40 turns) stop a review of that size early,
> so raise them for whole-paper reviews of LaTeX source.

> [!NOTE]
> Anthropic's Agent SDK docs say: "Unless previously approved, Anthropic does not allow third
> party developers to offer claude.ai login or rate limits for their products, including
> agents built on the Claude Agent SDK." If you run the bot on a subscription, keep it to a
> small private group, or switch to an API key.

### Shared settings

These `.env` settings apply to every connector. Each guide lists its connector's own settings.

| Name | What it does | Empty means |
|---|---|---|
| `ANTHROPIC_API_KEY` | Bills reviews to this API key. | The Claude Code login on this PC is used. |
| `REVIEW_MAX_BUDGET_USD` | Cap on one review, as an API-equivalent estimate in dollars. | 2.00 |
| `REVIEW_MAX_TURNS` | Cap on the number of turns in one review. | 40 |
| `REVIEW_MAX_TOOL_CALLS` | After this many tool calls the reviewer is told to write the review now. | The turn cap minus 6, and at least 5. |
| `REVIEW_CITATION_SECONDS` | The longest the online citation lookup of one task may run, in seconds. When the time is up the lookup is stopped and the references it did not get to are reported as "could not be checked". A value above 110 counts as 110, because Claude Code stops a command at two minutes. | 90 |
| `REVIEW_CITATION_PARALLEL` | How many references the lookup asks the public services about at the same time. One slow reference then holds one place, not the whole list. A value above 8 counts as 8: the services are public and shared. | 4 |
| `CITATION_CONTACT_EMAIL` | A contact address sent to Crossref and OpenAlex with each citation lookup (in the `User-Agent` and as `mailto`), which is what their "polite pools" ask of automated clients and can mean fewer refused requests. Use an address you are happy for those services to see. | No address is sent. |
| `REVIEW_MODEL` | Model alias passed to the Agent SDK for reviews and discussion replies. | The Claude Code default. |
| `DISCUSSION_MAX_BUDGET_USD` | Cap on one discussion reply, as an API-equivalent estimate in dollars. | 2.00 |
| `DISCUSSION_MAX_TURNS` | Cap on the number of turns in one discussion reply. After this number minus 3 tool calls the reply must be written. | 12 |
| `ACK_STYLE` | `model`: a small model writes the first reply, and is asked which task a note means when none of its words names one. `template`: fixed text only, and the task goes by keywords alone. Chat connectors only. | `model` |
| `ACK_MODEL` | The model that writes first replies. | `haiku` |
| `ACK_TIMEOUT_SECONDS` | The longest the model may take over a first reply. When it is slower, the fixed text is sent. On Discord and Slack each first reply prints a line with the time it took and the part spent in the model call. | 5 on Discord, Slack and Zalo, 12 on Teams |
| `TASK_CHOICE_TIMEOUT_SECONDS` | The longest the small model may take to say which task a note means when none of its words names one. The call runs while the paper is saved or fetched and is separate from the first reply, so `ACK_TIMEOUT_SECONDS` does not end it; the job is queued when the answer is in or this time has passed. When the choice is lost (too slow, the call failed, or the answer was not a task name) the task stays a review, the first reply is fixed text with one line on how to get another task, and the log says which of the three it was. In a live check on 2026-12-25 the choice still shared the first reply's 5 seconds and a request for a summary became a review; this setting has unit tests only. | 8 |
| `CONVERSATION_TIMEOUT_SECONDS` | The longest the model may take over a conversation reply (the answer to a message that starts no task). The bot shows as typing meanwhile. When it is slower, one fixed sentence is sent. Conversation replies were seen live on 2026-12-25; the cutoff itself was never reached there. | 12 |
| `CONTEXT_MAX_TOKENS` | A ceiling, in tokens counted as four characters each, on how much of a conversation a reply may be given. No reply gets this much: a small-model reply gets `CONTEXT_SMALL_TOKENS` and a discussion reply `DISCUSSION_CONTEXT_TOKENS`, so the setting only matters when it is set below those. On Teams and Zalo it is also how much of a conversation is kept in memory. Past a reply's budget the older part of a thread, direct message, Teams or Zalo conversation is given as a short summary, kept in memory only. In a Discord or Slack channel outside a thread a reply gets the last hour and at most 12 messages, and what is older is dropped, not summarized. The conversation as context was seen live on 2026-12-25; the summary and the cap have unit tests only. | 500000 |
| `CONTEXT_SMALL_TOKENS` | The newest part of the conversation that a reply of the small model is given (a conversation reply, a first reply). Never above `CONTEXT_MAX_TOKENS`. Seen live on 2026-12-25 with conversations far below it. | 8000 |
| `DISCUSSION_CONTEXT_TOKENS` | The share of the conversation that a discussion reply is given, the text of the bot's result files included. The reply also reads the paper, and both come out of `DISCUSSION_MAX_BUDGET_USD`: when the share was up to 100000 tokens, a reply in a long thread about a long paper reached that cap in a live check on 2026-12-25, which is why the share is its own setting with a smaller default. When the conversation is longer, the message to answer, the newest result (its file read) and the most recent messages are kept, older results are only named, and the summary of what was left out is placed first. Never above `CONTEXT_MAX_TOKENS` or 100000. A reply that still stops at its cap tells the requester that the question needed more reading than one reply allows and to ask about one section or one finding. Unit tests only. | 24000 |
| `GITHUB_TOKEN` | The token of the bot account, which GitHub repositories are read as. | The `gh` CLI login on this PC is used, which is the owner's own account. With neither, only public repositories work. |
| `WATCH_STATE_FILE` | The file the bot keeps its watched papers in. It holds where each paper was reviewed, its repository, commits, dates and the major-issue count, and no text of a paper or a review. Each connector adds its name to the file name (`watched-papers-slack.json`), so Discord and Slack never write the same file. | `paper-review-agent/watched-papers.json` in this PC's local application-data folder (`%LOCALAPPDATA%` on Windows, `~/.local/state` elsewhere), outside the repository. |
| `DISCORD_READ_UNADDRESSED` | `on`: when the bot writes a reply, what allowlisted members wrote in the place without mentioning it counts as conversation too. Nobody else's messages do, and nothing is stored. A reply that mentions the bot can also point at a paper posted without a mention. The bot then asks Discord for the Message Content intent, which must first be switched on for the application in the Developer Portal, or the connection is refused. Tell the members that the bot reads along. Seen live on 2026-12-25 with the intent switched on. | Off: only messages addressed to the bot. |
| `SLACK_READ_UNADDRESSED` | The same for Slack: the thread, or the recent messages of the channel, read through the history scopes the app already has. Unit tests only. | Off: only messages addressed to the bot. |
| `ZALO_BOT_TOKEN` | The token of the Zalo bot. Zalo connector only, like the three below; more in the [Zalo guide](guides/zalo.md#3-settings). | The Zalo bot does not start. |
| `ZALO_ALLOWED_USER_IDS` | Comma-separated Zalo IDs that may ask for tasks. | Nobody can. |
| `ZALO_OWNER_USER_IDS` | Comma-separated Zalo IDs of the owner. | Nobody has the owner's rights on Zalo. |
| `ZALO_BOT_NAME` | The bot's name as a mention in a Zalo group shows it. | The name is not taken out of a group message. |
| `DISCORD_WATCH_CHANNEL_IDS` | Comma-separated IDs of the Discord channels where watching is on: a paper reviewed there becomes a watched paper, and the bot posts offers of a re-review, reminders before a deadline and a digest on Monday there. A thread belongs to its channel. A DM is never watched. The bot prints the channels at start. | Watching is off everywhere on Discord. |
| `SLACK_WATCH_CHANNEL_IDS` | The same for Slack, with channel IDs (`C...`). A direct message is never watched. | Watching is off everywhere on Slack. |
