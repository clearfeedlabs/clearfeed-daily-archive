#!/usr/bin/env python3
"""Prepare latest open postings, latest changes, and status.json for release publishing."""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, GENERAL_LIMIT, read_json, write_json, today, now

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date", default=today())
    p.add_argument("--out-dir", required=True)
    p.add_argument("--runtime-seconds", type=float, default=None)
    args = p.parse_args()

    day = args.date
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    snap_dir = ROOT / "snapshots" / day
    manifest = read_json(snap_dir / "manifest.json")
    if not manifest:
        raise RuntimeError(f"Missing manifest for {day}")

    ats_info = manifest.get("sources", {}).get("ats") or {}
    state_ats = ROOT / "state" / "ats.jsonl.gz"
    changes_ats = snap_dir / (ats_info.get("file") or f"ats-{day}.jsonl.gz")
    if not state_ats.exists():
        raise RuntimeError("state/ats.jsonl.gz missing; run restore_state.py first")
    if not changes_ats.exists():
        raise RuntimeError(f"Missing daily ATS snapshot {changes_ats}")

    shutil.copy2(state_ats, out / "ats_current.jsonl.gz")
    shutil.copy2(changes_ats, out / "changes_latest.jsonl.gz")

    try:
        sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        sha = ""

    meta = ats_info.get("metadata") or {}
    status = {
        "date": day,
        "generated_at": now(),
        "timezone": "America/Chicago",
        "status": manifest.get("status", "unknown"),
        "runtime_seconds": round(args.runtime_seconds, 1) if args.runtime_seconds is not None else None,
        "commit_sha": sha,
        "ats": {
            "boards_attempted": meta.get("boards_attempted"),
            "boards_succeeded": meta.get("boards_succeeded"),
            "boards_with_postings": meta.get("boards_with_postings"),
            "observed_records": ats_info.get("observed_records"),
            "active_records": ats_info.get("active_records"),
            "stored_changes": ats_info.get("stored_records"),
            "changes": ats_info.get("changes"),
            "errors_count": len(ats_info.get("errors") or []),
            "compressed_bytes": ats_info.get("compressed_bytes"),
        },
        "sources": {
            k: {
                "observed_records": v.get("observed_records"),
                "stored_records": v.get("stored_records"),
                "errors_count": len(v.get("errors") or []),
            }
            for k, v in manifest.get("sources", {}).items()
        },
        "total_http_requests": manifest.get("total_http_requests"),
        "assets": {
            "ats_current": "ats_current.jsonl.gz",
            "changes_latest": "changes_latest.jsonl.gz",
            "status": "status.json",
        },
        "limitations": GENERAL_LIMIT,
    }
    write_json(out / "status.json", status)
    print(json.dumps(status, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
