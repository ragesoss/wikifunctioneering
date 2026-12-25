"""The quick refresh of the Wikifunctions cache must not pass over changes the wiki no longer lists."""
import sys

import pytest

import wikifunctions_cache as cache


@pytest.mark.parametrize("last, runs", [("2026-10-09T20:03:27Z", False), ("2026-12-01T00:00:00Z", True)])
def test_a_quick_refresh_after_too_long_is_refused(tmp_path, monkeypatch, last, runs):
    for name, file in (("CACHE_DIR", ""), ("INDEX_FILE", "_index.jsonl"), ("REFRESH_FILE", ".last_refresh")):
        monkeypatch.setattr(cache, name, tmp_path / file)
    (tmp_path / ".last_refresh").write_text(last)
    monkeypatch.setattr(cache, "api_get", lambda params: {"query": {"recentchanges": [{"timestamp": "2026-11-25T02:54:40Z", "title": "X"}]}})
    monkeypatch.setattr(sys, "argv", ["cache", "--incremental"])
    if runs:
        cache.main()
        assert (tmp_path / ".last_refresh").read_text() > last
    else:
        with pytest.raises(SystemExit):
            cache.main()
        assert (tmp_path / ".last_refresh").read_text() == last
