"""Bounded, server-side NRW RGB orthophoto overlay in the editor grid CRS.

Only the confirmed site's projected 160 m square is requested. No address,
API key, external browser tile fetch, or persistent image storage is needed.
"""
from __future__ import annotations

import base64
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .const import CRS
from .geo import Site, projected_site, GeoDataError, NRW_BOUNDS

WMS_URL = "https://www.wms.nrw.de/geobasis/wms_nw_dop"
WMS_LAYER = "nw_dop_rgb"
ATTRIBUTION = "Geobasis NRW · DOP (Datenlizenz Deutschland – Zero 2.0)"
HALF_EXTENT_M = 80
PIXELS = 1600
MAX_IMAGE_BYTES = 4 * 1024 * 1024


def orthophoto_url(site: Site) -> str:
    x, y, _ = projected_site(site)
    west, south, east, north = x-HALF_EXTENT_M, y-HALF_EXTENT_M, x+HALF_EXTENT_M, y+HALF_EXTENT_M
    minx, miny, maxx, maxy = NRW_BOUNDS
    if not (minx <= west < east <= maxx and miny <= south < north <= maxy):
        raise GeoDataError("Luftbilddienst: Standort außerhalb NRW")
    # WMS 1.3.0 with EPSG:25832: easting, northing (not lat/lon axis order).
    # Keep full projected precision; the SVG's origin is exactly this location.
    return WMS_URL + "?" + urlencode({
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap",
        "LAYERS": WMS_LAYER, "STYLES": "default", "CRS": CRS,
        "BBOX": ",".join(f"{v:.6f}" for v in (west, south, east, north)),
        "WIDTH": PIXELS, "HEIGHT": PIXELS, "FORMAT": "image/jpeg",
    })


def fetch_orthophoto(site: Site) -> dict:
    request = Request(orthophoto_url(site), headers={"User-Agent": "SolarForecast3D/0.1"})
    try:
        with urlopen(request, timeout=30) as response:
            if response.headers.get_content_type() != "image/jpeg":
                raise GeoDataError("Luftbilddienst lieferte kein JPEG")
            data = response.read(MAX_IMAGE_BYTES + 1)
    except OSError as exc:
        raise GeoDataError("Amtliches Luftbild momentan nicht verfügbar") from exc
    if len(data) > MAX_IMAGE_BYTES or len(data)<4 or data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        raise GeoDataError("Luftbild unbrauchbar oder zu groß")
    return {"data_url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii"),
            "half_extent_m": HALF_EXTENT_M, "attribution": ATTRIBUTION}
