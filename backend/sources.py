"""Turn what a user sends into a paper file the reviewer can read.

- GitHub links: download the repo archive as a .zip. Public repos need nothing. Private
  repos are read as the bot account (GITHUB_TOKEN, else the GitHub CLI login); if that
  account can't see the repo, the requester is asked to invite it.
- Word .docx: convert to Markdown with numbered paragraphs and extract embedded images,
  because Claude can't read .docx directly.
- Overleaf links can't be downloaded by a bot (no public download URL; Git access needs
  the owner's Overleaf token), so they're recognized and answered with instructions.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
MAX_UNPACKED_BYTES = 100 * 1024 * 1024   # same limits the reviewer applies to an uploaded zip
MAX_UNPACKED_FILES = 2000

_GITHUB = re.compile(
    r"https?://(?:www\.)?github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?"
    r"(?:/tree/(?P<ref>[^/\s?#<>()]+?)(?:/(?P<sub>[^\s?#<>()]*?))?)?/?(?=[.,;:!]*(?:[\s?#>)]|$))"
)
_OVERLEAF = re.compile(r"https?://(?:www\.)?overleaf\.com/(?:read|project|\d+)[^\s>)]*")

OVERLEAF_HELP = (
    "I can't open Overleaf links directly: Overleaf has no download link a bot can use. "
    "In Overleaf, click **Menu → Download → Source**, then send me that .zip. "
    "(If your project is synced to GitHub, you can send the GitHub link instead.)"
)


class SourceError(Exception):
    """A user-facing reason the input couldn't be fetched or converted."""


@dataclass
class GitHubLink:
    owner: str
    repo: str
    ref: str | None
    subdir: str | None

    @property
    def label(self) -> str:
        s = f"{self.owner}/{self.repo}"
        if self.ref:
            s += f"@{self.ref}"
        if self.subdir:
            s += f"/{self.subdir}"
        return s


def _decoded(part: str) -> str:
    """A part of a link's path as it is named in the repository ("my%20paper" is "my paper"). Left as
    it is when it would hold a character that has no place in a message that names the link."""
    plain = urllib.parse.unquote(part)
    return plain if plain.isprintable() and not set(plain) & set("`<>") else part


def find_github_link(text: str) -> GitHubLink | None:
    m = _GITHUB.search(text or "")
    if not m:
        return None
    sub = _decoded(m["sub"] or "").strip("/") or None
    return GitHubLink(m["owner"], m["repo"], _decoded(m["ref"]) if m["ref"] else None, sub)


def without_github_link(text: str | None) -> str | None:
    """text without its first GitHub link (the one find_github_link returns), so the link is
    not read as part of a note. Words and punctuation around the link stay; None if nothing is left."""
    text = text or ""
    m = _GITHUB.search(text)
    if m:
        start, end = m.span()
        end += len(re.match(r"(?:[?#][^\s<>()]*)?", text[end:])[0])   # ?query and #fragment
        if text[:start].endswith("<") and text[end:].startswith(">"):   # <link>: no preview on Discord
            start, end = start - 1, end + 1
        text = text[:start] + " " + text[end:]
    text = re.sub(r"\s+([.,;:!?])", r"\1", " ".join(text.split()))
    return text.lstrip(".,;:!? ") or None


def has_overleaf_link(text: str) -> bool:
    return bool(_OVERLEAF.search(text or ""))


_COMMIT = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}")


def fetched_commit(paper: Path) -> str | None:
    """The commit of a repository that `fetch_github` or `download_github` returned, when
    GitHub's archive named it; None when it did not, and for any other paper."""
    try:
        with zipfile.ZipFile(paper) as archive:
            comment = archive.comment
    except (OSError, zipfile.BadZipFile):
        return None
    return comment.decode("ascii") if _COMMIT.fullmatch(comment) else None


def _repack(raw: Path, link: GitHubLink, dest_dir: Path) -> Path:
    """Rewrite GitHub's archive without its top folder, keeping only link.subdir if given. The
    commit the archive was made from, which git writes as the archive's comment, is kept as the
    comment of the new one (`fetched_commit` reads it)."""
    out_zip = dest_dir / f"{link.repo}.zip"
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as dst:
        if _COMMIT.fullmatch(src.comment):
            dst.comment = src.comment
        names = src.namelist()
        top = names[0].split("/", 1)[0] + "/" if names else ""
        prefix = top + (link.subdir.rstrip("/") + "/" if link.subdir else "")
        wanted = [i for i in src.infolist()
                  if not i.is_dir() and i.filename.startswith(prefix) and i.filename[len(prefix):]]
        if sum(i.file_size for i in wanted) > MAX_UNPACKED_BYTES:   # before reading any of it
            too_big = True
        else:
            too_big = False
            for info in wanted:
                dst.writestr(info.filename[len(prefix):], src.read(info))
        kept = len(wanted)
    raw.unlink()
    if too_big:
        out_zip.unlink()
        raise SourceError(f"`{link.label}` is over {MAX_UNPACKED_BYTES // (1 << 20)} MB unpacked. "
                          "Send a link to just the paper folder, or a zip of it.")
    if kept == 0:
        out_zip.unlink()
        raise SourceError(f"`{link.label}` has no files" + (" in that folder." if link.subdir else "."))
    return out_zip


class _TokenStaysHome(urllib.request.HTTPRedirectHandler):
    """Follows redirects, but never passes the bot account's token on to another host (GitHub
    redirects an archive download to a second host, with a short-lived key in the address) or
    over plain http."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old_url, new_url = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
            if new_url.scheme != "https" or new_url.hostname != old_url.hostname:
                for name in [h for h in new.headers if h.lower() == "authorization"]:
                    del new.headers[name]
        return new


_opener = urllib.request.build_opener(_TokenStaysHome)


def _download(url: str, raw: Path, token: str | None = None) -> None:
    """Stream url into raw, refusing archives over MAX_DOWNLOAD_BYTES. Raises HTTPError/URLError."""
    headers = {"User-Agent": "paper-review-agent"}
    if token:
        headers |= {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    req = urllib.request.Request(url, headers=headers)
    with _opener.open(req, timeout=60) as resp, raw.open("wb") as out:
        total = 0
        while chunk := resp.read(1 << 16):
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                raise SourceError(f"The repo archive is over {MAX_DOWNLOAD_BYTES // (1 << 20)} MB. "
                                  "Send a zip of just the paper folder instead.")
            out.write(chunk)


MAX_BRANCH_PARTS = 5         # of a branch name with slashes: each one tried is a request


def _readings(link: GitHubLink) -> list[GitHubLink]:
    """The ways a link can be read. In .../tree/feature/x/paper the branch may be `feature`,
    `feature/x` or `feature/x/paper`: the address does not say. The shortest branch comes first;
    git allows no two of them side by side."""
    parts = link.subdir.split("/") if link.ref and link.subdir else []
    return [link] + [GitHubLink(link.owner, link.repo, "/".join([link.ref, *parts[:n]]), "/".join(parts[n:]) or None)
                     for n in range(1, min(len(parts), MAX_BRANCH_PARTS - 1) + 1)]


def _archive(link: GitHubLink, raw: Path, token: str | None) -> None:
    """Download the archive of the link's branch to raw. When GitHub has no such branch, the next
    reading of the link is tried (`_readings`), and the link is set to the one that was found, so
    its branch is right for whoever holds it. Raises what `_download` raises; for a branch that
    is not found in any reading, the 404 of the first."""
    missing = None
    for reading in _readings(link):
        ref = urllib.parse.quote(reading.ref or "HEAD", safe="")
        if token:
            url = f"{API}/repos/{link.owner}/{link.repo}/zipball" + (f"/{ref}" if reading.ref else "")
        else:
            url = f"https://github.com/{link.owner}/{link.repo}/archive/{ref}.zip"
        try:
            _download(url, raw, token)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            missing = missing or e
            continue
        link.ref, link.subdir = reading.ref, reading.subdir
        return
    raise missing


def download_github(link: GitHubLink, dest_dir: Path, token: str | None = None, *,
                    repo_exists: bool = False) -> Path:
    """Download a repo (optionally one folder of it) as a zip in dest_dir.

    Without a token this only works for public repos. With one, it goes through the
    GitHub API as the bot account. repo_exists: the caller already saw the repo, so a
    404 can only mean the branch is wrong. A branch name with slashes is told apart from the
    folder after it, and set on link (`_archive`)."""
    raw = dest_dir / "repo-download.zip"
    try:
        _archive(link, raw, token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            if repo_exists and link.ref:
                raise SourceError(f"`{link.owner}/{link.repo}` has no branch `{link.ref}`. "
                                  "Check the branch name in the link.") from None
            what = f"`{link.label}`" + (" (check the branch name too)" if link.ref else "")
            if token or repo_exists:
                raise SourceError(f"I couldn't find {what}.") from None
            raise SourceError(f"I couldn't find {what}. Private repos aren't set up on this bot: "
                              "download the repo as a zip and send that instead.") from None
        raise SourceError(f"GitHub returned an error ({e.code}) for `{link.label}`.") from None
    except urllib.error.URLError as e:
        raw.unlink(missing_ok=True)
        raise SourceError(f"I couldn't reach GitHub: {e.reason}") from None
    except (OSError, http.client.HTTPException) as e:   # a timeout or a dropped connection mid-download
        raw.unlink(missing_ok=True)
        raise SourceError(f"I couldn't reach GitHub: {type(e).__name__}") from None
    except SourceError:
        raw.unlink(missing_ok=True)
        raise
    try:
        return _repack(raw, link, dest_dir)
    except zipfile.BadZipFile:
        raw.unlink(missing_ok=True)
        raise SourceError(f"GitHub didn't return a usable archive for `{link.label}`.") from None


# ---------- private repos: the bot account ----------

API = "https://api.github.com"
_GH_FALLBACK = Path(r"C:\Program Files\GitHub CLI\gh.exe")
_login_cache: dict[str, str] = {}


class AccessNeeded(SourceError):
    """The bot account can't see the repo: it is private (invite the account) or the link is wrong."""

    def __init__(self, link: GitHubLink, account: str):
        self.link, self.account = link, account
        super().__init__(
            f"I can't see `{link.owner}/{link.repo}`. If it's private, invite `{account}` as a collaborator "
            f"(on GitHub: Settings → Collaborators → Add people, read access is enough), then send the link "
            f"again or just tell me it's done. If it's public, check the link for a typo.")

    @property
    def still(self) -> str:
        """What to say when the requester said the invitation was done and the repository still
        cannot be seen: not the access request again, but that, and the one thing to check."""
        return (f"I still can't see `{self.link.owner}/{self.link.repo}`. Check that the invitation went to "
                f"`{self.account}`. If the repository is public, the link may have a typo.")


def github_token() -> str | None:
    """GITHUB_TOKEN from the environment, else the GitHub CLI's login if there is one."""
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        return token
    gh = shutil.which("gh") or (str(_GH_FALLBACK) if _GH_FALLBACK.is_file() else None)
    if not gh:
        return None
    try:
        out = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def _api(method: str, path: str, token: str) -> tuple[int, object]:
    """One GitHub API call; returns (status, parsed JSON or None). Raises SourceError if unreachable.
    For a refusal the JSON is GitHub's error object, when it sent one, with "rate_limited": True
    added when the answer's headers say the quota is used up (see `rate_limited`)."""
    req = urllib.request.Request(API + path, method=method, headers={
        "User-Agent": "paper-review-agent", "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with _opener.open(req, timeout=30) as resp:
            body = resp.read()
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as e:
        return e.code, _error_body(e)
    except urllib.error.URLError as e:
        raise SourceError(f"I couldn't reach GitHub: {e.reason}") from None
    except (OSError, http.client.HTTPException, ValueError) as e:   # timeout mid-read, dropped connection, bad JSON
        raise SourceError(f"I couldn't reach GitHub: {type(e).__name__}") from None


def _error_body(e: urllib.error.HTTPError) -> dict | None:
    """What GitHub said with a refusal: its error object, if it sent one, marked when the
    headers say the rate limit is used up. None when there is nothing to tell."""
    try:
        body = json.loads(e.read() or b"null")
    except (OSError, http.client.HTTPException, ValueError):
        body = None
    body = body if isinstance(body, dict) else {}
    headers = e.headers or {}
    if e.code in _RATE_LIMIT_STATUS and (headers.get("x-ratelimit-remaining") == "0" or headers.get("retry-after")):
        body["rate_limited"] = True
    return body or None


_RATE_LIMIT_STATUS = (403, 429)     # GitHub answers with either when a rate limit is used up


def rate_limited(status: int, body: object) -> bool:
    """True if an answer of `_api` says a rate limit is used up, and not that the bot account may
    not see something: GitHub uses 403 for both. It is one when the remaining quota was 0, a
    wait was asked for, or the error message names a rate limit."""
    if status not in _RATE_LIMIT_STATUS or not isinstance(body, dict):
        return False
    return body.get("rate_limited") is True or "rate limit" in str(body.get("message") or "").lower()


BUSY = "GitHub is limiting how often I can ask it right now, so I can't open repos. Try again in an hour."


def bot_account(token: str) -> str:
    """The login name of the account the token belongs to."""
    if token not in _login_cache:
        status, body = _api("GET", "/user", token)
        if rate_limited(status, body):
            raise SourceError(BUSY)
        if status != 401 and (status != 200 or not isinstance(body, dict) or not body.get("login")):
            raise SourceError(f"GitHub returned an error ({status}), so I can't open repos right now. "
                              "Try again in a few minutes.")
        if status == 401:
            raise SourceError("GitHub rejected the bot's token, so I can't open repos right now. "
                              "The bot's owner needs to renew GITHUB_TOKEN (or run `gh auth login`).")
        _login_cache[token] = body["login"]
    return _login_cache[token]


def _accept_invitation(link: GitHubLink, token: str) -> bool:
    """Accept a pending collaborator invitation for exactly this repo, if there is one."""
    status, invites = _api("GET", "/user/repository_invitations?per_page=100", token)
    if status != 200 or not isinstance(invites, list):
        return False
    wanted = f"{link.owner}/{link.repo}".lower()
    for inv in invites:
        if ((inv.get("repository") or {}).get("full_name") or "").lower() == wanted:
            status, _ = _api("PATCH", f"/user/repository_invitations/{inv['id']}", token)
            return status in (200, 204)
    return False


def fetch_github(link: GitHubLink, dest_dir: Path, *, requester_is_owner: bool = False) -> Path:
    """Download a public or private repo as a zip in dest_dir, acting as the bot account.

    Raises AccessNeeded when the bot account can't see the repo. A pending invitation to
    that one repo is accepted on the way; no other invitation is ever touched. A private
    repo that belongs to the bot account itself is only fetched for the bot's owner, so
    other requesters can't use the bot to read the owner's own repos.
    """
    token = github_token()
    if not token:
        return download_github(link, dest_dir)
    account = bot_account(token)
    path = f"/repos/{link.owner}/{link.repo}"
    status, repo = _api("GET", path, token)
    if status == 404 and _accept_invitation(link, token):
        status, repo = _api("GET", path, token)
    if rate_limited(status, repo):
        raise SourceError(BUSY)
    if status in (403, 404, 451) or (status == 200 and not isinstance(repo, dict)):
        raise AccessNeeded(link, account)
    if status != 200:
        raise SourceError(f"GitHub returned an error ({status}) for `{link.label}`.")
    if repo.get("private"):
        own = ((repo.get("owner") or {}).get("login") or "").lower() == account.lower()
        if own and not requester_is_owner:
            raise AccessNeeded(link, account)
        return download_github(link, dest_dir, token, repo_exists=True)
    return download_github(link, dest_dir, repo_exists=True)   # public: no credentials sent


def _check_unpacked_size(docx_path: Path) -> None:
    """Refuse a Word file (a zip) that unpacks too large or is encrypted, before any of it is read."""
    try:
        with zipfile.ZipFile(docx_path) as z:
            infos = z.infolist()
    except (OSError, zipfile.BadZipFile):
        return                          # not a Word document: said when it is opened
    if any(info.flag_bits & 0x1 for info in infos):
        raise SourceError(f"`{docx_path.name}` is protected with a password. Send it without one.")
    if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES or len(infos) > MAX_UNPACKED_FILES:
        raise SourceError(f"`{docx_path.name}` is too large unpacked (the limit is "
                          f"{MAX_UNPACKED_BYTES // (1 << 20)} MB and {MAX_UNPACKED_FILES} files inside it). "
                          "Send it as a PDF instead.")


def convert_docx(docx_path: Path, out_dir: Path) -> Path:
    """Write <name>.md (numbered paragraphs, tables) and media/ images; return the .md path."""
    import docx  # python-docx

    _check_unpacked_size(docx_path)
    try:
        document = docx.Document(str(docx_path))
    except Exception as e:  # corrupt file, or not really a .docx
        raise SourceError(f"I couldn't open `{docx_path.name}` as a Word document ({type(e).__name__}).") from None

    lines = [f"<!-- Converted from {docx_path.name}. Paragraphs are numbered [P1], [P2], ... "
             "for reference; tables follow the text. Images are in ./media/. -->", ""]
    n = 0
    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        n += 1
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading"):
            level = "".join(ch for ch in style if ch.isdigit()) or "1"
            lines.append(f"{'#' * min(int(level), 6)} {text}  [P{n}]")
        elif style == "title":
            lines.append(f"# {text}  [P{n}]")
        else:
            lines.append(f"[P{n}] {text}")
        lines.append("")
    for t_index, table in enumerate(document.tables, 1):
        lines.append(f"### Table {t_index} (as found in the document)")
        for r_index, row in enumerate(table.rows):
            cells = [c.text.strip().replace("|", "\\|").replace("\n", " ") for c in row.cells]
            lines.append("| " + " | ".join(cells) + " |")
            if r_index == 0:
                lines.append("|" + "---|" * len(cells))
        lines.append("")

    media_dir = out_dir / "media"
    with zipfile.ZipFile(docx_path) as z:
        for name in z.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                media_dir.mkdir(exist_ok=True)
                (media_dir / Path(name).name).write_bytes(z.read(name))

    md = out_dir / (docx_path.stem + ".md")
    md.write_text("\n".join(lines), encoding="utf-8")
    return md
