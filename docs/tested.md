# What has been tested

[← Back to the README](../README.md)

Every claim here is either something that was run live, with the date, or marked as unit tests only.

| Area | Verified | Not verified |
|---|---|---|
| **Discord** | Live on 2026-12-24, by a test bot posting in a server channel: a plain question; a zip of LaTeX source with a note; a re-review by replying to the review; a private repository link from a non-owner (the access request); "done" after it (the retry); a public repository link. | DMs with the current code. `.pdf` and `.docx` through Discord in that session (they have unit tests). |
| **Command line** | A full review of a LaTeX folder (the 52-turn run above). | |
| **GitHub** | Downloading a private repository for the owner through the GitHub CLI login, directly against GitHub. | Accepting a real collaborator invitation (unit tests with GitHub replaced by a fake). |
| **Slack** | Live on 2026-12-24, by a test bot posting in a public channel: a plain question; a zip attached to a channel mention, with a note; a re-review by sending the file with the word "re-review"; a re-review asked for inside the review's thread with nothing attached (after a restart, so the paper and the earlier review both came from the thread); a private repository link (the access request); "done" after it (the retry). | DMs and private channels. `.pdf` and `.docx` through Slack (they have unit tests). |
| **Microsoft Teams** | Unit tests. | Running against a tenant. |

The [Discord guide](guides/discord.md) explains how to repeat the live checks with a test
bot and `scripts/discord_smoke.py`; the [Slack guide](guides/slack.md) does the same with
`scripts/slack_smoke.py`.
