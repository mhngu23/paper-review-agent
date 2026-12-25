"""Fetching a repository as the bot account, with GitHub replaced by fakes (no network, no gh)."""

import io
import sys
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402

TOKEN = "test-token"
LINK = sources.GitHubLink("alice", "paper", None, None)
PUBLIC = {"private": False, "owner": {"login": "alice"}}
PRIVATE = {"private": True, "owner": {"login": "alice"}}


class FakeGitHub:
    """Stands in for sources._api and sources._download; records what was asked of it."""

    def __init__(self, monkeypatch, *, token=TOKEN, login="review-bot", repos=None, invitations=(),
                 user_status=200, missing_refs=()):
        self.login, self.user_status = login, user_status
        self.repos = dict(repos or {})          # "owner/repo" -> repo JSON the token can see
        self.hidden = {}                        # "owner/repo" -> repo JSON visible once invited
        self.invitations = list(invitations)    # [{"id": 1, "repository": {"full_name": ...}}]
        self.missing_refs = set(missing_refs)
        self.accepted, self.downloads, self.api_calls = [], [], []
        monkeypatch.setattr(sources, "github_token", lambda: token)
        monkeypatch.setattr(sources, "_api", self.api)
        monkeypatch.setattr(sources, "_download", self.download)
        monkeypatch.setattr(sources, "_login_cache", {})

    def api(self, method, path, token):
        self.api_calls.append((method, path))
        if path == "/user":
            return (200, {"login": self.login}) if self.user_status == 200 else (self.user_status, None)
        if path.startswith("/user/repository_invitations"):
            if method == "GET":
                return 200, list(self.invitations)
            inv_id = int(path.rsplit("/", 1)[1])
            inv = next(i for i in self.invitations if i["id"] == inv_id)
            self.invitations.remove(inv)
            self.accepted.append(inv["repository"]["full_name"])
            name = inv["repository"]["full_name"].lower()
            if name in self.hidden:
                self.repos[name] = self.hidden.pop(name)
            return 204, None
        name = path.removeprefix("/repos/").lower()
        return (200, self.repos[name]) if name in self.repos else (404, None)

    def download(self, url, raw, token=None):
        self.downloads.append((url, token))
        if any(ref in url for ref in self.missing_refs):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO())
        with zipfile.ZipFile(raw, "w") as z:
            z.writestr("paper-abc123/main.tex", "\\documentclass{article}")
            z.writestr("paper-abc123/draft/intro.tex", "intro")
            z.writestr("paper-abc123/code/run.py", "print(1)")


def names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(z.namelist())


def test_public_repo_without_a_bot_account_downloads_the_public_archive(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, token=None)
    out = sources.fetch_github(LINK, tmp_path)
    assert names(out) == ["code/run.py", "draft/intro.tex", "main.tex"]
    assert gh.downloads == [("https://github.com/alice/paper/archive/HEAD.zip", None)]
    assert gh.api_calls == [], "no bot account, so GitHub's API must not be asked anything"


def test_public_repo_with_a_bot_account_sends_no_credentials(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, repos={"alice/paper": PUBLIC})
    out = sources.fetch_github(LINK, tmp_path)
    assert "main.tex" in names(out)
    assert [token for _, token in gh.downloads] == [None]
    assert gh.accepted == []


def test_private_repo_the_bot_account_can_see_is_downloaded_as_the_bot_account(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, repos={"alice/paper": PRIVATE})
    out = sources.fetch_github(LINK, tmp_path)
    assert "main.tex" in names(out)
    assert [token for _, token in gh.downloads] == [TOKEN]


def test_one_branch_and_folder_of_a_private_repo(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, repos={"alice/paper": PRIVATE})
    out = sources.fetch_github(sources.GitHubLink("alice", "paper", "dev", "draft"), tmp_path)
    assert names(out) == ["intro.tex"]
    (url, token), = gh.downloads
    assert url.endswith("/dev") and token == TOKEN


def test_repo_the_bot_account_cannot_see_raises_an_access_request_naming_the_account(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, login="review-bot")
    with pytest.raises(sources.AccessNeeded) as e:
        sources.fetch_github(LINK, tmp_path)
    text = str(e.value)
    assert "`review-bot`" in text and "`alice/paper`" in text
    assert "read access is enough" in text and "check the link" in text
    assert isinstance(e.value, sources.SourceError), "callers that only know SourceError still show it"
    assert gh.downloads == [] and list(tmp_path.iterdir()) == []


def test_pending_invitation_to_the_linked_repo_is_accepted_then_downloaded(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, invitations=[{"id": 7, "repository": {"full_name": "Alice/Paper"}}])
    gh.hidden["alice/paper"] = PRIVATE
    out = sources.fetch_github(LINK, tmp_path)
    assert "main.tex" in names(out)
    assert gh.accepted == ["Alice/Paper"]
    assert [token for _, token in gh.downloads] == [TOKEN]


def test_invitation_to_a_different_repo_is_not_accepted(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, invitations=[{"id": 7, "repository": {"full_name": "alice/paper-two"}},
                                              {"id": 8, "repository": {"full_name": "mallory/paper"}}])
    with pytest.raises(sources.AccessNeeded):
        sources.fetch_github(LINK, tmp_path)
    assert gh.accepted == [] and gh.downloads == []


def test_bot_accounts_own_private_repo_is_fetched_for_the_owner(monkeypatch, tmp_path):
    own = {"private": True, "owner": {"login": "Review-Bot"}}
    gh = FakeGitHub(monkeypatch, login="review-bot", repos={"review-bot/secret": own})
    out = sources.fetch_github(sources.GitHubLink("review-bot", "secret", None, None), tmp_path,
                               requester_is_owner=True)
    assert "main.tex" in names(out)
    assert [token for _, token in gh.downloads] == [TOKEN]


def test_bot_accounts_own_private_repo_looks_invisible_to_another_requester(monkeypatch, tmp_path):
    own = {"private": True, "owner": {"login": "Review-Bot"}}
    link = sources.GitHubLink("review-bot", "secret", None, None)
    gh = FakeGitHub(monkeypatch, login="review-bot", repos={"review-bot/secret": own})
    with pytest.raises(sources.AccessNeeded) as refused:
        sources.fetch_github(link, tmp_path)
    assert gh.downloads == []
    gh = FakeGitHub(monkeypatch, login="review-bot")          # the same link when no such repo exists
    with pytest.raises(sources.AccessNeeded) as missing:
        sources.fetch_github(link, tmp_path)
    assert str(refused.value) == str(missing.value), "a refusal must not reveal that the repo exists"


def test_bot_accounts_own_public_repo_is_fetched_for_anyone(monkeypatch, tmp_path):
    own = {"private": False, "owner": {"login": "review-bot"}}
    gh = FakeGitHub(monkeypatch, login="review-bot", repos={"review-bot/open": own})
    sources.fetch_github(sources.GitHubLink("review-bot", "open", None, None), tmp_path)
    assert [token for _, token in gh.downloads] == [None]


def test_rejected_credentials_give_a_clear_message(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, user_status=401, repos={"alice/paper": PUBLIC})
    with pytest.raises(sources.SourceError) as e:
        sources.fetch_github(LINK, tmp_path)
    assert not isinstance(e.value, sources.AccessNeeded)
    assert "rejected" in str(e.value) and "GITHUB_TOKEN" in str(e.value)
    assert TOKEN not in str(e.value) and gh.downloads == []


@pytest.mark.parametrize("repo", [PUBLIC, PRIVATE])
def test_wrong_branch_is_reported_as_a_branch_problem_not_an_access_problem(monkeypatch, tmp_path, repo):
    FakeGitHub(monkeypatch, repos={"alice/paper": repo}, missing_refs={"nope"})
    with pytest.raises(sources.SourceError) as e:
        sources.fetch_github(sources.GitHubLink("alice", "paper", "nope", None), tmp_path)
    assert not isinstance(e.value, sources.AccessNeeded)
    assert "branch" in str(e.value) and "`nope`" in str(e.value)
    assert "invite" not in str(e.value) and "Private repos" not in str(e.value)
    assert list(tmp_path.iterdir()) == [], "nothing is left on disk after a failed fetch"


def test_private_link_without_a_bot_account_gets_the_send_a_zip_reply(monkeypatch, tmp_path):
    FakeGitHub(monkeypatch, token=None, missing_refs={"alice/paper"})
    with pytest.raises(sources.SourceError) as e:
        sources.fetch_github(LINK, tmp_path)
    assert not isinstance(e.value, sources.AccessNeeded)
    assert "zip" in str(e.value)


def test_bot_account_name_is_looked_up_once(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, repos={"alice/paper": PUBLIC})
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        sources.fetch_github(LINK, tmp_path / name)
    assert gh.api_calls.count(("GET", "/user")) == 1


def test_unusable_archive_is_reported_and_nothing_is_left_on_disk(monkeypatch, tmp_path):
    gh = FakeGitHub(monkeypatch, repos={"alice/paper": PUBLIC})
    monkeypatch.setattr(sources, "_download", lambda url, raw, token=None: raw.write_bytes(b"<html>oops</html>"))
    with pytest.raises(sources.SourceError):
        sources.fetch_github(LINK, tmp_path)
    assert list(tmp_path.iterdir()) == [] and gh.accepted == []


def test_command_line_fetches_a_repo_link_as_the_owner(monkeypatch, capsys):
    import review
    asked = {}

    def fake_fetch(link, dest_dir, *, requester_is_owner=False):
        asked.update(label=link.label, owner=requester_is_owner, dest=dest_dir)
        raise sources.AccessNeeded(link, "review-bot")

    monkeypatch.setattr(review.sources, "fetch_github", fake_fetch)
    monkeypatch.setattr(review, "load_dotenv", lambda *a, **k: None)   # keep the real .env out of the tests
    monkeypatch.setattr(sys, "argv", ["review.py", "https://github.com/alice/paper/tree/dev/draft"])
    with pytest.raises(SystemExit):
        review.main()
    assert asked["label"] == "alice/paper@dev/draft" and asked["owner"] is True
    assert "`review-bot`" in capsys.readouterr().err
    assert not asked["dest"].exists(), "the download folder is removed when the fetch fails"


# ---------- the network going wrong ----------

@pytest.mark.parametrize("error", [TimeoutError("timed out"), ConnectionResetError("reset")])
def test_a_download_that_times_out_or_drops_is_a_source_error_and_leaves_no_file(monkeypatch, tmp_path, error):
    def stall(url, raw, token=None):
        raw.write_bytes(b"PK partial")
        raise error
    monkeypatch.setattr(sources, "_download", stall)
    with pytest.raises(sources.SourceError, match="couldn't reach GitHub"):
        sources.download_github(sources.find_github_link("https://github.com/alice/paper"), tmp_path, "tok")
    assert list(tmp_path.iterdir()) == []


def test_an_api_call_that_times_out_is_a_source_error_without_the_token(monkeypatch):
    class Stalled:
        def open(self, req, timeout=None):
            raise TimeoutError("timed out")
    monkeypatch.setattr(sources, "_opener", Stalled())
    with pytest.raises(sources.SourceError) as e:
        sources._api("GET", "/user", "secret-token")
    assert "couldn't reach GitHub" in str(e.value) and "secret-token" not in str(e.value)


# ---------- the commit that was fetched ----------

SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("comment, commit", [(SHA.encode(), SHA), (b"", None), (b"made by hand", None)])
def test_a_fetched_repository_tells_which_commit_it_is_when_github_says(monkeypatch, tmp_path, comment, commit):
    def download(url, raw, token=None):
        with zipfile.ZipFile(raw, "w") as z:                 # git puts the commit in the archive's comment
            z.writestr("paper-abc123/main.tex", "x")
            z.comment = comment
    monkeypatch.setattr(sources, "_download", download)
    out = sources.download_github(sources.find_github_link("https://github.com/alice/paper"), tmp_path)
    assert sources.fetched_commit(out) == commit


def test_a_paper_that_is_no_fetched_repository_tells_no_commit(tmp_path):
    (tmp_path / "p.pdf").write_bytes(b"%PDF-1.4")
    assert sources.fetched_commit(tmp_path / "p.pdf") is None
    assert sources.fetched_commit(tmp_path / "gone.zip") is None


class Refusing:
    """Stands in for the opener: GitHub answers every call with this HTTP error."""

    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def open(self, req, timeout=None):
        import email.message
        headers = email.message.Message()
        for name, value in self.headers.items():
            headers[name] = value
        raise urllib.error.HTTPError(req.full_url, self.status, "refused", headers, io.BytesIO(self.body))


@pytest.mark.parametrize("status, headers, body", [
    (403, {"x-ratelimit-remaining": "0"}, b'{"message": "Forbidden"}'),
    (403, {"x-ratelimit-remaining": "0"}, b""),
    (403, {"x-ratelimit-remaining": "4999"}, b'{"message": "API rate limit exceeded for user ID 1."}'),
    (403, {"retry-after": "60"}, b'{"message": "You have exceeded a secondary rate limit."}'),
    (429, {}, b'{"message": "You have exceeded a secondary rate limit."}')])
def test_an_answer_that_says_the_rate_limit_is_used_up_is_told_apart(monkeypatch, status, headers, body):
    monkeypatch.setattr(sources, "_opener", Refusing(status, headers, body))
    assert sources.rate_limited(*sources._api("GET", "/repos/alice/paper/commits/HEAD", "t"))


@pytest.mark.parametrize("status, headers, body", [
    (403, {"x-ratelimit-remaining": "4999"}, b'{"message": "Repository access blocked"}'),
    (403, {}, b"not json"), (404, {"x-ratelimit-remaining": "4999"}, b'{"message": "Not Found"}'),
    (404, {"x-ratelimit-remaining": "0"}, b'{"message": "Not Found"}')])
def test_any_other_refusal_is_not_a_rate_limit(monkeypatch, status, headers, body):
    monkeypatch.setattr(sources, "_opener", Refusing(status, headers, body))
    answer = sources._api("GET", "/repos/alice/paper/commits/HEAD", "t")
    assert answer[0] == status and not sources.rate_limited(*answer)


def _redirected(to: str):
    import urllib.request
    req = urllib.request.Request("https://api.github.com/repos/alice/paper/zipball",
                                 headers={"Authorization": "Bearer secret-token", "User-Agent": "x"})
    return sources._TokenStaysHome().redirect_request(req, None, 302, "Found", {}, to)


def test_the_token_is_not_passed_on_when_github_redirects_to_another_host():
    new = _redirected("https://codeload.github.com/alice/paper/legacy.zip/refs/heads/main?token=short")
    assert "secret-token" not in str(new.header_items()) and new.get_header("User-agent") == "x"
    assert "secret-token" not in str(_redirected("http://api.github.com/elsewhere").header_items())


def test_the_token_is_kept_for_a_redirect_on_the_same_host():
    assert _redirected("https://api.github.com/repositories/42/zipball").get_header("Authorization") \
        == "Bearer secret-token"


def test_an_archive_that_unpacks_too_large_is_refused_before_it_is_read(monkeypatch, tmp_path):
    raw = tmp_path / "repo-download.zip"
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("r-main/paper/main.tex", "x" * 5000)
    monkeypatch.setattr(sources, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(sources.SourceError, match="unpacked"):
        sources._repack(raw, sources.GitHubLink("u", "r", None, None), tmp_path)
    assert list(tmp_path.iterdir()) == []



# ---------- a branch name with slashes ----------

def with_branches(monkeypatch, *branches):
    """GitHub has these branches of alice/paper; returns the branches that were asked for."""
    asked = []

    def download(url, raw, token=None):
        ref = urllib.parse.unquote(url.rsplit("/", 1)[1].removesuffix(".zip"))
        asked.append(ref)
        if ref not in branches:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO())
        with zipfile.ZipFile(raw, "w") as z:
            z.writestr("paper-abc123/draft/main.tex", "x")
            z.writestr("paper-abc123/other.txt", "y")
    monkeypatch.setattr(sources, "_download", download)
    return asked


@pytest.mark.parametrize("token", [None, TOKEN])
@pytest.mark.parametrize("url, ref, subdir, files", [
    ("feature/x/draft", "feature/x", "draft", ["main.tex"]),
    ("feature/x", "feature/x", None, ["draft/main.tex", "other.txt"]),
    ("dev/draft", "dev", "draft", ["main.tex"])])
def test_a_link_to_a_branch_with_a_slash_finds_the_branch_and_the_folder(monkeypatch, tmp_path, token, url, ref,
                                                                         subdir, files):
    with_branches(monkeypatch, "feature/x", "dev")
    link = sources.find_github_link(f"https://github.com/alice/paper/tree/{url}")
    label = link.label
    assert names(sources.download_github(link, tmp_path, token, repo_exists=True)) == files
    assert (link.ref, link.subdir) == (ref, subdir), "whoever watches the paper needs the real branch"
    assert link.label == label


def test_a_link_whose_branch_is_not_found_in_any_reading_names_the_branch_and_asks_a_few_times_only(monkeypatch,
                                                                                                    tmp_path):
    asked = with_branches(monkeypatch)
    link = sources.find_github_link("https://github.com/alice/paper/tree/nope/a/b/c/d/e/f/g")
    with pytest.raises(sources.SourceError, match="no branch `nope`"):
        sources.download_github(link, tmp_path, repo_exists=True)
    assert len(asked) == sources.MAX_BRANCH_PARTS and list(tmp_path.iterdir()) == []


# ---------- the rate limit is not an access problem ----------

LIMITED = (403, {"message": "API rate limit exceeded for user ID 1."})


@pytest.mark.parametrize("answers", [{"/user": LIMITED}, {"/repos/alice/paper": LIMITED}])
def test_a_used_up_rate_limit_asks_to_try_later_and_not_for_an_invitation(monkeypatch, tmp_path, answers):
    FakeGitHub(monkeypatch)
    monkeypatch.setattr(sources, "_api", lambda method, path, token: answers.get(path, (200, {"login": "review-bot"})))
    with pytest.raises(sources.SourceError, match="Try again") as e:
        sources.fetch_github(LINK, tmp_path)
    assert not isinstance(e.value, sources.AccessNeeded) and "rejected" not in str(e.value)


def test_github_being_down_is_not_a_rejected_token(monkeypatch, tmp_path):
    FakeGitHub(monkeypatch, user_status=502)
    with pytest.raises(sources.SourceError, match="502") as e:
        sources.fetch_github(LINK, tmp_path)
    assert "rejected" not in str(e.value)
