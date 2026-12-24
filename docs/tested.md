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
| **Tasks: summarize, writing check, reference check** | Live on Slack on 2026-12-24, by a test bot in a public channel: "summarize this" with a zip attached; then "check the references" and "check the writing" asked inside that thread with nothing attached. Each first reply named the task, and each result arrived as its own file. The reference check ran the citation script, matched the one cited work against arXiv, and reported that the paper lists it but never cites it. Unit tests cover which words select each task. | The three tasks on Discord, Teams and the command line (unit tests). A paper with a long reference list. |
| **Default skill set (rebuilt 2026-12-24)** | The pins match the bundled copies; the tool policy for skill scripts has unit tests. A review of the synthetic paper with the new set, through the command line: see the line below the table. | |
| **State reactions, progress updates, discussion, watched papers (Discord and Slack)** | Unit tests: the Slack front and the Discord handler driven with fake messages, the queue's states and the progress limits with an injected clock, the rules that pick a discussion or a control word, and the watching module through its `tick` with a temporary state file and GitHub replaced by a fake. | Live, on either platform. No discussion reply has been written by a real model. The new options of the two smoke scripts have not been run. |
| **Slack: a co-author asks in a thread** | Unit tests: any allowlisted requester gets the thread's most recent paper from an allowlisted member, and the bot's most recent complete review there. | Live. The live thread check above was the same person asking. |

The review with the rebuilt skill set was run through the command line on 2026-12-24, on the
synthetic paper: it loaded `peer-review` and `claim-audit`, ran `bib_lint.py` and
`verify_citations.py`, and finished in 11 turns with a claim table (claim, location, evidence,
verdict, fix).

The [Discord guide](guides/discord.md) explains how to repeat the live checks with a test
bot and `scripts/discord_smoke.py`; the [Slack guide](guides/slack.md) does the same with
`scripts/slack_smoke.py`.
