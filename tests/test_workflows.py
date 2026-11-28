"""Static guards on the GitHub Actions workflows and compose file."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = (ROOT / ".github/workflows/reusable-watchlist.yml").read_text(encoding="utf-8")


def _run_blocks(text: str) -> list[str]:
    """Lines belonging to `run:` steps (block scalars and one-liners)."""
    blocks, in_run, run_indent = [], False, 0
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        if in_run and line.strip() and indent <= run_indent:
            in_run = False
        if in_run:
            blocks.append(line)
        elif line.lstrip().startswith("run:"):
            run_indent = indent
            rest = line.split("run:", 1)[1].strip()
            if rest and rest != "|":
                blocks.append(rest)
            else:
                in_run = True
    return blocks


def test_watchlist_run_scripts_never_interpolate_inputs():
    offenders = [ln for ln in _run_blocks(WATCHLIST) if "${{" in ln]
    assert offenders == []


def test_watchlist_check_step_passes_path_through_env():
    assert re.search(
        r"REPOVET_WATCHLIST_PATH: \$\{\{ inputs\.watchlist_path \}\}.*?run: \|", WATCHLIST, re.S
    )


def test_watchlist_posts_issue_even_when_repovet_exits_nonzero():
    assert "|| status=$?" in WATCHLIST
    assert 'exit "$status"' in WATCHLIST


def test_compose_app_port_bound_to_loopback_only():
    compose = (ROOT / "docker-compose.bongo.yml").read_text(encoding="utf-8")
    assert '"127.0.0.1:8002:8080"' in compose
    assert '- "8002:8080"' not in compose
