#!/usr/bin/env python3
"""Run the local daily archive. Does not publish, push, deploy, or send anything."""
import json, sys, traceback
from common import *
import collect_ats, collect_form_d, collect_formations, collect_weather_ref, collect_warn
import build_crosswalk, compute_posting_duration

def main():
    a=parser(__doc__).parse_args()
    day=a.date
    (ROOT/"state").mkdir(parents=True,exist_ok=True)
    failures={}
    with open(ROOT/"state"/"daily.lock","a+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        collectors=[
            ("form_d",collect_form_d),("formations",collect_formations),
            ("ats",collect_ats),("weather",collect_weather_ref)]
        weekly=collect_warn.is_weekly_day(day)
        if weekly:
            collectors.append(("warn",collect_warn))
        for source,module in collectors:
            manifest=read_json(ROOT/"snapshots"/day/"manifest.json",{})
            if source in manifest.get("sources",{}):
                print(source+": already collected for "+day)
                continue
            try:
                r=module.run(day)
                print(source+": "+canonical({k:r[k] for k in ("mode","observed_records","stored_records","compressed_bytes")}))
                if r["errors"]: failures[source]=r["errors"]
            except Exception as e:
                traceback.print_exc()
                failures[source]=str(e)
        manifest=refresh_manifest(day)
        manifest["run_failures"]=failures
        manifest["weekly_warn"]={"scheduled":weekly,"weekday":"Monday","enabled_states":["PA","AL"],
                                 "disabled_states":{"TX":"hold_pending_twc"}}
        manifest["status"]="complete" if not failures and all(s in manifest["sources"] for s,_ in collectors) else "partial"
        write_json(ROOT/"snapshots"/day/"manifest.json",manifest)
        print("crosswalk: "+canonical(build_crosswalk.run(day)))
        duration=compute_posting_duration.run(day)
        print("posting duration: "+canonical({k:v for k,v in duration.items() if k!="cells"}))
    return 1 if failures else 0

if __name__=="__main__":
    sys.exit(main())
