#!/usr/bin/env python3
"""Safe manual fallback collector. Refuses to run if today exists on GitHub or Actions is active."""
import argparse, json, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collectors"))
from common import today, read_json, compress_request_log, UA

REPO_SLUG = "clearfeedlabs/clearfeed-daily-archive"
WORKFLOW_FILE = "daily-archive.yml"

def run_cmd(cmd, check=True):
    return subprocess.run(cmd, cwd=str(ROOT), check=check, text=True, capture_output=True)

def actions_in_progress():
    for st in ("in_progress", "queued"):
        url = f"https://api.github.com/repos/{REPO_SLUG}/actions/workflows/{WORKFLOW_FILE}/runs?status={st}&per_page=5"
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                runs = data.get("workflow_runs") or []
                if runs:
                    return True, f"GitHub Actions run #{runs[0].get('run_number')} is {st} ({runs[0].get('html_url')})"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            return True, f"Could not verify GitHub Actions status (HTTP {e.code}); refusing to risk duplicate run."
        except Exception as e:
            return True, f"Could not verify GitHub Actions status ({e}); refusing to risk duplicate run."
    return False, ""

def day_exists_on_origin(day):
    r = run_cmd(["git", "cat-file", "-e", f"origin/main:snapshots/{day}/manifest.json"], check=False)
    return r.returncode == 0

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date", default=today(), help="Archive date in America/Chicago (YYYY-MM-DD)")
    p.add_argument("--skip-push", action="store_true", help="Collect and verify locally without pushing.")
    args = p.parse_args()
    day = args.date

    dirty = run_cmd(["git", "status", "--porcelain", "--untracked-files=no"]).stdout.strip()
    if dirty:
        print("ERROR: tracked files have uncommitted local changes:\n" + dirty, file=sys.stderr)
        return 2

    run_cmd(["git", "fetch", "origin", "main"])
    if day_exists_on_origin(day):
        print(f"Snapshot for {day} already exists on origin/main; refusing to collect.")
        return 0
    if (ROOT / "snapshots" / day / "manifest.json").exists():
        print(f"Local snapshot for {day} already exists; refusing to collect.")
        return 0

    busy, reason = actions_in_progress()
    if busy:
        print(f"Refusing to run fallback: {reason}", file=sys.stderr)
        return 3

    run_cmd(["git", "pull", "--rebase", "origin", "main"])
    subprocess.run([sys.executable, "-B", str(ROOT / "collectors" / "restore_state.py")], cwd=str(ROOT), check=True)

    t0 = time.monotonic()
    rc = subprocess.run([sys.executable, "-B", str(ROOT / "collectors" / "run_daily.py"), "--date", day], cwd=str(ROOT)).returncode
    elapsed = time.monotonic() - t0
    print(f"run_daily finished in {elapsed:.1f}s (exit={rc})")

    m = read_json(ROOT / "snapshots" / day / "manifest.json")
    if not m or "ats" not in m.get("sources", {}):
        print("FATAL: ATS snapshot missing after run_daily.", file=sys.stderr)
        return 1
    meta = (m["sources"]["ats"].get("metadata") or {})
    attempted = meta.get("boards_attempted") or 0
    succeeded = meta.get("boards_succeeded") or 0
    if attempted and succeeded < attempted * 0.9:
        print(f"FATAL: Too many ATS board failures ({succeeded}/{attempted} succeeded).", file=sys.stderr)
        return 1

    compress_request_log(day, keep_raw=False)
    subprocess.run([sys.executable, "-B", str(ROOT / "tests" / "test_archive.py")], cwd=str(ROOT), check=True)

    allow = [
        f"snapshots/{day}/manifest.json",
        f"snapshots/{day}/request_log.json.gz",
        "crosswalk/crosswalk_v0.csv",
        "crosswalk/review_queue.csv",
        "crosswalk/summary.json",
    ]
    for src in ("ats", "form_d", "formations", "weather", "warn"):
        fp = ROOT / "snapshots" / day / f"{src}-{day}.jsonl.gz"
        if fp.exists():
            allow.append(f"snapshots/{day}/{src}-{day}.jsonl.gz")

    run_cmd(["git", "add", *allow])
    run_cmd(["git", "add", "-u", "indexes/posting_duration_index.json"])
    subprocess.run([sys.executable, "-B", str(ROOT / "collectors" / "check_commit_safety.py"), "--mode", "daily", "--date", day], cwd=str(ROOT), check=True)

    if args.skip_push:
        print("Dry/local mode (--skip-push): staged and verified, not committed or pushed.")
        return 0

    run_cmd(["git", "commit", "-m", f"Daily snapshot archive ({day}): ATS diff, Form D, formations, weather, crosswalk"])
    for attempt in range(3):
        run_cmd(["git", "fetch", "origin", "main"])
        if day_exists_on_origin(day):
            print(f"Another runner pushed {day} first; aborting push without force.")
            return 0
        run_cmd(["git", "pull", "--rebase", "origin", "main"])
        pr = run_cmd(["git", "push", "origin", "main"], check=False)
        if pr.returncode == 0:
            print(f"Pushed {day} successfully.")
            return 0
        time.sleep(2 * (attempt + 1))
    print("ERROR: git push failed after 3 attempts.", file=sys.stderr)
    return 1

if __name__ == "__main__":
    sys.exit(main())
