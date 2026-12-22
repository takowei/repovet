"""On a busy repo the whole first page can be younger than the 2-day cutoff;
the sample must then come from older pages instead of being silently empty."""

from repovet.collectors import collect_signals
from repovet.targets import Target
from tests.conftest import FakeResponse, iso, make_client


def _issues(start, count, days_ago):
    return [
        {"number": n, "created_at": iso(days_ago), "comments": 0}
        for n in range(start, start + count)
    ]


def test_sample_continues_past_a_page_of_too_fresh_issues(tmp_cache):
    client = make_client(
        tmp_cache,
        [
            FakeResponse(200, {}),
            FakeResponse(200, []),
            FakeResponse(200, [{"commit": {"committer": {"date": iso(1)}}}]),
            FakeResponse(200, _issues(1, 45, days_ago=0)),  # page 1: all too fresh
            FakeResponse(200, _issues(46, 45, days_ago=5)),  # page 2
        ],
    )
    raw = collect_signals(client, Target("gh", "acme", "busy"))
    assert [s.number for s in raw.issue_sample] == list(range(46, 61))
    assert client.session.calls[-1][1]["page"] == 2
