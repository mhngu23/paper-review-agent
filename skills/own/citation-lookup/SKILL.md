---
name: citation-lookup
description: Look the references of a paper up online within a fixed time. Use whenever a reference list is checked against Crossref, DataCite, OpenAlex and arXiv, in place of running verify_citations.py of kalaris-citation-verification directly: it runs that script on each entry, a few at a time, with a deadline, and prints one report that names every entry that could not be checked.
license: MIT
---

# Citation lookup

`verify_citations.py` (kalaris-citation-verification) asks four services about each reference
in turn. It waits up to a minute for one service and has no limit on the whole run, so one slow
reference holds every reference after it. This skill is the way to run it: the same script,
unchanged, once per reference, a few side by side, under one deadline. It is written for the
Research Partner Agent and belongs to this repository.

## How to run it

```
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib --json scratch/citations.json
python .claude/skills/citation-lookup/scripts/lookup.py --doi 10.1038/nature14539
```

The kalaris-citation-verification skill says how to read each status. Never pass `--annotate`.

## What it prints

One report, in the order of the file. For each entry either the lines of `verify_citations.py`
(`OK`, `DOI+`, `FAIL`, `RETR`, `??`, `ERR`, with their details), or

```
N/C  kingma2015adam: could not be checked (the lookup ran out of time)
```

Then the count of the entries that were checked and, when some were not:

```
4 checked: 4 verified, 0 need attention
1 of 5 could not be checked: kingma2015adam
stopped after 90 s
```

## Rules

1. **Once.** One run per reference list. Do not run it again on the same file, on a copy, or on
   a part of it (`--keys`) to get the entries a first run missed.
2. **In the foreground.** Wait for it to end. It ends by itself: 90 seconds after the start
   unless the bot's owner set another limit, and never later than 110.
3. **"Could not be checked" is a result.** An `N/C` entry was not reached in time, or its
   lookup broke. Write "could not be checked" for it in the result, with that reason. It says
   nothing about whether the reference is real: never count it as missing, wrong or suspicious.
4. **The report file is complete.** With `--json` every entry is in the file; one that could
   not be checked has the status `could-not-be-checked`.
5. A line `ERR`, "lookup failed" or "could not be queried" is one entry the services did not
   answer for: also "could not be checked", never evidence of a bad reference.
