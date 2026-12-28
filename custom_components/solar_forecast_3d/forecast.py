"""Physical, hourly AC forecast using PVLib solar position and DNI shading.

Open-Meteo's irradiance values are preceding-hour means. Solar geometry
is integrated over twelve 5-minute midpoints per preceding UTC hour.
Isotropic sky diffuse is weighted by the visible tilted-plane solid angle.
Ground-reflected irradiance stays unmasked (no terrain-reflection model).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import pvlib

from .const import WEATHER_URL
from .geo import Horizon, Site
from .shading import sky_view_factor,split_geometric_loss


@dataclass(frozen=True)
class Array:
    wp: float
    tilt: float
    azimuth: float  # 0=N, 90=E, 180=S, 270=W
    ac_limit_w: float | None = None
    derate: float = 0.9
    temp_coefficient: float = -0.004

    def __post_init__(self):
        if not (math.isfinite(self.wp) and self.wp > 0 and 0 <= self.tilt <= 90
                and 0 <= self.azimuth < 360 and 0 < self.derate <= 1):
            raise ValueError("Invalid PV array parameters")
        if self.ac_limit_w is not None and not (math.isfinite(self.ac_limit_w) and self.ac_limit_w > 0):
            raise ValueError("Invalid AC power limit")


WEATHER_FIELDS = ("direct_normal_irradiance", "diffuse_radiation",
                  "shortwave_radiation", "temperature_2m")


def download_weather(site: Site, days: int = 3) -> pd.DataFrame:
    """Fetch point weather with UTC timestamps, avoiding DST ambiguities."""
    if not 1 <= days <= 7:
        raise ValueError("Forecast days must be 1–7")
    url = WEATHER_URL + "?" + urlencode({
        "latitude": site.latitude, "longitude": site.longitude,
        "hourly": ",".join((*WEATHER_FIELDS, "cloud_cover")), "timezone": "GMT", "forecast_days": days,
    })
    request = Request(url, headers={"User-Agent": "SolarForecast3D/0.1"})
    with urlopen(request, timeout=30) as f:
        raw = f.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Weather response too large")
    body = json.loads(raw)["hourly"]
    frame = pd.DataFrame({k: body[k] for k in WEATHER_FIELDS},
                        index=pd.to_datetime(body["time"], utc=True))
    cloud = body.get("cloud_cover")
    if isinstance(cloud, list) and len(cloud) == len(frame):
        frame["cloud_cover"] = pd.to_numeric(cloud, errors="coerce")
    return frame


def compute_forecast(site: Site, array: Array, horizon: Horizon,
                     weather: pd.DataFrame) -> pd.DataFrame:
    """Return hourly interval starts, Wh/power with and without local shade."""
    if weather.empty or not weather.index.is_unique or not weather.index.is_monotonic_increasing:
        raise ValueError("Weather index must be nonempty, ordered and unique")
    if weather.index.tz is None:
        raise ValueError("Weather timestamps must be timezone aware")
    inputs = weather.loc[:, list(WEATHER_FIELDS)].to_numpy(dtype=float)
    if not np.isfinite(inputs).all():
        raise ValueError("Weather contains missing or invalid values")
    ends = weather.index.tz_convert("UTC")
    ns = ends.to_numpy(dtype="datetime64[ns]").astype("int64")[:, None]
    offsets = pd.to_timedelta(np.arange(2.5, 60, 5), unit="min").to_numpy(dtype="timedelta64[ns]").astype("int64")
    times = pd.to_datetime((ns - offsets[None, :]).ravel(), utc=True)
    # Positions may be in reverse order within each hour; output preserves order.
    pos = pvlib.solarposition.get_solarposition(times, site.latitude, site.longitude)
    elevation = pos["apparent_elevation"].to_numpy()
    azimuth = pos["azimuth"].to_numpy()
    sun_up = elevation > 0
    open_sun = sun_up & (elevation > horizon.angle_at(azimuth))
    cos_aoi = np.maximum(0, pvlib.irradiance.aoi_projection(
        array.tilt, array.azimuth, pos["apparent_zenith"].to_numpy(), azimuth))
    dni, dhi, ghi = (np.maximum(0, np.repeat(inputs[:, i], 12)) for i in range(3))
    air_temp = np.repeat(inputs[:, 3], 12)
    tilt = math.radians(array.tilt)
    svf = sky_view_factor(horizon,array.tilt,array.azimuth)
    beam = np.where(sun_up,dni*cos_aoi,0.)
    sky = np.where(sun_up,dhi*(1+math.cos(tilt))/2,0.)
    ground = np.where(sun_up,ghi*.2*(1-math.cos(tilt))/2,0.)
    poa_full=beam+sky+ground
    poa_shade=beam*open_sun+sky*svf+ground

    def dc(poa):
        cell_temp = air_temp + (45 - 20) / 800 * poa
        return array.wp * poa / 1000 * np.maximum(0, 1 + array.temp_coefficient * (cell_temp - 25))

    def ac(power):
        power=power*array.derate
        if array.ac_limit_w is not None:power=np.minimum(power,array.ac_limit_w)
        return power.reshape(-1,12).mean(axis=1)

    full_dc,shade_dc=dc(poa_full),dc(poa_shade)
    direct,diffuse=split_geometric_loss(full_dc-shade_dc,beam*(1-open_sun),sky*(1-svf))
    baseline,shaded=ac(full_dc),ac(shade_dc)
    return pd.DataFrame({
        "wh": shaded, "unshaded_wh": baseline,
        "shading_loss_wh": np.maximum(0, baseline - shaded),
        "sunlit_fraction": open_sun.reshape(-1, 12).mean(axis=1),
        "ac_clipping_wh": np.maximum(0,(shade_dc*array.derate).reshape(-1,12).mean(axis=1)-shaded),
        "sky_view_pct": 100*svf,
        "direct_dc_loss_wh": direct.reshape(-1,12).mean(axis=1),
        "diffuse_dc_loss_wh": diffuse.reshape(-1,12).mean(axis=1),
        "geometric_dc_loss_wh": (direct+diffuse).reshape(-1,12).mean(axis=1),
    }, index=ends - pd.Timedelta(hours=1))


def dashboard_weather(frame):
    """UTC hour ends for radiation, point timestamps for cloud cover."""
    def value(x, limit):
        return round(float(x), 2) if pd.notna(x) and 0 <= x <= limit else None

    return [{"time": t.isoformat(), "cloud": value(row.get("cloud_cover"), 100),
             "dni": value(row["direct_normal_irradiance"], 1600),
             "dhi": value(row["diffuse_radiation"], 1600)}
            for t, row in frame.iterrows()]
