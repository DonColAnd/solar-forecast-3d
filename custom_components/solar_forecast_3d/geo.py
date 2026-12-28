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
    limiting_distance_m: tuple[float,...] | None = None

    canopy_degrees: tuple[float,...] | None = None

    def __post_init__(self):
        if self.canopy_degrees is not None and (len(self.canopy_degrees)!=len(self.azimuth_degrees) or
                not all(0<=v<=90 for v in self.canopy_degrees)):
            raise ValueError("Invalid canopy profile")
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
        d=self.limiting_distance_m
        if d is not None and (len(d)!=len(az) or any(not math.isfinite(v) or not 0<=v<=self.radius_m for v in d)):
            raise ValueError("Invalid limiting ray distances")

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


def prepare_surface(grid):
    """Normalize nodata once; reused by every module sample point."""
    g = np.asarray(np.ma.asarray(grid, dtype=float).filled(np.nan))
    if g.ndim != 2 or not g.size:
        raise GeoDataError("Invalid surface grid")
    return np.where(np.isfinite(g) & (g > -1000) & (g < 10000), g, np.nan)


def _axis_crossings(origin, velocity, start, stop):
    """Return vectorized distances where a ray crosses a raster gridline.

    Raster coordinates are in pixels; distances remain in physical metres.
    Exact intervals avoid missing a pixel crossed only near its corner.
    """
    moving = np.abs(velocity) > 1e-12
    safe = np.where(moving, np.abs(velocity), 1.)
    at_start = origin + start * velocity
    first = np.where(velocity >= 0, np.ceil(at_start)-at_start,
                     at_start-np.floor(at_start)) / safe
    steps = np.arange(int(np.ceil((stop-start)*np.max(np.abs(velocity))))+2)
    distances = start + first[:, None] + steps[None, :] / safe[:, None]
    return np.where(moving[:, None], np.minimum(stop, distances), stop)


def horizon_from_grid(grid, affine, x: float, y: float, site: Site,
                      true_north_bearing: float = 0.0, azimuth_step: int = 2,
                      *, prepared: bool = False) -> Horizon:
    """Traverse every intersected cell along each azimuth, at 2° by default.

    Within a DOM pixel the surface is treated as an opaque, constant-height
    column. Use the nearest ray-entry distance of each higher cell; this is
    conservative but does not invent detail below the native 1 m raster.
    Coverage is measured by actual intersected ray length, not sample count.
    """
    if azimuth_step <= 0 or 360 % azimuth_step:
        raise ValueError("Azimuth step must divide 360")
    g = grid if prepared else prepare_surface(grid)
    if affine.b != 0 or affine.d != 0 or affine.a <= 0 or affine.e >= 0:
        raise GeoDataError("Rotated or invalid rasters are not supported")
    inv = ~affine
    c0, r0 = inv @ (x, y)
    r, c = math.floor(r0), math.floor(c0)
    if not (0 <= r < g.shape[0] and 0 <= c < g.shape[1]):
        raise GeoDataError("PV point not covered")
    if not np.isfinite(g[r, c]):
        raise GeoDataError("No valid DOM height at PV point")
    z = site.panel_elevation_m if site.panel_elevation_m is not None else float(g[r, c]) + .3
    # An epsilon only avoids a zero-distance singularity at the observer.
    start = max(1e-6, site.exclusion_m)
    stop = float(site.radius_m)
    if start >= stop:
        raise GeoDataError("No ray interval")
    az = np.arange(0, 360, azimuth_step, dtype=float)
    angle = np.radians(az + true_north_bearing)
    dc, dr = np.sin(angle)/affine.a, np.cos(angle)/affine.e
    cuts = np.sort(np.concatenate((np.full((len(az),1), start),
        _axis_crossings(c0, dc, start, stop), _axis_crossings(r0, dr, start, stop),
        np.full((len(az),1), stop)), axis=1), axis=1)
    near, far = cuts[:, :-1], cuts[:, 1:]
    length = far - near
    mid = (near + far) * .5
    col = np.floor(c0 + dc[:, None]*mid).astype(int)
    row = np.floor(r0 + dr[:, None]*mid).astype(int)
    valid = (length > 1e-8) & (row >= 0) & (row < g.shape[0]) & (col >= 0) & (col < g.shape[1])
    heights = np.where(valid, g[np.clip(row, 0, g.shape[0]-1),
                                np.clip(col, 0, g.shape[1]-1)], np.nan)
    finite = np.isfinite(heights)
    fraction = float(np.sum(np.where(finite,length,0))/(len(az)*(stop-start)))
    if not np.all(finite.any(axis=1)) or fraction < .95:
        raise GeoDataError("Insufficient DSM coverage; forecast not silently unshaded")
    elev = np.degrees(np.arctan2(heights-z, np.maximum(near,1e-6)))
    best=np.nanargmax(elev,axis=1)
    horizon=np.clip(elev[np.arange(len(az)),best],0,90)
    limiting=np.where(horizon>0,near[np.arange(len(az)),best],0.)
    return Horizon(tuple(az.tolist()),tuple(horizon.tolist()),z,site.radius_m,min(1.,fraction),limiting_distance_m=tuple(limiting.tolist()))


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
