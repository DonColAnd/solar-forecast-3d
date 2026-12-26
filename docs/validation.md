# Alpha 1 validation

2026-12-26 — development environment, Python 3.12.

- WCS GetCapabilities confirmed coverage ID `nw_dom`, WCS 2.0.1.
- DescribeCoverage confirmed native EPSG:25832, x/y axes and 1 m pixels.
- Live GetCoverage for generic reference coordinates 51.20, 6.69 produced a valid Float32 GeoTIFF, EPSG:25832, 1 m pixels.
- Standalone CLI ran using radius 150 m, 1 kWp, tilt 30°, azimuth 180°. Returned 180 azimuth bins (2°) with 100% valid samples and a maximum horizon angle of 49.2°. Open-Meteo returned 72 hourly forecast intervals; model produced both shaded and unshaded estimates. This is a pipeline smoke test, not an accuracy assessment or a real system configuration.
- Unit coverage: synthetic obstacles to east/north, grid/grid-north orientation, flat terrain, missing-data rejection, wrap-around, WCS request bounds, nighttime, inverter clipping, nonzero diffuse power with obstructed direct beam, timestamp convention.
- HA config flow, storage, sensors and native Energy integration are implemented but NOT yet validated on running HA. The forecast must not be used for automatic battery/EV decisions until that is done and accuracy has been reviewed.

## Alpha 2 validation (26 December 2026)

- Official GeoJSON lookup (public Neuss city hall, Markt 2, not a private address) returned one exact municipal/street/number match. WCS 150 m radius returned 180 horizon bins with 100% valid samples. Open-Meteo returned 72 hourly intervals; all computed Wh values were finite. The address marker is not a confirmed PV location; this is a pipeline smoke test, not a real installation forecast.
- Automated core tests cover URL encoding, exact returned address and CRS84 coordinate order, suffix/multiple matches, wrong address rejection, bounded responses and service failure.
- Isolated HA Core 2026.10.4 tests exercise the real flow manager, explicit consent, corrective pin, multiple candidates, manual fallback, entity creation, energy forecast data and reconfigure/unload with synthetic network responses.
- Live map UI and measured production comparison remain open. No running production HA instance was changed.

## Alpha 3 validation (26 December 2026)

- Public Neuss town-hall reference: official LoD2 tile fallback identified 71 nearby roof planes within 35 m, including flat and sloped surfaces with derived orientations. This is not a private PV layout.
- Live WCS/Open-Meteo run for two hypothetical 435 W modules at that reference, separate MPPT inputs and an 800 W AC cap: 72 finite hourly intervals; module AC energy sums match aggregate forecast. This demonstrates data flow, not forecast accuracy.
- 28 core tests passed, including roof parsing, geometry and shared-current/voltage topology, separate MPPTs, optimizers and loss accounting.
- Four isolated HA Core 2026.10.4 tests passed, including admin-only layout access, rejection of unconfirmed writes, save/reload/forecast/clear and Energy provider.
- Two local headless Chrome smoke tests passed at 400 and 1200 px, including module grid placement, MPPT/string selection, optimizer editing, explicit save, time slider and grouped loss display. The browser demo uses synthetic fixtures.
- Production HA frontend, actual roof/module configuration and calibration against measured production remain untested. No production settings were changed.

## Alpha 4 HAOS compatibility (26 December 2026)

- Live Marketplace Alpha 3 installation succeeded, but config flow failed because HAOS Python 3.14 could not build Rasterio/GDAL. Alpha 4 replaces Rasterio with tifffile, pyproj and affine.
- PyPI publishes universal tifffile/affine/PVLib wheels and CPython 3.14 musllinux x86_64/aarch64 wheels for pyproj, NumPy, pandas, SciPy and h5py (latest verified versions). Actual HA package resolution remains to be verified on device.
- 29 core tests and four isolated HA Core tests passed. Strict CRS/pixel registration, invalid TIFF, no-data masking, uncompressed/deflate and projection reference are covered.
- Live NRW GeoTIFF at the public Neuss test point decoded without GDAL; 100% valid horizon samples, 72 finite hourly forecast intervals and module/aggregate energy conservation.
