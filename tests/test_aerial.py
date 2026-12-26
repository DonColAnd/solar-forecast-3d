"""Bounded orthophoto service: only public or synthetic test sites."""
from email.message import Message
from io import BytesIO
from urllib.parse import urlsplit, parse_qs
import pytest
from custom_components.solar_forecast_3d.aerial import fetch_orthophoto, orthophoto_url, MAX_IMAGE_BYTES, WMS_URL
from custom_components.solar_forecast_3d.geo import Site, projected_site, GeoDataError

PUBLIC = Site(51.19794, 6.69236)


def test_orthophoto_exact_alignment_and_bounded_resolution():
    url=orthophoto_url(PUBLIC); query=parse_qs(urlsplit(url).query)
    x,y,bearing=projected_site(PUBLIC)
    assert url.startswith(WMS_URL+'?')
    assert query['CRS']==['EPSG:25832'] and query['REQUEST']==['GetMap']
    assert query['BBOX'][0].split(',') and list(map(float,query['BBOX'][0].split(',')))==pytest.approx([x-80,y-80,x+80,y+80],rel=0,abs=1e-6)
    assert query['WIDTH']==query['HEIGHT']==['1600']
    assert query['LAYERS']==['nw_dop_rgb']
    assert not {'latitude','longitude','address','token'} & query.keys()
    with pytest.raises(GeoDataError):orthophoto_url(Site(48.1374,11.5755))


class Response(BytesIO):
    def __init__(self,data,mime):
        super().__init__(data);self.headers=Message();self.headers['Content-Type']=mime


def test_aerial_response_validated_and_encoded(monkeypatch):
    tiny_jpeg=b'\xff\xd8synthetic\xff\xd9'
    monkeypatch.setattr('custom_components.solar_forecast_3d.aerial.urlopen',lambda req,timeout:Response(tiny_jpeg,'image/jpeg'))
    result=fetch_orthophoto(PUBLIC)
    import base64
    assert base64.b64decode(result['data_url'].split(',',1)[1])==tiny_jpeg
    assert result['half_extent_m']==80 and 'Geobasis NRW' in result['attribution']
    for payload,mime in [(b'error','text/xml'),(b'\xff\xd8bad','image/jpeg'),(b'\xff\xd8'+b'0'*MAX_IMAGE_BYTES+b'\xff\xd9','image/jpeg')]:
        monkeypatch.setattr('custom_components.solar_forecast_3d.aerial.urlopen',lambda req,timeout:Response(payload,mime))
        with pytest.raises(GeoDataError):fetch_orthophoto(PUBLIC)
