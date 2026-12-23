"""Gathers dependency-manifest + registry-existence data for S3.

Fetches known manifest file paths from the repo root via the GitHub
Contents API (reusing the same rate-limit-aware REST client as S2), parses
whichever ones exist, and checks each declared dependency against its
registry (PyPI or npm).
"""

import base64
import codecs
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from repovet.dependency_manifest import (
    parse_package_json_dependencies,
    parse_pyproject_dependencies,
    parse_requirements_txt,
)
from repovet.errors import InputError, NetworkError
from repovet.github_client import GitHubClient
from repovet.registry_client import (
    PackageInfo,
    RegistryClient,
    check_npm_package,
    check_pypi_package,
)
from repovet.targets import Target
from repovet.workspaces import (
    has_unsupported_glob,
    member_manifests,
    package_json_workspaces,
    pnpm_workspaces,
)

# Each workspace member read is one GitHub request; past this we stop and
# report the remaining names as unverified.
MAX_WORKSPACE_MANIFESTS = 30

# (path, ecosystem, parser) — every candidate that exists in the repo root
# gets parsed and merged; a repo with both a pyproject.toml and a
# package.json (e.g. a monorepo) gets both ecosystems checked.
_MANIFEST_CANDIDATES = (
    ("pyproject.toml", "pypi", parse_pyproject_dependencies),
    ("requirements.txt", "pypi", parse_requirements_txt),
    ("requirements-dev.txt", "pypi", parse_requirements_txt),
    ("requirements-test.txt", "pypi", parse_requirements_txt),
    ("package.json", "npm", parse_package_json_dependencies),
)


def _dedup_key(ecosystem: str, name: str) -> tuple[str, str]:
    if ecosystem == "pypi":
        name = re.sub(r"[-_.]+", "-", name).lower()  # PEP 503 normalization
    return ecosystem, name


@dataclass
class RawDependencySignals:
    owner: str
    repo: str
    fetched_at: datetime
    manifests_found: list[str] = field(default_factory=list)
    packages: list[PackageInfo] = field(default_factory=list)
    workspaces_unverified: bool = False


def _fetch_file(rest_client: GitHubClient, target: Target, path: str) -> str | None:
    try:
        data = rest_client.get(
            f"/repos/{target.owner}/{target.repo}/contents/{path}", ttl_seconds=3600
        )
    except InputError:
        return None  # file not present in this repo -- try the next candidate, not fatal

    if not isinstance(data, dict) or data.get("encoding") != "base64":
        return None
    return _decode_text(base64.b64decode(data["content"]))


def _decode_text(raw: bytes) -> str:
    """Honor a byte-order mark: a BOM left in the text breaks the first line
    of a requirements file and makes package.json unparseable."""
    utf16 = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return raw.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")


def _package_name(content: str | None) -> str | None:
    try:
        data = json.loads(content or "")
    except json.JSONDecodeError:
        return None
    name = data.get("name") if isinstance(data, dict) else None
    return name if isinstance(name, str) else None


def _find_workspace_names(
    rest_client: GitHubClient, target: Target, root_manifest: str, wanted: set[str]
) -> tuple[set[str], bool]:
    """Which of `wanted` are names of this repo's own workspace members.

    Returns (found, unverified); unverified means some members could not be
    read, so a name not found may still be internal.
    """
    found: set[str] = set()
    try:
        patterns = package_json_workspaces(root_manifest)
        if not patterns:
            yaml = _fetch_file(rest_client, target, "pnpm-workspace.yaml")
            patterns = pnpm_workspaces(yaml or "")
        if not patterns:
            return found, False
        tree = rest_client.get(
            f"/repos/{target.owner}/{target.repo}/git/trees/HEAD",
            params={"recursive": "1"},
            ttl_seconds=3600,
        )
        members = member_manifests(patterns, [e["path"] for e in tree["tree"]])
        # Directories named like a wanted package first: usually one read each.
        short_names = {name.rsplit("/", 1)[-1] for name in wanted}
        members.sort(key=lambda path: path.split("/")[-2] not in short_names)
        for path in members[:MAX_WORKSPACE_MANIFESTS]:
            name = _package_name(_fetch_file(rest_client, target, path))
            if name in wanted:
                found.add(name)
            if found == wanted:
                return found, False
    except (InputError, NetworkError):
        return found, True
    incomplete = (
        bool(tree.get("truncated"))
        or len(members) > MAX_WORKSPACE_MANIFESTS
        or has_unsupported_glob(patterns)
    )
    return found, incomplete


def collect_dependency_signals(
    rest_client: GitHubClient, registry_client: RegistryClient, target: Target
) -> RawDependencySignals:
    now = datetime.now(timezone.utc)
    manifests_found: list[str] = []
    unique: dict[tuple[str, str], str] = {}  # (ecosystem, normalized name) -> name to look up

    root_package_json = ""

    for path, ecosystem, parser in _MANIFEST_CANDIDATES:
        content = _fetch_file(rest_client, target, path)
        if content is None:
            continue
        manifests_found.append(path)
        if path == "package.json":
            root_package_json = content
        for name in parser(content):
            unique.setdefault(_dedup_key(ecosystem, name), name)

    packages = [
        check_pypi_package(registry_client, name, now)
        if ecosystem == "pypi"
        else check_npm_package(registry_client, name, now)
        for (ecosystem, _), name in unique.items()
    ]

    # Only spend extra requests when a root package.json dependency is missing.
    missing = {p.name for p in packages if p.ecosystem == "npm" and not p.exists}
    unverified = False
    if missing:
        internal, unverified = _find_workspace_names(
            rest_client, target, root_package_json, missing
        )
        packages = [p for p in packages if p.ecosystem != "npm" or p.name not in internal]
        unverified = unverified and internal != missing

    return RawDependencySignals(
        owner=target.owner,
        repo=target.repo,
        fetched_at=now,
        manifests_found=manifests_found,
        packages=packages,
        workspaces_unverified=unverified,
    )
