---
name: citation-lookup
description: Look the references of a paper up online within a fixed time. Use whenever a reference list is checked against Crossref, DataCite, OpenAlex and arXiv. Its script asks the four services about each entry of a .bib file, a few entries at a time, leaves out a service that refuses or does not answer, stops at a deadline, and prints one report that names every entry that could not be checked.
license: MIT
---

# Citation lookup

`lookup.py` asks Crossref, DataCite, OpenAlex and arXiv about each entry of a `.bib` file and
says, for each entry, whether a record exists and whether it agrees with the entry. It is
written for the Research Partner Agent and belongs to this repository. It only reads the file.

## How to run it

```
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib
python .claude/skills/citation-lookup/scripts/lookup.py scratch/refs.bib --json scratch/citations.json
python .claude/skills/citation-lookup/scripts/lookup.py --doi 10.1038/nature14539
```

## What it prints

One report, in the order of the file: one line per entry, then indented lines about it.

| Line | Meaning | What to write |
|---|---|---|
| `OK   key: verified` | The DOI resolves to a record whose title, first author and year agree with the entry | Verified, and against which service (the `=` line) |
| `DOI+ key: found-add-doi` | No DOI in the entry; a record with the same title, first author and year exists | Verified; suggest the DOI of the `+ add doi` line |
| `FAIL key: mismatch` | The DOI resolves, but the title, the year or the first author differs | Which field differs, copied from the `-` lines |
| `FAIL key: doi-not-found` | Every service was asked and none knows the DOI | The DOI is wrong or invented; a `-` line may say where a work of that title is |
| `FAIL key: not-found` | Every service was asked and none has a record close to the title | Possibly invented; books, theses, reports and old or non-English work are often absent, so say that too |
| `RETR key: retracted` | The record carries a retraction, withdrawal or removal notice | Retracted; it must not be cited as support |
| `??   key: uncertain` | The title matches but the year or first author does not; or only a weak title match; or an expression of concern; or no match while a service could not be asked | What the `-` line says. With "could not be asked": not confirmed, and no sign that it is wrong |
| `??   key: unverifiable` | The entry has no DOI and no title | The entry is incomplete |
| `N/C  key: could not be checked (why)` | The time was up before this entry, or no service answered for it | "Could not be checked", with the reason |

Indented lines: `= matched in <service> ...` names the record's source; `- ...` is a problem;
`+ add doi = {...}` is a DOI to suggest; `~ venue: ...` shows the entry's venue next to the
record's when they look different. The lookup does not judge venues: compare them yourself. An
abbreviation ("ICML") or a preprint server is not a mismatch; another journal or conference is.
`~ year: ...` says that the entry gives no year, so only its title and first author were compared.

The last lines count the entries and name what was left out:

```
4 checked: 3 verified, 1 need attention
1 of 5 could not be checked: kingma2015adam
stopped after 90 s
OpenAlex refused requests (HTTP 429); entries were checked against the other services.
```

## Rules

1. **Once.** One run per reference list. Do not run it again on the same file, on a copy, or on
   a part of it (`--keys`) to get the entries a first run missed.
2. **In the foreground.** Wait for it to end. It ends by itself: 90 seconds after the start
   unless the bot's owner set another limit, and never later than 110.
3. **"Could not be checked" is a result.** An `N/C` entry was not reached in time, or no
   service answered for it. Write "could not be checked" for it, with that reason. It says
   nothing about whether the reference is real: never count it as missing, wrong or suspicious.
4. **A service that was left out is said once.** When the last lines name a service that
   refused requests or did not answer, say in one sentence that the entries were checked
   against the other services. Do not hold it against any entry.
5. **Verified means a record was matched.** Never mark an entry verified from memory, and never
   change the status the lookup gave to a better one. A web search may settle an entry the
   lookup could not: then say that the search did, and what it found.
6. **Nothing is rewritten.** The lookup only reads the `.bib` file, and so do you: report what
   differs; do not correct the file. `--annotate` does not exist here.
7. **The report file is complete.** With `--json` every entry is in the file; one that could
   not be checked has the status `could-not-be-checked`.
