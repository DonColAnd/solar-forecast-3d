"""Isotropic diffuse-sky integration in the actual tilted module plane.

For azimuth a, elevation e, tilt b and panel azimuth p, the projected
solid-angle weight is max(0, sin(b) cos(a-p) cos(e) + cos(b) sin(e)) cos(e).
Only the sky hemisphere is integrated; ground-reflected irradiance is
handled separately by the forecast. This is not an anisotropic sky model.
"""
from __future__ import annotations
import math
import numpy as np


def sky_view_factor(horizon, tilt, azimuth, *, point=None, obstacles=(), month=1, bearing=0.) -> float:
    """Ratio of transmitted POA sky irradiance to unobstructed isotropic sky.

    Analytic elevation integral, midpoint azimuth quadrature (0.5° with
    additional exact azimuth boundaries for manual obstructions). For a
    horizontal surface and constant horizon h, the factor is cos(h)**2.
    Opaque DEM remains a hard lower elevation cutoff even over a marked tree.
    """
    if not obstacles and max(horizon.elevation_degrees)==0:
        return 1.
    if obstacles and point is None:
        raise ValueError("An observer is required for manual obstacles")
    edges=np.arange(0.,360.5,.5)
    if obstacles:
        extra=[a for obj in obstacles for a in obj.azimuth_edges(point,bearing)]
        edges=np.unique(np.r_[edges,extra])
    a=(edges[1:]+edges[:-1])*.5
    da=np.radians(np.diff(edges))
    beta=math.radians(tilt);b=math.cos(beta)
    A=math.sin(beta)*np.cos(np.radians(a-azimuth))
    # The rear of an inclined module does not collect sky irradiance.
    front=np.where(A<0,np.arctan2(-A,max(0.,b)),0.)
    low=np.maximum(front,np.radians(horizon.angle_at(a)))
    high=np.full_like(low,np.pi/2)

    def primitive(e):
        return b*.5*np.sin(e)**2 + A[:,None]*(e*.5+np.sin(2*e)*.25)

    if not obstacles:
        integral=(primitive(high[:,None])-primitive(low[:,None]))[:,0]
    else:
        # Partition every visible elevation range at the exact cylinder entry
        # and exit elevations. Where canopies overlap, multiply transmission
        # instead of subtracting the same sky view twice.
        intervals=[];bounds=[low,high]
        for obj in obstacles:
            lo,hi,valid=obj.angular_interval(point,a,bearing)
            lo=np.clip(lo,low,high);hi=np.clip(hi,low,high)
            valid &= hi>lo
            lo=np.where(valid,lo,low);hi=np.where(valid,hi,low)
            bounds.extend((lo,hi));intervals.append((lo,hi,float(obj.transmission(month))))
        cuts=np.sort(np.stack(bounds,axis=1),axis=1)
        mid=(cuts[:,:-1]+cuts[:,1:])*.5
        transmission=np.ones_like(mid)
        for lo,hi,t in intervals:
            transmission*=np.where((mid>=lo[:,None])&(mid<hi[:,None]),t,1.)
        integral=np.sum(np.maximum(0,np.diff(primitive(cuts),axis=1))*transmission,axis=1)
    denominator=np.pi*(1+b)*.5
    return float(np.clip(np.dot(np.maximum(0,integral),da)/denominator,0,1))


def beam_transmission(horizon, elevation, azimuth, months, *, point=None, obstacles=(), bearing=0.):
    """Continuous solar angles against interpolated DOM plus exact manual rays."""
    e=np.asarray(elevation,dtype=float)
    result=((e>0)&(e>horizon.angle_at(azimuth))).astype(float)
    if getattr(horizon,'canopy_degrees',None) is not None:
        crown=np.interp(azimuth,horizon.azimuth_degrees,horizon.canopy_degrees,period=360)
        through=np.take([.68,.68,.60,.38,.16,.12,.12,.12,.16,.33,.56,.68],np.asarray(months,dtype=int)-1)
        result*=np.where(e<=crown,through,1.)
    for obj in obstacles:
        result*=obj.beam_transmission(point,e,azimuth,months,bearing)
    return result


def split_geometric_loss(total, beam_missing, sky_missing):
    """Attribute modelled DC loss by lost incident light fractions.

    Cell-temperature effects apply to total DC loss first; proportional
    attribution avoids double-counting or choosing a nonlinear loss order.
    """
    total=np.maximum(0,np.asarray(total,dtype=float))
    beam_missing=np.maximum(0,beam_missing);sky_missing=np.maximum(0,sky_missing)
    light=beam_missing+sky_missing
    direct=np.divide(total*beam_missing,light,out=np.zeros_like(total),where=light>0)
    return direct,np.where(light>0,np.maximum(0,total-direct),0.)


def solar_disc_transmission(horizon, elevation, azimuth, months, **kwargs):
    """Integrate a uniform solar disc with two equal-area annuli.

    Use symmetric pairs so a straight edge bisecting the disc gives 50%.
    Normalize to the visible disc at sunrise/set so the horizon at zero
    does not attenuate the weather provider's irradiance a second time.
    """
    e = np.asarray(elevation, dtype=float)
    a = np.asarray(azimuth, dtype=float)
    # Tangent-plane approximation for NRW solar elevations.
    theta = np.arange(12) * np.pi / 6 + np.pi / 12
    radius = .2666 * np.sqrt(np.where(np.arange(12) % 2, .75, .25))
    el = e[..., None] + radius * np.sin(theta)
    az = a[..., None] + radius * np.cos(theta) / np.maximum(.01, np.cos(np.radians(e[..., None])))
    rays = beam_transmission(horizon, el, az, np.asarray(months)[..., None], **kwargs)
    return np.where(e > 0, rays.sum(axis=-1) / np.maximum(1, (el > 0).sum(axis=-1)), 0.)
