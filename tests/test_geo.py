import numpy as np
import pytest
from affine import Affine
from urllib.parse import parse_qs, urlparse
from custom_components.solar_forecast_3d.geo import (
    GeoDataError, Horizon, Site, coverage_url, horizon_from_grid,
)

SITE = Site(51.2, 6.69, 50, 10.0, 1.0)
T = Affine.translation(-60, 60) @ Affine.scale(1, -1)

def test_flat_surface():
    h = horizon_from_grid(np.zeros((120, 120)) + 10, T, 0, 0, SITE)
    assert max(h.elevation_degrees) == 0
    assert h.valid_fraction == 1

def test_obstacle_to_east():
    g = np.zeros((120, 120)) + 10
    g[56:64, 69:72] = 20
    h = horizon_from_grid(g, T, 0, 0, SITE)
    assert 40 < h.angle_at(90) < 55
    assert h.angle_at(270) == 0

def test_obstacle_to_north_with_grid_rotation():
    g = np.zeros((120, 120)) + 10
    g[48:52, 59:61] = 20
    h = horizon_from_grid(g, T, 0, 0, SITE, true_north_bearing=90)
    assert h.angle_at(270) > 40
    assert h.angle_at(0) == 0

def test_no_data_errors():
    with pytest.raises(GeoDataError):
        horizon_from_grid(np.full((120, 120), np.nan), T, 0, 0, SITE)

def test_partial_coverage_errors():
    g = np.zeros((120, 120)) + 10
    g[:55, :] = np.nan
    with pytest.raises(GeoDataError):
        horizon_from_grid(g, T, 0, 0, SITE)

def test_horizon_wrap():
    h = Horizon((0, 90, 180, 270), (10, 0, 0, 30), 10, 50, 1)
    assert h.angle_at(315) == pytest.approx(20)
    assert h.angle_at(-45) == pytest.approx(20)

def test_wcs_parameters():
    q = parse_qs(urlparse(coverage_url(SITE)).query)
    assert q["COVERAGEID"] == ["nw_dom"]
    assert q["FORMAT"] == ["image/tiff"]
    assert q["SUBSET"][0].startswith("x(")
    assert q["SUBSET"][1].startswith("y(")

def test_wcs_outside_nrw():
    with pytest.raises(GeoDataError):
        coverage_url(Site(48.137, 11.575))
