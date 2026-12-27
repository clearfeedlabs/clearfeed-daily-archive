#!/usr/bin/env python3
"""Reference existing local storm-watch outputs without making network requests."""
import json, hashlib
from common import *

CONFIG=ROOT/"weather_sources.json"

def extract(path,kind):
    records={}
    if kind=="nws":
        data=json.loads(path.read_text())
        for feature in (data if isinstance(data,list) else data.get("features",[])):
            p=feature.get("properties") or {}
            ident=p.get("id") or feature.get("id")
            if not ident: continue
            f={k:clean(p.get(k)) for k in ("event","severity","urgency","certainty","status","messageType","areaDesc","sent","effective","expires","ends")}
            f["source_url"]=p.get("@id") or feature.get("id") or ""
            records["nws:"+str(ident)]=("nws",f)
    elif kind=="spc":
        m=re.search(r"spc-(\d{6})-(hail|wind|torn)\.csv$",path.name)
        ds=datetime.strptime(m.group(1),"%y%m%d").date().isoformat() if m else ""
        for r in read_csv(path):
            f={"report_date":ds,"report_type":m.group(2) if m else "",
               "time_utc":clean(r.get("Time")),"location":clean(r.get("Location")),
               "county":clean(r.get("County")),"state":clean(r.get("State")),
               "latitude":clean(r.get("Lat")),"longitude":clean(r.get("Lon")),
               "magnitude":clean(r.get("Size") or r.get("Speed") or r.get("F_Scale")),
               "source_url":"https://www.spc.noaa.gov/climo/reports/"}
            ident=digest({k:f[k] for k in ("report_date","report_type","time_utc","location","state","latitude","longitude")})[:24]
            records["spc:"+ident]=("spc",f)
    return records

def run(day):
    cfg=read_json(CONFIG,{})
    files=[]
    for spec in cfg.get("patterns",[]):
        pattern=spec["glob"].replace("{date}",day).replace("{spc_date}",datetime.fromisoformat(day).strftime("%y%m%d"))
        for p in sorted(Path("/").glob(pattern.lstrip("/"))):
            if p.is_file():
                files.append((p,spec))
    records={}; refs=[]; seen=set()
    for p,spec in files:
        if str(p) in seen: continue
        seen.add(str(p))
        modified=datetime.fromtimestamp(p.stat().st_mtime,TZ)
        if spec.get("date_mode","modified")=="modified" and modified.date().isoformat()!=day:
            continue
        kind=spec["kind"]
        extracted=extract(p,kind)
        records.update(extracted)
        refs.append({"path":str(p),"kind":kind,"bytes":p.stat().st_size,
                     "modified_at":modified.isoformat(timespec="seconds"),
                     "sha256":hashlib.sha256(p.read_bytes()).hexdigest(),
                     "normalized_records":len(extracted)})
    return save_snapshot(day,"weather",records,WEATHER_LIMIT,mode="accumulate",
        metadata={"status":"available" if refs else "no_local_output_for_date",
                  "references":refs,"network_requests":0,
                  "note":"Reads existing storm-watch files only. The existing 7:00 AM routine is unchanged."})

if __name__=="__main__":
    a=parser(__doc__).parse_args()
    try: print(json.dumps(run(a.date),indent=2))
    finally: refresh_manifest(a.date)
