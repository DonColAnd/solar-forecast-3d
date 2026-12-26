import io,math
import numpy as np
import pandas as pd
import pytest
from affine import Affine
import tifffile
from custom_components.solar_forecast_3d.geo import Site,Horizon,projected_site,GeoDataError
from custom_components.solar_forecast_3d.roofs import roof_plane,parse_roofs,tile_urls
from custom_components.solar_forecast_3d.layout import Layout,sample_points,geometry_horizons
from custom_components.solar_forecast_3d.module_forecast import topology_dc,compute_layout_forecast

SITE=Site(51.20,6.69,50,10.,1.0)


def mod(id,x,mppt=1,string='1',mode='series',**kw):
 return dict(id=id,x=x,y=0,z=10,tilt=30,azimuth=180,width=1.1,height=1.8,wp=450,mppt=mppt,string=string,mode=mode,**kw)

def layout(*modules,count=2):return Layout.from_dict({'mppt_count':count,'modules':list(modules)})


def test_roof_orientation_grid_and_flat():
 p=[(0,0,10),(5,0,10),(5,5,15),(0,5,15),(0,0,10)]
 r=roof_plane(p,(0,0),2,'a');assert r.slope==pytest.approx(45);assert r.azimuth==pytest.approx(178)
 f=roof_plane([(0,0,10),(5,0,10),(5,5,10),(0,5,10)],(0,0),0,'flat');assert f.azimuth is None
 assert roof_plane([(0,0,0),(1,0,0),(2,0,0)],(0,0),0,'bad') is None


def test_citygml_stream_local_only():
 x,y,_=projected_site(SITE)
 def surface(id,dx):
  pts=[(x+dx,y,10),(x+dx+5,y,10),(x+dx+5,y+5,15),(x+dx,y+5,15),(x+dx,y,10)];p=' '.join(str(v) for row in pts for v in row)
  return f'<core:cityObjectMember><bldg:Building><bldg:RoofSurface gml:id="{id}"><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList srsDimension="3">{p}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></bldg:RoofSurface></bldg:Building></core:cityObjectMember>'
 xml=f'<core:CityModel xmlns:core="http://www.opengis.net/citygml/1.0" xmlns:gml="http://www.opengis.net/gml" xmlns:bldg="http://www.opengis.net/citygml/building/1.0"><gml:boundedBy><gml:Envelope srsName="urn:adv:crs:ETRS89_UTM32*DE_DHHN2016_NH"/></gml:boundedBy>{surface("near",0)}{surface("far",100)}</core:CityModel>'
 rs=parse_roofs(io.BytesIO(xml.encode()),SITE,35);assert len(rs)==1 and rs[0].id.startswith('near');assert rs[0].slope==pytest.approx(45)
 with pytest.raises(GeoDataError):parse_roofs(io.BytesIO(xml.replace('ETRS89_UTM32','other').encode()),SITE)
 with pytest.raises(GeoDataError):parse_roofs(io.BytesIO(('<!DOCTYPE CityModel>'+xml).encode()),SITE)
 assert all('LoD2_32_' in url and url.endswith('_1_NW.gml') for url in tile_urls(SITE))


def test_module_layout_mppt_validation_and_sample_height():
 l=layout(mod('A',0),mod('B',3,mppt=2,mode='micro'));pts=sample_points(l.modules[0],0);assert pts.shape==(3,9,3);assert pts[1,4,2]==10
 assert np.ptp(pts[:,:,2])==pytest.approx(.6)
 with pytest.raises(ValueError):layout(mod('A',0),mod('A',3))
 with pytest.raises(ValueError):layout(mod('A',0),mod('B',0))
 with pytest.raises(ValueError):layout(mod('A',0,mppt=3))
 with pytest.raises(ValueError):layout(mod('A',0,mode='micro'),mod('B',3))
 assert layout(mod('B1',0,1,mode='micro'),mod('B2',2,2,mode='micro'),mod('B3',4,3,mode='micro'),mod('B4',6,4,mode='micro'),count=4).mppt_count==4


def test_flat_geometric_horizon_from_one_raster():
 x,y,_=projected_site(SITE);tr=Affine.translation(x-70,y+70)@Affine.scale(1,-1);g=np.zeros((140,140),dtype=np.float32)+10
 buf=io.BytesIO();tifffile.imwrite(buf,g,extratags=[(33550,'d',3,(1.,1.,0.),False),(33922,'d',6,(0.,0.,0.,tr.c,tr.f,0.),False),(34735,'H',16,(1,1,0,3,1024,0,1,1,1025,0,1,1,3072,0,1,25832),False)]);data=buf.getvalue()
 # flat test module above DSM
 l=layout({**mod('A',0),'tilt':0,'z':11});hs=geometry_horizons(SITE,l,data=data)
 assert len(hs['A'])==27 and len(hs['A'][0].azimuth_degrees)==180 and all(max(h.elevation_degrees)==0 for h in hs['A'])


def test_same_string_vs_independent_mppt_optimizers_and_micro():
 powers={'A':np.array([150.,150.,150.]),'B':np.array([30.,30.,30.])}
 series=layout(mod('A',0),mod('B',3));separate=layout(mod('A',0),mod('B',3,2)); opt=layout(mod('A',0,mode='optimizer'),mod('B',3,mode='optimizer'));micro=layout(mod('A',0,mode='micro'),mod('B',3,2,mode='micro'))
 got=[sum(topology_dc(l,powers).values()) for l in (series,separate,opt,micro)]
 assert got[0]<got[1];assert got[0]<got[2]<=540;assert got[3]==pytest.approx(540)
 assert sum(topology_dc(series,{'A':np.array([150.]*3),'B':np.array([150.]*3)}).values())==pytest.approx(900)
 # Parallel strings on one tracker share voltage; never exceed available module power.
 parallel=layout(mod('A',0,string='1'),mod('B',3,string='2'));assert 0<sum(topology_dc(parallel,powers).values())<=540


def test_per_module_shade_and_energy_accounting():
 one=layout(mod('A',0),mod('B',3,2,mode='micro'))
 az=tuple(range(0,360,5));flat=Horizon(az,(0,)*len(az),10,50,1);blocked=Horizon(az,(90,)*len(az),10,50,1)
 w=pd.DataFrame({'direct_normal_irradiance':[700,700],'diffuse_radiation':[100,100],'shortwave_radiation':[650,650],'temperature_2m':[25,25]},index=pd.DatetimeIndex(['2026-06-21T01:00Z','2026-06-21T12:00Z']))
 f=compute_layout_forecast(SITE,one,{'A':[flat]*9,'B':[blocked]*9},w,ac_limit_w=100)
 assert math.isnan(f.modules['A'].iloc[0].shade_pct);assert f.aggregate.iloc[0].wh==0
 assert f.modules['A'].iloc[1].shade_pct==0 and f.modules['B'].iloc[1].shade_pct==100
 assert f.modules['B'].iloc[1].wh>0;assert f.aggregate.iloc[1].wh<=100
 assert f.aggregate.iloc[1].wh==pytest.approx(sum(df.iloc[1].wh for df in f.modules.values()))
 assert f.aggregate.iloc[1].geometric_dc_loss_wh>0 and f.aggregate.iloc[1].ac_clipping_wh>0
