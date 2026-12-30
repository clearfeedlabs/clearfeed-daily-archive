#!/usr/bin/env python3
"""Verify staged git files against allowlist, privacy rules, and secret patterns."""
import argparse, gzip, os, re, subprocess, sys
from pathlib import Path

FORBIDDEN_PATTERNS = [
    re.compile(r"(^|/)private(/|$)", re.I),
    re.compile(r"(^|/)state(/|$)", re.I),
    re.compile(r"form_?d[_-]ats[_-]match", re.I),
    re.compile(r"funded[_-]?(?:and[_-]?)?hiring", re.I),
    re.compile(r"\.sqlite$", re.I),
    re.compile(r"(^|/)\.env(\..+)?$"),
    re.compile(r"\.(pem|key)$", re.I),
    re.compile(r"(^|/)secrets(/|$)", re.I),
    re.compile(r"snapshots/[^/]+/request_log\.json$"),
    re.compile(r"snapshots/[^/]+/requests\.jsonl$"),
]

SECRET_PATTERNS = {
    "private_key": rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "github": rb"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}",
    "apify": rb"apify_api_[A-Za-z0-9]{20,}",
    "openai": rb"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9]{24,}",
    "stripe": rb"\b(?:sk|rk)_live_[A-Za-z0-9]{10,}",
    "aws": rb"\bAKIA[0-9A-Z]{16}\b",
    "jwt": rb"\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}",
    "google": rb"\bAIza[0-9A-Za-z_-]{30,}",
}

def allowed_for_mode(path, mode, day):
    if mode == "daily":
        if not day:
            raise ValueError("--date is required for --mode daily")
        allowed_exact = {
            "crosswalk/crosswalk_v0.csv",
            "crosswalk/review_queue.csv",
            "crosswalk/summary.json",
            "indexes/posting_duration_index.json",
            f"snapshots/{day}/manifest.json",
            f"snapshots/{day}/request_log.json.gz",
            f"snapshots/{day}/ats-{day}.jsonl.gz",
            f"snapshots/{day}/form_d-{day}.jsonl.gz",
            f"snapshots/{day}/formations-{day}.jsonl.gz",
            f"snapshots/{day}/weather-{day}.jsonl.gz",
            f"snapshots/{day}/warn-{day}.jsonl.gz",
        }
        return path in allowed_exact
    if mode == "seeds":
        return path in {
            "seeds/ats_boards_seed.csv",
            "seeds/ats_board_regions.csv",
            "seeds/discovery_history.json",
            "seeds/discovery_summary.json",
        }
    return True

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("daily", "seeds", "any"), default="any")
    p.add_argument("--date", default="")
    p.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    args = p.parse_args()

    repo = Path(args.repo)
    staged = subprocess.check_output(
        ["git", "-C", str(repo), "diff", "--cached", "--name-only"], text=True
    ).splitlines()
    staged = [s.strip() for s in staged if s.strip()]

    errors = []
    for fn in staged:
        for pat in FORBIDDEN_PATTERNS:
            if pat.search(fn):
                errors.append(f"FORBIDDEN PATH STAGED: {fn}")
        if not allowed_for_mode(fn, args.mode, args.date):
            errors.append(f"PATH OUTSIDE ALLOWLIST ({args.mode}): {fn}")

    env_secrets = {
        k: v.encode()
        for k, v in os.environ.items()
        if len(v) >= 8 and re.search(r"TOKEN|SECRET|PASSWORD|KEY", k) and k != "GITHUB_TOKEN"
    }
    if os.environ.get("GITHUB_TOKEN") and len(os.environ["GITHUB_TOKEN"]) >= 8:
        env_secrets["GITHUB_TOKEN"] = os.environ["GITHUB_TOKEN"].encode()

    for fn in staged:
        fp = repo / fn
        if not fp.is_file():
            continue
        data = fp.read_bytes()
        if fn.endswith(".gz"):
            try:
                data = gzip.decompress(data)
            except Exception as e:
                errors.append(f"INVALID GZIP ({fn}): {e}")
                continue
        for name, pat in SECRET_PATTERNS.items():
            if re.search(pat, data):
                errors.append(f"SECRET PATTERN ({name}) in {fn}")
        for name, val in env_secrets.items():
            if val in data:
                errors.append(f"ENV SECRET ({name}) in {fn}")

    print(f"check_commit_safety: mode={args.mode} staged={len(staged)} errors={len(errors)}")
    for e in errors:
        print("  ERROR:", e, file=sys.stderr)
    return 1 if errors else 0

if __name__ == "__main__":
    sys.exit(main())
