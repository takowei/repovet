"""An empty repository is a valid state, so S4 must not report it as a
network failure."""

from repovet.ai_slop_collectors import collect_slop_signals
from repovet.targets import Target
from tests.conftest import FakeResponse, make_client


def test_empty_repo_is_not_a_network_error(tmp_cache):
    missing = [FakeResponse(404) for _ in range(4)]  # README candidates
    empty = FakeResponse(409, text='{"message":"Git Repository is empty."}')
    client = make_client(tmp_cache, [*missing, empty, FakeResponse(404)])
    raw = collect_slop_signals(client, Target("gh", "acme", "blank"))
    assert raw.commit_messages == []
