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
| **State reactions, progress updates, discussion, watched papers (Discord and Slack)** | Live on 2026-12-24, by a test bot. **Discord:** 👀 on the request, replaced by ✅ when the result was posted; a thread on the request named after the paper; two progress updates ("Now checking references.", "Now writing the review."); the result with the watched line; a question about a finding answered from the paper in 12 to 20 seconds; "deadline 15 Jan" read back as Friday 15 January 2027; "re-review" in the thread, with a discussion reply written while it ran; the introduction in the channel; an offer posted in the thread after a real GitHub lookup, with the watch entry edited by hand to point at this repository and an older commit. First reply: 4.5 and 4.7 s from message to reply, 3.1 and 2.4 s of it in the model call. **Slack:** first reply in 3.7 s (2.4 s in the model call), two progress updates in the thread, the result with the watched line, and a discussion reply. State reactions, after the owner reinstalled the app with `reactions:write`: a summary request got 👀 and ended with ✅. Everything also has unit tests. | The ⏳ and ⚠️ reactions on either platform, "stop watching", reminders and the digest (unit tests only). On Discord, a question written as a reply in the channel to the message with the paper (unit tests only). On Slack and Teams, the re-review words other than "re-review" itself, such as "check it again" and "try again" (unit tests only). An offer for a paper that was itself reviewed from a repository link. |
| **Slack: a co-author asks in a thread** | Unit tests: any allowlisted requester gets the thread's most recent paper from an allowlisted member, and the bot's most recent complete review there. | Live. The live thread check above was the same person asking. |

The review with the rebuilt skill set was run through the command line on 2026-12-24, on the
synthetic paper: it loaded `peer-review` and `claim-audit`, ran `bib_lint.py` and
`verify_citations.py`, and finished in 11 turns with a claim table (claim, location, evidence,
verdict, fix).

The [Discord guide](guides/discord.md) explains how to repeat the live checks with a test
bot and `scripts/discord_smoke.py`; the [Slack guide](guides/slack.md) does the same with
`scripts/slack_smoke.py`.
