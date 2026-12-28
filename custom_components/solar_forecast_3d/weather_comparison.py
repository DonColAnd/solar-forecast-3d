"""Opt-in paired forecast experiment. Never a replacement for the native provider."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from math import isfinite
from threading import RLock
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

from .const import WEATHER_URL
from .forecast import WEATHER_FIELDS

MODELS=("dwd_icon_eu","ecmwf_ifs")
VERSION="icon-eu-ifs-equal-v1"
HOUR=3600
RETENTION=90*24*HOUR
_LOCK=RLock()


def blend_weather(first,second):
    """Align UTC hour endings; reject invalid or missing source hours.

    Means are linear on the same intervals: GHI, DHI and DNI get equal
    weights independently after checking each input's energy bounds.
    DNI is not reconstructed from a point-in-time zenith angle.
    """
    for frame in (first,second):
        if frame.index.tz is None or not frame.index.is_unique:
            raise ValueError("Invalid weather timestamps")
    a,b=(f.loc[:,list(WEATHER_FIELDS)].tz_convert("UTC").sort_index() for f in (first,second))
    a,b=a.align(b,join="inner",axis=0)
    def valid(f):
        values=f.to_numpy(dtype=float)
        dni,dhi,ghi,temp=values.T
        return (np.isfinite(values).all(axis=1) & (values[:,:3]>=0).all(axis=1) &
                (values[:,:3]<=1600).all(axis=1) & (dhi<=ghi+1.) &
                (ghi-dhi<=dni+1.) & (temp>=-90) & (temp<=65) &
                (f.index.minute==0) & (f.index.second==0))
    keep=valid(a)&valid(b)
    result=(a.loc[keep]+b.loc[keep])/2
    if result.empty:
        raise ValueError("No complete valid two-model hours")
    return result


@lru_cache(maxsize=32)
def _download(lat,lon,bucket):
    """One explicit model-selection call, cached per exact coordinates/hour."""
    url=WEATHER_URL+"?"+urlencode({"latitude":lat,"longitude":lon,
        "hourly":",".join(WEATHER_FIELDS),"models":",".join(MODELS),
        "timezone":"GMT","forecast_days":3})
    with urlopen(Request(url,headers={"User-Agent":"SolarForecast3D/0.1"}),timeout=15) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError("Comparison response too large")
    body=json.loads(raw)
    hourly=body["hourly"]
    units=body["hourly_units"]
    if body.get("utc_offset_seconds")!=0:
        raise ValueError("Non UTC comparison forecast")
    frames=[]
    for model in MODELS:
        columns={f: f"{f}_{model}" for f in WEATHER_FIELDS}
        # Never accept unsuffixed best_match fields or single-model fallback.
        for f,key in columns.items():
            wanted="°C" if f=="temperature_2m" else "W/m²"
            if units.get(key)!=wanted:
                raise ValueError("Missing or unexpected explicit-model units")
        index=pd.to_datetime(hourly["time"],utc=True)
        frames.append(pd.DataFrame({f:pd.to_numeric(hourly[key],errors="coerce")
                                    for f,key in columns.items()},index=index))
    return blend_weather(*frames),time.time()


def download_comparison_weather(site):
    with _LOCK:
        frame,retrieved=_download(site.latitude,site.longitude,int(time.time()//HOUR))
        return frame.copy(),retrieved


@dataclass(frozen=True)
class Pair:
    start: int
    issued: float
    candidate_retrieved: float
    baseline_wh: float
    candidate_wh: float
    cohort: str

    def valid(self):
        return (self.start%HOUR==0 and self.issued<=self.start-300 and
                0<=self.issued-self.candidate_retrieved<=HOUR+120 and
                self.cohort in ("short_lead","day_ahead") and
                all(isfinite(x) and x>=0 for x in (self.baseline_wh,self.candidate_wh)))


class ComparisonArchive:
    """Immutable paired forecasts, distinct from production-learning inputs."""
    def __init__(self):
        self.pairs={}

    def archive(self,baseline,candidate,issued,retrieved,tz):
        now=datetime.fromtimestamp(issued,timezone.utc).astimezone(tz)
        tomorrow=now.date()+timedelta(days=1)
        for t in baseline.index.intersection(candidate.index):
            start=int(t.timestamp())
            lead=start-issued
            local=t.tz_convert(tz)
            cohorts=[]
            if 300<=lead<=5400:
                cohorts.append("short_lead")
            # Freeze first successful pair after 18:00 previous calendar day.
            if local.date()==tomorrow and now.hour>=18 and lead>=300:
                cohorts.append("day_ahead")
            for cohort in cohorts:
                pair=Pair(start,issued,retrieved,float(baseline.loc[t,"wh"]),float(candidate.loc[t,"wh"]),cohort)
                if pair.valid():
                    self.pairs.setdefault((cohort,start),pair)
        self.prune(issued)

    def prune(self,now):
        self.pairs={k:p for k,p in self.pairs.items() if p.start>=now-RETENTION}

    def dump(self):
        return [asdict(p) for p in self.pairs.values()]

    @classmethod
    def load(cls,rows):
        archive=cls()
        try:
            for d in rows[-5000:]:
                pair=Pair(**d)
                if pair.valid():
                    archive.pairs.setdefault((pair.cohort,pair.start),pair)
        except (TypeError,ValueError,KeyError):
            return cls()
        return archive

    def metrics(self,observations,now,tz):
        actual={o.forecast.start:o.actual_wh for o in observations
                if o.reason in ("valid","missing_irradiance") and o.actual_wh is not None
                and o.forecast.start+HOUR<=now and isfinite(o.actual_wh) and o.actual_wh>=0}
        out={}
        for cohort in ("short_lead","day_ahead"):
            eligible=[p for p in self.pairs.values() if p.cohort==cohort and p.start+HOUR<=now]
            matched=[p for p in eligible if p.start in actual]
            # Nighttime zeroes do not make a poor daylight forecast score better.
            daylight=[p for p in matched if max(actual[p.start],p.baseline_wh,p.candidate_wh)>1.]
            def stats(rows):
                if not rows:return None
                y=np.array([actual[p.start] for p in rows])
                b=np.array([p.baseline_wh for p in rows])
                c=np.array([p.candidate_wh for p in rows])
                result={"actual_wh":float(y.sum()),"baseline_wh":float(b.sum()),"candidate_wh":float(c.sum())}
                for key,x in (("baseline",b),("candidate",c)):
                    result[f"{key}_mae_wh"]=float(abs(x-y).mean())
                    result[f"{key}_bias_wh"]=float((x-y).mean())
                    result[f"{key}_wape_pct"]=float(100*abs(x-y).sum()/y.sum()) if y.sum()>0 else None
                return result
            days={}
            for pair in matched:
                day=datetime.fromtimestamp(pair.start,timezone.utc).astimezone(tz).date()
                days.setdefault(day,[]).append(pair)
            complete=[]
            for day,rows in sorted(days.items()):
                start=datetime.combine(day,datetime.min.time(),tzinfo=tz)
                end=datetime.combine(day+timedelta(days=1),datetime.min.time(),tzinfo=tz)
                expected=set(range(int(start.timestamp()),int(end.timestamp()),HOUR))
                if {p.start for p in rows}==expected:
                    r=stats(rows)
                    complete.append({"date":day.isoformat(),"hours":len(rows),
                        "actual_wh":r["actual_wh"],"baseline_wh":r["baseline_wh"],"candidate_wh":r["candidate_wh"],
                        "baseline_abs_error_wh":abs(r["baseline_wh"]-r["actual_wh"]),
                        "candidate_abs_error_wh":abs(r["candidate_wh"]-r["actual_wh"])})
            result={"archived_elapsed_hours":len(eligible),"meter_matched_hours":len(matched),
                    "matched_nonzero_hours":len(daylight),"hourly":stats(daylight),
                    "complete_calendar_days":len(complete),"daily":complete[-30:]}
            if complete:
                for key in ("baseline","candidate"):
                    result[f"{key}_daily_mae_wh"]=sum(r[f"{key}_abs_error_wh"] for r in complete)/len(complete)
            out[cohort]=result
        return out
