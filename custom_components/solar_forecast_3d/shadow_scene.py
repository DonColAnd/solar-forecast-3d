"""Read-only, bounded 3D scene and solar beam samples for the dashboard.

The roof/wall shapes are official NRW LoD2 geometry. Their rendered shadows
are a context illustration; the module overlay uses the forecast's actual
stored DSM horizon and confirmed manual obstruction model, not the mesh.
"""
from __future__ import annotations

import base64
from datetime import datetime, time, timedelta, timezone
import math
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import pvlib

from .geo import GeoDataError, projected_site
from .layout import sample_points
from .roofs import BoundedXML, GML, MAX_TILE_BYTES, tile_urls
from .shading import solar_disc_transmission

SCENE_RADIUS = 42.
MAX_FACES = 1800
MAX_VERTICES = 30000
STEP_MINUTES = 5
SURFACES = {"RoofSurface": "roof", "WallSurface": "wall", "GroundSurface": "ground"}


def parse_scene(stream, site, radius=SCENE_RADIUS):
    """Extract exterior LoD2 polygons in the same grid/datum as the modules."""
    x, y, _ = projected_site(site)
    faces = []
    try:
        parser = ET.iterparse(BoundedXML(stream), events=("start", "end"))
        _, root = next(parser)
        if not root.tag.endswith("}CityModel"):
            raise GeoDataError("Expected CityGML CityModel")
        crs_ok = False
        for event, elem in parser:
            if event != "end":
                continue
            local = elem.tag.split("}")[-1]
            if local == "Envelope" and not crs_ok:
                s = str(elem.get("srsName", ""))
                crs_ok = "ETRS89_UTM32" in s or "25832" in s
            if local in SURFACES and "citygml/building/" in elem.tag:
                if not crs_ok:
                    raise GeoDataError("Unsupported LoD2 CRS (expected ETRS89 UTM32)")
                for polygon in elem.iter(f"{{{GML}}}Polygon"):
                    if polygon.find(f"{{{GML}}}interior") is not None:
                        continue
                    p = polygon.find(f"{{{GML}}}exterior/{{{GML}}}LinearRing/{{{GML}}}posList")
                    if p is None or not p.text or p.get("srsDimension", "3") != "3":
                        continue
                    try:
                        a = np.asarray([float(v) for v in p.text.split()]).reshape(-1, 3)
                    except ValueError:
                        continue
                    if not 3 <= len(a) <= 300 or not np.isfinite(a).all():
                        continue
                    if np.allclose(a[0], a[-1], rtol=0, atol=1e-5):
                        a = a[:-1]
                    if len(a) < 3 or (a[:,0].max() < x-radius or a[:,0].min() > x+radius
                                     or a[:,1].max() < y-radius or a[:,1].min() > y+radius):
                        continue
                    a = a.copy()
                    a[:,:2] -= (x,y)
                    # Reject degenerate polygons and implausibly large individual faces.
                    if np.max(np.abs(a[:,:2])) > 150 or np.ptp(a[:,2]) > 120:
                        continue
                    if np.linalg.matrix_rank(a - a[0], tol=1e-5) < 2:
                        continue
                    # Skip non-planar polygons rather than painting invalid surfaces.
                    _, _, vh = np.linalg.svd(a-a[0], full_matrices=False)
                    if np.max(np.abs((a-a[0]) @ vh[-1])) > .3:
                        continue
                    faces.append({"kind": SURFACES[local], "points": a.round(3).tolist()})
                    if len(faces) > MAX_FACES * 8:
                        raise GeoDataError("Excessive local LoD2 detail")
                elem.clear()
            if local == "cityObjectMember":
                root.remove(elem)
        if not crs_ok:
            raise GeoDataError("LoD2 CRS not confirmed")
    except (ET.ParseError, StopIteration) as error:
        raise GeoDataError("Invalid CityGML response") from error
    return faces


def fetch_scene(site):
    faces=[]
    for url in tile_urls(site, SCENE_RADIUS):
        try:
            with urlopen(Request(url, headers={"User-Agent":"SolarForecast3D/0.1"}), timeout=60) as response:
                size=response.headers.get("Content-Length")
                if size and int(size)>MAX_TILE_BYTES:
                    raise GeoDataError("LoD2 tile exceeds download limit")
                faces.extend(parse_scene(response,site))
        except OSError as exc:
            raise GeoDataError("NRW building model unavailable") from exc
    # Prefer faces nearest the layout origin; deduplicate tile overlaps.
    unique = {}
    for f in faces:
        key=(f["kind"],tuple(sorted(tuple(p) for p in f["points"])))
        unique[key]=f
    def dist(f):
        p=np.asarray(f["points"])
        return float(np.linalg.norm(p[:,:2].mean(axis=0)))
    selected=[];vertices=0
    for f in sorted(unique.values(),key=dist):
        if len(selected)>=MAX_FACES or vertices+len(f["points"])>MAX_VERTICES:
            break
        selected.append(f);vertices+=len(f["points"])
    return {"faces":selected,"truncated":len(selected)<len(unique),"radius_m":SCENE_RADIUS,
            "source":"NRW LoD2 (amtliche Dach-, Wand- und Grundflächen)"}


def day_times(local_day, tz, step=STEP_MINUTES):
    """Timeline over the actual civil day (23/24/25 h on DST)."""
    start=datetime.combine(local_day,time.min,tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)
    end=datetime.combine(local_day+timedelta(days=1),time.min,tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)
    return pd.date_range(start,end,freq=f"{step}min",inclusive="left")


def shadow_frames(site, layout, horizons, times, bearing):
    """Compute direct-beam transmission with the exact forecast sampling order.

    Each frame stores one unsigned byte per sample (0—100% transmission),
    packed as base64 per module. Night is null, not 100% shade. A sun behind
    the pane is marked separately from obstruction shade.
    """
    times=pd.DatetimeIndex(times).tz_convert("UTC")
    pos=pvlib.solarposition.get_solarposition(times,site.latitude,site.longitude)
    elevation=pos["apparent_elevation"].to_numpy()
    azimuth=pos["azimuth"].to_numpy()
    daylight=elevation>0
    months=times.month.to_numpy()
    rows=[{"time":t.isoformat(),"azimuth":round(float(a),6),"elevation":round(float(e),6),
           "daylight":bool(up),"modules":{}} for t,a,e,up in zip(times,azimuth,elevation,daylight)]
    for m in layout.modules:
        hh=horizons.get(m.id)
        if not hh or len(hh) not in (9,27):
            continue
        pts=sample_points(m,bearing,len(hh)//3).reshape(-1,3)
        beam=np.stack([solar_disc_transmission(h,elevation,azimuth,months,point=p,
                    obstacles=layout.obstacles,bearing=bearing) for h,p in zip(hh,pts)],axis=1)
        front=pvlib.irradiance.aoi_projection(m.tilt,m.azimuth,90-elevation,azimuth)>0
        values=np.rint(np.clip(beam,0,1)*100).astype(np.uint8)
        shade=(1-beam.mean(axis=1))*100
        coverage=min(h.valid_fraction for h in hh)
        # Representative *recorded* DSM limiting ray, only when it obstructs
        # the sun. Never classify it as a building or tree. The 2° sampled
        # ray may differ from the interpolated live sun direction.
        indices=np.argmin(np.abs((np.asarray(hh[0].azimuth_degrees)[None,:]-azimuth[:,None]+180)%360-180),axis=1)
        same_grid=all(tuple(h.azimuth_degrees)==tuple(hh[0].azimuth_degrees) for h in hh)
        order=sorted(range(len(hh)),key=lambda i:float(np.linalg.norm(pts[i]-[m.x,m.y,m.z])))
        dom=np.stack([h.angle_at(azimuth) for h in hh],axis=1)
        for i,row in enumerate(rows):
            limiter=None
            if daylight[i] and front[i] and same_grid and shade[i]>.01:
                k=int(indices[i])
                for j in order:
                    h=hh[j]
                    if elevation[i]>dom[i,j] or h.limiting_distance_m is None:continue
                    d=float(h.limiting_distance_m[k]);angle=float(h.elevation_degrees[k])
                    if d<=0 or angle<=elevation[i] or angle>=89.9:continue
                    direction=math.radians(h.azimuth_degrees[k]+bearing)
                    px,py,pz=pts[j]
                    limiter={"point":[round(float(px+math.sin(direction)*d),3),round(float(py+math.cos(direction)*d),3),round(float(pz+math.tan(math.radians(angle))*d),3)],
                             "distance_m":round(d,2),"horizon_deg":round(angle,2),"ray_azimuth":h.azimuth_degrees[k],
                             "sample":j}
                    break
            row["modules"][m.id]={"samples":base64.b64encode(values[i]).decode("ascii") if daylight[i] else None,
                "shade":round(float(shade[i]),2) if daylight[i] else None,
                "front":bool(front[i] and daylight[i]),"coverage":round(coverage,3),"limiter":limiter}
    return rows


def minute_track(site, layout, horizons, date, tz, bearing):
    """Transmit only module changes. Every row still has its exact sun position."""
    rows = shadow_frames(site, layout, horizons, day_times(date, tz, 1), bearing)
    previous = {}
    for row in rows:
        current = row.pop("modules")
        row["changes"] = {k: v for k, v in current.items() if previous.get(k) != v}
        previous = current
    return rows
