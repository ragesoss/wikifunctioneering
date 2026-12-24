import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace of its own, and no network: a test that reaches for it fails."""
    import urllib.request
    monkeypatch.setenv("WF_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("a test reached the network"))
    import workspace
    workspace.init()
    return tmp_path / "ws"
