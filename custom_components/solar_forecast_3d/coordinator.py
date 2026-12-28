"""Refresh weather hourly; persist small static horizon locally."""
from dataclasses import asdict
from functools import partial
from datetime import timedelta
import logging

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .local_surface import load as load_local
from .geo import Horizon, Site, build_horizon
from .forecast import Array, compute_forecast, download_weather, dashboard_weather
from .layout import Layout, geometry_horizons, HORIZON_MODEL, SAMPLES_PER_MODULE
from .module_forecast import compute_layout_forecast
from .learning_ha import ProductionLearning
from .weather_comparison_ha import WeatherComparison

_LOGGER = logging.getLogger(__name__)


class SolarCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name=DOMAIN, update_interval=timedelta(minutes=30))
        config = entry.data
        self.entry_id_map=entry.entry_id
        self.site = Site(config["latitude"], config["longitude"], config["radius_m"],
                         config.get("panel_elevation_m"), config["exclusion_m"])
        self.array = Array(config["wp"], config["tilt"], config["azimuth"],
                           config.get("ac_limit_w"))
        self.layout = Layout.from_dict(entry.options["module_layout"]) if entry.options.get("module_layout") else None
        self.learning = ProductionLearning(hass, entry, self.site, self.array, self.layout)
        self.comparison=WeatherComparison(hass,entry,self.learning)
        self.module_forecast = None
        self.module_horizons = None
        self.sky_cache = {}
        self.roof_cache = None
        self.roof_loading = False
        self.aerial_cache = None
        self.aerial_loading = False
        self.module_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.module_horizons")
        self.horizon = None
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.horizon")

    async def _load_horizons(self,store,*,local=None,digest=None):
        stored=await store.async_load()
        identity={"site":asdict(self.site),"layout":self.layout.geometry_json(),"model":HORIZON_MODEL}
        if digest:
            identity["surface"]=digest
        if stored and stored.get("identity")==identity:
            try:
                horizons={k:[Horizon(**h) for h in hs] for k,hs in stored["horizons"].items()}
                if set(horizons)=={m.id for m in self.layout.modules} and all(len(hs)==SAMPLES_PER_MODULE for hs in horizons.values()):
                    return horizons
            except (ValueError,TypeError,KeyError):
                pass
        if local is None:
            horizons=await self.hass.async_add_executor_job(geometry_horizons,self.site,self.layout)
        else:
            horizons=await self.hass.async_add_executor_job(partial(geometry_horizons,self.site,self.layout,local=local))
        await store.async_save({"identity":identity,"horizons":{k:[asdict(h) for h in hs] for k,hs in horizons.items()}})
        return horizons

    async def _async_update_data(self):
        try:
            if self.layout is not None:
                if self.module_horizons is None:
                    self.local_surface=None
                    try:
                        candidate=await self.hass.async_add_executor_job(load_local,self.site)
                        if candidate is not None:
                            from hashlib import sha256
                            import json
                            packet=candidate[0]
                            digest=sha256(json.dumps(packet,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                            suffix=f".map2.{digest[:16]}"
                            prefix=f"{DOMAIN}.{self.entry_id_map}"
                            store=Store(self.hass,1,prefix+".module_horizons"+suffix)
                            horizons=await self._load_horizons(store,local=candidate,digest=digest)
                            # Switch the independent archives only after the
                            # new geometry has actually succeeded. Never mix
                            # residuals from two physical models.
                            self.local_surface=candidate
                            self.module_horizons=horizons
                            self.learning.store=Store(self.hass,1,prefix+".production_learning"+suffix)
                            self.learning.identity=sha256((self.learning.identity+digest).encode()).hexdigest()
                            self.comparison.store=Store(self.hass,1,prefix+".weather_comparison"+suffix)
                            self.comparison.identity+=":"+digest
                    except (ValueError,OSError,RuntimeError,TypeError,KeyError,IndexError) as err:
                        _LOGGER.warning("Regional 3D layers unavailable (%s), using DOM1",type(err).__name__)
                    if self.module_horizons is None:
                        self.module_horizons=await self._load_horizons(self.module_store)
                weather = await self.hass.async_add_executor_job(download_weather, self.site)
                self.module_forecast = await self.hass.async_add_executor_job(compute_layout_forecast, self.site, self.layout, self.module_horizons, weather, self.array.ac_limit_w, self.array.derate, self.sky_cache)
                await self.learning.async_prepare(self.module_forecast.aggregate, weather)
                def candidate_compute(candidate_weather):
                    # An unknown intervening hour can change detailed
                    # inverter start/stop hysteresis. Never bridge that gap
                    # as if the unknown weather were a continuous simulation.
                    if self.layout.electrical is not None and any(
                        gap.total_seconds()!=3600 for gap in candidate_weather.index[1:]-candidate_weather.index[:-1]):
                        raise ValueError("Incomplete electrical comparison weather")
                    return compute_layout_forecast(self.site,self.layout,self.module_horizons,
                        candidate_weather,self.array.ac_limit_w,self.array.derate,self.sky_cache).aggregate
                await self.comparison.async_prepare(self.module_forecast.aggregate,candidate_compute)
                self.shadow_weather = dashboard_weather(weather)
                return self.module_forecast.aggregate
            if self.horizon is None:
                saved = await self.store.async_load()
                if saved and saved.get("site") == asdict(self.site) and saved.get("model") == HORIZON_MODEL:
                    try:
                        self.horizon = Horizon(**saved["horizon"])
                    except (ValueError, TypeError, KeyError):
                        self.horizon = None
                if self.horizon is None:
                    self.horizon = await self.hass.async_add_executor_job(build_horizon, self.site)
                    await self.store.async_save({"site": asdict(self.site), "model": HORIZON_MODEL,
                                                 "horizon": asdict(self.horizon)})
            weather = await self.hass.async_add_executor_job(download_weather, self.site)
            physical = await self.hass.async_add_executor_job(
                compute_forecast, self.site, self.array, self.horizon, weather)
            await self.learning.async_prepare(physical, weather)
            await self.comparison.async_prepare(physical,partial(compute_forecast,self.site,self.array,self.horizon))
            return physical
        except Exception as exc:
            # Do not publish an unshaded fallback as if it were the real forecast.
            raise UpdateFailed(f"Solar forecast unavailable ({type(exc).__name__})") from exc
