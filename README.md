# Solar Forecast 3D

Experimental Home Assistant integration for **site-specific solar production forecasting with actual local surface heights**. Started for NRW, Germany.

## Alpha 19 · Dashboard shadow map

The existing `custom:solar-forecast-3d-live-shadow` dashboard card opens on the orthophoto. **Detailanalyse** opens the earlier inspector. Nearby systems can share the map, including a separate balcony inverter. Use the same view in **Module Studio → Schattenkarte** with a saved module layout. Explore local shadows over the orthophoto, rotate the 3D terrain view, or select a date and play the daylight timeline. Estimated seasonal canopy transmission affects the direct beam. The map uses the configured installation and public NRW data.

The map traces 30 × 60 local points per module in its tilted plane and softens edges. Its displayed mean follows the 27-point forecast. Where local shading differs by over 12 percentage points, the display interpolates the forecast grid to include more distant obstructions. These are visualization samples, not measured cells or extra forecast precision.

This prerelease keeps the Alpha 17 forecast model and its separate archives. Both dashboard resources and the shadow map import now use the same release version. Restart Home Assistant after updating through HACS, then refresh the dashboard. See the [German technical notes](docs/Hinweise.txt).

## Earlier development status (Alpha 9)

- Download real, geographically bounded Geobasis NRW DOM1 data (1 m GeoTIFF) via WCS 2.0.1.
- Derive a true-north 360-degree horizon at the centre of each PV array from nearby buildings, vegetation and terrain.
- Use Open-Meteo hourly irradiance and temperature together with PVLib sun positions. Compare expected AC energy with and without local direct-beam and isotropic diffuse-sky obstruction.
- Cache the static horizon in local Home Assistant storage; refresh weather approximately every 30 minutes.
- Expose today/tomorrow production, estimated shading losses, and current-hour forecast power. Experimental native Energy forecast provider.
- One Home Assistant entry per inverter/system with independent roof orientations, strings, MPPT inputs and a shared optional AC limit.

**Status:** Alpha 9 adds optional datasheet-aware conventional string and MPPT/inverter modeling, including low-light voltage, global startup hysteresis, current/voltage limits and separate loss diagnostics. The existing model stays the default. Alpha 8 adds opt-in NRW vegetation detection and manual crown confirmation (including evergreen crowns); Alpha 7 adds optional measured-production learning, recurring residual analysis by sun position and weather, and conditional seasonal evidence. Alpha 6 adds exact ray/cell intersection, finer 27-point module geometry, plane-of-array diffuse sky visibility, manual additional solid/seasonal canopy obstacles and per-module shadow inspection. Alpha 5 adds automatically fetched NRW orthophotos aligned with the projected roof/module editor and a rotatable geometric 3D roof preview. Alpha 4 replaces the GDAL/Rasterio runtime with GeoTIFF and PROJ libraries that have HAOS-compatible wheels. Alpha 3 adds LoD2 roof detection and Module Studio, including per-module shading and electrical topology estimates. Alpha 2 introduced optional address search and a map pin. The core pipeline has been verified with public NRW data; HA Core 2026.10.4 tests use isolated instances and mocked external services. Production installation and prediction accuracy have not been verified.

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

## Module Studio (Alpha 8)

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
5. The time slider shows direct-light transmission loss (night: unavailable), isotropic POA sky visibility, module/string/MPPT output and losses. Direct and diffuse DC losses sum to geometric DC loss; electrical mismatch and AC clipping are separately estimated. Ground reflection is not occluded. Period totals are model estimates, not measured production.
6. **Schattenanalyse** shows the selected saved module's min/max range across 27 samples and its centre-point DSM horizon; the orange map markers are ray-entry locations of the limiting anonymous DSM cells, NOT detected chimneys or trees. The yellow arrow and dot show solar direction/elevation at the selected hour's midpoint; five-minute points are used in the actual hourly energy integration. 3D shows LoD2 roofs, panels and explicitly configured obstruction cylinders; it is not a surveyed mesh or a physical occlusion renderer.
7. Optional additional obstruction: choose a confirmed solid object or deciduous canopy, tap its position on the plan or enter metre offsets, enter radius and lower/upper absolute elevations in the same height datum as the modules, explicitly confirm and add to the draft. Leaf-on start/end months (inclusive, can wrap the year) and leaf-on/off transmission fractions are editable; default UI values are illustrative hypotheses, not a measured species-specific calibration. Up to 16 confirmed obstructions, 0.1–30 m diameter, maximum height 50 m. Save the layout to apply. Existing layouts default to zero manual objects and are not rewritten; the numerical horizon cache is recomputed once after upgrading.

### Diffuse sky model and data resolution

For the true-north sky direction azimuth `a`, elevation `e` and a module tilt `b` / azimuth `p`, the isotropic radiance weight is `max(0, sin(b) cos(a-p) cos(e) + cos(b) sin(e)) cos(e)`. The visible integral above the local horizon is divided by the exact unblocked sky integral `π(1+cos(b))/2`. Elevations are analytically integrated and azimuths use 0.5° midpoint quadrature, with additional angular edges for manual obstacles. For a flat panel under a uniform horizon `h`, the result is `cos(h)²`; for any tilt under a fully clear sky it is 1. Ground reflection (fixed albedo 0.2) is unchanged because no reflection geometry is yet modelled. This is isotropic sky diffuse, not circumsolar, horizon-brightening or cloud-resolved radiance.

DSM ray tracing visits every crossed pixel at 2° angular resolution. Its native data are still 1 m cells, not 10 cm despite the orthophoto. The sample assumes cell-height columns and uses their nearest ray-entry distance; conservatively approximates height and does not invent detail. Each approximate bypass group now has a 3×3 centre-points grid (27 points/module). The 2° angular horizon is interpolated for direct sun geometry. Manually entered cylinders are intersected continuously using the actual sun angle, so a specified small known object is not limited to 2° bins or 1 m cells. Sub-module shading is still sampled; a tiny shadow may fall between samples.

Seasonal canopy calculations are deliberately additive: only explicitly confirmed deciduous objects get the configured calendar-dependent transmission. Overlapping manual canopies multiply their transmissions; the opaque DOM cutoff remains unchanged. If a tree is already represented by the DOM, its existing opaque shadow will not be made transparent in winter; automatically removing pixels could incorrectly unblock buildings. This feature models missing/partially represented confirmed canopy geometry, not an automatic tree detector, actual leaf area index or measured phenology.

Open `demo/module-studio.html` through a local static web server for an interactive synthetic preview. Layout and forecast data stay in HA; preview data are not an actual site.

## Optional production learning (experimental candidate)

See [production learning and measurement quality](docs/production-learning.md). Uses an explicitly selected independent AC energy counter; learns recurrent direction-dependent residuals only from previously issued forecasts and measured production, without replacing the existing physical forecast or controlling equipment.

## Limitations and next steps

- NRW-only first provider. LoD2 is building geometry, not panel detection or surveying; tree/building changes and source acquisition dates can vary. The editor uses roof polygons, not automatic detection of installed PV modules.
- Native DOM1 1 m sampling, 2° rays, 27 module points and fixed exclusion/scan radius remain approximations. Thin obstacles absent from the source, shade between points or angles, sources outside scan radius, actual nearby gaps/overhangs and acquisition-date changes may still be missed. Manual cylinder geometry can supplement missing objects but cannot classify or replace the opaque surface.
- NRW [official DOM1 metadata](https://data.gov.de/suche/daten/digitales-oberflachenmodell-1-nw) specifies 1 m grid spacing. [Official ALS/LAZ user information](https://www.bezreg-koeln.nrw.de/system/files/media/document/file/geobasis_hm_3dm_nutzerinfo_3d-messdaten_aus_dem_laserscanning.pdf) explains varying point classifications/acquisition and the 3DM data format. [Official 3D-mesh user information](https://www.bezreg-koeln.nrw.de/system/files/media/document/file/geobasis_lusat_3d-mesh_nutzerinfo_3d-mesh.pdf) describes source image GSD no higher than 10 cm and photogrammetric artefacts. Raw LAZ or b3dm mesh decoding, bounded adjacent tile extraction and classification validation are separate future provider work; neither source establishes uniform fine-resolution vegetation classification or guaranteed capture of thin antennae.
- Electrical estimates use three approximate bypass groups, piecewise I-V curves, common series current and shared MPPT voltage for parallel strings. Optimizers are idealized with conversion loss; they cannot restore missing irradiance. The default model has no device-aware MPPT limits; optional Alpha 9 models conventional strings using entered inverter/module data. Manufacturer-specific optimizer, cell-level and firmware behaviour remain open. This is not electrical design/installation validation.
- Weather is hourly, not a 5-minute forecast; five-minute internal samples integrate geometry. The simple thermal model and shared AC cap are not calibrated.
- The GeoTIFF reader avoids GDAL compilation; pyproj and pvlib dependencies require compatible wheels for the target HA architecture. NRW uncompressed and deflate TIFF with EPSG:25832 and PixelIsArea are supported.
- Static horizons are cached until site/layout or numerical model version changes. Official LoD2 GML tiles can be large (bounded to 160 MB per tile). Roof data are fetched automatically on first opening the editor, not continuously. Manual obstacle geometry remains in the selected integration entry and is never sent to the data providers.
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
- [x] Multi-point module horizons, isotropic POA diffuse-sky integration, approximate electrical topology, shared inverter caps and opt-in manually specified obstacles.
- [ ] Manufacturer-specific electrical models, 3D orbit view and measured calibration.
- [x] Forward-only learning from an independent measured AC energy counter.
- [ ] Historical reanalysis training (not a forecast accuracy test), EVCC validation.
- [ ] Interactive 3D visualisation and HACS release.

## Alpha 8 test environments

Standalone tests: `python -m pytest -q tests/test_address.py tests/test_geo.py tests/test_forecast.py tests/test_module_layout.py tests/test_aerial.py tests/test_diffuse_obstructions.py tests/test_learning.py`. Browser-independent geometry checks: `node tests/test_module_studio.mjs`. HA Core test environment: Python 3.14, `pytest-homeassistant-custom-component==0.13.375` (Home Assistant 2026.10.4), `habluetooth==7.1.2`, `bleak==3.0.2`, `bluetooth-auto-recovery==1.6.4` (matching that HA version's Bluetooth manifest). Run `python -m pytest -q -o asyncio_mode=auto tests/ha`. These tests use no production HA instance or private address.

### Automatic vegetation suggestions (experimental)

An explicit admin scan uses the official [NRW nDOM50 coverage](https://www.wcs.nrw.de/geobasis/wcs_nw_ndom?SERVICE=WCS&VERSION=2.0.1&REQUEST=DescribeCoverage&COVERAGEID=nw_ndom) (real 0.5 m relative object heights derived from summer, leaf-on aerial surveys) and [NRW DOP RGBI coverage](https://www.wcs.nrw.de/geobasis/wcs_nw_dop?SERVICE=WCS&VERSION=2.0.1&REQUEST=DescribeCoverage&COVERAGEID=nw_dop) (four red/green/blue/near-infrared image bands). The DOP is requested at matching 0.5 m resolution; registration and bounds must match exactly. A threshold of 2.5 m height + positive NIR/red digital-number contrast and minimum connected area 3 m², with robust 90th-percentile height ≥4 m, identifies potential woody canopy; known loaded LoD2 roof footprints are excluded. This is a conservative heuristic, not calibrated reflectance NDVI or a trained individual-tree classifier. Crowns may merge or fragment; small trees, snow, shadows, outdated or leaf-off images, unmapped buildings, and vegetated roofs can cause false detections. No classification is inferred from height alone. Where available, [NRW DGM1](https://www.wcs.nrw.de/geobasis/wcs_nw_dgm) supplies an approximate absolute terrain elevation at an observed representative pixel. Candidate absolute top is local terrain plus robust relative height, not a surveyed branch height.

The [NRW Landbedeckung WMS](https://www.wms.nrw.de/geobasis/wms_nw_landbedeckung?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities) additionally provides coarse area classes for up to 12 nearest/relevant candidate regions. Its 100 m² minimum vegetation mapping area means individual small trees may not appear in the class map. An explicit broadleaf area label suggests possible deciduous vegetation; an explicit needleleaf area label suggests possible evergreen vegetation (both need confirmation; larches and evergreen broadleaf trees exist). No leaf-off branch measurements, annual acquisition matching, species or actual seasonal transmission are inferred. Inputs may be from different survey dates. The scan does **not** make an existing raster transparent, change the forecast, or save a layout; a user must confirm a separate manual canopy model. Source: Geobasis NRW nDOM50, DGM1, DOP RGBI, [DL-DE Zero 2.0](https://www.govdata.de/dl-de/zero-2-0). Land-cover source: Enthält modifizierte Copernicus Sentinel-2 Daten [2023], verarbeitet durch Geobasis NRW; [dl-de/by-2-0](https://www.govdata.de/dl-de/by-2-0); https://www.wms.nrw.de/geobasis/wms_nw_landbedeckung.

Admin WebSocket `solar_forecast_3d/vegetation` with selected config `entry_id` returns up to 40 candidate regions, local east/north centroid and observed sample, bounds in local metres `[west,south,east,north]`, evidence-area/radius estimates, p90/max height and optional ground/top elevation, spectral and optional land-cover evidence, truncation status and source provenance. Requests are explicitly initiated and scoped to the confirmed site's roughly 160 × 160 m area; no address, private credentials, persistent scan data or external image scripts. Cache is in-memory per loaded entry and invalidates when its known roof inputs change.

In Module Studio, open **Schattenanalyse → Vegetation suchen**. Dashed green rectangles indicate candidate bounds, not verified crowns. Select a suggestion and explicitly transfer it into the obstacle draft. Check position, radius and absolute top elevation; enter crown lower elevation, choose the true kind (solid, deciduous or evergreen), confirm transmission assumptions and then save the layout. Group regions or truncated edges need extra review. Existing opaque DOM continues to block light; no seasonal removal of raster vegetation is applied. Evergreen canopies use the same user-confirmed transmittance throughout the year.

## Alpha 9 (local development): optional datasheet-aware electrical model

The existing geometry-only/approximate topology model is still the default. Alpha 9 adds a **separate opt-in** model in Module Studio → **String & Wechselrichter**. It supports conventional series strings and parallel strings sharing an MPPT, not manufacturer-specific DC optimizers or microinverters. Their existing Alpha 8 model remains available. All inputs are stored in the chosen HA config entry's module layout. There are no device commands or changes to Helios/EVCC. The settings are not applied until the user confirms the electrical inputs, adopts them into the draft and saves the layout. An existing layout and its forecast remain unchanged when this option is disabled.

### 1 · Datasheet and topology

For the common module type enter actual STC Vmp, Voc, Imp, Isc, Isc/Voc/Pmax temperature coefficients in **percent per °C**, electrically series-connected cells and NOCT/NMOT from the datasheet. Optional per-module overrides support different models on one inverter; Vmp × Imp must agree with the module's installed Wp (±3% or 3 W tolerance). Vmp temperature coefficient may be supplied directly; otherwise it is approximated as Pmax coefficient minus Isc coefficient (the Imp coefficient is assumed equal to Isc's). The default diode ideality (1.2) and bypass diode drop (0.5 V) are explicit adjustable engineering estimates, not measured module data. The three effective substrings follow the existing 27-point geometry; they are not a detailed half-cell wiring diagram.

The string table derives the number of modules, series STC Vmp/Voc, and voltage margins to the MPPT minimum, rated-power range and DC maximum from the existing string/MPPT assignments. Parallel strings share voltage; their currents add. These STC margins are informational; do not infer safety or actual operating voltage from them.

### 2 · Five-minute I–V calculation

Each existing 5-minute solar geometry sample yields direct, diffuse and reflected plane-of-array radiation per bypass group. The module temperature proxy is
\`T_cell = T_air + (NOCT − 20) × G / 800\`.
Currents scale with irradiance and temperature. Voltages use the stated temperature coefficients and a low-light logarithmic term \`n × N_series × (kT/q) × ln(G/1000)\`; voltage cannot go negative at zero irradiance. Each group uses a continuous piecewise-linear I–V curve through the datasheet-derived Voc, Vmp/Imp and Isc, with a small numerical bypass-diode knee. This is a transparent **empirical I–V approximation**, not a fitted single-diode parameter model or firmware reproduction. No module is calibrated from a single morning.

The solver builds each string's series voltage as a function of current; at a common tracker voltage, parallel-string currents add. It checks every piecewise-linear voltage breakpoint, the stationary point of each quadratic power segment and intersections with the current limit. Thus it can look for alternative local peaks caused by bypasses. The MPPT window and operational current limit are hard constraints within the simulation; a free MPP below minimum does **not** imply zero if a legal higher-voltage operating point still produces power. The absolute DC maximum is separately flagged; a tracker beyond it is excluded from the estimate rather than pretending voltage clipping is safe. Short-circuit rating is a diagnostic warning rather than a power-control threshold. The rated-power voltage range is a warning, not a shutdown threshold.

### 3 · Inverter

A generic profile accepts MPPT count, min/max working voltage, maximum DC voltage, rated-power voltage range, start voltage, working/short-circuit current per MPPT, max strings per MPPT, AC nominal output, DC loss, auxiliary demand, optional start/stop power and optional measured/datasheet efficiency points (DC input load as % of nominal AC rating). Per-MPPT current/short-circuit and string-count overrides support asymmetric hardware. With no efficiency curve a constant *explicit* estimated efficiency is used. DC loss and inverter auxiliary consumption are applied once, then efficiency and the smaller of installation AC cap and inverter AC nominal output. The previous undifferentiated 0.9 derate is **not** applied a second time.

Start is modeled globally: at least one usable MPPT must reach open-circuit start voltage and sufficient DC power; once running, every MPPT may work in its normal voltage window even below startup voltage. It stays running until there is insufficient usable power or darkness. Steps are processed chronologically in UTC. Initial state is cold-start because the model has no forecasted real inverter state. Exact startup and shutdown thresholds, global fault behavior, firmware tracking/scanning, temperature/wind derating, and voltage-dependent conversion efficiency are not known; unprovided power/auxiliary limits are zero (not modeled), not inferred facts.

The selectable SH8.0RT (not -20) preset uses [Sungrow's technical data](https://info-support.sungrowpower.com/product-materials/31d744b7-742d-4707-bd1d-d6ed665c733c.pdf#page=119): 250 V start, 200–950 V operating window, 330–850 V rated-power range, maximum DC 1000 V, two independent trackers, one string each, 12.5 A/16 A operating/short-circuit current per tracker (non-Australian variant), 8 kW AC. The preset's 97.9% European efficiency is only a constant placeholder for a load-dependent value. It is not a measured efficiency curve. Do not select the wrong hardware revision. Module electrical values are **blank until entered**.

### 4 · Diagnostics, compatibility and validation

The raw physical hourly forecast, native HA Energy provider and existing sensor IDs remain compatible. Detailed mode additionally returns hourly DC delivered, voltage-window loss, current-limit loss, shared-startup loss, DC/auxiliary/conversion loss, AC clipping, and running fraction. The per-MPPT rows show maximum modeled Voc/Isc, unconstrained MPP voltage, active interval operating voltage average, full-hour mean current/DC energy, estimated bypass groups and limit diagnostics. String STC data and hour-specific values remain distinct. The independent geometrical DC reference is separate from constrained electrical loss; the unshaded AC counterfactual is computed using the **same inverter** and its own startup state. Voltage/current/startup losses are subsets of the existing electrical DC loss, not additional terms to count twice. No electrical limits are applied to legacy mode. Changing only electrical data reuses existing geometry cache; its activation uses a separate learning store and identity because the forecast physics changed. Deactivating it restores the prior legacy learning store rather than overwriting it. A disabled model uses the previous Alpha 8 physical identity so existing observations are not invalidated by merely installing the release.

This model is an energy forecast, not an electrical engineering design approval. It does not generate wiring recommendations, change inverter controls, or guarantee safety. For short strings under partial shading or high temperatures, actual behavior requires the exact module datasheet, independent MPPT observations (voltage, current and reliable energy measurements), and sustained local forecast validation. Solar forecast values are evaluated against independent AC energy meters, with low-count/100 Wh resolution uncertainty explicitly considered. The model may over- or underestimate and is not a claim about a real private roof until measured validation.

### Live Shadow dashboard (Alpha 10)

Add a new Lovelace card in YAML (or choose **Solar Forecast 3D: Live Shadow**
from the card picker). It is independent of Module Studio and read-only.

```yaml
type: custom:solar-forecast-3d-live-shadow
title: Live Shadow · PV roof
# Optional: select a specific Solar Forecast 3D entry by its entry ID.
# entry_id: YOUR_ENTRY_ID
```

By default the card follows the actual solar position (updated every minute).
Move the timeline to inspect the same civil day's shadow pattern in 5-minute
steps; **Now** restores live mode. Rotate/zoom the building and select a
module to inspect its estimated direct-beam obstruction and DSM coverage.
The sun's azimuth uses true north, aligned to the projected building grid.
Full building geometry uses official NRW LoD2 roof, wall and ground polygons;
larger scenes are bounded. The surrounding mesh's roof shadows are an
illustration of the building geometry, not a second PV yield model. The
module's 27 cell-centred samples use the same stored horizon and confirmed
obstructions as the existing forecast, including seasonal canopy transmission.
Night and sun behind the module plane are shown separately; they are not
treated as 100% obstruction. This is a geometric direct-light view, not a
camera, cloud/irradiance nowcast or electrical mismatch display. Small
objects and unknown vegetation cannot be reconstructed from a 1 m DSM.
No changes are made to layouts, PV hardware, forecasts, Helios or EVCC.
The visualization uses admin-only read endpoints and locally cached geometry.
If LoD2 is unavailable, existing roof geometry or modules are shown without
invented walls. The self-contained synthetic preview is in
`demo/live-shadow.html`.

### Combined Live Shadow (Alpha 11)

Nearby arrays (site centres within 30 m, up to four entries) now share one
3D scene by default. Local coordinates are translated into the same UTM
metre grid and azimuths are aligned to its bearing; duplicate building faces
are removed. Each array retains its own module IDs, panel orientation,
horizon samples and confirmed obstacles. Independent installations further
away are not merged. Set `combined: false` on a card to default to its
individual configured `entry_id`.

The timeline includes separate direct-light strips and summaries for each
array. Cyan means transmitted direct light, orange indicates obstruction in
heatmap mode; violet means that the sun is behind the panel plane; night
and missing data are not interpreted as full shade. The overall shade
percentage is area-weighted over the sun-facing panels only, **not an
energy-loss percentage**. Use top view, heatmap/realistic toggle and DSM
marker toggle as needed. Orange diamonds are representative recorded DSM
limiting-ray points, not identified trees or exact object silhouettes.
Click a shaded module to see the estimated obstacle distance/height angle
when evidence exists. The physical generation forecast and installation
configuration are not changed.


### Vegetation in Live Shadow (Alpha 12)

The Trees toggle displays locally confirmed canopy obstacles and approximate
3D canopy envelopes from the existing NRW vegetation scan. The read-only
scan loads asynchronously and is cached by the integration; it does not block
the dashboard. Candidate crowns are translucent and dashed, derived from
height and infrared/red evidence; built-area conflicts and missing ground
heights are omitted. Contiguous regions may represent multiple trees, so no
individual tree count or measured trunk position is claimed. Confirmed
deciduous crowns use their configured leaf season for presentation. Candidate
envelopes represent summer data, including in the winter view. No new
obstructions are saved, and no simulated shading or energy result is changed.

By default the scan starts only when the Trees button is pressed. Set
`vegetation: true` on a card to opt in to automatic loading (the existing
NRW geodata service receives the site bounding box). Toggle the overlay off
at any time. DSM-height markers
remain distinct from vegetation candidates. The shapes are indicative;
only the existing forecast horizon and confirmed obstacles determine module
shading. Zoom out to inspect the surrounding terrain.


### Natural tree visualization (Alpha 13)

Soft, irregular foliage volumes replace wireframe crowns. Schematic trunks,
branches and tapered evergreen foliage are rendered in the same rotating 3D
coordinate system, with lighting appropriate to the view and sun position.
A dashed ground footprint marks unconfirmed vegetation regions; group
supports are symbolic and do not imply an observed tree count. Confirmed
deciduous trees display branches in their configured leaf-off season.
Candidate scans still represent the available summer height data. Neither
the PV layout, the DSM rays, nor the forecast or shade values are changed.

### Sun, clouds and shade (Alpha 14)

The Live Shadow card requests one-minute geometry over the local civil day.
The existing five-minute websocket format remains available. Minute frames
send changes relative to the preceding frame. Select a module to isolate its
irradiance curve and shade band, or select it again to return to the array.
The dotted arc shows solar directions. The time slider controls the scene.

- The module model samples a finite solar disc with 12 rays per observer.
  Both the minute view and the electrical model use this same transmission
  function. Electrical energy estimates retain their five-minute quadrature.
  The original DSM resolution, horizon spacing and survey date still limit
  accuracy. The mesh projects contextual shadows from loaded buildings and
  confirmed cylindrical obstacles, with seasonal canopy transmission. Tree
  candidates remain visual only. Hiding trees does not remove their shade.
- Open-Meteo cloud cover is interpolated between hourly point values. The
  separate irradiance inputs are preceding-hour means. The card projects
  all-sky DNI onto each panel and area-averages the remaining and blocked
  direct flux in W/m². The orange portion is blocked direct flux, not AC
  production loss. Cloud cover is never applied as a second derating factor.
  Diffuse horizontal irradiance softens the scene contrast. The heatmap
  stays geometric. Missing weather leaves a geometric view with gaps.
- Forecast weather cannot locate individual moving cloud shadows. The
  minute slider resolves solar motion, not sub-hourly weather observations.

### Alpha 15: local versus common production residuals

Optional production learning now compares independent nearby installation
meters at aligned UTC hours. Each counter's actual Wh resolution is
configurable (100 Wh conservative default). A repeatable directional deficit
with a normally performing peer remains separate from a broad recurring
common weather/system residual. Weather adjustments are bounded and
low-confidence, not proof of clouds; local and weather factors are never
stacked. Raw forecasts and the Home Assistant Energy provider are unchanged.
See [production learning](docs/production-learning.md#alpha-15-common-weather-residual-versus-directional-residual).

### Alpha 16: experimental parallel weather model

Opt-in production learning can also run a separate 50/50 ICON-EU + ECMWF
IFS comparison against the native best_match forecast. Both use the same
physical PV geometry and electrical simulation, and are archived before
independent meter observations. Short-lead and day-ahead matched error
metrics never substitute missing data; the existing forecast provider
remains unchanged. [Setup and evaluation details](docs/weather-comparison.md).


### Alpha 17: Module Studio shadow map (experimental)
Adds the separate *Schattenkarte* tab with a date and minute slider, orthophoto,
3D height-field view, per-panel direct-light transmission, and weather context.
For configured module layouts the local model combines official NRW LoD2 roof
planes, terrain (DGM1), relative surface heights (nDOM50), and RGBI vegetation
evidence in an 80 m square. Unknown raised objects remain opaque; automatic
canopy transmission is a seasonal assumption, not measured leaf cover.
Where the local dataset cannot be built, the original DOM1 model remains
available and the new map reports unavailable. Model-specific forecast and
learning archives are separate; historical Alpha 16 archives remain on disk.
No device control, EVCC or Helios changes. See [technical notes](docs/Hinweise.txt).


### Alpha 20: smoother shadow rendering
The orthophoto stays mounted throughout playback. A persistent Canvas overlay
composites the complete frame offscreen, without recreating encoded image
elements. Slider input is coalesced to animation frames; during movement the
display uses interpolated 27-point samples and a reduced terrain raster,
then resolves the full 30 × 60 panel mask when idle. Geometric shade remains
visible even with full cloud cover; irradiance still uses the weather data.
This is visual only: the physical forecast and learning history are unchanged.
