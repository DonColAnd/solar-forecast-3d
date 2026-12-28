from datetime import date
import base64
import io
import numpy as np
import pandas as pd
import pytest
from custom_components.solar_forecast_3d.geo import Site,Horizon,projected_site,GeoDataError
from custom_components.solar_forecast_3d.layout import Layout
from custom_components.solar_forecast_3d.shadow_scene import day_times,shadow_frames,parse_scene
from custom_components.solar_forecast_3d.shading import solar_disc_transmission

SITE=Site(51.19794,6.69236,150)
AZ=tuple(range(0,360,2))
def h(v):return Horizon(AZ,(float(v),)*len(AZ),50,150,1.)
def layout():
    return Layout.from_dict({"mppt_count":1,"modules":[{"id":"M1","x":0,"y":0,"z":50,"tilt":30,"azimuth":180,"width":1,"height":2,"wp":445,"mppt":1,"string":"S1","mode":"series"}]})

def test_direct_sample_transmission_night_and_backside():
    times=pd.DatetimeIndex(["2026-06-21T00:00Z","2026-06-21T12:00Z","2026-06-21T04:30Z"])
    rows=shadow_frames(SITE,layout(),{"M1":[h(0)]*18+[h(90)]*9},times,0)
    assert rows[0]["daylight"] is False
    assert rows[0]["modules"]["M1"]["shade"] is None
    assert rows[0]["modules"]["M1"]["samples"] is None
    noon=rows[1]["modules"]["M1"]
    assert noon["front"] and noon["shade"]==pytest.approx(100/3,abs=.01)
    assert list(base64.b64decode(noon["samples"]))==[100]*18+[0]*9
    assert rows[2]["daylight"] and not rows[2]["modules"]["M1"]["front"]

def test_day_timeline_dst_and_geometry_consistency():
    assert len(day_times(date(2026,3,29),"Europe/Berlin"))==276
    assert len(day_times(date(2026,10,25),"Europe/Berlin"))==300
    assert len(day_times(date(2026,12,27),"Europe/Berlin"))==288
    times=day_times(date(2026,12,27),"Europe/Berlin")
    hs=[h(i*2) for i in range(27)]
    rows=shadow_frames(SITE,layout(),{"M1":hs},times,projected_site(SITE)[2])
    for row in rows:
        a=row["modules"]["M1"]
        if not row["daylight"]:assert a["shade"] is None
        else:
            expected=np.mean([solar_disc_transmission(x,row["elevation"],row["azimuth"],12) for x in hs])
            assert a["shade"]==pytest.approx((1-expected)*100,abs=.01)

def test_citygml_roof_wall_ground_and_crs():
    x,y,_=projected_site(SITE)
    def surface(kind,points):
        vals=' '.join(str(v) for p in points+[points[0]] for v in (p[0]+x,p[1]+y,p[2]))
        return f'<b:{kind}><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList srsDimension="3">{vals}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></b:{kind}>'
    roof=surface("RoofSurface",[(-2,-2,50),(2,-2,50),(2,2,52),(-2,2,52)])
    wall=surface("WallSurface",[(-2,-2,45),(2,-2,45),(2,-2,50),(-2,-2,50)])
    ground=surface("GroundSurface",[(-2,-2,45),(2,-2,45),(2,2,45),(-2,2,45)])
    doc=f'<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" xmlns:b="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml"><gml:Envelope srsName="EPSG:25832"/><core:cityObjectMember>{roof}{wall}{ground}</core:cityObjectMember></core:CityModel>'
    faces=parse_scene(io.BytesIO(doc.encode()),SITE)
    assert [f["kind"] for f in faces]==["roof","wall","ground"]
    assert faces[0]["points"][0]==[-2.,-2.,50.]
    with pytest.raises(GeoDataError):parse_scene(io.BytesIO(doc.replace("25832","4326").encode()),SITE)


def test_limiter_reports_opaque_recorded_ray_not_tree():
    hh=Horizon(AZ,(45.,)*len(AZ),50,150,1.,limiting_distance_m=(20.,)*len(AZ))
    rows=shadow_frames(SITE,layout(),{"M1":[hh]*27},pd.DatetimeIndex(["2026-12-27T11:00Z","2026-12-27T00:00Z"]),0)
    a=rows[0]["modules"]["M1"]
    assert a["front"] and a["shade"]==100
    assert a["limiter"]["distance_m"]==20
    assert a["limiter"]["horizon_deg"]==45
    assert a["limiter"]["point"][2]==pytest.approx(70,abs=.5)
    assert rows[1]["modules"]["M1"]["limiter"] is None


def test_disc_partial_shadow_and_north_wrap():
    rays = solar_disc_transmission(h(20), [19,20,21,20], [359.99,0,180,360], 6)
    assert np.allclose(rays, [0,.5,1,.5])
    assert solar_disc_transmission(h(0), .01, 50, 6) == 1


@pytest.mark.parametrize("day,minutes", [(date(2026,3,29),1380), (date(2026,10,25),1500)])
def test_minute_changes_roundtrip(day, minutes):
    from custom_components.solar_forecast_3d.shadow_scene import minute_track
    hs = {"M1": [h(i) for i in range(27)]}
    rows = minute_track(SITE,layout(),hs,day,"Europe/Berlin",0)
    assert len(rows)==minutes and len({r["time"] for r in rows})==minutes
    expected = shadow_frames(SITE,layout(),hs,day_times(day,"Europe/Berlin"),0)
    state = {}
    for i, row in enumerate(rows):
        state.update(row["changes"])
        if i%5==0:
            assert state==expected[i//5]["modules"]
    assert sum(bool(r["changes"]) for r in rows)<minutes//2
