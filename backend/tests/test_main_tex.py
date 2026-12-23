import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from review import find_main_tex  # noqa: E402

DOC = "\\documentclass{acmart}\n\\begin{document}\n%s\n\\end{document}\n"


def test_prefers_file_whose_inputs_exist(tmp_path):
    (tmp_path / "sections").mkdir()
    (tmp_path / "sections" / "intro.tex").write_text("Intro")
    (tmp_path / "sigconf-authordraft.tex").write_text(DOC % "ACM sample text")
    (tmp_path / "sigconf-biblatex.tex").write_text(DOC % "\\input{samplebody-conf}")  # missing target
    (tmp_path / "sigconf.tex").write_text(DOC % "\\input{sections/intro}\n% \\input{sections/old}")
    main, others = find_main_tex(tmp_path)
    assert main.name == "sigconf.tex"
    assert {o.name for o in others} == {"sigconf-authordraft.tex", "sigconf-biblatex.tex"}


def test_main_name_breaks_ties(tmp_path):
    (tmp_path / "a.tex").write_text(DOC % "x")
    (tmp_path / "main.tex").write_text(DOC % "y")
    assert find_main_tex(tmp_path)[0].name == "main.tex"


def test_none_found(tmp_path):
    (tmp_path / "x.tex").write_text("no document here")
    assert find_main_tex(tmp_path) == (None, [])
