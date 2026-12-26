# Optional production learning (experimental)

In Home Assistant, open **Settings → Devices & services → Solar Forecast 3D →
Configure** for the relevant system. Enable local learning and select the AC
production **cumulative energy** sensor for that inverter only. It must have
device class `energy`, state class `total` or `total_increasing`, and Wh or
kWh units. Do not select a grid meter, battery charge/discharge, demand,
forecast, or site-total meter shared with another independently modeled
inverter. The same source cannot be selected in two integration entries.
A separate AC energy counter is preferred over integrating power; direct
power-sensor ingestion is not supported in this candidate. An existing HA
energy integration sensor can be used if it meets the above requirements.

Optionally select an **unshaded horizontal global irradiance** sensor
(W/m²) and a binary sensor that is **on** during inverter curtailment,
outages or planned suppression. This optional binary sensor and the energy
and irradiance inputs must report fresh data regularly, even if unchanged.
The integration does not control any device or modify the input entities.

## Forward-only sampling

* For each UTC hour, freeze the **first** successfully computed raw
  geometry-aware forecast issued 5–90 minutes before the hour starts.
  Preserve its issuance timestamp, modeled/unshaded AC Wh, solar azimuth
  and elevation at the hour midpoint, Open-Meteo preceding-hour means of
  GHI/DNI/DHI and direct share, modeled direct/diffuse/electrical DC losses, ambient temperature and modeled AC clipping flag. Never
  overwrite the frozen row with a forecast calculated during/after that
  interval. Reconstructed past modeled values are not archived predictions.
* Sample the selected counters once per minute. Match readings to their
  actual HA report timestamps; interpolate only between bracketing valid
  reports for the hour's start and end. The meter must report at least
  every 10 minutes; gaps in sampling over 3 minutes, missing/stale readings,
  negative differences/reset, configured active/unavailable exclusion
  sensor and physically implausible energy invalidate the interval.
  Wait 11 minutes after the hour for its closing report. A reset is not
  transformed into purported production. Sensor quantization, update
  frequency and intermittent reports limit the observed resolution.
* Local irradiance (if configured) uses the same bounded interpolation
  over true reporting times. Missing or strongly dissimilar actual
  irradiance prevents that hour from teaching the model. Forecast weather
  alone does **not** prove that the local sky was clear.
* Data stays in one private HA storage file per config entry: up to
  400 days of observations (9,600 hourly rows), about 4 hours of raw meter
  samples, and a short future queue. Snapshot persistence is batched;
  graceful reload flushes, abrupt loss simply yields missing intervals.
  The identity includes algorithm/physical version and entry data/options
  (location, layout, obstacles, sensors, etc.); changes start fresh so
  incompatible models are never blended. Disabling learning stops
  measurement. Re-enabling unchanged settings may resume the same archive.
  No historical recorder import or external reanalysis is performed.
  Expect a cold start of days/weeks; seasonal evaluation can take many
  months. Historic reconstruction would be a separate mode and must not
  be called a forecast accuracy test.

## Residual model

Compare measured AC Wh to the frozen **already geometry-shaded/electrically
modeled** AC Wh (not the unshaded reference), by sun position rather than
clock time. Only daylight with predominant direct radiation, enough
expected energy, non-clipped forecast and comparable GHI/direct share
can teach an additional directional deficit. Zero/near-zero outages,
gross outliers, modeled clipping and configured curtailment are excluded.
Unannounced inverter throttling, metering mismatch, forecast errors, clouds
and other unmeasured system behavior are still possible confounders.

The algorithm uses medians of one ratio per independent UTC solar day,
near the query solar angle (±12° azimuth, ±6° elevation), alongside
nearby control angles (up to ±40° azimuth, ±13° elevation). It requires
repeated losses on at least 80% of qualifying days, tight interquartile
spread, and sufficiently healthy/contrasting controls; global or variable
underproduction remains diagnostic only. Local measured GHI must agree
within ±20% of forecast GHI where configured. Without GHI, at least
six days in each cohort are required, confidence remains low and downward
correction is bounded to 30%; with measured GHI, at least four days
per cohort, confidence is moderate at most and correction bounded to 45%.
Corrections shrink toward the raw model depending on sample count. A
repeatable deficit can **suggest** unmodeled direction-dependent shading,
not establish its existence, location, shape, species, or electrical cause.

Learning cohorts are partitioned by a rough NRW calendar-season proxy:
May–September likely leaf-on, November–March likely leaf-off,
April/October transition (not phenological observations). A cross-season
hypothesis is reported only after enough comparable observations with
actual local GHI in both seasonal and neighboring control-angle cohorts,
and coherent normalized residuals. It never labels a particular obstacle
as a tree or automatically clears an opaque DSM building. No extrapolation
of a learned winter correction into summer.

## Visibility and outputs

When enabled, separate **Learned forecast today**, **Learned forecast
tomorrow** and **Production learning status** entities appear on the device.
Only future intervals can be corrected; commenced/past intervals retain
the raw physical forecast values (not observed production). The separate
learned values equal raw when evidence is insufficient; the status tells
whether the estimator is still observing, has candidate directional
deficits, or is unavailable. The original sensor values, raw
per-module/string shade estimates, and native HA Energy forecast provider
are unchanged. No automated EV, inverter or battery behavior is enabled.

An admin-only read-only WebSocket command `solar_forecast_3d/learning`
accepts `entry_id`; it returns status, the future forecast diagnostics
(including raw/corrected Wh, correction factor, confidence, counts,
modeled loss, angle and seasonal hypothesis), plus at most the last 72
completed hourly records (actual Wh or null, frozen issuance time, weather
and measurement quality). This is available for future Module Studio
visualization; no learned data is written to the public repository.
