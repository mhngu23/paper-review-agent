# How it works

[← Back to the README](../README.md)

```mermaid
flowchart LR
    D[Discord] --> Q
    S[Slack] --> Q
    T[Teams] --> Q
    C[Command line] --> R
    Q["Allowlist and queue<br>one task at a time"] --> R["Reviewer<br>Claude Agent SDK"]
    R --> W["Temporary workspace<br>paper + the task's skills"]
    W --> P{"Tool policy<br>checks every call"}
    P --> O[Result in Markdown]
    O --> X[Workspace deleted]
```

The reviewer is the Claude Agent SDK, which runs your local Claude Code, with a locked set of
skills. Each run gets a fresh temporary folder that is deleted afterwards.

## Tasks and their skills

A task is one kind of help with one paper. The requester's words select it
(`backend/tasks.py`); with none named it is a review. Each task loads only the skills it
needs, plus any local extras:

| Task | Selected by | Skills loaded | Output file |
|---|---|---|---|
| Review | the default; "re-review" always | peer-review, scientific-critical-thinking, claim-audit (own), unslop-academic-writing, kalaris-citation-verification, bibtex-hygiene | `review-<name>.md` |
| Summarize | "summarize", "tl;dr", "give me a summary" | paper-summary (this repo's own, in `skills/own/`) | `summary-<name>.md` |
| Writing check | "check the writing", "proofread", "does it sound AI-written" | unslop-academic-writing, abstract-and-title | `writing-<name>.md` |
| Reference check | "check the references", "verify the citations", "reference check" | kalaris-citation-verification, bibtex-hygiene | `references-<name>.md` |

Mentioning a word is not asking for the task: "focus on the summary of results" stays a
review. So does a message that also asks for a review, or that names two tasks. The first
reply names the task that is starting.

The default skills are pinned by hash and every task refuses to start if one of them has
changed, whether or not that task loads it ([details](../skills/README.md)).

**What a reference check sends out.** The citation script looks cited works up in Crossref,
DataCite, OpenAlex and arXiv, and a web search may be used for the same purpose. Those
requests carry the titles, authors and DOIs of the works the paper cites, and never the
paper's own text. The reviewer is told so in its instructions; the tool policy keeps web
fetching off and limits the shell to the bundled scripts. The script is never allowed to
rewrite the bibliography (`--annotate` is refused), and any file a script writes must be under
the workspace's `scratch/` folder.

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
  to a web address. Web search stays on for checking citations, and the citation script queries
  Crossref, DataCite, OpenAlex and arXiv, so search queries and the bibliographic details of
  cited works do leave the PC.
- **No invented content.** The review must point every claim at a location in the paper and
  must not invent citations, numbers or results.
- **Secrets** live in `.env`, never in the repo.

## Repository layout

| Path | What |
|---|---|
| `docs/guides/` | One guide per connector: [cli](guides/cli.md), [discord](guides/discord.md), [slack](guides/slack.md), [teams](guides/teams.md) |
| `backend/review.py`, `backend/policy.py` | Reviewer and tool policy |
| `backend/tasks.py` | The tasks: the words that select each, its instructions, output and skills |
| `backend/sources.py` | GitHub links and Word conversion |
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/slack_bot.py` | Shared queue and file checks, and the three adapters ([bot/README.md](../bot/README.md)) |
| `bot/chat_logic.py`, `bot/teams_logic.py`, `bot/slack_logic.py` | What the Teams and Slack bots do with a message: the shared decisions, and each platform's settings and wording |
| `bot/replies.py` | First replies: model-written, with fixed text as the fallback |
| `skills/` | Default skill set (locked: list and pinned hashes, changes need code-owner approval), this repo's own skills in `skills/own/` (committed), and optional local extras; third-party skill files are synced, not committed ([details](../skills/README.md)) |
| `scripts/` | `sync_skills.py`; `discord_smoke.py` and `slack_smoke.py` send one message as the test bot |
| `infra/` | Pointers to the guides, and the Teams manifest template ([infra/teams/manifest.json](../infra/teams/manifest.json)) |

Run the tests with `python -m pytest backend/tests bot/tests`.
