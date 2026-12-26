"""UI setup: one representative PV location per config entry."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .geo import Site, coverage_url, GeoDataError
from .forecast import Array


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                site = Site(user_input["latitude"], user_input["longitude"],
                            user_input["radius_m"], user_input.get("panel_elevation_m"),
                            user_input["exclusion_m"])
                Array(user_input["wp"], user_input["tilt"], user_input["azimuth"],
                      user_input.get("ac_limit_w"))
                # Coordinate transforms are synchronous; never block HA's event loop.
                await self.hass.async_add_executor_job(coverage_url, site)
            except (ValueError, GeoDataError):
                errors["base"] = "invalid_site"
            else:
                return self.async_create_entry(title=user_input["name"], data=user_input)

        schema = vol.Schema({
            vol.Required("name", default="PV array"): cv.string,
            vol.Required("latitude", default=self.hass.config.latitude):
                vol.All(vol.Coerce(float), vol.Range(min=-90, max=90)),
            vol.Required("longitude", default=self.hass.config.longitude):
                vol.All(vol.Coerce(float), vol.Range(min=-180, max=180)),
            vol.Required("wp", default=1000): vol.All(vol.Coerce(float), vol.Range(min=1)),
            vol.Required("tilt", default=30): vol.All(vol.Coerce(float), vol.Range(min=0, max=90)),
            vol.Required("azimuth", default=180): vol.All(vol.Coerce(float), vol.Range(min=0, max=359.999)),
            vol.Required("radius_m", default=300): vol.All(vol.Coerce(int), vol.Range(min=50, max=1000)),
            vol.Required("exclusion_m", default=2): vol.All(vol.Coerce(float), vol.Range(min=0, max=20)),
            vol.Optional("panel_elevation_m"): vol.Coerce(float),
            vol.Optional("ac_limit_w"): vol.All(vol.Coerce(float), vol.Range(min=1)),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
