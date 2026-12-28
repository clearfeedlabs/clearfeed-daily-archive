#!/usr/bin/env python3
"""Per-run, logged robots.txt checks for SEC EDGAR and state open-data portals."""
from common import *

SEC_NOTE = ("SEC EDGAR provides documented public access to filings and APIs. SEC fair-access rules require "
            "a declared User-Agent with contact information and no more than 10 requests per second. "
            "Clearfeed uses its declared User-Agent, waits at least 0.30 seconds across sec.gov hosts, "
            "and also obeys robots.txt. See https://www.sec.gov/os/accessing-edgar-data.")

class AuditedHttp(Http):
    def __init__(self,day,phase="collection"):
        super().__init__(day,phase)
        self.audit={}
        self.audit_failures={}

    def _log(self,entry):
        if entry.get("purpose")=="robots":
            entry=dict(entry)
            entry["robots_check"]=True
        super()._log(entry)

    def _wait(self,host,delay=None):
        rp=self.robots.get(host)
        if rp is not None:
            for agent in (UA,"*"):
                try:
                    rate=rp.request_rate(agent)
                except Exception:
                    rate=None
                if rate and rate.requests:
                    delay=max(delay or 0,float(rate.seconds)/float(rate.requests))
        return super()._wait(host,delay)

    def ensure_robots(self,url,source):
        p=urllib.parse.urlsplit(url)
        host=(p.hostname or "").lower()
        robots_url=f"{p.scheme}://{p.netloc}/robots.txt"
        with self.robot_lock:
            lock=self.host_locks[host]
        with lock:
            if host in self.audit_failures:
                raise self.audit_failures[host]
            if host not in self.robots:
                rp=urllib.robotparser.RobotFileParser()
                rp.set_url(robots_url)
                info={"robots_url":robots_url,"checked_at":now(),"status":None,"crawl_delay_seconds":None}
                try:
                    body=self._follow(robots_url,source,"robots",1,False)
                    rp.parse(body.decode("utf-8","replace").splitlines())
                    info["status"]="fetched"
                except FetchError as e:
                    if e.status in (404,410):
                        rp.parse([])
                        info["status"]=f"not_found_http_{e.status}"
                    else:
                        err=FetchError(f"Could not verify robots.txt for {host}: {e}",e.status or 503)
                        self.audit_failures[host]=err
                        info.update(status="error",error=str(e))
                        self.audit[host]=info
                        raise err
                delays=[rp.crawl_delay(UA),rp.crawl_delay("*")]
                rates=[]
                for agent in (UA,"*"):
                    rate=rp.request_rate(agent)
                    if rate and rate.requests:
                        rates.append(float(rate.seconds)/float(rate.requests))
                values=[float(d) for d in delays if d is not None]+rates
                info["crawl_delay_seconds"]=max(values) if values else None
                minimum=0.30 if self._rate_key(host)=="sec.gov" else 1.0
                info["effective_minimum_interval_seconds"]=max([minimum]+values)
                info["checked_paths"]={}
                if self._rate_key(host)=="sec.gov":
                    info["access_note"]=SEC_NOTE
                self.robots[host]=rp
                self.audit[host]=info
            rp=self.robots[host]
            allowed=rp.can_fetch(UA,url)
            paths=self.audit[host]["checked_paths"]
            # Store path decisions without query strings, which can contain many company names.
            path=p.path or "/"
            if path.startswith("/Archives/edgar/data/"):
                path="/Archives/edgar/data/*"
            if len(paths)<100 or path in paths:
                paths[path]="allowed" if allowed else "disallowed"
        if not allowed:
            raise FetchError("Disallowed by robots.txt: "+url,403)

    def get(self,url,source,purpose="data",check_robots=True):
        return super().get(url,source,purpose=purpose,check_robots=True)

    def preflight(self,robots_origin,data_url,source):
        # Explicitly check the named host, including sec.gov when data is read from www.sec.gov.
        origin=urllib.parse.urlsplit(robots_origin)
        data=urllib.parse.urlsplit(data_url)
        equivalent=urllib.parse.urlunsplit((origin.scheme,origin.netloc,data.path,data.query,""))
        self.ensure_robots(equivalent,source)
        if data.netloc!=origin.netloc:
            self.ensure_robots(data_url,source)
