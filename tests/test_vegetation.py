"""Synthetic vegetation inference tests; no actual address or live requests."""
import io
from urllib.parse import parse_qs,urlsplit
import numpy as np
import pytest
from affine import Affine
import tifffile
from custom_components.solar_forecast_3d.geo import Site,GeoDataError
from custom_components.solar_forecast_3d import vegetation as veg


def test_exact_grid_and_vegetation_sources():
    site=Site(51.19383,6.69644)
    bounds=veg.bounds_for_site(site);w,s,e,n=bounds
    assert 160<=e-w<=162 and 160<=n-s<=162
    q=parse_qs(urlsplit(veg.coverage_url(veg.DOP_WCS,"nw_dop",bounds,scale=.2)).query)
    assert q['COVERAGEID']==['nw_dop'] and q['SCALEFACTOR']==['0.2'] and q['GEOTIFF:COMPRESSION']==['NONE']
    assert len(q['SUBSET'])==2 and q['FORMAT']==['image/tiff']
    with pytest.raises(GeoDataError):veg.bounds_for_site(Site(48.1374,11.5755))


def _tiff(a,crs=25832,registration=1,res=.5,origin=(0,10),compression=None):
    stream=io.BytesIO()
    kwargs={'photometric':'rgb','extrasamples':['unspecified']} if a.ndim==3 else {}
    tifffile.imwrite(stream,a,compression=compression,extratags=[
        (33550,'d',3,(res,res,0.),False),(33922,'d',6,(0.,0.,0.,*origin,0.),False),
        (34735,'H',16,(1,1,0,3,1024,0,1,1,1025,0,1,registration,3072,0,1,crs),False),
        (42113,'s',6,'-9999',False)],**kwargs)
    return stream.getvalue()


def test_read_rgbi_and_height_safely():
    height=np.ones((20,20),dtype=np.float32)*12;height[0,0]=-9999
    img=np.ones((20,20,4),dtype=np.uint8)
    for comp in (None,'deflate'):
        h,t=veg.read_vegetation_tiff(_tiff(height,compression=comp),channels=1)
        c,ct=veg.read_vegetation_tiff(_tiff(img,compression=comp),channels=4)
        assert np.isnan(h[0,0]) and h[1,1]==12 and t==ct==Affine(.5,0,0,0,-.5,10) and c.shape==(20,20,4)
    for data in (_tiff(height,crs=4326),_tiff(height,registration=2),_tiff(height,res=1),b'bad'):
        with pytest.raises(GeoDataError):veg.read_vegetation_tiff(data,channels=1)
    with pytest.raises(GeoDataError):veg.read_vegetation_tiff(_tiff(height),channels=4)


def test_only_elevated_spectral_evidence_not_roof_or_lawn():
    h=np.zeros((80,80)); c=np.full((80,80,4),80,dtype=np.uint8)
    # Tall plausible crown, bright grass (not tall), tall opaque building (no NIR).
    h[10:20,10:20]=8;c[10:20,10:20]=[50,60,30,160]
    h[25:35,25:35]=.2;c[25:35,25:35]=[40,50,20,170]
    h[40:50,40:50]=12;c[40:50,40:50]=[130,130,130,140]
    # Tall bright green roof: known roof polygon excludes it.
    h[55:65,55:65]=10;c[55:65,55:65]=[50,60,30,160]
    t=Affine(.5,0,-20,0,-.5,20)
    roof={'points':[(7,-7,10),(13,-7,10),(13,-13,10),(7,-13,10)]}
    ground=(np.full((40,40),50.),Affine(1,0,-20,0,-1,20))
    candidates,n=veg.detect_candidates(h,c,t,(0,0),roofs=[roof],ground=ground)
    assert n==1 and candidates[0]['evidence_area_m2']==25
    one=candidates[0];assert one['height_p90_m']==8 and one['top_elevation_estimate_m']==58
    assert one['bounds']==[-15,10,-10,15] and one['leaf_type_hint']=='unknown'
    assert one['manual_confirmation_required']
    assert one['region_kind']=='possible_single_crown'


def test_fragmented_canopy_not_counted_as_many_individuals():
    h=np.zeros((50,50)); c=np.full((50,50,4),80,dtype=np.uint8)
    h[8:28,8:45]=15;c[8:28,8:45]=[50,60,30,150]
    c[8:28,25]=[80,80,80,80]
    t=Affine(.5,0,0,0,-.5,25)
    a,n=veg.detect_candidates(h,c,t,(0,0))
    assert n==1 and a[0]['region_kind']=='canopy_region' and a[0]['evidence_area_m2']==180
    assert a[0]['ground_elevation_m'] is None


@pytest.mark.parametrize('label,kind,hint',[
    ('LB_HolzigeVegetation - Bäume, Laub','broadleaf_area','deciduous_possible'),
    ('LB_HolzigeVegetation - Bäume, Nadel','needleleaf_area','evergreen_possible'),
    ('LB_HolzigeVegetation - Gehölz','woody_area','unknown'),
    ('LB_Hochbau','built_area','unknown')])
def test_coverage_class_is_hint_not_species(label,kind,hint):
    info=veg.parse_cover('<html><b>'+label+'</b><b>Eingangsdaten</b>01.01.2023 - 31.12.2023</html>')
    assert info['kind']==kind and info['scope']=='area_class_not_individual_tree' and info['input_sentinel_period']=='2023'
    candidate={'evidence':'height_and_spectral','leaf_type_hint':'unknown','manual_confirmation_required':True}
    veg.enrich_candidate(candidate,info)
    assert candidate['leaf_type_hint']==hint and candidate['manual_confirmation_required']
    if kind=='built_area':assert candidate['evidence'].endswith('conflict')
    assert veg.parse_cover('<b>unrecognized</b>') is None
    assert veg.parse_cover('<b>LB_Hochbau</b><b>LB_Tiefbau</b>') is None


def test_alignment_mismatch_rejected_before_detection(monkeypatch):
    site=Site(51.19383,6.69644)
    monkeypatch.setattr(veg,'download',lambda *a,**kw:b'fake')
    monkeypatch.setattr(veg,'read_vegetation_tiff',lambda data,channels:(np.ones((20,20)) if channels==1 else np.ones((20,20,4)),Affine(.5,0,channels,0,-.5,10)))
    with pytest.raises(GeoDataError,match='not aligned'):veg.fetch_vegetation(site)
