# Optional parallel weather forecast experiment (Alpha 16)

The current Open-Meteo **best_match** forecast remains the default. The
new experiment does not replace it or train the residual learner on the
candidate model. It does not create an additional Home Assistant Energy
forecast provider or control an inverter, battery, charger or load.

## Configuration and data access

In Home Assistant, open **Settings → Devices & services → Solar Forecast 3D →
Configure**. Enable production learning and select the existing, independent
cumulative AC production-energy meter for this particular inverter. Set its
actual counter resolution in Wh. Enable **Parallel weather forecast
experiment** only if you agree to the additional Open-Meteo requests using
the installation's configured latitude and longitude.

The experiment retrieves the explicitly selected
[DWD ICON Europe](https://open-meteo.com/en/docs/dwd-api) and
[ECMWF IFS](https://open-meteo.com/en/docs/ecmwf-api) models using the
[generic forecast API](https://open-meteo.com/en/docs):
`models=dwd_icon_eu,ecmwf_ifs`. One additional successful HTTP request
per hour and exact coordinate pair is shared in process by enabled entries;
failed requests are retried only on the usual refresh schedule. No new
external request occurs when disabled. It caches the response in memory
for the current UTC hour. It sends coordinates, not meter measurements,
module layout, street address or private HA history.

The radiation parameters are **preceding-hour means** on the same UTC
intervals. Equal weighting is applied separately to DNI, DHI, GHI and
2m temperature; it does not convert an hourly mean using a point-in-time
zenith angle or mix an instantaneous radiation reading with an hour mean.
The two inputs must have explicit model suffixes and expected units, unique
UTC timestamps, finite values and physically plausible bounds (including
DHI ≤ GHI and horizontal direct radiation ≤ DNI, with a 1 W/m² numerical
tolerance). Missing/malformed model-hour pairs are discarded, not replaced
with zeros or another model. A gap in detailed electrical-mode simulation
makes that comparison unavailable because inverter hysteresis cannot cross
unknown preceding weather safely. Full-day candidate sensors are unavailable
when any hour is absent. The native geometry, horizon, shade, electrical
layout, AC cap and derating remain unchanged.

## Evaluation, not a forecast-provider switch

Two separate forecasts are frozen together before each observed interval:

* **Short lead**: first successful matched forecast with 5–90 minutes lead.
* **Day ahead**: first successful pair after 18:00 local calendar time on
  the preceding day; 5-minute minimum lead. Local dates handle 23/25-hour
  DST days, while UTC interval starts prevent duplicate hour matches.

The exact issuance and candidate download times are kept. A later refresh
does not overwrite either forecast. Both physical models use their own
weather but the identical installation configuration. The paired archive
is stored locally per entry for 90 days (at most about 4,400 hourly
pairs). A geometry or sensor-source change invalidates incompatible
comparisons; disabling the experiment never changes prior physical
learning identity. Candidate failures leave the original forecast intact.

Metrics use the existing independent cumulative-energy observations only
for valid matched hours, excluding outages, resets and missing samples.
No historic forecast is reconstructed and no earlier actual is compared
against a newly computed forecast. The status includes elapsed archived
hours, matched meter hours, nonzero matched hours, MAE, signed bias, and
energy-weighted absolute percentage error (WAPE). Nighttime all-zero
intervals are excluded from hourly error metrics; daily totals require
all expected calendar-day UTC intervals, otherwise no full-day error is
reported. A missing day is not an error of zero. Meter quantization and
sensor coverage limit precision, especially in winter; apparent
differences comparable to a meter increment are not convincing evidence
of superior forecasts. No winner is selected automatically.

In the entity list you can find **Experimental weather forecast today**
and **Experimental weather forecast tomorrow**, separate optional sensors
with comparison status attributes. Their state is a full-day model
forecast, not actual production; detailed per-hour raw/model pairs and
matched metrics including the last 30 complete daily comparisons are
available through the admin-only
`solar_forecast_3d/weather_comparison` WebSocket endpoint with the entry ID.
The existing learned forecast remains separate and can only learn from
its original raw baseline archive.

## Why this test?

A small exploratory benchmark of the **public Neuss city point**
(51.20°N, 6.69°E; not any installation) compared Open-Meteo's previous-day
forecast GHI against estimated satellite GHI during 1–28 December 2026:
252 hourly intervals ending 08–16 UTC. Mean absolute errors (W/m²):
DWD ICON-D2 24.5; DWD ICON-EU 22.5; ECMWF IFS 22.5; equal ICON-EU/IFS
blend 20.4. The equal blend's first/second half errors were 19.9/20.9,
versus 24.3/24.7 for D2. The independent
[satellite radiation reference](https://open-meteo.com/en/docs/satellite-radiation-api)
is a spatially estimated reference, not measured on-site irradiation or
actual AC production. This small, winter-only, public-point retrospective
experiment motivates a live paired test. It does not prove a superiority
over the current best_match provider, at your home, or in other seasons.

## Add the experiment to an existing dashboard

The optional entities have stable, distinct unique IDs:

- `<config_entry_id>_weather_comparison_today`
- `<config_entry_id>_weather_comparison_tomorrow`

For a device called “Roof”, generated entity IDs will typically be
`sensor.roof_experimental_weather_forecast_today` and
`sensor.roof_experimental_weather_forecast_tomorrow`. The real entity ID
depends on HA's registry (including existing names); check **Settings →
Devices & services → Entities** before copying. The ordinary forecast
entities keep their original unique IDs `<config_entry_id>_today` and
`<config_entry_id>_tomorrow`. Example manual dashboard block (replace
both IDs with your actual device entities):

```yaml
type: entities
title: Experimental forecast comparison
entities:
  - entity: sensor.roof_forecast_today
    name: Best Match (today)
  - entity: sensor.roof_experimental_weather_forecast_today
    name: 50/50 ICON-EU + IFS (today)
```

The candidate sensor's state is kWh for the complete available model day.
Useful attributes are `comparison_only`, `models`, `baseline`,
`meter_quantum_wh`, `issued`, `candidate_retrieved`,
`available_forecast_hours`, `archived_pairs`, `error` and
`matched.short_lead` / `matched.day_ahead`. Each matched summary
contains `archived_elapsed_hours`, `meter_matched_hours`,
`matched_nonzero_hours`, `complete_calendar_days`, plus `hourly` with
`actual_wh`, `baseline_wh`, `candidate_wh`,
`baseline_mae_wh`, `candidate_mae_wh`, `baseline_bias_wh`,
`candidate_bias_wh`, `baseline_wape_pct`, `candidate_wape_pct`.
The hourly object is null without valid matched evidence. Daily MAE fields
are present only with a complete day.

For a custom hourly comparison graph, use the authorized admin WebSocket
endpoint (do not create a second Energy provider). The `forecast`
array contains UTC interval-start `time`, `candidate_wh`, and
`baseline_wh` for current matched model hours. The `metrics.day_ahead.daily`
array contains `date`, `hours`, actual/baseline/candidate Wh totals,
and each model's absolute daily error on completed fully matched days.
Forecast curves represent current model output; accuracy curves must use
the frozen comparison archive, not current-day values recalculated later.
Both baseline and candidate are paired in one coordinator update and
timestamped only when both computations have finished. The candidate may
reuse a downloaded response from the current UTC hour (its retrieval
timestamp is exposed separately); this is deliberate and bounded.
