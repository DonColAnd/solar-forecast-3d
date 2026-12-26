"""Refresh weather hourly; persist small static horizon locally."""
from dataclasses import asdict
from datetime import timedelta
import logging

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .geo import Horizon, Site, build_horizon
from .forecast import Array, compute_forecast, download_weather

_LOGGER = logging.getLogger(__name__)


class SolarCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name=DOMAIN, update_interval=timedelta(minutes=30))
        config = entry.data
        self.site = Site(config["latitude"], config["longitude"], config["radius_m"],
                         config.get("panel_elevation_m"), config["exclusion_m"])
        self.array = Array(config["wp"], config["tilt"], config["azimuth"],
                           config.get("ac_limit_w"))
        self.horizon = None
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.horizon")

    async def _async_update_data(self):
        try:
            if self.horizon is None:
                saved = await self.store.async_load()
                if saved and saved.get("site") == asdict(self.site):
                    try:
                        self.horizon = Horizon(**saved["horizon"])
                    except (ValueError, TypeError, KeyError):
                        self.horizon = None
                if self.horizon is None:
                    self.horizon = await self.hass.async_add_executor_job(build_horizon, self.site)
                    await self.store.async_save({"site": asdict(self.site),
                                                 "horizon": asdict(self.horizon)})
            weather = await self.hass.async_add_executor_job(download_weather, self.site)
            return await self.hass.async_add_executor_job(
                compute_forecast, self.site, self.array, self.horizon, weather)
        except Exception as exc:
            # Do not publish an unshaded fallback as if it were the real forecast.
            raise UpdateFailed(f"Solar forecast unavailable ({type(exc).__name__})") from exc
