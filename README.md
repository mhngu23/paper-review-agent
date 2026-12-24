<p align="center">
  <img alt="Research Partner Agent: review the paper where your co-authors already talk. An illustrated channel thread shows an author sending a draft, the review arriving with three issues, a co-author and an advisor responding, and the author asking for a re-review." src="docs/banner.png">
</p>

<p align="center">
  <a href="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="Built on the Claude Agent SDK" src="https://img.shields.io/badge/built%20on-Claude%20Agent%20SDK-d97757">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-green"></a>
</p>

## A research partner for your group, or just for you

An AI skill on one person's laptop helps one person. The review stays in their terminal, and
co-authors hear about it second-hand.

Research Partner lives in the channel your group already uses. Someone sends the draft, the
review arrives in the thread, and everyone on the paper can read it, split up the fixes, and
ask for another pass when the new version is ready.

| | A skill run locally | Research Partner in a channel |
|---|---|---|
| Who sees the review | The person who ran it | Everyone in the thread |
| Where the discussion happens | Somewhere else, later | Under the review itself |
| Who can ask for it | Whoever has the setup | Anyone the owner allows, with no install |
| Follow-up | Start again from scratch | Say "re-review" in the same thread |

**Working alone?** Research can be solitary: a thesis chapter at midnight, an independent
project with no lab down the corridor, weeks between meetings with an advisor. Message the bot
directly and you have someone to hand the draft to at any hour. It reads all of it, tells you
where the problems are and why, and reads it again when you have fixed them. It does not
replace colleagues or an advisor's judgement, but it means you never have to wait to find out
what a careful reader would say.

It is self-hosted: it runs on one PC, yours or your group's, with your own Claude login, and
it deletes its copy of the paper when it finishes.

## See it

<table>
  <tr>
    <td width="50%"><img alt="Replay of a real Discord session" src="docs/demo.gif"></td>
    <td width="50%"><img alt="Replay of a real Slack session" src="docs/demo-slack.gif"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Discord.</b> A question, a paper with a note, the review, a re-review.</sub></td>
    <td align="center"><sub><b>Slack.</b> A paper, the review, and a re-review in the same thread.</sub></td>
  </tr>
</table>

<p align="center">
  <img alt="Replay of a real Slack session: a summary, a reference check and a writing check asked for in one thread" src="docs/demo-tasks.gif" width="760">
</p>
<p align="center"><sub><b>Other tasks, in one Slack thread.</b> A summary for a co-author, then a reference check, then a writing check.</sub></p>

<p align="center">
  <img alt="Replay of a real Discord session: a reaction on the request, progress updates in a thread, the result, a question about a finding and its answer, a deadline, and a discussion reply while a re-review runs" src="docs/demo-human.gif" width="760">
</p>
<p align="center"><sub><b>Around a task, on Discord.</b> A reaction when the request is seen, progress updates in a thread, a discussion about a finding, and a deadline for a watched paper.</sub></p>

<sub>All four are replays rendered from the messages and output text of real sessions, not
screen recordings, with a synthetic test paper and the bot under its current name. The banner
at the top is an illustration.</sub>

## What it can do

Each kind of help is a **task**. Say which one in your message ("summarize this", "check the
references"); with none named, it is a review. More are planned on the same connectors and
safety rules.

| Task | What you get | State |
|---|---|---|
| **Review** | Major and minor issues, writing, figures, references and questions, each with its location in the paper | ✅ Available |
| **Re-review** | Which earlier issues the new version fixed | ✅ Available |
| **Summarize** | A faithful one-page summary for a co-author, with numbers and locations and no evaluation | ✅ Available |
| **Writing check** | AI-sounding prose, unclear claims, abstract and title, each with a concrete rewrite | ✅ Available |
| **Reference check** | Whether each cited work exists and matches, with how it was checked | ✅ Available |
| **State reactions** | One reaction of the bot on your request: 👀 when it has seen it, ⏳ while it waits behind another task, then ✅ when the result is posted or ⚠️ when the task failed | ✅ Available |
| **Progress updates** | Short messages in the thread of your request while a task runs, each naming the stage it has reached ("Now checking references.", "Now writing the review."). On Discord the bot opens a thread on your request for them and for the result | ✅ Available |
| **Discussion** | Ask the bot what a finding meant, or disagree with one, in the thread of a result. It reads the paper again and answers; this is not a task and does not wait behind one | ✅ Available |
| **Watched papers** | In a channel where the owner turned it on, a reviewed paper is watched: an offer of a re-review when its repository has new commits, a reminder 7 and 2 days before a deadline you give it, and a digest on Monday. Nothing runs until someone asks | ✅ Available · reminders and digest 🧪 |
| **Reference finder**, **correctness check**, **idea check**, **code check**, **rebuttal** | | 🔜 Planned |
| **Agents that discuss a paper among themselves**, with a person verifying the outcome | | 🔜 Planned |
| **Other agent engines**: run the same tasks on OpenAI Codex or Cursor instead of Claude | | 🔜 Planned |

The last four rows are what the bot does around a task, on Discord and Slack only. They were
run live on 2026-12-24 ([what was run](docs/tested.md)); reminders and the Monday digest
depend on the calendar and have unit tests only, and on Slack the state reactions need the
`reactions:write` scope from the current manifest. All four work with the bot reading only
the messages addressed to it
([decision record](docs/adr/0001-bot-reads-only-messages-addressed-to-it.md)).

It reads a `.pdf`, a `.docx`, a `.tex` file, a `.zip` of LaTeX source, or a GitHub link, public
or private. A note in the same message, such as *"focus on whether the experiments support the
claims"*, sets the scope.

## Setup

You need Python 3.12 or newer and [Claude Code](https://claude.com/claude-code) logged in on the PC.

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r bot/requirements.txt        # or backend/requirements.txt for the command line only
python scripts/sync_skills.py              # checks the bundled skills against their pinned versions
copy .env.example .env                     # then replace each "..." your connector needs
```

Then pick where your team talks and follow its guide:

| | Connector | Guide | Status |
|---|---|---|---|
| 💬 | **Discord** | [Set up and use](docs/guides/discord.md) | ✅ Verified live |
| 💼 | **Slack** | [Set up and use](docs/guides/slack.md) | ✅ Verified live |
| 🏢 | **Microsoft Teams** | [Set up and use](docs/guides/teams.md) | 🧪 Unit tests only |
| ⌨️ | **Command line** | [Set up and use](docs/guides/cli.md) | ✅ Verified with a full paper |

## Built for unpublished work

- **Consent first.** It answers only people the owner allows, and asks that papers be sent
  only with their author's consent.
- **Nothing kept.** Its copy of the paper is deleted when the task ends, including on errors.
- **The paper can't steer it.** Every action the reviewer takes is checked against a policy:
  files stay in a temporary folder, and the paper can't be sent to a web address.
- **No invented content.** Every point must name where it is in the paper.

[How it works and the full safety rules](docs/how-it-works.md)

## More

| | |
|---|---|
| [GitHub links and private repositories](docs/github-links.md) | How the bot reads a private repository, and the limit to know before sharing it |
| [Login, usage caps and settings](docs/settings.md) | Subscription or API key, the per-review caps, and the shared settings |
| [What has been tested](docs/tested.md) | What was run live, on which date, and what has unit tests only |
| [How it works](docs/how-it-works.md) | The flow of a review, the safety rules, and the repository layout |
| [Contributing](CONTRIBUTING.md) and [security](SECURITY.md) | Setup, tests, and how to report a problem privately |

## Licence

[MIT](LICENSE). It covers this repository's own code and documentation, including the skills
written for it (`skills/own/`). The bundled skills in `skills/default/` are other people's
work under their own MIT licences ([notices](skills/THIRD_PARTY_NOTICES.md)).

## Acknowledgements

The reviewing, writing and citation skills come from
[Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) by Kalaris Labs,
two of them adapted there from
[Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills) by K-Dense.
Both are MIT-licensed and worth a look in their own right. The agent runs on the
[Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python), with
[discord.py](https://github.com/Rapptz/discord.py),
[Bolt for Python](https://github.com/slackapi/bolt-python), the
[Microsoft 365 Agents SDK](https://github.com/microsoft/Agents-for-python) and
[python-docx](https://github.com/python-openxml/python-docx).
