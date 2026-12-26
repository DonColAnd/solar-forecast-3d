# Solar Forecast 3D

Experimental Home Assistant integration for **site-specific solar production forecasting with actual local surface heights**. Started for NRW, Germany.

## Alpha 1 status

- Download real, geographically bounded Geobasis NRW DOM1 data (1 m GeoTIFF) via WCS 2.0.1.
- Derive a true-north 360-degree horizon at the centre of each PV array from nearby buildings, vegetation and terrain.
- Use Open-Meteo hourly irradiance and temperature together with PVLib sun positions. Compare expected AC energy with and without local direct-beam obstruction.
- Cache the static horizon in local Home Assistant storage; refresh weather approximately every 30 minutes.
- Expose today/tomorrow production, estimated shading losses, and current-hour forecast power. Experimental native Energy forecast provider.
- One Home Assistant entry per independently oriented array; default location is HA's configured coordinates.

**Status:** core algorithm and live data endpoints are being tested; not yet tested on a running Home Assistant installation, not ready for automated energy-management decisions.

## Run the standalone prototype

Python 3.12+:

```bash
python -m venv .venv
source .venv/bin/activate
pip install '.[test]'
python -m pytest -q
python -m custom_components.solar_forecast_3d.cli \
  --lat 51.20 --lon 6.69 --radius 150 \
  --wp 1000 --tilt 30 --azimuth 180
```

The example is a generic Neuss reference point, **not an identified private installation**. It outputs local `profile.json` and `forecast.json` (ignored by Git). Each forecast record represents energy in Wh during the hour **starting** at its UTC timestamp. The default observer is the sampled DOM elevation + 0.3 m; validate the location and choose a more precise absolute height for accurate results.

## Experimental Home Assistant setup

Copy `custom_components/solar_forecast_3d` into HA's `custom_components` folder, restart and add **Solar Forecast 3D** under Devices & services. Specify the centre coordinate, installed DC Wp, tilt, direction, radius and optionally panel elevation in the DSM's vertical datum and AC limit. Multiple arrays can be separately configured. The UI and native Energy dashboard provider still need validation on an actual HA host. On supported HA versions, add the integration's forecast to solar production in the Energy dashboard. No release or HACS listing yet.

## Limitations and next steps

- NRW-only first provider. Address search (with explicit user-initiated geocoding and coordinate confirmation), LoD2 fusion, automatic rooftop detection, exact module placement and other regions are planned.
- 1 m raster and 2 degree ray sampling can miss narrow obstructions. Trees are treated as opaque; no seasonal foliage, transparency or diffuse sky occlusion model yet. Source acquisition date can vary. A single representative point per array is not a module-level/string electrical model.
- Observer height comes from the clicked surface pixel unless explicitly supplied. Self-shadowing within the exclusion radius is omitted. Low sun may be obscured by objects beyond the scan radius.
- Weather is hourly, not a 5-minute forecast; five-minute samples integrate irradiance geometry within each hourly mean. Inverter loss and thermal model are intentionally simple. Shared inverter clipping, actual MPPT wiring and historical calibration are planned.
- Native libraries (rasterio/GDAL, pvlib) need compatible Python wheels on the target HA architecture. Unsupported platforms may need a separate service.
- A local horizon cache is not currently invalidated unless the site settings change or the entry is recreated; automatic refresh is planned.
- Today/tomorrow errors still depend on weather, location and model precision. Validate predicted vs measured production before relying on it for EV/battery scheduling.

## Data and privacy

No account or geocoding service required when using coordinates. The local installation sends the selected coordinate bounding box to Geobasis NRW and point coordinates to Open-Meteo, as necessary for those requests. Do not commit installation data or tokens.

Sources:
- [Geobasis NRW DOM1 WCS capabilities](https://www.wcs.nrw.de/geobasis/wcs_nw_dom?REQUEST=GetCapabilities&SERVICE=WCS), data license [DL-DE Zero 2.0](https://www.govdata.de/dl-de/zero-2-0).
- [Open-Meteo weather API](https://open-meteo.com/en/docs) (check usage terms before commercial distribution).
- [PVLib](https://pvlib-python.readthedocs.io/en/stable/).

## Roadmap

- [x] NRW WCS connector, raster horizon and standalone test harness.
- [x] Initial physical forecast and HA integration skeleton.
- [ ] Validate configuration flow and Energy provider on real Home Assistant.
- [ ] Address lookup + roof confirmation; LoD2 building data; provider abstraction.
- [ ] Multi-point array horizon, string-level modelling, shared inverter caps.
- [ ] Historical production calibration, EVCC validation.
- [ ] Interactive 3D visualisation and HACS release.
