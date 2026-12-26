"""Retrieve a bounded NRW digital surface model and derive a true-north horizon."""
from __future__ import annotations

from dataclasses import dataclass
import math
import io
from functools import lru_cache
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
from affine import Affine
from pyproj import Transformer
from tifffile import TiffFile

from .const import COVERAGE_ID, CRS, PROVIDER, WCS_URL

MAX_DOWNLOAD = 32 * 1024 * 1024
NRW_BOUNDS = (278000, 5560000, 536000, 5828000)


class GeoDataError(RuntimeError):
    """Missing or unusable surface data."""


@dataclass(frozen=True)
class Site:
    latitude: float
    longitude: float
    radius_m: int = 300
    panel_elevation_m: float | None = None  # absolute elevation, same vertical datum as DSM
    exclusion_m: float = 2.0

    def __post_init__(self):
        if not (-90 <= self.latitude <= 90 and -180 <= self.longitude <= 180):
            raise ValueError("Invalid WGS84 coordinates")
        if not 50 <= self.radius_m <= 1000:
            raise ValueError("Radius must be 50–1000 m")
        if not 0 <= self.exclusion_m < self.radius_m:
            raise ValueError("Invalid exclusion radius")
        if self.panel_elevation_m is not None and not math.isfinite(self.panel_elevation_m):
            raise ValueError("Invalid panel elevation")


@dataclass(frozen=True)
class Horizon:
    azimuth_degrees: tuple[float, ...]
    elevation_degrees: tuple[float, ...]
    observer_elevation_m: float
    radius_m: int
    valid_fraction: float
    source: str = PROVIDER

    def __post_init__(self):
        az = self.azimuth_degrees
        el = self.elevation_degrees
        if not az or len(az) != len(el) or az[0] != 0:
            raise ValueError("Invalid azimuth grid")
        if any(not math.isfinite(v) for v in (*az, *el)):
            raise ValueError("Non-finite horizon")
        if any(a >= b for a, b in zip(az, az[1:])) or az[-1] >= 360:
            raise ValueError("Azimuths must be strictly increasing in [0, 360)")
        if any(not 0 <= v <= 90 for v in el):
            raise ValueError("Invalid elevation angles")
        if not math.isfinite(self.observer_elevation_m) or not 0 <= self.valid_fraction <= 1:
            raise ValueError("Invalid horizon metadata")

    def angle_at(self, azimuth):
        """Interpolate cyclically across true north (0/360 degrees)."""
        return np.interp(np.asarray(azimuth, dtype=float) % 360,
                         self.azimuth_degrees, self.elevation_degrees, period=360)


@lru_cache(maxsize=1)
def _projection():
    return Transformer.from_crs("EPSG:4326", CRS, always_xy=True)


def projected_site(site: Site) -> tuple[float, float, float]:
    """UTM 32N coordinates and grid bearing of true north, in degrees."""
    x, y = _projection().transform([site.longitude, site.longitude],
                                  [site.latitude, site.latitude + 0.0001])
    north_bearing = math.degrees(math.atan2(x[1] - x[0], y[1] - y[0]))
    return x[0], y[0], north_bearing


def coverage_url(site: Site) -> str:
    x, y, _ = projected_site(site)
    # Pad the requested raster for the nearest-cell sampling at its boundary.
    r = site.radius_m + 2
    west, south, east, north = (
        math.floor(x-r), math.floor(y-r), math.ceil(x+r), math.ceil(y+r)
    )
    minx, miny, maxx, maxy = NRW_BOUNDS
    if west < minx or south < miny or east > maxx or north > maxy:
        raise GeoDataError("Location outside the NRW WCS bounding extent")
    query = [
        ("SERVICE", "WCS"), ("VERSION", "2.0.1"), ("REQUEST", "GetCoverage"),
        ("COVERAGEID", COVERAGE_ID), ("FORMAT", "image/tiff"),
        ("SUBSET", f"x({west},{east})"), ("SUBSET", f"y({south},{north})"),
    ]
    return WCS_URL + "?" + urlencode(query)


def download_surface(site: Site) -> bytes:
    """Download only the relevant area. No address or complete city download."""
    request = Request(coverage_url(site), headers={"User-Agent": "SolarForecast3D/0.1"})
    try:
        with urlopen(request, timeout=60) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except OSError as exc:
        raise GeoDataError("Unable to retrieve NRW DOM1") from exc
    if len(data) > MAX_DOWNLOAD:
        raise GeoDataError("DSM response too large")
    if data[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        raise GeoDataError("WCS did not return a GeoTIFF")
    return data


def horizon_from_grid(grid, affine, x: float, y: float, site: Site,
                      true_north_bearing: float = 0.0, azimuth_step: int = 2) -> Horizon:
    """Ray-sample a surface grid. Rays stop at radius; negative horizons clamp to zero.

    Use a single observer at the representative PV-array centre. A true-north
    azimuth is clockwise from geographic north, not projected grid north.
    """
    if azimuth_step <= 0 or 360 % azimuth_step:
        raise ValueError("Azimuth step must divide 360")
    g = np.asarray(np.ma.asarray(grid, dtype=float).filled(np.nan))
    if g.ndim != 2 or not g.size:
        raise GeoDataError("Invalid surface grid")
    g = np.where(np.isfinite(g) & (g > -1000) & (g < 10000), g, np.nan)
    inv = ~affine
    if affine.b != 0 or affine.d != 0:
        raise GeoDataError("Rotated rasters are not supported")
    c0, r0 = inv @ (x, y)
    r0, c0 = math.floor(r0), math.floor(c0)
    if not (0 <= r0 < g.shape[0] and 0 <= c0 < g.shape[1]):
        raise GeoDataError("PV point not covered")
    if not np.isfinite(g[r0, c0]):
        raise GeoDataError("No valid DOM height at PV point")
    z = site.panel_elevation_m if site.panel_elevation_m is not None else float(g[r0, c0]) + 0.3
    step = min(abs(affine.a), abs(affine.e)) / 2
    if step <= 0:
        raise GeoDataError("Invalid pixel size")
    dist = np.arange(max(step, site.exclusion_m + step), site.radius_m + 1e-8, step)
    if not dist.size:
        raise GeoDataError("No ray samples")
    az = np.arange(0, 360, azimuth_step, dtype=float)
    a = np.radians(az + true_north_bearing)[:, None]
    xx = x + np.sin(a) * dist
    yy = y + np.cos(a) * dist
    cols, rows = inv @ (xx, yy)
    rows, cols = np.floor(rows).astype(int), np.floor(cols).astype(int)
    valid = (rows >= 0) & (rows < g.shape[0]) & (cols >= 0) & (cols < g.shape[1])
    samples = np.where(valid, g[np.clip(rows, 0, g.shape[0]-1),
                                np.clip(cols, 0, g.shape[1]-1)], np.nan)
    finite = np.isfinite(samples)
    fraction = float(finite.mean())
    if not np.all(finite.any(axis=1)) or fraction < 0.95:
        raise GeoDataError("Insufficient DSM coverage; forecast not silently unshaded")
    elev = np.degrees(np.arctan2(samples - z, dist[None, :]))
    heights = np.clip(np.nanmax(elev, axis=1), 0, 90)
    return Horizon(tuple(az.tolist()), tuple(heights.tolist()), z, site.radius_m, fraction)


def read_surface_grid(data: bytes):
    """Read the NRW single-band north-up GeoTIFF without GDAL.

    Validate dimensions and georeferencing before decoding. NRW WCS returns
    uncompressed float32 PixelIsArea rasters with EPSG:25832 and 1 m pixels.
    Deflate is supported too; other encodings are rejected, not guessed.
    """
    if len(data) > MAX_DOWNLOAD:
        raise GeoDataError("DSM response too large")
    try:
        with TiffFile(io.BytesIO(data)) as tf:
            if len(tf.pages) != 1:
                raise GeoDataError("Expected one DSM image")
            page = tf.pages[0]
            if len(page.shape) != 2 or not 0 < page.imagewidth * page.imagelength <= 5_000_000:
                raise GeoDataError("DSM raster too large or not single band")
            if page.dtype.kind not in "fiu" or page.dtype.itemsize > 8:
                raise GeoDataError("Unsupported DSM sample format")
            geotags = page.geotiff_tags or {}
            if (geotags.get("ProjectedCSTypeGeoKey") != 25832
                    or geotags.get("GTRasterTypeGeoKey") != 1):
                raise GeoDataError("Unexpected DSM CRS or pixel registration")
            if 34264 in page.tags:
                raise GeoDataError("Rotated or transformed DSM grid unsupported")
            scale = geotags.get("ModelPixelScale")
            tiepoint = geotags.get("ModelTiepoint")
            if scale is None or tiepoint is None or len(scale) != 3 or len(tiepoint) != 6:
                raise GeoDataError("Missing or unsupported DSM georeferencing")
            sx, sy, _ = scale
            i, j, _, mx, my, _ = tiepoint
            if not all(math.isfinite(v) for v in (*scale, *tiepoint)) or not (.9 <= sx <= 1.1 and .9 <= sy <= 1.1):
                raise GeoDataError("Unexpected DOM1 resolution")
            if int(page.compression) not in (1, 8, 32946) or int(page.predictor) != 1:
                raise GeoDataError("Unsupported DSM compression or predictor")
            transform = Affine(sx, 0, mx-i*sx, 0, -sy, my+j*sy)
            grid = page.asarray()
            if grid.shape != page.shape:
                raise GeoDataError("Invalid DSM image dimensions")
            grid = np.ma.masked_invalid(grid)
            if 42113 in page.tags:
                value = float(page.tags[42113].value)
                if math.isfinite(value):
                    grid = np.ma.masked_equal(grid, value)
            return grid, transform
    except GeoDataError:
        raise
    except Exception as exc:
        raise GeoDataError("Unable to decode NRW GeoTIFF") from exc


def build_horizon(site: Site, *, data: bytes | None = None) -> Horizon:
    """Compute a cached-size horizon from the real NRW GeoTIFF."""
    x, y, bearing = projected_site(site)
    grid, transform = read_surface_grid(download_surface(site) if data is None else data)
    return horizon_from_grid(grid, transform, x, y, site, bearing)
