"""Native HA Energy dashboard forecast provider (UTC interval-start Wh)."""
from .const import DOMAIN


async def async_get_solar_forecast(hass, config_entry_id):
    coordinator = hass.data.get(DOMAIN, {}).get(config_entry_id)
    if coordinator is None or not coordinator.last_update_success or coordinator.data is None:
        return None
    return {"wh_hours": {ts.isoformat(): round(float(row.wh))
                         for ts, row in coordinator.data.iterrows()}}
