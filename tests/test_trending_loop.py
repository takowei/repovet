"""Drive scripts/trending_loop.sh for one iteration with a fake `python`."""

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "trending_loop.sh"

FAKE_PYTHON = """#!/usr/bin/env bash
echo "$@" >> "$FAKE_LOG"
case "$1" in
  *publish_digest.py) [ "${FAKE_PUBLISH_FAIL:-0}" = "1" ] && exit 1 ;;
  *generate_weekly_digest.py)
    while [ $# -gt 0 ]; do
      [ "$1" = "--date" ] && date_arg="$2"
      [ "$1" = "--output-dir" ] && out="$2"
      shift
    done
    mkdir -p "$out" && echo "# digest" > "$out/$date_arg.md" ;;
esac
exit 0
"""


def _run_once(tmp_path: Path, **env_extra) -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "python"
    fake.write_text(FAKE_PYTHON)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "TRENDING_ONCE": "1",
        "TRENDING_SCANS_DIR": str(tmp_path / "scans"),
        "TRENDING_DIGESTS_DIR": str(tmp_path / "digests"),
        **env_extra,
    }
    subprocess.run(["bash", str(SCRIPT)], cwd=ROOT, env=env, check=True, capture_output=True)
    return log.read_text().splitlines() if log.exists() else []


def _count(calls: list[str], name: str) -> int:
    return sum(name in c for c in calls)


def test_first_run_scans_generates_and_publishes(tmp_path):
    calls = _run_once(tmp_path)
    assert _count(calls, "scan_trending.py") == 1
    assert _count(calls, "generate_weekly_digest.py") == 1
    assert _count(calls, "publish_digest.py") == 1
    assert any("--date" in c for c in calls if "generate_weekly_digest.py" in c)


def test_second_run_same_week_does_nothing_more(tmp_path):
    _run_once(tmp_path)
    calls = _run_once(tmp_path)
    assert _count(calls, "generate_weekly_digest.py") == 1
    assert _count(calls, "publish_digest.py") == 1


def test_failed_publish_is_retried_without_regenerating(tmp_path):
    _run_once(tmp_path, FAKE_PUBLISH_FAIL="1")
    calls = _run_once(tmp_path)  # publish works this time
    assert _count(calls, "generate_weekly_digest.py") == 1  # not regenerated
    assert _count(calls, "publish_digest.py") == 2  # retried
    third = _run_once(tmp_path)
    assert _count(third, "publish_digest.py") == 2  # now marked published
