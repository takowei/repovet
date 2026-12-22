"""The commit sample is capped; say so instead of presenting the capped count
as everything that happened in the past year."""

from repovet.collectors import collect_signals
from repovet.scoring import compute_s2
from repovet.targets import Target
from tests.conftest import FakeResponse, iso, make_client


def _result(tmp_cache, pages):
    client = make_client(
        tmp_cache,
        [FakeResponse(200, {}), FakeResponse(200, [])]
        + [FakeResponse(200, page) for page in pages]
        + [FakeResponse(200, [])],
    )
    return compute_s2(collect_signals(client, Target("gh", "acme", "big")))


def _page(size):
    return [{"author": {"login": "a"}, "commit": {"committer": {"date": iso(1)}}}] * size


def test_capped_commit_history_is_disclosed(tmp_cache):
    result = _result(tmp_cache, [_page(100)] * 3)
    assert any("300" in w and "commit" in w for w in result.warnings)


def test_complete_commit_history_has_no_warning(tmp_cache):
    result = _result(tmp_cache, [_page(100), _page(5)])
    assert not any("commit" in w for w in result.warnings)
