# paper-review-agent

Reviews research paper drafts with Claude: .pdf, .docx, .tex, a .zip of LaTeX source, or a
public GitHub repo link (Overleaf: download the source zip). It uses
a locked default set of Claude Code review skills. The same reviewer runs in three ways:

| Mode | Command | Needs |
|---|---|---|
| **Local CLI** | `python backend/review.py paper.zip -o review.md` | Claude Code logged in on this PC |
| **Discord bot** | `python bot/discord_bot.py` | Free Discord bot token ([infra/discord.md](infra/discord.md)) |
| **Teams bot** | `python bot/teams_bot.py` | **A work/school Microsoft 365 tenant with custom app upload (org developer access)**; personal Teams can't host bots ([infra/teams.md](infra/teams.md)) |

```
Discord ─┐
         ├─► bot/core.py (allowlist, one-at-a-time queue, deletes paper) ─► backend/review.py
Teams  ──┘                                                                       │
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

Anthropic's Agent SDK docs say: "Unless previously approved, Anthropic does not allow
third party developers to offer claude.ai login or rate limits for their products,
including agents built on the Claude Agent SDK." If you run the bot on a subscription,
keep it to a small private group, or switch to an API key.

## Safety rules

- **Consent:** review a paper only with its author's consent. Both bots say so, answer only
  allowlisted users, and work best in DMs or private channels.
- **No retention:** the bot deletes its copy of the paper when the review ends, including on
  errors, and wipes leftovers at startup. Review sessions run with `--no-session-persistence`,
  so no Claude transcript of the paper is saved. Copies uploaded to Discord or Teams stay until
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
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/teams_logic.py` | Shared bot logic, the two adapters, and what the Teams bot does with a message |
| `skills/` | Default skill set (locked: list + pinned hashes, changes need code-owner approval) and optional local extras; skill files are synced, not committed ([details](skills/README.md)) |
| `infra/` | Discord and Teams setup checklists, Teams manifest template |

Tests: `python -m pytest backend/tests bot/tests`
