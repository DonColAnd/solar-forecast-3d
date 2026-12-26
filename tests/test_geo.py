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


def test_geotiff_crs_nodata_and_pixel_registration():
    import io
    import tifffile
    from custom_components.solar_forecast_3d.geo import read_surface_grid, projected_site
    x,y,b = projected_site(Site(51.19793923482879,6.692364154754317,150))
    assert x==pytest.approx(338773.384,abs=.1)
    assert y==pytest.approx(5674367.724,abs=.1)
    def raster(crs=25832,registration=1,compression=None):
        f=io.BytesIO()
        g=np.full((10,10),10,dtype=np.float32);g[0,0]=-9999
        tifffile.imwrite(f,g,compression=compression,extratags=[
          (33550,'d',3,(1.,1.,0.),False),(33922,'d',6,(0.,0.,0.,x,y,0.),False),
          (34735,'H',16,(1,1,0,3,1024,0,1,1,1025,0,1,registration,3072,0,1,crs),False),
          (42113,'s',6,'-9999',False)])
        return f.getvalue()
    for compression in (None,'deflate'):
        grid,aff=read_surface_grid(raster(compression=compression))
        assert grid.mask[0,0] and grid[1,1]==10
        assert aff @ (0,0)==pytest.approx((x,y))
    for data in (raster(crs=4326),raster(registration=2),b'invalid'):
        with pytest.raises(GeoDataError):read_surface_grid(data)
