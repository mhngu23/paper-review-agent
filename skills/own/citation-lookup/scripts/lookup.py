#!/usr/bin/env python3
"""Look the entries of a .bib file up in Crossref, DataCite, OpenAlex and arXiv, within a fixed time.

Usage: python .claude/skills/citation-lookup/scripts/lookup.py <refs.bib> [--json scratch/report.json]
       python .claude/skills/citation-lookup/scripts/lookup.py <refs.bib> --keys <key>,<key>
       python .claude/skills/citation-lookup/scripts/lookup.py --doi <doi> [<doi> ...]

Written for the Research Partner Agent (this repository, MIT). It sends the requests itself:

- REVIEW_CITATION_PARALLEL entries are looked up side by side (4 without the setting, 8 at most:
  these are public services, shared with everyone). arXiv is asked one request at a time, with
  the pause it asks of automated clients.
- No request waits longer than SERVICE_SECONDS. A service gets no more requests at once than
  it takes from one client (Crossref: one, or three when a contact address is set).
- A service that refuses with HTTP 403, or with 429 and a long wait, or that fails twice in a
  row, is left out for the rest of the run and named at the end of the report. The entries are
  checked against the services that do answer. A 429 that names no long wait is tried once more.
- The run stops REVIEW_CITATION_SECONDS after the start (90 without the setting, 110 at most).

What is never done:

- A lookup that failed is never evidence against a reference. An entry no service answered for,
  or that was not reached in time, is "N/C ... could not be checked". "No match" while a service
  was out is "uncertain", and says so.
- "verified" needs a real record: the DOI resolves to a record whose title, first author and
  year agree with the entry, or (with no DOI) a record with the same title, first author and
  year was found. A mismatch names the field that differs.
- Nothing is rewritten. The .bib file is only read.
- Only bibliographic details of the cited works are sent: the title (its first 300 characters), the first
  author's surname and the DOI, and only to the four services. A doi field goes out only when it holds a DOI
  (10.<registrant>/<suffix>), as part of a service's address; a url field, or a URL in the doi field, is never
  fetched and never sent. A .bib over 2 MB is not read, at most 50 DOIs are taken with --doi, and the report
  file (--json) is written under scratch/ only.

The report is one list in the order of the file, each entry printed as soon as every entry
before it is known:

    OK   <key>: verified            DOI+ <key>: found-add-doi      FAIL <key>: mismatch | doi-not-found | not-found
    RETR <key>: retracted           ??   <key>: uncertain | unverifiable
    N/C  <key>: could not be checked (<why>)

with lines under an entry: "= matched in <service> ..." (which record), "- <what differs>",
"+ add doi = {...}", "~ venue: ..." (the entry's venue against the record's: a hint to compare by
hand, never a verdict), "~ year: ..." (the entry gives no year to compare). The last lines count
the entries, name every one that could not be checked and every service that was left out.

Exit code: 0 all verified, 1 some need attention, 2 it could not start, 3 some entries could not
be checked. With --json the report file holds every entry; one that could not be checked has the
status "could-not-be-checked". CITATION_CONTACT_EMAIL, when the owner set it, is sent to the
services as the contact address their "polite pools" ask for; without it no address is sent.
Standard library only; works on Windows and Unix.

The statuses, the two title thresholds and the way a record is compared with an entry (title
similarity, first author's surname, year within one) follow verify_citations.py of the
citation-verification skill in Research Agent Skills (c) 2026 Kalaris Labs, MIT License:
https://github.com/KalarisLabs/research-agent-skills. Parts of the comparison are adapted from
it; see skills/THIRD_PARTY_NOTICES.md. That script is not run or needed here.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import queue
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

SETTING = "REVIEW_CITATION_SECONDS"
DEFAULT_SECONDS = 90.0
# Claude Code stops a foreground command after two minutes. The deadline has to come first, so
# that the run ends with a plain line about what was not checked and not with a killed command.
MAX_SECONDS = 110.0
PARALLEL_SETTING = "REVIEW_CITATION_PARALLEL"
DEFAULT_PARALLEL = 4
MAX_PARALLEL = 8            # a handful: these are public services, shared with everyone
CONTACT_SETTING = "CITATION_CONTACT_EMAIL"
SERVICE_SECONDS = 8.0       # the longest one request may wait
STRIKES = 2                 # failures in a row after which a service is left out
ARXIV_GAP = 3.0             # arXiv asks automated clients for one request every three seconds
REFUSED_PAUSE = 1.0         # before the one second try after an HTTP 429 that names no long wait
LONG_WAIT = 10.0            # a service that asks for a wait this long is not asked again in this run
POLL_SECONDS = 0.02
STOPPED = 3
AGENT = "research-partner-agent-citation-lookup/1.0"

CROSSREF, DATACITE, OPENALEX, OPENALEX_SEARCH, ARXIV = "Crossref", "DataCite", "OpenAlex", "OpenAlex search", "arXiv"
ROUTES = (CROSSREF, DATACITE, OPENALEX, OPENALEX_SEARCH, ARXIV)    # also the order they are named in
NOT_CHECKED = "could-not-be-checked"          # the status in the report file
OUT_OF_TIME = "the lookup ran out of time"
NO_ANSWER = "no service answered"
BROKE = "the lookup failed for this entry"
NO_SIGN = "this is no sign that the reference is wrong"
TITLE_OK, TITLE_WEAK = 0.90, 0.75
GOOD = ("verified", "found-add-doi")
MARKS = {"verified": "OK  ", "found-add-doi": "DOI+", "mismatch": "FAIL", "doi-not-found": "FAIL",
         "not-found": "FAIL", "retracted": "RETR", "uncertain": "??  ", "unverifiable": "??  "}
RETRACTION_TYPES = {"retraction", "withdrawal", "removal"}
CONCERN_TYPES = {"expression_of_concern", "expression-of-concern"}


def deadline() -> float:
    """Seconds the lookup may take: the setting, DEFAULT_SECONDS when it is unset or not a number
    above zero, and never more than MAX_SECONDS."""
    try:
        seconds = float(os.environ.get(SETTING) or "")
    except ValueError:
        return DEFAULT_SECONDS
    if math.isnan(seconds) or seconds <= 0:
        return DEFAULT_SECONDS
    return min(seconds, MAX_SECONDS)


def parallel() -> int:
    """How many entries are looked up at once: the setting, DEFAULT_PARALLEL when it is unset or
    not a whole number above zero, and never more than MAX_PARALLEL."""
    try:
        places = int((os.environ.get(PARALLEL_SETTING) or "").strip())
    except ValueError:
        return DEFAULT_PARALLEL
    return min(places, MAX_PARALLEL) if places > 0 else DEFAULT_PARALLEL


def contact() -> str:
    """The owner's contact address for the services, "" when none is set or it is not an address."""
    address = (os.environ.get(CONTACT_SETTING) or "").strip()
    return address if re.fullmatch(r"[^@\s<>()\"',;]+@[^@\s<>()\"',;]+\.[^@\s<>()\"',;]+", address) else ""


# --- one request -------------------------------------------------------------------------------

class Status(Exception):
    """A service answered with an HTTP status other than success. retry_after: the seconds it
    asks the client to wait, when it says so."""

    def __init__(self, code: int, retry_after: float | None = None):
        super().__init__(f"HTTP {code}")
        self.code, self.retry_after = code, retry_after


class Unavailable(Exception):
    """The service could not be asked: it is left out, or this request failed."""


class Busy(Exception):
    """The service is answering as many requests of this run as it takes at once."""


class OutOfTime(Exception):
    """The run's time is up."""


def _fetch(url: str, timeout: float, headers: dict) -> bytes:
    """One GET. Raises Status for an HTTP error and OSError when there was no answer in time."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:  # noqa: S310
            return r.read()
    except urllib.error.HTTPError as exc:
        wait = (exc.headers.get("Retry-After") or "") if exc.headers else ""
        raise Status(exc.code, float(wait) if wait.strip().isdigit() else None) from None


class Net:
    """The requests of one run. Each waits a short time at most and none is sent after the run's
    time is up. A service gets no more requests at once than it takes from one client. A service
    that refuses or keeps failing is left out (`out`: what was left out -> why, in the order it
    happened). OpenAlex counts twice, since it refuses searches and still answers for a DOI."""

    def __init__(self, fetch=_fetch, *, until: float, clock=time.monotonic):
        self._fetch, self._until, self._clock = fetch, until, clock
        self._lock = threading.Lock()
        self._strikes: dict[str, int] = {}
        self.out: dict[str, str] = {}
        self.mailto = contact()
        # Crossref takes one request at a time from a client that gives no contact address, three
        # from one that does. arXiv asks for one connection.
        at_once = {CROSSREF: 3 if self.mailto else 1, ARXIV: 1}
        self._places = {route: threading.Semaphore(at_once.get(route, 2)) for route in ROUTES}
        self._arxiv_last = -math.inf
        self.headers = {"User-Agent": AGENT + (f" (mailto:{self.mailto})" if self.mailto else ""),
                        "Accept": "application/json"}

    def _left(self) -> float:
        left = self._until - self._clock()
        if left <= 0:
            raise OutOfTime
        return left

    def _strike(self, route: str, why: str, *, at_once: bool = False) -> bool:
        """Count a failure; True when the service is left out from now on."""
        with self._lock:
            self._strikes[route] = self._strikes.get(route, 0) + 1
            if at_once or self._strikes[route] >= STRIKES:
                self.out.setdefault(route, why)
            return route in self.out

    def get(self, route: str, url: str, read=json.loads, *, wait: bool = True):
        """What the service answers, read with `read`; None when it has no such record (404).
        Raises Unavailable when it is left out or the request failed, and Busy when wait is
        False and the service has its fill of requests."""
        if route in self.out:
            raise Unavailable(route)
        if route in (CROSSREF, OPENALEX, OPENALEX_SEARCH) and self.mailto:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode({"mailto": self.mailto})
        place = self._places[route]
        if not place.acquire(blocking=False):
            if not wait:
                raise Busy(route)
            if not place.acquire(timeout=self._left()):
                raise OutOfTime
        try:
            if route == ARXIV:
                pause = self._arxiv_last + ARXIV_GAP - self._clock()
                if pause > 0:
                    if pause >= self._left():
                        raise OutOfTime
                    time.sleep(pause)
                self._arxiv_last = self._clock()
            return self._get(route, url, read)
        finally:
            place.release()

    def _get(self, route: str, url: str, read, again: bool = True):
        if route in self.out:
            raise Unavailable(route)
        try:
            body = self._fetch(url, min(SERVICE_SECONDS, self._left()), self.headers)
        except Status as exc:
            if exc.code == 404:
                self._strikes[route] = 0
                return None
            if exc.code in (403, 429):
                # 403, or a wait longer than the run has left: it will not answer in this run.
                long = exc.code == 403 or (exc.retry_after or 0) >= min(self._left(), LONG_WAIT)
                if not self._strike(route, f"refused requests (HTTP {exc.code})", at_once=long) and again:
                    pause = max(REFUSED_PAUSE, exc.retry_after or 0)
                    if pause < self._left():
                        time.sleep(pause)
                        return self._get(route, url, read, again=False)     # once more, then it is a failure
            else:
                self._strike(route, f"did not answer ({STRIKES} tries)")
            raise Unavailable(route) from None
        except (OSError, ValueError):
            self._left()                        # out of time, when that is why it ended
            self._strike(route, f"did not answer ({STRIKES} tries)")
            raise Unavailable(route) from None
        try:
            answer = read(body)
        except (ValueError, ET.ParseError):     # a page that is not the service's answer
            self._strike(route, f"did not answer ({STRIKES} tries)")
            raise Unavailable(route) from None
        self._strikes[route] = 0
        return answer


# --- reading a .bib file ------------------------------------------------------------------------

_ENTRY = re.compile(r"@(\w+)\s*[{(]\s*([^,\s{}()]+)\s*,")
_FIELD = re.compile(r"\s*([A-Za-z][\w:-]*)\s*=\s*")
_NOT_ENTRIES = ("comment", "preamble", "string")
# Compiled, and matched at a position: `re.match(pattern, text[i:])` copies the rest of the file for
# every field, which makes a large file take the square of its size.
_BARE = re.compile(r"[^,}\s#]+")
_COMMA = re.compile(r"\s*,")
MAX_BIB_BYTES = 2 * 1024 * 1024     # a reference list is a few hundred KB at most; a larger file is not read
# What goes out of a field at most. A field can hold anything, also text of the paper under review.
TITLE_CHARS, AUTHOR_CHARS, DOI_CHARS, MAX_DOIS = 300, 80, 200, 50
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>\\^`{|}]+")


def _value(text: str, i: int) -> tuple[str, int]:
    """The value of a field that starts at i ({...}, "...", a bare word, joined with #), and where it ends."""
    parts = []
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        if text[i] == "{":
            depth, j = 0, i
            while j < len(text):
                depth += (text[j] == "{") - (text[j] == "}")
                if depth == 0:
                    break
                j += 1
            parts.append(text[i + 1:j])
            i = j + 1
        elif text[i] == '"':
            j = text.find('"', i + 1)
            j = len(text) if j < 0 else j
            parts.append(text[i + 1:j])
            i = j + 1
        else:
            m = _BARE.match(text, i)
            parts.append(m.group(0) if m else "")
            i = m.end() if m else i + 1
        while i < len(text) and text[i].isspace():
            i += 1
        if i < len(text) and text[i] == "#":
            i += 1
            continue
        break
    return "".join(parts), i


def parse_bib(text: str) -> list[dict]:
    """The entries of a .bib file, in its order: their fields in lower case, `_key` and `_type`."""
    found, end = [], 0
    for m in _ENTRY.finditer(text):
        if m.start() < end or m.group(1).lower() in _NOT_ENTRIES:
            continue                    # an @ inside a field of the entry before starts no entry
        entry, i = {"_type": m.group(1).lower(), "_key": m.group(2)}, m.end()
        while True:
            fm = _FIELD.match(text, i)
            if not fm:
                break
            value, i = _value(text, fm.end())
            entry[fm.group(1).lower()] = re.sub(r"\s+", " ", value).strip()
            cm = _COMMA.match(text, i)
            if not cm:
                break
            i = cm.end()
        end = i
        found.append(entry)
    return found


# --- comparing an entry with a record ----------------------------------------------------------

def norm(s: str) -> str:
    """Lower case, no accents, no LaTeX, letters and digits only."""
    s = re.sub(r"\\(?:([ij])|(a)a|(A)A)(?![a-zA-Z])\s*", r"\1\2\3", s or "")   # dotless i and j, a with a ring
    s = re.sub(r"\\[\"'`^~=.]\s*", "", s)                                     # an accent: \"u, \'{e}
    s = re.sub(r"\\[a-zA-Z]+\s*|[{}$\\]", "", s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def first_surname(authors: str) -> str:
    first = re.split(r"\s+and\s+", (authors or "").strip())[0].strip()
    if "," in first:
        return norm(first.split(",")[0])
    return norm(first.split()[-1]) if first.split() else ""


def _same_surname(a: str, b: str) -> bool:
    """Whether two surnames as `norm` gives them are one: some records and entries leave out what
    comes before the last word ("van der Maaten" is also given as "Maaten")."""
    return a == b or a.endswith(" " + b) or b.endswith(" " + a)


def _entry_year(e: dict) -> str:
    """The year an entry gives, in `year` or in the `date` of BibLaTeX; "" when it gives none."""
    year = re.sub(r"\D", "", e.get("year", ""))[:4]
    if not year and (m := re.search(r"\d{4}", e.get("date", ""))):
        year = m.group(0)
    return year


NO_YEAR = "year: the entry gives none, so it was not compared"


def _year(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _agrees(year: str, author: str, record: dict) -> tuple[bool, bool]:
    """Whether a record agrees with the entry on the year (within one) and on the first author."""
    theirs = _year(record.get("year"))
    year_ok = not year or theirs is None or abs(int(year) - theirs) <= 1
    author_ok = not author or not record.get("first_author") or _same_surname(author, record["first_author"])
    return year_ok, author_ok


def _notice_problems(notices: list[dict]) -> tuple[list[str], bool]:
    problems, retracted = [], False
    for n in notices or []:
        where = f" (notice DOI {n['doi']}, source {n['source']})" if n.get("doi") else f" (source {n['source']})"
        if n["type"] in RETRACTION_TYPES:
            retracted = True
            problems.append(f"RETRACTED: the record carries a {n['type']} notice{where}; do not cite it as support")
        elif n["type"] in CONCERN_TYPES:
            problems.append(f"expression of concern on this work{where}; read it before citing")
    return problems, retracted


def _venue_hint(entry: dict, record: dict) -> str | None:
    """A line when the entry and the record name different venues. Venue names are written in too
    many ways to judge here, and a preprint server is not the venue of the published paper."""
    mine = entry.get("journal") or entry.get("booktitle") or ""
    theirs = record.get("venue") or ""
    if not mine or not theirs or record.get("source") in (ARXIV, DATACITE):
        return None
    a, b = norm(mine), norm(theirs)
    if not a or not b or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.6:
        return None
    initials = lambda s: "".join(w[0] for w in s.split() if w not in ("of", "on", "the", "and", "in", "for"))  # noqa: E731
    if a.replace(" ", "") in (initials(b), b.replace(" ", "")) or b.replace(" ", "") == initials(a):
        return None
    return f"venue: the entry says '{mine}', the record says '{theirs}'"


# --- the four services --------------------------------------------------------------------------

def _crossref_fields(rec: dict) -> dict:
    authors = rec.get("author") or []
    year = None
    for k in ("published-print", "published-online", "issued", "created"):
        parts = (rec.get(k) or {}).get("date-parts") or [[None]]
        if parts[0] and parts[0][0]:
            year = parts[0][0]
            break
    notices = [{"type": str(n.get("type", "")).lower().replace(" ", "_"), "doi": n.get("DOI", ""),
                "source": n.get("source", "")} for n in rec.get("updated-by") or []]
    return {"doi": rec.get("DOI", ""), "title": (rec.get("title") or [""])[0], "year": year,
            "first_author": norm(authors[0].get("family", "")) if authors else "",
            "venue": (rec.get("container-title") or [""])[0], "notices": notices, "source": CROSSREF}


def _openalex_fields(item: dict) -> dict:
    first = (((item.get("authorships") or [{}])[0] or {}).get("author") or {}).get("display_name", "")
    return {"doi": (item.get("doi") or "").replace("https://doi.org/", ""), "title": item.get("title") or "",
            "year": item.get("publication_year"), "first_author": norm(first.split(" ")[-1]) if first else "",
            "venue": "", "source": OPENALEX,
            "notices": [{"type": "retraction", "doi": "", "source": "openalex"}] if item.get("is_retracted") else []}


def _quoted(doi: str) -> str:
    return urllib.parse.quote(doi, safe="/")


def crossref_record(net: Net, doi: str, wait: bool = True) -> dict | None:
    data = net.get(CROSSREF, f"https://api.crossref.org/works/{_quoted(doi)}", wait=wait)
    return _crossref_fields(data["message"]) if data and isinstance(data.get("message"), dict) else None


def datacite_record(net: Net, doi: str, wait: bool = True) -> dict | None:
    data = net.get(DATACITE, f"https://api.datacite.org/dois/{_quoted(doi)}", wait=wait)
    attrs = ((data or {}).get("data") or {}).get("attributes")
    if not attrs:
        return None
    creators = attrs.get("creators") or [{}]
    first = creators[0].get("familyName") or (creators[0].get("name") or "").split(",")[0]
    return {"doi": doi, "title": (attrs.get("titles") or [{}])[0].get("title", ""),
            "year": attrs.get("publicationYear"), "first_author": norm(first),
            "venue": attrs.get("publisher") or "", "source": DATACITE, "notices": []}


def openalex_record(net: Net, doi: str, wait: bool = True) -> dict | None:
    data = net.get(OPENALEX, f"https://api.openalex.org/works/doi:{_quoted(doi)}", wait=wait)
    return {**_openalex_fields(data), "doi": doi} if data else None


def crossref_search(net: Net, title: str, author: str, wait: bool = True) -> list[dict]:
    q = urllib.parse.urlencode({"query.bibliographic": f"{title} {author}".strip(), "rows": 3,
                                "select": "DOI,title,author,issued,container-title,type"})
    data = net.get(CROSSREF, f"https://api.crossref.org/works?{q}", wait=wait) or {}
    return [_crossref_fields(item) for item in (data.get("message") or {}).get("items") or []]


def openalex_search(net: Net, title: str, author: str = "", wait: bool = True) -> list[dict]:
    q = urllib.parse.urlencode({"search": title, "per-page": 3,
                                "select": "id,doi,title,publication_year,authorships,is_retracted"})
    data = net.get(OPENALEX_SEARCH, f"https://api.openalex.org/works?{q}", wait=wait) or {}
    return [_openalex_fields(item) for item in data.get("results") or []]


def arxiv_search(net: Net, title: str, author: str, wait: bool = True) -> list[dict]:
    """Many machine-learning and physics papers exist only as preprints or in proceedings without DOIs."""
    query = f'ti:"{" ".join(norm(title).split()[:15])}"' + (f" AND au:{author}" if author else "")
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": query, "max_results": 5})
    root = net.get(ARXIV, url, read=ET.fromstring, wait=wait)      # noqa: S314 (the answer of export.arxiv.org)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    found = []
    for entry in root.findall("a:entry", ns) if root is not None else []:
        arxiv_id = re.sub(r"v\d+$", "", (entry.findtext("a:id", "", ns) or "").rsplit("/abs/", 1)[-1])
        first = entry.find("a:author/a:name", ns)
        found.append({"doi": f"10.48550/arXiv.{arxiv_id}" if arxiv_id else "",
                      "title": " ".join((entry.findtext("a:title", "", ns) or "").split()),
                      "year": _year((entry.findtext("a:published", "", ns) or "")[:4]),
                      "first_author": norm(first.text.split()[-1]) if first is not None and first.text else "",
                      "venue": "arXiv", "source": ARXIV, "notices": []})
    return found


def _names(routes: list[str]) -> list[str]:
    """The services behind these routes, each once, in a fixed order."""
    names = [r.replace(" search", "") for r in ROUTES if r in routes]
    return list(dict.fromkeys(names))


def _listed(routes: list[str]) -> str:
    names = _names(routes)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _out(routes: list[str]) -> str:
    return f"{' and '.join(_names(routes))} could not be asked: {NO_SIGN}"


# --- one entry ----------------------------------------------------------------------------------

def _each(net: Net, asks: list[tuple]):
    """Ask each service once and yield (route, answer); the answer is Unavailable for a service
    that could not be asked. A service that is busy with other entries is asked after one that is
    free, so an entry does not queue for one service while another could settle it."""
    left = list(asks)
    while left:
        for ask in left:
            route, call, *args = ask
            try:
                answer = call(net, *args, wait=ask is left[-1] and len(left) == 1)
            except Busy:
                continue
            except Unavailable as exc:
                answer = exc
            break
        else:                           # all busy: wait for the first
            ask = left[0]
            route, call, *args = ask
            try:
                answer = call(net, *args, wait=True)
            except Unavailable as exc:
                answer = exc
        left.remove(ask)
        yield route, answer


def _by_doi(net: Net, doi: str) -> tuple[dict | None, list[str], list[str]]:
    """The record a DOI resolves to (Crossref, DataCite or OpenAlex), the services that
    answered, and the ones that could not be asked."""
    answered, out = [], []
    for route, record in _each(net, [(CROSSREF, crossref_record, doi), (DATACITE, datacite_record, doi),
                                     (OPENALEX, openalex_record, doi)]):
        if isinstance(record, Unavailable):
            out.append(route)
            continue
        answered.append(route)
        if record is not None:
            return record, answered, out
    return None, answered, out


def _second_signal(net: Net, record: dict) -> list[dict]:
    """Crossref lists retraction notices; OpenAlex is asked as an independent second signal. A
    check that could not run changes nothing."""
    if record.get("notices") or record.get("source") != CROSSREF or not record.get("doi"):
        return record.get("notices") or []
    try:
        seen = net.get(OPENALEX, f"https://api.openalex.org/works/doi:{_quoted(record['doi'])}?select=is_retracted")
    except Unavailable:
        return []
    return [{"type": "retraction", "doi": "", "source": "openalex"}] if seen and seen.get("is_retracted") else []


def _by_title(net: Net, title: str, year: str, author: str) -> tuple[dict | None, list[str], list[str]]:
    """The best record for a title: by title similarity plus agreement on year and first author
    (titles are reused: reprints, talks, papers of the same name). The search ends with the first
    record that agrees on all three."""
    candidates, answered, out = [], [], []

    def score(c: dict) -> float:
        year_ok, author_ok = _agrees(year, author, c)
        return similarity(title, c["title"]) + 0.2 * year_ok + 0.2 * author_ok

    best = None
    for route, found in _each(net, [(CROSSREF, crossref_search, title, author),
                                    (OPENALEX_SEARCH, openalex_search, title, author),
                                    (ARXIV, arxiv_search, title, author)]):
        if isinstance(found, Unavailable):
            out.append(route)
            continue
        answered.append(route)
        candidates.extend(found)
        best = max(candidates, key=score, default=None)
        if best and similarity(title, best["title"]) >= TITLE_OK and all(_agrees(year, author, best)):
            break
    return best, answered, out


def check_entry(net: Net, e: dict) -> dict:
    """One entry against the services. Raises Unavailable when no service answered for it."""
    title = e.get("title", "")[:TITLE_CHARS]
    given = e.get("doi", "").strip()
    doi = as_doi(given)
    year = _entry_year(e)
    author = first_surname(e.get("author", "")[:4 * AUTHOR_CHARS])[:AUTHOR_CHARS]
    res = {"key": e.get("_key", doi), "doi": doi, "title": title, "status": "", "problems": [], "suggestion": None,
           "matched": "", "hints": []}
    if given and not doi:
        res["problems"].append("the doi field does not hold a DOI (10.<registrant>/<suffix>), so it was not looked up")
        return _not_by_doi(net, e, res, title, year, author, odd_doi=True)
    if doi:
        record, answered, out = _by_doi(net, doi)
        if record is None:
            if not answered:
                raise Unavailable(NO_ANSWER)
            if out:
                res["status"] = "uncertain"
                res["problems"].append(f"DOI {doi} is not known to {_listed(answered)}, and {_out(out)}")
            else:
                res["status"] = "doi-not-found"
                res["problems"].append(f"DOI {doi} is not known to {_listed(answered)}")
            if title:                   # a mistyped DOI on a real work: say where the work is
                try:
                    best, _, _ = _by_title(net, title, year, author)
                except Unavailable:
                    best = None
                if best and best.get("doi") and similarity(title, best["title"]) >= TITLE_OK \
                        and all(_agrees(year, author, best)):
                    res["suggestion"] = best
                    res["problems"].append(f"a work with this title, first author and year is in {best['source']} "
                                           f"under DOI {best['doi']}")
            return res
        res["matched"] = f"matched in {record['source']} by its DOI"
        if title:
            sim = similarity(title, record["title"])
            if sim < TITLE_WEAK:
                res["problems"].append(f"the DOI points to a different work: '{record['title']}' (similarity {sim:.2f})")
            elif sim < TITLE_OK:
                res["problems"].append(f"the title differs from the record: '{record['title']}' (similarity {sim:.2f})")
        theirs = _year(record.get("year"))
        if year and theirs is not None and abs(int(year) - theirs) > 1:
            res["problems"].append(f"year {year} but the record says {theirs}")
        if author and record.get("first_author") and not _same_surname(author, record["first_author"]):
            res["problems"].append(f"first author '{author}' but the record says '{record['first_author']}'")
        mismatch = bool(res["problems"])
        if mismatch:
            res["matched"] = f"the DOI resolves to a record in {record['source']}"
        notices, retracted = _notice_problems(record.get("notices") or _second_signal(net, record))
        res["problems"].extend(notices)
        res["status"] = "retracted" if retracted else "mismatch" if mismatch else "uncertain" if notices else "verified"
        if not mismatch and (hint := _venue_hint(e, record)):
            res["hints"].append(hint)
        if not mismatch and title and not year:
            res["hints"].append(NO_YEAR)
        return res
    return _not_by_doi(net, e, res, title, year, author)


def as_doi(field: str) -> str:
    """The DOI in a doi field, "" when the field holds none. Only this goes into a request, as
    part of the path of a fixed service: a field that holds a URL of another site, a path or
    anything else is never fetched and never sent."""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", field.strip(), flags=re.I)
    return doi if len(doi) <= DOI_CHARS and _DOI.fullmatch(doi) and ".." not in doi else ""


def _not_by_doi(net: Net, e: dict, res: dict, title: str, year: str, author: str, odd_doi: bool = False) -> dict:
    """The entry looked up by its title, first author and year. odd_doi: its doi field held
    something that is no DOI, which is already among the problems; a match then needs a look."""
    if odd_doi:
        done = _not_by_doi(net, e, res, title, year, author)
        if done["status"] in GOOD:
            done["status"] = "uncertain"
        return done
    if not title:
        res["status"] = "unverifiable"
        res["problems"].append("no DOI and no title")
        return res
    best, answered, out = _by_title(net, title, year, author)
    if not answered:
        raise Unavailable(NO_ANSWER)
    sim = similarity(title, best["title"]) if best else 0.0
    if best and sim >= TITLE_OK:
        year_ok, author_ok = _agrees(year, author, best)
        res["suggestion"] = best
        if year_ok and author_ok:
            res["matched"] = f"matched in {best['source']} by title, first author and year"
            notices = best.get("notices") or []
            if best.get("doi") and not notices and best["source"] == CROSSREF:
                try:                    # a search result carries no notices: ask for the record itself
                    record = crossref_record(net, best["doi"])
                except Unavailable:
                    record = None
                notices = (record or {}).get("notices") or _second_signal(net, best)
            problems, retracted = _notice_problems(notices)
            res["problems"].extend(problems)
            res["status"] = "retracted" if retracted else "uncertain" if problems else (
                "found-add-doi" if best.get("doi") else "verified")
            if hint := _venue_hint(e, best):
                res["hints"].append(hint)
            if not year:
                res["hints"].append(NO_YEAR)
            return res
        res["status"] = "uncertain"
        rest = f" ({' and '.join(_names(out))} could not be asked for another record)" if out else ""
        if not year_ok:
            res["problems"].append(f"the title matches a record in {best['source']}, but year {year} against the "
                                   f"record's {best['year']}{rest}")
        if not author_ok:
            res["problems"].append(f"the title matches a record in {best['source']}, but first author '{author}' "
                                   f"against the record's '{best['first_author']}'{rest}")
        return res
    if best and sim >= TITLE_WEAK:
        res["status"] = "uncertain"
        res["suggestion"] = best
        res["problems"].append(f"closest match in {best['source']}: '{best['title']}' (similarity {sim:.2f}); "
                               "compare by hand")
        return res
    if out:             # no match in a part of the services is not evidence of an invented reference
        res["status"] = "uncertain"
        res["problems"].append(f"no match in {_listed(answered)}, and {_out(out)}")
        return res
    res["status"] = "not-found"
    res["problems"].append(f"no matching record in {_listed(answered)} (possibly invented, or grey literature)")
    return res


# --- the run -----------------------------------------------------------------------------------

@dataclass
class Entry:
    """One entry of the list and what became of its lookup."""
    name: str                       # its key, or the DOI given with --doi
    fields: dict
    result: dict | None = None      # what the services said; None until it is known
    why: str = ""                   # why it could not be checked, "" when it was
    lines: list[str] = field(default_factory=list)

    @property
    def settled(self) -> bool:
        return self.result is not None or bool(self.why)


def _lines(entry: Entry) -> list[str]:
    if entry.result is None:
        return [f"N/C  {entry.name}: could not be checked ({entry.why})"]
    r = entry.result
    lines = [f"{MARKS[r['status']]} {r['key']}: {r['status']}"]
    if r.get("matched"):
        lines.append(f"       = {r['matched']}")
    lines += [f"       - {p}" for p in r["problems"]]
    if r["status"] == "found-add-doi":
        lines.append(f"       + add doi = {{{r['suggestion']['doi']}}}")
    lines += [f"       ~ {h}" for h in r.get("hints") or []]
    return lines


def look_up(entries: list[Entry], *, seconds: float, places: int, report: str | None = None, fetch=_fetch,
            began: float | None = None) -> int:
    """Look the entries up, `places` at a time, for `seconds` at most, counted from `began` (the
    start of the script, so that reading the file is inside the limit; now when not given); print
    the report as described at the top; write the report file when one is asked for. Returns the
    exit code."""
    began = time.monotonic() if began is None else began
    net = Net(fetch, until=began + seconds)
    todo: queue.Queue = queue.Queue()
    for entry in entries:
        todo.put(entry)
    lock = threading.Lock()
    closed = False

    def settle(entry: Entry, result: dict | None, why: str = "") -> None:
        with lock:
            if not closed and not entry.settled:
                entry.result, entry.why = result, why

    def work() -> None:
        while True:
            try:
                entry = todo.get_nowait()
            except queue.Empty:
                return
            try:
                settle(entry, check_entry(net, entry.fields))
            except OutOfTime:
                settle(entry, None, OUT_OF_TIME)
            except Unavailable:
                settle(entry, None, NO_ANSWER)
            except Exception:           # an answer in a shape nobody expected: this entry only
                settle(entry, None, BROKE)

    # Daemon threads: a request that is still waiting when the time is up does not hold the exit.
    for _ in range(min(places, len(entries))):
        threading.Thread(target=work, daemon=True).start()
    shown = 0
    while shown < len(entries):
        while shown < len(entries) and entries[shown].settled:
            print("\n".join(_lines(entries[shown])))
            sys.stdout.flush()
            shown += 1
        if shown < len(entries):
            if time.monotonic() - began >= seconds:
                break
            time.sleep(POLL_SECONDS)
    with lock:
        closed = True
        for entry in entries:
            if not entry.settled:
                entry.why = OUT_OF_TIME
    for entry in entries[shown:]:
        print("\n".join(_lines(entry)))

    checked = [e.result for e in entries if e.result is not None]
    bad = [r for r in checked if r["status"] not in GOOD]
    missed = [e.name for e in entries if e.result is None]
    print(f"\n{len(checked)} checked: {len(checked) - len(bad)} verified, {len(bad)} need attention")
    if missed:
        print(f"{len(missed)} of {len(entries)} could not be checked: {', '.join(missed)}")
        if any(e.why == OUT_OF_TIME for e in entries):
            print(f"stopped after {seconds:g} s")
    for route in ROUTES:
        if route in net.out:
            print(f"{route} {net.out[route]}; entries were checked against the other services.")
    if missed:
        print('Report each of them as "could not be checked": that is no sign that a reference is wrong or '
              "missing. Do not run the lookup again.")
    sys.stdout.flush()
    if report:
        merged = [{k: v for k, v in e.result.items() if k not in ("matched", "hints")}
                  | {"how": e.result.get("matched", ""), "hints": e.result.get("hints", [])}
                  if e.result is not None else
                  {"key": e.name, "status": NOT_CHECKED, "problems": [f"could not be checked: {e.why}"],
                   "suggestion": None} for e in entries]
        with open(report, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, indent=2, ensure_ascii=False)
    return STOPPED if missed else 1 if bad else 0


class _Plain(argparse.ArgumentParser):
    def error(self, message: str):
        raise ValueError(message)


def _under_scratch(path: str) -> bool:
    """True if path is a file below ./scratch/ once links and ".." are resolved."""
    scratch = os.path.realpath("scratch")
    real = os.path.realpath(path)
    return os.path.normcase(real).startswith(os.path.normcase(scratch) + os.sep)


def main(args: list[str], fetch=_fetch) -> int:
    began = time.monotonic()            # the time limit covers everything from here on
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = _Plain(add_help=False)
    ap.add_argument("bib", nargs="?")
    ap.add_argument("--doi", nargs="+", default=[])
    ap.add_argument("--keys")
    ap.add_argument("--json")
    ap.add_argument("--delay", type=float)      # taken and not used: nothing here waits between entries
    ap.add_argument("--annotate", action="store_true")
    try:
        given = ap.parse_args(args)
        if given.annotate:
            raise ValueError("--annotate is not available: nothing is rewritten by this lookup")
        if not (given.bib or given.doi):
            raise ValueError("give a .bib file or --doi")
        if len(given.doi) > MAX_DOIS:
            raise ValueError(f"--doi takes at most {MAX_DOIS} DOIs")
        for doi in given.doi:
            if not as_doi(doi):
                raise ValueError(f"{doi[:60]!r} is not a DOI")
        if given.json and not _under_scratch(given.json):
            raise ValueError("the report file (--json) must be under scratch/")
    except ValueError as exc:
        print(f"error: {exc}\nusage: lookup.py <refs.bib> [--keys a,b] [--json scratch/report.json] | "
              "lookup.py --doi <doi> [<doi> ...]", file=sys.stderr)
        return 2
    entries = [Entry(doi, {"_key": doi, "doi": doi}) for doi in given.doi]
    if given.bib:
        try:
            if os.path.getsize(given.bib) > MAX_BIB_BYTES:
                print(f"error: {given.bib} is larger than {MAX_BIB_BYTES // (1024 * 1024)} MB, which no reference "
                      "list is; it was not read. Report the references as \"could not be checked\" for that reason.",
                      file=sys.stderr)
                return 2
            with open(given.bib, encoding="utf-8", errors="replace") as fh:
                entries += [Entry(e["_key"], e) for e in parse_bib(fh.read())]
        except OSError as exc:
            print(f"error: cannot read {given.bib}: {exc}", file=sys.stderr)
            return 2
    if given.keys:
        wanted = set(given.keys.split(","))
        entries = [e for e in entries if e.name in wanted]
    return look_up(entries, seconds=deadline(), places=parallel(), report=given.json, fetch=fetch, began=began)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
