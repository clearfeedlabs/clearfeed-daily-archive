#!/usr/bin/env python3
"""Build Entity Crosswalk v0. Never automatically merge matches below 0.80."""
from pathlib import Path
import json, sqlite3, difflib, os
from common import *

FIELDS=["company_name_normalized","state","cik","formation_id","ats_vendor","ats_board_slug","domain",
        "match_confidence","match_method","notes","reviewed"]
REVIEW_FIELDS=["left_id","right_id","left_name","right_name","left_state","right_state",
               "match_confidence","match_method","decision","notes","reviewed"]

def compatible(a,b):
    if a.get("cik") and b.get("cik") and a["cik"]!=b["cik"]: return False
    if a.get("formation_id") and b.get("formation_id") and a["formation_id"]!=b["formation_id"]: return False
    if a.get("ats_vendor") and b.get("ats_vendor") and (a["ats_vendor"],a["ats_board_slug"])!=(b["ats_vendor"],b["ats_board_slug"]): return False
    if a.get("state") and b.get("state") and a["state"]!=b["state"]: return False
    sa,sb=suffix_class(a["name"]),suffix_class(b["name"])
    if sa and sb and sa!=sb: return False
    return True

def score(a,b):
    na,nb=a["norm"],b["norm"]
    if not na or not nb: return 0,""
    same_state=bool(a["state"] and b["state"] and a["state"]==b["state"])
    unknown_state=not a["state"] or not b["state"]
    exact=na==nb
    if a.get("domain") and b.get("domain") and a["domain"]==b["domain"]:
        if exact or same_state:
            return 0.98,"domain"
        return 0.75,"domain_only"
    if exact:
        if same_state: return 0.95,"normalized_name+state"
        if unknown_state:
            verified=all(x.get("identity_verified",True) for x in (a,b))
            return (0.85,"exact_normalized_name; ATS state unavailable") if verified else (0.70,"ATS slug name; identity unconfirmed")
        return 0.60,"exact_normalized_name; different states"
    aliases_a={normalize_name(x) for x in a.get("aliases",[])}
    aliases_b={normalize_name(x) for x in b.get("aliases",[])}
    if nb in aliases_a or na in aliases_b:
        return (0.82,"previous_name+state") if same_state else (0.65,"previous_name")
    if na.replace(" ","")==nb.replace(" ",""):
        return (0.90,"normalized_name_spacing+state") if same_state else (0.72,"normalized_name_spacing")
    ratio=difflib.SequenceMatcher(None,na,nb).ratio()
    if ratio>=0.88:
        return round(min(0.79,0.50+(ratio-0.88)*2.4),3),"fuzzy_name"
    return 0,""

def run(day):
    entities=[]
    def add(kind,ident,name,state="",**kw):
        e=dict(id=f"{kind}:{ident}",kind=kind,name=name,norm=normalize_name(name),state=state or "",
               cik="",formation_id="",ats_vendor="",ats_board_slug="",domain="",aliases=[],identity_verified=True)
        e.update(kw);entities.append(e)

    issuers={}
    for r in load_state("form_d").values():
        f=r["normalized_fields"]
        old=issuers.get(f["cik"])
        if not old or f["filed_date"]>=old["filed_date"]:
            issuers[f["cik"]]=f
    for cik,f in sorted(issuers.items()):
        add("form_d",cik,f["company_name"],f.get("state"),cik=cik,aliases=f.get("previous_names",[]))
    for ident,r in sorted(load_state("formations").items()):
        f=r["normalized_fields"]
        add("formation",ident,f["company_name"],f["state"],formation_id=f["formation_id"])
    for b in read_csv(ROOT/"seeds"/"ats_boards_seed.csv"):
        if b["status"]=="verified":
            add("ats",b["ats_vendor"]+":"+b["ats_board_slug"],b["company_name"],b.get("state",""),
                ats_vendor=b["ats_vendor"],ats_board_slug=b["ats_board_slug"],domain=b.get("domain",""),
                identity_verified=b.get("identity_verified")=="true")

    byid={e["id"]:e for e in entities}
    exact=defaultdict(list); compact=defaultdict(list); blocks=defaultdict(list); domains=defaultdict(list)
    for e in entities:
        exact[e["norm"]].append(e["id"])
        compact[e["norm"].replace(" ","")].append(e["id"])
        tokens=e["norm"].split()
        if tokens:
            blocks[tokens[0][:5]].append(e["id"])
        if e["domain"]: domains[e["domain"]].append(e["id"])

    pairs=set()
    def pair(a,b):
        if a!=b and byid[a]["kind"]!=byid[b]["kind"]:
            pairs.add(tuple(sorted((a,b))))
    for group in list(exact.values())+list(compact.values())+list(domains.values()):
        if len(group)>200: continue
        for i,a in enumerate(group):
            for b in group[i+1:]: pair(a,b)
    for e in entities:
        for alias in e["aliases"]:
            for other in exact.get(normalize_name(alias),[]): pair(e["id"],other)
    for group in blocks.values():
        # Avoid quadratic work on very common first words; exact matches are already covered.
        if len(group)>150:
            anchors=[x for x in group if byid[x]["kind"]!="formation"]
            for a in anchors:
                for b in group:
                    if a!=b: pair(a,b)
        else:
            for i,a in enumerate(group):
                for b in group[i+1:]: pair(a,b)

    candidates=[]
    for a,b in sorted(pairs):
        ea,eb=byid[a],byid[b]
        conf,method=score(ea,eb)
        if conf>=0.5:
            if conf>=0.8 and not compatible(ea,eb):
                conf=0.70;method+="; conflicting identifiers or legal suffix"
            candidates.append((conf,a,b,method))

    # Ambiguous one-to-many matches go to review instead of being merged arbitrarily.
    high_neighbors=defaultdict(lambda:defaultdict(set))
    for conf,a,b,m in candidates:
        if conf>=0.8:
            high_neighbors[a][byid[b]["kind"]].add(b)
            high_neighbors[b][byid[a]["kind"]].add(a)

    parent={e["id"]:e["id"] for e in entities}
    members={e["id"]:[e["id"]] for e in entities}
    methods=defaultdict(list)
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]];x=parent[x]
        return x

    review=[]
    def queue(a,b,conf,method,note):
        ea,eb=byid[a],byid[b]
        review.append(dict(left_id=a,right_id=b,left_name=ea["name"],right_name=eb["name"],
                           left_state=ea["state"],right_state=eb["state"],match_confidence=f"{conf:.2f}",
                           match_method=method,decision="pending",notes=note,reviewed="false"))

    merged_edges=0
    for conf,a,b,method in sorted(candidates,key=lambda x:(-x[0],x[1],x[2])):
        if conf<0.8:
            queue(a,b,conf,method,"Below automatic matching threshold.");continue
        ambiguous=any(len(v)>1 for x in (a,b) for v in high_neighbors[x].values())
        ra,rb=find(a),find(b)
        if ra==rb: continue
        conflict=any(not compatible(byid[x],byid[y]) or byid[x]["kind"]==byid[y]["kind"]
                     for x in members[ra] for y in members[rb])
        if ambiguous or conflict:
            queue(a,b,0.70,method+"; ambiguous","Multiple or conflicting candidates; not merged.");continue
        parent[rb]=ra
        members[ra].extend(members.pop(rb))
        methods[ra].extend(methods.pop(rb,[]))
        methods[ra].append((conf,method))
        merged_edges+=1

    rows=[]
    for root,ids in members.items():
        group=[byid[x] for x in ids]
        row={k:"" for k in FIELDS}
        row["company_name_normalized"]=group[0]["norm"]
        for k in ("state","cik","formation_id","ats_vendor","ats_board_slug","domain"):
            row[k]=next((e[k] for e in group if e.get(k)),"")
        if len(group)>1:
            row["match_confidence"]=f"{min(c for c,m in methods[root]):.2f}"
            row["match_method"]="; ".join(dict.fromkeys(m for c,m in methods[root]))
            row["notes"]="Merged sources: "+", ".join(e["id"] for e in group)
        else:
            row["match_confidence"]="1.00"
            row["match_method"]="single_source"
            row["notes"]="Unmatched source: "+group[0]["id"]
        row["reviewed"]="false"
        row["limitations"]=GENERAL_LIMIT
        rows.append(row)
    rows.sort(key=lambda r:(r["company_name_normalized"],r["state"],r["cik"],r["formation_id"],r["ats_board_slug"]))
    review.sort(key=lambda r:(-float(r["match_confidence"]),r["left_id"],r["right_id"]))
    assert all(float(r["match_confidence"])>=0.8 for r in rows)
    assert all(0.5<=float(r["match_confidence"])<0.8 for r in review)

    # Form D-to-ATS links are the private Funded & Hiring product (Shaun, Dec 29 2026):
    # write them only to the private folder, never to the public crosswalk files.
    def _private_row(r): return bool(r["cik"]) and bool(r["ats_vendor"])
    def _private_rev(r):
        kinds={r["left_id"].split(":",1)[0],r["right_id"].split(":",1)[0]}
        return kinds=={"form_d","ats"}
    priv=ROOT/"private"/"funded-hiring"  # gitignored;priv.mkdir(parents=True,exist_ok=True)
    write_csv(priv/f"crosswalk_formd_ats_{day}.csv",[r for r in rows if _private_row(r)],FIELDS)
    write_csv(priv/f"review_formd_ats_{day}.csv",[r for r in review if _private_rev(r)],REVIEW_FIELDS)
    rows=[r for r in rows if not _private_row(r)]
    review=[r for r in review if not _private_rev(r)]
    out=ROOT/"crosswalk";out.mkdir(parents=True,exist_ok=True)
    write_csv(out/"crosswalk_v0.csv",rows,FIELDS)
    write_csv(out/"review_queue.csv",review,REVIEW_FIELDS)
    db=out/"crosswalk.sqlite"
    tmp=out/"crosswalk.sqlite.tmp"
    if tmp.exists(): tmp.unlink()
    con=sqlite3.connect(tmp)
    for table,fields,data in (("crosswalk",FIELDS+["limitations"],rows),("review_queue",REVIEW_FIELDS+["limitations"],review)):
        con.execute("CREATE TABLE "+table+" ("+", ".join(k+(" REAL" if k=="match_confidence" else " TEXT") for k in fields)+")")
        con.executemany("INSERT INTO "+table+" VALUES ("+",".join("?" for _ in fields)+")",
                        [[r.get(k,GENERAL_LIMIT if k=="limitations" else "") for k in fields] for r in data])
    con.execute("CREATE INDEX crosswalk_name_state ON crosswalk(company_name_normalized,state)")
    con.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT)")
    merged=sum(r["match_method"]!="single_source" for r in rows)
    form_rows=[r for r in rows if r["cik"]]
    summary=dict(date=day,input_records=len(entities),input_by_source=dict(Counter(e["kind"] for e in entities)),
                 total_entities=len(rows),auto_merged_entities=merged,merged_edges=merged_edges,
                 review_queue=len(review),
                 form_d_issuers=len(form_rows),
                 form_d_matched_to_formation=sum(bool(r["formation_id"]) for r in form_rows),
                 form_d_matched_to_ats=sum(bool(r["ats_vendor"]) for r in form_rows),
                 form_d_matched_any=sum(bool(r["formation_id"] or r["ats_vendor"]) for r in form_rows),
                 limitations=GENERAL_LIMIT)
    for k,v in summary.items():
        con.execute("INSERT INTO metadata VALUES (?,?)",(k,json.dumps(v)))
    con.commit();con.close();os.replace(tmp,db)
    write_json(out/"summary.json",summary)
    return summary

if __name__=="__main__":
    a=parser(__doc__).parse_args()
    print(json.dumps(run(a.date),indent=2))
