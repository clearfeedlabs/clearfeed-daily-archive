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

from integration_cases import IntegrationTests

if __name__=="__main__":
 try: unittest.main()
 finally: TEMP.cleanup()
