<h1 align="center">Research Partner Agent</h1>

<p align="center">
  <b>A self-hosted research partner for your own papers.</b><br>
  Today it reviews a draft and tells you exactly where the problems are. Summaries, reference
  checks and writing help are next.<br>
  It works in Discord, Slack, Teams or the terminal.
</p>

<p align="center">
  <a href="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mhngu23/research-partner-agent/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="Built on the Claude Agent SDK" src="https://img.shields.io/badge/built%20on-Claude%20Agent%20SDK-d97757">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-green"></a>
</p>

<p align="center">
  <img alt="Replay of a real Discord session" src="docs/demo.gif" width="760">
</p>
<p align="center"><sub><b>Discord.</b> A question, a paper with a note, the review, and a re-review.</sub></p>

<p align="center">
  <img alt="Replay of a real Slack session" src="docs/demo-slack.gif" width="760">
</p>
<p align="center"><sub><b>Slack.</b> A paper with a note, the review, and a re-review asked for inside the same thread.</sub></p>

<p align="center"><sub>
  Both are replays rendered from the messages and review text of real sessions, not screen recordings.<br>
  The paper in them is a synthetic test paper, and the bot is shown under its current name.
</sub></p>

## What it does

- **Reads the paper you send**: a `.pdf`, a `.docx`, a `.tex` file, a `.zip` of LaTeX source, or a
  GitHub repository link, public or private.
- **Writes a structured review**: summary, major and minor issues, writing, figures, references
  and questions. Every point names where it is in the paper (section, table, or `file:line`).
- **Follows your note**: "focus on whether the experiments support the claims" sets the scope.
- **Re-reviews**: send the new version, or say "re-review" where you sent the paper, and it says
  which earlier issues are fixed.
- **Keeps nothing**: its copy of the paper is deleted when the review ends.

It runs on your own PC with your own Claude login. There is no hosted service.

## Tasks

The agent is built around **tasks**: one kind of help with one paper. Reviewing is the first,
and the others are planned on the same foundation (the same connectors, safety rules and
no-retention guarantee).

| Task | What you get | State |
|---|---|---|
| **Review** | A structured review: major and minor issues, writing, figures, references, questions, each with a location | ✅ Available |
| **Re-review** | Which earlier issues a new version fixed | ✅ Available |
| **Summarize** | A faithful summary of the paper, with locations | 🔜 Planned |
| **Writing check** | AI-sounding prose, unclear claims, abstract and title | 🔜 Planned (part of every review today) |
| **Reference check** | Whether each cited work exists and matches | 🔜 Planned (part of every review today) |
| **Reference finder** | Related work the paper is missing | 🔜 Planned |
| **Correctness check** | Maths, statistics, and claims against the evidence | 🔜 Planned |
| **Idea check** | How the idea stands against prior work | 🔜 Planned |
| **Code check** | Whether a repository's code matches the paper | 🔜 Planned |
| **Rebuttal** | A draft response to reviewers | 🔜 Planned |

## Connectors

| | Connector | Guide | Start it with | Status |
|---|---|---|---|---|
| 💬 | **Discord** | [Discord guide](docs/guides/discord.md) | `python bot/discord_bot.py` | ✅ Verified live |
| ⌨️ | **Command line** | [CLI guide](docs/guides/cli.md) | `python backend/review.py paper.zip -o review.md` | ✅ Verified with a full paper |
| 💼 | **Slack** | [Slack guide](docs/guides/slack.md) | `python bot/slack_bot.py` | ✅ Verified live |
| 🏢 | **Microsoft Teams** | [Teams guide](docs/guides/teams.md) | `python bot/teams_bot.py` | 🧪 Unit tests only |

Each guide stands alone: what you need, setup, settings, how to run it, how to use it, limits,
and troubleshooting. Details of what was tested are [further down](#what-has-been-tested).

## Setup

You need Python 3.12 or newer and [Claude Code](https://claude.com/claude-code) logged in on the PC.

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r bot/requirements.txt        # or backend/requirements.txt for the command line only
python scripts/sync_skills.py              # copies and verifies the review skills
copy .env.example .env                     # then replace each "..." your connector needs
```

Then follow the guide for your connector.

## Using it in a chat

| You want to | Do this |
|---|---|
| Get a review | Mention the bot (or DM it) with the paper attached, or paste a GitHub link |
| Steer the review | Write a note in the same message: *"focus on the method section"* |
| Review a new version | Send the new file with the word *"re-review"* |
| Review the same paper again | Discord: reply to the review and say *"re-review"*. Slack: say *"re-review"* in the review's thread |
| Use a private repository | Paste the link; the bot tells you which account to invite, then say *"done"* |
| Use Overleaf | Download the source zip from Overleaf and send that; the bot can't open Overleaf links |

The bot does not hold a conversation. A message gets one first reply, written by a small model
so it reads naturally, and then the review when it is ready. Re-review works a little
differently on each connector; the guides have the details.

## How it works

```mermaid
flowchart LR
    D[Discord] --> Q
    S[Slack] --> Q
    T[Teams] --> Q
    C[Command line] --> R
    Q["Allowlist and queue<br>one review at a time"] --> R["Reviewer<br>Claude Agent SDK"]
    R --> W["Temporary workspace<br>paper + review skills"]
    W --> P{"Tool policy<br>checks every call"}
    P --> O[Review in Markdown]
    O --> X[Workspace deleted]
```

The reviewer is the Claude Agent SDK, which runs your local Claude Code, with a locked set of
review skills. Each review gets a fresh temporary folder that is deleted afterwards.

## Safety rules

- **Consent.** Review a paper only with its author's consent. The bots say so and answer only
  allowlisted people. On Teams an empty allowlist means anyone in the tenant, so set
  `TEAMS_ALLOWED_USER_IDS`.
- **No retention.** The bot deletes its copy of the paper when the review ends, including on
  errors, and wipes leftovers at startup. No Claude transcript of the paper is saved. The copy
  you uploaded to Discord, Slack or Teams stays until you delete your message.
- **Untrusted input.** A paper may contain text that tries to steer the reviewer. A policy is
  enforced on every tool call: file access stays inside the temporary workspace, the shell can
  only run the bundled skill scripts, and web fetching is off, so the paper can't be sent
  to a web address. Web search stays on for checking citations, so its search queries do leave
  the PC.
- **No invented content.** The review must point every claim at a location in the paper and
  must not invent citations, numbers or results.
- **Secrets** live in `.env`, never in the repo.

## GitHub links

Paste a link to a repository, or to one folder in it
(`https://github.com/user/repo/tree/main/paper`). The link is the paper; any other text in the
message is the note for the reviewer.

> [!WARNING]
> **Private repositories.** Any allowlisted requester can get a review of any private
> repository the bot account can read, by pasting its link. Only private repositories owned by
> the bot account itself are restricted to the owner. By default the bot account is the owner's
> own GitHub login, so that includes the owner's organization repositories and the ones they
> collaborate on.
>
> **For any shared deployment, use a dedicated bot account**: a separate GitHub account with
> its token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

<details>
<summary><b>How private repositories work</b></summary>

- **Bot account.** The bot reads GitHub as one account: `GITHUB_TOKEN` if set, else the `gh`
  CLI login on the PC. Public repositories are downloaded without credentials.
- **Access request.** If the bot account can't see the repository, the bot answers with an
  access request that names the account to invite. After inviting it, the requester says
  "done" (or sends the link again) and the bot fetches the link as a normal review.
- **Invitations.** The bot accepts an invitation only for the repository a requester linked.
  It never touches any other invitation. Accepting needs a token that is allowed to do so; a
  classic token with the `repo` scope is. Accepting a real invitation has not been tried.
- **Owner-only rule.** A private repository owned by the bot account is fetched only for the
  IDs in `DISCORD_OWNER_USER_IDS` / `TEAMS_OWNER_USER_IDS` / `SLACK_OWNER_USER_IDS`. Everyone
  else gets the access request. With those settings empty, nobody can. The command line
  always acts as the owner.
- **What a classic token can reach.** GitHub documents the classic `repo` scope as full
  access to the public and private repositories the account can access. That is why the
  token should belong to an account that can reach as little as possible.

</details>

## Login and usage caps

The reviewer uses this PC's Claude Code login (a Claude subscription) unless
`ANTHROPIC_API_KEY` is set, in which case reviews are billed to that key with no code change.

Each review is capped by `REVIEW_MAX_BUDGET_USD` and `REVIEW_MAX_TURNS`. The dollar figure is
the SDK's estimate at API prices, not a charge: on a subscription nothing is billed, but
reviews count against the plan's usage limits. A review that hits a cap is cut short and says
what it didn't cover.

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
| `REVIEW_MODEL` | Model alias passed to the Agent SDK for reviews. | The Claude Code default. |
| `ACK_STYLE` | `model`: a small model writes the first reply. `template`: fixed text only. Chat connectors only. | `model` |
| `ACK_MODEL` | The model that writes first replies. | `haiku` |
| `GITHUB_TOKEN` | The token of the bot account, which GitHub repositories are read as. | The `gh` CLI login on this PC is used, which is the owner's own account. With neither, only public repositories work. |

## What has been tested

| Area | Verified | Not verified |
|---|---|---|
| **Discord** | Live on 2026-12-24, by a test bot posting in a server channel: a plain question; a zip of LaTeX source with a note; a re-review by replying to the review; a private repository link from a non-owner (the access request); "done" after it (the retry); a public repository link. | DMs with the current code. `.pdf` and `.docx` through Discord in that session (they have unit tests). |
| **Command line** | A full review of a LaTeX folder (the 52-turn run above). | |
| **GitHub** | Downloading a private repository for the owner through the GitHub CLI login, directly against GitHub. | Accepting a real collaborator invitation (unit tests with GitHub replaced by a fake). |
| **Slack** | Live on 2026-12-24, by a test bot posting in a public channel: a plain question; a zip attached to a channel mention, with a note; a re-review by sending the file with the word "re-review"; a re-review asked for inside the review's thread with nothing attached (after a restart, so the paper and the earlier review both came from the thread); a private repository link (the access request); "done" after it (the retry). | DMs and private channels. `.pdf` and `.docx` through Slack (they have unit tests). |
| **Microsoft Teams** | Unit tests. | Running against a tenant. |

The [Discord guide](docs/guides/discord.md) explains how to repeat the live checks with a test
bot and `scripts/discord_smoke.py`; the [Slack guide](docs/guides/slack.md) does the same with
`scripts/slack_smoke.py`.

<details>
<summary><b>Repository layout</b></summary>

| Path | What |
|---|---|
| `docs/guides/` | One guide per connector: [cli](docs/guides/cli.md), [discord](docs/guides/discord.md), [slack](docs/guides/slack.md), [teams](docs/guides/teams.md) |
| `backend/review.py`, `backend/policy.py` | Reviewer and tool policy |
| `backend/sources.py` | GitHub links and Word conversion |
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/slack_bot.py` | Shared queue and file checks, and the three adapters ([bot/README.md](bot/README.md)) |
| `bot/chat_logic.py`, `bot/teams_logic.py`, `bot/slack_logic.py` | What the Teams and Slack bots do with a message: the shared decisions, and each platform's settings and wording |
| `bot/replies.py` | First replies: model-written, with fixed text as the fallback |
| `skills/` | Default skill set (locked: list and pinned hashes, changes need code-owner approval) and optional local extras; skill files are synced, not committed ([details](skills/README.md)) |
| `scripts/` | `sync_skills.py`; `discord_smoke.py` and `slack_smoke.py` send one message as the test bot |
| `infra/` | Pointers to the guides, and the Teams manifest template ([infra/teams/manifest.json](infra/teams/manifest.json)) |

</details>

Run the tests with `python -m pytest backend/tests bot/tests`.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests and the rules for handling papers, and
[SECURITY.md](SECURITY.md) for how to report a security problem privately.

## Licence

[MIT](LICENSE). The licence covers this repository's own code and documentation. The review
skills are other people's work, are not in this repository, and keep their own licences
([details](skills/README.md)).
