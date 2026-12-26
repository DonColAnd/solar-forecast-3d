# Solar Forecast 3D

Experimental Home Assistant integration for **site-specific solar production forecasting with actual local surface heights**. Started for NRW, Germany.

## Alpha 5 status

- Download real, geographically bounded Geobasis NRW DOM1 data (1 m GeoTIFF) via WCS 2.0.1.
- Derive a true-north 360-degree horizon at the centre of each PV array from nearby buildings, vegetation and terrain.
- Use Open-Meteo hourly irradiance and temperature together with PVLib sun positions. Compare expected AC energy with and without local direct-beam obstruction.
- Cache the static horizon in local Home Assistant storage; refresh weather approximately every 30 minutes.
- Expose today/tomorrow production, estimated shading losses, and current-hour forecast power. Experimental native Energy forecast provider.
- One Home Assistant entry per inverter/system with independent roof orientations, strings, MPPT inputs and a shared optional AC limit.

**Status:** Alpha 5 adds automatically fetched NRW orthophotos aligned with the projected roof/module editor and a rotatable geometric 3D roof preview. Alpha 4 replaces the GDAL/Rasterio runtime with GeoTIFF and PROJ libraries that have HAOS-compatible wheels. Alpha 3 adds LoD2 roof detection and Module Studio, including per-module shading and electrical topology estimates. Alpha 2 introduced optional address search and a map pin. The core pipeline has been verified with public NRW data; HA Core 2026.10.4 tests use isolated instances and mocked external services. Production installation and prediction accuracy have not been verified.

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

Copy `custom_components/solar_forecast_3d` into HA's `custom_components` folder, restart and add **Solar Forecast 3D** under Devices & services. Choose the HA location/map or enter municipality, exact official street, numeric house number and optional suffix. Explicitly approve the one-time address lookup, select a matching building reference if needed, **move the pin to the actual PV module centre** and confirm it. Specify installed DC Wp, tilt, direction, radius and optionally panel elevation in the DSM's vertical datum and AC limit. Multiple separately oriented arrays can be configured, and the Reconfigure action can correct the location or array values later. The flow, sensors, reload and Energy provider are exercised in HA Core tests, but the live frontend and production host still require validation. On supported HA versions, add the integration's forecast to solar production in the Energy dashboard. Experimental public repository. Install via Settings → Marketplace → Add from link: https://github.com/DonColAnd/solar-forecast-3d (select the current Alpha pre-release). Not yet listed in the default Marketplace catalog.

## Module Studio (Alpha 5)

The selected, previously confirmed installation location automatically loads a 160 × 160 m true orthophoto from the official [Geobasis NRW WMS DOP](https://www.wms.nrw.de/geobasis/wms_nw_dop?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities) (`nw_dop_rgb`, EPSG:25832, 10 cm/pixel). Source: Geobasis NRW, [Datenlizenz Deutschland – Zero 2.0](https://www.govdata.de/dl-de/zero-2-0). No image upload, Google API key or browser-side coordinate transmission is required. Only the HA server requests the confirmed site's bounded projected extent; the JPEG is cached in memory per loaded entry. A photo failure does not block roof editing or forecasting. Orthophotos and LoD2 models can have different update dates; roof suggestions and module locations always require visual confirmation. 3D mode uses the actual LoD2 roof vertices and configured module inclinations/heights; it is a geometric preview, not a textured city model or a second shading simulation.

After installing/restarting HA, add the dashboard card **Solar Forecast 3D: Module Studio** or use:

```yaml
type: custom:solar-forecast-3d-module-studio
```

The card uses a top-down metre-scale plan derived from 3D roof geometry, not a photorealistic 3D model. It works with a selected configured entry and requires administrator access.

1. Select the inverter/system and click **Dachflächen laden**. This explicitly fetches nearby official CityGML LoD2 data. Select the appropriate roof polygon; its suggested true-north azimuth, pitch and height are editable. A flat roof has no intrinsic azimuth.
2. Enter actual module dimensions, Wp, mounting orientation and height. Choose rows/columns and spacing, then place the grid on the roof. Modules can be selected, edited, moved or removed. For balcony modules or tilted mounts use the manual option and confirm the actual geometry.
3. Configure 1–16 MPPTs, assign each module an MPPT and string ID, and choose series, DC optimizer, or microinverter/own MPPT. Enter datasheet Vmp/Voc/Isc ratio and optional power limit when available. Create one separate entry per physical inverter; e.g. two MPPTs on a rooftop system and four on a balcony system. Each microinverter module requires its own independent modeled MPPT.
4. Save the layout explicitly. This replaces the entry's representative-point production forecast, rather than adding a second forecast. Use the entry's shared AC limit and avoid adding the same inverter twice in HA Energy.
5. The time slider shows hourly shade fraction (night: unavailable), module/string/MPPT output and losses. Geometry/direct-beam loss, electrical mismatch loss and AC clipping are reported separately. Period totals are model estimates, not measured production.

Open `demo/module-studio.html` through a local static web server for an interactive synthetic preview. Layout and forecast data stay in HA; preview data are not an actual site.

## Optional production learning (experimental candidate)

See [production learning and measurement quality](docs/production-learning.md). Uses an explicitly selected independent AC energy counter; learns recurrent direction-dependent residuals only from previously issued forecasts and measured production, without replacing the existing physical forecast or controlling equipment.

## Limitations and next steps

- NRW-only first provider. LoD2 is building geometry, not panel detection or surveying; tree/building changes and source acquisition dates can vary. The editor uses roof polygons, not automatic detection of installed PV modules.
- 1 m DSM and 5° rays with nine points per module approximate geometric shading. Narrow shadows, self-shadows near the sampled point, distant obstructions, seasonal foliage and diffuse sky occlusion may be missed. Legacy single-point mode still uses 2° rays.
- Electrical estimates use three approximate bypass groups, piecewise I-V curves, common series current and shared MPPT voltage for parallel strings. Optimizers are idealized with conversion loss; they cannot restore missing irradiance. Actual inverter MPPT voltage/current operating limits, manufacturer-specific optimizer/string behaviour and cell-level modelling remain open. This is not electrical design/installation validation.
- Weather is hourly, not a 5-minute forecast; five-minute internal samples integrate geometry. The simple thermal model and shared AC cap are not calibrated.
- The GeoTIFF reader avoids GDAL compilation; pyproj and pvlib dependencies require compatible wheels for the target HA architecture. NRW uncompressed and deflate TIFF with EPSG:25832 and PixelIsArea are supported.
- Static horizons are cached until relevant site/layout settings change. Official LoD2 GML tiles can be large (bounded to 160 MB per tile). Roof data are fetched explicitly, not continuously.
- Validate installed geometry, electrical configuration and predicted versus measured production before using this for automatic EV/battery decisions.

## Data and privacy

No account or geocoding service required when using coordinates.

Optional address lookup sends the explicitly entered municipality, street, house number and optional suffix to the [Geobasis NRW building-reference API](https://ogc-api.nrw.de/gebref/v1/collections/gebref). Exact official spellings are required; a reference is not a roof centre. Explicit submission and consent are required, and no background address lookups or raw-address storage are performed. The map uses Home Assistant's usual map provider. After confirmation, the local installation sends the selected coordinate bounding box to Geobasis NRW and point coordinates to Open-Meteo, as needed for those requests. Do not commit installation data or tokens.

Sources:
- [Geobasis NRW DOM1 WCS capabilities](https://www.wcs.nrw.de/geobasis/wcs_nw_dom?REQUEST=GetCapabilities&SERVICE=WCS), data license [DL-DE Zero 2.0](https://www.govdata.de/dl-de/zero-2-0).
- [Open-Meteo weather API](https://open-meteo.com/en/docs) (check usage terms before commercial distribution).
- [Official NRW LoD2 tiles](https://www.opengeodata.nrw.de/produkte/geobasis/3dg/lod2_gml/lod2_gml/).
- [PVLib partial-shading example](https://pvlib-python.readthedocs.io/en/stable/gallery/shading/plot_partial_module_shading_simple.html).

## Roadmap

- [x] NRW WCS connector, raster horizon and standalone test harness.
- [x] Initial physical forecast and HA integration skeleton.
- [x] Test configuration flow, sensors and native Energy provider on isolated Home Assistant Core.
- [ ] Verify map UI and actual sensors on a live installation.
- [x] Address lookup + explicit PV-centre map confirmation and reconfigure.
- [x] LoD2 roof plane extraction, azimuth/pitch suggestions, editable module grid.
- [x] Multi-point module horizons, approximate electrical topology and shared inverter caps.
- [ ] Manufacturer-specific electrical models, 3D orbit view and measured calibration.
- [ ] Historical production calibration, EVCC validation.
- [ ] Interactive 3D visualisation and HACS release.

## Alpha 4 test environments

Standalone tests: `python -m pytest -q tests/test_address.py tests/test_geo.py tests/test_forecast.py tests/test_module_layout.py`. HA Core test environment: Python 3.14, `pytest-homeassistant-custom-component==0.13.375` (Home Assistant 2026.10.4), `habluetooth==7.1.2`, `bleak==3.0.2`, `bluetooth-auto-recovery==1.6.4` (matching that HA version's Bluetooth manifest). Run `python -m pytest -q -o asyncio_mode=auto tests/ha`. These tests use no production HA instance or private address.
