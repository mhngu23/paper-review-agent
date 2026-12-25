import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skillset as ss  # noqa: E402


def _skill(root: Path, name: str, body="# skill\n") -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(body, encoding="utf-8", newline="")
    return d


@pytest.fixture
def repo(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    skills.mkdir()
    for attr, rel in [("SKILLS", ""), ("DEFAULTS_LIST", "defaults.txt"), ("DEFAULTS_LOCK", "defaults.lock.json"),
                      ("LOCAL_LIST", "local.txt"), ("DEFAULT_DIR", "default"), ("LOCAL_DIR", "local"),
                      ("OWN_DIR", "own")]:
        monkeypatch.setattr(ss, attr, skills / rel if rel else skills)
    d = _skill(skills / "default", "alpha")
    (skills / "defaults.txt").write_text("# comment\nalpha\n")
    (skills / "defaults.lock.json").write_text(json.dumps({"skills": {"alpha": ss.tree_hash(d)}}))
    return skills


def test_hash_ignores_line_endings(tmp_path):
    a = _skill(tmp_path / "a", "s", "x\r\ny\r\n")
    b = _skill(tmp_path / "b", "s", "x\ny\n")
    assert ss.tree_hash(a) == ss.tree_hash(b)


def test_defaults_verified(repo):
    assert ss.verify_defaults() == []
    assert [p.name for p in ss.skill_dirs()] == ["alpha"]


def test_changed_default_blocks_reviews(repo):
    (repo / "default" / "alpha" / "SKILL.md").write_text("# tampered\n")
    assert ss.verify_defaults() == ["alpha: differs from the pinned version"]
    with pytest.raises(ss.SkillsetError):
        ss.skill_dirs()


def test_list_and_lock_must_agree(repo):
    (repo / "defaults.txt").write_text("alpha\nbeta\n")
    with pytest.raises(ss.SkillsetError):
        ss.default_names()


def test_local_extras_added_not_replacing(repo):
    _skill(repo / "local", "extra")
    (repo / "local.txt").write_text("extra\n")
    assert [p.name for p in ss.skill_dirs()] == ["alpha", "extra"]
    (repo / "local.txt").write_text("alpha\n")
    with pytest.raises(ss.SkillsetError):
        ss.local_names()


def test_real_repo_lock_matches_list():
    names = ss.read_list(ss.DEFAULTS_LIST)
    assert sorted(names) == sorted(ss.load_lock())


def test_own_skills_are_loaded_from_the_repo_without_a_pin(repo):
    _skill(repo / "own", "ours")
    assert ss.own_names() == ["ours"]
    assert [p.name for p in ss.skill_dirs()] == ["alpha", "ours"]
    (repo / "own" / "ours" / "SKILL.md").write_text("# edited in a commit\n")
    assert [p.parent.name for p in ss.skill_dirs()] == ["default", "own"]     # git versions it, no hash check


def test_a_task_gets_only_the_skills_it_names_plus_local_extras(repo):
    _skill(repo / "own", "ours")
    _skill(repo / "local", "extra")
    (repo / "local.txt").write_text("extra\n")
    assert [p.name for p in ss.skill_dirs(["ours"])] == ["ours", "extra"]
    assert [p.name for p in ss.skill_dirs(["alpha"])] == ["alpha", "extra"]
    with pytest.raises(ss.SkillsetError):
        ss.skill_dirs(["nowhere"])


def test_a_changed_default_blocks_a_task_that_does_not_even_load_it(repo):
    _skill(repo / "own", "ours")
    (repo / "default" / "alpha" / "SKILL.md").write_text("# tampered\n")
    with pytest.raises(ss.SkillsetError):
        ss.skill_dirs(["ours"])


def test_a_default_or_local_skill_may_not_take_the_name_of_an_own_skill(repo):
    _skill(repo / "own", "ours")
    (repo / "local.txt").write_text("ours\n")
    with pytest.raises(ss.SkillsetError):
        ss.local_names()
    (repo / "local.txt").write_text("")
    _skill(repo / "own", "alpha")
    with pytest.raises(ss.SkillsetError):
        ss.skill_dirs()


def test_real_repo_default_set_is_the_agreed_one():
    assert sorted(ss.read_list(ss.DEFAULTS_LIST)) == [
        "abstract-and-title", "bibtex-hygiene", "kalaris-citation-verification",
        "peer-review", "scientific-critical-thinking", "unslop-academic-writing"]
    assert ss.own_names() == ["citation-lookup", "claim-audit", "paper-summary"]
    head = (ss.OWN_DIR / "paper-summary" / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
    assert "name: paper-summary" in head and "license: MIT" in head and "description:" in head


def test_a_workspace_holds_only_the_skills_of_its_task(repo, tmp_path):
    import review
    _skill(repo / "own", "paper-summary")
    paper = tmp_path / "p.pdf"
    paper.write_bytes(b"%PDF-1.4 test")
    ws = tmp_path / "ws"
    ws.mkdir()
    where = review.prepare_workspace(paper, ws, "summarize")
    assert [p.name for p in (ws / ".claude" / "skills").iterdir()] == ["paper-summary"]
    assert where == "PDF at ./paper/p.pdf" and (ws / "scratch").is_dir()


def test_a_skill_hashes_the_same_whatever_way_the_system_orders_file_names(tmp_path):
    """Windows orders "assets" before "SKILL.md", Unix the other way round. The pin of a skill was
    made on one system and is checked on the other, so the hash follows one fixed order."""
    import hashlib
    skill = tmp_path / "skill"
    (skill / "assets").mkdir(parents=True)
    (skill / "SKILL.md").write_text("# a skill\n", encoding="utf-8")
    (skill / "assets" / "a.txt").write_text("a\n", encoding="utf-8")
    (skill / "Zeta.md").write_text("z\n", encoding="utf-8")
    expected = hashlib.sha256()
    for name, data in (("assets/a.txt", b"a\n"), ("SKILL.md", b"# a skill\n"), ("Zeta.md", b"z\n")):
        expected.update(name.encode() + b"\0")
        expected.update(hashlib.sha256(data).digest())
    assert ss.tree_hash(skill) == expected.hexdigest()


def test_the_bundled_default_skills_match_their_pins():
    """The real lock against the real bundled copies: this is what every task checks before it starts."""
    lock = ss.load_lock()
    assert {name: ss.tree_hash(ss.DEFAULT_DIR / name) for name in lock} == lock
