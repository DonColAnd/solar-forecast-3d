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
from math import isfinite

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, VERSION
from .layout import HORIZON_MODEL
from .learning import (LearningArchive, Sample, MODEL_VERSION,
                       forecast_rows, infer)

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
        self.options=dict(entry.options.get(OPT_KEY,{}))
        self.enabled=bool(self.options.get("energy_entity"))
        self.site=site
        self.wp=sum(m.wp for m in layout.modules) if layout else array.wp
        self.cap=array.ac_limit_w
        detailed=layout is not None and layout.electrical is not None
        suffix=".electrical_v1" if detailed else ""
        self.store=Store(hass,1,f"{DOMAIN}.{entry.entry_id}.production_learning{suffix}")
        # A model / layout / sensor change invalidates prior residuals, not the
        # integration's physical forecast. Never blend ratios across versions.
        identity={"model":MODEL_VERSION,"physical_version":VERSION if detailed else "0.1.0a8","horizon_model":HORIZON_MODEL,
                  "config":dict(entry.data),"options":dict(entry.options)}
        self.identity=sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
        self.archive=LearningArchive()
        self.loaded=False
        self.frame=None
        self.rows=[]
        self.unsub=None
        self.error=None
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
            predictions=await self.hass.async_add_executor_job(self._correct,rows,known,now)
            corrected=frame.copy()
            corrected["learned_wh"]=[r["corrected_wh"] for r in predictions]
            self.frame=corrected
            self.rows=predictions
            self.store.async_delay_save(self._dump,15)
            self.last_saved=now
            self.error=None
        except Exception:
            # Never break or silently replace a successful physical forecast.
            self.frame=None
            self.rows=[]
            self.error="learning_unavailable"
            _LOGGER.warning("Solar Forecast 3D production learning unavailable",exc_info=True)

    @property
    def require_irradiance(self):
        return bool(self.options.get("irradiance_entity"))

    @property
    def max_wh(self):
        return (self.cap if self.cap is not None else self.wp)*1.25

    def _correct(self,rows,observations,now):
        out=[]
        for f in rows:
            # No retroactive correction of already started/finished hours.
            p=infer(f,observations,self.wp,self.require_irradiance) if f.start>now else None
            out.append({"time":datetime.fromtimestamp(f.start,timezone.utc).isoformat(),
                        "wh":f.wh,"corrected_wh":f.wh*(p.factor if p else 1.),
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
                 "likely_season":o.forecast.season}
                for o in self.archive.observations[-72:]]

    def status(self):
        obs=self.archive.observations
        usable=[o for o in obs if o.reason=="valid"]
        last=obs[-1] if obs else None
        return {"enabled":self.enabled,"model":MODEL_VERSION,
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
