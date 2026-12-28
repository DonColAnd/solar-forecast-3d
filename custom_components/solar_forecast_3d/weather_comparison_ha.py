"""HA lifecycle adapter for the independent, optional forecast experiment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .weather_comparison import ComparisonArchive, VERSION, MODELS, download_comparison_weather

_LOGGER=logging.getLogger(__name__)


class WeatherComparison:
    def __init__(self,hass,entry,learning):
        self.hass=hass
        self.learning=learning
        self.enabled=learning.enabled and bool(learning.options.get("weather_comparison"))
        self.identity=f"{VERSION}:{learning.identity}"
        self.store=Store(hass,1,f"{DOMAIN}.{entry.entry_id}.weather_comparison")
        self.archive=ComparisonArchive()
        self.frame=None
        self.loaded=False
        self.metrics={}
        self.error=None
        self.retrieved=None
        self.issued=None

    async def async_prepare(self,raw,compute):
        if not self.enabled:
            return
        try:
            if not self.loaded:
                stored=await self.store.async_load()
                if stored and stored.get("identity")==self.identity:
                    self.archive=ComparisonArchive.load(stored.get("pairs",[]))
                self.loaded=True
            weather,retrieved=await self.hass.async_add_executor_job(download_comparison_weather,self.learning.site)
            # Same original model/horizon/layout; caller only changes weather.
            candidate=await self.hass.async_add_executor_job(compute,weather)
            now=datetime.now(timezone.utc).timestamp()
            self.archive.archive(raw,candidate,now,retrieved,dt_util.DEFAULT_TIME_ZONE)
            self.frame=candidate
            self.retrieved=retrieved
            self.issued=now
            self.error=None
            self.store.async_delay_save(self._dump,15)
        except Exception:
            self.frame=None
            self.error="comparison_unavailable"
            _LOGGER.warning("Solar Forecast 3D optional weather comparison unavailable",exc_info=True)
        try:
            # Evaluation uses only independently measured valid meter hours
            # from the existing archive, not corrected or forecast values.
            known=list(self.learning.archive.observations)
            now=datetime.now(timezone.utc).timestamp()
            self.metrics=await self.hass.async_add_executor_job(
                self.archive.metrics,known,now,dt_util.DEFAULT_TIME_ZONE)
        except Exception:
            self.metrics={}
            _LOGGER.warning("Solar Forecast 3D comparison metrics unavailable",exc_info=True)

    def _dump(self):
        return {"identity":self.identity,"pairs":self.archive.dump()}

    async def async_stop(self):
        if self.enabled and self.loaded:
            await self.store.async_save(self._dump())

    def total(self,tomorrow=False):
        if self.frame is None:
            return None
        tz=dt_util.DEFAULT_TIME_ZONE
        day=dt_util.as_local(datetime.now(timezone.utc)).date()+timedelta(days=int(tomorrow))
        start=datetime.combine(day,datetime.min.time(),tzinfo=tz)
        end=datetime.combine(day+timedelta(days=1),datetime.min.time(),tzinfo=tz)
        expected=set(range(int(start.timestamp()),int(end.timestamp()),3600))
        part=self.frame.loc[self.frame.index.tz_convert(tz).date==day,"wh"]
        # Never pass off a partial total as a complete day, even for
        # missing nighttime weather (unknown is distinct from zero).
        if {int(t.timestamp()) for t in part.index}!=expected:
            return None
        return round(float(part.sum())/1000.,3)

    def status(self):
        return {"enabled":self.enabled,"model":VERSION,"models":list(MODELS),
                "baseline":"best_match","comparison_only":True,
                "meter_quantum_wh":self.learning.quantum_wh,
                "issued":self.issued,"candidate_retrieved":self.retrieved,
                "available_forecast_hours":len(self.frame) if self.frame is not None else 0,
                "archived_pairs":len(self.archive.pairs),
                "error":self.error,
                "matched":{k:{key:v for key,v in m.items() if key!="daily"}
                           for k,m in self.metrics.items()}}
