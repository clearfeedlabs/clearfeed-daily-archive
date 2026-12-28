#!/usr/bin/env python3
"""Rebuild current state indexes by replaying dated snapshot files."""
from common import *

def main():
    for source in ("ats","form_d","formations","weather","warn"):
        state={}
        last=None
        for folder in sorted((ROOT/"snapshots").iterdir()):
            m=read_json(folder/"manifest.json",{})
            info=m.get("sources",{}).get(source)
            if not info: continue
            last=folder.name
            for r in read_gz(folder/info["file"]):
                eid=r["entity_id"];f=r["normalized_fields"]
                if r["change_type"]=="removed":
                    state.pop(eid,None);continue
                if source=="ats": part=f["ats_vendor"]+":"+f["ats_board_slug"]
                elif source=="form_d": part="sec"
                elif source in ("formations","warn"): part=f["state"]
                else: part=eid.split(":",1)[0]
                state[eid]=dict(entity_id=eid,partition=part,content_hash=r["content_hash"],
                                normalized_fields=f,fetched_at=r["fetched_at"])
        if last:
            write_gz(ROOT/"state"/f"{source}.jsonl.gz",(state[k] for k in sorted(state)))
            write_json(ROOT/"state"/f"{source}.meta.json",dict(initialized=True,last_date=last,limitations=GENERAL_LIMIT))
            print(source,len(state))
    # Restore source cursors from the latest successful manifests.
    for folder in sorted((ROOT/"snapshots").iterdir(),reverse=True):
        m=read_json(folder/"manifest.json",{})
        info=m.get("sources",{}).get("form_d")
        if info and not info["errors"] and info["metadata"].get("index_days") and not info["metadata"].get("truncated"):
            write_json(ROOT/"state"/"form_d.cursor.json",dict(last_index_day=max(info["metadata"]["index_days"]),limitations=SEC_LIMIT))
            break
    days=[p.name for p in sorted((ROOT/"snapshots").iterdir()) if "formations" in read_json(p/"manifest.json",{}).get("sources",{})]
    if days:
        write_json(ROOT/"state"/"formations.cursor.json",dict(last_date=days[-1],limitations=FORM_LIMIT))

if __name__=="__main__":
    main()
