"""Gathers dependency-manifest + registry-existence data for S3.

Fetches known manifest file paths from the repo root via the GitHub
Contents API (reusing the same rate-limit-aware REST client as S2), parses
whichever ones exist, and checks each declared dependency against its
registry (PyPI or npm).
"""

import base64
import codecs
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from repovet.dependency_manifest import (
    parse_package_json_dependencies,
    parse_pyproject_dependencies,
    parse_requirements_txt,
)
from repovet.errors import InputError
from repovet.github_client import GitHubClient
from repovet.registry_client import (
    PackageInfo,
    RegistryClient,
    check_npm_package,
    check_pypi_package,
)
from repovet.targets import Target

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


def collect_dependency_signals(
    rest_client: GitHubClient, registry_client: RegistryClient, target: Target
) -> RawDependencySignals:
    now = datetime.now(timezone.utc)
    manifests_found: list[str] = []
    unique: dict[tuple[str, str], str] = {}  # (ecosystem, normalized name) -> name to look up

    for path, ecosystem, parser in _MANIFEST_CANDIDATES:
        content = _fetch_file(rest_client, target, path)
        if content is None:
            continue
        manifests_found.append(path)
        for name in parser(content):
            unique.setdefault(_dedup_key(ecosystem, name), name)

    packages = [
        check_pypi_package(registry_client, name, now)
        if ecosystem == "pypi"
        else check_npm_package(registry_client, name, now)
        for (ecosystem, _), name in unique.items()
    ]

    return RawDependencySignals(
        owner=target.owner,
        repo=target.repo,
        fetched_at=now,
        manifests_found=manifests_found,
        packages=packages,
    )
