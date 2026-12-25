"""Every test here works in a folder of its own, never in the folder the running bots share."""

import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402  (puts backend/ on the path)
import discuss  # noqa: E402
import review  # noqa: E402

_NUMBERS = itertools.count(1)


@pytest.fixture(scope="session")
def _work_roots(tmp_path_factory):
    return tmp_path_factory.mktemp("work-roots")


@pytest.fixture(autouse=True)
def _own_work_root(monkeypatch, _work_roots):
    root = _work_roots / str(next(_NUMBERS))      # made when it is first used
    for module in (core, discuss, review):
        monkeypatch.setattr(module, "WORK_ROOT", root)
