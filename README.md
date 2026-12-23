<p align="center">
  <img alt="Research Partner Agent: review the paper where your co-authors already talk. An illustrated channel thread shows an author sending a draft, the review arriving with three issues, a co-author and an advisor responding, and the author asking for a re-review." src="docs/banner.png">
</p>

<p align="center">
  <a href="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="Built on the Claude Agent SDK" src="https://img.shields.io/badge/built%20on-Claude%20Agent%20SDK-d97757">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-green"></a>
</p>

## A research partner for the whole team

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

It is self-hosted: it runs on one PC in your group, with your own Claude login, and it deletes
its copy of the paper when it finishes.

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

<sub>Both are replays rendered from the messages and review text of real sessions, not screen
recordings, with a synthetic test paper and the bot under its current name. The banner at the
top is an illustration.</sub>

## What it can do

Each kind of help is a **task**. Say which one in your message ("summarize this", "check the
references"); with none named, it is a review. The rest are being built on the same connectors
and safety rules.

| Task | What you get | State |
|---|---|---|
| **Review** | Major and minor issues, writing, figures, references and questions, each with its location in the paper | ✅ Available |
| **Re-review** | Which earlier issues the new version fixed | ✅ Available |
| **Summarize** | A faithful one-page summary for a co-author, with numbers and locations and no evaluation | ✅ Available (unit tests; live run pending) |
| **Writing check** | AI-sounding prose, unclear claims, abstract and title, each with a concrete rewrite | ✅ Available (unit tests; live run pending) |
| **Reference check** | Whether each cited work exists and matches, with how it was checked | ✅ Available (unit tests; live run pending) |
| **Reference finder**, **correctness check**, **idea check**, **code check**, **rebuttal** | | 🔜 Planned |

It reads a `.pdf`, a `.docx`, a `.tex` file, a `.zip` of LaTeX source, or a GitHub link, public
or private. A note in the same message, such as *"focus on whether the experiments support the
claims"*, sets the scope.

## Setup

You need Python 3.12 or newer and [Claude Code](https://claude.com/claude-code) logged in on the PC.

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r bot/requirements.txt        # or backend/requirements.txt for the command line only
python scripts/sync_skills.py              # copies and verifies the review skills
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

[MIT](LICENSE). It covers this repository's own code and documentation, including the one skill
written for it (`skills/own/`). The other skills are other people's work, are not in this
repository, and keep their own licences ([details](skills/README.md)).
