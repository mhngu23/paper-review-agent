"""Watched papers through `tick(now)`: a temporary state file, a fake latest-commit function and
the time given by the test (no network, no chat SDK, no clock)."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watching  # noqa: E402
from watching import Due, Unreadable, Watching  # noqa: E402

TZ = timezone(timedelta(hours=7))
DAY1 = datetime(2026, 12, 24, 10, 0, tzinfo=TZ)
LINK = "https://chat.example/archives/C1/p1700000000"
REVIEW = """\
# Review: Sparse Probes for Dense Models
## Summary
The paper claims that zebra-striped probes recover features.
## Overall assessment
Strong idea, weak baselines.
## Major issues
1. **Section 3.** The baseline is untuned.
   1. A nested point that is not an issue of its own.
2. **Table 2.** No variance is reported.

3. The ablation in Section 5 removes two things at once.
## Minor issues
1. A typo in the abstract.
2. Figure 3 has no axis label.
"""


class Commits:
    """A fake latest-commit function: `head` maps a repository to a commit, or to an exception
    to raise. Records what was asked."""

    def __init__(self, **head):
        self.head = {name.replace("__", "/"): value for name, value in head.items()}
        self.asked = []

    def __call__(self, repository, branch):
        self.asked.append((repository, branch))
        value = self.head[repository]
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state" / "watched-papers.json"


@pytest.fixture
def logged():
    return []


class Counts:
    """A fake commit count: maps a repository to the number of commits between two commits, or to
    an exception to raise. Without an entry the count is 1. Records what was asked."""

    def __init__(self, **count):
        self.count = {name.replace("__", "/"): value for name, value in count.items()}
        self.asked = []

    def __call__(self, repository, base, head):
        self.asked.append((repository, base, head))
        value = self.count.get(repository, 1)
        if isinstance(value, Exception):
            raise value
        return value


def start(state, commits, logged, counts=None):
    return Watching(state, latest_commit=commits, commits_since=counts or Counts(), log=logged.append)


def posted(w, now):
    """One round of a front end that can post everything: what is due at `now`, each confirmed."""
    due = w.tick(now)
    for message in due:
        w.confirm(message, now)
    return due


def introduced(w, platform, channels, now=DAY1):
    """The same for the introductions."""
    due = w.introductions(platform, channels)
    for message in due:
        w.confirm(message, now)
    return due


def record(w, now=DAY1, *, thread="T1", channel="C1", repository="alice/paper", branch=None,
           name="alice/paper", review=REVIEW, link=LINK):
    w.record_review(platform="slack", channel=channel, thread=thread, name=name, repository=repository,
                    branch=branch, review=review, link=link, now=now)


# ---------- offers ----------

def test_a_newer_commit_produces_one_offer_in_the_papers_thread(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    assert posted(w, DAY1 + timedelta(hours=6)) == [], "nothing new since the review"

    commits.head["alice/paper"] = "bbb"
    due = posted(w, DAY1 + timedelta(days=1))
    assert due == [Due(platform="slack", channel="C1", thread="T1", kind=watching.OFFER,
                       text=watching.OFFER_TEXT.format(name="alice/paper", date="24 Dec 2026"))]
    assert "since I reviewed it on 24 Dec 2026" in due[0].text
    assert '"re-review"' in due[0].text and "this thread" in due[0].text


def test_more_commits_produce_no_second_offer_while_one_is_outstanding(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, DAY1 + timedelta(days=1))) == 1
    for day, head in ((2, "ccc"), (3, "ddd"), (9, "eee")):
        commits.head["alice/paper"] = head
        assert posted(w, DAY1 + timedelta(days=day)) == []


def test_a_re_review_clears_the_offer_so_a_later_commit_is_offered_again(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, DAY1 + timedelta(days=1))) == 1

    record(w, DAY1 + timedelta(days=2))          # the re-review, of "bbb"
    assert posted(w, DAY1 + timedelta(days=3)) == [], "the re-review covered that commit"
    commits.head["alice/paper"] = "ccc"
    due = posted(w, DAY1 + timedelta(days=5))
    assert [d.kind for d in due] == [watching.OFFER]
    assert "26 Dec 2026" in due[0].text, "the offer names the date of the latest review"


def test_the_branch_of_the_link_is_the_one_asked_about(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w, branch="camera-ready")
    posted(w, DAY1 + timedelta(days=1))
    assert set(commits.asked) == {("alice/paper", "camera-ready")}


def test_a_commit_pushed_before_the_first_tick_is_still_offered(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"          # an hour after the review
    assert len(posted(w, DAY1 + timedelta(days=1))) == 1


def test_a_review_recorded_while_github_is_down_starts_from_the_first_commit_seen(state, logged):
    commits = Commits(alice__paper=OSError("down"))
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert posted(w, DAY1 + timedelta(days=1)) == [], "no commit was known to compare with"
    commits.head["alice/paper"] = "ccc"
    assert len(posted(w, DAY1 + timedelta(days=2))) == 1


def test_an_uploaded_file_is_watched_without_offers_or_lookups(state, logged):
    commits = Commits()
    w = start(state, commits, logged)
    record(w, repository=None, name="draft-v3.pdf")
    assert w.is_watched("slack", "C1", "T1")
    assert posted(w, DAY1 + timedelta(days=1)) == []
    assert commits.asked == []


def test_two_watched_papers_each_get_their_own_offer(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", channel="C2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": "bbb", "bob/thesis": "yyy"})
    due = posted(w, DAY1 + timedelta(days=1))
    assert sorted((d.channel, d.thread) for d in due) == [("C1", "T1"), ("C2", "T2")]
    assert "bob/thesis" in next(d.text for d in due if d.thread == "T2")


# ---------- one unprompted message per watched paper per day ----------

def test_a_second_offer_waits_for_the_next_day(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w, datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, datetime(2026, 12, 24, 0, 30, tzinfo=TZ))) == 1

    record(w, datetime(2026, 12, 24, 8, 0, tzinfo=TZ))      # accepted: a re-review of "bbb" the same morning
    commits.head["alice/paper"] = "ccc"
    assert posted(w, datetime(2026, 12, 24, 12, 0, tzinfo=TZ)) == [], "already one unprompted message today"
    assert posted(w, datetime(2026, 12, 24, 23, 59, tzinfo=TZ)) == []
    assert len(posted(w, datetime(2026, 12, 25, 0, 30, tzinfo=TZ))) == 1


# ---------- stopping ----------

def test_stop_watching_ends_the_offers(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    assert w.stop("slack", "C1", "T1") is True
    assert not w.is_watched("slack", "C1", "T1")
    commits.head["alice/paper"] = "bbb"
    assert posted(w, DAY1 + timedelta(days=1)) == []
    assert w.stop("slack", "C1", "T1") is False, "nothing is watched there any more"


def test_watching_stops_30_days_after_the_latest_review(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    posted(w, DAY1 + timedelta(days=29, hours=23))
    assert w.is_watched("slack", "C1", "T1")

    commits.head["alice/paper"] = "bbb"
    assert posted(w, DAY1 + timedelta(days=30)) == [], "no offer for a paper that is no longer watched"
    assert not w.is_watched("slack", "C1", "T1")


def test_a_re_review_restarts_the_30_days(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    record(w, DAY1 + timedelta(days=20))
    posted(w, DAY1 + timedelta(days=45))
    assert w.is_watched("slack", "C1", "T1")
    posted(w, DAY1 + timedelta(days=50))
    assert not w.is_watched("slack", "C1", "T1")


# ---------- repositories that fail ----------

def test_a_repository_that_cannot_be_read_on_three_ticks_in_a_row_is_dropped_and_logged_once(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": Unreadable("404"), "bob/thesis": "yyy"})

    due = posted(w, DAY1 + timedelta(days=1))
    assert [d.thread for d in due] == ["T2"], "the other watched paper is still served"
    posted(start(state, commits, logged), DAY1 + timedelta(days=1, hours=6))      # counted across a restart
    assert w.is_watched("slack", "C1", "T1") and not [line for line in logged if "alice/paper" in line]
    w = start(state, commits, logged)
    posted(w, DAY1 + timedelta(days=1, hours=12))
    assert not w.is_watched("slack", "C1", "T1")
    posted(w, DAY1 + timedelta(days=2))
    assert len([line for line in logged if "alice/paper" in line]) == 1
    assert commits.asked.count(("alice/paper", None)) == 4, "asked at the review and three times, then never again"


def test_a_repository_that_can_be_read_again_starts_the_three_ticks_over(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    for hours, head in ((6, Unreadable("403")), (12, Unreadable("403")), (18, "aaa"),
                        (24, Unreadable("403")), (30, RuntimeError("rate limited")), (36, Unreadable("403"))):
        commits.head["alice/paper"] = head
        posted(w, DAY1 + timedelta(hours=hours))
        assert w.is_watched("slack", "C1", "T1")
    posted(w, DAY1 + timedelta(hours=42))
    assert not w.is_watched("slack", "C1", "T1")


def test_a_failed_lookup_keeps_the_paper_and_does_not_stop_the_tick(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": RuntimeError("GitHub is down"), "bob/thesis": "yyy"})

    assert [d.thread for d in posted(w, DAY1 + timedelta(days=1))] == ["T2"]
    assert posted(w, DAY1 + timedelta(days=1, hours=6)) == []
    assert w.is_watched("slack", "C1", "T1")
    assert len([line for line in logged if "alice/paper" in line]) == 1, "logged once, not at every tick"

    commits.head["alice/paper"] = "bbb"
    assert [d.thread for d in posted(w, DAY1 + timedelta(days=2))] == ["T1"]


# ---------- the state file ----------

def test_watched_papers_survive_a_restart(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, DAY1 + timedelta(days=1))) == 1

    again = start(state, commits, logged)        # the bot was stopped and started
    assert again.is_watched("slack", "C1", "T1")
    commits.head["alice/paper"] = "ccc"
    assert posted(again, DAY1 + timedelta(days=2)) == [], "the offer made before the restart is still outstanding"
    record(again, DAY1 + timedelta(days=3))
    commits.head["alice/paper"] = "ddd"
    assert len(posted(start(state, commits, logged), DAY1 + timedelta(days=4))) == 1


def test_stopping_survives_a_restart(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    w.stop("slack", "C1", "T1")
    assert not start(state, commits, logged).is_watched("slack", "C1", "T1")


def test_the_file_holds_no_text_from_the_review(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    record(w)
    raw = state.read_text(encoding="utf-8")
    for words in ("zebra", "Sparse Probes", "baseline", "untuned", "variance", "Major issues", "typo"):
        assert words not in raw
    (paper,) = json.loads(raw)["papers"]
    assert set(paper) == {"platform", "channel", "thread", "name", "repository", "branch", "commit_reviewed",
                          "last_commit", "reviewed_at", "major_issues", "link", "deadline", "reminders_sent",
                          "offer_outstanding", "last_message_day", "commits_since",
                          "digest_pending", "unreadable_ticks"}
    assert paper["major_issues"] == 3
    assert paper["reviewed_at"] == "2026-12-24T10:00:00+07:00"
    assert not list(state.parent.glob("*.tmp")), "the temporary file was replaced into place"


def test_a_missing_file_starts_empty(state, logged):
    w = start(state, Commits(), logged)
    assert posted(w, DAY1) == []
    assert not w.is_watched("slack", "C1", "T1")


@pytest.mark.parametrize("content", ["{ not json", "[1, 2]", '{"version": 1, "papers": [{"platform": "slack"}]}'])
def test_a_corrupt_file_starts_empty_is_kept_aside_and_logged_once(state, logged, content):
    state.parent.mkdir(parents=True)
    state.write_text(content, encoding="utf-8")
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    assert posted(w, DAY1) == []
    assert len(logged) == 1 and "watched-papers.json" in logged[0]
    aside = [p for p in state.parent.iterdir() if p != state]
    assert [p.read_text(encoding="utf-8") for p in aside] == [content]

    record(w)                                    # and the bot goes on working
    assert start(state, commits, logged).is_watched("slack", "C1", "T1")
    assert len(logged) == 1


def test_a_file_that_cannot_be_written_does_not_stop_the_bot(tmp_path, logged):
    blocker = tmp_path / "a-file"
    blocker.write_text("x", encoding="utf-8")
    commits = Commits(alice__paper="aaa")
    w = start(blocker / "watched-papers.json", commits, logged)   # its folder cannot be made
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, DAY1 + timedelta(days=1))) == 1
    assert len(logged) == 1, "logged once"


def test_the_setting_names_the_file_and_the_default_is_outside_the_repository(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCH_STATE_FILE", str(tmp_path / "elsewhere.json"))
    assert watching.state_path() == tmp_path / "elsewhere.json"

    monkeypatch.delenv("WATCH_STATE_FILE")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "AppData" / "Local"))
    default = watching.state_path()
    assert default == tmp_path / "AppData" / "Local" / "paper-review-agent" / "watched-papers.json"
    repo = Path(watching.__file__).resolve().parent.parent
    assert repo not in watching.state_path().resolve().parents


# ---------- the major-issue count ----------

@pytest.mark.parametrize("review, count", [
    (REVIEW, 3),
    ("## Major issues (numbered)\n\n**1. Baselines.** x\n\n**2. Seeds.** y\n\n## Minor issues\n1. z\n", 2),
    ("# Review\n## Major issues\n### 1. Baselines\ntext\n### 2. Seeds\ntext\n## Minor issues\n1. z\n", 2),
    ("## Major Issues\n1) one\n2) two\n3) three\n4) four", 4),
    ("## Major issues\nNone found.\n## Minor issues\n1. z\n", None),
    ("## Summary\n1. not an issue\n", None),
    ("The review was cut short.", None),
    ("", None),
])
def test_major_issues_are_counted_from_the_numbered_list_under_the_heading(review, count):
    assert watching.count_major_issues(review) == count


def test_a_review_that_cannot_be_counted_is_stored_without_the_count(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    record(w, review="The review was cut short.")
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["major_issues"] is None


# ---------- time ----------

def test_a_time_without_a_zone_is_refused(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    with pytest.raises(ValueError):
        posted(w, datetime(2026, 12, 24, 10, 0))
    with pytest.raises(ValueError):
        record(w, datetime(2026, 12, 24, 10, 0))


# ---------- the real latest-commit function, with GitHub replaced ----------

class FakeApi:
    def __init__(self, monkeypatch, answers, token="test-token"):
        self.answers, self.calls = answers, []
        monkeypatch.setattr(watching.sources, "github_token", lambda: token)
        monkeypatch.setattr(watching.sources, "_api", self.api)

    def api(self, method, path, token):
        self.calls.append((method, path, token))
        answer = self.answers[path]
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_the_latest_commit_is_asked_of_github_as_the_bot_account(monkeypatch):
    gh = FakeApi(monkeypatch, {"/repos/alice/paper/commits/HEAD": (200, {"sha": "abc123"}),
                               "/repos/alice/paper/commits/feat%2Fcamera-ready": (200, {"sha": "def456"})})
    assert watching.github_latest_commit("alice/paper", None) == "abc123"
    assert watching.github_latest_commit("alice/paper", "feat/camera-ready") == "def456"
    assert gh.calls[0] == ("GET", "/repos/alice/paper/commits/HEAD", "test-token")


@pytest.mark.parametrize("status, body", [(403, None), (404, None), (451, None),
                                          (403, {"message": "Repository access blocked"}),
                                          (404, {"message": "Not Found"})])
def test_a_repository_github_will_not_show_is_unreadable(monkeypatch, status, body):
    FakeApi(monkeypatch, {"/repos/alice/paper/commits/HEAD": (status, body)})
    with pytest.raises(Unreadable):
        watching.github_latest_commit("alice/paper", None)


@pytest.mark.parametrize("answer", [(500, None), (200, None), (200, {"no": "sha"}),
                                    (403, {"message": "API rate limit exceeded for user ID 1."}),
                                    (403, {"message": "Forbidden", "rate_limited": True}),
                                    (429, {"message": "You have exceeded a secondary rate limit."}),
                                    watching.sources.SourceError("I couldn't reach GitHub: timeout")])
def test_any_other_failure_is_not_a_reason_to_stop_watching(monkeypatch, answer):
    FakeApi(monkeypatch, {"/repos/alice/paper/commits/HEAD": answer})
    with pytest.raises(Exception) as raised:
        watching.github_latest_commit("alice/paper", None)
    assert not isinstance(raised.value, Unreadable)


def test_without_credentials_nothing_is_asked_and_nothing_is_dropped(monkeypatch):
    gh = FakeApi(monkeypatch, {}, token=None)
    with pytest.raises(Exception) as raised:
        watching.github_latest_commit("alice/paper", None)
    assert not isinstance(raised.value, Unreadable)
    assert gh.calls == []


# ---------- setting a deadline ----------

def watched(state, logged, commits=None, counts=None):
    w = start(state, commits or Commits(alice__paper="aaa"), logged, counts)
    record(w)
    return w


def deadline(w, words, now=DAY1, thread="T1"):
    return w.set_deadline("slack", "C1", thread, words, now)


@pytest.mark.parametrize("words, read_back", [
    ("15 Jan", "Friday 15 January 2027"),
    ("15 January 2027", "Friday 15 January 2027"),
    ("Jan 15", "Friday 15 January 2027"),
    ("2027-01-15", "Friday 15 January 2027"),
    ("  15th of jan,  ", "Friday 15 January 2027"),
    ("January 15, 2027.", "Friday 15 January 2027"),
    ("31 Dec", "Thursday 31 December 2026"),
    ("24 Dec", "Thursday 24 December 2026"),          # today is not in the past
    ("23 Dec", "Thursday 23 December 2027"),          # no year: the next occurrence
    ("29 Feb", "Tuesday 29 February 2028"),
])
def test_a_deadline_is_read_back_in_full(state, logged, words, read_back):
    w = watched(state, logged)
    said = deadline(w, words)
    assert read_back in said and "alice/paper" in said
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["deadline"] is not None


@pytest.mark.parametrize("words, read_back", [
    ("today", "Thursday 24 December 2026"),
    ("tomorrow", "Friday 25 December 2026"),
    ("Tomorrow!", "Friday 25 December 2026"),
    ("friday", "Friday 25 December 2026"),
    ("this Friday", "Friday 25 December 2026"),
    ("next Friday", "Friday 25 December 2026"),       # the coming one: too early is safer than a week late
    ("next fri", "Friday 25 December 2026"),
    ("Thursday", "Thursday 31 December 2026"),        # said on a Thursday: the one a week on
    ("next monday", "Monday 28 December 2026"),
    ("in 2 weeks", "Thursday 7 January 2027"),
    ("in two weeks", "Thursday 7 January 2027"),
    ("in a week", "Thursday 31 December 2026"),
    ("next week", "Thursday 31 December 2026"),
    ("in 10 days", "Sunday 3 January 2027"),
    ("in 1 day", "Friday 25 December 2026"),
    ("2 weeks from now", "Thursday 7 January 2027"),
    ("in 2 months", "Wednesday 24 February 2027"),
    ("in a month", "Sunday 24 January 2027"),
    ("next month", "Sunday 24 January 2027"),
])
def test_a_deadline_said_the_way_people_say_it_is_read_back_as_a_date(state, logged, words, read_back):
    """Live: "deadline tomorrow" got "I couldn't read that date"."""
    w = watched(state, logged)
    assert f"Deadline for `alice/paper`: {read_back}" in deadline(w, words)


def test_next_weekday_says_which_one_was_taken(state, logged):
    w = watched(state, logged)
    said = deadline(w, "next Friday")
    assert 'I took "next Friday" as the coming Friday' in said and "send the date if you meant the one after" in said
    for words in ("Friday", "tomorrow", "in 2 weeks", "15 Jan"):
        assert "I took" not in deadline(w, words)


def test_a_month_ahead_from_a_long_month_ends_in_the_shorter_one():
    from datetime import date
    assert watching.parse_date("in 2 months", date(2026, 12, 31)) == date(2027, 2, 28)
    assert watching.parse_date("in 1 month", date(2027, 1, 31)) == date(2027, 2, 28)
    assert watching.parse_date("in 12 months", date(2026, 12, 24)) == date(2027, 12, 24)


@pytest.mark.parametrize("words, said_back", [
    ("31 Feb", "February has no 31st"),
    ("Feb 30", "February has no 30th"),
    ("31 April", "April has no 31st"),
    ("June 31st 2027", "June 2027 has no 31st"),
    ("29 Feb 2027", "February 2027 has no 29th"),
    ("2027-02-30", "February 2027 has no 30th"),
    ("32 Jan", "January has no 32nd"),
    ("43 March", "March has no 43rd"),
])
def test_a_date_that_does_not_exist_is_told_so(state, logged, words, said_back):
    """Live: "31 Feb" got the same answer as a date that could not be read."""
    w = watched(state, logged)
    said = deadline(w, words)
    assert said == f"{said_back}, so I did not set a deadline."
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["deadline"] is None


@pytest.mark.parametrize("words", ["soon", "15 Janvier", "2027-13-01", "15/01/2027", "15 Jan 27", "Jan", "0 Jan",
                                   "next year", "in a while", "in 0 days", "friday the 13th", "in 5000 weeks",
                                   "tomorrow or friday"])
def test_a_date_that_cannot_be_read_gets_examples(state, logged, words):
    w = watched(state, logged)
    said = deadline(w, words)
    assert said == ("I couldn't read that as a date. Try `deadline 15 Jan`, `deadline 2027-01-15`, "
                    "`deadline tomorrow`, `deadline next Friday` or `deadline in 2 weeks`.")
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["deadline"] is None


def test_deadline_with_no_date_asks_which(state, logged):
    w = watched(state, logged)
    assert deadline(w, "") == "Which date? For example `deadline 15 Jan` or `deadline in 2 weeks`."


@pytest.mark.parametrize("words", ["15 January 2026", "2026-12-23", "Dec 23 2026"])
def test_a_deadline_in_the_past_is_refused(state, logged, words):
    w = watched(state, logged)
    deadline(w, "15 Jan")
    said = deadline(w, words)
    assert "in the past" in said and "2026" in said
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["deadline"] == "2027-01-15", "the old one stays"


def test_a_deadline_needs_a_watched_paper_in_the_thread(state, logged):
    w = watched(state, logged)
    said = deadline(w, "15 Jan", thread="T9")
    assert "I'm not watching a paper in this thread" in said


def test_the_date_is_read_in_english_whatever_the_machines_locale(state, logged, monkeypatch):
    import time
    monkeypatch.setattr(time, "strftime", lambda *a, **k: pytest.fail("the locale was asked"))
    monkeypatch.setattr(time, "strptime", lambda *a, **k: pytest.fail("the locale was asked"))
    assert "Friday 15 January 2027" in deadline(watched(state, logged), "15 JANUARY")


# ---------- reminders ----------

def at(month, day, hour=9, minute=0, year=2027):
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def kinds(due):
    return [d.kind for d in due]


def reminders(due):
    return [d for d in due if d.kind == watching.REMINDER]


def test_reminders_come_at_nine_seven_and_two_days_before(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))                       # keeps it watched to the deadline; 3 major issues
    deadline(w, "20 Jan", at(1, 5, 8))
    assert reminders(posted(w, at(1, 13, 8, 59))) == []

    (seven,) = reminders(posted(w, at(1, 13, 9, 0)))
    assert (seven.platform, seven.channel, seven.thread) == ("slack", "C1", "T1")
    assert "`alice/paper`" in seven.text and "in 7 days" in seven.text and "Wednesday 20 January 2027" in seven.text
    assert "3 major issues" in seven.text and "5 Jan 2027" in seven.text
    assert "has not changed" in seven.text
    assert '"re-review"' in seven.text and "this thread" in seven.text

    assert reminders(posted(w, at(1, 13, 15))) == [], "each reminder once"
    assert reminders(posted(w, at(1, 18, 8))) == []
    (two,) = reminders(posted(w, at(1, 18, 9)))
    assert "in 2 days" in two.text
    for later in (at(1, 18, 15), at(1, 19, 9), at(1, 20, 9), at(1, 21, 9)):
        assert reminders(posted(w, later)) == []


def test_a_reminder_says_when_the_repository_changed_and_leaves_out_what_is_not_known(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w, at(1, 5, 8), review="The review was cut short.")
    record(w, at(1, 5, 8), thread="T2", repository=None, name="draft-v3.pdf")
    deadline(w, "20 Jan", at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8), thread="T2")
    commits.head["alice/paper"] = "bbb"
    repo, file = sorted(reminders(posted(w, at(1, 13, 9))), key=lambda d: d.thread)
    assert "has changed since" in repo.text and "major issue" not in repo.text
    assert "3 major issues" in file.text and "changed" not in file.text


def test_a_reminder_found_less_than_a_day_late_is_sent_and_an_older_one_never(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    (late,) = reminders(posted(w, at(1, 14, 8, 59)))            # 23 h 59 min late
    assert "in 6 days" in late.text

    assert reminders(posted(w, at(1, 19, 9, 0))) == [], "the 2-day reminder is a full day late: skipped"
    assert reminders(posted(w, at(1, 19, 9, 1))) == []
    assert json.loads(state.read_text(encoding="utf-8"))["papers"][0]["reminders_sent"] == [7, 2], "marked"


def test_a_reminder_is_sent_once_across_a_restart(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    assert len(reminders(posted(w, at(1, 13, 9)))) == 1
    again = start(state, commits, logged)
    assert reminders(posted(again, at(1, 13, 10))) == []
    assert len(reminders(posted(start(state, commits, logged), at(1, 18, 12)))) == 1, "sent at start, 3 hours late"


def test_a_new_deadline_replaces_the_old_one_and_its_reminders_start_over(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    assert len(reminders(posted(w, at(1, 13, 9)))) == 1
    said = deadline(w, "27 Jan", at(1, 14, 12))
    assert "Wednesday 27 January 2027" in said and "20 Jan 2027" in said
    assert reminders(posted(w, at(1, 18, 9))) == [], "nothing for the old deadline"
    (seven,) = reminders(posted(w, at(1, 20, 9)))
    assert "in 7 days" in seven.text
    assert len(reminders(posted(w, at(1, 25, 9)))) == 1


def test_a_deadline_set_after_a_reminder_time_does_not_send_that_reminder(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    said = deadline(w, "20 Jan", at(1, 13, 12))               # three hours after the 7-day time
    assert "2 days before" in said and "7" not in said.split("2027")[-1]
    assert reminders(posted(w, at(1, 13, 15))) == []
    assert len(reminders(posted(w, at(1, 18, 9)))) == 1
    assert "no reminder" in deadline(w, "20 Jan", at(1, 19, 12))


def test_a_reminder_wins_over_an_offer_on_the_same_day_and_the_offer_follows(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    commits.head["alice/paper"] = "bbb"
    due = posted(w, at(1, 13, 9))
    assert kinds(due) == [watching.REMINDER] and "has changed" in due[0].text
    assert posted(w, at(1, 13, 15)) == []
    assert kinds(posted(w, at(1, 14, 3))) == [watching.OFFER]


def test_a_reminder_waits_when_an_offer_went_out_that_day(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    commits.head["alice/paper"] = "bbb"
    assert kinds(posted(w, at(1, 13, 3))) == [watching.OFFER]
    assert posted(w, at(1, 13, 9)) == [], "one unprompted message per watched paper per day"
    assert posted(w, at(1, 13, 21)) == []
    (late,) = posted(w, at(1, 14, 3))
    assert late.kind == watching.REMINDER and "in 6 days" in late.text


def test_stop_watching_and_the_30_days_end_the_reminders(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    record(w, at(1, 5, 8), thread="T2")
    deadline(w, "20 Jan", at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8), thread="T2")
    w.stop("slack", "C1", "T1")
    assert [d.thread for d in reminders(posted(w, at(1, 13, 9)))] == ["T2"]

    deadline(w, "15 Feb", at(1, 14, 9), thread="T2")          # its reminders fall after the 30 days
    assert posted(w, at(2, 8, 9)) == [] and posted(w, at(2, 13, 9)) == []


def test_nine_is_nine_in_the_zone_of_the_time_given(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    utc = timezone.utc
    assert reminders(posted(w, datetime(2027, 1, 13, 8, 59, tzinfo=utc))) == [], "08:59 there, though 15:59 at +07:00"
    assert len(reminders(posted(w, datetime(2027, 1, 13, 9, 0, tzinfo=utc)))) == 1


# ---------- the digest ----------

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)


def digests(due):
    return [d for d in due if d.kind == watching.DIGEST]


def test_the_monday_digest_lists_the_watched_papers_of_a_channel_that_changed(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx", carol__notes="ppp")
    counts = Counts(alice__paper=4)
    w = start(state, commits, logged, counts)
    record(w)
    record(w, thread="T2", repository=None, name="draft-v3.pdf", review="cut short", link=LINK + "2")
    record(w, thread="T3", channel="C2", repository="bob/thesis", name="bob/thesis")
    deadline(w, "15 Jan", DAY1 + timedelta(hours=1))
    commits.head["alice/paper"] = "bbb"
    assert digests(posted(w, MONDAY - timedelta(minutes=1))) == []

    one, two = sorted(digests(posted(w, MONDAY)), key=lambda d: d.channel)
    assert (one.platform, one.channel, one.thread) == ("slack", "C1", ""), "posted in the channel, not a thread"
    assert (two.channel, two.thread) == ("C2", "")
    first, second = [line for line in one.text.splitlines() if "`" in line]
    for part in ("`alice/paper`", "24 Dec 2026", "3 major issues", "4 commits since", "15 Jan 2027", LINK):
        assert part in first
    for part in ("`draft-v3.pdf`", "24 Dec 2026", LINK + "2"):
        assert part in second
    assert "major" not in second and "commit" not in second and "deadline" not in second
    assert "`bob/thesis`" in two.text and "no commits since" in two.text and "alice" not in two.text
    assert counts.asked == [("alice/paper", "aaa", "bbb")], "counted once, and only where the commit moved"


def test_commits_that_cannot_be_counted_are_named_without_a_number(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged, Counts(alice__paper=OSError("down")))
    record(w)
    commits.head["alice/paper"] = "bbb"
    (digest,) = digests(posted(w, MONDAY))
    assert "new commits since" in digest.text and not any(ch.isdigit() for ch in digest.text.split("since")[1][:3])


def test_one_commit_is_counted_in_the_singular(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged, Counts(alice__paper=1))
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert "1 commit since" in digests(posted(w, MONDAY))[0].text


def test_no_digest_in_a_week_where_nothing_changed(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    assert len(digests(posted(w, MONDAY))) == 1, "the review itself"
    assert digests(posted(w, MONDAY + timedelta(hours=6))) == [], "one digest a week"
    assert digests(posted(w, MONDAY + timedelta(days=7))) == [], "nothing changed since the previous digest"

    commits.head["alice/paper"] = "bbb"
    posted(w, MONDAY + timedelta(days=8))                        # the offer
    assert len(digests(posted(w, MONDAY + timedelta(days=14)))) == 1


@pytest.mark.parametrize("change", ["deadline", "reminder", "re-review"])
def test_a_deadline_change_a_reminder_or_a_re_review_puts_a_paper_in_the_next_digest(state, logged, change):
    w = watched(state, logged)
    if change == "reminder":
        deadline(w, "10 Jan")                                 # set before this week's digest
    assert len(digests(posted(w, MONDAY))) == 1
    if change == "deadline":
        deadline(w, "20 Jan", MONDAY + timedelta(days=1))
    elif change == "re-review":
        record(w, MONDAY + timedelta(days=1))
    else:
        assert len(reminders(posted(w, MONDAY + timedelta(days=6)))) == 1     # 3 Jan 09:00, 7 days before
    (digest,) = digests(posted(w, MONDAY + timedelta(days=7)))
    assert "`alice/paper`" in digest.text


def test_a_digest_found_less_than_a_day_late_is_sent_and_an_older_one_never(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    assert len(digests(posted(w, MONDAY + timedelta(hours=23, minutes=59)))) == 1

    record(w, MONDAY + timedelta(days=2))
    assert digests(posted(w, MONDAY + timedelta(days=8))) == [], "a day late: this week's digest is skipped"
    assert digests(posted(start(state, commits, logged), MONDAY + timedelta(days=8, hours=6))) == []
    (digest,) = digests(posted(w, MONDAY + timedelta(days=14)))
    assert "30 Dec 2026" in digest.text, "what changed is carried to the next digest"


def test_a_digest_is_sent_once_across_a_restart(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    assert len(digests(posted(w, MONDAY))) == 1
    assert digests(posted(start(state, commits, logged), MONDAY + timedelta(hours=2))) == []


def test_a_paper_reviewed_after_nine_on_monday_waits_for_the_next_digest(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    record(w, MONDAY + timedelta(hours=1))
    assert digests(posted(w, MONDAY + timedelta(hours=3))) == []
    assert len(digests(posted(w, MONDAY + timedelta(days=7)))) == 1


def test_a_paper_no_longer_watched_has_no_digest_entry(state, logged):
    w = watched(state, logged)
    record(w, thread="T2", name="bob/thesis")
    w.stop("slack", "C1", "T1")
    (digest,) = digests(posted(w, MONDAY))
    assert "bob/thesis" in digest.text and "alice/paper" not in digest.text
    w.stop("slack", "C1", "T2")
    record(w, MONDAY + timedelta(days=1), thread="T3")
    w.stop("slack", "C1", "T3")
    assert posted(w, MONDAY + timedelta(days=7)) == []


def test_an_offer_for_a_paper_in_the_digest_waits_a_day_but_a_reminder_does_not(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = watched(state, logged, commits)
    record(w, thread="T2", repository="bob/thesis", name="bob/thesis")
    deadline(w, "4 Jan", DAY1, thread="T2")                   # its 7-day reminder is due with the digest
    commits.head["alice/paper"] = "bbb"
    due = posted(w, MONDAY)
    assert sorted(kinds(due)) == [watching.DIGEST, watching.REMINDER]
    assert kinds(posted(w, MONDAY + timedelta(hours=6))) == []
    assert kinds(posted(w, MONDAY + timedelta(hours=18))) == [watching.OFFER]


def test_the_file_holds_no_text_from_a_review_after_deadlines_and_digests(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits, Counts(alice__paper=2))
    deadline(w, "4 Jan")
    commits.head["alice/paper"] = "bbb"
    assert len(posted(w, MONDAY)) == 2
    raw = state.read_text(encoding="utf-8")
    for words in ("zebra", "Sparse Probes", "baseline", "untuned", "variance", "Major issues", "typo", "due in"):
        assert words not in raw
    data = json.loads(raw)
    assert data["channels"] == {"slack/C1": {"digest_done": "2026-12-28"}}
    assert data["papers"][0]["deadline"] == "2027-01-04" and data["papers"][0]["commits_since"] == 2


# ---------- the real commit count, with GitHub replaced ----------

def test_commits_since_are_counted_by_one_compare_call_as_the_bot_account(monkeypatch):
    gh = FakeApi(monkeypatch, {"/repos/alice/paper/compare/aaa...bbb": (200, {"ahead_by": 4, "status": "ahead"})})
    assert watching.github_commits_since("alice/paper", "aaa", "bbb") == 4
    assert gh.calls == [("GET", "/repos/alice/paper/compare/aaa...bbb", "test-token")]


@pytest.mark.parametrize("answer", [(404, None), (200, {"status": "ahead"}), (200, {"ahead_by": True}),
                                    watching.sources.SourceError("I couldn't reach GitHub: timeout")])
def test_a_count_github_does_not_give_is_an_error_not_a_guess(monkeypatch, answer):
    FakeApi(monkeypatch, {"/repos/alice/paper/compare/aaa...bbb": answer})
    with pytest.raises(Exception):
        watching.github_commits_since("alice/paper", "aaa", "bbb")


# ---------- what the front ends need: control words, announcements, the timer ----------

@pytest.mark.parametrize("note, found", [
    ("deadline 15 Jan", ("deadline", "15 Jan")),
    ("Deadline: 2027-01-15", ("deadline", "2027-01-15")),
    ("deadline is January 15, 2027.", ("deadline", "January 15, 2027.")),
    ("deadline", ("deadline", "")),
    ("stop watching", ("stop", "")),
    ("Please stop watching this paper.", ("stop", "")),
    ("what does the deadline mean for issue 2?", None),
    ("I can't stop watching this ablation fail", None),
    ("deadlines are hard", None),
    ("re-review", None),
    (None, None),
])
def test_deadline_and_stop_watching_are_recognised_only_at_the_start_of_a_note(note, found):
    assert watching.control_word(note) == found


def test_a_control_word_acts_on_the_watched_paper_of_its_thread(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    record(w)
    said = w.control("slack", "C1", "T1", ("deadline", "15 Jan"), DAY1, on=True)
    assert said.startswith("Deadline for `alice/paper`: Friday 15 January 2027")
    assert "stopped watching" in w.control("slack", "C1", "T1", ("stop", ""), DAY1, on=True)
    assert not w.is_watched("slack", "C1", "T1")


def test_a_control_word_still_acts_on_a_watched_paper_after_the_channel_was_turned_off(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    record(w)
    assert w.control("slack", "C1", "T1", ("deadline", "15 Jan"), DAY1, on=False).startswith("Deadline for")
    assert "stopped watching" in w.control("slack", "C1", "T1", ("stop", ""), DAY1, on=False)


def test_deadline_where_watching_is_off_says_the_owner_has_to_turn_it_on(state, logged):
    w = start(state, Commits(), logged)
    said = w.control("slack", "C9", "T1", ("deadline", "15 Jan"), DAY1, on=False)
    assert said == watching.WATCHING_OFF and "owner" in said and "haven't saved" in said


def test_a_control_word_in_a_thread_without_a_watched_paper_says_so(state, logged):
    w = start(state, Commits(), logged)
    assert w.control("slack", "C1", "T2", ("deadline", "15 Jan"), DAY1, on=True).startswith("I'm not watching a paper")
    assert w.control("slack", "C1", "T2", ("stop", ""), DAY1, on=True) == watching.NOT_WATCHED
    assert w.control("slack", "C9", "T2", ("stop", ""), DAY1, on=False) == watching.NOT_WATCHED


def test_each_opted_in_channel_gets_one_introduction_also_across_a_restart(state, logged):
    w = start(state, Commits(), logged)
    assert introduced(w, "slack", ["C1", "C2"]) == [
        Due("slack", "C1", "", watching.INTRODUCTION, watching.INTRODUCTION_TEXT),
        Due("slack", "C2", "", watching.INTRODUCTION, watching.INTRODUCTION_TEXT)]
    assert introduced(w, "slack", ["C1", "C2"]) == []
    again = start(state, Commits(), logged)
    assert [d.channel for d in introduced(again, "slack", ["C2", "C3"])] == ["C3"]
    assert [d.channel for d in introduced(again, "discord", ["C1"])] == ["C1"], "another platform's channel"
    for words in ('"stop watching"', '"deadline', "Monday", '"re-review"'):
        assert words in watching.INTRODUCTION_TEXT


def test_the_line_that_watching_exists_is_due_once_per_channel_also_across_a_restart(state, logged):
    w = start(state, Commits(), logged)
    assert w.once("slack", "C5", watching.TOLD) is True
    assert w.once("slack", "C5", watching.TOLD) is False
    assert start(state, Commits(), logged).once("slack", "C5", watching.TOLD) is False
    assert w.once("slack", "C6", watching.TOLD) is True


def test_the_channel_flags_survive_a_digest_and_hold_no_text(state, logged):
    w = start(state, Commits(alice__paper="aaa"), logged)
    introduced(w, "slack", ["C1"])
    record(w, datetime(2026, 12, 24, 10, 0, tzinfo=TZ))
    assert [d.kind for d in posted(w, datetime(2026, 12, 28, 9, 0, tzinfo=TZ))] == [watching.DIGEST]
    assert introduced(w, "slack", ["C1"]) == []
    assert json.loads(state.read_text(encoding="utf-8"))["channels"]["slack/C1"] == {
        "digest_done": "2026-12-28", "introduced": True}


def test_each_front_end_keeps_its_own_state_file(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCH_STATE_FILE", str(tmp_path / "papers.json"))
    assert watching.state_path() == tmp_path / "papers.json"
    assert watching.state_path("slack") == tmp_path / "papers-slack.json"
    monkeypatch.delenv("WATCH_STATE_FILE")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert watching.state_path("discord") == tmp_path / "paper-review-agent" / "watched-papers-discord.json"


def test_the_start_line_names_the_channels_with_watching_on():
    assert watching.opt_in_line("SLACK_WATCH_CHANNEL_IDS", {"C2", "C1"}) == (
        "watching is on in 2 channels (SLACK_WATCH_CHANNEL_IDS): C1, C2")
    assert watching.opt_in_line("SLACK_WATCH_CHANNEL_IDS", set()) == (
        "watching is off: SLACK_WATCH_CHANNEL_IDS names no channel")


def test_the_timer_ticks_at_start_and_then_every_six_hours_and_survives_a_failed_tick():
    import asyncio
    ticks, slept, logged = [], [], []

    async def tick_once():
        ticks.append(len(slept))
        if len(ticks) == 2:
            raise RuntimeError("Slack is down")

    async def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(watching.run_timer(tick_once, sleep=sleep, log=logged.append))
    assert ticks == [0, 1, 2] and slept == [6 * 3600] * 3 == [watching.TICK_SECONDS] * 3
    assert len(logged) == 1 and "Slack is down" in logged[0]


# ---------- a due message counts once the front end confirms it was posted ----------

def test_an_offer_that_was_not_posted_is_returned_again_until_it_is_confirmed(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    (first,) = w.tick(DAY1 + timedelta(days=1))
    again = start(state, commits, logged)                         # the post failed; the bot restarted
    (second,) = again.tick(DAY1 + timedelta(days=5))
    assert first == second and second.kind == watching.OFFER
    again.confirm(second, DAY1 + timedelta(days=5))
    commits.head["alice/paper"] = "ccc"
    assert again.tick(DAY1 + timedelta(days=5, hours=6)) == []
    assert start(state, commits, logged).tick(DAY1 + timedelta(days=6)) == [], "one offer until the next review"


def test_a_reminder_that_was_not_posted_is_returned_again_while_it_is_less_than_a_day_late(state, logged):
    w = watched(state, logged)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    (first,) = reminders(w.tick(at(1, 13, 9)))
    (second,) = reminders(w.tick(at(1, 13, 15)))
    assert first == second
    assert reminders(w.tick(at(1, 14, 9))) == [], "a day late: never sent"
    (two,) = reminders(w.tick(at(1, 18, 9)))
    w.confirm(two, at(1, 18, 9))
    assert reminders(w.tick(at(1, 18, 15))) == []


def test_a_digest_that_was_not_posted_is_returned_again_that_day_and_its_papers_wait_for_the_next(state, logged):
    w = watched(state, logged)
    (first,) = digests(w.tick(MONDAY))
    (second,) = digests(w.tick(MONDAY + timedelta(hours=6)))
    assert first == second
    assert digests(w.tick(MONDAY + timedelta(days=1))) == [], "a day late: this week's digest is skipped"
    (next_week,) = digests(w.tick(MONDAY + timedelta(days=7)))
    assert "`alice/paper`" in next_week.text
    w.confirm(next_week, MONDAY + timedelta(days=7))
    assert digests(w.tick(MONDAY + timedelta(days=7, hours=6))) == []
    assert digests(w.tick(MONDAY + timedelta(days=14))) == [], "nothing changed since the digest that was posted"


def test_only_a_confirmed_message_counts_as_the_one_of_the_day(state, logged):
    commits = Commits(alice__paper="aaa")
    w = watched(state, logged, commits)
    record(w, at(1, 5, 8))
    deadline(w, "20 Jan", at(1, 5, 8))
    commits.head["alice/paper"] = "bbb"
    assert kinds(w.tick(at(1, 13, 3))) == [watching.OFFER]             # could not be posted
    (reminder,) = w.tick(at(1, 13, 9))
    assert reminder.kind == watching.REMINDER, "nothing was posted today, so the reminder goes out"
    w.confirm(reminder, at(1, 13, 9))
    assert w.tick(at(1, 13, 15)) == [], "the reminder was posted: the offer waits a day"
    assert kinds(w.tick(at(1, 14, 3))) == [watching.OFFER]


def test_a_confirmation_that_comes_after_a_new_review_does_not_mark_the_new_review_as_offered(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    (offer,) = w.tick(DAY1 + timedelta(days=1))
    record(w, DAY1 + timedelta(days=1, hours=1))                     # re-reviewed before the post was confirmed
    w.confirm(offer, DAY1 + timedelta(days=1, hours=1))
    commits.head["alice/paper"] = "ccc"
    assert kinds(w.tick(DAY1 + timedelta(days=2))) == [watching.OFFER]


def test_an_introduction_that_was_not_posted_is_returned_again_until_it_is_confirmed(state, logged):
    w = start(state, Commits(), logged)
    (first,) = w.introductions("slack", ["C1"])
    (second,) = start(state, Commits(), logged).introductions("slack", ["C1"])
    assert first == second == Due("slack", "C1", "", watching.INTRODUCTION, watching.INTRODUCTION_TEXT)
    w.confirm(second, DAY1)
    assert w.introductions("slack", ["C1"]) == []
    assert start(state, Commits(), logged).introductions("slack", ["C1"]) == []
