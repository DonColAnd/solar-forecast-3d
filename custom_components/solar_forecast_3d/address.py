"""Explicit, bounded address lookup using official NRW building references.

A reference marks a house number, not a PV array. Never infer a roof from it.
The caller must confirm or reposition the point before saving a PV site.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ADDRESS_URL = "https://ogc-api.nrw.de/gebref/v1/collections/gebref/items"
MAX_CANDIDATES = 20
MAX_RESPONSE = 512 * 1024


class AddressError(RuntimeError):
    """The lookup service did not return usable bounded data."""


def clean_text(value: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid address field")
    text = " ".join(value.split())
    if len(text) > max_len or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("Invalid address field")
    return text


@dataclass(frozen=True)
class Address:
    municipality: str
    street: str
    number: str
    suffix: str = ""

    def __post_init__(self):
        city = clean_text(self.municipality, 100)
        street = clean_text(self.street, 120)
        number = clean_text(self.number, 5)
        suffix = clean_text(self.suffix, 10)
        if not city or not street or not number.isascii() or not number.isdecimal() or int(number) < 1:
            raise ValueError("Municipality, official street name and numeric house number required")
        if suffix and not all(c.isalnum() or c in "-/" for c in suffix):
            raise ValueError("Invalid house number suffix")
        object.__setattr__(self, "municipality", city)
        object.__setattr__(self, "street", street)
        object.__setattr__(self, "number", str(int(number)))
        object.__setattr__(self, "suffix", suffix)


@dataclass(frozen=True)
class Candidate:
    latitude: float
    longitude: float
    label: str


def lookup_url(address: Address) -> str:
    query = {"f": "json", "limit": MAX_CANDIDATES,
             "gmd": address.municipality, "str": address.street, "hnr": address.number}
    if address.suffix:
        query["adz"] = address.suffix
    return ADDRESS_URL + "?" + urlencode(query)


def parse_candidates(payload: dict, address: Address) -> list[Candidate]:
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise AddressError("Invalid building reference response")
    features = payload.get("features")
    if not isinstance(features, list) or len(features) > MAX_CANDIDATES:
        raise AddressError("Unbounded building reference response")
    matched = payload.get("numberMatched")
    if isinstance(matched, int) and matched > len(features):
        raise AddressError("Too many matching building references")
    links = payload.get("links", [])
    if not isinstance(links, list):
        raise AddressError("Invalid building reference links")
    if any(isinstance(link, dict) and link.get("rel") == "next" for link in links):
        raise AddressError("Too many matching building references")
    # GeoJSON default CRS84: longitude then latitude. Check values and echoed
    # exact filter properties so an ignored filter cannot choose another house.
    candidates = []
    seen = set()
    for feature in features:
        if not isinstance(feature, dict):
            continue
        prop = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        if not isinstance(prop, dict) or not isinstance(geom, dict) or geom.get("type") != "Point":
            continue
        def norm(key):
            return str(prop.get(key) or "").strip().casefold()
        if (norm("gmd") != address.municipality.casefold() or norm("str") != address.street.casefold()
                or norm("hnr") != address.number or (address.suffix and norm("adz") != address.suffix.casefold())):
            continue
        coords = geom.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in coords[:2]):
            continue
        lon, lat = map(float, coords[:2])
        if not (math.isfinite(lat) and math.isfinite(lon) and 50 <= lat <= 53 and 5 <= lon <= 10):
            continue
        if (lat, lon) in seen:
            continue
        seen.add((lat, lon))
        label = f"{prop['str']} {prop['hnr']}{prop.get('adz') or ''}, {prop['gmd']} ({lat:.5f}, {lon:.5f})"
        candidates.append(Candidate(lat, lon, label))
    return candidates


def search_address(address: Address) -> list[Candidate]:
    """Run once on explicit submission, never on a background poll."""
    req = Request(lookup_url(address), headers={"Accept": "application/geo+json", "User-Agent": "SolarForecast3D/0.1"})
    try:
        with urlopen(req, timeout=15) as result:
            raw = result.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise AddressError("Building reference response too large")
        payload = json.loads(raw)
    except (OSError, ValueError):
        # Avoid including the address/URL in the error displayed or logged.
        raise AddressError("Unable to retrieve NRW building reference") from None
    return parse_candidates(payload, address)
