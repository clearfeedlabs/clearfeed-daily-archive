#!/usr/bin/env python3
"""Collect SEC EDGAR Form D daily indexes and company-level filing fields."""
import re, json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from common import *
from robots_audit import AuditedHttp

def quarter_url(d):
    return f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{(d.month-1)//3+1}/"

def amount(s):
    s=clean(s)
    if not s: return None
    try: return int(float(s))
    except ValueError: return s

def parse_filing(body, row):
    text=body.decode("utf-8","replace")
    m=re.search(r"<edgarSubmission\b.*?</edgarSubmission>",text,re.S)
    if not m:
        raise ValueError("Form D XML not found")
    root=ET.fromstring(m.group(0))
    def t(path):
        el=root.find(path)
        return clean(el.text) if el is not None and el.text else ""
    industry=t("offeringData/industryGroup/industryGroupType")
    cik=t("primaryIssuer/cik") or row["cik"]
    name=t("primaryIssuer/entityName") or row["name"]
    previous=[]
    for path in ("primaryIssuer/issuerPreviousNameList/value","primaryIssuer/edgarPreviousNameList/value"):
        for el in root.findall(path):
            v=clean(el.text)
            if v and v.lower() not in ("none","n/a") and v not in previous:
                previous.append(v)
    filed=row["filed"]
    return {
        "accession_number":row["accession"],"cik":str(int(cik)),"company_name":name,
        "company_name_normalized":normalize_name(name),"previous_names":previous,
        "state":t("primaryIssuer/issuerAddress/stateOrCountry"),
        "city":t("primaryIssuer/issuerAddress/city"),
        "jurisdiction":t("primaryIssuer/jurisdictionOfInc"),
        "entity_type":t("primaryIssuer/entityType"),
        "industry":industry,"is_pooled_fund":industry=="Pooled Investment Fund",
        "form_type":t("submissionType") or row["form"],
        "filed_date":f"{filed[:4]}-{filed[4:6]}-{filed[6:]}",
        "amount_raised":amount(t("offeringData/offeringSalesAmounts/totalAmountSold")),
        "total_offering_amount":amount(t("offeringData/offeringSalesAmounts/totalOfferingAmount")),
        "federal_exemptions":[clean(e.text) for e in root.findall("offeringData/federalExemptionsExclusions/item")],
        "source_url":"https://www.sec.gov/Archives/"+row["path"],
    }

def run(day, max_filings=0):
    http=AuditedHttp(day)
    http.preflight("https://sec.gov",quarter_url(datetime.fromisoformat(day).date())+"index.json","sec_form_d")
    d=datetime.fromisoformat(day).date()
    cursor_path=ROOT/"state"/"form_d.cursor.json"
    cursor=read_json(cursor_path,{})
    last=cursor.get("last_index_day","")
    # Include the previous quarter near a quarter boundary or when catching up.
    starts={d, d-timedelta(days=10)}
    if last:
        starts.add(datetime.fromisoformat(last).date())
    available={}
    for base in sorted({quarter_url(x) for x in starts}):
        try:
            listing=http.json(base+"index.json","sec_form_d",purpose="index_listing",check_robots=True)
        except FetchError as e:
            if e.status==404: continue
            raise
        for item in listing.get("directory",{}).get("item",[]):
            m=re.fullmatch(r"form\.(\d{8})\.idx",item.get("name",""))
            if m:
                ds=datetime.strptime(m.group(1),"%Y%m%d").date()
                if ds<=d:
                    available[ds.isoformat()]=base+item["name"]
    if not available:
        raise RuntimeError("No SEC daily indexes available")
    if last:
        selected=[x for x in sorted(available) if x>last]
    else:
        selected=[max(available)]
    previous=load_state("form_d")
    rows={}
    for ds in selected:
        text=http.get(available[ds],"sec_form_d",purpose="daily_index",check_robots=True).decode("latin-1")
        for line in text.splitlines():
            m=re.match(r"^(D|D/A)\s{2,}(.*?)\s{2,}(\d+)\s+(\d{8})\s+(edgar/data/\S+\.txt)\s*$",line)
            if m:
                path=m.group(5); acc=Path(path).stem
                rows.setdefault(acc,{"form":m.group(1),"name":m.group(2).strip(),"cik":m.group(3),
                                     "filed":m.group(4),"path":path,"accession":acc,"index_day":ds})
    todo=[r for acc,r in rows.items() if acc not in previous]
    truncated=bool(max_filings and len(todo)>max_filings)
    if truncated:
        todo=todo[:max_filings]
    records={}; errors=[]
    def work(r):
        try:
            body=http.get("https://www.sec.gov/Archives/"+r["path"],"sec_form_d",purpose="filing",check_robots=True)
            return r,parse_filing(body,r),None
        except Exception as e:
            return r,None,f"{type(e).__name__}: {e}"
    with ThreadPoolExecutor(max_workers=4) as pool:
        for r,fields,error in pool.map(work,todo):
            if error:
                errors.append({"accession":r["accession"],"error":error})
            else:
                records[r["accession"]]=("sec",fields)
    result=save_snapshot(day,"form_d",records,SEC_LIMIT,mode="accumulate",errors=errors,
        metadata={"robots":http.audit,"index_days":selected,"index_urls":[available[x] for x in selected],
                  "unique_filings_in_indexes":len(rows),"truncated":truncated,
                  "retention":"Historical filings are retained; absence from a later daily index is not a removal."})
    if selected and not errors and not truncated:
        write_json(cursor_path,{"last_index_day":max(selected),"limitations":SEC_LIMIT})
    elif selected and (errors or truncated):
        # Retry only the first incomplete day; already stored filings are skipped.
        failed_days=[rows[e["accession"]]["index_day"] for e in errors]
        if truncated:
            failed_days.extend(r["index_day"] for r in rows.values() if r["accession"] not in records and r["accession"] not in previous)
        first_bad=min(failed_days) if failed_days else selected[0]
        before=(datetime.fromisoformat(first_bad).date()-timedelta(days=1)).isoformat()
        write_json(cursor_path,{"last_index_day":before,"limitations":SEC_LIMIT})
    return result

if __name__=="__main__":
    p=parser(__doc__)
    p.add_argument("--max-filings",type=int,default=0,help="Optional cap; 0 collects every filing")
    a=p.parse_args()
    try:
        print(json.dumps(run(a.date,a.max_filings),indent=2))
    finally:
        refresh_manifest(a.date)
