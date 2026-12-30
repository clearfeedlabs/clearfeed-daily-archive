#!/usr/bin/env python3
"""Pull latest snapshots from GitHub into local archive and rebuild local state."""
import argparse, json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collectors"))
from common import today, read_json

def run_cmd(cmd):
    return subprocess.run(cmd, cwd=str(ROOT), check=True, text=True, capture_output=True)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-pull", action="store_true", help="Skip git pull; only rebuild state.")
    args = p.parse_args()

    if not args.no_pull:
        dirty = run_cmd(["git", "status", "--porcelain", "--untracked-files=no"]).stdout.strip()
        if dirty:
            print("ERROR: tracked files have uncommitted local changes; refusing to pull:\n" + dirty, file=sys.stderr)
            return 2
        run_cmd(["git", "fetch", "origin", "main"])
        run_cmd(["git", "pull", "--rebase", "origin", "main"])

    subprocess.run([sys.executable, "-B", str(ROOT / "collectors" / "restore_state.py")], cwd=str(ROOT), check=True)

    days = sorted(d.name for d in (ROOT / "snapshots").iterdir() if d.is_dir() and (d / "manifest.json").exists())
    latest = days[-1] if days else None
    m = read_json(ROOT / "snapshots" / latest / "manifest.json", {}) if latest else {}
    ats = m.get("sources", {}).get("ats", {})
    t = today()
    out = {
        "today_ct": t,
        "latest_snapshot": latest,
        "has_today": latest == t,
        "status": m.get("status"),
        "active_ats_postings": ats.get("active_records"),
        "boards_succeeded": (ats.get("metadata") or {}).get("boards_succeeded"),
        "head": run_cmd(["git", "rev-parse", "--short", "HEAD"]).stdout.strip(),
    }
    print(json.dumps(out, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
