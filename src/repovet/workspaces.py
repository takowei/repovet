"""Workspace layout parsing (npm/yarn `workspaces`, pnpm-workspace.yaml).

Pure functions: which directories in a repo tree are workspace members.
"""

import json
import re

_GLOB_TOKEN_RE = re.compile(r"(\*\*/|\*\*|\*|\?)")
_GLOB_REGEX = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
_UNSUPPORTED_GLOB_CHARS = "{}[]("


def package_json_workspaces(content: str) -> list[str]:
    """Patterns from the npm/yarn `workspaces` field (array or {packages})."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return []
    value = data.get("workspaces") if isinstance(data, dict) else None
    if isinstance(value, dict):
        value = value.get("packages")
    return [p for p in value if isinstance(p, str)] if isinstance(value, list) else []


def pnpm_workspaces(content: str) -> list[str]:
    """Patterns from the block list under `packages:` in pnpm-workspace.yaml.
    Other YAML forms yield nothing, so the original verdict stands."""
    patterns: list[str] = []
    in_packages = False
    for line in content.splitlines():
        text = line.split("#", 1)[0].rstrip()
        item = text.strip()
        if not item:
            continue
        if text == "packages:":
            in_packages = True
        elif in_packages and item.startswith("- "):
            patterns.append(item[2:].strip().strip("'\""))
        elif not line[0].isspace():
            in_packages = False
    return patterns


def _glob_regex(pattern: str) -> re.Pattern:
    parts = _GLOB_TOKEN_RE.split(pattern.removeprefix("./").rstrip("/"))
    return re.compile("".join(_GLOB_REGEX.get(p) or re.escape(p) for p in parts))


def has_unsupported_glob(patterns: list[str]) -> bool:
    return any(c in p for p in patterns for c in _UNSUPPORTED_GLOB_CHARS)


def member_manifests(patterns: list[str], tree_paths: list[str]) -> list[str]:
    """package.json paths whose directory is matched by the workspace globs."""
    include = [_glob_regex(p) for p in patterns if not p.startswith("!")]
    exclude = [_glob_regex(p[1:]) for p in patterns if p.startswith("!")]
    members = []
    for path in tree_paths:
        directory, _, filename = path.rpartition("/")
        if filename != "package.json" or not directory or "node_modules" in directory.split("/"):
            continue
        if any(r.fullmatch(directory) for r in include) and not any(
            r.fullmatch(directory) for r in exclude
        ):
            members.append(path)
    return members
