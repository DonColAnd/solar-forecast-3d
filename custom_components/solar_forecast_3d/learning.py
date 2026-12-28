"""Conservative, forward-only production learning.

Solar angles and weather are matched to frozen *pre-observation* forecasts.
A recurring residual is evidence of underproduction, not proof of an obstacle.
No production sensor is written and no load or inverter is controlled.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import isfinite, radians, sin
from statistics import median
from typing import Iterable

import numpy as np
import pandas as pd
import pvlib

ARCHIVE_VERSION = "forward-residual-v1"
MODEL_VERSION = "shared-weather-local-residual-v2"
RETENTION_DAYS = 400
MIN_LEAD_SECONDS = 300
MAX_LEAD_SECONDS = 5400
HOUR = 3600
MAX_SAMPLE_GAP = 180
MAX_REPORT_GAP = 600
FINALIZE_DELAY = MAX_REPORT_GAP + 60
MIN_INTERVAL_WH = 40
MIN_EXPECTED_FRACTION = .045
# Conservative uncertainty for a meter rounded to 0.1 kWh.
METER_GUARD_WH = 100.
MIN_METER_STEPS = 5

@dataclass(frozen=True)
class Forecast:
    """UTC interval-start seconds plus frozen meteorological/model evidence."""
    start: int
    issued: float
    wh: float
    unshaded_wh: float
    azimuth: float
    elevation: float
    dni: float
    dhi: float
    ghi: float
    beam_share: float
    clipped: bool
    direct_dc_loss_wh: float | None = None
    diffuse_dc_loss_wh: float | None = None
    electrical_dc_loss_wh: float | None = None
    ac_clipping_wh: float | None = None
    temperature_c: float | None = None

    def valid(self) -> bool:
        return (self.start % HOUR == 0 and
                MIN_LEAD_SECONDS <= self.start - self.issued <= MAX_LEAD_SECONDS and
                all(isfinite(x) for x in (self.wh, self.unshaded_wh, self.azimuth, self.elevation,
                                         self.dni, self.dhi, self.ghi, self.beam_share)) and
                min(self.wh, self.unshaded_wh, self.dni, self.dhi, self.ghi) >= 0 and
                0 <= self.azimuth < 360 and -90 <= self.elevation <= 90 and 0 <= self.beam_share <= 1 and
                all(x is None or isfinite(x) and x >= 0 for x in
                    (self.direct_dc_loss_wh,self.diffuse_dc_loss_wh,self.electrical_dc_loss_wh,self.ac_clipping_wh)) and
                (self.temperature_c is None or isfinite(self.temperature_c)))

    @property
    def day(self):
        # UTC day avoids a DST duplicate hour. At NRW latitudes daylight
        # observations never straddle midnight UTC.
        return datetime.fromtimestamp(self.start, timezone.utc).date()

    @property
    def season(self):
        # NRW heuristic only: not a species-specific leaf-state determination.
        month=self.day.month
        return "likely_leaf_on" if 5<=month<=9 else ("likely_leaf_off" if month in (11,12,1,2,3) else "transition")

    @property
    def modeled_loss(self):
        return max(0., 1 - self.wh / self.unshaded_wh) if self.unshaded_wh > 0 else None


@dataclass(frozen=True)
class Sample:
    ts: float
    counter_wh: float | None
    ghi: float | None = None
    excluded: bool = False
    counter_reported: float | None = None
    ghi_reported: float | None = None


@dataclass(frozen=True)
class Observation:
    forecast: Forecast
    actual_wh: float | None
    local_ghi: float | None
    reason: str  # valid, missing, reset, excluded, implausible, ...

    @property
    def ratio(self):
        return (self.actual_wh / self.forecast.wh if self.actual_wh is not None
                and self.forecast.wh > 0 else None)


@dataclass(frozen=True)
class Prediction:
    factor: float = 1.
    classification: str = "insufficient_evidence"
    confidence: str = "none"
    days: int = 0
    median_ratio: float | None = None
    neighbor_ratio: float | None = None
    measured_irradiance_days: int = 0
    season: str | None = None
    other_season_days: int = 0
    other_season_median_ratio: float | None = None
    seasonal_hypothesis: str = "insufficient_cross_season_evidence"


@dataclass(frozen=True)
class SharedWeather:
    """Common residual evidence, never verified weather attribution."""
    factor: float = 1.
    classification: str = "insufficient_shared_evidence"
    days: int = 0
    median_ratio: float | None = None
    aligned_hours: int = 0
    confidence: str = "none"


def meter_candidate(obs: Observation, wp: float, quantum_wh: float = METER_GUARD_WH) -> bool:
    f = obs.forecast
    return (obs.reason == "valid" and obs.ratio is not None and
            .03 <= obs.ratio <= 1.50 and not f.clipped and f.elevation >= 8 and
            f.ghi >= 100 and f.wh >= max(20., wp * .01, quantum_wh * MIN_METER_STEPS))


def shared_pairs(observations, peers, wp, issued, quantum_wh=METER_GUARD_WH):
    """Match independent nearby AC meters at identical UTC forecast intervals.

    peers is a list of (installed Wp, frozen observations, meter step Wh). The caller verifies
    distinct energy source and proximity. Conflicting peers are not averaged
    into apparent consensus. Invalid/coarse/ambiguous intervals stay unknown.
    """
    lookup = [{o.forecast.start: o for o in rows} for _, rows, _ in peers]
    result = {}
    for own in observations:
        f=own.forecast
        if not meter_candidate(own,wp,quantum_wh) or f.start+HOUR+FINALIZE_DELAY>issued:
            continue
        ratios=[]
        uncertainties=[]
        measured=[]
        for (peer_wp,_,peer_quantum), index in zip(peers,lookup):
            other=index.get(f.start)
            if (other is None or not meter_candidate(other,peer_wp,peer_quantum) or
                    abs(f.issued-other.forecast.issued)>1800 or
                    not comparable(f,other.forecast) or
                    (other.local_ghi is not None and other.local_ghi < 0)):
                continue
            ratios.append(other.ratio)
            uncertainties.append(2*peer_quantum/other.forecast.wh)
            if other.local_ghi is not None:
                measured.append(other.local_ghi/max(other.forecast.ghi,1.))
        if not ratios or max(ratios)-min(ratios)>.15:
            continue
        peer_ratio=median(ratios)
        # For a deficit both meters must be >2 coarse increments below their
        # model. A similarly-sized excess qualifies as a positive residual.
        # Over/underproduction in one meter alone is not shared weather.
        own_uncertainty=max(.12,2*quantum_wh/f.wh)
        peer_uncertainty=max(.12,*uncertainties)
        own_ratio=own.ratio
        agreement=abs(own_ratio-peer_ratio)<=.15
        shared=(agreement and ((own_ratio<=1-own_uncertainty and peer_ratio<=1-peer_uncertainty)
                               or (own_ratio>=1+own_uncertainty and peer_ratio>=1+peer_uncertainty)))
        peer_normal=abs(peer_ratio-1)<=.12
        if own.local_ghi is not None:
            measured.append(own.local_ghi/max(f.ghi,1.))
        if shared:
            common=median([own_ratio,peer_ratio])
            # If independently measured sky contradicts the shared residual,
            # retain the common-system diagnosis but do not adjust for weather.
            corroborated=not measured or all((m-1)*(common-1)>0 and abs(m-1)>=.12 for m in measured)
            result[f.start]=("shared" if corroborated else "ambiguous",common)
        elif peer_normal:
            result[f.start]=("peer_normal",peer_ratio)
        else:
            result[f.start]=("ambiguous",peer_ratio)
    return result


def infer_shared_weather(query, observations, pairs, wp, quantum_wh=METER_GUARD_WH):
    """Estimate only persistent common bias across different solar directions.

    A cloud event today is not a forecast of the cloud tomorrow. Require
    repeatable matched weather and wide solar-angle support before applying
    even a modest correction; otherwise expose the evidence without correction.
    """
    if query.clipped or query.elevation<8 or query.ghi<100 or query.wh<max(
            20.,wp*.01,quantum_wh*MIN_METER_STEPS):
        return SharedWeather(classification="not_comparable_or_coarse_meter")
    by_day={}
    directions=set()
    aligned=0
    for o in observations:
        f=o.forecast
        pair=pairs.get(f.start)
        if (pair is None or f.start+HOUR+FINALIZE_DELAY>query.issued or
                query.issued-f.start>60*86400 or f.season!=query.season or
                not comparable(query,f)):
            continue
        aligned+=1
        # Include normal/ambiguous pairs as neutral evidence, so a recurring
        # but infrequent coincident cloud does not create permanent bias.
        ratio=pair[1] if pair[0]=="shared" else 1.
        by_day.setdefault(f.day,[]).append(ratio)
        if pair[0]=="shared":
            directions.add(int(f.azimuth//30))
    daily=[median(v) for v in by_day.values()]
    n=len(daily)
    center=median(daily) if daily else None
    kwargs={"days":n,"median_ratio":center,"aligned_hours":aligned}
    if n<6 or len(directions)<3:
        return SharedWeather(**kwargs)
    direction=1 if center>1 else -1
    support=sum(direction*(r-1)>=.12 for r in daily)/n
    if support<.8 or abs(center-1)<.12 or np.percentile(daily,75)-np.percentile(daily,25)>.20:
        return SharedWeather(classification="variable_shared_residual",**kwargs)
    factor=max(.85,min(1.15,1+(center-1)*n/(n+5)))
    return SharedWeather(factor,"persistent_common_weather_or_system_bias",confidence="low",**kwargs)


def local_observations(observations,pairs,has_peers):
    """Keep local evidence separate from common/error-unresolved intervals."""
    if not has_peers:
        return list(observations)
    return [o for o in observations if
            pairs.get(o.forecast.start,("",))[0]=="peer_normal"
            or (o.local_ghi is not None and pairs.get(o.forecast.start,("",))[0]!="shared"
                and .80<=o.local_ghi/max(o.forecast.ghi,1)<=1.20
                and o.forecast.start not in pairs)]



def _finite(value):
    return value is not None and isfinite(value)


def integrate_counter(samples: Iterable[Sample], start: int, max_wh: float,
                      require_irradiance: bool = False) -> tuple[float | None, float | None, str]:
    """Hour energy from fresh cumulative counter samples bracketing both edges.

    No extrapolation/zero filling. A reset, invalid reading, excluded state or
    excessively wide sample gap anywhere in the hour invalidates the interval.
    An optional local pyranometer (unshaded horizontal GHI) is trapezoid-integrated.
    """
    end = start + HOUR
    rows = sorted(samples, key=lambda x: x.ts)
    before = [i for i, x in enumerate(rows) if x.ts <= start]
    after = [i for i, x in enumerate(rows) if x.ts >= end and
             (x.counter_reported if x.counter_reported is not None else x.ts)>=end]
    if not before or not after:
        return None, None, "missing_boundary"
    first,last=before[-1],after[0]
    counter_rows=rows[first:last+1]
    if len(counter_rows) < 2 or any(b.ts-a.ts > MAX_SAMPLE_GAP or b.ts <= a.ts for a,b in zip(counter_rows, counter_rows[1:])):
        return None, None, "sample_gap"
    if any(x.excluded for x in counter_rows):
        return None, None, "excluded"
    if any(not _finite(x.counter_wh) or x.counter_wh < 0 for x in counter_rows):
        return None, None, "invalid_counter"
    if any(b.counter_wh < a.counter_wh - .01 for a,b in zip(counter_rows,counter_rows[1:])):
        return None, None, "counter_reset"

    def report_series(records,value,reported):
        # Use true sensor report timestamps, not repeated polling timestamps.
        # This avoids moving 5-minute meter updates into the wrong hour.
        times={}
        previous=-float("inf")
        for r in records:
            v=getattr(r,value)
            t=getattr(r,reported)
            t=r.ts if t is None else t
            if (not _finite(v) or v<0 or not _finite(t) or t<previous or
                    t>r.ts or r.ts-t>MAX_REPORT_GAP or (t in times and times[t]!=v)):
                return None
            previous=t
            times[t]=v
        ts=np.array(list(times))
        vs=np.array(list(times.values()))
        if (len(ts)<2 or ts[0]>start or ts[-1]<end or
                np.any(np.diff(ts)>MAX_REPORT_GAP)):
            return None
        return ts,vs

    series=report_series(counter_rows,"counter_wh","counter_reported")
    if series is None:
        return None,None,"meter_report_gap"
    ts,vs=series
    actual = float(np.interp(end, ts, vs) - np.interp(start,ts,vs))
    if actual < 0 or actual > max_wh:
        return None, None, "implausible_energy"
    local = None
    ghi_after=[i for i,r in enumerate(rows) if r.ts>=end and
               (r.ghi_reported if r.ghi_reported is not None else r.ts)>=end]
    if ghi_after:
        ghi_rows=rows[first:ghi_after[0]+1]
        if all(not r.excluded for r in ghi_rows) and all(0<b.ts-a.ts<=MAX_SAMPLE_GAP for a,b in zip(ghi_rows,ghi_rows[1:])):
            irradiation=report_series(ghi_rows,"ghi","ghi_reported")
            if irradiation is not None:
                t,g=irradiation
                grid=np.r_[start,t[(t>start)&(t<end)],end]
                sampled=np.interp(grid,t,g)
                local=float(np.sum((sampled[:-1]+sampled[1:])*np.diff(grid)/2)/HOUR)
    if require_irradiance and local is None:
        return actual, None, "missing_irradiance"
    return actual, local, "valid"


def forecast_rows(frame: pd.DataFrame, weather: pd.DataFrame, site, ac_limit_w=None,
                  issued: float = 0.) -> list[Forecast]:
    """Align the provider's preceding-hour means to matching UTC interval starts.

    Midpoint solar angles index learned spatial residuals, not wall-clock hours.
    This adapter doesn't modify the physical model or its forecast frame.
    """
    if frame.empty:
        return []
    starts = frame.index.tz_convert("UTC")
    positions = pvlib.solarposition.get_solarposition(starts+pd.Timedelta(minutes=30),
                                                       site.latitude, site.longitude)
    wx = weather.copy()
    wx.index = wx.index.tz_convert("UTC") - pd.Timedelta(hours=1)
    wx = wx.reindex(starts)
    rows = []
    for i, (ts, p) in enumerate(frame.iterrows()):
        w = wx.iloc[i]
        a = positions.iloc[i]
        dni, dhi, ghi = (max(0.,float(w[k])) if isfinite(float(w[k])) else float("nan")
                         for k in ("direct_normal_irradiance","diffuse_radiation","shortwave_radiation"))
        beam_h = dni*max(0.,sin(radians(a.apparent_elevation)))
        share = beam_h / (beam_h + dhi) if beam_h+dhi > 0 else 0.
        clipped = p.get("ac_clipping_wh",0.) > 1. or (ac_limit_w is not None and p.wh >= .95*ac_limit_w)
        # Keep Alpha 6 model losses in their original DC/AC units; never
        # subtract them again. A learned residual is relative to shaded AC Wh.
        def optional(row,key):
            v=row.get(key)
            return float(v) if v is not None and isfinite(float(v)) else None
        rows.append(Forecast(int(ts.timestamp()),issued,float(p.wh),float(p.unshaded_wh),
                             float(a.azimuth),float(a.apparent_elevation),dni,dhi,ghi,float(share),bool(clipped),
                             optional(p,"direct_dc_loss_wh"),optional(p,"diffuse_dc_loss_wh"),
                             optional(p,"electrical_dc_loss_wh"),optional(p,"ac_clipping_wh"),
                             optional(w,"temperature_2m")))
    return rows


def daylight_candidate(f: Forecast, wp: float) -> bool:
    # Under diffuse-dominated or low-sun conditions, a repeated ratio is not
    # specific enough for a directional obstruction learning model.
    return (f.elevation >= 8 and f.ghi >= 100 and f.dni >= 250 and f.beam_share >= .55
            and f.wh >= max(MIN_INTERVAL_WH, wp*MIN_EXPECTED_FRACTION)
            and not f.clipped)


def comparable(a: Forecast,b: Forecast) -> bool:
    return abs(a.beam_share-b.beam_share) <= .15 and .65 <= b.ghi/max(1.,a.ghi) <= 1.50


def angle_distance(a,b):
    az = abs((a.azimuth-b.azimuth+180)%360-180)
    el = abs(a.elevation-b.elevation)
    return az,el


def _daily_ratios(rows, quantum_wh=METER_GUARD_WH):
    by_day = {}
    for obs in rows:
        by_day.setdefault(obs.forecast.day, []).append(
            1. if obs.ratio<1. and obs.forecast.wh-obs.actual_wh<2*quantum_wh else obs.ratio)
    return [median(v) for v in by_day.values()]


def infer(query: Forecast, observations: Iterable[Observation], wp: float,
          measured_irradiance_required: bool = False, quantum_wh: float = METER_GUARD_WH) -> Prediction:
    """Bounded downward residual correction on repeatable, localized deficits.

    Require contrasting nearby sun angles and independent solar days.
    When actual local irradiance is unavailable, forecast-clear is not proof of
    clear weather: require more dates, report low confidence, and cap correction.
    Non-local underperformance is visible as a diagnostic only, never corrected.
    """
    if not daylight_candidate(query,wp) or query.wh<quantum_wh*MIN_METER_STEPS:
        return Prediction(classification="not_comparable_weather_or_clipping",season=query.season)
    close,neighbors,opposite,opposite_neighbors = [],[],[],[]
    for obs in observations:
        f=obs.forecast
        # Strict causality: the observation must have finished before issuance.
        if f.start+HOUR > query.issued or query.issued-f.start > RETENTION_DAYS*86400:
            continue
        if not meter_candidate(obs,wp,quantum_wh) or not daylight_candidate(f,wp) or not comparable(query,f):
            continue
        if obs.ratio is None or not .03 <= obs.ratio <= 1.50:
            continue  # outages, wrong meter or heavy curtailment cannot teach shade
        if obs.local_ghi is not None:
            if not .80 <= obs.local_ghi/max(f.ghi,1) <= 1.20:
                continue  # measured sky and the forecast disagree
        elif measured_irradiance_required:
            continue
        da,de=angle_distance(query,f)
        if f.season != query.season:
            if "transition" not in (f.season,query.season):
                if da<=12 and de<=6:
                    opposite.append(obs)
                elif da<=40 and de<=13:
                    opposite_neighbors.append(obs)
            continue
        if da <= 12 and de <= 6:
            close.append(obs)
        elif da <= 40 and de <= 13:
            neighbors.append(obs)
    ratios = _daily_ratios(close,quantum_wh)
    control = _daily_ratios(neighbors,quantum_wh)
    measured_days=len({x.forecast.day for x in close if x.local_ghi is not None})
    n=len(ratios)
    alt = _daily_ratios(opposite,quantum_wh)
    alt_control = _daily_ratios(opposite_neighbors,quantum_wh)
    if not ratios:
        return Prediction(days=0,season=query.season,other_season_days=len(alt))
    center=median(ratios)
    outside=median(control) if control else None
    measured = all(o.local_ghi is not None for o in close)
    required = 4 if measured else 6
    kwargs={"days":n,"median_ratio":center,"neighbor_ratio":outside,"measured_irradiance_days":measured_days,
            "season":query.season,"other_season_days":len(alt),
            "other_season_median_ratio":median(alt) if alt else None}
    # A season change can suggest deciduous vegetation, but only with
    # comparable irradiance, stable independent days in *both* cohorts, and
    # corroborating measured sky. Power alone cannot identify species/trees.
    if (n>=required and len(alt)>=required and len(control)>=required and len(alt_control)>=required
            and measured and all(o.local_ghi is not None for o in opposite+neighbors+opposite_neighbors)
            and median(control)>=.82 and median(alt_control)>=.82):
        coherent=(np.percentile(ratios,75)-np.percentile(ratios,25)<=.20 and
                  np.percentile(alt,75)-np.percentile(alt,25)<=.20)
        relative=center/median(control)
        relative_alt=median(alt)/median(alt_control)
        warm=relative if query.season=="likely_leaf_on" else relative_alt
        cold=relative_alt if query.season=="likely_leaf_on" else relative
        if coherent:
            kwargs["seasonal_hypothesis"]=("stronger_residual_in_likely_leaf_on_period"
                                             if cold-warm>=.18 else "no_leaf_on_specific_deficit")
    if n < required:
        return Prediction(**kwargs)
    if center >= .82:
        return Prediction(classification="no_repeatable_deficit",**kwargs)
    spread = float(np.percentile(ratios,75)-np.percentile(ratios,25))
    low = sum(v<.82 for v in ratios)/n
    if low < .80 or spread > .20:
        return Prediction(classification="variable_residual",**kwargs)
    if len(control)<required or outside is None or outside < .82 or outside-center < .18:
        return Prediction(classification="repeatable_performance_deficit_not_localized",**kwargs)
    # Shrink toward 1; further cap the effect where actual irradiance is missing.
    # This never claims a confirmed obstruction, nor learns from corrected forecasts.
    shrink = n/(n+3)
    factor=max(.55 if measured else .70, 1-shrink*(1-center))
    return Prediction(factor,"suspected_additional_directional_shading",
                      "moderate" if measured else "low",**kwargs)


class LearningArchive:
    """Bounded JSON-serializable store of frozen rows, observations and samples."""
    def __init__(self):
        self.pending: dict[int,Forecast] = {}
        self.observations: list[Observation] = []
        self.samples: list[Sample] = []

    def archive(self, rows, now):
        for f in rows:
            if f.valid() and f.issued <= now and f.start > now and f.start not in self.pending:
                self.pending[f.start]=f
        self.prune(now)

    def sample(self,s:Sample):
        if not self.samples or s.ts > self.samples[-1].ts:
            self.samples.append(s)
        self.prune(s.ts)

    def finalize(self,now,max_wh,require_irradiance=False):
        for ts,f in sorted(self.pending.copy().items()):
            # allowance for the first sample after the end boundary.
            if ts+HOUR+FINALIZE_DELAY > now:
                continue
            actual,ghi,reason=integrate_counter(self.samples,ts,max_wh,require_irradiance)
            self.observations.append(Observation(f,actual,ghi,reason))
            self.pending.pop(ts)
        self.prune(now)

    def prune(self,now):
        self.samples=[x for x in self.samples if x.ts >= now-4*HOUR][-300:]
        self.observations=[x for x in self.observations if x.forecast.start>=now-RETENTION_DAYS*86400][-RETENTION_DAYS*24:]
        self.pending={k:v for k,v in self.pending.items() if k>=now-4*HOUR and k<=now+MAX_LEAD_SECONDS}

    def as_json(self):
        return {"pending":[asdict(f) for f in self.pending.values()],
                "observations":[asdict(o) for o in self.observations],
                "samples":[asdict(s) for s in self.samples]}

    @classmethod
    def from_json(cls,data):
        arc=cls()
        try:
            for d in data.get("pending",[]):
                f=Forecast(**d)
                if f.valid():arc.pending[f.start]=f
            for d in data.get("observations",[]):
                o=Observation(Forecast(**d["forecast"]),d["actual_wh"],d["local_ghi"],d["reason"])
                if o.forecast.valid() and (o.actual_wh is None or _finite(o.actual_wh)):
                    arc.observations.append(o)
            arc.samples=sorted([Sample(**s) for s in data.get("samples",[])],key=lambda s:s.ts)
        except (ValueError,TypeError,KeyError,AttributeError):
            return cls()
        return arc
