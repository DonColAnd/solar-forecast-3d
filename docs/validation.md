# Alpha 1 validation

2026-12-26 — development environment, Python 3.12.

- WCS GetCapabilities confirmed coverage ID `nw_dom`, WCS 2.0.1.
- DescribeCoverage confirmed native EPSG:25832, x/y axes and 1 m pixels.
- Live GetCoverage for generic reference coordinates 51.20, 6.69 produced a valid Float32 GeoTIFF, EPSG:25832, 1 m pixels.
- Standalone CLI ran using radius 150 m, 1 kWp, tilt 30°, azimuth 180°. Returned 180 azimuth bins (2°) with 100% valid samples and a maximum horizon angle of 49.2°. Open-Meteo returned 72 hourly forecast intervals; model produced both shaded and unshaded estimates. This is a pipeline smoke test, not an accuracy assessment or a real system configuration.
- Unit coverage: synthetic obstacles to east/north, grid/grid-north orientation, flat terrain, missing-data rejection, wrap-around, WCS request bounds, nighttime, inverter clipping, nonzero diffuse power with obstructed direct beam, timestamp convention.
- HA config flow, storage, sensors and native Energy integration are implemented but NOT yet validated on running HA. The forecast must not be used for automatic battery/EV decisions until that is done and accuracy has been reviewed.
