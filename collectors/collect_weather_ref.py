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


STORM_FIELDS = {
 "zip": ("ZIP Code","zip","ZIP","Zip Code"),
 "city": ("Town / City","City / Area","city","City","Town"),
 "county": ("County","county"),
 "state": ("State","state"),
 "latitude": ("Latitude","latitude","zip_lat","zipCentroidLat","Lat"),
 "longitude": ("Longitude","longitude","zip_lon","zipCentroidLon","Lon"),
 "event": ("Warning Type","eventType","event_type","Event"),
 "severity": ("Severity","severityTier","severity_tier","severity"),
 "max_wind_mph": ("Max Wind (mph)","maxWindMph","max_wind_mph"),
 "max_hail_in": ("Max Hail (in)","maxHailInches","max_hail_inches"),
 "event_date": ("eventDate","event_date_utc","Event Date","Date"),
 "warning_window_local": ("Warning Window (Local)","eventDateLocal"),
 "nws_office": ("NWS Office",),
 "source_url": ("Official NWS Alert Link","NWS Source Link","source_url","nwsWarningUrl","sourceUrls","sourceUrls/0"),
}
EXCLUDED_DIRS={"contacts","contact","drafts","outreach","raw","evergreen","secrets","__pycache__"}
EXCLUDED_NAME=re.compile(r"(contact|draft|outreach|tracker|recipient|email|outlet|pitch|newsroom|roofer|raw|secret)",re.I)

def folder_date(path,root):
    try:
        first=path.relative_to(root).parts[0]
    except (ValueError,IndexError):
        return None
    m=re.search(r"(?:^|-)(\d{4}-\d{2}-\d{2}|\d{8})(?:-|$)",first)
    if not m: return None
    try:
        return datetime.strptime(m.group(1).replace("-",""),"%Y%m%d").date().isoformat()
    except ValueError:
        return None

def safe_source(url):
    for part in re.split(r"[;\s]+",url or ""):
        try:
            p=urllib.parse.urlsplit(part)
        except ValueError:
            continue
        h=(p.hostname or "").lower()
        if p.scheme=="https" and any(h==d or h.endswith("."+d) for d in ("weather.gov","noaa.gov","fema.gov")):
            return clean(part)
    return ""

def extract_clean_csv(path,source_day):
    with path.open(newline="",encoding="utf-8-sig") as f:
        reader=csv.DictReader(f)
        headers=reader.fieldnames or []
        rows=list(reader)
    if any(re.search(r"e-?mail|phone|contact|recipient",h,re.I) for h in headers):
        return "excluded",{}
    if re.fullmatch(r"spc-\d{6}-(hail|wind|torn)\.csv",path.name):
        return "spc",extract(path,"spc")
    if "permit" in path.name.lower():
        return "permits",{}
    available=set(headers)
    mapping={k:next((a for a in aliases if a in available),None) for k,aliases in STORM_FIELDS.items()}
    onset=next((h for h in headers if h.startswith("Storm Onset")),None)
    if not mapping["event"] or not (mapping["state"] or mapping["county"] or mapping["zip"]):
        return "excluded",{}
    records={}
    for r in rows:
        f={k:clean(r.get(col)) if col else "" for k,col in mapping.items()}
        if onset and not f["warning_window_local"]:
            f["warning_window_local"]=clean(r.get(onset))
        f["source_url"]=safe_source(f["source_url"])
        if not f["event"]: continue
        f["source_folder_date"]=source_day or ""
        records["storm:"+digest(f)[:24]]=("storm",f)
    return "storm_csv",records

def scan_directories(cfg,day):
    found=[]
    for spec in cfg.get("directories",[]):
        root=Path(spec["root"])
        if not root.is_dir(): continue
        for folder in sorted(root.glob(spec["folder_glob"])):
            if not folder.is_dir() or folder.is_symlink(): continue
            ds=folder_date(folder/"_",root)
            if not ds or ds>day: continue
            for p in sorted(folder.rglob("*")):
                if not p.is_file() or p.is_symlink(): continue
                rel=p.relative_to(folder)
                if any(part.startswith(".") or part.lower() in EXCLUDED_DIRS for part in rel.parts[:-1]): continue
                if any((folder/Path(*rel.parts[:i])).is_symlink() for i in range(1,len(rel.parts))): continue
                name=p.name.lower()
                if p.suffix.lower()==".csv" and not EXCLUDED_NAME.search(p.stem):
                    kind="auto_csv"
                elif p.suffix.lower() in (".md",".txt",".json") and re.fullmatch(r"(?:.*[-_])?summary(?:[-_].*)?\.(?:md|txt|json)",name) and not EXCLUDED_NAME.search(p.stem):
                    kind="summary"
                elif spec.get("include_raw_alerts") and p.suffix.lower()==".json" and ("nws" in name or "alerts" in name):
                    kind="nws"
                else:
                    continue
                found.append((p,{"kind":kind,"date_mode":"directory","source_day":ds}))
    return found

def previous_references(day):
    previous={}
    base=ROOT/"snapshots"
    if not base.exists(): return previous
    for folder in sorted(base.iterdir()):
        if not folder.is_dir() or folder.name>=day: continue
        info=read_json(folder/"manifest.json",{}).get("sources",{}).get("weather",{})
        for ref in info.get("metadata",{}).get("references",[]):
            previous[ref["path"]]=ref.get("sha256")
    return previous

def run(day):
    cfg=read_json(CONFIG,{})
    files=[]
    for spec in cfg.get("patterns",[]):
        pattern=spec["glob"].replace("{date}",day).replace("{spc_date}",datetime.fromisoformat(day).strftime("%y%m%d"))
        for p in sorted(Path("/").glob(pattern.lstrip("/"))):
            if p.is_file():
                files.append((p,spec))
    files.extend(scan_directories(cfg,day))
    previous=previous_references(day)
    records={}; refs=[]; seen=set(); errors=[]; skipped=0
    for p,spec in files:
        if str(p) in seen: continue
        seen.add(str(p))
        modified=datetime.fromtimestamp(p.stat().st_mtime,TZ)
        if spec.get("date_mode","modified")=="modified" and modified.date().isoformat()!=day:
            continue
        kind=spec["kind"]
        sha=hashlib.sha256(p.read_bytes()).hexdigest()
        directory=spec.get("date_mode")=="directory"
        if directory and previous.get(str(p))==sha:
            skipped+=1
            continue
        try:
            if kind=="auto_csv":
                kind,extracted=extract_clean_csv(p,spec.get("source_day"))
                if kind=="excluded": continue
            elif kind=="summary":
                # Summaries can contain outreach details. Archive only a checksum reference.
                f={"path":str(p),"sha256":sha,"source_folder_date":spec.get("source_day",""),
                   "bytes":p.stat().st_size}
                extracted={"summary:"+digest({"path":str(p),"sha256":sha})[:24]:("summary",f)}
            else:
                extracted=extract(p,kind)
        except (ValueError,OSError,UnicodeError,csv.Error,AttributeError) as e:
            if not directory: raise
            errors.append({"path":str(p),"error":f"{type(e).__name__}: {e}"})
            continue
        records.update(extracted)
        refs.append({"path":str(p),"kind":kind,"bytes":p.stat().st_size,
                     "modified_at":modified.isoformat(timespec="seconds"),
                     "sha256":sha,
                     "normalized_records":len(extracted)})
    return save_snapshot(day,"weather",records,WEATHER_LIMIT,mode="accumulate",errors=errors,
        metadata={"status":"available" if refs else "no_local_output_for_date",
                  "references":refs,"unchanged_files_skipped":skipped,"network_requests":0,
                  "note":"Reads existing local storm-watch files only, including earlier dated folders because the archive runs before the morning storm watch."})

if __name__=="__main__":
    a=parser(__doc__).parse_args()
    try: print(json.dumps(run(a.date),indent=2))
    finally: refresh_manifest(a.date)
