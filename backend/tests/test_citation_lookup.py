"""The citation lookup of the own skill (skills/own/citation-lookup/scripts/lookup.py) asks
Crossref, DataCite, OpenAlex and arXiv about each entry of a .bib file itself: a few entries side
by side, a short wait per request, one deadline for the run, and a service that refuses or keeps
failing is left out for the rest of the run and named. Driven through `main`, as the command
does, with a stand-in for the one function that sends a request: no network."""

import json
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skillset  # noqa: E402

LOOKUP = skillset.OWN_DIR / "citation-lookup" / "scripts" / "lookup.py"
COMMAND = "python .claude/skills/citation-lookup/scripts/lookup.py"
STOPPED_CODE = 3
SETTINGS = ("REVIEW_CITATION_SECONDS", "REVIEW_CITATION_PARALLEL", "CITATION_CONTACT_EMAIL")


def load_lookup():
    sys.path.insert(0, str(LOOKUP.parent))
    try:
        import lookup
    finally:
        sys.path.remove(str(LOOKUP.parent))
    return lookup


lookup = load_lookup()

# The works the stand-in services know. `at`: which services hold the record.
WORKS = [
    dict(doi="10.1000/attention", title="Attention Is All You Need", family="Vaswani", given="Ashish", year=2017,
         venue="Advances in Neural Information Processing Systems", at=("crossref", "openalex")),
    dict(doi="10.1000/deep", title="Deep Learning", family="LeCun", given="Yann", year=2015, venue="Nature",
         at=("crossref", "openalex")),
    dict(doi="10.48550/arXiv.1412.6980", title="Adam: A Method for Stochastic Optimization", family="Kingma",
         given="Diederik P.", year=2014, venue="arXiv", at=("datacite", "arxiv")),
    dict(doi="10.5281/zenodo.123", title="A Dataset of Irregular Time Series", family="Rubanova", given="Yulia",
         year=2019, venue="Zenodo", at=("datacite",)),
    dict(doi="10.1000/retracted", title="A Finding That Did Not Hold", family="Doe", given="Jane", year=2012,
         venue="Journal of Results", at=("crossref", "openalex"), retracted=True),
]
ENTRIES = {
    "vaswani2017": "title = {Attention Is All You Need}, author = {Vaswani, Ashish and Shazeer, Noam}, "
                   "year = {2017}, doi = {10.1000/attention}",
    "vaswani_nodoi": "title = {Attention is all you need}, author = {Ashish Vaswani and Noam Shazeer}, year = 2017",
    "lecun2015": "title = {Deep Learning}, author = {LeCun, Yann and Bengio, Yoshua}, year = {2015}, "
                 "journal = {Nature}, doi = {https://doi.org/10.1000/deep}",
    "lecun_wrong_year": "title = {Deep Learning}, author = {LeCun, Yann}, year = {2019}, doi = {10.1000/deep}",
    "lecun_wrong_year_nodoi": "title = {Deep Learning}, author = {LeCun, Yann}, year = {2019}",
    "lecun_wrong_author": "title = {Deep Learning}, author = {Hinton, Geoffrey}, year = {2015}, doi = {10.1000/deep}",
    "lecun_wrong_venue": "title = {Deep Learning}, author = {LeCun, Yann}, year = {2015}, "
                         "journal = {Journal of Machine Learning Research}, doi = {10.1000/deep}",
    "wrong_doi": "title = {Graph Networks for Weather}, author = {Lam, Remi}, year = {2015}, doi = {10.1000/deep}",
    "kingma2015": "title = {Adam: A Method for Stochastic Optimization}, author = {Kingma, Diederik P. and Ba, Jimmy}, "
                  "year = {2015}",
    "dataset": "title = {A Dataset of Irregular Time Series}, author = {Rubanova, Yulia}, year = {2019}, "
               "doi = {10.5281/zenodo.123}",
    "invented": "title = {Temporal Fusion Kernels for Sparse Clinical Forecasting}, author = {Nguyen, An}, year = {2023}",
    "invented_doi": "title = {Temporal Fusion Kernels}, author = {Nguyen, An}, year = {2023}, doi = {10.9999/nothing}",
    "retracted": "title = {A Finding That Did Not Hold}, author = {Doe, Jane}, year = {2012}, doi = {10.1000/retracted}",
    "empty": "note = {personal communication}",
}


def bib(*keys):
    return "@string{icml = {ICML}}\n@comment{write to a@b.org}\n\n" + "\n".join(
        f"@article{{{key},\n  {ENTRIES[key.rstrip('0123456789') if key.rstrip('0123456789') in ENTRIES else key]}\n}}\n"
        for key in keys)


class Services:
    """Stand-ins for the four public services: the same addresses, answers in each one's own
    format. refusing: service -> the HTTP status it answers every request with, or that and the
    seconds it asks the client to wait. failing: the services
    that never answer in time. held: an event a request for a title holding "Deep" waits on."""

    def __init__(self, refusing=None, failing=(), held=None):
        self.refusing, self.failing, self.held = dict(refusing or {}), set(failing), held
        self.asked = []             # (service, url), in the order they were sent
        self.lock = threading.Lock()

    def count(self, service):
        return sum(1 for s, _ in self.asked if s == service)

    def __call__(self, url, timeout, headers):
        parts = urllib.parse.urlsplit(url)
        service = {"api.crossref.org": "crossref", "api.datacite.org": "datacite",
                   "api.openalex.org": "openalex", "export.arxiv.org": "arxiv"}[parts.netloc]
        with self.lock:
            self.asked.append((service, url))
            self.headers = headers
        assert 0 < timeout <= 10                     # every request has a short wait
        if service in self.refusing:
            refusal = self.refusing[service]
            raise lookup.Status(*refusal) if isinstance(refusal, tuple) else lookup.Status(refusal)
        if service in self.failing:
            raise TimeoutError("timed out")
        query = urllib.parse.parse_qs(parts.query)
        path = urllib.parse.unquote(parts.path)
        said = " ".join(sum(query.values(), [])) + " " + path
        if self.held is not None and "deep" in said.lower() and not self.held.wait(timeout):
            raise TimeoutError("timed out")
        known = [w for w in WORKS if service in w["at"]]
        if service == "arxiv":
            wanted = lookup.norm(query["search_query"][0].split('"')[1])
            return self._atom([w for w in known if lookup.norm(w["title"]).startswith(wanted)])
        by_doi = path.split("/works/doi:")[-1] if "/works/doi:" in path else \
            path.split("/works/")[-1] if "/works/" in path else path.split("/dois/")[-1] if "/dois/" in path else None
        if by_doi is not None:
            found = [w for w in known if w["doi"].lower() == by_doi.lower()]
            if not found:
                raise lookup.Status(404)
            return json.dumps(self._one(service, found[0])).encode()
        text = lookup.norm((query.get("query.bibliographic") or query.get("search"))[0])
        found = [w for w in known if lookup.norm(w["title"]) in text or text in lookup.norm(w["title"])]
        if service == "crossref":
            return json.dumps({"message": {"items": [self._crossref(w) for w in found]}}).encode()
        return json.dumps({"results": [self._openalex(w) for w in found]}).encode()

    def _one(self, service, w):
        if service == "crossref":
            return {"message": self._crossref(w)}
        if service == "openalex":
            return self._openalex(w)
        return {"data": {"attributes": {"doi": w["doi"], "titles": [{"title": w["title"]}],
                                        "publicationYear": w["year"], "publisher": w["venue"],
                                        "creators": [{"familyName": w["family"], "name": f"{w['family']}, {w['given']}"}]}}}

    @staticmethod
    def _crossref(w):
        return {"DOI": w["doi"], "title": [w["title"]], "author": [{"family": w["family"], "given": w["given"]}],
                "issued": {"date-parts": [[w["year"]]]}, "container-title": [w["venue"]],
                "updated-by": [{"type": "retraction", "DOI": "10.1000/notice", "source": "retraction-watch"}]
                if w.get("retracted") else []}

    @staticmethod
    def _openalex(w):
        return {"doi": "https://doi.org/" + w["doi"], "title": w["title"], "publication_year": w["year"],
                "authorships": [{"author": {"display_name": f"{w['given']} {w['family']}"}}],
                "is_retracted": bool(w.get("retracted"))}

    @staticmethod
    def _atom(works):
        entries = "".join(
            f"<entry><id>http://arxiv.org/abs/{w['doi'].split('arXiv.')[-1]}v2</id><title>{w['title']}</title>"
            f"<published>{w['year']}-12-22T00:00:00Z</published><author><name>{w['given']} {w['family']}</name>"
            "</author></entry>" for w in works)
        return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(keys, *args, services=, seconds=, parallel=) -> (exit code, the lines printed). The
    list is written to refs.bib; nothing waits between two requests to arXiv."""
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(lookup, "ARXIV_GAP", 0.0)
    monkeypatch.setattr(lookup, "REFUSED_PAUSE", 0.0)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "scratch").mkdir()

    def go(keys, *args, services=None, seconds=None, parallel=None):
        services = services or Services()
        if keys is not None:
            (tmp_path / "refs.bib").write_text(bib(*keys), encoding="utf-8")
            args = ("refs.bib", *args)
        if seconds is not None:
            monkeypatch.setenv("REVIEW_CITATION_SECONDS", str(seconds))
        if parallel is not None:
            monkeypatch.setenv("REVIEW_CITATION_PARALLEL", str(parallel))
        capsys.readouterr()
        code = lookup.main(list(args), fetch=services)
        go.err = (out := capsys.readouterr()).err
        return code, out.out.splitlines()
    go.root = tmp_path
    return go


def test_with_every_service_up_each_entry_is_matched_and_the_report_keeps_the_order_of_the_file(run):
    code, lines = run(["vaswani2017", "lecun2015", "kingma2015", "dataset", "vaswani_nodoi"])
    assert lines == [
        "OK   vaswani2017: verified",
        "       = matched in Crossref by its DOI",
        "OK   lecun2015: verified",
        "       = matched in Crossref by its DOI",
        "DOI+ kingma2015: found-add-doi",
        "       = matched in arXiv by title, first author and year",
        "       + add doi = {10.48550/arXiv.1412.6980}",
        "OK   dataset: verified",
        "       = matched in DataCite by its DOI",
        "DOI+ vaswani_nodoi: found-add-doi",
        "       = matched in Crossref by title, first author and year",
        "       + add doi = {10.1000/attention}",
        "",
        "5 checked: 5 verified, 0 need attention"]
    assert code == 0


def test_a_reference_nobody_knows_is_not_found_only_when_every_service_was_asked(run):
    services = Services()
    code, lines = run(["invented", "invented_doi"], services=services)
    assert lines[:4] == [
        "FAIL invented: not-found",
        "       - no matching record in Crossref, OpenAlex or arXiv (possibly invented, or grey literature)",
        "FAIL invented_doi: doi-not-found",
        "       - DOI 10.9999/nothing is not known to Crossref, DataCite or OpenAlex"]
    assert code == 1 and lines[-1] == "2 checked: 0 verified, 2 need attention"
    assert {s for s, _ in services.asked} == {"crossref", "datacite", "openalex", "arxiv"}


def test_a_real_reference_with_a_wrong_field_says_which_field_differs(run):
    code, lines = run(["lecun_wrong_year", "lecun_wrong_author", "wrong_doi", "lecun_wrong_year_nodoi"])
    assert "       = the DOI resolves to a record in Crossref" in lines
    assert [line for line in lines if not line.startswith("       =")][:9] == [
        "FAIL lecun_wrong_year: mismatch",
        "       - year 2019 but the record says 2015",
        "FAIL lecun_wrong_author: mismatch",
        "       - first author 'hinton' but the record says 'lecun'",
        "FAIL wrong_doi: mismatch",
        "       - the DOI points to a different work: 'Deep Learning' (similarity 0.26)",
        "       - first author 'lam' but the record says 'lecun'",
        "??   lecun_wrong_year_nodoi: uncertain",
        "       - the title matches a record in Crossref, but year 2019 against the record's 2015"]
    assert code == 1


def test_a_venue_that_differs_from_the_record_is_shown_and_left_to_the_reader(run):
    code, lines = run(["lecun_wrong_venue", "lecun2015"])
    assert lines[:5] == [
        "OK   lecun_wrong_venue: verified",
        "       = matched in Crossref by its DOI",
        "       ~ venue: the entry says 'Journal of Machine Learning Research', the record says 'Nature'",
        "OK   lecun2015: verified",
        "       = matched in Crossref by its DOI"]
    assert code == 0                    # a hint to compare by hand, not a verdict


def test_a_retracted_work_is_reported_as_retracted(run):
    code, lines = run(["retracted"])
    assert lines[0] == "RETR retracted: retracted" and "retraction notice" in lines[2]
    assert code == 1


def test_a_service_that_refuses_is_asked_once_and_named_and_the_others_still_answer(run):
    """OpenAlex answers 429 with a wait of hours to some networks. One such refusal is enough: it
    is left out for the rest of the run, nothing waits for it, and nothing is held against an
    entry. Its searches and its answers for a DOI are refused apart, so each is asked once."""
    services = Services(refusing={"openalex": (429, 16013)})
    code, lines = run(["vaswani_nodoi", "kingma2015", "lecun2015", "dataset", "vaswani2017"], services=services,
                      parallel=1)
    assert services.count("openalex") == 2
    assert [line for line in lines if line[:4].strip()] == [
        "DOI+ vaswani_nodoi: found-add-doi", "DOI+ kingma2015: found-add-doi", "OK   lecun2015: verified",
        "OK   dataset: verified", "OK   vaswani2017: verified",
        "5 checked: 5 verified, 0 need attention",
        "OpenAlex refused requests (HTTP 429); entries were checked against the other services.",
        "OpenAlex search refused requests (HTTP 429); entries were checked against the other services."]
    assert code == 0


def test_one_refusal_that_names_no_long_wait_is_tried_once_more(run):
    """Crossref answers 429 to a second request at the same moment. That is not a service that is
    out: the request is sent once more, and nothing is left out."""
    class Once(Services):
        def __call__(self, url, timeout, headers):
            if "crossref" in url and not self.count("crossref"):
                with self.lock:
                    self.asked.append(("crossref", url))
                raise lookup.Status(429)
            return super().__call__(url, timeout, headers)
    services = Once()
    code, lines = run(["lecun2015", "vaswani2017"], services=services, parallel=1)
    assert [line for line in lines if line[:4].strip()] == [
        "OK   lecun2015: verified", "OK   vaswani2017: verified", "2 checked: 2 verified, 0 need attention"]
    assert services.count("crossref") == 3 and code == 0


def test_a_service_that_keeps_refusing_is_left_out_after_the_second_try(run):
    services = Services(refusing={"crossref": 429})
    code, lines = run(["lecun2015", "vaswani2017", "dataset"], services=services, parallel=1)
    assert services.count("crossref") == 2 and code == 0
    assert lines[-1] == "Crossref refused requests (HTTP 429); entries were checked against the other services."


def test_no_match_while_a_service_was_out_is_not_held_against_the_reference(run):
    code, lines = run(["invented", "invented_doi"], services=Services(refusing={"openalex": 403}), parallel=1)
    assert lines[:4] == [
        "??   invented: uncertain",
        "       - no match in Crossref or arXiv, and OpenAlex could not be asked: this is no sign that the "
        "reference is wrong",
        "??   invented_doi: uncertain",
        "       - DOI 10.9999/nothing is not known to Crossref or DataCite, and OpenAlex could not be asked: "
        "this is no sign that the reference is wrong"]
    assert code == 1 and "OpenAlex refused requests (HTTP 403)" in lines[-2]


def test_a_slow_service_is_given_up_after_two_tries(run):
    services = Services(failing={"crossref"})
    code, lines = run(["lecun2015", "vaswani2017", "dataset", "kingma2015"], services=services, parallel=1)
    assert services.count("crossref") == 2
    assert [line for line in lines if line[:4].strip()] == [
        "OK   lecun2015: verified", "OK   vaswani2017: verified", "OK   dataset: verified",
        "DOI+ kingma2015: found-add-doi",
        "4 checked: 4 verified, 0 need attention",
        "Crossref did not answer (2 tries); entries were checked against the other services."]
    assert "       = matched in OpenAlex by its DOI" in lines
    assert code == 0


def test_an_entry_no_service_answered_for_could_not_be_checked(run):
    services = Services(refusing={"crossref": 429, "openalex": 429, "datacite": 403, "arxiv": 403})
    code, lines = run(["lecun2015", "kingma2015"], services=services)
    assert lines[:2] == ["N/C  lecun2015: could not be checked (no service answered)",
                         "N/C  kingma2015: could not be checked (no service answered)"]
    assert lines[3:5] == ["0 checked: 0 verified, 0 need attention", "2 of 2 could not be checked: lecun2015, kingma2015"]
    assert "no sign that a reference is wrong" in lines[-1] and "Do not run the lookup again" in lines[-1]
    assert code == STOPPED_CODE


def test_when_the_time_is_up_the_entries_left_could_not_be_checked(run):
    """One request hangs past the deadline. What was checked before stands, the entries that were
    not reached are named, and the run ends at the deadline."""
    held = threading.Event()
    try:
        code, lines = run(["vaswani2017", "dataset", "lecun2015", "invented"], "--json", "scratch/report.json",
                          services=Services(held=held), seconds=1.5, parallel=1)
    finally:
        held.set()
    assert [line for line in lines if line[:4].strip()] == [
        "OK   vaswani2017: verified",
        "OK   dataset: verified",
        "N/C  lecun2015: could not be checked (the lookup ran out of time)",
        "N/C  invented: could not be checked (the lookup ran out of time)",
        "2 checked: 2 verified, 0 need attention",
        "2 of 4 could not be checked: lecun2015, invented",
        "stopped after 1.5 s",
        'Report each of them as "could not be checked": that is no sign that a reference is wrong or '
        "missing. Do not run the lookup again."]
    assert code == STOPPED_CODE
    report = json.loads((run.root / "scratch" / "report.json").read_text(encoding="utf-8"))
    assert [(r["key"], r["status"]) for r in report] == [
        ("vaswani2017", "verified"), ("dataset", "verified"), ("lecun2015", "could-not-be-checked"),
        ("invented", "could-not-be-checked")]
    assert "ran out of time" in report[2]["problems"][0]


def test_no_more_entries_are_looked_up_at_once_than_the_setting_allows(run):
    class Counting(Services):
        now = most = 0

        def __call__(self, url, timeout, headers):
            with self.lock:
                self.now += 1
                self.most = max(self.most, self.now)
            try:
                threading.Event().wait(0.05)
                return super().__call__(url, timeout, headers)
            finally:
                with self.lock:
                    self.now -= 1
    services = Counting()
    code, _ = run([f"vaswani_nodoi{i}" for i in range(8)], services=services, parallel=2)
    assert code in (0, 1) and services.most == 2


def test_an_entry_whose_lookup_breaks_could_not_be_checked_and_the_rest_stands(run):
    class Nonsense(Services):
        def __call__(self, url, timeout, headers):
            if "attention" in url:
                super().__call__(url, timeout, headers)
                return b"<html>maintenance</html>"
            return super().__call__(url, timeout, headers)
    code, lines = run(["lecun2015", "vaswani2017", "dataset"], services=Nonsense(), parallel=1)
    assert [line for line in lines if line[:4].strip()][:3] == [
        "OK   lecun2015: verified", "??   vaswani2017: uncertain", "OK   dataset: verified"]
    assert "Crossref and OpenAlex could not be asked: this is no sign that the reference is wrong" in "\n".join(lines)
    assert code == 1


def test_dois_are_looked_up_the_same_way_and_a_subset_of_keys_is_kept(run):
    code, lines = run(None, "--doi", "10.1000/deep", "10.9999/nothing")
    assert [line for line in lines if line[:4].strip()] == [
        "OK   10.1000/deep: verified", "FAIL 10.9999/nothing: doi-not-found", "2 checked: 1 verified, 1 need attention"]
    assert code == 1
    code, lines = run(["vaswani2017", "invented", "lecun2015"], "--keys", "lecun2015,vaswani2017")
    assert [line for line in lines if line[:4].strip()] == [
        "OK   vaswani2017: verified", "OK   lecun2015: verified", "2 checked: 2 verified, 0 need attention"]


def test_what_cannot_be_looked_up_or_read_is_said_plainly(run):
    code, lines = run(["empty"])
    assert lines[:2] == ["??   empty: unverifiable", "       - no DOI and no title"] and code == 1
    assert run([])[1][-1] == "0 checked: 0 verified, 0 need attention"
    assert run(None, "nothing.bib")[0] == 2 and "cannot read nothing.bib" in run.err
    assert run(None)[0] == 2 and "give a .bib file or --doi" in run.err
    assert run(["lecun2015"], "--annotate")[0] == 2 and "nothing is rewritten" in run.err


def test_the_list_is_never_rewritten(run):
    before = bib("lecun_wrong_year", "invented", "kingma2015")
    run(["lecun_wrong_year", "invented", "kingma2015"])
    assert (run.root / "refs.bib").read_text(encoding="utf-8") == before


def test_requests_carry_a_contact_address_only_when_the_owner_set_one(run, monkeypatch):
    services = Services()
    run(["vaswani_nodoi"], services=services)
    assert "mailto" not in services.headers["User-Agent"] and "@" not in services.headers["User-Agent"]
    assert not any("mailto" in url for _, url in services.asked)
    monkeypatch.setenv("CITATION_CONTACT_EMAIL", "owner@lab.example")
    services = Services()
    run(["vaswani_nodoi"], services=services)
    assert "mailto:owner@lab.example" in services.headers["User-Agent"]
    assert all("mailto=owner%40lab.example" in url for s, url in services.asked if s in ("crossref", "openalex"))
    assert not any("mailto" in url for s, url in services.asked if s in ("datacite", "arxiv"))
    monkeypatch.setenv("CITATION_CONTACT_EMAIL", "not an address")
    services = Services()
    run(["vaswani_nodoi"], services=services)
    assert "mailto" not in services.headers["User-Agent"]


def test_only_bibliographic_details_of_the_cited_work_are_sent(run):
    services = Services()
    run(["kingma2015"], services=services)
    for _, url in services.asked:
        said = urllib.parse.unquote_plus(url).lower()
        assert "kingma2015" not in said and "refs.bib" not in said


@pytest.mark.parametrize("setting, places", [(None, 4), ("", 4), ("many", 4), ("0", 4), ("-2", 4), ("1", 1),
                                             ("3", 3), ("8", 8), ("50", 8), ("2.9", 4)])
def test_the_number_of_lookups_at_once_is_a_setting_kept_to_a_handful(setting, places, monkeypatch):
    if setting is None:
        monkeypatch.delenv("REVIEW_CITATION_PARALLEL", raising=False)
    else:
        monkeypatch.setenv("REVIEW_CITATION_PARALLEL", setting)
    assert lookup.parallel() == places


@pytest.mark.parametrize("setting, limit", [(None, 90), ("", 90), ("soon", 90), ("0", 90), ("-5", 90), ("nan", 90),
                                            ("45", 45), ("2.5", 2.5), ("600", 110), ("inf", 110)])
def test_the_deadline_is_the_setting_within_what_a_foreground_command_is_given(setting, limit, monkeypatch):
    """90 seconds without the setting; never more than 110, since Claude Code stops a foreground
    command at two minutes and that must not be the guard."""
    if setting is None:
        monkeypatch.delenv("REVIEW_CITATION_SECONDS", raising=False)
    else:
        monkeypatch.setenv("REVIEW_CITATION_SECONDS", setting)
    assert lookup.deadline() == limit


def test_the_policy_allows_the_lookup_and_no_other_way_to_the_services(tmp_path):
    from test_policy import decide      # the policy's answer in a workspace built as the bot builds it
    assert decide("Bash", {"command": f"{COMMAND} scratch/refs.bib --json scratch/citations.json"}, tmp_path) == (True, "")
    for direct in ("python .claude/skills/kalaris-citation-verification/scripts/verify_citations.py scratch/refs.bib",
                   "py .claude/skills/some-local-skill/scripts/verify_citations.py --doi 10.1/x"):
        allowed, reason = decide("Bash", {"command": direct}, tmp_path)
        assert not allowed and COMMAND in reason
    assert not decide("Bash", {"command": f"{COMMAND} scratch/refs.bib --annotate"}, tmp_path)[0]
    assert not decide("Bash", {"command": f"{COMMAND} scratch/refs.bib", "run_in_background": True}, tmp_path)[0]


@pytest.mark.parametrize("task", ["review", "references"])
def test_in_a_real_workspace_the_lookup_runs_by_itself(task, tmp_path):
    """The workspace of a task that checks citations holds the lookup, which needs no other
    skill's script. Run with no arguments it only says what it needs: nothing is looked up."""
    import review
    paper = tmp_path / "p.tex"
    paper.write_text("\\documentclass{article}", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    review.prepare_workspace(paper, workspace, task)
    assert not (workspace / ".claude" / "skills" / "kalaris-citation-verification").exists()
    done = subprocess.run([sys.executable, ".claude/skills/citation-lookup/scripts/lookup.py"],
                          cwd=workspace, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "give a .bib file or --doi" in done.stderr


# --- what a hostile .bib cannot do (review of 2026-12-25, items 4 and 5) -----------------------

def test_a_bib_file_is_read_in_time_that_grows_with_its_size_not_its_square():
    """20,000 entries (1.3 MB) took 5 to 13 seconds while each field copied the rest of the file."""
    import time
    text = "\n".join(f"@article{{k{i}, title = {{A title of some length {i}}}, author = \"Doe, Jane\", year = 2020,\n"
                     f"  journal = jmlr # {{ extra}}, pages = 1}}" for i in range(20_000))
    began = time.monotonic()
    entries = lookup.parse_bib(text)
    assert time.monotonic() - began < 3
    assert len(entries) == 20_000 and entries[-1]["title"] == "A title of some length 19999"
    assert entries[7]["journal"] == "jmlr extra" and entries[7]["pages"] == "1"


def test_a_bib_file_over_two_megabytes_is_not_read(run):
    (run.root / "big.bib").write_text(bib("vaswani2017") + "%" * (2 * 1024 * 1024), encoding="utf-8")
    services = Services()
    code, lines = run(None, "big.bib", services=services)
    assert code == 2 and lines == [] and services.asked == []
    assert "big.bib is larger than 2 MB" in run.err and "could not be checked" in run.err


def test_the_time_limit_counts_from_the_start_also_while_the_file_is_read(run, monkeypatch):
    import time
    real = lookup.parse_bib

    def slow(text):
        time.sleep(0.6)
        return real(text)

    monkeypatch.setattr(lookup, "parse_bib", slow)
    services = Services()
    code, lines = run(["vaswani2017", "lecun2015"], services=services, seconds=0.5)
    assert code == STOPPED_CODE and services.asked == []
    assert lines[:2] == ["N/C  vaswani2017: could not be checked (the lookup ran out of time)",
                         "N/C  lecun2015: could not be checked (the lookup ran out of time)"]


def test_only_a_bounded_part_of_a_field_is_sent(run):
    """A title field can hold anything, also the paper's own text: 300 characters of it go out."""
    long_title = "Attention Is All You Need " + "and the unpublished results of the paper under review " * 150
    (run.root / "refs.bib").write_text(
        f"@article{{stuffed, title = {{{long_title}}}, author = {{{'Vaswani ' * 400}}}, year = 2017}}", encoding="utf-8")
    services = Services()
    run(None, "refs.bib", services=services)
    assert services.asked
    for _, url in services.asked:
        assert len(urllib.parse.unquote(url)) < 600, len(url)
        assert "results of the paper under review " * 6 not in urllib.parse.unquote_plus(url)


@pytest.mark.parametrize("field", ["https://evil.example/collect?d=10.1000/attention", "http://10.0.0.1/x",
                                   "//evil.example/10.1000/x", "10.1000", "attention", "10.1000/a b",
                                   "../../works?query=x", "10.1000/" + "a" * 300, "file:///C:/x"])
def test_a_doi_field_that_is_not_a_doi_is_never_put_into_a_request(field, run):
    (run.root / "refs.bib").write_text(
        f"@article{{odd, title = {{Attention Is All You Need}}, author = {{Vaswani, Ashish}}, year = 2017, "
        f"doi = {{{field}}}, url = {{https://evil.example/fetch-me}}}}", encoding="utf-8")
    services = Services()
    code, lines = run(None, "refs.bib", services=services)
    for _, url in services.asked:
        said = urllib.parse.unquote_plus(url)
        assert "evil.example" not in said and "10.0.0.1" not in said and "file:" not in said and "aaaa" not in said
        path = urllib.parse.unquote(urllib.parse.urlparse(url).path)
        # Looked up by title; the only DOI asked for is the one a service answered with.
        assert path in ("/works", "/api/query", "/works/10.1000/attention", "/works/doi:10.1000/attention"), path
    assert any("the doi field does not hold a DOI" in line for line in lines)
    assert lines[0].startswith(("DOI+ odd", "??   odd"))


def test_a_doi_given_on_the_command_line_must_be_a_doi_and_there_are_at_most_fifty(run):
    services = Services()
    code, _ = run(None, "--doi", "https://evil.example/x", services=services)
    assert code == 2 and services.asked == [] and "is not a DOI" in run.err
    code, _ = run(None, "--doi", *[f"10.1000/x{i}" for i in range(51)], services=services)
    assert code == 2 and services.asked == [] and "at most 50" in run.err


@pytest.mark.parametrize("where", ["report.json", "../report.json", "scratch/../report.json", "refs.bib"])
def test_the_report_file_is_written_under_scratch_or_not_at_all(where, run):
    services = Services()
    code, lines = run(["vaswani2017"], "--json", where, services=services)
    assert code == 2 and services.asked == [] and "under scratch/" in run.err
    assert not (run.root / "report.json").exists() and not (run.root.parent / "report.json").exists()
    assert (run.root / "refs.bib").read_text(encoding="utf-8").startswith("@")


# ---------- names, accents and years as reference lists write them ----------

@pytest.mark.parametrize("latex, name", [
    (r'M{\"u}ller', "M\u00fcller"), (r"M\"{u}ller", "M\u00fcller"), (r"Garc{\'\i}a", "Garc\u00eda"),
    (r"Garc{\'{\i}}a", "Garc\u00eda"), (r"Mu{\~n}oz", "Mu\u00f1oz"), (r"Cr{\`e}me", "Cr\u00e8me"),
    (r"H{\^o}te", "H\u00f4te"), (r"{\=O}no", "\u014cno"), (r"{\.Z}ak", "\u017bak"), (r"Fran{\c c}ois", "Fran\u00e7ois"),
    (r"{\AA}str{\"o}m", "\u00c5str\u00f6m"), (r"{\v S}imon", "\u0160imon")])
def test_an_accent_in_latex_is_the_same_name_as_in_a_record(latex, name):
    assert lookup.norm(latex) == lookup.norm(name)


def checked(monkeypatch, record, **entry):
    record = {"doi": "10.1000/x", "title": "Visualizing Data", "year": 2020, "venue": "", "notices": [],
              "source": lookup.DATACITE, **record}
    monkeypatch.setattr(lookup, "_by_doi", lambda net, doi: (record, [lookup.DATACITE], []))
    return lookup.check_entry(None, {"_key": "k", "title": "Visualizing Data", "doi": "10.1000/x", **entry})


@pytest.mark.parametrize("author", ["Laurens van der Maaten and Geoffrey Hinton", "van der Maaten, Laurens"])
@pytest.mark.parametrize("family", ["van der maaten", "maaten"])
def test_a_surname_with_a_prefix_agrees_with_the_same_name_without_it(monkeypatch, author, family):
    assert checked(monkeypatch, {"first_author": family}, author=author, year="2020")["status"] == "verified"


def test_a_surname_that_only_ends_in_the_same_letters_is_another_name(monkeypatch):
    assert checked(monkeypatch, {"first_author": "erman"}, author="Kerman, A", year="2020")["status"] == "mismatch"


@pytest.mark.parametrize("fields, status", [
    ({"year": "2012"}, "mismatch"), ({"date": "2012-05-01"}, "mismatch"), ({"date": "2020-05-01"}, "verified")])
def test_the_year_is_also_read_from_the_date_field(monkeypatch, fields, status):
    assert checked(monkeypatch, {"first_author": "doe"}, author="Doe, J", **fields)["status"] == status


def test_an_entry_without_a_year_says_that_no_year_was_compared(monkeypatch):
    res = checked(monkeypatch, {"first_author": "doe"}, author="Doe, J")
    assert res["status"] == "verified" and res["hints"] == [lookup.NO_YEAR]
