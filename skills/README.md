# skills/

The reviewer loads two sets of Claude Code skills.

## Default skills (locked)

`defaults.txt` lists the skills that every deployment loads. `defaults.lock.json` pins
each one to a content hash. They are:

paper-self-review, peer-review, scientific-critical-thinking, ml-paper-writing,
unslop-academic-writing, writing-anti-ai, abstract-and-title, publication-chart-skill,
scientific-visualization, citation-verification

- `python scripts/sync_skills.py` copies them from `~/.claude/skills` (or `--source DIR`)
  into `skills/default/` and checks each against the lock.
- If a synced default differs from its pin (e.g. you updated the skill locally), the sync
  fails and **reviews refuse to start**. The bot only ever runs the agreed versions.
- Line endings are normalized before hashing, so Windows and Unix copies match.

**Changing the defaults** (adding, removing or updating one) needs agreement:

1. Edit `defaults.txt` and update the skill in your local skills folder.
2. Run `python scripts/sync_skills.py --update-lock` to re-pin.
3. Open a pull request. `.github/CODEOWNERS` covers `defaults.txt`, `defaults.lock.json`
   and the code that enforces them, so it can't merge without code-owner approval
   (needs "Require review from Code Owners" turned on in branch protection).

## Local extras (yours to change)

Copy `local.txt.example` to `local.txt` (gitignored), list extra skill folder names, and
run `python scripts/sync_skills.py`. They're copied to `skills/local/` and loaded *in
addition to* the defaults. They can't replace or remove a default.

## Why the skill files aren't committed

This repo is public and the skills are other people's work:

| Skill | Declared license |
|---|---|
| peer-review, scientific-critical-thinking, ml-paper-writing, unslop-academic-writing, writing-anti-ai, abstract-and-title, scientific-visualization | MIT, declared in SKILL.md (no LICENSE file in the folder) |
| paper-self-review, publication-chart-skill, citation-verification | none declared |

So `skills/default/` and `skills/local/` are gitignored. Anyone deploying needs copies
that match the pinned hashes. Before redistributing any skill, get it from its upstream
source with its license.
