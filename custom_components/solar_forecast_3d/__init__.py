"""Solar Forecast 3D Home Assistant integration (experimental)."""


async def async_setup_entry(hass, entry):
    from .const import DOMAIN
    from .coordinator import SolarCoordinator

    coordinator = SolarCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    return True


async def async_unload_entry(hass, entry):
    from .const import DOMAIN

    if await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
        hass.data[DOMAIN].pop(entry.entry_id, None)
        return True
    return False
