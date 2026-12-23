"""Dependency manifest parsers for S3.

MVP supports exactly two ecosystems: Python (pyproject.toml PEP 621
`dependencies`/`optional-dependencies` + requirements*.txt) and JS
(package.json `dependencies`/`devDependencies`). Any other ecosystem (Go,
Rust, Ruby, ...) is explicitly unsupported — dependency_collectors.py
reports "no supported manifest found" rather than guessing at one.

Known limitation: requirements.txt `-r other.txt` includes are not
followed recursively — only the manifest files repovet looks for directly
(see _MANIFEST_CANDIDATES in dependency_collectors.py) are read.
"""

import json
import re
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

# A PEP 508 requirement starts with a distribution name: letters/digits,
# then any run of letters/digits/./-/_. Everything after that (version
# specifiers, environment markers, extras) is ignored — we only need the
# name to look it up in a registry.
_REQUIREMENT_NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


# Lines like `git+https://...`, `https://...`, `./local` or `file:...` are not
# registry lookups; the "name" the regex would pull out ("git", "https") is
# just the URL scheme.
_NON_REGISTRY_LINE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*:|[./\\~])")

# PEP 508 direct reference (`name @ https://...`): installed from that URL.
_DIRECT_REFERENCE_RE = re.compile(r"^[A-Za-z0-9._-]+\s*(?:\[[^\]]*\])?\s*@")

# Valid npm package names (lowercase, optional @scope/). Anything else would
# either 404 on the registry or smuggle arbitrary text into reply comments.
_NPM_NAME_RE = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*$")
# `catalog:` points at a version defined elsewhere (e.g. pnpm-workspace.yaml),
# often an `npm:` alias, so package.json alone can't tell what gets installed.
_NPM_NON_REGISTRY_PREFIXES = (
    "workspace:",
    "catalog:",
    "file:",
    "link:",
    "git+",
    "git:",
    "github:",
    "http:",
)
_NPM_ALIAS_RE = re.compile(r"^npm:((?:@[^/@]+/)?[^@]+)(?:@.*)?$")


def parse_requirements_txt(content: str) -> list[str]:
    names = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue  # comments and -r/-e/--hash/... directives are skipped, not followed
        if _NON_REGISTRY_LINE_RE.match(line) or _DIRECT_REFERENCE_RE.match(line):
            continue
        match = _REQUIREMENT_NAME_RE.match(line)
        if match:
            names.append(match.group(1))
    return names


def _names_from_specs(specs) -> list[str]:
    names = []
    for spec in specs:
        if not isinstance(spec, str) or _DIRECT_REFERENCE_RE.match(spec.strip()):
            continue
        match = _REQUIREMENT_NAME_RE.match(spec.strip())
        if match:
            names.append(match.group(1))
    return names


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503


def _local_names(data: dict, project: dict) -> set[str]:
    """Names that don't come from PyPI: the project itself (self-referencing
    extras) and anything redirected by `[tool.uv.sources]`."""
    tool = data.get("tool")
    uv = tool.get("uv") if isinstance(tool, dict) else None
    sources = uv.get("sources") if isinstance(uv, dict) else None
    names = set(sources) if isinstance(sources, dict) else set()
    if isinstance(project.get("name"), str):
        names.add(project["name"])
    return {_normalize(n) for n in names}


def parse_pyproject_dependencies(content: str) -> list[str]:
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError:
        return []

    project = data.get("project")
    if not isinstance(project, dict):
        return []
    deps = project.get("dependencies")
    names = _names_from_specs(deps if isinstance(deps, list) else [])
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for group_deps in optional.values():
            if isinstance(group_deps, list):
                names.extend(_names_from_specs(group_deps))
    local = _local_names(data, project)
    return [n for n in names if _normalize(n) not in local]


def _npm_registry_name(name: str, version) -> str | None:
    """Real registry name for one package.json entry, or None to skip it."""
    if isinstance(version, str):
        spec = version.strip()
        alias = _NPM_ALIAS_RE.match(spec)
        if alias:
            name = alias.group(1)  # `"foo": "npm:real-pkg@^1"` installs real-pkg
        elif spec.lower().startswith(_NPM_NON_REGISTRY_PREFIXES) or "/" in spec:
            return None  # workspace/catalog/file/link/VCS/URL/`user/repo` -- not registry names
    return name if _NPM_NAME_RE.match(name) else None


def parse_package_json_dependencies(content: str) -> list[str]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    names = []
    for key in ("dependencies", "devDependencies"):
        section = data.get(key)
        if not isinstance(section, dict):
            continue
        for name, version in section.items():
            real = _npm_registry_name(name, version)
            if real:
                names.append(real)
    return names
