"""Regression tests for the REST/GraphQL client review findings."""

import pytest

from repovet.errors import EmptyRepositoryError, InputError, NetworkError
from repovet.github_client import GitHubClient
from repovet.graphql_client import GraphQLClient
from tests.conftest import FakeResponse, FakeSession


def test_plain_403_keeps_github_message_and_is_not_called_rate_limit(tmp_cache):
    body = "Resource protected by organization SAML enforcement"
    session = FakeSession([FakeResponse(403, {}, {"X-RateLimit-Remaining": "50"}, text=body)])
    client = GitHubClient(token="t", cache=tmp_cache, session=session)
    with pytest.raises(NetworkError) as exc:
        client.get("/repos/acme/lib")
    assert "SAML" in str(exc.value)
    assert "rate limit" not in str(exc.value)


def test_403_with_retry_after_is_secondary_rate_limit(tmp_cache):
    session = FakeSession([FakeResponse(403, {}, {"Retry-After": "30"}, text="slow down")])
    client = GitHubClient(token="t", cache=tmp_cache, session=session)
    with pytest.raises(NetworkError, match=r"secondary rate limit.*30"):
        client.get("/repos/acme/lib")


def test_403_with_rate_limit_text_is_secondary_rate_limit(tmp_cache):
    text = "You have exceeded a secondary rate limit"
    session = FakeSession([FakeResponse(403, {}, {}, text=text)])
    client = GitHubClient(token="t", cache=tmp_cache, session=session)
    with pytest.raises(NetworkError, match="secondary rate limit"):
        client.get("/repos/acme/lib")


def test_budget_guard_releases_after_reset_time_passed(tmp_cache):
    session = FakeSession([FakeResponse(200, {"ok": 1}, {"X-RateLimit-Remaining": "59"})])
    client = GitHubClient(token="t", cache=tmp_cache, session=session)
    client.rate_limit_remaining = 1
    client.rate_limit_reset = 1  # long in the past
    assert client.get("/repos/acme/lib") == {"ok": 1}
    assert client.rate_limit_remaining == 59


def test_budget_guard_still_blocks_before_reset_time(tmp_cache):
    client = GitHubClient(token="t", cache=tmp_cache, session=FakeSession([]))
    client.rate_limit_remaining = 1
    client.rate_limit_reset = 9999999999
    with pytest.raises(NetworkError, match="nearly exhausted"):
        client.get("/repos/acme/lib")


def test_graphql_budget_guard_releases_after_reset_time_passed(tmp_cache):
    body = {"data": {"ok": 1}}
    session = FakeSession([FakeResponse(200, body, {"X-RateLimit-Remaining": "4000"})])
    client = GraphQLClient(token="t", cache=tmp_cache, session=session)
    client.rate_limit_remaining = 0
    client.rate_limit_reset = 1
    assert client.query("query { x }", {}) == {"ok": 1}


def test_empty_repo_409_raises_empty_repository_error(tmp_cache):
    text = '{"message":"Git Repository is empty."}'
    session = FakeSession([FakeResponse(409, {}, {}, text=text)])
    client = GitHubClient(token="t", cache=tmp_cache, session=session)
    with pytest.raises(EmptyRepositoryError):
        client.get("/repos/acme/empty/commits")


def test_rest_cache_is_partitioned_by_credentials(tmp_cache):
    """Data fetched with one token must not be served to another or anonymous."""
    privileged = FakeSession([FakeResponse(200, {"visible": "owner-only"}, {})])
    GitHubClient(token="tok-a", cache=tmp_cache, session=privileged).get("/repos/acme/hidden")

    anon = FakeSession([FakeResponse(404, {}, {})])
    with pytest.raises(InputError):
        GitHubClient(token=None, cache=tmp_cache, session=anon).get("/repos/acme/hidden")
    assert len(anon.calls) == 1  # went to the network instead of reading the cache

    other = FakeSession([FakeResponse(404, {}, {})])
    with pytest.raises(InputError):
        GitHubClient(token="tok-b", cache=tmp_cache, session=other).get("/repos/acme/hidden")

    same = FakeSession([])
    result = GitHubClient(token="tok-a", cache=tmp_cache, session=same).get("/repos/acme/hidden")
    assert result == {"visible": "owner-only"}
    assert same.calls == []


def test_graphql_cache_is_partitioned_by_credentials(tmp_cache):
    first = FakeSession([FakeResponse(200, {"data": {"n": 1}}, {})])
    GraphQLClient(token="tok-a", cache=tmp_cache, session=first).query("query { x }", {})

    second = FakeSession([FakeResponse(200, {"data": {"n": 2}}, {})])
    result = GraphQLClient(token="tok-b", cache=tmp_cache, session=second).query("query { x }", {})
    assert result == {"n": 2}
    assert len(second.calls) == 1
