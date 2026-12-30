#!/usr/bin/env python3
"""Shared HTTP logging, normalization, and incremental snapshot storage."""
import os, sys, json, gzip, time, hashlib, re, csv, threading, fcntl, argparse
import urllib.request, urllib.error, urllib.parse, urllib.robotparser
from pathlib import Path
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from collections import Counter, defaultdict

ROOT = Path(os.environ.get("CLEARFEED_ARCHIVE_ROOT", Path(__file__).resolve().parents[1]))
UA = "ClearfeedLabs/1.0 (hello@clearfeedlabs.com)"
TZ = ZoneInfo("America/Chicago")
ATS_LIMIT = "A job posting open longer is not proof of hiring difficulty; disappearance of a posting does not prove a hire; labeled as posting duration."
SEC_LIMIT = "Not all companies file Form D. Information only; not investment advice."
FORM_LIMIT = "State formation records cover only CO, CT, and NY open data and may be published with a delay; some registered businesses never begin operating."
WEATHER_LIMIT = "Weather records reference previously collected public reports; preliminary storm reports may be revised, and coverage depends on the existing storm watch."
GENERAL_LIMIT = "Coverage is limited to the collected public sources and observation dates. Not all companies file Form D. A job posting open longer is not proof of hiring difficulty; disappearance of a posting does not prove a hire; labeled as posting duration."

def today():
    return datetime.now(TZ).date().isoformat()

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()

def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)

def write_json(path, data):
    atomic_bytes(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())

def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default

def write_gz(path, rows):
    data = "".join(canonical(r) + "\n" for r in rows).encode()
    atomic_bytes(path, gzip.compress(data, compresslevel=9, mtime=0))

def read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]

def write_csv(path, rows, fields, limitations=GENERAL_LIMIT):
    import io
    fields = list(fields)
    if "limitations" not in fields:
        fields.append("limitations")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({**r, "limitations": r.get("limitations") or limitations})
    atomic_bytes(path, buf.getvalue().encode())

def read_csv(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def clean(x):
    if x is None:
        return ""
    if isinstance(x, (list, tuple)):
        return "; ".join(filter(None, (clean(v) for v in x)))
    if isinstance(x, dict):
        return clean(x.get("name") or x.get("title") or "")
    s = re.sub(r"\s+", " ", str(x)).strip()
    s = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[email removed]", s)
    return s

SUFFIX = {"inc", "incorporated", "llc", "l l c", "corp", "corporation", "co", "company", "ltd", "limited", "lp", "llp", "plc", "pllc", "pc", "gmbh", "ag", "bv", "sa"}
def normalize_name(name):
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"\b(l)\.\s*(l)\.\s*(c)\.?", "llc", s)
    s = re.sub(r"\bl\.\s*p\.?", "lp", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    words = s.split()
    if words and words[0] == "the":
        words = words[1:]
    while words and words[-1] in SUFFIX:
        words.pop()
    return " ".join(words)

def suffix_class(name):
    s = re.sub(r"[^a-z0-9 ]", "", (name or "").lower().replace(".", ""))
    words = s.split()
    if not words:
        return ""
    t = words[-1]
    groups = {
        "corp": {"inc", "incorporated", "corp", "corporation"},
        "llc": {"llc", "pllc"},
        "lp": {"lp", "llp"},
        "ltd": {"ltd", "limited"},
    }
    for k, v in groups.items():
        if t in v:
            return k
    return ""

def domain_of(url):
    if not url:
        return ""
    try:
        h = (urllib.parse.urlsplit(url if "://" in url else "https://" + url).hostname or "").lower()
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h

class FetchError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Http:
    """Thread-safe and process-safe request logger with per-host throttling."""
    def __init__(self, day, phase="collection", total_timeout=None):
        self.day = day
        self.phase = phase
        self.total_timeout = float(total_timeout if total_timeout is not None else os.environ.get("CLEARFEED_HTTP_TOTAL_TIMEOUT", "60"))
        self.dir = ROOT / "snapshots" / day
        self.dir.mkdir(parents=True, exist_ok=True)
        (ROOT / "state").mkdir(parents=True, exist_ok=True)
        self.robots = {}
        self.robot_lock = threading.Lock()
        self.host_locks = defaultdict(threading.Lock)
        self.blocked = set()

    def _rate_key(self, host):
        if host == "sec.gov" or host.endswith(".sec.gov"):
            return "sec.gov"
        for suffix in ("recruitee.com", "personio.de", "personio.com", "teamtailor.com", "pinpointhq.com"):
            if host == suffix or host.endswith("." + suffix):
                return suffix
        return host

    def _wait(self, host, delay=None):
        key = self._rate_key(host)
        interval = 0.30 if key == "sec.gov" else 1.0
        if delay:
            interval = max(interval, delay)
        path = ROOT / "state" / "rate_limits.json"
        with open(ROOT / "state" / "rate_limits.lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = read_json(path, {})
                t = time.time()
                slot = max(t, data.get(key, 0))
                data[key] = slot + interval
                write_json(path, data)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
        if slot > time.time():
            time.sleep(slot - time.time())

    def _log(self, entry):
        with open(ROOT / "state" / "requests.lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                with open(self.dir / "requests.jsonl", "a", encoding="utf-8") as f:
                    f.write(canonical(entry) + "\n")
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def get(self, url, source, purpose="data", check_robots=False):
        if check_robots:
            self.ensure_robots(url, source)
        for attempt in range(3):
            try:
                return self._follow(url, source, purpose, attempt + 1, check_robots)
            except FetchError as e:
                if attempt < 2 and (e.status is None or e.status in (500, 502, 503, 504)):
                    time.sleep(2 * (attempt + 1))
                    continue
                raise

    def _follow(self, url, source, purpose, attempt, check_robots):
        opener = urllib.request.build_opener(NoRedirect())
        for hop in range(6):
            p = urllib.parse.urlsplit(url)
            if p.scheme != "https":
                raise FetchError("Refusing non-HTTPS URL: " + url, 400)
            host = (p.hostname or "").lower()
            if any(host == b or host.endswith("." + b) for b in ("linkedin.com", "indeed.com", "googleapis.com", "apify.com")):
                raise FetchError("Disallowed host: " + host, 400)
            key = self._rate_key(host)
            if key in self.blocked:
                raise FetchError("Source stopped after access refusal or rate limit: " + key, 429)
            rp = self.robots.get(host)
            delay = None
            if rp is not None:
                delays = []
                for ua in (UA, "*"):
                    try:
                        cd = rp.crawl_delay(ua)
                        if cd:
                            delays.append(float(cd))
                        rr = rp.request_rate(ua)
                        if rr and rr.requests:
                            delays.append(float(rr.seconds) / rr.requests)
                    except Exception:
                        pass
                delay = max(delays) if delays else None
            self._wait(host, delay)
            start = time.time()
            mono_start = time.monotonic()
            entry = {"requested_at": now(), "source": source, "phase": self.phase, "purpose": purpose,
                     "method": "GET", "url": url, "host": host, "attempt": attempt, "redirect_hop": hop,
                     "user_agent": UA, "status": None, "bytes": 0, "error": None}
            body = b""
            headers = {}
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "*/*"})
                try:
                    resp = opener.open(req, timeout=30)
                except urllib.error.HTTPError as e:
                    resp = e
                with resp:
                    entry["status"] = resp.status if hasattr(resp, "status") else resp.code
                    headers = resp.headers
                    if hasattr(resp, "fp") or getattr(resp, "_streamed", False):
                        chunks = []
                        while True:
                            if time.monotonic() - mono_start > self.total_timeout:
                                raise TimeoutError(f"Total request time exceeded {self.total_timeout:.1f}s")
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            chunks.append(chunk)
                        body = b"".join(chunks)
                    else:
                        body = resp.read()
                        if time.monotonic() - mono_start > self.total_timeout:
                            raise TimeoutError(f"Total request time exceeded {self.total_timeout:.1f}s")
                    entry["bytes"] = len(body)
                    if headers.get("Content-Encoding", "").lower() == "gzip":
                        body = gzip.decompress(body)
            except Exception as e:
                entry["error"] = f"{type(e).__name__}: {e}"
                entry["duration_ms"] = round((time.time() - start) * 1000)
                self._log(entry)
                raise FetchError(entry["error"], None)
            entry["duration_ms"] = round((time.time() - start) * 1000)
            self._log(entry)
            status = entry["status"]
            if status in (301, 302, 303, 307, 308) and headers.get("Location"):
                url = urllib.parse.urljoin(url, headers["Location"])
                if check_robots:
                    self.ensure_robots(url, source)
                continue
            if status == 429 or (status == 403 and key == "sec.gov"):
                self.blocked.add(key)
            if 200 <= status < 300:
                return body
            raise FetchError(f"HTTP {status}: {url}", status)
        raise FetchError("Too many redirects: " + url, 400)

    def ensure_robots(self, url, source):
        p = urllib.parse.urlsplit(url)
        host = (p.hostname or "").lower()
        with self.robot_lock:
            lock = self.host_locks[host]
        with lock:
            if host not in self.robots:
                rp = urllib.robotparser.RobotFileParser()
                robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
                try:
                    body = self._follow(robots_url, source, "robots", 1, False)
                    rp.parse(body.decode("utf-8", "replace").splitlines())
                except FetchError as e:
                    if e.status is not None and 400 <= e.status < 500 and e.status != 429:
                        rp.parse([])
                    else:
                        raise FetchError(f"Could not verify robots.txt for {host}: {e}", e.status or 503)
                self.robots[host] = rp
            rp = self.robots[host]
        if not rp.can_fetch(UA, url):
            raise FetchError("Disallowed by robots.txt: " + url, 403)

    def json(self, url, source, **kw):
        return json.loads(self.get(url, source, **kw).decode("utf-8-sig"))

def finalize_logs(day):
    d = ROOT / "snapshots" / day
    d.mkdir(parents=True, exist_ok=True)
    (ROOT / "state").mkdir(parents=True, exist_ok=True)
    with open(ROOT / "state" / "requests.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            p = d / "requests.jsonl"
            if (d / "request_log.json").exists():
                existing = read_json(d / "request_log.json", {}).get("requests", [])
            elif (d / "request_log.json.gz").exists():
                existing = json.loads(gzip.decompress((d / "request_log.json.gz").read_bytes())).get("requests", [])
            else:
                existing = []
            pending = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
            entries = existing + pending
            for i, e in enumerate(entries, 1):
                e["request_number"] = i
            out = {
                "date": day,
                "total_requests": len(entries),
                "by_source": dict(sorted(Counter(e["source"] for e in entries).items())),
                "by_phase": dict(sorted(Counter(e["phase"] for e in entries).items())),
                "by_status": dict(sorted(Counter(str(e["status"]) for e in entries).items())),
                "requests": entries,
                "limitations": "Counts include retries, redirects, robots.txt requests, discovery probes, and failed requests made by this archive. Earlier storm-watch requests are not included.",
            }
            atomic_bytes(d / "request_log.json", (canonical(out) + "\n").encode())
            if p.exists():
                p.unlink()
            return out
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)

def load_state(source):
    p = ROOT / "state" / f"{source}.jsonl.gz"
    return {r["entity_id"]: r for r in read_gz(p)} if p.exists() else {}

def save_snapshot(day, source, records, limitations, successful_partitions=None,
                  mode="complete", metadata=None, errors=None):
    """Persist baseline or changes. records: entity_id -> (partition, normalized fields).
    mode=complete removes missing records only in successfully fetched partitions.
    mode=accumulate retains historical event records outside the current query window.
    """
    state_dir = ROOT / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    with open(state_dir / "snapshot.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = ROOT / "snapshots" / day
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{source}-{day}.jsonl.gz"
        if path.exists():
            raise RuntimeError(f"Snapshot already exists; refusing to overwrite {path}")
        meta_path = state_dir / f"{source}.meta.json"
        previous_meta = read_json(meta_path, {})
        if previous_meta.get("last_date", "") > day:
            raise RuntimeError("Cannot write a snapshot earlier than the latest state")
        previous = load_state(source)
        first = not previous_meta.get("initialized", False)
        fetched = now()
        changes = []
        current = dict(previous)

        def emit(eid, fields, change, ts):
            return {"source": source, "entity_id": eid, "fetched_at": ts,
                    "content_hash": digest(fields), "change_type": change,
                    "normalized_fields": fields, "limitations": limitations}

        for eid in sorted(records):
            partition, fields = records[eid]
            h = digest(fields)
            old = previous.get(eid)
            if old is None:
                changes.append(emit(eid, fields, "baseline" if first else "added", fetched))
            elif old["content_hash"] != h:
                changes.append(emit(eid, fields, "modified", fetched))
            current[eid] = {"entity_id": eid, "partition": partition, "content_hash": h,
                            "normalized_fields": fields, "fetched_at": fetched}
        if mode == "complete":
            for eid in sorted(set(previous) - set(records)):
                old = previous[eid]
                if successful_partitions is None or old["partition"] in successful_partitions:
                    changes.append(emit(eid, old["normalized_fields"], "removed", fetched))
                    del current[eid]

        write_gz(path, changes)
        write_gz(state_dir / f"{source}.jsonl.gz", (current[k] for k in sorted(current)))
        successful = successful_partitions is None or bool(successful_partitions) or bool(records)
        write_json(meta_path, {"initialized": bool(previous_meta.get("initialized")) or successful,
                               "last_date": day, "limitations": limitations})
        manifest_path = d / "manifest.json"
        manifest = read_json(manifest_path, {"date": day, "timezone": "America/Chicago", "sources": {}, "limitations": GENERAL_LIMIT})
        counts = Counter(c["change_type"] for c in changes)
        manifest["sources"][source] = {
            "file": path.name,
            "mode": "baseline" if first else "diff",
            "fetched_at": fetched,
            "observed_records": len(records),
            "active_records": len(current),
            "stored_records": len(changes),
            "changes": {k: counts.get(k, 0) for k in ("baseline", "added", "modified", "removed")},
            "compressed_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "errors": errors or [],
            "metadata": metadata or {},
            "limitations": limitations,
        }
        logs = finalize_logs(day)
        manifest["total_http_requests"] = logs["total_requests"]
        manifest["request_log"] = "request_log.json"
        write_json(manifest_path, manifest)
        return manifest["sources"][source]

def refresh_manifest(day):
    logs = finalize_logs(day)
    p = ROOT / "snapshots" / day / "manifest.json"
    m = read_json(p, {"date": day, "timezone": "America/Chicago", "sources": {}, "limitations": GENERAL_LIMIT})
    m["total_http_requests"] = logs["total_requests"]
    m["request_log"] = "request_log.json"
    write_json(p, m)
    return m


def compress_request_log(day, keep_raw=False):
    logs = finalize_logs(day)
    d = ROOT / "snapshots" / day
    raw_path = d / "request_log.json"
    gz_path = d / "request_log.json.gz"
    raw_bytes = raw_path.read_bytes()
    gz_bytes = gzip.compress(raw_bytes, compresslevel=9, mtime=0)
    atomic_bytes(gz_path, gz_bytes)
    gz_sha = hashlib.sha256(gz_bytes).hexdigest()
    mp = d / "manifest.json"
    m = read_json(mp, {"date": day, "timezone": "America/Chicago", "sources": {}, "limitations": GENERAL_LIMIT})
    m["total_http_requests"] = logs["total_requests"]
    m["request_log"] = "request_log.json.gz"
    m["request_log_sha256"] = gz_sha
    write_json(mp, m)
    if not keep_raw and raw_path.exists():
        raw_path.unlink()
    return {"raw_bytes": len(raw_bytes), "compressed_bytes": len(gz_bytes), "sha256": gz_sha, "total_requests": logs["total_requests"]}

def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--date", default=today(), help="Archive date in America/Chicago (YYYY-MM-DD)")
    return p
