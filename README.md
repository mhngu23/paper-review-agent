# paper-review-agent

Reviews research paper drafts with Claude: .pdf, .docx, .tex, a .zip of LaTeX source, or a
GitHub repo link, public or private (Overleaf: download the source zip). It uses
a locked default set of Claude Code review skills. The same reviewer runs in four ways:

![Replay of a real Discord session](docs/demo.gif)

*A replay rendered from the messages and review text of a real Discord session, not a screen
recording. The paper is a synthetic test paper.*

| Mode | Command | Needs |
|---|---|---|
| **Local CLI** | `python backend/review.py paper.zip -o review.md` | Claude Code logged in on this PC |
| **Discord bot** | `python bot/discord_bot.py` | Free Discord bot token ([infra/discord.md](infra/discord.md)) |
| **Teams bot** | `python bot/teams_bot.py` | **A work/school Microsoft 365 tenant with custom app upload (org developer access)**; personal Teams can't host bots ([infra/teams.md](infra/teams.md)) |
| **Slack bot** | `python bot/slack_bot.py` | A Slack workspace where you can install an app; Socket Mode, so no public URL. Unit-tested only, not yet run in a workspace ([infra/slack.md](infra/slack.md)) |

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
copy .env.example .env                     # then fill in what your mode needs
```

## Auth and usage caps

The backend uses this PC's Claude Code login (a Claude subscription) unless
`ANTHROPIC_API_KEY` is set, in which case it bills the API key with no code change.

Each review is capped by `REVIEW_MAX_BUDGET_USD` and `REVIEW_MAX_TURNS`; set your own.
The dollar figure is the SDK's client-side estimate at API prices. On a subscription
nothing is billed, but reviews count against the plan's usage limits, and a review that
hits the cap is cut short (it says what it didn't cover).

In one test, a full review of a LaTeX folder needed about 52 turns and roughly 3 dollars
API-equivalent. The values in `.env.example` (2 dollars, 40 turns) stop a review of that
size early, so raise them if you want whole-paper reviews of LaTeX source.

Anthropic's Agent SDK docs say: "Unless previously approved, Anthropic does not allow
third party developers to offer claude.ai login or rate limits for their products,
including agents built on the Claude Agent SDK." If you run the bot on a subscription,
keep it to a small private group, or switch to an API key.

## GitHub links

Paste a link to a repository, or to a folder in it
(`https://github.com/user/repo/tree/main/paper`). The link is the paper; any other text in
the message is the note for the reviewer.

- **Bot account.** The bot reads GitHub as one account. By default that is the owner's own
  login: `GITHUB_TOKEN` if set, else the `gh` CLI login on the PC. Public repositories are
  downloaded without credentials.
- **Access request.** If the bot account can't see the repository, the bot answers with an
  access request that names the account to invite. After inviting it, the requester says
  "done" (or sends the link again) and the bot fetches the link as a normal review.
- **Invitations.** The bot accepts an invitation only for the repository a requester linked.
  It never touches any other invitation. Accepting needs a classic token with the `repo`
  scope.
- **Owner-only rule.** A private repository owned by the bot account is fetched only for the
  IDs in `DISCORD_OWNER_USER_IDS` / `TEAMS_OWNER_USER_IDS` / `SLACK_OWNER_USER_IDS`. Everyone else gets the access
  request, so requesters can't use the bot to read the owner's own repositories. With those
  settings empty, nobody can. The CLI always acts as the owner.
- **Limit of that rule.** It covers repositories the bot account owns. Private repositories
  the account can read through an organization are not covered: any allowlisted requester
  who knows the link can have one reviewed.
- **Use a dedicated bot account for a shared deployment.** A classic `repo` token can read
  and write every private repository its account can reach. A separate GitHub account that
  owns nothing and belongs to no organization can only reach the repositories requesters
  invite it to, which also closes the organization gap above. Put its token in `GITHUB_TOKEN`.

## What the bots say

The bots don't hold a conversation. A message gets one first reply (got your paper, an
access request, help, or a reason it can't be reviewed), then the review when it is ready.
First replies are written by a small model from the fixed text for that situation and what
the requester wrote; if the model call fails, times out, or drops a name, link or command,
the fixed text is sent instead. `ACK_STYLE=template` turns the model off. The refusal to
people who are not on the allowlist is always fixed text.

Teams has the same features as Discord, with one difference: a re-review on Teams compares
against the last review the bot holds in memory for that requester, and the new version has
to be in the message ([infra/teams.md](infra/teams.md)).

Slack behaves like Teams. It answers a direct message or an @mention in a thread on the
requester's message and uploads the review there as `review-<name>.md`
([infra/slack.md](infra/slack.md)).

## What has been tested

Run live on Discord:

- a question with no paper;
- a .zip of LaTeX source with a note;
- a re-review;
- a private repository link: the access request, then "done" and the retry;
- a public repository link.

Not run live:

- accepting a real invitation (covered by unit tests with GitHub replaced by a fake);
- the Teams front end. It is covered by unit tests only and has not been run against a tenant;
- the Slack front end. It is covered by unit tests only and has not been run in a workspace.

The test bot is a second Discord application that plays a requester, so these checks can be
repeated without typing them. `scripts/discord_smoke.py` logs in as the test bot
(`DISCORD_TEST_TOKEN`), posts one message that mentions the review bot, prints the replies
and exits. The review bot has to be running, with the test bot's user ID in
`DISCORD_TEST_BOT_IDS` and `DISCORD_ALLOWED_USER_IDS`; it ignores every other bot.

```powershell
python scripts/discord_smoke.py --list
python scripts/discord_smoke.py --channel ID --text "focus on the method" --file paper.zip
```

## Safety rules

- **Consent:** review a paper only with its author's consent. The bots say so, answer only
  allowlisted users, and work best in DMs or private channels.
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
| `backend/review.py`, `backend/policy.py` | Reviewer and tool policy |
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/slack_bot.py` | Shared queue and file checks, and the three adapters |
| `bot/chat_logic.py`, `bot/teams_logic.py`, `bot/slack_logic.py` | What the Teams and Slack bots do with a message: the shared decisions, and each platform's settings and wording |
| `skills/` | Default skill set (locked: list + pinned hashes, changes need code-owner approval) and optional local extras; skill files are synced, not committed ([details](skills/README.md)) |
| `bot/replies.py` | First replies: model-written, with fixed text as the fallback |
| `scripts/` | `sync_skills.py`; `discord_smoke.py` sends one message as the test bot |
| `infra/` | Discord, Teams and Slack setup checklists, Teams manifest template, Slack app manifest |

Tests: `python -m pytest backend/tests bot/tests`
