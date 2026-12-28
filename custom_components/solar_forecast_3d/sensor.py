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
    if coordinator.comparison.enabled:
        async_add_entities([
            ComparisonSensor(coordinator,entry,"today","Experimental weather forecast today"),
            ComparisonSensor(coordinator,entry,"tomorrow","Experimental weather forecast tomorrow"),
        ])
    if coordinator.learning.enabled:
        async_add_entities([
            LearnedSensor(coordinator,entry,"today","Learned forecast today"),
            LearnedSensor(coordinator,entry,"tomorrow","Learned forecast tomorrow"),
            LearningStatus(coordinator,entry)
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


class LearnedSensor(SolarSensor):
    """Optional separate correction; the standard HA Energy forecast is raw."""
    def __init__(self,coordinator,entry,key,name):
        super().__init__(coordinator,entry,key,name,"energy")
        self._attr_unique_id=f"{entry.entry_id}_learned_{key}"
    @property
    def native_value(self):
        frame=self.coordinator.learning.frame
        if frame is None or frame.empty:
            return None
        now=datetime.now(timezone.utc)
        day=dt_util.as_local(now).date()+timedelta(days=self._key=="tomorrow")
        selected=frame.loc[frame.index.tz_convert(dt_util.DEFAULT_TIME_ZONE).date==day,"learned_wh"]
        return round(float(selected.sum())/1000.,3) if len(selected) else None

    @property
    def extra_state_attributes(self):
        return {"physical_forecast_unchanged":True,
                "correction_scope":"future_hours_only",
                "weather_evidence":self.coordinator.learning.status()["weather_evidence"]}


class LearningStatus(CoordinatorEntity,SensorEntity):
    _attr_has_entity_name=True
    _attr_name="Production learning status"
    _attr_icon="mdi:chart-timeline-variant"

    def __init__(self,coordinator,entry):
        super().__init__(coordinator)
        self._attr_unique_id=f"{entry.entry_id}_learning_status"
        self._attr_device_info={"identifiers":{(DOMAIN,entry.entry_id)},
                               "name":entry.title,"manufacturer":"Solar Forecast 3D"}

    @property
    def native_value(self):
        status=self.coordinator.learning.status()
        if status["error"]:return None
        if status["suspected_future_hours"]:return "suspected_directional_deficit"
        if status["weather_adjusted_future_hours"]:return "persistent_common_residual"
        return "observing"

    @property
    def extra_state_attributes(self):
        return self.coordinator.learning.status()


class ComparisonSensor(SolarSensor):
    """Separate experiment; never registered as an Energy forecast provider."""
    def __init__(self,coordinator,entry,key,name):
        super().__init__(coordinator,entry,key,name,"energy")
        self._attr_unique_id=f"{entry.entry_id}_weather_comparison_{key}"
    @property
    def native_value(self):
        return self.coordinator.comparison.total(self._key=="tomorrow")
    @property
    def extra_state_attributes(self):
        return self.coordinator.comparison.status()
