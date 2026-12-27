#!/usr/bin/env python3
"""Build and grow the ATS seed list using existing local boards and official public APIs."""
import json, re, argparse
from concurrent.futures import ThreadPoolExecutor
from common import *
from collect_ats import *

CANDIDATES=ROOT/"seeds"/"discovery_candidates.csv"
TRIED=ROOT/"seeds"/"discovery_history.json"
CAND_FIELDS=["company_name","state","seed_origin","ats_vendor","ats_board_slug","domain"]

def initial_boards():
    boards={}
    def add(v,s,name,origin,state="",domain="",host="",identity="false"):
        key=f"{v}:{s}"
        if key not in boards:
            boards[key]=dict(ats_vendor=v,ats_board_slug=s,company_name=name,state=state,domain=domain,host=host,
                             seed_origin=origin,identity_verified=identity,status="candidate",last_verified="",open_jobs_count="")
    base=Path("/workspace/funded-and-hiring")
    for fn in ("raw/ds-ats.json","raw/ds-ats-sched.json"):
        for j in read_json(base/fn,[]):
            if j.get("ats") in VENDORS and j.get("companySlug"):
                add(j["ats"],j["companySlug"],j.get("company") or j["companySlug"],"existing:funded-and-hiring/"+fn)
    for key,v in read_json(base/"raw/ats-probe-cache.json",{}).items():
        if v and v.get("ats") in VENDORS:
            add(v["ats"],v["slug"],v.get("board_name") or v["slug"],"existing:funded-and-hiring/ats-probe-cache",
                domain=domain_of(v.get("board_website")),identity="true")
    # Read explicit board URLs from the existing ATS Actor's input and documentation.
    patterns=[
        ("greenhouse",r"https://(?:boards|job-boards)\.greenhouse\.io/([A-Za-z0-9_-]+)"),
        ("lever",r"https://jobs\.lever\.co/([A-Za-z0-9_-]+)"),
        ("ashby",r"https://jobs\.ashbyhq\.com/([A-Za-z0-9_-]+)"),
        ("recruitee",r"https://([A-Za-z0-9_-]+)\.recruitee\.com"),
        ("personio",r"https://([A-Za-z0-9_-]+)\.jobs\.personio\.de"),
        ("pinpoint",r"https://([A-Za-z0-9_-]+)\.pinpointhq\.com"),
        ("polymer",r"https://jobs\.polymer\.co/([A-Za-z0-9_-]+)"),
    ]
    actor=Path("/workspace/ats-jobs-feed")
    for rel in (".actor/input_schema.json","README.md","docs/sources/polymer.md"):
        p=actor/rel
        if not p.exists(): continue
        text=p.read_text()
        for v,pat in patterns:
            for s in re.findall(pat,text):
                if s in ("embed","www","docs","api","jobs","acme"): continue
                names={"spotify":"Spotify","bunq":"bunq","ottonova":"Ottonova","workwithus":"Pinpoint"}
                add(v,s,names.get(s,s),"existing:ats-jobs-feed/"+rel)
    add("teamtailor","career","Teamtailor","existing:ats-jobs-feed/docs/sources/teamtailor.md",host="career.teamtailor.com",identity="true")
    for s in ("practice","sellscale"):
        add("polymer",s,s,"existing:ats-jobs-feed/docs/sources/polymer.md")
    return boards

def slugify(name):
    return re.sub(r"[^a-z0-9]","",normalize_name(name))

def build_candidates():
    out=[];seen=set()
    def add(name,state,origin):
        n=normalize_name(name)
        if not n or len(slugify(name))<3 or (n,state) in seen: return
        seen.add((n,state))
        out.append(dict(company_name=name,state=state,seed_origin=origin,ats_vendor="",ats_board_slug="",domain=""))
    for r in load_state("form_d").values():
        f=r["normalized_fields"]
        if not f.get("is_pooled_fund"):
            add(f["company_name"],f.get("state",""),"sec_form_d")
    # Earlier funded-and-hiring output is a local source of previously observed SEC issuers.
    for r in read_csv("/workspace/funded-and-hiring/sample-digest-ny.csv"):
        name=r.get("Company") or r.get("Company name") or r.get("company_name") or ""
        if r.get("Company type") and r.get("Company type")!="Operating company": continue
        if name and not re.search(r"\b(fund|funds|capital partners|series|trust)\b",name,re.I):
            add(name,"NY","existing:funded-and-hiring/sample-digest-ny")
    for r in load_state("formations").values():
        f=r["normalized_fields"]
        add(f["company_name"],f["state"],"formations:"+f["state"])
    write_csv(CANDIDATES,out,CAND_FIELDS,ATS_LIMIT)
    return out

def verify(http,b,discovered=False):
    b=dict(b)
    try:
        jobs,identity=fetch_board(http,b)
        v=b["ats_vendor"]
        if v=="greenhouse":
            try:
                meta=http.json(f"https://boards-api.greenhouse.io/v1/boards/{quote(b['ats_board_slug'],safe='')}/jobs".replace("/jobs",""),
                               "ats:greenhouse",purpose="board_identity",check_robots=True)
                identity=clean(meta.get("name")) or identity
            except FetchError:
                if discovered: raise
        if discovered:
            if not jobs:
                return None,"empty"
            if identity and normalize_name(identity)==normalize_name(b["company_name"]):
                b["identity_verified"]="true"
                b["company_name"]=identity
            else:
                # A guessed slug alone does not establish that two companies are the same.
                b["identity_verified"]="false"
                b["state"]=""
                b["domain"]=""
                b["company_name"]=identity or b["ats_board_slug"]
                b["seed_origin"] += "; identity unconfirmed"
        elif identity:
            if normalize_name(identity)==normalize_name(b["company_name"]) or not b["company_name"]:
                b["identity_verified"]="true"
            if b["company_name"].lower()==b["ats_board_slug"].lower():
                b["company_name"]=identity
        b.update(status="verified",last_verified=http.day,open_jobs_count=str(len(jobs)))
        return b,"verified"
    except FetchError as e:
        return None,f"http_{e.status}" if e.status else "network_error"
    except Exception as e:
        return None,type(e).__name__+": "+str(e)[:160]

def save_boards(boards):
    rows=sorted(boards.values(),key=lambda b:(b["ats_vendor"],b["ats_board_slug"]))
    write_csv(SEED,rows,SEED_FIELDS,ATS_LIMIT)

def run(day,max_companies=20,vendors=None,target=2000,import_csv=None):
    http=Http(day,phase="discovery")
    existing={board_id(b):b for b in read_csv(SEED)}
    boards=existing or initial_boards()
    if import_csv:
        for r in read_csv(import_csv):
            v=r.get("ats_vendor","");s=r.get("ats_board_slug","")
            if v in VENDORS and s and f"{v}:{s}" not in boards:
                boards[f"{v}:{s}"]=dict(ats_vendor=v,ats_board_slug=s,company_name=r.get("company_name") or s,
                    state=r.get("state",""),domain=r.get("domain",""),host=r.get("host",""),
                    seed_origin="import:"+Path(import_csv).name,identity_verified="false",status="candidate",
                    last_verified="",open_jobs_count="")
    tried=read_json(TRIED,{"attempts":{},"limitations":ATS_LIMIT})
    outcomes=Counter()

    pending=[b for b in boards.values() if b.get("status")!="verified" or b.get("last_verified")!=day]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for b,(verified,status) in zip(pending,pool.map(lambda b:verify(http,b),pending)):
            outcomes["seed:"+status]+=1
            if verified:
                boards[board_id(b)]=verified
            else:
                boards[board_id(b)]={**b,"status":"unavailable"}

    candidates=build_candidates()
    vendors=vendors or ["greenhouse","ashby","lever"]
    selected=[]
    # Alternate between funding issuers and state formations so both sources contribute.
    funding=[c for c in candidates if not c["seed_origin"].startswith("formations:")]
    formations=[c for c in candidates if c["seed_origin"].startswith("formations:")]
    ordered=[]
    for i in range(max(len(funding),len(formations))):
        if i<len(funding): ordered.append(funding[i])
        if i<len(formations): ordered.append(formations[i])
    for c in ordered:
        slug=slugify(c["company_name"])
        if all(f"{v}:{slug}" in tried["attempts"] or f"{v}:{slug}" in boards for v in vendors):
            continue
        selected.append(c)
        if len(selected)>=max_companies: break

    def probe(c):
        slug=slugify(c["company_name"])
        results=[]
        for v in vendors:
            key=f"{v}:{slug}"
            if key in boards or key in tried["attempts"]: continue
            b=dict(ats_vendor=v,ats_board_slug=slug,company_name=c["company_name"],state=c["state"],
                   domain="",host="",seed_origin=c["seed_origin"],identity_verified="false",
                   status="candidate",last_verified="",open_jobs_count="")
            found,status=verify(http,b,discovered=True)
            results.append((key,found,status))
            if found and found["identity_verified"]=="true":
                break
        return results

    active=sum(b["status"]=="verified" for b in boards.values())
    if active<target:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for results in pool.map(probe,selected):
                for key,found,status in results:
                    tried["attempts"][key]={"date":day,"status":status}
                    outcomes["discovery:"+status]+=1
                    if found:
                        boards[key]=found
    save_boards(boards)
    write_json(TRIED,tried)
    summary={"date":day,"verified_boards":sum(b["status"]=="verified" for b in boards.values()),
             "unavailable_boards":sum(b["status"]!="verified" for b in boards.values()),
             "candidate_companies":len(candidates),"companies_probed":len(selected),
             "target":target,"outcomes":dict(outcomes),"limitations":ATS_LIMIT}
    write_json(ROOT/"seeds"/"discovery_summary.json",summary)
    return summary

if __name__=="__main__":
    p=parser(__doc__)
    p.add_argument("--max-companies",type=int,default=20)
    p.add_argument("--vendors",default="greenhouse,ashby,lever")
    p.add_argument("--target",type=int,default=2000)
    p.add_argument("--import-csv",help="Optional CSV with ats_vendor, ats_board_slug, company_name columns")
    p.add_argument("--candidates-only",action="store_true")
    a=p.parse_args()
    try:
        if a.candidates_only:
            print(len(build_candidates()),"candidate companies")
        else:
            vs=[v.strip() for v in a.vendors.split(",") if v.strip()]
            if any(v not in VENDORS for v in vs): p.error("Unsupported vendor")
            print(json.dumps(run(a.date,a.max_companies,vs,a.target,a.import_csv),indent=2))
    finally:
        refresh_manifest(a.date)
