#!/usr/bin/env bash
# trending_loop.sh — daemonized trending scan + weekly digest.
#
# Every TRENDING_INTERVAL_SECONDS (default 86400 = daily), scans today's
# GitHub Trending list with the existing S1-S4 engine and writes a dated
# JSON file to /data/trending-scans/. Each ISO week, the first iteration also
# generates one markdown rollup (written to /data/digests/) and publishes it --
# content-curation input for outreach, not a live feed. Generation and
# publication are tracked separately (marker files) so a failed publish is
# retried on the next iteration instead of being lost.
set -euo pipefail

INTERVAL="${TRENDING_INTERVAL_SECONDS:-86400}"
SCANS_DIR="${TRENDING_SCANS_DIR:-/data/trending-scans}"
DIGESTS_DIR="${TRENDING_DIGESTS_DIR:-/data/digests}"
LIMIT="${TRENDING_LIMIT:-25}"
STATE_DIR="${DIGESTS_DIR}/.state"
ONCE="${TRENDING_ONCE:-0}" # test hook: run a single iteration, then exit

echo "[trending_loop] starting -- scanning every ${INTERVAL}s -> ${SCANS_DIR}"

# Adopt a digest generated before marker files existed, so a redeploy
# mid-week doesn't produce a second digest for the same ISO week.
adopt_existing_digest() {
    local week="$1" f base
    for f in "${DIGESTS_DIR}"/????-??-??.md; do
        [ -e "$f" ] || continue
        base="$(basename "$f" .md)"
        if [ "$(date -u -d "$base" '+%G-W%V' 2>/dev/null)" = "$week" ]; then
            echo "$base" > "${STATE_DIR}/${week}.generated"
        fi
    done
}

while true; do
    started="$(date -u '+%s')"
    # Pin dates before the (long) scan so a UTC-midnight rollover can't make
    # the shell and Python disagree on which day's file to use.
    today="$(date -u '+%Y-%m-%d')"
    week="$(date -u '+%G-W%V')"

    echo "[trending_loop] $(date -u '+%Y-%m-%dT%H:%M:%SZ') running scan_trending..."
    if ! python leaderboard/scan_trending.py --output-dir "$SCANS_DIR" --limit "$LIMIT"; then
        echo "[trending_loop] scan_trending exited non-zero -- will retry next interval" >&2
    fi

    # Weekly digest: the first iteration of each ISO week (not "only on
    # Monday", which a drifting schedule can skip entirely).
    mkdir -p "$STATE_DIR"
    generated="${STATE_DIR}/${week}.generated"
    published="${STATE_DIR}/${week}.published"
    [ -f "$generated" ] || adopt_existing_digest "$week"

    if [ ! -f "$generated" ]; then
        echo "[trending_loop] new ISO week ${week} -- generating weekly digest..."
        if python leaderboard/generate_weekly_digest.py \
            --scans-dir "$SCANS_DIR" --output-dir "$DIGESTS_DIR" --date "$today"; then
            echo "$today" > "$generated"
        else
            echo "[trending_loop] generate_weekly_digest exited non-zero -- will retry" >&2
        fi
    fi

    if [ -f "$generated" ] && [ ! -f "$published" ]; then
        digest_date="$(cat "$generated")"
        echo "[trending_loop] publishing digest ${digest_date} to GitHub Pages..."
        if python leaderboard/publish_digest.py --digest-file "${DIGESTS_DIR}/${digest_date}.md"; then
            touch "$published"
        else
            echo "[trending_loop] publish_digest exited non-zero -- digest NOT published, will retry next interval" >&2
        fi
    fi

    [ "$ONCE" = "1" ] && exit 0

    # Sleep only the remainder of the interval so the schedule doesn't drift
    # later by the scan's duration every cycle.
    elapsed=$(($(date -u '+%s') - started))
    remaining=$((INTERVAL - elapsed))
    [ "$remaining" -ge 1 ] || remaining=1
    sleep "$remaining"
done
