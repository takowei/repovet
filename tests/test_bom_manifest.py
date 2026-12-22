"""Manifests saved by Windows editors / PowerShell (`pip freeze > ...` writes
UTF-16) must not silently lose dependencies."""

import base64

import pytest

from repovet.dependency_collectors import _fetch_file
from repovet.dependency_manifest import parse_package_json_dependencies, parse_requirements_txt
from repovet.targets import Target
from tests.conftest import FakeResponse, make_client


def _fetch(tmp_cache, raw: bytes) -> str:
    body = {"encoding": "base64", "content": base64.b64encode(raw).decode("ascii")}
    client = make_client(tmp_cache, [FakeResponse(200, body)])
    return _fetch_file(client, Target("gh", "acme", "lib"), "requirements.txt")


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_requirements_with_bom_keeps_every_line(tmp_cache, encoding):
    content = _fetch(tmp_cache, "requests==2.31\nflask\n".encode(encoding))
    assert parse_requirements_txt(content) == ["requests", "flask"]


def test_package_json_with_bom_is_parsed(tmp_cache):
    content = _fetch(tmp_cache, '{"dependencies": {"lodash": "^4"}}'.encode("utf-8-sig"))
    assert parse_package_json_dependencies(content) == ["lodash"]
