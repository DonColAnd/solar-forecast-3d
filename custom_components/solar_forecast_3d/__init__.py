"""Solar Forecast 3D Home Assistant integration (experimental)."""
from pathlib import Path


async def async_setup(hass, config):
    from .const import DOMAIN
    from .ws import register
    from .vegetation_ws import register_vegetation
    from .shadow_ws import register_shadow
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.components.frontend import add_extra_js_url, DATA_EXTRA_MODULE_URL
    hass.data.setdefault(DOMAIN,{})
    register(hass)
    register_vegetation(hass)
    register_shadow(hass)
    if getattr(hass,"http",None) is not None:
        url="/solar_forecast_3d/module-studio.js"
        shadow_url="/solar_forecast_3d/live-shadow.js"
        await hass.http.async_register_static_paths([StaticPathConfig(url,str(Path(__file__).parent/"module-studio.js"),False), StaticPathConfig(shadow_url,str(Path(__file__).parent/"live-shadow.js"),False)])
        if DATA_EXTRA_MODULE_URL in hass.data:
            add_extra_js_url(hass,url+"?v=0.1.0-alpha.16")
            add_extra_js_url(hass,shadow_url+"?v=0.1.0-alpha.16")
    return True



async def async_setup_entry(hass, entry):
    from .const import DOMAIN
    from .coordinator import SolarCoordinator

    coordinator = SolarCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    coordinator.learning.async_start()
    return True


async def async_unload_entry(hass, entry):
    from .const import DOMAIN

    if await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
        coordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator is not None:
            await coordinator.learning.async_stop()
            await coordinator.comparison.async_stop()
        return True
    return False
