import io, json, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
import common as c
import collect_weather_ref as weather
import collect_warn as warn
import collect_form_d as formd
import collect_formations as formations
import robots_audit
import run_daily

class Response:
 def __init__(self,body,status=200,headers=None):
  self.body=body if isinstance(body,bytes) else body.encode()
  self.status=status
  self.headers=headers or {}
 def __enter__(self): return self
 def __exit__(self,*args): return False
 def read(self,*args): return self.body

class IntegrationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.root=Path(self.tmp.name)
  self.patches=[]
  for mod in (c,weather,warn,formd,formations,robots_audit,run_daily):
   if hasattr(mod,"ROOT"):
    p=patch.object(mod,"ROOT",self.root);p.start();self.patches.append(p)
  p=patch.object(c.Http,"_wait",autospec=True,side_effect=self.record_wait);p.start();self.patches.append(p)
  self.waits=[]
  self.calls=[]
  self.robots="User-agent: *\nDisallow: /blocked/\nCrawl-delay: 3\n"
  self.robots_status=200

 def tearDown(self):
  for p in reversed(self.patches): p.stop()
  self.tmp.cleanup()

 def record_wait(self,http,host,delay=None):
  self.waits.append((host,delay))

 def opener(self):
  test=self
  class Opener:
   def open(self,req,timeout=30):
    url=req.full_url
    test.calls.append((url,req.get_header("User-agent")))
    if url.endswith("/robots.txt"):
     return Response(test.robots,test.robots_status)
    if "pa.gov" in url:
     return Response('<h2>2026</h2><div class="cmp-accordion__title">December</div>'
       '<div class="cmp-accordion__item"><div class="cmp-accordion__title">Example PA</div>'
       '<div class="cmp-accordion__panel"><p>COUNTY: Allegheny</p><p># AFFECTED: 40</p>'
       '<p>EFFECTIVE DATE: 12/30/2026</p></div></div>')
    if "alabama.gov" in url:
     return Response("1,Layoff,12/20/2026,01/20/2027,Example AL,Mobile,50,AL\n")
    if "www.sec.gov" in url and url.endswith("index.json"):
     return Response(json.dumps({"directory":{"item":[{"name":"form.20261224.idx"}]}}))
    if "www.sec.gov" in url and url.endswith(".idx"):
     return Response("")
    if "/resource/" in url:
     return Response("[]")
    raise AssertionError("Unexpected URL: "+url)
  return Opener()

 def test_weather_both_directories(self):
  storm=self.root/"storm-watch"; press=self.root/"press"
  a=storm/"2026-12-27"; b=press/"poststorm-20261227-wave2"
  (b/"data").mkdir(parents=True);a.mkdir(parents=True)
  (b/"contacts").mkdir();(b/"data"/"raw").mkdir()
  header="ZIP Code,Town / City,County,State,Warning Type,Severity\n"
  (a/"storm.csv").write_text(header+"32566,Navarre,Santa Rosa,FL,Severe Thunderstorm Warning,Severe\n")
  (b/"data"/"clean.csv").write_text(header+"36602,Mobile,Mobile,AL,Tornado Warning,Extreme\n")
  (b/"summary.md").write_text("Private outreach: reporter@example.com")
  (b/"contacts"/"list.csv").write_text(header+"1,X,Y,AL,Tornado,Extreme\n")
  (b/"data"/"raw"/"raw.csv").write_text(header+"2,X,Y,AL,Tornado,Extreme\n")
  (b/"people.csv").write_text("Email,State,Warning Type\nperson@example.com,AL,Tornado\n")
  future=storm/"2026-12-30";future.mkdir()
  (future/"storm.csv").write_text(header+"3,X,Y,AL,Tornado,Extreme\n")
  cfg=self.root/"weather_sources.json"
  c.write_json(cfg,{"patterns":[],"directories":[
   {"root":str(storm),"folder_glob":"????-??-??-??".replace("????-??-??-??","????-??-??")},
   {"root":str(press),"folder_glob":"poststorm-*"}]})
  with patch.object(weather,"CONFIG",cfg),patch("urllib.request.build_opener",side_effect=AssertionError("network")):
   r=weather.run("2026-12-28")
   self.assertEqual(r["observed_records"],3)
   self.assertEqual(r["metadata"]["network_requests"],0)
   self.assertEqual(len(r["metadata"]["references"]),3)
   self.assertNotIn("reporter@example.com",json.dumps(c.load_state("weather")))
   r2=weather.run("2026-12-29")
   self.assertEqual(r2["stored_records"],0)
   self.assertEqual(r2["metadata"]["unchanged_files_skipped"],3)
   (a/"storm.csv").write_text(header+"32566,Navarre,Santa Rosa,FL,Severe Thunderstorm Warning,Extreme\n")
   r3=weather.run("2026-12-30")
   self.assertGreaterEqual(r3["stored_records"],1)

 def test_warn_pa_al_and_texas_hold(self):
  with patch("urllib.request.build_opener",return_value=self.opener()):
   with self.assertRaisesRegex(ValueError,"hold_pending_twc"):
    warn.run("2026-12-28",states=("PA","TX"))
   self.assertEqual(self.calls,[])
   r=warn.run("2026-12-28")
  self.assertEqual(r["errors"],[])
  self.assertEqual({v["partition"] for v in c.load_state("warn").values()},{"PA","AL"})
  self.assertEqual(r["metadata"]["disabled_states"],{"TX":"hold_pending_twc"})
  self.assertFalse(any("texas" in u for u,_ in self.calls))
  self.assertEqual(sum(u.endswith("/robots.txt") for u,_ in self.calls),2)
  h=warn.WarnHttp("2026-12-28")
  with self.assertRaises(c.FetchError):
   h._follow("https://data.texas.gov/resource/8w53-c4f6.json","warn:TX","data",1,True)

 def test_daily_runner_monday_only(self):
  from types import SimpleNamespace
  for day,expected in [("2026-12-28",True),("2026-12-29",False)]:
   called=[]
   def module(name):
    def run(d):
     called.append(name)
     return c.save_snapshot(d,name,{},c.GENERAL_LIMIT,mode="accumulate")
    return SimpleNamespace(run=run)
   patches=[patch.object(run_daily,n,module(s)) for n,s in [
    ("collect_form_d","form_d"),("collect_formations","formations"),
    ("collect_ats","ats"),("collect_weather_ref","weather")]]
   def warn_run(d):
    called.append("warn")
    return c.save_snapshot(d,"warn",{},c.GENERAL_LIMIT,mode="accumulate")
   patches += [
    patch.object(warn,"run",side_effect=warn_run),
    patch.object(run_daily.build_crosswalk,"run",return_value={}),
    patch.object(run_daily.compute_posting_duration,"run",return_value={}),
    patch("sys.argv",["run_daily.py","--date",day]),
    patch("sys.stdout",new=io.StringIO())]
   for p in patches:p.start()
   try:
    self.assertEqual(run_daily.main(),0)
    self.assertEqual("warn" in called,expected)
    self.assertEqual(c.read_json(self.root/"snapshots"/day/"manifest.json")["status"],"complete")
    before=list(called)
    self.assertEqual(run_daily.main(),0)
    self.assertEqual(called,before)
   finally:
    for p in reversed(patches):p.stop()

 def test_robots_logged_cached_and_enforced(self):
  with patch("urllib.request.build_opener",return_value=self.opener()):
   f=formd.run("2026-12-28")
   s=formations.run("2026-12-28")
   logs=c.finalize_logs("2026-12-28")["requests"]
   robots=[e["url"] for e in logs if e["purpose"]=="robots"]
   self.assertEqual(set(robots),{
    "https://sec.gov/robots.txt","https://www.sec.gov/robots.txt",
    "https://data.colorado.gov/robots.txt","https://data.ct.gov/robots.txt","https://data.ny.gov/robots.txt"})
   self.assertEqual(len(robots),5)
   self.assertTrue(all(e["user_agent"]==c.UA for e in logs))
   self.assertIn("sec.gov",f["metadata"]["robots"])
   self.assertEqual(len(s["metadata"]["robots"]),3)
   self.assertTrue(any(delay==3 for _,delay in self.waits))
   h=robots_audit.AuditedHttp("2026-12-28")
   before=len(self.calls)
   with self.assertRaisesRegex(c.FetchError,"Disallowed"):
    h.get("https://data.ny.gov/blocked/test","formations:NY")
   self.assertEqual(len(self.calls),before+1)
   self.robots_status=503
   h=robots_audit.AuditedHttp("2026-12-28")
   with self.assertRaises(c.FetchError):
    h.get("https://data.ct.gov/resource/test.json","formations:CT")
   self.assertFalse(any(u=="https://data.ct.gov/resource/test.json" for u,_ in self.calls))
