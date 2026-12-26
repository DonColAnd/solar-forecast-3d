"""Independent physical checks for the Alpha6 irradiance model."""
import math
import numpy as np
import pandas as pd
import pytest
from affine import Affine
from custom_components.solar_forecast_3d.geo import Horizon, Site, horizon_from_grid,projected_site
from custom_components.solar_forecast_3d.shading import sky_view_factor,beam_transmission
from custom_components.solar_forecast_3d.obstructions import Obstruction
from custom_components.solar_forecast_3d.layout import Layout,validate_extent
from custom_components.solar_forecast_3d.forecast import Array,compute_forecast
from custom_components.solar_forecast_3d.module_forecast import compute_layout_forecast

AZ=tuple(range(0,360,2));SITE=Site(51.20,6.69,50,12.,1.)

def horizon(f):return Horizon(AZ,tuple(float(f(a) if callable(f) else f) for a in AZ),12,50,1)

def obstacle(**kw):
    p=dict(id='O1',kind='solid',x=0,y=-5,radius=.15,base_z=10,top_z=18,confirmed=True);p.update(kw)
    return Obstruction.from_dict(p)

def weather(stamp='2026-06-21T12:00Z',dni=0,dhi=300,ghi=300):
    return pd.DataFrame({'direct_normal_irradiance':[dni],'diffuse_radiation':[dhi],'shortwave_radiation':[ghi],'temperature_2m':[20.]},index=pd.DatetimeIndex([stamp]))

def module(**kw):
    p=dict(id='M1',x=0,y=0,z=12.,tilt=30.,azimuth=180.,width=1.1,height=1.7,wp=435,mppt=1,string='1',mode='micro');p.update(kw);return p

def test_analytic_flat_sky_and_tilted_clear_baseline():
    for h in [0,10,30,60,90]:
        assert sky_view_factor(horizon(h),0,180) == pytest.approx(math.cos(math.radians(h))**2,abs=1e-10)
    for tilt in (0,15,45,90):
        assert sky_view_factor(horizon(0),tilt,0)==1
        assert sky_view_factor(horizon(90),tilt,180)==pytest.approx(0,abs=1e-12)


def test_tilted_plane_matches_independent_quadrature_and_orientation():
    h=horizon(lambda a: 45 if 110<a<250 else 5)
    # Independent discretized hemisphere integral, no analytical primitive.
    a=np.radians(np.arange(.125,360,.25))[:,None];e=np.radians(np.arange(.125,90,.25))[None,:]
    beta=math.radians(65);p=math.radians(180)
    weight=np.maximum(0,np.cos(beta)*np.sin(e)+np.sin(beta)*np.cos(e)*np.cos(a-p))*np.cos(e)
    mask=e>np.radians(h.angle_at(np.degrees(a[:,0])))[:,None]
    brute=np.sum(weight*mask)*math.radians(.25)**2/(math.pi*(1+math.cos(beta))/2)
    actual=sky_view_factor(h,65,180)
    assert actual==pytest.approx(brute,abs=.002)
    assert actual<sky_view_factor(h,65,0)


def test_submetre_solid_and_seasonal_canopy_exact_rays_not_angular_bins():
    clear=horizon(0);point=(0,0,12)
    # 10 cm diameter at 10 m subtends ~0.57 degrees: exact solar rays matter.
    small=obstacle(radius=.05,y=-10,base_z=12,top_z=20)
    b=beam_transmission(clear,[20,20,20],[180,180.2,181],[6,6,6],point=point,obstacles=(small,))
    assert b.tolist()==[0,0,1]
    tree=obstacle(kind='deciduous',radius=2,base_z=13,top_z=20,leaf_start_month=5,leaf_end_month=10,leaf_on_transmission=.2,leaf_off_transmission=.7)
    b=beam_transmission(clear,[5,30,30,80],[180]*4,[6,6,12,6],point=point,obstacles=(tree,))
    assert b.tolist()==[1,.2,.7,1]
    summer=sky_view_factor(clear,45,180,point=point,obstacles=(tree,),month=6)
    winter=sky_view_factor(clear,45,180,point=point,obstacles=(tree,),month=12)
    assert 0<summer<winter<1
    assert sky_view_factor(clear,45,180,point=point,obstacles=(small,),month=6)<1
    assert beam_transmission(horizon(90),[30],[180],[12],point=point,obstacles=(tree,))[0]==0
    assert sky_view_factor(horizon(90),45,180,point=point,obstacles=(tree,),month=12)==0
    # Multiple transmissive crowns compose multiplicatively, not additive loss.
    assert beam_transmission(clear,[30],[180],[6],point=point,obstacles=(tree,tree))[0]==pytest.approx(.04)
    assert sky_view_factor(clear,45,180,point=point,obstacles=(tree,tree),month=6)<summer


def test_cloudy_diffuse_loss_and_unchanged_unshaded_point_and_module():
    clear=horizon(0);blocked=horizon(60);w=weather()
    a=Array(435,0,180)
    x=compute_forecast(SITE,a,clear,w).iloc[0];y=compute_forecast(SITE,a,blocked,w).iloc[0]
    assert x.wh==x.unshaded_wh and y.unshaded_wh==x.unshaded_wh
    assert y.wh<x.wh and y.direct_dc_loss_wh==0 and y.diffuse_dc_loss_wh>0
    layout=Layout.from_dict({'mppt_count':1,'modules':[module(tilt=0.)]})
    full=compute_layout_forecast(SITE,layout,{'M1':[clear]*27},w)
    shade=compute_layout_forecast(SITE,layout,{'M1':[blocked]*27},w)
    assert shade.aggregate.iloc[0].wh<full.aggregate.iloc[0].wh
    assert shade.aggregate.iloc[0].unshaded_wh==full.aggregate.iloc[0].unshaded_wh
    row=shade.modules['M1'].iloc[0];assert row.sky_view_pct==pytest.approx(25)
    assert row.direct_dc_loss_wh==0 and row.diffuse_dc_loss_wh==pytest.approx(row.geometric_dc_loss_wh)
    w2=weather(dni=600,dhi=200,ghi=550)
    mixed=compute_layout_forecast(SITE,layout,{'M1':[horizon(90)]*18+[clear]*9},w2).aggregate.iloc[0]
    assert mixed.direct_dc_loss_wh>0 and mixed.diffuse_dc_loss_wh>0
    assert mixed.direct_dc_loss_wh+mixed.diffuse_dc_loss_wh==pytest.approx(mixed.geometric_dc_loss_wh)


def test_layout_manual_obstacles_validation_and_seasonal_forecast():
    clear=horizon(0);_,_,bearing=projected_site(SITE)
    tree=dict(id='O1',kind='deciduous',x=0,y=-6,radius=2,base_z=11,top_z=26,confirmed=True,leaf_on_transmission=.1,leaf_off_transmission=.9,leaf_start_month=5,leaf_end_month=10)
    layout=Layout.from_dict({'mppt_count':1,'modules':[module()],'obstacles':[tree]});validate_extent(SITE,layout)
    assert Layout.from_dict(layout.as_json())==layout
    for patch in [{'confirmed':False},{'radius':0},{'leaf_off_transmission':0},{'leaf_start_month':13},{'x':79.9},{'top_z':10}]:
        with pytest.raises(ValueError):Layout.from_dict({'mppt_count':1,'modules':[module()],'obstacles':[{**tree,**patch}]})
    clash=Layout.from_dict({'mppt_count':1,'modules':[module()],'obstacles':[{**tree,'x':0,'y':0}]})
    with pytest.raises(ValueError):validate_extent(SITE,clash)
    baseline=Layout.from_dict({'mppt_count':1,'modules':[module()]})
    cache={}
    for stamp in ('2026-06-21T12:00Z','2026-12-21T12:00Z'):
        w=weather(stamp,dni=0,dhi=300,ghi=300)
        plain=compute_layout_forecast(SITE,baseline,{'M1':[clear]*27},w).aggregate.iloc[0]
        added=compute_layout_forecast(SITE,layout,{'M1':[clear]*27},w,sky_cache=cache).aggregate.iloc[0]
        assert added.wh<plain.wh and added.unshaded_wh==plain.unshaded_wh
        if '06-21' in stamp:summer=added.diffuse_dc_loss_wh
        else:winter=added.diffuse_dc_loss_wh
    assert summer>winter>0 and set(cache)=={('M1',6),('M1',12)}


def test_exact_cell_traversal_includes_corner_crossing_and_marker():
    # The east-going ray begins 0.02m inside a corner-crossed pixel.
    # With a positive near distance the highest cell's entry defines horizon.
    tr=Affine.translation(-60,60)@Affine.scale(1,-1);g=np.zeros((120,120));x,y=.04,.05
    g[59,62]=4
    h=horizon_from_grid(g,tr,x,y,Site(51.2,6.69,50,1.,1.),azimuth_step=2)
    k=h.azimuth_degrees.index(90.)
    assert h.elevation_degrees[k]==pytest.approx(math.degrees(math.atan2(3,2.-x)))
    assert h.limiting_distance_m[k]==pytest.approx(2.-x)
    assert h.valid_fraction==pytest.approx(1)

def test_evergreen_transmission_constant_and_confirmed():
    with pytest.raises(ValueError):obstacle(kind='evergreen',leaf_on_transmission=.2,confirmed=False)
    with pytest.raises(ValueError):obstacle(kind='evergreen',leaf_on_transmission=1.2)
    evergreen=obstacle(kind='evergreen',leaf_on_transmission=.2,leaf_off_transmission=.8)
    assert np.allclose(evergreen.transmission([1,4,8,12]),.2)
    assert evergreen.leaf_off_transmission==evergreen.leaf_on_transmission
