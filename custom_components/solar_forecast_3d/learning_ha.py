"""HA lifecycle adapter for forward-only production learning.

The selected source is an existing, separate PV AC-production energy counter.
Minute snapshots are local; no recorder history is rewritten or assumed.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
from math import isfinite, radians, sin, cos, asin, sqrt

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, PHYSICAL_LEARNING_VERSION
from .layout import HORIZON_MODEL
from .learning import (LearningArchive, Sample, MODEL_VERSION, ARCHIVE_VERSION, METER_GUARD_WH,
                       forecast_rows, infer, shared_pairs, infer_shared_weather, local_observations)

_LOGGER = logging.getLogger(__name__)
OPT_KEY = "production_learning"
FRESH_SECONDS = 600


def source_eligible(hass,entity_id,kind,*,require_value=False):
    """Return whether the explicitly selected independent input has the right units."""
    if not isinstance(entity_id,str) or not entity_id.startswith(("sensor.","binary_sensor.")):
        return False
    ent = er.async_get(hass).async_get(entity_id)
    if ent and ent.platform==DOMAIN:
        return False
    state=hass.states.get(entity_id)
    if state is None:
        return False
    if kind=="energy":
        valid=(entity_id.startswith("sensor.") and state.attributes.get("device_class")=="energy"
               and state.attributes.get("state_class") in ("total","total_increasing")
               and state.attributes.get("unit_of_measurement") in ("Wh","kWh"))
    elif kind=="irradiance":
        valid=(entity_id.startswith("sensor.") and state.attributes.get("unit_of_measurement") in ("W/m²","W/m2"))
    else:
        valid=entity_id.startswith("binary_sensor.")
    if not require_value:
        return valid
    if kind=="excluded":
        return valid and state.state in ("on","off")
    try:
        return valid and isfinite(float(state.state)) and float(state.state)>=0
    except (ValueError,TypeError):
        return False


class ProductionLearning:
    def __init__(self,hass,entry,site,array,layout):
        self.hass=hass
        self.entry_id=entry.entry_id
        self.options=dict(entry.options.get(OPT_KEY,{}))
        self.enabled=bool(self.options.get("energy_entity"))
        self.site=site
        try:
            self.quantum_wh=float(self.options.get("meter_quantum_wh",METER_GUARD_WH))
        except (ValueError,TypeError):
            self.quantum_wh=METER_GUARD_WH
        if not isfinite(self.quantum_wh) or not .1<=self.quantum_wh<=1000:
            self.quantum_wh=METER_GUARD_WH
        self.wp=sum(m.wp for m in layout.modules) if layout else array.wp
        self.cap=array.ac_limit_w
        detailed=layout is not None and layout.electrical is not None
        suffix=".electrical_v1" if detailed else ""
        self.store=Store(hass,1,f"{DOMAIN}.{entry.entry_id}.production_learning{suffix}")
        # A model / layout / sensor change invalidates prior residuals, not the
        # integration's physical forecast. Never blend ratios across versions.
        archived_options=dict(entry.options)
        if OPT_KEY in archived_options:
            archived_options[OPT_KEY]={k:v for k,v in self.options.items() if k not in ("meter_quantum_wh","weather_comparison")}
        identity={"model":ARCHIVE_VERSION,"physical_version":PHYSICAL_LEARNING_VERSION if detailed else "0.1.0a8","horizon_model":HORIZON_MODEL,
                  "config":dict(entry.data),"options":archived_options}
        self.identity=sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
        self.archive=LearningArchive()
        self.loaded=False
        self.frame=None
        self.rows=[]
        self.unsub=None
        self.error=None
        self.shared_evidence={}
        self.last_saved=0.

    async def async_prepare(self,frame,weather):
        """Return no new physical frame; publish separate future correction."""
        if not self.enabled:
            return
        try:
            if not self.loaded:
                stored=await self.store.async_load()
                if stored and stored.get("identity")==self.identity:
                    self.archive=LearningArchive.from_json(stored.get("archive",{}))
                self.loaded=True
            # The timestamp is after physical computation so late results cannot
            # be treated as forecasts issued before the observation.
            now=datetime.now(timezone.utc).timestamp()
            self.archive.finalize(now,self.max_wh,self.require_irradiance)
            rows=await self.hass.async_add_executor_job(forecast_rows,frame,weather,self.site,self.cap,now)
            # Archive immutable first short-term forecast prior to observation.
            self.archive.archive(rows,now)
            # Capture only observations finalized before this issuance.
            known=list(self.archive.observations)
            peers=self._peer_snapshots()
            pairs=await self.hass.async_add_executor_job(shared_pairs,known,peers,self.wp,now,self.quantum_wh)
            predictions=await self.hass.async_add_executor_job(self._correct,rows,known,now,peers,pairs)
            corrected=frame.copy()
            corrected["learned_wh"]=[r["corrected_wh"] for r in predictions]
            self.frame=corrected
            self.rows=predictions
            self.shared_evidence=pairs
            self.store.async_delay_save(self._dump,15)
            self.last_saved=now
            self.error=None
        except Exception:
            # Never break or silently replace a successful physical forecast.
            self.frame=None
            self.rows=[]
            self.shared_evidence={}
            self.error="learning_unavailable"
            _LOGGER.warning("Solar Forecast 3D production learning unavailable",exc_info=True)

    @property
    def require_irradiance(self):
        return bool(self.options.get("irradiance_entity"))

    @property
    def max_wh(self):
        return (self.cap if self.cap is not None else self.wp)*1.25

    def _peer_snapshots(self,include_rows=True):
        """Other explicitly configured production meters within 1km.

        Snapshot on the HA event loop; pure inference runs off-thread.
        Proximity is not proof of shared exposure or independent metering.
        """
        peers=[]
        seen={self.options.get("energy_entity")}
        for eid,c in self.hass.data.get(DOMAIN,{}).items():
            peer=getattr(c,"learning",None)
            if eid==self.entry_id or peer is None or not peer.enabled:
                continue
            source=peer.options.get("energy_entity")
            if not source or source in seen:
                continue
            lat1,lat2=radians(self.site.latitude),radians(peer.site.latitude)
            dlat=lat2-lat1
            dlon=radians(peer.site.longitude-self.site.longitude)
            distance=6371000*2*asin(min(1,sqrt(sin(dlat/2)**2+cos(lat1)*cos(lat2)*sin(dlon/2)**2)))
            if distance>1000:
                continue
            seen.add(source)
            peers.append((peer.wp,list(peer.archive.observations) if include_rows else (),peer.quantum_wh))
        return peers

    def _correct(self,rows,observations,now,peers=(),pairs=None):
        out=[]
        if pairs is None:
            pairs=shared_pairs(observations,peers,self.wp,now,self.quantum_wh)
        local=local_observations(observations,pairs,bool(peers))
        for f in rows:
            # No retroactive correction of already started/finished hours.
            p=infer(f,local,self.wp,self.require_irradiance,self.quantum_wh) if f.start>now else None
            weather=infer_shared_weather(f,observations,pairs,self.wp,self.quantum_wh) if f.start>now and peers else None
            wf=weather.factor if weather else 1.
            sf=p.factor if p else 1.
            # Both are estimated against raw physical energy, on disjoint
            # training evidence. Do not stack a common and a local correction
            # in an ambiguous hour; a local directional model takes precedence.
            applied=sf if sf!=1. else wf
            if self.cap is not None and applied>1. and f.wh>0:
                applied=max(1.,min(applied,self.cap/f.wh))
            out.append({"time":datetime.fromtimestamp(f.start,timezone.utc).isoformat(),
                        "wh":f.wh,"corrected_wh":f.wh*applied,
                        "local_factor":sf,"weather_factor":wf,
                        "weather_residual":asdict(weather) if weather else None,
                        "applied_factor":applied,
                        "modeled_loss_fraction":f.modeled_loss,
                        "direct_dc_loss_wh":f.direct_dc_loss_wh,"diffuse_dc_loss_wh":f.diffuse_dc_loss_wh,
                        "electrical_dc_loss_wh":f.electrical_dc_loss_wh,"ac_clipping_wh":f.ac_clipping_wh,
                        "sun_azimuth":f.azimuth,"sun_elevation":f.elevation,
                        **(asdict(p) if p else {"factor":1.,"classification":"not_future","confidence":"none",
                                               "days":0,"median_ratio":None,"neighbor_ratio":None,
                                               "measured_irradiance_days":0})})
        return out

    def _dump(self):
        return {"identity":self.identity,"archive":self.archive.as_json()}

    def _read(self,field,kind,now):
        entity=self.options.get(field)
        if not entity or not source_eligible(self.hass,entity,kind,require_value=True):
            return None,None
        state=self.hass.states.get(entity)
        reported=getattr(state,"last_reported",state.last_updated).timestamp()
        if not 0 <= now-reported <= FRESH_SECONDS:
            return None,None
        if kind=="excluded":
            return state.state=="on",reported
        value=float(state.state)
        if kind=="energy" and state.attributes["unit_of_measurement"]=="kWh":
            value*=1000.
        return value,reported

    @callback
    def async_sample(self,_time=None):
        if not self.loaded or not self.enabled:
            return
        now=datetime.now(timezone.utc).timestamp()
        counter,counter_ts=self._read("energy_entity","energy",now)
        ghi,ghi_ts=self._read("irradiance_entity","irradiance",now)
        excluded,_=self._read("exclusion_entity","excluded",now)
        # Configured exclusion sensor missing/stale is not silently treated as off.
        exclusion_maybe=self.options.get("exclusion_entity") and excluded is not False
        self.archive.sample(Sample(now,counter,ghi,bool(exclusion_maybe),counter_ts,ghi_ts))
        pending=len(self.archive.pending)
        self.archive.finalize(now,self.max_wh,self.require_irradiance)
        # Keep storage writes bounded; normal snapshots are persisted at most
        # every 5 minutes. An abrupt crash loses at most that sampling window,
        # causing incomplete hours to be skipped, never invented as zero.
        if pending!=len(self.archive.pending) or now-self.last_saved>=300:
            self.store.async_delay_save(self._dump,15)
            self.last_saved=now

    @callback
    def async_start(self):
        if self.enabled and not self.unsub:
            self.async_sample()
            self.unsub=async_track_time_interval(self.hass,self.async_sample,timedelta(minutes=1),
                                                name="solar production learning",cancel_on_shutdown=True)

    async def async_stop(self):
        if self.unsub:
            self.unsub()
            self.unsub=None
        if self.enabled and self.loaded:
            await self.store.async_save(self._dump())

    def recent_history(self):
        return [{"time":datetime.fromtimestamp(o.forecast.start,timezone.utc).isoformat(),
                 "issued":datetime.fromtimestamp(o.forecast.issued,timezone.utc).isoformat(),
                 "physical_wh":o.forecast.wh,"actual_wh":o.actual_wh,
                 "unshaded_wh":o.forecast.unshaded_wh,
                 "modeled_loss_fraction":o.forecast.modeled_loss,
                 "direct_dc_loss_wh":o.forecast.direct_dc_loss_wh,
                 "diffuse_dc_loss_wh":o.forecast.diffuse_dc_loss_wh,
                 "electrical_dc_loss_wh":o.forecast.electrical_dc_loss_wh,
                 "ac_clipping_wh":o.forecast.ac_clipping_wh,
                 "forecast_temperature_c":o.forecast.temperature_c,
                 "sun_azimuth":o.forecast.azimuth,"sun_elevation":o.forecast.elevation,
                 "forecast_dni":o.forecast.dni,"forecast_ghi":o.forecast.ghi,
                 "local_ghi":o.local_ghi,"quality":o.reason,
                 "likely_season":o.forecast.season,
                 "shared_residual_evidence":self.shared_evidence.get(o.forecast.start)}
                for o in self.archive.observations[-72:]]

    def status(self):
        obs=self.archive.observations
        usable=[o for o in obs if o.reason=="valid"]
        last=obs[-1] if obs else None
        return {"enabled":self.enabled,"model":MODEL_VERSION,
                "shared_residual_hours":sum(p[0]=="shared" for p in self.shared_evidence.values()),
                "meter_quantum_wh":self.quantum_wh,
                "nearby_peer_count":len(self._peer_snapshots(include_rows=False)),
                "weather_adjusted_future_hours":sum(r.get("applied_factor",1)!=1 and r.get("local_factor",1)==1 for r in self.rows),
                "source":self.options.get("energy_entity"),
                "weather_evidence":"local_ghi" if self.require_irradiance else "forecast_only",
                "completed_hours":len(obs),"valid_meter_hours":len(usable),
                "suspected_future_hours":sum(r["classification"]=="suspected_additional_directional_shading" for r in self.rows),
                "latest_interval":({"time":datetime.fromtimestamp(last.forecast.start,timezone.utc).isoformat(),
                                    "issued":datetime.fromtimestamp(last.forecast.issued,timezone.utc).isoformat(),
                                    "physical_wh":last.forecast.wh,"actual_wh":last.actual_wh,
                                    "modeled_loss_fraction":last.forecast.modeled_loss,
                                    "quality":last.reason} if last else None),
                "error":self.error}
