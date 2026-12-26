"""Today/tomorrow expected kWh, predicted current-hour watts and shading losses."""
from datetime import datetime, timedelta, timezone

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        SolarSensor(coordinator, entry, "today", "Forecast today", "energy"),
        SolarSensor(coordinator, entry, "tomorrow", "Forecast tomorrow", "energy"),
        SolarSensor(coordinator, entry, "unshaded_today", "Unshaded forecast today", "energy"),
        SolarSensor(coordinator, entry, "loss_today", "Shading loss today", "energy"),
        SolarSensor(coordinator, entry, "power_now", "Forecast power current hour", "power"),
    ])


class SolarSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key, name, kind):
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": entry.title,
            "manufacturer": "Solar Forecast 3D",
        }
        self._attr_device_class = SensorDeviceClass.POWER if kind == "power" else SensorDeviceClass.ENERGY
        self._attr_native_unit_of_measurement = UnitOfPower.WATT if kind == "power" else UnitOfEnergy.KILO_WATT_HOUR

    @property
    def native_value(self):
        data = self.coordinator.data
        if data is None or data.empty:
            return None
        now = datetime.now(timezone.utc)
        if self._key == "power_now":
            ts = now.replace(minute=0, second=0, microsecond=0)
            return round(float(data.loc[ts, "wh"])) if ts in data.index else None
        today = dt_util.as_local(now).date()
        day = today + timedelta(days=1) if self._key == "tomorrow" else today
        indices = data.index.tz_convert(dt_util.DEFAULT_TIME_ZONE)
        col = {"unshaded_today": "unshaded_wh", "loss_today": "shading_loss_wh"}.get(self._key, "wh")
        selected = data.loc[indices.date == day, col]
        # Forecast periods are full hours. Never present an empty selection as zero.
        return round(float(selected.sum()) / 1000, 3) if len(selected) else None
