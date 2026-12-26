"""Explicit, local user-confirmed obstacle geometry.

A small solid cylinder or seasonal uniformly transmissive deciduous canopy.
These are additional obstacles only: an opaque DOM cell is never removed or
made transparent, because DOM1 cannot classify a tree versus a building.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import re
import numpy as np

MAX_OBSTACLES = 16
ID = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")


def bounded(value, lo, hi):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:
        raise ValueError("Invalid obstacle dimension or transmission")
    return float(value)


def month(value):
    if isinstance(value,bool) or not isinstance(value,int) or not 1<=value<=12:
        raise ValueError("Leaf months must be integers 1–12")
    return value


@dataclass(frozen=True)
class Obstruction:
    id: str
    kind: str
    x: float
    y: float
    radius: float
    base_z: float
    top_z: float
    confirmed: bool
    leaf_on_transmission: float = 0.
    leaf_off_transmission: float = 0.
    leaf_start_month: int = 5
    leaf_end_month: int = 10

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data,dict) or not isinstance(data.get('id'),str) or not ID.fullmatch(data['id']):
            raise ValueError("Invalid obstacle ID")
        kind=data.get('kind')
        if kind not in ('solid','deciduous','evergreen') or data.get('confirmed') is not True:
            raise ValueError("Explicitly confirm a solid obstacle or canopy")
        x,y=(bounded(data.get(k),-80,80) for k in ('x','y'))
        radius=bounded(data.get('radius'),.05,15)
        base,top=(bounded(data.get(k),-100,3000) for k in ('base_z','top_z'))
        if abs(x)+radius>80 or abs(y)+radius>80 or not .05<=top-base<=50:
            raise ValueError("Obstacle must fit editor extent and have a positive height ≤ 50 m")
        if kind=='solid':
            return cls(data['id'],kind,x,y,radius,base,top,True)
        on=bounded(data.get('leaf_on_transmission'),0,1)
        if kind=='evergreen':
            return cls(data['id'],kind,x,y,radius,base,top,True,on,on)
        off=bounded(data.get('leaf_off_transmission'),0,1)
        if off<on:raise ValueError("Leaf-off transmission must be at least leaf-on transmission")
        start,end=month(data.get('leaf_start_month')),month(data.get('leaf_end_month'))
        return cls(data['id'],kind,x,y,radius,base,top,True,on,off,start,end)

    def transmission(self, months):
        months=np.asarray(months)
        if self.kind=='solid':return np.zeros_like(months,dtype=float)
        if self.kind=='evergreen':return np.full_like(months,self.leaf_on_transmission,dtype=float)
        a,b=self.leaf_start_month,self.leaf_end_month
        leaf_on=(months>=a)&(months<=b) if a<=b else (months>=a)|(months<=b)
        return np.where(leaf_on,self.leaf_on_transmission,self.leaf_off_transmission)

    def ray_interval(self, point, azimuth, bearing=0.):
        """Horizontal near/far distances of ray within the circular footprint."""
        x,y,_=point
        a=np.radians(np.asarray(azimuth,dtype=float)+bearing)
        dx,dy=self.x-x,self.y-y
        along=dx*np.sin(a)+dy*np.cos(a)
        across=dx*np.cos(a)-dy*np.sin(a)
        disc=self.radius**2-across**2
        half=np.sqrt(np.maximum(0,disc))
        near=np.maximum(0,along-half);far=along+half
        hit=(disc>=-1e-12)&(far>1e-8)
        return near,far,hit

    def angular_interval(self, point, azimuth, bearing=0.):
        """Elevation interval (radians) intersecting the finite cylinder.

        Only positive elevation sky rays included. A crown may be overhead
        with clear space below. No separate approximation of the tree trunk.
        """
        near,far,hit=self.ray_interval(point,azimuth,bearing)
        z=point[2]
        if self.top_z<=z:
            return np.zeros_like(near),np.zeros_like(near),np.zeros_like(hit)
        low=np.arctan2(max(0.,self.base_z-z),np.maximum(far,1e-8))
        high=np.arctan2(self.top_z-z,np.maximum(near,1e-12))
        return low,high,hit&(high>low)

    def beam_transmission(self, point, elevation, azimuth, months, bearing=0.):
        lo,hi,valid=self.angular_interval(point,azimuth,bearing)
        e=np.radians(np.asarray(elevation,dtype=float))
        hit=valid&(e>=lo)&(e<=hi)&(e>0)
        return np.where(hit,self.transmission(months),1.)

    def azimuth_edges(self,point,bearing=0.):
        """Additional angular integration boundaries for sub-degree objects."""
        dx,dy=self.x-point[0],self.y-point[1];dist=math.hypot(dx,dy)
        if dist<=self.radius:return []  # footprint surrounds observer
        mid=(math.degrees(math.atan2(dx,dy))-bearing)%360
        width=math.degrees(math.asin(min(1.,self.radius/dist)))
        return [(mid-width)%360,mid,(mid+width)%360]
