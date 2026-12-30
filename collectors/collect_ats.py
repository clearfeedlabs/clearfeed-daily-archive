#!/usr/bin/env python3
"""Collect public job postings from eight documented ATS feeds."""
import json, re, hashlib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from common import *

VENDORS = ("greenhouse", "lever", "ashby", "recruitee", "personio", "teamtailor", "pinpoint", "polymer")
SEED = ROOT / "seeds" / "ats_boards_seed.csv"
SEED_FIELDS = ["ats_vendor", "ats_board_slug", "company_name", "state", "domain", "host", "seed_origin",
               "identity_verified", "status", "last_verified", "open_jobs_count"]

def board_id(b):
    return b["ats_vendor"] + ":" + b["ats_board_slug"]

def endpoint(b):
    v, s = b["ats_vendor"], b["ats_board_slug"]
    if v not in VENDORS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", s or ""):
        raise ValueError(f"Invalid board: {v}:{s}")
    q = quote(s, safe="")
    host = b.get("host") or ""
    if host and not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise ValueError("Invalid host")
    return {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{q}/jobs",
        "lever": f"https://api.lever.co/v0/postings/{q}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{q}",
        "recruitee": f"https://{q}.recruitee.com/api/offers/",
        "personio": f"https://{q}.jobs.personio.de/xml",
        "teamtailor": f"https://{host or q + '.teamtailor.com'}/jobs.rss",
        "pinpoint": f"https://{q}.pinpointhq.com/postings.json",
        "polymer": f"https://api.polymer.co/v1/hire/organizations/{q}/jobs",
    }[v]

ROLES = [
 ("Engineering", r"engineer|developer|software|devops|programmer|architect|security|sre\b"),
 ("Data & AI", r"\bdata\b|machine learning|\bai\b|scientist|analyst|analytics"),
 ("Product", r"product manager|product owner|product lead"),
 ("Design", r"design|ux\b|user research"),
 ("Sales", r"sales|account executive|business development|partnership"),
 ("Marketing", r"marketing|content|brand|communications|seo\b"),
 ("Customer Success & Support", r"customer|support|success"),
 ("People & Recruiting", r"recruit|talent|people|human resources|\bhr\b"),
 ("Finance & Legal", r"finance|financial|account(ant|ing)|legal|counsel|controller|tax\b"),
 ("Operations", r"operations|supply chain|logistics|procurement|program manager|project manager"),
]
METROS = [
 ("New York", r"new york|\bnyc\b|brooklyn|manhattan"),
 ("San Francisco Bay Area", r"san francisco|bay area|oakland|palo alto|mountain view|san jose|menlo park|sunnyvale"),
 ("Seattle", r"seattle|bellevue"),
 ("Austin", r"austin"), ("Boston", r"boston|cambridge, ma"),
 ("Chicago", r"chicago"), ("Los Angeles", r"los angeles"),
 ("Denver", r"denver|boulder"), ("Washington, DC", r"washington,? d\.?c\.?"),
 ("Atlanta", r"atlanta"), ("Dallas", r"dallas"), ("Houston", r"houston"),
 ("Miami", r"miami"), ("London", r"london"), ("Berlin", r"berlin"),
 ("Amsterdam", r"amsterdam"), ("Dublin", r"dublin"), ("Toronto", r"toronto"),
 ("Paris", r"paris"), ("Singapore", r"singapore"), ("Bengaluru", r"bengaluru|bangalore"),
 ("Stockholm", r"stockholm"),
]
def classify(title, department=""):
    for text in (title, department):
        for name, pat in ROLES:
            if re.search(pat, text or "", re.I):
                return name
    return "Other"

def seniority(title):
    t = (title or "").lower()
    for name, pat in [
        ("intern", r"\bintern(ship)?\b|working student|praktik"),
        ("executive", r"\bchief\b|\bvp\b|vice president|\bhead of\b|\bcto\b|\bcfo\b"),
        ("director", r"\bdirector\b"),
        ("manager", r"\bmanager\b|\blead\b"),
        ("staff/principal", r"\bstaff\b|\bprincipal\b"),
        ("senior", r"\bsenior\b|\bsr\.?\b"),
        ("entry", r"\bjunior\b|\bjr\.?\b|entry.level|graduate|associate"),
    ]:
        if re.search(pat, t):
            return name
    return "unspecified"

def metro(location):
    for name, pat in METROS:
        if re.search(pat, location or "", re.I):
            return name
    if re.search(r"remote|anywhere|distributed", location or "", re.I):
        return "Remote"
    return clean((location or "").split(",")[0].split(";")[0]) or "Unknown"

def local(tag):
    return tag.rsplit("}", 1)[-1]

def xt(el, path):
    if el is None:
        return ""
    cur = [el]
    for part in path.split("/"):
        nxt = []
        for c in cur:
            nxt.extend(ch for ch in list(c) if local(ch.tag) == part)
        cur = nxt
    return clean(cur[0].text) if cur else ""

def require_list(x):
    if not isinstance(x, list):
        raise ValueError("Unexpected ATS response structure")
    return x

def fetch_board(http, b):
    v = b["ats_vendor"]
    url = endpoint(b)
    source = "ats:" + v
    company = b.get("company_name") or b["ats_board_slug"]
    identity = ""
    jobs = []

    def add(jid, title, location="", department="", team="", job_url="", posted="", employment="", workplace="", **extra):
        if jid is None or str(jid) == "":
            raise ValueError("Posting missing identifier")
        title = clean(title)
        location = clean(location)
        department = clean(department)
        f = {
            "ats_vendor": v, "ats_board_slug": b["ats_board_slug"], "job_id": str(jid),
            "company_name": clean(company), "title": title, "department": department,
            "team": clean(team), "location": location, "metro": metro(location),
            "role_family": classify(title, department), "seniority": seniority(title),
            "employment_type": clean(employment), "workplace_type": clean(workplace),
            "posted_at": clean(posted), "job_url": clean(job_url),
            "employer_size_band": "unknown",
        }
        f.update(extra)
        jobs.append(f)

    if v == "greenhouse":
        data = http.json(url, source, check_robots=True)
        for j in require_list(data.get("jobs")):
            if j.get("company_name"):
                identity = clean(j["company_name"])
            add(j.get("id"), j.get("title"), (j.get("location") or {}).get("name"),
                clean((j.get("departments") or [{}])[0]) if j.get("departments") else "",
                job_url=j.get("absolute_url"), posted=j.get("first_published"))
    elif v == "lever":
        skip = 0
        while True:
            page_url = url if skip == 0 else url + f"&skip={skip}&limit=100"
            # Use explicit pagination from the first request onward for consistent page sizes.
            page_url = url + f"&skip={skip}&limit=100"
            data = require_list(http.json(page_url, source, check_robots=True))
            for j in data:
                c = j.get("categories") or {}
                posted = j.get("createdAt")
                if isinstance(posted, (int, float)):
                    posted = datetime.fromtimestamp(posted / 1000, timezone.utc).isoformat()
                add(j.get("id"), j.get("text"), c.get("allLocations") or c.get("location"),
                    c.get("department"), c.get("team"), j.get("hostedUrl"), posted,
                    c.get("commitment"), j.get("workplaceType"))
            if len(data) < 100:
                break
            skip += 100
            if skip >= 10000:
                raise ValueError("Lever pagination limit reached; refusing partial snapshot")
    elif v == "ashby":
        data = http.json(url, source, check_robots=True)
        for j in require_list(data.get("jobs")):
            if j.get("isListed") is False:
                continue
            add(j.get("id"), j.get("title"), j.get("location"), j.get("department"), j.get("team"),
                j.get("jobUrl"), j.get("publishedAt"), j.get("employmentType"),
                j.get("workplaceType") or ("remote" if j.get("isRemote") else ""))
    elif v == "recruitee":
        data = http.json(url, source, check_robots=True)
        for j in require_list(data.get("offers")):
            if j.get("status") and j["status"] != "published":
                continue
            identity = clean(j.get("company_name")) or identity
            add(j.get("id"), j.get("title"), j.get("location") or ", ".join(filter(None,[j.get("city"),j.get("country")])),
                j.get("department"), job_url=j.get("careers_url"), posted=j.get("published_at"),
                employment=j.get("employment_type_code"),
                workplace="remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "onsite" if j.get("on_site") else "")
    elif v == "personio":
        root = ET.fromstring(http.get(url, source, check_robots=True))
        if local(root.tag) != "workzag-jobs":
            raise ValueError("Unexpected Personio response")
        for j in root:
            if local(j.tag) != "position":
                continue
            jid = xt(j, "id")
            offices = [xt(j, "office")] + [clean(o.text) for a in j if local(a.tag)=="additionalOffices" for o in a]
            sub = re.sub(r"\s*-\s*\d+$", "", xt(j, "subcompany"))
            identity = sub or identity
            add(jid, xt(j,"name"), [o for o in offices if o], xt(j,"department"), xt(j,"recruitingCategory"),
                f"https://{b['ats_board_slug']}.jobs.personio.de/job/{jid}", xt(j,"createdAt"),
                xt(j,"schedule") or xt(j,"employmentType"))
    elif v == "teamtailor":
        root = ET.fromstring(http.get(url, source, check_robots=True))
        if local(root.tag) != "rss":
            raise ValueError("Unexpected Teamtailor response")
        channel = root.find("channel")
        identity = xt(channel, "title")
        for j in (channel if channel is not None else []):
            if local(j.tag) != "item":
                continue
            link = xt(j,"link")
            m = re.search(r"/jobs/(\d+)", link)
            jid = m.group(1) if m else (xt(j,"guid") or link)
            locs=[]
            for child in j.iter():
                if local(child.tag)=="location":
                    locs.append(", ".join(filter(None,[xt(child,"city") or xt(child,"name"),xt(child,"country")])))
            add(jid,xt(j,"title"),locs,xt(j,"department"),xt(j,"role"),link,xt(j,"pubDate"),
                workplace=xt(j,"remoteStatus"))
    elif v == "pinpoint":
        data = http.json(url, source, check_robots=True)
        for j in require_list(data.get("data")):
            l=j.get("location") or {}
            job=j.get("job") or {}
            add(j.get("id"),j.get("title"),", ".join(dict.fromkeys(filter(None,[l.get("city"),l.get("province"),l.get("name")]))),
                job.get("department"),job.get("division"),j.get("url"),"",
                j.get("employment_type_text") or j.get("employment_type"),j.get("workplace_type"))
    elif v == "polymer":
        for page in range(1,101):
            data=http.json(url if page==1 else url+f"?page={page}",source,check_robots=True)
            meta=data.get("meta") or {}
            identity=clean(meta.get("organization_name")) or identity
            for j in require_list(data.get("items")):
                add(j.get("id"),j.get("title"),
                    j.get("display_location") or ", ".join(filter(None,[j.get("city"),j.get("state_region"),j.get("country")])),
                    j.get("department"),j.get("job_category_name"),j.get("job_post_url"),j.get("published_at"),
                    j.get("kind_pretty"),j.get("remoteness_pretty"))
            if meta.get("is_last") is not False or not meta.get("next_page"):
                break
        else:
            raise ValueError("Polymer pagination limit reached; refusing partial snapshot")

    unique={}
    for j in jobs:
        unique[board_id(b)+":"+j["job_id"]]=j
    return unique, identity

def run(day, http=None):
    http=http or Http(day)
    boards=[b for b in read_csv(SEED) if b.get("status")=="verified"]
    if not boards:
        raise RuntimeError("No verified ATS seed boards")
    by_vendor=defaultdict(list)
    for b in boards:
        by_vendor[b["ats_vendor"]].append(b)
    def run_vendor_lane(vendor_boards):
        out=[]
        for b in vendor_boards:
            try:
                jobs, identity=fetch_board(http,b)
                out.append((b,jobs,identity,None))
            except Exception as e:
                out.append((b,{}, "",f"{type(e).__name__}: {e}"))
        return out
    records={}; successful=set(); errors=[]; board_results=[]
    vendor_groups=[by_vendor[v] for v in sorted(by_vendor)]
    with ThreadPoolExecutor(max_workers=max(1,len(vendor_groups))) as pool:
        for lane_out in pool.map(run_vendor_lane,vendor_groups):
            for b,jobs,identity,error in lane_out:
                bid=board_id(b)
                if error:
                    errors.append({"board":bid,"error":error})
                else:
                    successful.add(bid)
                    for eid,f in jobs.items():
                        records[eid]=(bid,f)
                board_results.append({"board":bid,"status":"error" if error else "ok","postings":len(jobs)})
    return save_snapshot(day,"ats",records,ATS_LIMIT,successful_partitions=successful,errors=errors,
        metadata={"boards_attempted":len(boards),"boards_succeeded":len(successful),
                  "boards_with_postings":sum(x["postings"]>0 for x in board_results),"boards":board_results})

if __name__=="__main__":
    a=parser(__doc__).parse_args()
    try:
        r=run(a.date)
        print(json.dumps({k:v for k,v in r.items() if k!="metadata"},indent=2))
    finally:
        refresh_manifest(a.date)
