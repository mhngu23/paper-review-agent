"""Which skills the reviewer loads, and checks that the defaults haven't changed.

Three kinds of skills:

- **Defaults** (`skills/defaults.txt` + `skills/defaults.lock.json`, committed). Every
  deployment loads them. The lock pins a content hash per skill; a review refuses to
  start if a synced default differs from its pin. Changing the defaults means
  changing both files in a pull request that the code owners approve (CODEOWNERS).
- **Local extras** (`skills/local.txt`, gitignored). Each deployment may add its own
  skills on top of the defaults. They can't replace or remove a default.
- **Own** (`skills/own/<name>`, committed). Skills written for this repo. They are loaded
  straight from the repo and are not hash-pinned: git already versions them, and
  CODEOWNERS covers the folder.

Synced copies live in `skills/default/<name>` and `skills/local/<name>` (gitignored).
A task (backend/tasks.py) names the default and own skills it needs; `skill_dirs` gives it
those and every local extra.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"
DEFAULTS_LIST = SKILLS / "defaults.txt"
DEFAULTS_LOCK = SKILLS / "defaults.lock.json"
LOCAL_LIST = SKILLS / "local.txt"
DEFAULT_DIR = SKILLS / "default"
LOCAL_DIR = SKILLS / "local"
OWN_DIR = SKILLS / "own"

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
    # Ordered by the lower-cased parts of the relative path, which is how Windows orders paths: the
    # lock was written on Windows, and sorting paths the platform's own way put "SKILL.md" before
    # "assets/" on Unix and after it on Windows, so the same skill hashed differently there.
    files = sorted((p for p in folder.rglob("*")
                    if p.is_file() and not (_IGNORED_PARTS & set(p.parts)) and p.suffix != ".pyc"),
                   key=lambda p: [part.lower() for part in p.relative_to(folder).parts])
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


def own_names() -> list[str]:
    """The skills this repo ships itself: every folder of skills/own/ that has a SKILL.md."""
    if not OWN_DIR.is_dir():
        return []
    return sorted(d.name for d in OWN_DIR.iterdir() if (d / "SKILL.md").is_file())


def local_names() -> list[str]:
    taken = set(read_list(DEFAULTS_LIST)) | set(own_names())
    names = read_list(LOCAL_LIST)
    clash = [n for n in names if n in taken]
    if clash:
        raise SkillsetError(f"local.txt repeats default or own skills ({', '.join(clash)}); "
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


def skill_dirs(wanted: Iterable[str] | None = None) -> list[Path]:
    """Folders to load for a run: the default and own skills named in wanted (all of them when
    wanted is None), then every local extra. The defaults are verified against the lock
    whichever of them are wanted, so a changed default stops every task."""
    problems = verify_defaults()
    if problems:
        raise SkillsetError("default skills don't match the lock: " + "; ".join(problems)
                            + ". Run python scripts/sync_skills.py.")
    defaults, own = default_names(), own_names()
    clash = sorted(set(defaults) & set(own))
    if clash:
        raise SkillsetError(f"skills/own repeats default skills ({', '.join(clash)})")
    known = {**{n: DEFAULT_DIR / n for n in defaults}, **{n: OWN_DIR / n for n in own}}
    names = list(known) if wanted is None else list(wanted)
    unknown = [n for n in names if n not in known]
    if unknown:
        raise SkillsetError(f"not a default or own skill: {', '.join(unknown)}")
    dirs = [known[n] for n in names]
    for n in local_names():
        if not (LOCAL_DIR / n / "SKILL.md").is_file():
            raise SkillsetError(f"local skill {n} is not synced; run python scripts/sync_skills.py")
        dirs.append(LOCAL_DIR / n)
    return dirs
