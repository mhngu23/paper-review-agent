# skills/

The reviewer loads three kinds of Claude Code skills. Each task (`backend/tasks.py`) loads only
the ones it needs, plus every local extra.

| Task | Skills |
|---|---|
| Review | peer-review, scientific-critical-thinking, claim-audit (own), unslop-academic-writing, citation-lookup (own), bibtex-hygiene |
| Summarize | paper-summary (own) |
| Writing check | unslop-academic-writing, abstract-and-title |
| Reference check | citation-lookup (own), bibtex-hygiene |

The table is `skills=` of each task in `backend/tasks.py`. A run loads these by name, never every
skill it can find. Their files are copied into the run's workspace and listed there with a content
hash; the tool policy runs a script only if it is on that list, and only while no file under the
workspace's `.claude/skills/` was changed or added (`backend/policy.py`). A skill a paper brings in
its own `.claude/` folder is renamed before the run and is neither loaded nor run.

## Default skills (bundled and locked)

The default skills are other people's work under the MIT License. They are bundled unchanged
in `skills/default/`, so the agent runs from a fresh clone. `defaults.txt` lists them and
`defaults.lock.json` pins each one to a content hash.

| Skill | From | Licence |
|---|---|---|
| peer-review | [Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) (Kalaris Labs), adapted there from [Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills) (K-Dense) | MIT |
| scientific-critical-thinking | The same two projects | MIT |
| unslop-academic-writing | [Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) (Kalaris Labs) | MIT |
| abstract-and-title | [Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) (Kalaris Labs) | MIT |
| bibtex-hygiene | [Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) (Kalaris Labs) | MIT |
| kalaris-citation-verification | [Research Agent Skills](https://github.com/KalarisLabs/research-agent-skills) (Kalaris Labs), where it is named `citation-verification` | MIT |

The copyright notices and licence texts are in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Both projects have many more skills than
these six, and are worth visiting.

- `python scripts/sync_skills.py` checks each bundled skill against its pin.
- If one differs from its pin (for example it was edited in place), the check fails and
  **every task refuses to start**, including a task that does not load that skill. The bot only
  ever runs the agreed versions. `git checkout -- skills/default` restores them.
- Line endings are normalized before hashing, so Windows and Unix copies match.

**Changing the defaults** (adding, removing or updating one) needs agreement:

1. Edit `defaults.txt`, and have the new version of the skill in your local skills folder
   (`~/.claude/skills`, or `--source DIR`). Only bundle a skill whose licence allows it, and add
   it to `THIRD_PARTY_NOTICES.md` with its source and copyright notice.
2. Run `python scripts/sync_skills.py --update-lock` to copy it in and re-pin.
3. Open a pull request. `.github/CODEOWNERS` covers `defaults.txt`, `defaults.lock.json`,
   `skills/default/`, `skills/own/` and the code that enforces them, so it can't merge without
   code-owner approval.

Skills that were considered and left out, with the reason: publication-chart-skill (its script
installs software), ml-paper-writing (tells the agent to install an MCP server and run shell
commands), an older citation-verification skill (its scripts need a package that is not
there), writing-anti-ai (a weaker duplicate of unslop-academic-writing),
scientific-visualization (its commands install packages), and paper-self-review (it declares
no licence, so it can't be bundled; `claim-audit` below was written in its place).

## Own skills (committed)

`skills/own/<name>/` holds the skills written for this repo. They are committed, loaded
straight from the repo, and not hash-pinned: git already versions them, and CODEOWNERS covers
the folder. The sync script copies nothing for them. They are MIT, like the rest of this repository.

| Skill | Used by | What it teaches |
|---|---|---|
| [claim-audit](own/claim-audit/SKILL.md) | Review | Auditing each claim against the paper's own evidence: collect the claims, find the evidence, recompute the numbers, give one verdict per claim and a fix |
| [citation-lookup](own/citation-lookup/SKILL.md) | Review, Reference check | Looking a reference list up online once and within a fixed time: its script asks Crossref, DataCite, OpenAlex and arXiv about each reference, a few side by side, leaves out a service that refuses or does not answer, stops at a deadline, and prints one report that names every entry that could not be checked |
| [paper-summary](own/paper-summary/SKILL.md) | Summarize | A claim-first summary: numbers copied exactly with their location, what the paper claims kept apart from what its evidence shows, no evaluation |

A default or local skill may not take the name of an own skill.

## Local extras (yours to change)

Copy `local.txt.example` to `local.txt` (gitignored), list extra skill folder names, and
run `python scripts/sync_skills.py`. They're copied to `skills/local/` and loaded *in
addition to* the skills of every task. They can't replace or remove a default or an own skill.

## What the skills may do

The paper is untrusted input, so the tool policy (`backend/policy.py`) limits the skills too:

- A skill's script runs only as `python .claude/skills/<skill>/scripts/<script>.py` with
  relative arguments and no shell operators, on one line and in the foreground. A command left
  running in the background would end after the result is written, so it is refused.
- The online lookup is `citation-lookup/scripts/lookup.py`. It asks about
  `REVIEW_CITATION_PARALLEL` references at a time (4 unless set, 8 at most), waits a few
  seconds at most for one request, leaves out a service that refuses (HTTP 403, or 429 with a
  long wait) or fails twice in a row, and stops after `REVIEW_CITATION_SECONDS` (90 unless set).
  `verify_citations.py` of kalaris-citation-verification has no such limits. No task loads that
  skill any more (it stays bundled and pinned), and a direct run of the script is refused with
  a message that names the lookup.
- A script may not rewrite the file it is given: `--annotate` (kalaris-citation-verification)
  is refused. A file it writes (`--fix`, `-o`, `--output`, `--json <path>`) must be under
  `scratch/`.
- peer-review asks for confirmation that the review is authorized and forbids sending
  manuscript text to outside services. The reviewer's instructions state that the author asked
  for this and authorization is given, and keep the second rule: see below.

**What leaves the PC in a reference check.** `lookup.py` (standard library only) looks cited
works up in Crossref, DataCite, OpenAlex and arXiv, and a web search may be used for the same
purpose. Those requests carry the titles, first authors' surnames and DOIs of the works the
paper cites, and never the paper's own text. For a PDF or Word paper the reviewer first writes
the reference list as a `.bib` file under `scratch/` and runs the lookup on that. The services
ask automated clients for a contact address; one is sent only when the owner set
`CITATION_CONTACT_EMAIL` ([settings](../docs/settings.md)).
`bib_lint.py` (bibtex-hygiene) uses no network.
