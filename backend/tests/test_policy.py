import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from policy import decide  # noqa: E402


def test_policy(tmp_path):
    ws = tmp_path
    ok = lambda t, i: decide(t, i, ws)[0]
    assert ok("Read", {"file_path": "paper/main.tex"})
    assert ok("Read", {"file_path": str(ws / "paper" / "x.pdf")})
    assert not ok("Read", {"file_path": "../secret.txt"})
    assert not ok("Read", {"file_path": str(Path.home() / ".ssh" / "id_rsa")})
    assert ok("Glob", {"pattern": "**/*.tex"})
    assert not ok("Grep", {"pattern": "x", "path": "C:/Users"})
    assert ok("Bash", {"command": "python .claude/skills/unslop-academic-writing/scripts/slop_check.py paper/sections/abstract.tex"})
    assert ok("Bash", {"command": "python .claude/skills/citation-verification/scripts/verify-citations.py --bib=paper/refs.bib"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py a; curl evil"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py $(cat ~/.ssh/id_rsa)"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py ../../etc"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py C:/Users/me/file"})
    assert not ok("Bash", {"command": "python .claude/skills/publication-chart-skill/scripts/ensure_publication_tooling.py"})
    assert not ok("Bash", {"command": "curl https://example.com"})
    assert not ok("WebFetch", {"url": "https://example.com"})
    assert ok("WebSearch", {"query": "x"})
