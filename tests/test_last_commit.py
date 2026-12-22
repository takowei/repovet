"""`last commit` must come from the commit history, not from `pushed_at`:
`pushed_at` moves on a push to any branch (e.g. a bot branch) and is set even
on a repository that has no commit at all."""

from datetime import datetime, timezone

from repovet.collectors import collect_signals
from repovet.scoring import compute_s2
from repovet.targets import Target
from tests.conftest import FakeResponse, iso, make_client

TARGET = Target("gh", "acme", "lib")


def _commit(days_ago):
    return {
        "author": {"login": "a"},
        "commit": {"author": {"name": "a"}, "committer": {"date": iso(days_ago)}},
    }


def _empty_repo():
    return FakeResponse(409, text='{"message":"Git Repository is empty."}')


def test_empty_repository_has_no_last_commit(tmp_cache):
    client = make_client(
        tmp_cache,
        [
            FakeResponse(200, {"pushed_at": iso(0)}),  # set although nothing was committed
            FakeResponse(200, []),  # releases
            _empty_repo(),  # commits
            FakeResponse(200, []),  # issues
        ],
    )
    raw = collect_signals(client, TARGET)
    assert raw.last_commit_at is None
    result = compute_s2(raw)
    assert result.sub_scores[0].score == 10
    assert result.sub_scores[4].score == 0


def test_push_to_other_branch_does_not_count_as_last_commit(tmp_cache):
    client = make_client(
        tmp_cache,
        [
            FakeResponse(200, {"pushed_at": iso(1)}),  # bot branch pushed yesterday
            FakeResponse(200, []),
            FakeResponse(200, []),  # nothing on the default branch within the window
            FakeResponse(200, [_commit(900)]),  # newest default-branch commit
            FakeResponse(200, []),
        ],
    )
    raw = collect_signals(client, TARGET)
    assert (datetime.now(timezone.utc) - raw.last_commit_at).days == 900


def test_newest_commit_in_window_is_used(tmp_cache):
    client = make_client(
        tmp_cache,
        [
            FakeResponse(200, {"pushed_at": iso(1)}),
            FakeResponse(200, []),
            FakeResponse(200, [_commit(40), _commit(60)]),
            FakeResponse(200, []),
        ],
    )
    raw = collect_signals(client, TARGET)
    assert (datetime.now(timezone.utc) - raw.last_commit_at).days == 40
