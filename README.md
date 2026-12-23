# paper-review-agent

Reviews research paper drafts with Claude: .pdf, .docx, .tex, a .zip of LaTeX source, or a
GitHub repo link, public or private (Overleaf: download the source zip). It uses
a locked default set of Claude Code review skills. The same reviewer runs in four ways.

![Replay of a real Discord session](docs/demo.gif)

*A replay rendered from the messages and review text of a real Discord session, not a screen
recording. The paper is a synthetic test paper.*

## Connectors

Each connector has its own guide: what you need, setup, settings, how to run it, how to use
it, what has been tested, and troubleshooting.

| Connector | Guide | Command | Needs | Tested |
|---|---|---|---|---|
| Command line | [docs/guides/cli.md](docs/guides/cli.md) | `python backend/review.py paper.zip -o review.md` | Claude Code logged in on this PC | One full review of a LaTeX folder |
| Discord | [docs/guides/discord.md](docs/guides/discord.md) | `python bot/discord_bot.py` | A free Discord bot token | Verified live in a server channel |
| Slack | [docs/guides/slack.md](docs/guides/slack.md) | `python bot/slack_bot.py` | A workspace where you can install an app. Socket Mode, so no public URL | Unit tests only |
| Microsoft Teams | [docs/guides/teams.md](docs/guides/teams.md) | `python bot/teams_bot.py` | **A work or school Microsoft 365 tenant with custom app upload.** Personal Teams can't host bots | Unit tests only |

```
Discord ─┐
         ├─► bot/core.py (allowlist, one-at-a-time queue, deletes paper) ─► backend/review.py
Teams  ──┤                                                                       │
Slack  ──┘                                                                       │
CLI ─────────────────────────────────────────────────────────────────────────────┤
                                     Claude Agent SDK (= local Claude Code) in a temp
                                     workspace: paper + .claude/skills/, deleted afterwards
```

## Setup

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r bot/requirements.txt        # or backend/requirements.txt for CLI only
python scripts/sync_skills.py              # copies + verifies default skills, adds skills/local.txt extras
copy .env.example .env                     # then fill in what your connector needs
```

Then follow the guide for your connector.

## Auth and usage caps

The backend uses this PC's Claude Code login (a Claude subscription) unless
`ANTHROPIC_API_KEY` is set, in which case it bills the API key with no code change.

Each review is capped by `REVIEW_MAX_BUDGET_USD` and `REVIEW_MAX_TURNS`; set your own.
The dollar figure is the SDK's client-side estimate at API prices, not a charge. On a
subscription nothing is billed, but reviews count against the plan's usage limits, and a
review that hits the cap is cut short (it says what it didn't cover).

In one test, a full review of a LaTeX folder through the command line finished in 52 turns
at about 3 dollars API-equivalent, with the caps set to 6 dollars and 60 turns. The values in
`.env.example` (2 dollars, 40 turns) stop a review of that size early, so raise them if you
want whole-paper reviews of LaTeX source.

Anthropic's Agent SDK docs say: "Unless previously approved, Anthropic does not allow
third party developers to offer claude.ai login or rate limits for their products,
including agents built on the Claude Agent SDK." If you run the bot on a subscription,
keep it to a small private group, or switch to an API key.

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
| `GITHUB_TOKEN` | The token of the bot account, which GitHub repositories are read as. | The `gh` CLI login on this PC is used, which is the owner's own account. With neither, only public repositories work. The command line reads this one from the shell, not from `.env` ([cli guide](docs/guides/cli.md)). |

## GitHub links

Paste a link to a repository, or to a folder in it
(`https://github.com/user/repo/tree/main/paper`). The link is the paper; any other text in
the message is the note for the reviewer.

> **Known limit: private repositories.** Any allowlisted requester can get a review of any
> private repository the bot account can read, by pasting its link. Only private repositories
> owned by the bot account itself are restricted to the owner. With the default setup the bot
> account is the owner's own GitHub login, so this includes the owner's organization
> repositories and the repositories the owner collaborates on.
>
> **For any shared deployment, use a dedicated bot account**: a separate GitHub account with
> its token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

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

## What the bots say

The bots don't hold a conversation. A message gets one first reply (got your paper, an
access request, help, or a reason it can't be reviewed), then the review when it is ready.
First replies are written by a small model from the fixed text for that situation and what
the requester wrote; if the model call fails, times out, or drops a name, link or command,
the fixed text is sent instead. `ACK_STYLE=template` turns the model off. The refusal to
people who are not on the allowlist is always fixed text.

Re-review differs by connector: Discord finds the earlier paper and review in the chat;
Slack and Teams compare a new version against the last review held in memory for that
requester; the command line has none. Each guide has the details.

## What has been tested

| Connector | Status |
|---|---|
| Discord | Verified live on 2026-12-24 by a test bot posting in a server channel: a plain question; a zip of LaTeX source with a note; a re-review by replying to the review; a private repository link from a non-owner (the access request); "done" after it (the retry); a public repository link. Not verified: DMs with the current code; .pdf and .docx through Discord in that session (they have unit tests). |
| Command line | A full review of a LaTeX folder (the 52-turn run above). |
| Slack | Unit tests only. Not run in a workspace. It is not known whether Slack includes attached files in a channel mention event; the [Slack guide](docs/guides/slack.md) says what to change if it does not. |
| Microsoft Teams | Unit tests only. Not run against a tenant. |
| GitHub | Downloading a private repository for the owner through the GitHub CLI login was verified directly against GitHub. Accepting a real collaborator invitation is not verified (unit tests with GitHub replaced by a fake). |

The [Discord guide](docs/guides/discord.md) explains how to repeat the live checks with a
test bot and `scripts/discord_smoke.py`.

## Safety rules

- **Consent:** review a paper only with its author's consent. The bots say so, answer only
  allowlisted users, and work best in DMs or private channels. On Teams an empty allowlist
  means anyone in the tenant, so set `TEAMS_ALLOWED_USER_IDS`.
- **No retention:** the bot deletes its copy of the paper when the review ends, including on
  errors, and wipes leftovers at startup. Review sessions run with `--no-session-persistence`,
  so no Claude transcript of the paper is saved. Copies uploaded to Discord, Teams or Slack stay until
  the sender deletes the message.
- **Untrusted input:** a paper may contain prompt injection. `backend/policy.py` is enforced
  through a hook on every tool call:
  - file access stays inside the temp workspace;
  - Bash can only run the bundled skill scripts, with no shell operators;
  - WebFetch is off, so the paper can't be sent to an arbitrary URL.
- **No invented content:** the review must point every claim at a location in the paper and
  must not invent citations, numbers or results.
- **Secrets** live in `.env` or Azure Key Vault, never in the repo.

## Layout

| Path | What |
|---|---|
| `docs/guides/` | One guide per connector: [cli](docs/guides/cli.md), [discord](docs/guides/discord.md), [slack](docs/guides/slack.md), [teams](docs/guides/teams.md) |
| `backend/review.py`, `backend/policy.py` | Reviewer and tool policy |
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/slack_bot.py` | Shared queue and file checks, and the three adapters ([bot/README.md](bot/README.md)) |
| `bot/chat_logic.py`, `bot/teams_logic.py`, `bot/slack_logic.py` | What the Teams and Slack bots do with a message: the shared decisions, and each platform's settings and wording |
| `skills/` | Default skill set (locked: list + pinned hashes, changes need code-owner approval) and optional local extras; skill files are synced, not committed ([details](skills/README.md)) |
| `bot/replies.py` | First replies: model-written, with fixed text as the fallback |
| `scripts/` | `sync_skills.py`; `discord_smoke.py` sends one message as the test bot |
| `infra/` | Pointers to the guides, and the Teams manifest template ([infra/teams/manifest.json](infra/teams/manifest.json)) |

Tests: `python -m pytest backend/tests bot/tests`
