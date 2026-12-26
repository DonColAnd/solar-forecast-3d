"""Conservative, read-only tree/woody canopy suggestions from official NRW data.

This is a candidate detector, not a species classifier or new shading model.
Summer nDOM50 establishes object heights; registered four-band DOP supplies
spectral vegetation evidence. Land-cover GetFeatureInfo optionally adds a
coarse area label (not species, actual leaf state, or an individual tree).
Existing DSM geometry/opacity is never changed by detection.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import io
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
from affine import Affine
from scipy import ndimage
from tifffile import TiffFile

from .const import CRS
from .geo import GeoDataError, NRW_BOUNDS, Site, projected_site, read_surface_grid

NDOM_WCS = "https://www.wcs.nrw.de/geobasis/wcs_nw_ndom"
DOP_WCS = "https://www.wcs.nrw.de/geobasis/wcs_nw_dop"
DGM_WCS = "https://www.wcs.nrw.de/geobasis/wcs_nw_dgm"
LAND_WMS = "https://www.wms.nrw.de/geobasis/wms_nw_landbedeckung"
ATTRIBUTION = (
    "Geobasis NRW · nDOM50, DGM1, DOP RGBI (Datenlizenz Deutschland – Zero 2.0)"
)
LAND_ATTRIBUTION = (
    "Enthält modifizierte Copernicus Sentinel-2 Daten [2023], verarbeitet durch "
    "Geobasis NRW; dl-de/by-2-0 (www.govdata.de/dl-de/by-2-0); " + LAND_WMS
)
HALF_EXTENT_M = 80
PIXEL_M = .5
MAX_TIFF_BYTES = 16 * 1024 * 1024
MAX_CANDIDATES = 40
MAX_CLASS_LOOKUPS = 12
MIN_HEIGHT_M = 2.5
MIN_TREE_HEIGHT_M = 4.
MIN_AREA_M2 = 3.
MIN_NIR = 40.
MIN_INDEX = .18


def bounds_for_site(site: Site):
    x, y, _ = projected_site(site)
    bounds = (math.floor(x-HALF_EXTENT_M), math.floor(y-HALF_EXTENT_M),
              math.ceil(x+HALF_EXTENT_M), math.ceil(y+HALF_EXTENT_M))
    w,s,e,n = bounds
    minx,miny,maxx,maxy = NRW_BOUNDS
    if not (minx <= w < e <= maxx and miny <= s < n <= maxy):
        raise GeoDataError("Vegetation search outside NRW")
    return bounds


def coverage_url(base, layer, bounds, *, scale=None):
    w,s,e,n = bounds
    query = [("SERVICE","WCS"),("VERSION","2.0.1"),("REQUEST","GetCoverage"),
             ("COVERAGEID",layer),("FORMAT","image/tiff"),("GEOTIFF:COMPRESSION","NONE"),
             ("SUBSET",f"x({w},{e})"),("SUBSET",f"y({s},{n})")]
    if scale is not None:
        query.append(("SCALEFACTOR",str(scale)))
    return base + "?" + urlencode(query)


def download(url, limit, content_types, timeout=20):
    req = Request(url, headers={"User-Agent":"SolarForecast3D/0.1"})
    try:
        with urlopen(req, timeout=timeout) as response:
            if response.headers.get_content_type() not in content_types:
                raise GeoDataError("Unexpected vegetation data response")
            data = response.read(limit+1)
    except OSError as exc:
        raise GeoDataError("NRW vegetation data retrieval failed") from exc
    if not data or len(data)>limit:
        raise GeoDataError("Vegetation response empty or too large")
    return data


def read_vegetation_tiff(data: bytes, *, channels: int):
    """Strictly aligned 0.5 m object-height or RGBI GeoTIFF; no GDAL dependency."""
    if channels not in (1,4) or len(data)>MAX_TIFF_BYTES:
        raise GeoDataError("Unexpected vegetation raster")
    try:
        with TiffFile(io.BytesIO(data)) as tf:
            if len(tf.pages)!=1:
                raise GeoDataError("Expected one vegetation raster image")
            p=tf.pages[0]
            if not (0 < p.imagewidth*p.imagelength <= 200_000):
                raise GeoDataError("Vegetation raster exceeds local extent")
            if int(p.compression) not in (1,8,32946) or int(p.predictor)!=1:
                raise GeoDataError("Unsupported vegetation raster encoding")
            tags=p.geotiff_tags or {}
            if tags.get("ProjectedCSTypeGeoKey")!=25832 or tags.get("GTRasterTypeGeoKey")!=1 or 34264 in p.tags:
                raise GeoDataError("Unexpected vegetation raster projection or registration")
            scale=tags.get("ModelPixelScale"); tie=tags.get("ModelTiepoint")
            if not scale or not tie or len(scale)!=3 or len(tie)!=6:
                raise GeoDataError("Missing vegetation raster georeferencing")
            sx,sy,_=scale; i,j,_,mx,my,_=tie
            if not all(math.isfinite(v) for v in (*scale,*tie)) or not(math.isclose(sx,PIXEL_M,abs_tol=1e-6) and math.isclose(sy,PIXEL_M,abs_tol=1e-6)):
                raise GeoDataError("Unexpected vegetation raster pixel resolution")
            transform=Affine(sx,0,mx-i*sx,0,-sy,my+j*sy)
            if channels==1:
                if len(p.shape)!=2 or p.dtype.kind not in "fi" or p.dtype.itemsize>8:
                    raise GeoDataError("Invalid object height raster")
                a=np.asarray(p.asarray(),dtype=float)
                if 42113 in p.tags:
                    nodata=float(p.tags[42113].value)
                    if math.isfinite(nodata):a[a==nodata]=np.nan
                a[~np.isfinite(a)|(a<-10)|(a>100)]=np.nan
            else:
                if p.dtype!=np.dtype('uint8') or p.shape not in ((p.imagelength,p.imagewidth,4),(4,p.imagelength,p.imagewidth)):
                    raise GeoDataError("Expected official four-band RGBI uint8 raster")
                a=p.asarray()
                if p.axes=="SYX":a=np.moveaxis(a,0,-1)
                elif p.axes!="YXS":raise GeoDataError("Unexpected RGBI band order")
                if a.shape!=(p.imagelength,p.imagewidth,4):raise GeoDataError("Invalid RGBI image")
            return a,transform
    except GeoDataError:raise
    except Exception as exc:raise GeoDataError("Unable to decode vegetation GeoTIFF") from exc


def _roof_mask(shape, transform, origin, roofs):
    """Conservative exclusion of known roof footprints; no extrapolated polygons."""
    out=np.zeros(shape,dtype=bool); inv=~transform; ox,oy=origin
    for roof in roofs or ():
        points=getattr(roof,"points",None)
        if points is None and isinstance(roof,dict):points=roof.get("points")
        if not points or len(points)<3:continue
        pts=np.asarray(points,dtype=float)
        if pts.ndim!=2 or pts.shape[1]<2 or not np.isfinite(pts[:,:2]).all():continue
        x=pts[:,0]+ox; y=pts[:,1]+oy
        c,r=inv@(x,y)
        left=max(0,math.floor(c.min())); right=min(shape[1],math.ceil(c.max()))
        top=max(0,math.floor(r.min())); bottom=min(shape[0],math.ceil(r.max()))
        if right<=left or bottom<=top:continue
        cc,rr=np.meshgrid(np.arange(left,right)+.5,np.arange(top,bottom)+.5)
        xx,yy=transform@(cc,rr); inside=np.zeros(cc.shape,dtype=bool)
        prev=len(x)-1
        for k in range(len(x)):
            if y[k]!=y[prev]:
                inside ^= ((y[k]>yy)!=(y[prev]>yy)) & (xx < (x[prev]-x[k])*(yy-y[k])/(y[prev]-y[k])+x[k])
            prev=k
        out[top:bottom,left:right] |= inside
    return out


def _ground_at(ground, x,y):
    if ground is None:return None
    a,tf=ground; c,r=(~tf)@(x,y); c=math.floor(c);r=math.floor(r)
    if not(0<=r<a.shape[0] and 0<=c<a.shape[1]):return None
    v=a[r,c]
    return float(v) if not np.ma.is_masked(v) and np.isfinite(v) and -1000<float(v)<10000 else None


def detect_candidates(heights, rgbi, transform, origin, *, roofs=(), ground=None):
    """Cluster elevated NIR-red contrast into potential canopy regions.

    This is not a calibrated reflectance NDVI probability. Orthophoto digital
    numbers and heights must be registered before processing; connected crowns
    may form one stand, so neither count nor radius is a measured tree count.
    """
    heights=np.asarray(heights,dtype=float); rgbi=np.asarray(rgbi)
    if heights.ndim!=2 or heights.size>200_000 or rgbi.shape!=(*heights.shape,4):raise ValueError("Unaligned vegetation arrays")
    if not math.isclose(transform.a,PIXEL_M,abs_tol=1e-6) or not math.isclose(transform.e,-PIXEL_M,abs_tol=1e-6) or transform.b!=0 or transform.d!=0:
        raise ValueError("Unexpected vegetation grid transform")
    if len(origin)!=2 or not all(math.isfinite(v) for v in origin):raise ValueError("Invalid vegetation origin")
    red=rgbi[:,:,0].astype(float); nir=rgbi[:,:,3].astype(float)
    proxy=(nir-red)/np.maximum(nir+red,1.)
    valid=np.isfinite(heights)&(heights>=MIN_HEIGHT_M)&(heights<=80)&(nir>=MIN_NIR)
    roof_mask=_roof_mask(heights.shape,transform,origin,roofs)
    evidence=valid&(proxy>=MIN_INDEX)&~roof_mask
    # Bridge only a one-cell gap to group connected fragments. Statistics and
    # area use observed evidence, not the artificial closing pixels.
    connected=(evidence|ndimage.binary_closing(evidence,structure=np.ones((3,3),bool)))&~roof_mask
    labels,n=ndimage.label(connected,structure=np.ones((3,3),int)); objects=ndimage.find_objects(labels,max_label=n)
    out=[];ox,oy=origin
    for i,window in enumerate(objects,1):
        if window is None:continue
        mask=(labels[window]==i)&evidence[window]
        rr,cc=np.where(mask); area=len(rr)*PIXEL_M**2
        if area<MIN_AREA_M2:continue
        rr=rr+window[0].start;cc=cc+window[1].start
        z=heights[rr,cc]; p90=float(np.quantile(z,.90)); maxz=float(z.max())
        if p90<MIN_TREE_HEIGHT_M:continue
        wx,wy=transform@(cc+.5,rr+.5);cx=float(wx.mean());cy=float(wy.mean())
        # choose an actually observed representative pixel, never a centroid
        # outside a concave region, for land-cover lookup and ground elevation.
        nearest=int(np.argmin((wx-cx)**2+(wy-cy)**2));rx=float(wx[nearest]);ry=float(wy[nearest]);zg=_ground_at(ground,rx,ry)
        left,right=float(wx.min()-.25-ox),float(wx.max()+.25-ox)
        bottom,top=float(wy.min()-.25-oy),float(wy.max()+.25-oy)
        span=max(right-left,top-bottom)
        # Approximate influence ranking near installation; no claim of actual shading.
        distance=math.hypot(cx-ox,cy-oy); score=p90/max(2.,distance)
        edge=bool(rr.min()==0 or cc.min()==0 or rr.max()==heights.shape[0]-1 or cc.max()==heights.shape[1]-1)
        result={"x":round(cx-ox,2),"y":round(cy-oy,2),
                "sample_x":round(rx-ox,2),"sample_y":round(ry-oy,2),
                "bounds":[round(v,2) for v in (left,bottom,right,top)],
                "evidence_area_m2":round(area,2),"equivalent_radius_m":round(math.sqrt(area/math.pi),2),
                "height_p90_m":round(p90,2),"height_max_m":round(maxz,2),
                "ground_elevation_m":None if zg is None else round(zg,2),
                "top_elevation_estimate_m":None if zg is None else round(zg+p90,2),
                "nir_red_index_median":round(float(np.median(proxy[rr,cc])),3),
                "distance_m":round(distance,2),"touches_extent":edge,
                "region_kind":"canopy_region" if span>15 or area>100 else "possible_single_crown",
                "evidence":"height_and_spectral","leaf_type_hint":"unknown","land_cover":None,
                "manual_confirmation_required":True}
        out.append((score,result))
    out.sort(key=lambda t:(-t[0],t[1]["x"],t[1]["y"]))
    count=len(out)
    selected=[dict(id=f"V{i:02d}",**v) for i,(_,v) in enumerate(out[:MAX_CANDIDATES],1)]
    return selected,count


class _CoverParser(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.bold=False;self.text=[];self.labels=[]
    def handle_starttag(self,tag,attrs):
        if tag=="b":self.bold=True;self.text=[]
    def handle_data(self,data):
        if self.bold:self.text.append(data)
    def handle_endtag(self,tag):
        if tag=="b" and self.bold:
            self.bold=False;self.labels.append(" ".join("".join(self.text).split()))


def parse_cover(html: str):
    parser=_CoverParser();parser.feed(html)
    labels=[s for s in parser.labels if s.startswith("LB_")]
    if len(labels)!=1:return None
    s=labels[0]; folded=s.casefold()
    if folded=="lb_holzigevegetation - bäume, laub":kind="broadleaf_area"
    elif folded=="lb_holzigevegetation - bäume, nadel":kind="needleleaf_area"
    elif folded.startswith("lb_holzigevegetation"):kind="woody_area"
    elif folded.startswith("lb_hochbau") or folded.startswith("lb_tiefbau"):kind="built_area"
    else:kind="other_area"
    return {"kind":kind,"label":s[:100],"scope":"area_class_not_individual_tree","input_sentinel_period":"2023" if "01.01.2023 - 31.12.2023" in html else None}


def land_cover_url(x,y):
    # WMS layer is only displayed at scale >=1:2500; 1 m pixels give ~1:3571.
    d={"SERVICE":"WMS","VERSION":"1.3.0","REQUEST":"GetFeatureInfo","LAYERS":"nw_landbedeckung",
       "QUERY_LAYERS":"nw_landbedeckung","STYLES":"default","CRS":CRS,
       "BBOX":f"{x-50.5:.6f},{y-50.5:.6f},{x+50.5:.6f},{y+50.5:.6f}",
       "WIDTH":101,"HEIGHT":101,"I":50,"J":50,"FORMAT":"image/png","INFO_FORMAT":"text/html","FEATURE_COUNT":1}
    return LAND_WMS+"?"+urlencode(d)


def lookup_land_cover(x,y):
    try:
        data=download(land_cover_url(x,y),64*1024,{"text/html"},timeout=5)
        return parse_cover(data.decode("utf-8",errors="replace"))
    except (GeoDataError,ValueError):return None


def enrich_candidate(candidate, cover):
    candidate["land_cover"]=cover
    if cover is None:return
    kind=cover["kind"]
    if kind in ("broadleaf_area","needleleaf_area","woody_area"):
        candidate["evidence"]="height_spectral_and_land_cover"
        # Broadleaf ≠ necessarily deciduous; needleleaf ≠ necessarily evergreen.
        if kind=="broadleaf_area":candidate["leaf_type_hint"]="deciduous_possible"
        if kind=="needleleaf_area":candidate["leaf_type_hint"]="evergreen_possible"
    elif kind=="built_area":candidate["evidence"]="height_spectral_with_land_cover_conflict"


def fetch_vegetation(site: Site, roofs=()):
    """Bounded explicit user scan; no persistence or automatic forecast writes."""
    bounds=bounds_for_site(site); x,y,_=projected_site(site)
    # Both WCS return a GeoTIFF on the same integer-metres bbox at 0.5 m.
    height,tf=read_vegetation_tiff(download(coverage_url(NDOM_WCS,"nw_ndom",bounds),MAX_TIFF_BYTES,{"image/tiff"}),channels=1)
    rgbi,rgbtf=read_vegetation_tiff(download(coverage_url(DOP_WCS,"nw_dop",bounds,scale=.2),MAX_TIFF_BYTES,{"image/tiff"}),channels=4)
    if not tf.almost_equals(rgbtf,precision=1e-6) or height.shape!=rgbi.shape[:2]:
        raise GeoDataError("nDOM and DOP grids are not aligned")
    w,s,e,n=bounds
    expected=Affine(PIXEL_M,0,w,0,-PIXEL_M,n)
    if not tf.almost_equals(expected,precision=1e-6) or height.shape!=(round((n-s)/PIXEL_M),round((e-w)/PIXEL_M)):
        raise GeoDataError("Vegetation raster extent does not match request")
    try:ground=read_surface_grid(download(coverage_url(DGM_WCS,"nw_dgm",bounds),MAX_TIFF_BYTES,{"image/tiff"}))
    except GeoDataError:ground=None
    candidates,total=detect_candidates(height,rgbi,tf,(x,y),roofs=roofs,ground=ground)
    subset=candidates[:MAX_CLASS_LOOKUPS]
    if subset:
        with ThreadPoolExecutor(max_workers=4) as pool:
            covers=pool.map(lambda c:lookup_land_cover(x+c["sample_x"],y+c["sample_y"]),subset)
            for candidate,cover in zip(subset,covers):enrich_candidate(candidate,cover)
    return {"candidates":candidates,"candidate_regions_total":total,"truncated":total>len(candidates),
            "half_extent_m":HALF_EXTENT_M,"resolution_m":PIXEL_M,"source_attribution":ATTRIBUTION,
            "land_cover_attribution":LAND_ATTRIBUTION,"land_cover_lookups":len(subset),
            "land_cover_hits":sum(c["land_cover"] is not None for c in subset),
            "ground_available":ground is not None,"known_roof_exclusion":bool(roofs),
            "height_source_season":"leaf_on_summer","leaf_off_measurements_available":False,
            "manual_confirmation_required":True}
