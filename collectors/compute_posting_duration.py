#!/usr/bin/env python3
"""Track observed ATS posting duration; publish aggregates only with at least 30 closed postings."""
import json, statistics
from common import *

MIN_CELL=30

def run(day=None):
    days=sorted(p.name for p in (ROOT/"snapshots").iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}",p.name))
    if day: days=[d for d in days if d<=day]
    postings={}
    observed_days=[]
    for d in days:
        folder=ROOT/"snapshots"/d
        manifest=read_json(folder/"manifest.json",{})
        info=manifest.get("sources",{}).get("ats")
        if not info: continue
        observed_days.append(d)
        successful={b["board"] for b in info.get("metadata",{}).get("boards",[]) if b["status"]=="ok"}
        for r in read_gz(folder/info["file"]):
            eid=r["entity_id"];f=r["normalized_fields"];change=r["change_type"]
            if change in ("baseline","added"):
                postings[eid]=dict(entity_id=eid,first_seen=d,last_seen=d,closed_date="",
                                   status="open",left_censored=change=="baseline",**{
                       k:f.get(k,"") for k in ("ats_vendor","ats_board_slug","company_name","title","role_family","seniority","metro","employer_size_band")})
            elif change=="modified":
                if eid in postings:
                    for k in ("company_name","title","role_family","seniority","metro","employer_size_band"):
                        postings[eid][k]=f.get(k,"")
            elif change=="removed":
                if eid in postings:
                    postings[eid]["closed_date"]=d
                    postings[eid]["status"]="closed"
        for p in postings.values():
            if p["status"]=="open" and p["ats_vendor"]+":"+p["ats_board_slug"] in successful:
                p["last_seen"]=d
    rows=[]
    for eid in sorted(postings):
        p=postings[eid]
        p["days_open"]=(datetime.fromisoformat(p["last_seen"]).date()-datetime.fromisoformat(p["first_seen"]).date()).days
        p["metric_label"]="posting duration"
        rows.append(p)

    cells=defaultdict(list)
    dimensions=["employer_size_band","role_family","seniority","metro"]
    for p in rows:
        for dim in dimensions:
            cells[(dim,p[dim] or "unknown")].append(p)
        cells[("combined"," | ".join(p[d] or "unknown" for d in dimensions))].append(p)

    elapsed=(datetime.fromisoformat(observed_days[-1]).date()-datetime.fromisoformat(observed_days[0]).date()).days if observed_days else 0
    metrics=[]
    for (dim,value),items in sorted(cells.items()):
        closed=[p["days_open"] for p in items if p["status"]=="closed"]
        enough=len(closed)>=MIN_CELL
        metrics.append(dict(dimension=dim,value=value,closed_postings=len(closed),
                            open_postings=len(items)-len(closed),
                            median_days_open=statistics.median(closed) if enough else None,
                            status="eligible" if enough else "suppressed: fewer than 30 closed postings",
                            metric_label="posting duration"))
    out=ROOT/"indexes";out.mkdir(parents=True,exist_ok=True)
    fields=["entity_id","ats_vendor","ats_board_slug","company_name","title","first_seen","last_seen","closed_date",
            "days_open","status","left_censored","employer_size_band","role_family","seniority","metro","metric_label"]
    write_csv(out/"posting_duration.csv",rows,fields,ATS_LIMIT)
    missing=[]
    if observed_days:
        d=datetime.fromisoformat(observed_days[0]).date()
        end=datetime.fromisoformat(observed_days[-1]).date()
        while d<=end:
            if d.isoformat() not in observed_days: missing.append(d.isoformat())
            d+=timedelta(days=1)
    result=dict(collection_began=observed_days[0] if observed_days else None,
                as_of=observed_days[-1] if observed_days else None,
                observed_days=len(observed_days),missing_days=missing,
                postings=len(rows),open_postings=sum(p["status"]=="open" for p in rows),
                closed_postings=sum(p["status"]=="closed" for p in rows),
                minimum_closed_postings_per_cell=MIN_CELL,
                first_public_release_eligible=elapsed>=90 and any(m["median_days_open"] is not None for m in metrics),
                metric_label="posting duration",cells=metrics,
                limitations=ATS_LIMIT+" Postings already open on the first collection day are left-censored. Employer size is unknown unless supplied by an independent source.")
    write_json(out/"posting_duration_index.json",result)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date",default=None)
    a=p.parse_args()
    r=run(a.date)
    print(json.dumps({k:v for k,v in r.items() if k!="cells"},indent=2))
