import json
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

import pytest
from custom_components.solar_forecast_3d.address import (
    Address, AddressError, MAX_RESPONSE, lookup_url, parse_candidates, search_address,
)

PUBLIC = Address("Neuss", "Markt", "2")


def feature(lon=6.69236, lat=51.19794, **props):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"gmd": "Neuss", "str": "Markt", "hnr": "2", "adz": "", **props}}


def payload(*features):
    return {"type": "FeatureCollection", "features": list(features), "numberMatched": len(features), "links": []}


def test_exact_query_and_encode():
    a = Address("  Neuss ", "Straße & Platz", "002", "a")
    q = parse_qs(urlparse(lookup_url(a)).query)
    assert q == {"f": ["json"], "limit": ["20"], "gmd": ["Neuss"], "str": ["Straße & Platz"], "hnr": ["2"], "adz": ["a"]}


@pytest.mark.parametrize("fields", [("", "Markt", "2"), ("Neuss", "", "2"), ("Neuss", "Markt", "2A"), ("Neuss", "Markt", "0"), ("Neuss", "Markt", "-1")])
def test_invalid_address(fields):
    with pytest.raises(ValueError):
        Address(*fields)


def test_only_requested_address_and_coordinate_order():
    candidates = parse_candidates(payload(feature(), feature(gmd="Bonn"), feature(hnr="3"), feature(str="Oberstraße"), feature(lon=51, lat=6), feature(lon=float("nan")), feature()), PUBLIC)
    assert len(candidates) == 1
    assert candidates[0].latitude == 51.19794
    assert candidates[0].longitude == 6.69236
    assert "Markt 2" in candidates[0].label


def test_suffix_and_multiple_results():
    a, b = feature(adz="a"), feature(6.7, 51.2, adz="b")
    assert len(parse_candidates(payload(a, b), PUBLIC)) == 2
    assert len(parse_candidates(payload(a, b), Address("Neuss", "Markt", "2", "b"))) == 1
    assert parse_candidates(payload(), PUBLIC) == []


def test_no_truncated_or_malformed_result():
    for value in (None, {}, {**payload(feature()), "numberMatched": 55}, {**payload(feature()), "links": [{"rel": "next"}]}, {**payload(feature()), "links": None}):
        with pytest.raises(AddressError):
            parse_candidates(value, PUBLIC)


def test_download_bound_and_failure():
    with patch("custom_components.solar_forecast_3d.address.urlopen") as get:
        response = get.return_value.__enter__.return_value
        response.read.return_value = json.dumps(payload(feature())).encode()
        assert len(search_address(PUBLIC)) == 1
        response.read.assert_called_once_with(MAX_RESPONSE + 1)
        assert get.call_args.kwargs["timeout"] == 15
        response.read.return_value = b"x" * (MAX_RESPONSE + 1)
        with pytest.raises(AddressError):
            search_address(PUBLIC)
        get.side_effect = OSError("private request URL")
        with pytest.raises(AddressError, match="Unable to retrieve") as err:
            search_address(PUBLIC)
        assert "private request URL" not in str(err.value)
