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


def start(state, commits, logged):
    return Watching(state, latest_commit=commits, log=logged.append)


def record(w, now=DAY1, *, thread="T1", channel="C1", repository="alice/paper", branch=None,
           name="alice/paper", review=REVIEW, link=LINK):
    w.record_review(platform="slack", channel=channel, thread=thread, name=name, repository=repository,
                    branch=branch, review=review, link=link, now=now)


# ---------- offers ----------

def test_a_newer_commit_produces_one_offer_in_the_papers_thread(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    assert w.tick(DAY1 + timedelta(hours=6)) == [], "nothing new since the review"

    commits.head["alice/paper"] = "bbb"
    due = w.tick(DAY1 + timedelta(days=1))
    assert due == [Due(platform="slack", channel="C1", thread="T1", kind=watching.OFFER,
                       text=watching.OFFER_TEXT.format(name="alice/paper", date="24 Dec 2026"))]
    assert "new commits since my review of 24 Dec 2026" in due[0].text
    assert '"re-review"' in due[0].text and "this thread" in due[0].text


def test_more_commits_produce_no_second_offer_while_one_is_outstanding(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(w.tick(DAY1 + timedelta(days=1))) == 1
    for day, head in ((2, "ccc"), (3, "ddd"), (9, "eee")):
        commits.head["alice/paper"] = head
        assert w.tick(DAY1 + timedelta(days=day)) == []


def test_a_re_review_clears_the_offer_so_a_later_commit_is_offered_again(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(w.tick(DAY1 + timedelta(days=1))) == 1

    record(w, DAY1 + timedelta(days=2))          # the re-review, of "bbb"
    assert w.tick(DAY1 + timedelta(days=3)) == [], "the re-review covered that commit"
    commits.head["alice/paper"] = "ccc"
    due = w.tick(DAY1 + timedelta(days=4))
    assert [d.kind for d in due] == [watching.OFFER]
    assert "26 Dec 2026" in due[0].text, "the offer names the date of the latest review"


def test_the_branch_of_the_link_is_the_one_asked_about(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w, branch="camera-ready")
    w.tick(DAY1 + timedelta(days=1))
    assert set(commits.asked) == {("alice/paper", "camera-ready")}


def test_a_commit_pushed_before_the_first_tick_is_still_offered(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"          # an hour after the review
    assert len(w.tick(DAY1 + timedelta(days=1))) == 1


def test_a_review_recorded_while_github_is_down_starts_from_the_first_commit_seen(state, logged):
    commits = Commits(alice__paper=OSError("down"))
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert w.tick(DAY1 + timedelta(days=1)) == [], "no commit was known to compare with"
    commits.head["alice/paper"] = "ccc"
    assert len(w.tick(DAY1 + timedelta(days=2))) == 1


def test_an_uploaded_file_is_watched_without_offers_or_lookups(state, logged):
    commits = Commits()
    w = start(state, commits, logged)
    record(w, repository=None, name="draft-v3.pdf")
    assert w.is_watched("slack", "C1", "T1")
    assert w.tick(DAY1 + timedelta(days=1)) == []
    assert commits.asked == []


def test_two_watched_papers_each_get_their_own_offer(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", channel="C2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": "bbb", "bob/thesis": "yyy"})
    due = w.tick(DAY1 + timedelta(days=1))
    assert sorted((d.channel, d.thread) for d in due) == [("C1", "T1"), ("C2", "T2")]
    assert "bob/thesis" in next(d.text for d in due if d.thread == "T2")


# ---------- one unprompted message per watched paper per day ----------

def test_a_second_offer_waits_for_the_next_day(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w, datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    commits.head["alice/paper"] = "bbb"
    assert len(w.tick(datetime(2026, 12, 24, 0, 30, tzinfo=TZ))) == 1

    record(w, datetime(2026, 12, 24, 8, 0, tzinfo=TZ))      # accepted: a re-review of "bbb" the same morning
    commits.head["alice/paper"] = "ccc"
    assert w.tick(datetime(2026, 12, 24, 12, 0, tzinfo=TZ)) == [], "already one unprompted message today"
    assert w.tick(datetime(2026, 12, 24, 23, 59, tzinfo=TZ)) == []
    assert len(w.tick(datetime(2026, 12, 25, 0, 30, tzinfo=TZ))) == 1


# ---------- stopping ----------

def test_stop_watching_ends_the_offers(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    assert w.stop("slack", "C1", "T1") is True
    assert not w.is_watched("slack", "C1", "T1")
    commits.head["alice/paper"] = "bbb"
    assert w.tick(DAY1 + timedelta(days=1)) == []
    assert w.stop("slack", "C1", "T1") is False, "nothing is watched there any more"


def test_watching_stops_30_days_after_the_latest_review(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    w.tick(DAY1 + timedelta(days=29, hours=23))
    assert w.is_watched("slack", "C1", "T1")

    commits.head["alice/paper"] = "bbb"
    assert w.tick(DAY1 + timedelta(days=30)) == [], "no offer for a paper that is no longer watched"
    assert not w.is_watched("slack", "C1", "T1")


def test_a_re_review_restarts_the_30_days(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    record(w, DAY1 + timedelta(days=20))
    w.tick(DAY1 + timedelta(days=45))
    assert w.is_watched("slack", "C1", "T1")
    w.tick(DAY1 + timedelta(days=50))
    assert not w.is_watched("slack", "C1", "T1")


# ---------- repositories that fail ----------

def test_a_repository_that_can_no_longer_be_read_is_dropped_and_logged_once(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": Unreadable("404"), "bob/thesis": "yyy"})

    due = w.tick(DAY1 + timedelta(days=1))
    assert [d.thread for d in due] == ["T2"], "the other watched paper is still served"
    assert not w.is_watched("slack", "C1", "T1")
    w.tick(DAY1 + timedelta(days=2))
    assert len([line for line in logged if "alice/paper" in line]) == 1
    assert commits.asked.count(("alice/paper", None)) == 2, "asked at the review and once more, then never again"


def test_a_failed_lookup_keeps_the_paper_and_does_not_stop_the_tick(state, logged):
    commits = Commits(alice__paper="aaa", bob__thesis="xxx")
    w = start(state, commits, logged)
    record(w)
    record(w, thread="T2", repository="bob/thesis", name="bob/thesis")
    commits.head.update({"alice/paper": RuntimeError("GitHub is down"), "bob/thesis": "yyy"})

    assert [d.thread for d in w.tick(DAY1 + timedelta(days=1))] == ["T2"]
    assert w.tick(DAY1 + timedelta(days=1, hours=6)) == []
    assert w.is_watched("slack", "C1", "T1")
    assert len([line for line in logged if "alice/paper" in line]) == 1, "logged once, not at every tick"

    commits.head["alice/paper"] = "bbb"
    assert [d.thread for d in w.tick(DAY1 + timedelta(days=2))] == ["T1"]


# ---------- the state file ----------

def test_watched_papers_survive_a_restart(state, logged):
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    record(w)
    commits.head["alice/paper"] = "bbb"
    assert len(w.tick(DAY1 + timedelta(days=1))) == 1

    again = start(state, commits, logged)        # the bot was stopped and started
    assert again.is_watched("slack", "C1", "T1")
    commits.head["alice/paper"] = "ccc"
    assert again.tick(DAY1 + timedelta(days=2)) == [], "the offer made before the restart is still outstanding"
    record(again, DAY1 + timedelta(days=3))
    commits.head["alice/paper"] = "ddd"
    assert len(start(state, commits, logged).tick(DAY1 + timedelta(days=4))) == 1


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
                          "offer_outstanding", "last_message_day"}
    assert paper["major_issues"] == 3
    assert paper["reviewed_at"] == "2026-12-24T10:00:00+07:00"
    assert not list(state.parent.glob("*.tmp")), "the temporary file was replaced into place"


def test_a_missing_file_starts_empty(state, logged):
    w = start(state, Commits(), logged)
    assert w.tick(DAY1) == []
    assert not w.is_watched("slack", "C1", "T1")


@pytest.mark.parametrize("content", ["{ not json", "[1, 2]", '{"version": 1, "papers": [{"platform": "slack"}]}'])
def test_a_corrupt_file_starts_empty_is_kept_aside_and_logged_once(state, logged, content):
    state.parent.mkdir(parents=True)
    state.write_text(content, encoding="utf-8")
    commits = Commits(alice__paper="aaa")
    w = start(state, commits, logged)
    assert w.tick(DAY1) == []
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
    assert len(w.tick(DAY1 + timedelta(days=1))) == 1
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
        w.tick(datetime(2026, 12, 24, 10, 0))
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


@pytest.mark.parametrize("status", [403, 404, 451])
def test_a_repository_github_will_not_show_is_unreadable(monkeypatch, status):
    FakeApi(monkeypatch, {"/repos/alice/paper/commits/HEAD": (status, None)})
    with pytest.raises(Unreadable):
        watching.github_latest_commit("alice/paper", None)


@pytest.mark.parametrize("answer", [(500, None), (200, None), (200, {"no": "sha"}),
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
