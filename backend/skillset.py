"""Which skills the reviewer loads, and checks that the defaults haven't changed.

Two kinds of skills:

- **Defaults** (`skills/defaults.txt` + `skills/defaults.lock.json`, committed). Every
  deployment loads them. The lock pins a content hash per skill; a review refuses to
  start if a synced default differs from its pin. Changing the defaults means
  changing both files in a pull request that the code owners approve (CODEOWNERS).
- **Local extras** (`skills/local.txt`, gitignored). Each deployment may add its own
  skills on top of the defaults. They can't replace or remove a default.

Synced copies live in `skills/default/<name>` and `skills/local/<name>` (gitignored).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"
DEFAULTS_LIST = SKILLS / "defaults.txt"
DEFAULTS_LOCK = SKILLS / "defaults.lock.json"
LOCAL_LIST = SKILLS / "local.txt"
DEFAULT_DIR = SKILLS / "default"
LOCAL_DIR = SKILLS / "local"

_IGNORED_PARTS = {"__pycache__", ".git", ".DS_Store"}


class SkillsetError(RuntimeError):
    pass


def read_list(path: Path) -> list[str]:
    if not path.is_file():
        return []
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(line)
    return names


def tree_hash(folder: Path) -> str:
    """sha256 over (relative path, content) of every file, with CRLF normalized to LF
    so the same skill hashes the same on Windows and Unix."""
    h = hashlib.sha256()
    files = sorted(p for p in folder.rglob("*")
                   if p.is_file() and not (_IGNORED_PARTS & set(p.parts)) and p.suffix != ".pyc")
    for p in files:
        data = p.read_bytes().replace(b"\r\n", b"\n")
        h.update(p.relative_to(folder).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()


def load_lock() -> dict[str, str]:
    if not DEFAULTS_LOCK.is_file():
        raise SkillsetError(f"{DEFAULTS_LOCK.name} is missing")
    return json.loads(DEFAULTS_LOCK.read_text(encoding="utf-8"))["skills"]


def default_names() -> list[str]:
    names = read_list(DEFAULTS_LIST)
    lock = load_lock()
    if sorted(names) != sorted(lock):
        raise SkillsetError("skills/defaults.txt and skills/defaults.lock.json list different skills")
    return names


def local_names() -> list[str]:
    defaults = set(read_list(DEFAULTS_LIST))
    names = read_list(LOCAL_LIST)
    clash = [n for n in names if n in defaults]
    if clash:
        raise SkillsetError(f"local.txt repeats default skills ({', '.join(clash)}); "
                            "local skills add to the defaults, they can't replace them")
    return names


def verify_defaults(root: Path | None = None) -> list[str]:
    """Return a list of problems; empty means every default is present and matches its pin."""
    root = root or DEFAULT_DIR
    problems = []
    for name, pinned in load_lock().items():
        folder = root / name
        if not (folder / "SKILL.md").is_file():
            problems.append(f"{name}: not synced")
        elif tree_hash(folder) != pinned:
            problems.append(f"{name}: differs from the pinned version")
    return problems


def skill_dirs() -> list[Path]:
    """Folders to load for a review: verified defaults, then local extras."""
    problems = verify_defaults()
    if problems:
        raise SkillsetError("default skills don't match the lock: " + "; ".join(problems)
                            + ". Run python scripts/sync_skills.py.")
    dirs = [DEFAULT_DIR / n for n in default_names()]
    for n in local_names():
        if not (LOCAL_DIR / n / "SKILL.md").is_file():
            raise SkillsetError(f"local skill {n} is not synced; run python scripts/sync_skills.py")
        dirs.append(LOCAL_DIR / n)
    return dirs
