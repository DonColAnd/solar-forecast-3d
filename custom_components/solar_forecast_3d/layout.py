"""Validated module geometry, input topology and multi-point DSM sampling."""
from __future__ import annotations
from dataclasses import dataclass,asdict
import math,re
import numpy as np
from rasterio.io import MemoryFile
from .geo import Site,Horizon,projected_site,download_surface,horizon_from_grid,GeoDataError

MAX_MODULES=80
ID=re.compile(r"[A-Za-z0-9_-]{1,24}\Z")


def numeric(value,lo,hi):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:raise ValueError("Invalid module value")
    return float(value)

@dataclass(frozen=True)
class Module:
    id:str; x:float; y:float; z:float; tilt:float; azimuth:float
    width:float; height:float; wp:float; mppt:int; string:str; mode:str
    vmp:float=32.; voc:float=40.; isc_ratio:float=1.10; output_limit_w:float|None=None

    @classmethod
    def from_dict(cls,m,count):
        if not isinstance(m,dict) or not isinstance(m.get("id"),str) or not ID.fullmatch(m["id"]) or not isinstance(m.get("string"),str) or not ID.fullmatch(m["string"]):raise ValueError("Invalid module/string ID")
        mppt=m.get("mppt");mode=m.get("mode")
        if isinstance(mppt,bool) or not isinstance(mppt,int) or not 1<=mppt<=count or mode not in ("series","optimizer","micro"):raise ValueError("Invalid MPPT or electronics")
        vmp=numeric(m.get("vmp",32.),10,100);voc=numeric(m.get("voc",40.),10,150)
        if voc<=vmp:raise ValueError("Voc must exceed Vmp")
        return cls(m["id"],numeric(m.get("x"),-80,80),numeric(m.get("y"),-80,80),numeric(m.get("z"),-100,3000),numeric(m.get("tilt"),0,90),numeric(m.get("azimuth"),0,359.9999),numeric(m.get("width"),.3,3),numeric(m.get("height"),.3,3),numeric(m.get("wp"),50,1000),mppt,m["string"],mode,vmp,voc,numeric(m.get("isc_ratio",1.1),1.01,1.5),None if m.get("output_limit_w") is None else numeric(m["output_limit_w"],10,1000))

@dataclass(frozen=True)
class Layout:
    mppt_count:int
    modules:tuple[Module,...]

    @classmethod
    def from_dict(cls,data):
        if not isinstance(data,dict):raise ValueError("Invalid layout")
        count=data.get("mppt_count");rows=data.get("modules")
        if isinstance(count,bool) or not isinstance(count,int) or not 1<=count<=16 or not isinstance(rows,list) or not 1<=len(rows)<=MAX_MODULES:raise ValueError("Configure 1–16 MPPTs and 1–80 modules")
        modules=tuple(Module.from_dict(m,count) for m in rows)
        if len({m.id for m in modules})!=len(modules):raise ValueError("Duplicate module ID")
        if any(math.dist((a.x,a.y,a.z),(b.x,b.y,b.z))<.10 for i,a in enumerate(modules) for b in modules[i+1:]):raise ValueError("Duplicate module positions")
        for p in range(1,count+1):
            group=[m for m in modules if m.mppt==p]
            if any(m.mode=="micro" for m in group) and len(group)>1:raise ValueError("Assign each microinverter module to its own MPPT")
        return cls(count,modules)

    def as_json(self):return {"mppt_count":self.mppt_count,"modules":[asdict(m) for m in self.modules]}


def sample_points(m:Module,bearing:float):
    """Nine surface points, three horizontal substrings x three points each.

    Height follows downhill azimuth; width is perpendicular. Tilt projected into
    map plane. Bypass group orientation is approximate (not a datasheet circuit).
    """
    az=math.radians(m.azimuth+bearing);t=math.radians(m.tilt)
    down=np.array([math.sin(az)*math.cos(t),math.cos(az)*math.cos(t),-math.sin(t)])
    across=np.array([math.cos(az),-math.sin(az),0.])
    center=np.array([m.x,m.y,m.z])
    return np.asarray([[center+across*(i*m.width/3)+down*(j*m.height/3) for j in (-1,0,1)] for i in (-1,0,1)])


def validate_extent(site:Site,layout:Layout):
    margin=math.ceil(max(math.hypot(m.x,m.y)+math.hypot(m.width,m.height) for m in layout.modules))
    if site.radius_m+margin>1000:raise ValueError("Reduce scan radius or layout extent to stay under 1000 m")
    return margin

def geometry_horizons(site:Site,layout:Layout,*,data:bytes|None=None):
    """One 1m raster download for installation, 9 points per module, 5° rays."""
    x,y,bearing=projected_site(site)
    margin=validate_extent(site,layout)
    expanded=Site(site.latitude,site.longitude,site.radius_m+margin,None,site.exclusion_m)
    result={}
    with MemoryFile(download_surface(expanded) if data is None else data) as mem,mem.open() as ds:
        if ds.crs is None or ds.crs.to_epsg()!=25832 or ds.width*ds.height>5_000_000 or not (.9<=abs(ds.transform.a)<=1.1 and .9<=abs(ds.transform.e)<=1.1):raise GeoDataError("Unexpected module DSM grid")
        grid=ds.read(1,masked=True)
        for m in layout.modules:
            hs=[]
            for px,py,pz in sample_points(m,bearing).reshape(-1,3):
                point=Site(site.latitude,site.longitude,site.radius_m,float(pz),site.exclusion_m)
                hs.append(horizon_from_grid(grid,ds.transform,x+px,y+py,point,bearing,azimuth_step=5))
            result[m.id]=hs
    return result
