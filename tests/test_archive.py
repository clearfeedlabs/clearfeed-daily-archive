#!/usr/bin/env python3
"""Offline tests in a temporary archive; never changes the live archive."""
import os, sys, tempfile, unittest, json
from pathlib import Path

TEMP=tempfile.TemporaryDirectory()
os.environ["CLEARFEED_ARCHIVE_ROOT"]=TEMP.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"collectors"))
import common as c
import compute_posting_duration as duration
import build_crosswalk as cross
import collect_ats as ats

class ArchiveTests(unittest.TestCase):
 def test_flow(self):
  def job(i,board="a"):
   return {"ats_vendor":"greenhouse","ats_board_slug":board,"company_name":"Example",
           "title":f"Engineer {i}","role_family":"Engineering","seniority":"unspecified",
           "metro":"New York","employer_size_band":"unknown"}
  def meta(boards):
   return {"boards":[{"board":b,"status":"ok"} for b in boards]}
  base={f"j{i}":("greenhouse:a",job(i)) for i in range(31)}
  base["other"]=("greenhouse:b",job(99,"b"))
  r=c.save_snapshot("2026-12-27","ats",base,c.ATS_LIMIT,{"greenhouse:a","greenhouse:b"},metadata=meta(["greenhouse:a","greenhouse:b"]))
  self.assertEqual(r["changes"]["baseline"],32)

  day2=dict(base)
  del day2["j0"];del day2["other"]
  changed=job(1);changed["title"]="Senior Engineer"
  day2["j1"]=("greenhouse:a",changed)
  day2["new"]=("greenhouse:a",job(100))
  r=c.save_snapshot("2026-12-28","ats",day2,c.ATS_LIMIT,{"greenhouse:a"},metadata=meta(["greenhouse:a"]))
  self.assertEqual(r["changes"],{"baseline":0,"added":1,"modified":1,"removed":1})
  self.assertIn("other",c.load_state("ats")) # failed board preserved

  r=c.save_snapshot("2026-12-29","ats",day2,c.ATS_LIMIT,{"greenhouse:a"},metadata=meta(["greenhouse:a"]))
  self.assertEqual(r["stored_records"],0)
  d=duration.run()
  self.assertTrue(all(x["median_days_open"] is None for x in d["cells"]))

  day4={"other":base["other"]}
  r=c.save_snapshot("2026-12-30","ats",day4,c.ATS_LIMIT,{"greenhouse:a","greenhouse:b"},metadata=meta(["greenhouse:a","greenhouse:b"]))
  self.assertEqual(r["changes"]["removed"],31)
  d=duration.run()
  p={x["entity_id"]:x for x in c.read_csv(c.ROOT/"indexes"/"posting_duration.csv")}
  self.assertEqual(p["j0"]["closed_date"],"2026-12-28")
  self.assertEqual(p["j0"]["days_open"],"0")
  self.assertEqual(p["j2"]["last_seen"],"2026-12-29")
  self.assertEqual(p["j2"]["days_open"],"2")
  cell=next(x for x in d["cells"] if x["dimension"]=="role_family" and x["value"]=="Engineering")
  self.assertEqual(cell["closed_postings"],32)
  self.assertEqual(cell["median_days_open"],2)
  self.assertFalse(d["first_public_release_eligible"])

  with self.assertRaises(RuntimeError):
   c.save_snapshot("2026-12-30","ats",{},c.ATS_LIMIT)

  c.save_snapshot("2026-12-27","form_d",{"f1":("sec",{"cik":"1","company_name":"Acme Inc.","state":"NY","filed_date":"2026-12-23"})},c.SEC_LIMIT,mode="accumulate")
  r=c.save_snapshot("2026-12-28","form_d",{},c.SEC_LIMIT,mode="accumulate")
  self.assertEqual(r["stored_records"],0)
  self.assertEqual(len(c.load_state("form_d")),1)

  c.save_snapshot("2026-12-27","formations",{
   "NY:1":("NY",{"formation_id":"NY:1","company_name":"ACME INCORPORATED","state":"NY"}),
   "CO:2":("CO",{"formation_id":"CO:2","company_name":"Acme Inc.","state":"CO"})},c.FORM_LIMIT,mode="accumulate")
  c.write_csv(ats.SEED,[dict(ats_vendor="ashby",ats_board_slug="acme",company_name="Acme",state="",domain="",status="verified",identity_verified="false")],ats.SEED_FIELDS)
  s=cross.run("2026-12-30")
  rows=c.read_csv(c.ROOT/"crosswalk"/"crosswalk_v0.csv")
  review=c.read_csv(c.ROOT/"crosswalk"/"review_queue.csv")
  self.assertEqual(s["auto_merged_entities"],1)
  self.assertTrue(any(r["cik"]=="1" and r["formation_id"]=="NY:1" for r in rows))
  self.assertTrue(review)
  self.assertTrue(all(float(r["match_confidence"])>=.8 for r in rows))

 def test_endpoints(self):
  for v in ats.VENDORS:
   self.assertTrue(ats.endpoint({"ats_vendor":v,"ats_board_slug":"example"}).startswith("https://"))
  self.assertEqual(c.normalize_name("Example Holdings, L.P."),"example holdings")
  self.assertEqual(c.normalize_name("Example L.L.C."),"example")



 def test_parallel_vendor_lanes_and_serialization(self):
  import threading, time
  c.write_csv(ats.SEED, [
   dict(ats_vendor="greenhouse", ats_board_slug="g1", company_name="G1", state="", domain="", host="", seed_origin="test", identity_verified="true", status="verified", last_verified="2026-12-30", open_jobs_count="1"),
   dict(ats_vendor="greenhouse", ats_board_slug="g2", company_name="G2", state="", domain="", host="", seed_origin="test", identity_verified="true", status="verified", last_verified="2026-12-30", open_jobs_count="1"),
   dict(ats_vendor="ashby", ats_board_slug="a1", company_name="A1", state="", domain="", host="", seed_origin="test", identity_verified="true", status="verified", last_verified="2026-12-30", open_jobs_count="1"),
   dict(ats_vendor="ashby", ats_board_slug="a2", company_name="A2", state="", domain="", host="", seed_origin="test", identity_verified="true", status="verified", last_verified="2026-12-30", open_jobs_count="1"),
  ], ats.SEED_FIELDS)
  active = {}
  max_per_vendor = {}
  max_global = [0]
  in_flight = [0]
  lock = threading.Lock()
  class FakeHttp:
   def json(self, url, source, check_robots=True):
    with lock:
     active[source] = active.get(source, 0) + 1
     max_per_vendor[source] = max(max_per_vendor.get(source, 0), active[source])
     in_flight[0] += 1
     max_global[0] = max(max_global[0], in_flight[0])
    time.sleep(0.08)
    with lock:
     active[source] -= 1
     in_flight[0] -= 1
    if source == "ats:greenhouse":
     return {"jobs": [{"id": url.rsplit("/", 2)[-2], "title": "Engineer", "location": {"name": "Remote"}}]}
    return {"jobs": [{"id": url.rsplit("/", 1)[-1], "title": "Engineer", "location": "Remote", "isListed": True}]}
  r = ats.run("2026-12-31", http=FakeHttp())
  self.assertEqual(r["metadata"]["boards_succeeded"], 4)
  self.assertEqual(max_per_vendor["ats:greenhouse"], 1)
  self.assertEqual(max_per_vendor["ats:ashby"], 1)
  self.assertGreaterEqual(max_global[0], 2)

 def test_hard_total_timeout_and_429_isolation(self):
  import time, unittest.mock as mock
  http = c.Http("2026-12-31", total_timeout=0.15)
  class SlowResp:
   _streamed = True
   status = 200
   headers = {}
   def __enter__(self): return self
   def __exit__(self, *a): return False
   def read(self, n=-1):
    time.sleep(0.08)
    return b"x"
  class FakeOpener:
   def open(self, req, timeout=30):
    return SlowResp()
  with mock.patch.object(c.urllib.request, "build_opener", return_value=FakeOpener()):
   with mock.patch.object(http, "_wait", return_value=None):
    with self.assertRaises(c.FetchError) as ctx:
     http._follow("https://example.recruitee.com/api/offers/", "ats:recruitee", "data", 1, False)
  self.assertIn("Total request time exceeded", str(ctx.exception))

  # 429 on one vendor blocks that vendor's rate key only
  http2 = c.Http("2026-12-31")
  http2.blocked.add("boards-api.greenhouse.io")
  with self.assertRaises(c.FetchError) as ctx2:
   http2._follow("https://boards-api.greenhouse.io/v1/boards/x/jobs", "ats:greenhouse", "data", 1, False)
  self.assertEqual(ctx2.exception.status, 429)
  self.assertNotIn("api.ashbyhq.com", http2.blocked)

 def test_compress_request_log_and_restore(self):
  import restore_state
  d = "2027-01-02"
  h = c.Http(d)
  h._log({"requested_at": c.now(), "source": "ats:greenhouse", "phase": "collection", "purpose": "data", "method": "GET", "url": "https://boards-api.greenhouse.io/v1/boards/x/jobs", "host": "boards-api.greenhouse.io", "attempt": 1, "redirect_hop": 0, "user_agent": c.UA, "status": 200, "bytes": 12, "error": None, "duration_ms": 10})
  info = c.compress_request_log(d, keep_raw=False)
  self.assertEqual(info["total_requests"], 1)
  self.assertTrue((c.ROOT / "snapshots" / d / "request_log.json.gz").exists())
  self.assertFalse((c.ROOT / "snapshots" / d / "request_log.json").exists())
  m = c.read_json(c.ROOT / "snapshots" / d / "manifest.json")
  self.assertEqual(m["request_log"], "request_log.json.gz")
  self.assertEqual(m["request_log_sha256"], info["sha256"])
  # finalize_logs should read from .json.gz without losing entries
  logs = c.finalize_logs(d)
  self.assertEqual(logs["total_requests"], 1)
  restore_state.main()

from integration_cases import IntegrationTests

if __name__=="__main__":
 try: unittest.main()
 finally: TEMP.cleanup()
