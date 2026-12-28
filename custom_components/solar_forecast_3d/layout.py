"""Validated module geometry, input topology and multi-point DSM sampling."""
from __future__ import annotations
from dataclasses import dataclass,asdict
import math,re
import numpy as np
from .geo import Site,Horizon,projected_site,download_surface,horizon_from_grid,read_surface_grid,prepare_surface,GeoDataError
from .obstructions import Obstruction,MAX_OBSTACLES
from .electrical import ElectricalConfig

MAX_MODULES=80
HORIZON_MODEL=2
HORIZON_AZIMUTH_STEP=2
POINTS_PER_GROUP=9
SAMPLES_PER_MODULE=3*POINTS_PER_GROUP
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
    obstacles:tuple[Obstruction,...]=()
    electrical:ElectricalConfig|None=None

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
        items=data.get("obstacles",[])
        if not isinstance(items,list) or len(items)>MAX_OBSTACLES:raise ValueError("At most 16 additional obstacles")
        obstacles=tuple(Obstruction.from_dict(o) for o in items)
        if len({o.id for o in obstacles})!=len(obstacles):raise ValueError("Duplicate obstacle ID")
        electrical=ElectricalConfig.from_dict(data["electrical"],modules,count) if data.get("electrical") is not None else None
        return cls(count,modules,obstacles,electrical)

    def geometry_json(self):return {"mppt_count":self.mppt_count,"modules":[asdict(m) for m in self.modules],"obstacles":[asdict(o) for o in self.obstacles]}

    def as_json(self):
        result=self.geometry_json()
        if self.electrical is not None:result["electrical"]=self.electrical.as_json()
        return result


def sample_points(m:Module,bearing:float,points_per_group:int=POINTS_PER_GROUP):
    """Three approximate bypass groups, each sampled on a 3×3 cell-centred grid.

    Total 27 points; area weights are equal. The optional 3-point group is
    retained only for old test/synthetic callers, not the new cache format.
    """
    if points_per_group not in (3,9):raise ValueError("Unsupported module sample count")
    az=math.radians(m.azimuth+bearing);t=math.radians(m.tilt)
    down=np.array([math.sin(az)*math.cos(t),math.cos(az)*math.cos(t),-math.sin(t)])
    across=np.array([math.cos(az),-math.sin(az),0.])
    center=np.array([m.x,m.y,m.z]);n=points_per_group//3
    return np.asarray([[center+across*((g+(i+.5)/n-1.5)*m.width/3)+down*(j*m.height/3)
                        for i in range(n) for j in (-1,0,1)] for g in range(3)])


def _intersects_module(obj,m,bearing):
    """Conservative XY circle/plan-rectangle + vertical extent check."""
    angle=math.radians(m.azimuth+bearing);tilt=math.radians(m.tilt)
    dx,dy=obj.x-m.x,obj.y-m.y
    u=dx*math.cos(angle)-dy*math.sin(angle);v=dx*math.sin(angle)+dy*math.cos(angle)
    dist=math.hypot(max(0,abs(u)-m.width/2),max(0,abs(v)-m.height*math.cos(tilt)/2))
    dz=m.height*math.sin(tilt)/2
    return dist<obj.radius and obj.base_z<m.z+dz and obj.top_z>m.z-dz


def validate_extent(site:Site,layout:Layout):
    if layout.obstacles:
        _,_,bearing=projected_site(site)
        if any(_intersects_module(o,m,bearing) for o in layout.obstacles for m in layout.modules):
            raise ValueError("Obstacle intersects module envelope; verify position and elevations")
    margin=math.ceil(max(math.hypot(m.x,m.y)+math.hypot(m.width,m.height) for m in layout.modules))
    if site.radius_m+margin>1000:raise ValueError("Reduce scan radius or layout extent to stay under 1000 m")
    return margin

def geometry_horizons(site:Site,layout:Layout,*,data:bytes|None=None,local=None):
    """Native 1 m raster, 27 points/module, exact cell crossing, 2° rays."""
    x,y,bearing=projected_site(site)
    margin=validate_extent(site,layout)
    expanded=Site(site.latitude,site.longitude,site.radius_m+margin,None,site.exclusion_m)
    result={}
    grid,transform=read_surface_grid(download_surface(expanded) if data is None else data)
    grid=prepare_surface(grid)
    if local is not None:
        from .local_surface import local_profile,R
        # The local model replaces the inner DOM (do not double-count foliage).
        rr,cc=np.indices(grid.shape,sparse=True)
        wx,wy=transform@(cc+.5,rr+.5)
        grid=np.where((abs(wx-x)<R-.5)&(abs(wy-y)<R-.5),-999.,grid)
    for m in layout.modules:
        hs=[]
        for px,py,pz in sample_points(m,bearing).reshape(-1,3):
            point=Site(site.latitude,site.longitude,site.radius_m,float(pz),site.exclusion_m)
            hs.append(horizon_from_grid(grid,transform,x+px,y+py,point,bearing,azimuth_step=HORIZON_AZIMUTH_STEP,prepared=True))
            if local is not None:
                hs[-1]=local_profile(hs[-1],local,px,py,pz,bearing,site.radius_m,layout.obstacles)
        result[m.id]=hs
    return result
