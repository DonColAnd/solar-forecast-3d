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
