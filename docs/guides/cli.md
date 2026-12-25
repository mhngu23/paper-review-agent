# Command line guide

How to review one paper from the command line, with no chat platform. This is the same
reviewer the bots use, run directly by the owner.

Other connectors: [Discord](discord.md), [Slack](slack.md), [Teams](teams.md), [Zalo](zalo.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

## Quick start

For an owner who wants a first review in a few minutes and will read the details later. Each
step links to the section that has them.

1. **Install on the PC.** You need Python 3.12 or newer and Claude Code logged in. In the repo
   folder ([Set up](#2-set-up)):

   ```powershell
   python -m venv .venv; .venv\Scripts\Activate.ps1
   pip install -r backend/requirements.txt
   python scripts/sync_skills.py
   copy .env.example .env
   ```
2. **Create the app.** Nothing to do. The command line needs no chat app, no token and no
   public URL.
3. **Set the caps and who is allowed.** In `.env`, `REVIEW_MAX_BUDGET_USD` and
   `REVIEW_MAX_TURNS` cap one task. The example values (2 dollars, 40 turns) stop a review of
   a whole LaTeX folder early, so raise them for one. There is no allowlist: whoever runs it
   is the requester and the owner ([Settings](#3-settings)).
4. **Start it.** Nothing stays running. Each run handles one paper and then ends
   ([Run it](#4-run-it)).
5. **Send the first paper.** Run `python backend/review.py paper.pdf -o review.md`, with a
   `.pdf`, `.docx`, `.tex` or `.zip` file or a GitHub link in place of `paper.pdf`
   ([Send a paper](#send-a-paper)).
6. **What you should see.** Nothing while it runs, unless you add `-v`, which logs each tool
   call. There is no first reply and there are no progress updates. At the end it prints one
   line that starts with `[success]`, and the review is in `review.md`. Exit code 1 means the
   review is incomplete ([Run it](#4-run-it)).
7. **Next, try.** `python backend/review.py paper.pdf --task summarize -o summary.md`
   ([Pick a task](#pick-a-task)). Discussion and [re-review](#re-review) are not on the
   command line: they need a chat connector.

If a step does not go as described, see [Troubleshooting](#7-troubleshooting).

## 1. What you need

| Item | Detail |
|---|---|
| Python and this repository | On the PC that runs the review. |
| Claude Code logged in on that PC | The reviewer uses that login (a Claude subscription). Or set `ANTHROPIC_API_KEY` to bill an API key instead. |
| The default skills | Bundled in this repository (`skills/default/`). The sync script checks them against their pinned versions. `~/.claude/skills` is read only for the extras you list in `skills/local.txt`. |
| Optional: the GitHub CLI, logged in | Only for private repository links. |

No chat account, token or server is needed. Setup takes a few minutes once Claude Code is
logged in.

## 2. Set up

1. Create a virtual environment and activate it:
   `python -m venv .venv; .venv\Scripts\Activate.ps1`
2. Install the backend: `pip install -r backend/requirements.txt`
   (`bot/requirements.txt` also works, and adds the chat libraries).
3. Check the skills: `python scripts/sync_skills.py`. The default skills are bundled in the
   repo; this checks each against its pinned version, and adds any extras listed in `skills/local.txt`
   ([skills/README.md](../../skills/README.md)).
4. Copy the settings file: `copy .env.example .env`. Set the two caps in it (section 3).

## 3. Settings

The command line reads these from `.env`. None of the `DISCORD_`, `SLACK_`, `TEAMS_` or `ACK_`
settings apply.

| Name | What it does | Empty means |
|---|---|---|
| `REVIEW_MAX_BUDGET_USD` | Cap on one review, as an API-equivalent estimate in dollars. | 2.00 |
| `REVIEW_MAX_TURNS` | Cap on the number of turns in one review. | 40 |
| `REVIEW_MAX_TOOL_CALLS` | After this many tool calls the reviewer is told to write the review now. | The turn cap minus 6, and at least 5. |
| `REVIEW_MODEL` | Model alias passed to the Agent SDK. | The Claude Code default. |
| `ANTHROPIC_API_KEY` | Bills reviews to this API key. | The Claude Code login on the PC is used. |
| `GITHUB_TOKEN` | The account private repositories are read as. | The `gh` CLI login is used. With neither, only public repositories work. |

The dollar figure is the SDK's estimate at API prices. On a subscription nothing is billed;
the review counts against the plan's usage limits.

## 4. Run it

```powershell
python backend/review.py paper.zip -o review.md
```

| Argument | Meaning |
|---|---|
| `paper` | A `.pdf`, `.docx`, `.tex` or `.zip` file, or a GitHub repository URL. |
| `--task NAME` | What to do with the paper: `review` (the default), `summarize`, `writing` or `references`. |
| `-o FILE`, `--output FILE` | Write the result to this file. Without it, the result is printed. |
| `-v`, `--verbose` | Log each tool call to the error stream while the review runs. |

When it ends, it prints one line to the error stream, for example
`[success] turns=N usage=~$X.XX API-equivalent (not billed on subscription)`.

| Exit code | Meaning |
|---|---|
| 0 | The review finished. |
| 1 | The review is incomplete: it stopped at a cap or failed. The output still holds the explanation and whatever was written. |
| 2 | The argument was not usable: the file is missing or of another type, or the repository could not be fetched. |

## 5. Use it

On the command line you are the requester and the owner.

### Send a paper

| Kind | Command |
|---|---|
| PDF | `python backend/review.py paper.pdf -o review.md` |
| Word | `python backend/review.py paper.docx -o review.md` (Word comments and tracked changes are not read) |
| One LaTeX file | `python backend/review.py paper.tex -o review.md` |
| LaTeX project | Zip the source folder, then `python backend/review.py paper.zip -o review.md` |
| GitHub repository | `python backend/review.py https://github.com/user/repo/tree/main/paper -o review.md` |
| Overleaf | Not by link. In Overleaf, use **Menu → Download → Source** and pass that `.zip`. |

A folder can't be passed directly: zip it first.

### Pick a task

A task is one kind of help with one paper. Name it with `--task`; without it, the task is a review.

| Task | Command | You get |
|---|---|---|
| Review | `python backend/review.py paper.zip -o review.md` | Major and minor issues, writing, figures, references and questions |
| Summarize | `python backend/review.py paper.zip --task summarize -o summary.md` | About one page for a co-author who has not read the paper: problem, approach, results with their numbers and locations, what the evidence does and does not support, what is left open. No evaluation. |
| Writing check | `python backend/review.py paper.zip --task writing -o writing.md` | Passages quoted with their location and a concrete rewrite, plus the abstract and title. No judgement of the science. |
| Reference check | `python backend/review.py paper.zip --task references -o references.md` | A table of the cited works with a status and how each was checked, duplicates and malformed entries, and what could not be checked. |

A reference check sends the titles, authors and DOIs of the works the paper cites to Crossref,
DataCite, OpenAlex and arXiv, and never the paper's own text.

Through the command line the three tasks other than a review have unit tests only. They were
run live on Slack on 2026-12-24 ([what has been tested](../tested.md)).

### Add a note

Not available. The command takes no note, so every task covers the whole paper. Use a chat
connector to set a focus.

### GitHub links

A public repository is downloaded without credentials.

A private repository is read as the bot account: `GITHUB_TOKEN` if set, else
the `gh` CLI login. The command line always acts as the owner, so private repositories owned
by that account are fetched too.

There is no access request conversation. If the account can't see the repository, the command
prints the same text a chat requester would get (invite the named account, or check the link)
and exits with code 2. Invite the account, then run the command again; a pending invitation
for that repository is accepted on the way.

### Re-review

Not available. The command has no way to pass an earlier review. Re-review exists on the chat
connectors only.

### What it will not do

- Take a note or do a re-review.
- Review a folder that is not zipped, or more than one paper per run.
- Open Overleaf links.
- Keep the paper. The copy it works on, and a downloaded repository, are deleted when the
  command ends. Your own file is left untouched.
- Save a Claude transcript of the review session.

## 6. Limits and what has been tested

Limits:

- There is no file size limit on a local file. A zip can hold at most 2000 entries and 100 MB
  uncompressed, and may not have a password. The same limits hold for what is inside a `.docx`.
- Repositories: the downloaded archive can be at most 50 MB, and 100 MB unpacked. Link to the
  paper folder if the repository is larger.
- Each review stops at `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS`.

Tested:

- A full review of a LaTeX folder through the command line finished in 52 turns at about
  3 dollars API-equivalent, with the caps set to 6 dollars and 60 turns. The values in
  `.env.example` (2 dollars, 40 turns) would stop a review of that size early.
- Downloading a private repository for the owner through the GitHub CLI login was verified
  directly against GitHub.

Not verified: accepting a real collaborator invitation (unit tests only, with GitHub replaced
by a fake).

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| `paper must be an existing .docx, .pdf, .tex, .zip file or a GitHub URL` | The path does not exist or has another extension. | Check the path. Zip a LaTeX folder. |
| "The review did not finish: it reached the limit set for one review.", exit code 1 | The review stopped at a cap. Text written so far follows the message; the line "why it failed" on stderr names the cap. | Raise `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and run again. |
| "The review did not finish because the model I work with stopped answering.", exit code 1 | A model call failed: a rate limit, the account's usage limit, an expired sign-in or an outage. "why it failed" on stderr has the API's error text. | Check the Claude login (or `ANTHROPIC_API_KEY`) and the account's usage, then run again. |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | Renew `GITHUB_TOKEN` or run `gh auth login`. |
| "I can't see `owner/repo`." | The account can't see the repository, or the link has a typo. | Check the link, or invite the account named in the message, then run again. |
| "Private repos aren't set up on this bot" | No `GITHUB_TOKEN` and no `gh` login. | Run `gh auth login`, or set `GITHUB_TOKEN` in `.env`. |
| "The repo archive is over 50 MB." or "is over 100 MB unpacked" | The repository is too large. | Link to the paper folder, or pass a zip of it. |
| "I couldn't open the paper: ..." | The zip or `.docx` is too large unpacked, has too many entries, a password or an unsafe path, or the `.docx` is not a Word document. | Fix the file and run again. |
| `SkillsetError: default skills don't match the lock` | The default skills are missing or differ from the pinned versions. | Restore them with `git checkout -- skills/default`, then run `python scripts/sync_skills.py`. |

The command line has no allowlist and no queue, so those failures do not occur here.
