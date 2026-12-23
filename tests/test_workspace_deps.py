"""A dependency that names a package inside the same repo's workspaces is not
installed from npm, so a registry 404 on it is not a hallucination."""

import base64
import json

from repovet.cache import ResponseCache
from repovet.dependency_collectors import MAX_WORKSPACE_MANIFESTS, collect_dependency_signals
from repovet.dependency_scoring import compute_s3
from repovet.github_client import GitHubClient
from repovet.registry_client import RegistryClient
from repovet.targets import Target
from tests.conftest import FakeResponse, FakeSession

NOT_FOUND = 404


def _file(content) -> FakeResponse:
    text = content if isinstance(content, str) else json.dumps(content)
    encoded = base64.b64encode(text.encode()).decode("ascii")
    return FakeResponse(200, {"encoding": "base64", "content": encoded})


def _tree(*paths, truncated=False) -> FakeResponse:
    entries = [{"path": p, "type": "blob"} for p in paths]
    return FakeResponse(200, {"tree": entries, "truncated": truncated})


def _collect(tmp_path, root, extra_responses, missing_count):
    """Scan a repo whose only root manifest is package.json; every registry
    lookup is a 404."""
    rest = [FakeResponse(NOT_FOUND, {}) for _ in range(4)] + [_file(root)] + extra_responses
    rest_session = FakeSession(rest)
    registry_session = FakeSession([FakeResponse(NOT_FOUND, {}) for _ in range(missing_count)])
    signals = collect_dependency_signals(
        GitHubClient("t", ResponseCache(tmp_path / "rest.sqlite3"), rest_session),
        RegistryClient(ResponseCache(tmp_path / "reg.sqlite3"), registry_session),
        Target("gh", "acme", "mono"),
    )
    assert not rest_session._responses, "expected more GitHub requests"
    return signals


def _names(signals):
    return [p.name for p in signals.packages]


def test_workspace_member_is_excluded_but_unknown_name_is_still_flagged(tmp_path):
    root = {
        "workspaces": ["packages/*"],
        "dependencies": {"@acme/core": "*", "totally-invented-pkg": "*"},
    }
    extra = [
        _tree("package.json", "packages/core/package.json", "docs/package.json"),
        _file({"name": "@acme/core"}),
    ]
    signals = _collect(tmp_path, root, extra, missing_count=2)

    assert _names(signals) == ["totally-invented-pkg"]
    assert compute_s3(signals).pattern == "hallucinated-dependency"
    assert signals.workspaces_unverified is False


def test_package_outside_the_workspace_globs_does_not_count(tmp_path):
    root = {"workspaces": {"packages": ["packages/*"]}, "dependencies": {"ghost": "^1.0.0"}}
    extra = [_tree("examples/ghost/package.json", "packages/a/node_modules/ghost/package.json")]
    signals = _collect(tmp_path, root, extra, missing_count=1)

    assert _names(signals) == ["ghost"]
    assert signals.workspaces_unverified is False


def test_pnpm_workspace_yaml_is_honoured(tmp_path):
    root = {"devDependencies": {"internal-lib": "^1.0.0"}}
    yaml = "packages:\n  # libs\n  - 'libs/**'\n  - '!libs/old'\ncatalog:\n  react: ^19\n"
    extra = [
        _file(yaml),
        _tree("libs/x/y/package.json", "libs/old/package.json"),
        _file({"name": "internal-lib"}),
    ]
    signals = _collect(tmp_path, root, extra, missing_count=1)

    assert _names(signals) == []


def test_repo_without_workspaces_keeps_the_verdict(tmp_path):
    root = {"dependencies": {"ghost": "*"}}
    signals = _collect(tmp_path, root, [FakeResponse(NOT_FOUND, {})], missing_count=1)

    assert _names(signals) == ["ghost"]
    assert signals.workspaces_unverified is False


def test_truncated_tree_keeps_the_verdict_and_says_unverified(tmp_path):
    root = {"workspaces": ["packages/*"], "dependencies": {"ghost": "*"}}
    signals = _collect(tmp_path, root, [_tree(truncated=True)], missing_count=1)

    assert _names(signals) == ["ghost"]
    assert signals.workspaces_unverified is True
    assert any("workspace" in w for w in compute_s3(signals).warnings)


def test_member_reads_are_capped(tmp_path):
    root = {"workspaces": ["p/*"], "dependencies": {"ghost": "*"}}
    paths = [f"p/{i}/package.json" for i in range(MAX_WORKSPACE_MANIFESTS + 5)]
    members = [_file({"name": f"m{i}"}) for i in range(MAX_WORKSPACE_MANIFESTS)]
    signals = _collect(tmp_path, root, [_tree(*paths), *members], missing_count=1)

    assert _names(signals) == ["ghost"]
    assert signals.workspaces_unverified is True


def test_rate_limit_while_resolving_keeps_the_verdict(tmp_path):
    root = {"workspaces": ["packages/*"], "dependencies": {"ghost": "*"}}
    limited = FakeResponse(429, {})
    signals = _collect(tmp_path, root, [limited], missing_count=1)

    assert _names(signals) == ["ghost"]
    assert signals.workspaces_unverified is True
