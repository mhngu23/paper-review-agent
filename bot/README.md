# bot/

Chat front ends for the reviewer. All share `core.py`: the allowlist check, file
checks (.pdf/.docx/.tex/.zip, 20 MB max), a queue that runs one review at a time
(one pending review per user, five in total), and deletion of the paper once the
review is done or fails.

| File | Platform | Needs |
|---|---|---|
| `discord_bot.py` | Discord | A free Discord account and bot token. No privileged intents. |
| `teams_bot.py` | Microsoft Teams | A **work/school Microsoft 365 tenant that allows custom app upload** (developer/admin access). Personal Teams can't host bots. Runs in Playground mode until CLIENTID is set. |
| `slack_bot.py` | Slack | A workspace where you can install an app, and its two tokens ([infra/slack.md](../infra/slack.md)). Socket Mode: no public URL. **Unit-tested only, not yet run in a workspace.** |

To use them, DM the bot, or @mention it in a channel with the paper attached or a GitHub
link. Extra text ("focus on the method") is the note passed to the reviewer; a link that is
the paper is not part of the note. The bot replies at once, then posts the review when it's
ready: on Discord and Slack as a `review-<name>.md` file (on Slack in a thread on your message), on Teams as a message. It does not hold a
conversation.

- **Private repositories.** The bot reads GitHub as the bot account: `GITHUB_TOKEN` if set,
  else the `gh` CLI login, which is the owner's own account. If that account can't see the
  repository, the bot sends an access request naming the account to invite; say "done"
  afterwards and it retries the link. It accepts an invitation only for the linked
  repository, which needs a classic token with the `repo` scope. A private repository owned
  by the bot account is fetched only for `DISCORD_OWNER_USER_IDS` / `TEAMS_OWNER_USER_IDS` / `SLACK_OWNER_USER_IDS`;
  private repositories reached through an organization are not covered by that rule. See
  "GitHub links" in the main README, including why a dedicated bot account is safer.
- **Re-review.** A re-review starts with what changed since the last review. On Discord,
  reply to a paper or to a review with a mention, or say "re-review"; the bot finds the
  paper and its last review in the chat. On Teams and Slack, send the new version with the word
  "re-review"; the bot compares it with the last review it holds in memory for you.
- **First replies** (`replies.py`) are written by a small model, with fixed text as the
  fallback. `ACK_STYLE=template` turns the model off. The allowlist refusal is always fixed.
- **Test bot.** `discord_bot.py` ignores other bots except those in `DISCORD_TEST_BOT_IDS`.
  `scripts/discord_smoke.py` uses one (`DISCORD_TEST_TOKEN`) to send a single message and
  print the replies.

Teams and Slack share `chat_logic.py` (what a message means, the first replies, what is
remembered per requester); `teams_logic.py` and `slack_logic.py` add each platform's settings,
wording and mention format, and `slack_logic.py` also decides which Slack events are for the
bot. None of the three imports a chat SDK, and they are what the tests run.

The Teams front end is covered by unit tests of `teams_logic.py` only. It has not been run
against a tenant. The Slack front end is covered by unit tests of `slack_logic.py` only. It has
not been run in a Slack workspace.

Add a platform by writing a new adapter that downloads the attachment into
`core.new_inbox()` and calls `core.ReviewQueue.submit()`.
