#!/usr/bin/env python3
"""Collect company-level business formations from official CO, CT, and NY Socrata APIs."""
import json, re
from urllib.parse import urlencode
from concurrent.futures import ThreadPoolExecutor
from common import *
from robots_audit import AuditedHttp

# Dataset IDs reused from /workspace/biz-formation-feed/actor/src/states.ts.
SPECS={
 "CO":{"host":"https://data.colorado.gov","res":"4ykn-tg5h","date":"entityformdate","id":"entityid",
       "name":"entityname","type":"entitytype","status":"entitystatus","city":"principalcity",
       "fields":["entityid","entityname","entityformdate","entitytype","entitystatus","principalcity"],"extra":""},
 "CT":{"host":"https://data.ct.gov","res":"n7gp-d28j","date":"date_registration","id":"accountnumber",
       "name":"name","type":"business_type","status":"status","city":"billingcity",
       "fields":["id","accountnumber","name","date_registration","business_type","status","billingcity"],
       "extra":"status NOT IN ('Rejected','Reserved','Expired Reservation','Reserved Cancel','Removed','Pending Filing')"},
 "NY":{"host":"https://data.ny.gov","res":"n9v6-gdp6","date":"initial_dos_filing_date","id":"dos_id",
       "name":"current_entity_name","type":"entity_type","status":None,"city":"location_city",
       "fields":["dos_id","current_entity_name","initial_dos_filing_date","entity_type","location_city","jurisdiction","county"],
       "extra":"entity_type NOT LIKE 'RESERVATION OF%'"},
}

def normalize(state,r):
    s=SPECS[state]
    ident=clean(r.get(s["id"]) or r.get("id"))
    name=clean(r.get(s["name"]))
    typ=clean(r.get(s["type"]))
    if not ident or not name: return None
    # Exclude sole proprietorships and trade names that commonly identify individuals.
    if re.search(r"sole.?propri|trade.?name|assumed|fictitious|\bdba\b|individual",typ,re.I):
        return None
    return {
        "formation_id":f"{state}:{ident}","company_name":name,
        "company_name_normalized":normalize_name(name),"state":state,
        "formation_date":clean(r.get(s["date"]))[:10],"entity_type":typ,
        "status":clean(r.get(s["status"])) if s["status"] else "Active",
        "city":clean(r.get(s["city"])),
        "source_url":f"{s['host']}/resource/{s['res']}.json?"+urlencode({s["id"]:r.get(s["id"]) or ""}),
    }

def query(http,state,where,limit=0):
    s=SPECS[state]; out=[]; offset=0
    while True:
        size=min(2000,limit-len(out)) if limit else 2000
        if size<=0: break
        order=f"{s['date']} DESC, {s['id']} DESC"
        if state=="CT": order+=", id DESC"
        sql=f"SELECT {', '.join(s['fields'])} WHERE {where} ORDER BY {order} LIMIT {size} OFFSET {offset}"
        url=f"{s['host']}/resource/{s['res']}.json?"+urlencode({"$query":sql})
        data=http.json(url,"formations:"+state,check_robots=True)
        if not isinstance(data,list): raise ValueError("Unexpected Socrata response")
        out.extend(data)
        if len(data)<size: break
        offset+=len(data)
    return out

def run(day, days=7, limit=0):
    http=AuditedHttp(day)
    d=datetime.fromisoformat(day).date()
    cursor=read_json(ROOT/"state"/"formations.cursor.json",{})
    since=d-timedelta(days=days)
    if cursor.get("last_date"):
        since=min(since,datetime.fromisoformat(cursor["last_date"]).date()-timedelta(days=days))
    formd=load_state("form_d")

    def work(state):
        s=SPECS[state]
        try:
            http.preflight(s["host"],f"{s['host']}/resource/{s['res']}.json","formations:"+state)
            where=f"{s['date']} >= '{since.isoformat()}T00:00:00' AND {s['date']} < '{(d+timedelta(days=1)).isoformat()}T00:00:00'"
            if s["extra"]: where+=" AND "+s["extra"]
            rows=query(http,state,where,limit)
            recent_count=len(rows)
            # Look up older formations for issuers in the current Form D archive.
            names=set()
            for rec in formd.values():
                f=rec["normalized_fields"]
                if f.get("state")==state and not f.get("is_pooled_fund"):
                    name=f["company_name"].strip()
                    if name:
                        names.add(name.upper())
            names=sorted(names)
            matched=0
            for i in range(0,len(names),25):
                batch=names[i:i+25]
                quoted=",".join("'"+n.replace("'","''")+"'" for n in batch)
                w=f"upper({s['name']}) in ({quoted})"
                if s["extra"]: w+=" AND "+s["extra"]
                extra=query(http,state,w)
                rows.extend(extra); matched+=len(extra)
            result={}; excluded=0
            for r in rows:
                f=normalize(state,r)
                if f: result[f["formation_id"]]=(state,f)
                else: excluded+=1
            return state,result,{"recent_rows":recent_count,"form_d_lookup_rows":matched,"excluded_rows":excluded,
                                  "dataset":f"{s['host']}/resource/{s['res']}.json","capped":bool(limit and recent_count>=limit)},None
        except Exception as e:
            return state,{}, {},f"{type(e).__name__}: {e}"

    records={}; metadata={}; errors=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for state,result,meta,error in pool.map(work,SPECS):
            records.update(result);metadata[state]=meta
            if error: errors.append({"state":state,"error":error})
    if len(errors)==len(SPECS):
        raise RuntimeError("All formation sources failed: "+canonical(errors))
    result=save_snapshot(day,"formations",records,FORM_LIMIT,mode="accumulate",errors=errors,
        metadata={"robots":http.audit,"since":since.isoformat(),"until":day,"states":metadata,
                  "retention":"Historical formation records are retained when they leave the recent-filings window."})
    if not errors:
        write_json(ROOT/"state"/"formations.cursor.json",{"last_date":day,"limitations":FORM_LIMIT})
    return result

if __name__=="__main__":
    p=parser(__doc__)
    p.add_argument("--days",type=int,default=7)
    p.add_argument("--limit",type=int,default=0,help="Optional per-state cap; 0 means all recent filings")
    a=p.parse_args()
    try: print(json.dumps(run(a.date,a.days,a.limit),indent=2))
    finally: refresh_manifest(a.date)
