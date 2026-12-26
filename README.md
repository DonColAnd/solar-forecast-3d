# Solar Forecast 3D

Experimental Home Assistant integration for **site-specific solar production forecasting with actual local surface heights**. Started for NRW, Germany.

## Alpha 2 status

- Download real, geographically bounded Geobasis NRW DOM1 data (1 m GeoTIFF) via WCS 2.0.1.
- Derive a true-north 360-degree horizon at the centre of each PV array from nearby buildings, vegetation and terrain.
- Use Open-Meteo hourly irradiance and temperature together with PVLib sun positions. Compare expected AC energy with and without local direct-beam obstruction.
- Cache the static horizon in local Home Assistant storage; refresh weather approximately every 30 minutes.
- Expose today/tomorrow production, estimated shading losses, and current-hour forecast power. Experimental native Energy forecast provider.
- One Home Assistant entry per independently oriented array; default location is HA's configured coordinates.

**Status:** standalone pipeline verified with live NRW surface data and Open-Meteo. Alpha 2 adds an optional official NRW address search, an adjustable Home Assistant map pin and reconfiguration. Tested against isolated HA Core 2026.10.4 with mocked external services; not tested on a production HA installation or for prediction accuracy. Do not rely on it for automated energy-management decisions yet.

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

Copy `custom_components/solar_forecast_3d` into HA's `custom_components` folder, restart and add **Solar Forecast 3D** under Devices & services. Choose the HA location/map or enter municipality, exact official street, numeric house number and optional suffix. Explicitly approve the one-time address lookup, select a matching building reference if needed, **move the pin to the actual PV module centre** and confirm it. Specify installed DC Wp, tilt, direction, radius and optionally panel elevation in the DSM's vertical datum and AC limit. Multiple separately oriented arrays can be configured, and the Reconfigure action can correct the location or array values later. The flow, sensors, reload and Energy provider are exercised in HA Core tests, but the live frontend and production host still require validation. On supported HA versions, add the integration's forecast to solar production in the Energy dashboard. Private development repository; no public HACS listing.

## Limitations and next steps

- NRW-only first provider. Optional exact address lookup is available; LoD2 roof-plane recognition, marking actual module polygons, automatic tilt/azimuth suggestions and other regions are planned.
- 1 m raster and 2 degree ray sampling can miss narrow obstructions. Trees are treated as opaque; no seasonal foliage, transparency or diffuse sky occlusion model yet. Source acquisition date can vary. A single representative point per array is not a module-level/string electrical model.
- Observer height comes from the clicked surface pixel unless explicitly supplied. Self-shadowing within the exclusion radius is omitted. Low sun may be obscured by objects beyond the scan radius.
- Weather is hourly, not a 5-minute forecast; five-minute samples integrate irradiance geometry within each hourly mean. Inverter loss and thermal model are intentionally simple. Shared inverter clipping, actual MPPT wiring and historical calibration are planned.
- Native libraries (rasterio/GDAL, pvlib) need compatible Python wheels on the target HA architecture. Unsupported platforms may need a separate service.
- A local horizon cache is not currently invalidated unless the site settings change or the entry is recreated; automatic refresh is planned.
- Today/tomorrow errors still depend on weather, location and model precision. Validate predicted vs measured production before relying on it for EV/battery scheduling.

## Data and privacy

No account or geocoding service required when using coordinates.

Optional address lookup sends the explicitly entered municipality, street, house number and optional suffix to the [Geobasis NRW building-reference API](https://ogc-api.nrw.de/gebref/v1/collections/gebref). Exact official spellings are required; a reference is not a roof centre. Explicit submission and consent are required, and no background address lookups or raw-address storage are performed. The map uses Home Assistant's usual map provider. After confirmation, the local installation sends the selected coordinate bounding box to Geobasis NRW and point coordinates to Open-Meteo, as needed for those requests. Do not commit installation data or tokens.

Sources:
- [Geobasis NRW DOM1 WCS capabilities](https://www.wcs.nrw.de/geobasis/wcs_nw_dom?REQUEST=GetCapabilities&SERVICE=WCS), data license [DL-DE Zero 2.0](https://www.govdata.de/dl-de/zero-2-0).
- [Open-Meteo weather API](https://open-meteo.com/en/docs) (check usage terms before commercial distribution).
- [PVLib](https://pvlib-python.readthedocs.io/en/stable/).

## Roadmap

- [x] NRW WCS connector, raster horizon and standalone test harness.
- [x] Initial physical forecast and HA integration skeleton.
- [x] Test configuration flow, sensors and native Energy provider on isolated Home Assistant Core.
- [ ] Verify map UI and actual sensors on a live installation.
- [x] Address lookup + explicit PV-centre map confirmation and reconfigure.
- [ ] LoD2 roof planes: detect roof geometry, propose azimuth and pitch, mark actual module polygons per array. Confirm values for flat roof, mounted tilted arrays and balcony PV instead of guessing.
- [ ] Multi-point array horizon, string-level modelling, shared inverter caps.
- [ ] Historical production calibration, EVCC validation.
- [ ] Interactive 3D visualisation and HACS release.

## Alpha 2 test environments

Standalone tests: `python -m pytest -q tests/test_address.py tests/test_geo.py tests/test_forecast.py`. HA Core test environment: Python 3.14, `pytest-homeassistant-custom-component==0.13.375` (Home Assistant 2026.10.4), `habluetooth==7.1.2`, `bleak==3.0.2`, `bluetooth-auto-recovery==1.6.4` (matching that HA version's Bluetooth manifest). Run `python -m pytest -q -o asyncio_mode=auto tests/ha`. These tests use no production HA instance or private address.
