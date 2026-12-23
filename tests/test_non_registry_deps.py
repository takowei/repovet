"""Dependencies that are not installed from the public registry must not be
reported as hallucinated. Shapes taken from real public manifests."""

import json

from repovet.dependency_manifest import (
    parse_package_json_dependencies,
    parse_pyproject_dependencies,
    parse_requirements_txt,
)

DIRECT = "triton_xpu @ https://download.pytorch.org/whl/triton_xpu-3.2.0.whl"


def test_direct_url_references_are_skipped():
    assert parse_requirements_txt(f"{DIRECT}\ninner@git+ssh://git@host/o/r\nflask\n") == ["flask"]
    content = f'[project]\nname = "x"\ndependencies = ["{DIRECT}", "flask"]\n'
    assert parse_pyproject_dependencies(content) == ["flask"]


def test_uv_sources_and_self_references_are_skipped():
    content = """
[project]
name = "My_App"
dependencies = ["ak-guardian==3.2.0", "jaxpp", "private.pkg", "flask"]

[project.optional-dependencies]
all = ["my-app[dev]"]

[tool.uv.sources]
ak_guardian = { workspace = true }
jaxpp = { git = "https://github.com/NVIDIA/jaxpp.git" }
private-pkg = [{ index = "internal", marker = "sys_platform == 'linux'" }]
"""
    assert parse_pyproject_dependencies(content) == ["flask"]


def test_malformed_uv_table_is_ignored():
    content = 'tool = 1\n[project]\nname = "x"\ndependencies = ["flask"]\n'
    assert parse_pyproject_dependencies(content) == ["flask"]


def test_catalog_reference_is_not_looked_up_by_its_local_name():
    content = json.dumps(
        {
            "dependencies": {"react": "^19.0.0"},
            "devDependencies": {"typescript-7": "catalog:", "eslint": "catalog:lint"},
        }
    )
    assert parse_package_json_dependencies(content) == ["react"]
