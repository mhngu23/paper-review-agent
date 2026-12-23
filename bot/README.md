# bot/

Chat front ends for the reviewer. Both share `core.py`: the allowlist check, file
checks (.pdf/.tex/.zip, 20 MB max), a queue that runs one review at a time
(one pending review per user, five in total), and deletion of the paper once the
review is done or fails.

| File | Platform | Needs |
|---|---|---|
| `discord_bot.py` | Discord | A free Discord account and bot token. No privileged intents. |
| `teams_bot.py` | Microsoft Teams | A **work/school Microsoft 365 tenant that allows custom app upload** (developer/admin access). Personal Teams can't host bots. Runs in Playground mode until CLIENTID is set. |

To use them, DM the bot, or @mention it in a channel with the paper attached or a public
GitHub link. On Discord you can also reply to a paper (or to a review) with a mention to
review it again, or say "re-review": a re-review starts with what changed since the last
review. Extra text ("focus on the method") is passed to the reviewer. It replies
at once, then posts the review when it's ready: on Discord as a `review-<name>.md` file,
on Teams as a message.

Add a platform by writing a new adapter that downloads the attachment into
`core.new_inbox()` and calls `core.ReviewQueue.submit()`.
