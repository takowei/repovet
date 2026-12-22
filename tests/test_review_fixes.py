"""Regression tests for the 2026-11 external review findings (bugs, not security)."""

import json

import pytest

import repovet.dependency_collectors as dep_collectors
from repovet.ai_slop_collectors import _fetch_commit_messages
from repovet.cache import ResponseCache
from repovet.collectors import collect_signals
from repovet.dependency_manifest import (
    parse_package_json_dependencies,
    parse_pyproject_dependencies,
    parse_requirements_txt,
)
from repovet.errors import InputError
from repovet.github_client import GitHubClient
from repovet.registry_client import PackageInfo
from repovet.targets import Target, parse_target
from tests.conftest import FakeResponse, FakeSession, iso


def _client(tmp_path, responses):
    session = FakeSession(responses)
    client = GitHubClient(
        token="t", cache=ResponseCache(path=tmp_path / "c.sqlite3"), session=session
    )
    return client, session


TARGET = Target(kind="gh", owner="acme", repo="lib")


# --- collectors -----------------------------------------------------------


def test_empty_repo_scans_instead_of_failing(tmp_path):
    empty = FakeResponse(409, {}, {}, text='{"message":"Git Repository is empty."}')
    client, _ = _client(
        tmp_path,
        [FakeResponse(200, {"pushed_at": None}), FakeResponse(200, []), empty]
        + [FakeResponse(200, [])],
    )
    signals = collect_signals(client, TARGET)
    assert signals.commit_sample_count == 0
    assert signals.last_commit_at is None


def test_draft_latest_release_is_skipped(tmp_path):
    releases = [
        {"draft": True, "published_at": None},
        {"draft": False, "published_at": iso(10)},
    ]
    client, _ = _client(
        tmp_path,
        [
            FakeResponse(200, {"pushed_at": iso(1)}),
            FakeResponse(200, releases),
            FakeResponse(200, [{"commit": {"committer": {"date": iso(1)}}}]),  # commits
            FakeResponse(200, []),
        ],
    )
    assert collect_signals(client, TARGET).last_release_at is not None


def test_commit_since_is_whole_day_so_cache_key_is_stable(tmp_path):
    client, session = _client(
        tmp_path,
        [
            FakeResponse(200, {"pushed_at": iso(1)}),
            FakeResponse(200, []),
            FakeResponse(200, [{"commit": {"committer": {"date": iso(1)}}}]),  # commits
            FakeResponse(200, []),
        ],
    )
    collect_signals(client, TARGET)
    since = session.calls[2][1]["since"]
    assert "T00:00:00" in since and "." not in since.split("+")[0]


def test_issue_sample_target_follows_requested_size(tmp_path):
    client, _ = _client(
        tmp_path,
        [
            FakeResponse(200, {"pushed_at": iso(1)}),
            FakeResponse(200, []),
            FakeResponse(200, [{"commit": {"committer": {"date": iso(1)}}}]),  # commits
            FakeResponse(200, []),
        ],
    )
    assert collect_signals(client, TARGET, issue_sample_size=5).target_issue_sample == 5


def test_s2_sample_warning_uses_requested_target_not_15():
    from datetime import datetime, timezone

    from repovet.collectors import IssueSample, RawSignals
    from repovet.scoring import compute_s2

    now = datetime.now(timezone.utc)
    samples = [IssueSample(i, now, now, False) for i in range(5)]
    raw = RawSignals(
        owner="a",
        repo="b",
        fetched_at=now,
        last_commit_at=now,
        last_release_at=None,
        author_commit_counts={"x": 1},
        commit_sample_count=1,
        commit_sample_since=now,
        issue_sample=samples,
        target_issue_sample=5,
    )
    assert not any("smaller than target" in w for w in compute_s2(raw, now).warnings)


# --- ai slop / targets ----------------------------------------------------


def test_empty_commit_message_does_not_crash(tmp_path):
    commits = [{"commit": {"message": ""}}, {"commit": {"message": "fix: x\nbody"}}]
    client, _ = _client(tmp_path, [FakeResponse(200, commits)])
    assert _fetch_commit_messages(client, TARGET, 10) == ["", "fix: x"]


@pytest.mark.parametrize("raw", ["gh:owner/..", "gh:owner/."])
def test_dot_repo_names_rejected(raw):
    with pytest.raises(InputError):
        parse_target(raw)


def test_dotted_repo_names_still_accepted():
    assert parse_target("gh:owner/my.repo").repo == "my.repo"


# --- manifests ------------------------------------------------------------


def test_package_json_with_unexpected_shapes_is_ignored():
    assert parse_package_json_dependencies("[]") == []
    assert parse_package_json_dependencies('{"dependencies": ["lodash"]}') == []
    assert parse_package_json_dependencies('{"dependencies": null}') == []


def test_pyproject_with_unexpected_shapes_is_ignored():
    assert parse_pyproject_dependencies('project = "x"') == []
    toml = (
        '[project]\ndependencies = ["requests>=2", 5, {a = 1}]\n'
        '[project.optional-dependencies]\ndev = "pytest"\n'
    )
    assert parse_pyproject_dependencies(toml) == ["requests"]


def test_requirements_skips_vcs_and_url_lines():
    content = "git+https://github.com/a/b.git\nhttps://x.test/p.whl\n./local\nrequests==2\n"
    assert parse_requirements_txt(content) == ["requests"]


def test_package_json_skips_non_registry_and_resolves_alias():
    deps = {
        "ws-pkg": "workspace:*",
        "f": "file:../f",
        "l": "link:../l",
        "g": "git+https://github.com/a/b.git",
        "gh": "user/repo",
        "aliased": "npm:real-pkg@^1.0.0",
        "scoped-alias": "npm:@s/real@1",
        "lodash": "^4.0.0",
    }
    names = parse_package_json_dependencies(json.dumps({"dependencies": deps}))
    assert names == ["real-pkg", "@s/real", "lodash"]


def test_package_json_rejects_markdown_laden_names():
    deps = {"[click](http://evil.test)": "1", "![x](http://t.test/p.png)": "1", "ok-pkg": "1"}
    assert parse_package_json_dependencies(json.dumps({"dependencies": deps})) == ["ok-pkg"]


# --- dependency collection ------------------------------------------------


def test_same_name_in_python_and_js_manifests_checks_both_registries(tmp_path, monkeypatch):
    files = {
        "requirements.txt": "redis==5\nPyYAML\npyyaml\n",
        "package.json": json.dumps({"dependencies": {"redis": "^4"}}),
    }

    def fake_fetch(rest_client, target, path):
        return files.get(path)

    checked = []
    monkeypatch.setattr(dep_collectors, "_fetch_file", fake_fetch)
    monkeypatch.setattr(
        dep_collectors,
        "check_pypi_package",
        lambda c, n, now: checked.append(("pypi", n)) or PackageInfo(n, "pypi", True),
    )
    monkeypatch.setattr(
        dep_collectors,
        "check_npm_package",
        lambda c, n, now: checked.append(("npm", n)) or PackageInfo(n, "npm", True),
    )
    dep_collectors.collect_dependency_signals(None, None, TARGET)
    assert sorted(checked) == [("npm", "redis"), ("pypi", "PyYAML"), ("pypi", "redis")]
