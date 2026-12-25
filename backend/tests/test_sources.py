import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402


def test_github_links():
    l = sources.find_github_link("@bot please review https://github.com/user/my-paper")
    assert (l.owner, l.repo, l.ref, l.subdir) == ("user", "my-paper", None, None)
    l = sources.find_github_link("<https://github.com/u/r/tree/dev/paper/latex>")
    assert (l.ref, l.subdir) == ("dev", "paper/latex")
    l = sources.find_github_link("https://github.com/u/r.git")
    assert l.repo == "r"
    assert sources.find_github_link("no link here") is None
    assert sources.find_github_link("https://gitlab.com/u/r") is None


def test_overleaf_links():
    assert sources.has_overleaf_link("see https://www.overleaf.com/read/abcdefg")
    assert sources.has_overleaf_link("https://www.overleaf.com/project/64f0c0ffee")
    assert not sources.has_overleaf_link("https://github.com/u/r")


def test_convert_docx(tmp_path):
    import docx
    d = docx.Document()
    d.add_heading("My Paper", level=1)
    d.add_paragraph("We propose a method.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Model", "Acc"
    t.cell(1, 0).text, t.cell(1, 1).text = "Ours", "0.9"
    src = tmp_path / "draft.docx"
    d.save(src)
    out = tmp_path / "out"
    out.mkdir()
    md = sources.convert_docx(src, out).read_text(encoding="utf-8")
    assert "# My Paper  [P1]" in md and "[P2] We propose a method." in md
    assert "| Model | Acc |" in md and "| Ours | 0.9 |" in md


def test_bad_docx(tmp_path):
    bad = tmp_path / "x.docx"
    bad.write_bytes(b"not a docx")
    try:
        sources.convert_docx(bad, tmp_path)
        raise AssertionError
    except sources.SourceError:
        pass


@pytest.mark.parametrize("text, label", [
    ("please review https://github.com/alice/paper, focus on the proofs", "alice/paper"),
    ("It is at https://github.com/alice/paper.", "alice/paper"),
    ("see https://github.com/alice/paper/tree/main/draft, thanks", "alice/paper@main/draft"),
    ("https://github.com/alice/paper.js", "alice/paper.js"),
])
def test_a_link_followed_by_punctuation_is_still_found(text, label):
    assert sources.find_github_link(text).label == label


@pytest.mark.parametrize("text, rest", [
    ("please review https://github.com/alice/paper, focus on the proofs", "please review, focus on the proofs"),
    ("https://github.com/alice/paper", None),
    ("<https://github.com/alice/paper>", None),
    ("https://github.com/alice/paper/tree/main/paper?tab=readme#top check the proofs", "check the proofs"),
    ("It is at https://github.com/alice/paper.", "It is at."),
    ("focus on the method", "focus on the method"),
    (None, None),
])
def test_text_without_its_github_link(text, rest):
    assert sources.without_github_link(text) == rest


@pytest.mark.parametrize("text, ref", [
    ("<https://github.com/u/r/tree/main> focus on methods", "main"),
    ("see https://github.com/u/r/tree/main.", "main"),
    ("https://github.com/u/r/tree/main, thanks", "main"),
    ("(https://github.com/u/r/tree/v1.0)", "v1.0"),
])
def test_a_branch_link_does_not_take_the_punctuation_after_it(text, ref):
    link = sources.find_github_link(text)
    assert (link.repo, link.ref, link.subdir) == ("r", ref, None)


def test_a_branch_link_in_angle_brackets_leaves_a_clean_note():
    assert sources.without_github_link("<https://github.com/u/r/tree/main> focus on methods") == "focus on methods"


# ---------- what a Word file may unpack to ----------

def word_file(path, media=b"png"):
    import docx
    import zipfile
    docx.Document().save(path)
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/media/image1.png", media)
    return path


def test_a_word_file_that_unpacks_too_large_is_refused_before_it_is_read(monkeypatch, tmp_path):
    src = word_file(tmp_path / "draft.docx", b"\0" * 3_000_000)
    assert src.stat().st_size < 100_000
    monkeypatch.setattr(sources, "MAX_UNPACKED_BYTES", 2_000_000)
    with pytest.raises(sources.SourceError, match="too large unpacked"):
        sources.convert_docx(src, tmp_path)
    assert not (tmp_path / "media").exists()


def test_a_word_file_with_too_many_files_inside_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(sources, "MAX_UNPACKED_FILES", 3)
    with pytest.raises(sources.SourceError, match="too large unpacked"):
        sources.convert_docx(word_file(tmp_path / "draft.docx"), tmp_path)


# ---------- names in a link that are percent-encoded ----------

@pytest.mark.parametrize("path, ref, subdir", [
    ("main/my%20paper", "main", "my paper"),
    ("main/b%C3%A0i/", "main", "b\u00e0i"),
    ("feature%2Fx/paper", "feature/x", "paper"),
    ("main/a%60b%0Ac", "main", "a%60b%0Ac"),              # no place in a message: left as it is
    ("main/%3C!channel%3E", "main", "%3C!channel%3E"),
])
def test_the_folder_and_branch_of_a_link_are_named_as_in_the_repository(path, ref, subdir):
    link = sources.find_github_link(f"https://github.com/u/r/tree/{path}")
    assert (link.ref, link.subdir) == (ref, subdir)
