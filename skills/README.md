# skills/

The reviewer loads three kinds of Claude Code skills. Each task (`backend/tasks.py`) loads only
the ones it needs, plus every local extra.

| Task | Skills |
|---|---|
| Review | peer-review, scientific-critical-thinking, paper-self-review, unslop-academic-writing, kalaris-citation-verification, bibtex-hygiene |
| Summarize | paper-summary (own) |
| Writing check | unslop-academic-writing, abstract-and-title |
| Reference check | kalaris-citation-verification, bibtex-hygiene |

## Default skills (locked)

`defaults.txt` lists the skills that every deployment has. `defaults.lock.json` pins
each one to a content hash. They are:

peer-review, scientific-critical-thinking, paper-self-review, unslop-academic-writing,
abstract-and-title, kalaris-citation-verification, bibtex-hygiene

- `python scripts/sync_skills.py` copies them from `~/.claude/skills` (or `--source DIR`)
  into `skills/default/` and checks each against the lock. The source folder is only read.
- If a synced default differs from its pin (e.g. you updated the skill locally), the sync
  fails and **every task refuses to start**, including a task that does not load that skill.
  The bot only ever runs the agreed versions.
- Line endings are normalized before hashing, so Windows and Unix copies match.

**Changing the defaults** (adding, removing or updating one) needs agreement:

1. Edit `defaults.txt` and update the skill in your local skills folder.
2. Run `python scripts/sync_skills.py --update-lock` to re-pin.
3. Open a pull request. `.github/CODEOWNERS` covers `defaults.txt`, `defaults.lock.json`,
   `skills/own/` and the code that enforces them, so it can't merge without code-owner
   approval (needs "Require review from Code Owners" turned on in branch protection).

Skills that were considered and left out, with the reason: publication-chart-skill (its script
installs software), ml-paper-writing (tells the agent to install an MCP server and run shell
commands), citation-verification (its scripts need a package that is not there),
writing-anti-ai (a weaker duplicate of unslop-academic-writing), scientific-visualization (its
commands install packages).

## Own skills (committed)

`skills/own/<name>/` holds the skills written for this repo. They are committed, loaded
straight from the repo, and not hash-pinned: git already versions them, and CODEOWNERS covers
the folder. The sync script copies nothing for them.

| Skill | Used by | What it teaches |
|---|---|---|
| [paper-summary](own/paper-summary/SKILL.md) | Summarize | A claim-first summary: numbers copied exactly with their location, what the paper claims kept apart from what its evidence shows, no evaluation |

A default or local skill may not take the name of an own skill.

## Local extras (yours to change)

Copy `local.txt.example` to `local.txt` (gitignored), list extra skill folder names, and
run `python scripts/sync_skills.py`. They're copied to `skills/local/` and loaded *in
addition to* the skills of every task. They can't replace or remove a default or an own skill.

## What the skills may do

The paper is untrusted input, so the tool policy (`backend/policy.py`) limits the skills too:

- A skill's script runs only as `python .claude/skills/<skill>/scripts/<script>.py` with
  relative arguments and no shell operators.
- A script may not rewrite the file it is given: `--annotate` (kalaris-citation-verification)
  is refused. A file it writes (`--fix`, `-o`, `--output`, `--json <path>`) must be under
  `scratch/`.
- peer-review asks for confirmation that the review is authorized and forbids sending
  manuscript text to outside services. The reviewer's instructions state that the author asked
  for this and authorization is given, and keep the second rule: see below.

**What leaves the PC in a reference check.** `verify_citations.py` (standard library only)
looks cited works up in Crossref, DataCite, OpenAlex and arXiv, and a web search may be used
for the same purpose. Those requests carry the titles, authors and DOIs of the works the
paper cites, and never the paper's own text. For a PDF or Word paper the reviewer first writes
the reference list as a `.bib` file under `scratch/` and runs the script on that.
`bib_lint.py` (bibtex-hygiene) uses no network.

## Why the third-party skill files aren't committed

This repo is public and the default skills are other people's work:

| Skill | Declared license |
|---|---|
| peer-review, scientific-critical-thinking, unslop-academic-writing, abstract-and-title, kalaris-citation-verification, bibtex-hygiene | MIT, declared in SKILL.md (no LICENSE file in the folder) |
| paper-self-review | none declared |

So `skills/default/` and `skills/local/` are gitignored. Anyone deploying needs copies
that match the pinned hashes. Before redistributing any skill, get it from its upstream
source with its license.
