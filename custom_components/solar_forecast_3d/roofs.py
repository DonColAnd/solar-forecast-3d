"""Bounded extraction of roof polygons from official NRW CityGML LoD2 tiles.

Only public geographic features near the requested confirmed site are returned.
No automatic assignment to an installation; the user must select roof/module locations.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import io
import math
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import numpy as np
from .geo import Site, projected_site, GeoDataError

LOD2_ROOT = "https://www.opengeodata.nrw.de/produkte/geobasis/3dg/lod2_gml/lod2_gml/"
MAX_TILE_BYTES = 160 * 1024 * 1024
MAX_ROOFS = 160
GML = "http://www.opengis.net/gml"

@dataclass(frozen=True)
class Roof:
    id: str
    points: tuple[tuple[float,float,float], ...]  # local grid east/north, absolute elevation
    slope: float
    azimuth: float | None  # true north; flat roof does not have an azimuth
    z0: float
    dzdx: float
    dzdy: float

    def as_json(self):
        return asdict(self)


def tile_urls(site: Site, radius: float=45.) -> list[str]:
    if not 1 <= radius <= 100:
        raise ValueError("Roof search radius must be 1–100 m")
    x,y,_=projected_site(site)
    return [f"{LOD2_ROOT}LoD2_32_{i}_{j}_1_NW.gml" for i in range(math.floor((x-radius)/1000),math.floor((x+radius)/1000)+1)
            for j in range(math.floor((y-radius)/1000),math.floor((y+radius)/1000)+1)]


def roof_plane(vertices, origin, bearing, ident) -> Roof | None:
    a=np.asarray(vertices,dtype=float)
    if a.ndim!=2 or a.shape[1]!=3 or len(a)<3 or not np.isfinite(a).all():return None
    if np.allclose(a[0],a[-1],rtol=0,atol=.00001):a=a[:-1]
    if len(a)<3:return None
    a=a.copy();a[:,:2]-=origin
    design=np.column_stack((np.ones(len(a)),a[:,:2]))
    coef,res,rank,_=np.linalg.lstsq(design,a[:,2],rcond=None)
    if rank<3 or np.max(np.abs(design@coef-a[:,2]))>.35:return None
    z0,dx,dy=map(float,coef);slope=math.degrees(math.atan(math.hypot(dx,dy)))
    area=abs(float(np.dot(a[:,0],np.roll(a[:,1],-1))-np.dot(a[:,1],np.roll(a[:,0],-1))))*.5
    if area<.2 or slope>85:return None
    az=None if slope<1 else (math.degrees(math.atan2(-dx,-dy))-bearing)%360
    return Roof(str(ident),tuple(tuple(map(float,row)) for row in a),slope,az,z0,dx,dy)


class BoundedXML:
    """Use streaming parser without retaining XML, reject DTDs/entities."""
    def __init__(self, source):self.source=source;self.count=0;self.tail=b""
    def read(self,n=-1):
        d=self.source.read(n if 0<=n<=65536 else 65536);self.count+=len(d)
        if self.count>MAX_TILE_BYTES:raise GeoDataError("LoD2 tile exceeds download limit")
        scan=(self.tail+d).upper()
        if b"<!DOCTYPE" in scan or b"<!ENTITY" in scan:raise GeoDataError("Unexpected XML DTD/entity")
        self.tail=scan[-16:];return d


def parse_roofs(stream, site: Site, radius: float=45.) -> list[Roof]:
    x,y,bearing=projected_site(site);out=[]
    try:
        parser=ET.iterparse(BoundedXML(stream),events=("start","end"));_,root=next(parser)
        if not root.tag.endswith("}CityModel"):raise GeoDataError("Expected CityGML CityModel")
        crs_ok=False
        for event,elem in parser:
            if event!="end":continue
            local=elem.tag.split("}")[-1]
            if local=="Envelope" and not crs_ok:
                crs=str(elem.get("srsName",""));crs_ok="ETRS89_UTM32" in crs or "25832" in crs
            if local=="RoofSurface" and "citygml/building/" in elem.tag:
                if not crs_ok:raise GeoDataError("Unsupported LoD2 CRS (expected ETRS89 UTM32)")
                rid=elem.get(f"{{{GML}}}id","roof")
                for i,polygon in enumerate(elem.iter(f"{{{GML}}}Polygon")):
                    if polygon.find(f"{{{GML}}}interior") is not None:continue  # no guessing across roof holes
                    positions=polygon.find(f"{{{GML}}}exterior/{{{GML}}}LinearRing/{{{GML}}}posList")
                    if positions is None or positions.text is None or positions.get("srsDimension","3")!="3":continue
                    try:
                        numbers=[float(v) for v in positions.text.split()]
                        if len(numbers)%3 or len(numbers)>6000:continue
                        a=np.asarray(numbers).reshape(-1,3)
                        if not len(a) or not np.isfinite(a).all():continue
                    except ValueError:continue
                    if a[:,0].max()<x-radius or a[:,0].min()>x+radius or a[:,1].max()<y-radius or a[:,1].min()>y+radius:continue
                    roof=roof_plane(a,(x,y),bearing,f"{rid}:{i}")
                    if roof:
                        out.append(roof)
                        if len(out)>MAX_ROOFS:raise GeoDataError("Too many nearby roofs; choose a smaller radius")
                elem.clear()
            if local=="cityObjectMember":
                root.remove(elem)  # bound retained memory to one building
        if not crs_ok:raise GeoDataError("LoD2 CRS not confirmed")
    except (ET.ParseError,StopIteration) as error:raise GeoDataError("Invalid CityGML response") from error
    return out


def fetch_roofs(site: Site,radius:float=45.) -> list[Roof]:
    found={}
    for url in tile_urls(site,radius):
        try:
            req=Request(url,headers={"User-Agent":"SolarForecast3D/0.1"})
            with urlopen(req,timeout=60) as response:
                size=response.headers.get("Content-Length")
                if size and int(size)>MAX_TILE_BYTES:raise GeoDataError("LoD2 tile too large")
                for roof in parse_roofs(response,site,radius):found[roof.id]=roof
        except OSError as exc:raise GeoDataError("NRW roof tile unavailable; use manual module placement") from exc
        if len(found)>MAX_ROOFS:raise GeoDataError("Too many nearby roofs")
    return list(found.values())
