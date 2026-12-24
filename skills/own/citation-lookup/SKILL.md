---
name: citation-lookup
description: Look the references of a paper up online within a fixed time. Use whenever a reference list is checked against Crossref, DataCite, OpenAlex and arXiv, in place of running verify_citations.py of kalaris-citation-verification directly: it runs that script with a deadline, shows what it found so far, and says which entries could not be checked when the time is up.
license: MIT
---

# Citation lookup

`verify_citations.py` (kalaris-citation-verification) asks four services about each reference
in turn. It has no limit on the whole run, so one connection that never answers holds a review
for as long as it likes. This skill is the way to run it: the same script, the same arguments,
the same output, and a deadline. It is written for the Research Partner Agent and belongs to
this repository.

## How to run it

```
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib --json scratch/citations.json
python .claude/skills/citation-lookup/scripts/lookup.py --doi 10.1038/nature14539
```

Every argument goes to `verify_citations.py` unchanged; the kalaris-citation-verification
skill says what they mean and how to read each status. Never pass `--annotate`.

## Rules

1. **Once.** One run per reference list. Do not run it again on the same file, on a copy, or on
   a part of it (`--keys`) to get the entries a first run missed.
2. **In the foreground.** Wait for it to end. It ends by itself: 90 seconds after the start
   unless the bot's owner set another limit, and never later than 110.
3. **A stopped run is a result.** When the time is up the last lines are

   ```
   stopped after 90 s: the entries not listed above could not be checked
   ```

   Everything printed before that line stands. Each entry of the list that has no line is
   "could not be checked": write that in the result, with the reason (the lookup ran out of
   time). It says nothing about whether the reference is real.
4. **No report file from a stopped run.** `--json` is written only by a run that ends, so
   work from the printed lines.
5. A line `ERR` or "lookup failed" is one entry the services did not answer for: also "could
   not be checked", never evidence of a bad reference.
