"""Turn what a user sends into a paper file the reviewer can read.

- GitHub links (public repos): download the repo archive as a .zip.
- Word .docx: convert to Markdown with numbered paragraphs and extract embedded images,
  because Claude can't read .docx directly.
- Overleaf links can't be downloaded by a bot (no public download URL; Git access needs
  the owner's Overleaf token), so they're recognized and answered with instructions.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024

_GITHUB = re.compile(
    r"https?://(?:www\.)?github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?"
    r"(?:/tree/(?P<ref>[^/\s?#]+)(?:/(?P<sub>[^\s?#<>()]*))?)?/?(?=[\s?#>)]|$)"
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


def find_github_link(text: str) -> GitHubLink | None:
    m = _GITHUB.search(text or "")
    if not m:
        return None
    sub = (m["sub"] or "").strip("/") or None
    return GitHubLink(m["owner"], m["repo"], m["ref"], sub)


def has_overleaf_link(text: str) -> bool:
    return bool(_OVERLEAF.search(text or ""))


def download_github(link: GitHubLink, dest_dir: Path) -> Path:
    """Download a public repo (optionally one folder of it) as a zip in dest_dir."""
    url = f"https://github.com/{link.owner}/{link.repo}/archive/{link.ref or 'HEAD'}.zip"
    raw = dest_dir / "repo-download.zip"
    req = urllib.request.Request(url, headers={"User-Agent": "paper-review-agent"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, raw.open("wb") as out:
            total = 0
            while chunk := resp.read(1 << 16):
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise SourceError(f"The repo archive is over {MAX_DOWNLOAD_BYTES // (1 << 20)} MB. "
                                      "Send a zip of just the paper folder instead.")
                out.write(chunk)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise SourceError(f"I couldn't find `{link.label}`. Private repos aren't supported: "
                              "download the repo as a zip and send that instead.") from None
        raise SourceError(f"GitHub returned an error ({e.code}) for `{link.label}`.") from None
    except urllib.error.URLError as e:
        raise SourceError(f"I couldn't reach GitHub: {e.reason}") from None

    out_zip = dest_dir / f"{link.repo}.zip"
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as dst:
        names = src.namelist()
        top = names[0].split("/", 1)[0] + "/" if names else ""
        prefix = top + (link.subdir.rstrip("/") + "/" if link.subdir else "")
        kept = 0
        for info in src.infolist():
            if info.is_dir() or not info.filename.startswith(prefix):
                continue
            rel = info.filename[len(prefix):]
            if rel:
                dst.writestr(rel, src.read(info))
                kept += 1
    raw.unlink()
    if kept == 0:
        raise SourceError(f"`{link.label}` has no files" + (" in that folder." if link.subdir else "."))
    return out_zip


def convert_docx(docx_path: Path, out_dir: Path) -> Path:
    """Write <name>.md (numbered paragraphs, tables) and media/ images; return the .md path."""
    import docx  # python-docx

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
