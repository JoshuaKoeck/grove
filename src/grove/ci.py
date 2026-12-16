"""`grove ci-wait`: wait for the GitHub Actions runs of HEAD and report the result.

Exit 0 when every run passed or there is nothing to wait for (no workflows,
no gh, not a GitHub repo). Exit 1 when a run failed; the failed jobs' logs are
printed so an agent can fix them.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

OK = {"success", "skipped", "neutral"}


def _gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _say(msg: str) -> None:
    print(msg, flush=True)


def wait(appear_timeout: int = 90, timeout: int = 3600, poll: int = 15) -> int:
    cwd = Path.cwd()
    root = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd
    ).stdout.strip()
    if not root or not any((Path(root) / ".github" / "workflows").glob("*.y*ml")):
        _say("No GitHub Actions workflows in this repo. Nothing to wait for.")
        return 0
    if not shutil.which("gh"):
        _say("⚠ The GitHub CLI (gh) isn't installed, so CI can't be checked. Skipping.")
        return 0
    sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    _say(f"Waiting for CI on {sha[:8]}…")

    fields = "databaseId,name,workflowName,status,conclusion,url"
    started = time.time()
    seen: dict[int, str] = {}
    runs: list[dict] = []
    while True:
        p = _gh("run", "list", "--commit", sha, "--json", fields, "--limit", "50")
        if p.returncode != 0:
            _say(f"⚠ gh run list failed: {p.stderr.strip() or p.stdout.strip()}. Skipping.")
            return 0
        runs = json.loads(p.stdout or "[]")
        if not runs:
            if time.time() - started > appear_timeout:
                _say(f"No workflow runs started for {sha[:8]} within {appear_timeout}s. Was it pushed?")
                return 0
            time.sleep(5)
            continue
        for r in runs:
            label = f"{r['status']}" + (f" ({r['conclusion']})" if r.get("conclusion") else "")
            if seen.get(r["databaseId"]) != label:
                seen[r["databaseId"]] = label
                _say(f"  {r.get('workflowName') or r['name']}: {label}")
        if all(r["status"] == "completed" for r in runs):
            break
        if time.time() - started > timeout:
            _say(f"✗ CI still running after {timeout // 60} minutes.")
            return 1
        time.sleep(poll)

    failed = [r for r in runs if r.get("conclusion") not in OK]
    if not failed:
        _say(f"✓ All {len(runs)} CI run(s) passed.")
        return 0
    _say(f"✗ {len(failed)} CI run(s) failed:")
    for r in failed:
        _say(f"\n=== {r.get('workflowName') or r['name']} — {r.get('conclusion')} — {r['url']}")
        logs = _gh("run", "view", str(r["databaseId"]), "--log-failed")
        lines = (logs.stdout or logs.stderr).splitlines()
        for line in lines[-150:]:
            # gh prefixes each line with "job\tstep\t"; keep the message
            _say(line.split("\t", 2)[-1])
    return 1


def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="grove ci-wait", description=__doc__)
    ap.add_argument("--timeout", type=int, default=3600, help="give up after this many seconds")
    ap.add_argument("--appear-timeout", type=int, default=90, help="seconds to wait for runs to show up")
    a = ap.parse_args(argv)
    try:
        return wait(appear_timeout=a.appear_timeout, timeout=a.timeout)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
