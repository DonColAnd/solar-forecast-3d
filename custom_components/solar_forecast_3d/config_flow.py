"""Confirm a representative PV-array centre before using local surface data."""
try:
    import probatio as vol  # current Home Assistant
except ImportError:
    import voluptuous as vol  # older Home Assistant
from homeassistant import config_entries
from homeassistant.helpers import config_validation as cv, selector

from .const import DOMAIN
from .geo import Site, coverage_url, GeoDataError
from .forecast import Array
from .address import Address, AddressError, search_address
from .layout import Layout
from .learning_ha import OPT_KEY, source_eligible


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1  # saved lat/lon and array fields remain backwards compatible

    @staticmethod
    def async_get_options_flow(config_entry):
        return ProductionLearningOptionsFlow()

    def __init__(self):
        self._previous = {}
        self._location = None
        self._candidate_label = None
        self._candidates = []

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["manual", "address"])

    async def async_step_reconfigure(self, user_input=None):
        self._previous = dict(self._get_reconfigure_entry().data)
        return self.async_show_menu(step_id="reconfigure", menu_options=["manual", "address"])

    async def async_step_manual(self, user_input=None):
        self._candidate_label = None
        self._location = {"latitude": self._previous.get("latitude", self.hass.config.latitude),
                          "longitude": self._previous.get("longitude", self.hass.config.longitude)}
        return await self.async_step_array()

    async def async_step_address(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get("manual_instead"):
                return await self.async_step_manual()
            if not user_input.get("send_address"):
                errors["send_address"] = "consent_required"
            else:
                try:
                    address = Address(user_input.get("municipality", ""), user_input.get("street", ""),
                                      user_input.get("house_number", ""), user_input.get("house_suffix", ""))
                    # No periodic address lookups or silent network fallback.
                    self._candidates = await self.hass.async_add_executor_job(search_address, address)
                except ValueError:
                    errors["base"] = "invalid_address"
                except AddressError:
                    errors["base"] = "address_unavailable"
                else:
                    if len(self._candidates) == 1:
                        return await self._use_candidate(0)
                    if self._candidates:
                        return await self.async_step_candidate()
                    errors["base"] = "address_not_found"
        # Deliberately do not persist or prefill the submitted street address.
        return self.async_show_form(step_id="address", errors=errors, data_schema=vol.Schema({
            vol.Optional("municipality", default=""): cv.string,
            vol.Optional("street", default=""): cv.string,
            vol.Optional("house_number", default=""): cv.string,
            vol.Optional("house_suffix", default=""): cv.string,
            vol.Required("send_address", default=False): selector.BooleanSelector(),
            vol.Optional("manual_instead", default=False): selector.BooleanSelector(),
        }))

    async def async_step_candidate(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get("manual_instead"):
                return await self.async_step_manual()
            index = user_input.get("candidate")
            if isinstance(index, str) and index.isdecimal() and int(index) < len(self._candidates):
                return await self._use_candidate(int(index))
            errors["candidate"] = "invalid_address"
        options = [selector.SelectOptionDict(value=str(i), label=c.label) for i, c in enumerate(self._candidates)]
        return self.async_show_form(step_id="candidate", errors=errors, data_schema=vol.Schema({
            vol.Optional("candidate"): selector.SelectSelector(selector.SelectSelectorConfig(options=options)),
            vol.Optional("manual_instead", default=False): selector.BooleanSelector(),
        }))

    async def _use_candidate(self, index):
        candidate = self._candidates[index]
        self._location = {"latitude": candidate.latitude, "longitude": candidate.longitude}
        self._candidate_label = candidate.label
        self._candidates = []
        return await self.async_step_array()

    async def async_step_array(self, user_input=None):
        errors = {}
        defaults = self._previous
        if user_input is not None:
            if not user_input.get("confirm_panel_center"):
                errors["confirm_panel_center"] = "confirm_required"
            else:
                try:
                    # Mapping to the unchanged stored entry fields is intentional.
                    loc = user_input["location"]
                    site = Site(float(loc["latitude"]), float(loc["longitude"]),
                                user_input["radius_m"], user_input.get("panel_elevation_m"), user_input["exclusion_m"])
                    Array(user_input["wp"], user_input["tilt"], user_input["azimuth"], user_input.get("ac_limit_w"))
                    name = user_input["name"].strip()
                    if not name or len(name) > 100:
                        raise ValueError("Invalid array name")
                    if self.source == "reconfigure" and self._get_reconfigure_entry().options.get("module_layout"):
                        if (site.latitude,site.longitude)!=(self._previous.get("latitude"),self._previous.get("longitude")):
                            errors["base"] = "layout_anchor_changed"
                            raise ValueError("Remove module layout before moving its anchor")
                        layout=Layout.from_dict(self._get_reconfigure_entry().options["module_layout"])
                        from .layout import validate_extent
                        validate_extent(site,layout)
                    await self.hass.async_add_executor_job(coverage_url, site)
                except (ValueError, KeyError, TypeError, GeoDataError):
                    errors.setdefault("base", "invalid_site")
                else:
                    data = {"name": name, "latitude": site.latitude, "longitude": site.longitude,
                            **{k: user_input[k] for k in ("wp", "tilt", "azimuth", "radius_m", "exclusion_m", "panel_elevation_m", "ac_limit_w") if k in user_input}}
                    if self.source == "reconfigure":
                        return self.async_update_reload_and_abort(self._get_reconfigure_entry(), title=name, data=data)
                    return self.async_create_entry(title=name, data=data)
            # Keep corrected map point and numeric entries when validation fails.
            if isinstance(user_input.get("location"), dict):
                self._location = user_input["location"]
            defaults = {**defaults, **user_input}
        fields = {
            vol.Required("name", default=defaults.get("name", "PV array")): cv.string,
            vol.Required("location", default=self._location or {"latitude": self.hass.config.latitude, "longitude": self.hass.config.longitude}):
                selector.LocationSelector(selector.LocationSelectorConfig(radius=False, icon="mdi:solar-power")),
            vol.Required("confirm_panel_center", default=False): selector.BooleanSelector(),
            vol.Required("wp", default=defaults.get("wp", 1000)): vol.All(vol.Coerce(float), vol.Range(min=1)),
            vol.Required("tilt", default=defaults.get("tilt", 30)): vol.All(vol.Coerce(float), vol.Range(min=0, max=90)),
            vol.Required("azimuth", default=defaults.get("azimuth", 180)): vol.All(vol.Coerce(float), vol.Range(min=0, max=359.999)),
            vol.Required("radius_m", default=defaults.get("radius_m", 300)): vol.All(vol.Coerce(int), vol.Range(min=50, max=1000)),
            vol.Required("exclusion_m", default=defaults.get("exclusion_m", 2)): vol.All(vol.Coerce(float), vol.Range(min=0, max=20)),
        }
        for key, validator in (("panel_elevation_m", vol.Coerce(float)), ("ac_limit_w", vol.All(vol.Coerce(float), vol.Range(min=1)))):
            marker = vol.Optional(key, default=defaults[key]) if defaults.get(key) is not None else vol.Optional(key)
            fields[marker] = validator
        # No full address is stored: label is only a transient result for the step.
        return self.async_show_form(step_id="array", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"reference": self._candidate_label or "—"}, last_step=True)


class ProductionLearningOptionsFlow(config_entries.OptionsFlowWithReload):
    """Explicit opt-in and separate production counter selection per entry."""
    async def async_step_init(self, user_input=None):
        options=dict(self.config_entry.options)
        old=options.get(OPT_KEY,{})
        errors={}
        defaults=old
        if user_input is not None:
            defaults=user_input
            if not user_input["enabled"]:
                options.pop(OPT_KEY,None)
                return self.async_create_entry(title="",data=options)
            energy=user_input.get("energy_entity")
            if not source_eligible(self.hass,energy,"energy"):
                errors["energy_entity"]="invalid_energy"
            elif any(e.entry_id != self.config_entry.entry_id and
                     e.options.get(OPT_KEY,{}).get("energy_entity")==energy
                     for e in self.hass.config_entries.async_entries(DOMAIN)):
                errors["energy_entity"]="duplicate_energy"
            for field,kind in (("irradiance_entity","irradiance"),("exclusion_entity","excluded")):
                if user_input.get(field) and not source_eligible(self.hass,user_input[field],kind):
                    errors[field]="invalid_source"
            if not errors:
                options[OPT_KEY]={k:user_input[k] for k in ("energy_entity","irradiance_entity","exclusion_entity","meter_quantum_wh","weather_comparison") if user_input.get(k)}
                return self.async_create_entry(title="",data=options)
        fields={
            vol.Required("enabled",default=bool(defaults.get("enabled",defaults.get("energy_entity")))):selector.BooleanSelector()
        }
        fields[vol.Optional("weather_comparison",default=bool(defaults.get("weather_comparison",False)))]=selector.BooleanSelector()
        fields[vol.Optional("meter_quantum_wh",default=defaults.get("meter_quantum_wh",100.))]=selector.NumberSelector(selector.NumberSelectorConfig(min=.1,max=1000,step=.1,mode=selector.NumberSelectorMode.BOX,unit_of_measurement="Wh"))
        for field,config in (
                ("energy_entity",{"domain":"sensor","device_class":"energy","unit_of_measurement":["Wh","kWh"]}),
                ("irradiance_entity",{"domain":"sensor","unit_of_measurement":["W/m²","W/m2"]}),
                ("exclusion_entity",{"domain":"binary_sensor"})):
            marker=vol.Optional(field,description={"suggested_value":defaults[field]}) if defaults.get(field) else vol.Optional(field)
            fields[marker]=selector.EntitySelector(selector.EntitySelectorConfig(filter=[config]))
        return self.async_show_form(step_id="init",data_schema=vol.Schema(fields),errors=errors,last_step=True)
