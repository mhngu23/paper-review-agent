"""Check the reviewer's skills, and copy a deployment's local extras.

  python scripts/sync_skills.py                 verify the bundled defaults, copy local extras
  python scripts/sync_skills.py --refresh       maintainers: re-copy the defaults from --source
  python scripts/sync_skills.py --update-lock   maintainers: --refresh, then re-pin the defaults

The default skills are bundled in skills/default/ (third-party, MIT; credits in
skills/THIRD_PARTY_NOTICES.md), listed in skills/defaults.txt and pinned in
skills/defaults.lock.json. If a bundled skill differs from its pin, this fails and the bot
refuses to run: it only runs the agreed versions. To change the defaults, edit defaults.txt,
run --update-lock, and open a pull request; CODEOWNERS must approve it.

Local extras: list skill folder names in skills/local.txt (gitignored). They are copied from
--source (default ~/.claude/skills) into skills/local/.
This repo's own skills (skills/own/) are committed and loaded from there: nothing is
copied for them and they are not pinned.

The source folder is only read.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import skillset as ss  # noqa: E402


def copy_skill(src_root: Path, name: str, dst_root: Path) -> bool:
    src = src_root / name
    if not (src / "SKILL.md").is_file():
        return False
    dst = dst_root / name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=Path.home() / ".claude" / "skills")
    parser.add_argument("--refresh", action="store_true",
                        help="re-copy the default skills from --source over the bundled copies")
    parser.add_argument("--update-lock", action="store_true",
                        help="--refresh, then re-pin the defaults (needs code-owner review)")
    args = parser.parse_args()
    refresh = args.refresh or args.update_lock

    defaults = ss.read_list(ss.DEFAULTS_LIST)
    own = ss.own_names()
    clash = sorted(set(defaults) & set(own))
    if clash:
        print(f"error: skills/own repeats default skills ({', '.join(clash)})", file=sys.stderr)
        return 1
    missing = []
    ss.DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
    if refresh:
        for name in defaults:
            if not copy_skill(args.source, name, ss.DEFAULT_DIR):
                missing.append(name)
        # drop bundled defaults that are no longer listed
        for stale in ss.DEFAULT_DIR.iterdir():
            if stale.is_dir() and stale.name not in defaults:
                shutil.rmtree(stale)
        if missing:
            print(f"missing in {args.source}: {', '.join(missing)}", file=sys.stderr)
            return 1

    if args.update_lock:
        lock = {"note": "Pinned default skills. Changes need code-owner approval; see skills/README.md.",
                "skills": {n: ss.tree_hash(ss.DEFAULT_DIR / n) for n in defaults}}
        ss.DEFAULTS_LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        print(f"re-pinned {len(defaults)} default skills in {ss.DEFAULTS_LOCK.name}. "
              "Commit it in a pull request for code-owner review.")

    try:
        problems = ss.verify_defaults()
        local = ss.local_names()
    except ss.SkillsetError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if problems:
        print("Default skills differ from the agreed versions:\n  " + "\n  ".join(problems)
              + "\nThe bot won't run with changed defaults. Restore those skills to the pinned "
                "versions, or propose a change to the defaults (see skills/README.md).", file=sys.stderr)
        return 1
    print(f"defaults OK: {len(defaults)} skills match the lock")
    if own:
        print(f"own skills (from skills/own, not pinned): {', '.join(own)}")

    ss.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    for stale in ss.LOCAL_DIR.iterdir():
        if stale.is_dir() and stale.name not in local:
            shutil.rmtree(stale)
    bad = [n for n in local if not copy_skill(args.source, n, ss.LOCAL_DIR)]
    if bad:
        print(f"local skills missing in {args.source}: {', '.join(bad)}", file=sys.stderr)
        return 1
    if local:
        print(f"local extras: {', '.join(local)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
