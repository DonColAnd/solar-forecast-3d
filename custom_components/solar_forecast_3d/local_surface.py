"""One local surface for the map and direct-beam forecast (UTM32, metres)."""
from functools import lru_cache
import base64
import numpy as np
from affine import Affine
from scipy import ndimage as ndi
from .geo import projected_site, GeoDataError, read_surface_grid
from .vegetation import (coverage_url,download,NDOM_WCS,DGM_WCS,DOP_WCS,
    MAX_TIFF_BYTES,read_vegetation_tiff,bounds_for_site,_roof_mask)

R=40
S=8

def pack(a):
    return base64.b64encode(a.tobytes()).decode("ascii")

def surface(site,faces,ndom,dgm,dop):
    x,y,b=projected_site(site)
    h,t=read_vegetation_tiff(ndom,channels=1)
    rgb,u=read_vegetation_tiff(dop,channels=4)
    ground,g=read_surface_grid(dgm)
    if t!=u or h.shape!=rgb.shape[:2]:raise GeoDataError("Unaligned vegetation layers")
    roofs=[f for f in faces if f['kind']=='roof']
    if not roofs:raise GeoDataError("Missing roof geometry")
    # Keep measured heights only. Use spectral evidence for the entire connected
    # stand, including partly bare pixels, not just its sunlit green edges.
    excluded=ndi.binary_dilation(_roof_mask(h.shape,t,(x,y),roofs),iterations=2)
    red,nir=rgb[:,:,0].astype(float),rgb[:,:,3].astype(float)
    green=(nir-red>.18*(nir+red))&(nir>=40)
    obj=(h>=2.5)&~excluded
    labels,n=ndi.label(obj,np.ones((3,3)))
    count=np.bincount(labels.ravel(),minlength=n+1)
    votes=np.bincount(labels[green],minlength=n+1)
    tree=(count>=12)&(votes>=3)&(votes>=count*.08)
    tree[0]=False
    canopy=np.where(tree[labels],h,0)
    # DGM1 and nDOM50 retain native sampling. Only LoD2 planes are evaluated
    # at 12.5 cm intervals. No roof or canopy outside its measured footprint.
    dim=2*R*S
    a=(np.arange(dim)+.5)/S-R
    def sample(grid,tf):
        c,r=(~tf)@(x+a,y-a)
        if c.min()<0 or r.min()<0 or c.max()>=grid.shape[1] or r.max()>=grid.shape[0]:
            raise GeoDataError('Site outside raster')
        return grid[np.ix_(r.astype(int),c.astype(int))]
    heights=sample(h,t)
    if not np.isfinite(heights).all():raise GeoDataError('Incomplete object-height coverage')
    ground=sample(ground,g)
    if np.ma.count_masked(ground) or not np.isfinite(ground).all():raise GeoDataError("Missing terrain")
    ground=np.asarray(ground,dtype=float)
    z=ground.copy()
    tf=Affine(1/S,0,-R,0,-1/S,R)
    outlines=[]
    known_roof=np.zeros(z.shape,dtype=bool)
    for f in roofs:
        p=np.array(f['points'])
        if np.any(p[:,:2].max(0)<-R) or np.any(p[:,:2].min(0)>R):continue
        X=np.c_[p[:,:2],np.ones(len(p))]
        coef,_,rank,_=np.linalg.lstsq(X,p[:,2],rcond=None)
        if rank<3 or np.max(abs(X@coef-p[:,2]))>.35:continue
        i,j=np.where(_roof_mask(z.shape,tf,(0,0),[f]))
        known_roof[i,j]=True
        z[i,j]=np.maximum(z[i,j],coef[0]*a[j]-coef[1]*a[i]+coef[2])
        outlines.append(f['points'])
    if not outlines:raise GeoDataError("No usable roof planes")
    tops=sample(canopy,t)
    # Unknown above-ground objects must remain opaque. A building or small
    # obstacle not represented in LoD2 cannot simply disappear.
    measured=ground+np.maximum(0,heights)
    z=np.where((tops<=0)&~known_roof,np.maximum(z,measured),z)
    # Preserve substantial above-roof structures without copying the
    # coarse height steps along the entire sloping roof.
    z=np.where(known_roof&(measured>z+2),measured,z)
    base=int(ground.min())
    solid=np.rint((z-base)*100)
    if solid.min()<0 or solid.max()>65534:raise GeoDataError("Surface outside encoding range")
    height=np.rint(tops*10).astype('<u2')
    packet=dict(n=dim,scale=S,base=base,solid=pack(solid.astype('<u2')),
                canopy=pack(height[::4,::4]),roofs=outlines)
    # Raster edges depend on the exact sub-metre offset. Carry the true
    # start of the first native 50 cm cell for the client.
    rows=np.r_[0,np.flatnonzero(np.diff(np.floor(((~t)@(x+a,y-a))[1])))+1]
    cols=np.r_[0,np.flatnonzero(np.diff(np.floor(((~t)@(x+a,y-a))[0])))+1]
    packet.update(canopy=pack(height[np.ix_(rows,cols)]),rows=rows.tolist(),cols=cols.tolist())
    return packet,solid/100+base,np.where(height>0,ground+height/10,0)

@lru_cache(maxsize=3)
def load(site):
    from .shadow_scene import fetch_scene
    scene=fetch_scene(site)
    if scene['truncated']:raise GeoDataError("Incomplete LoD2 neighbourhood")
    bounds=bounds_for_site(site)
    def get(url,key,scale=None):
        return download(coverage_url(url,key,bounds,scale=scale),MAX_TIFF_BYTES,{'image/tiff'},timeout=45)
    return surface(site,scene['faces'],get(NDOM_WCS,'nw_ndom'),get(DGM_WCS,'nw_dgm'),get(DOP_WCS,'nw_dop',.2))

def local_profile(h,local,px,py,pz,bearing,radius,obstacles):
    from dataclasses import replace
    _,z,trees=local
    angles=np.radians(np.array(h.azimuth_degrees)+bearing)
    d=np.arange(.20,min(radius,2.84*R),1/S)
    x=px+np.sin(angles[:,None])*d
    y=py+np.cos(angles[:,None])*d
    valid=(abs(x)<R)&(abs(y)<R)
    r=np.where(valid,((R-y)*S).astype(int),0)
    c=np.where(valid,((x+R)*S).astype(int),0)
    def profile(grid,offset,manual=False):
        vals=grid[r,c]
        if manual:
            for o in obstacles:
                if o.kind!='solid':vals=np.where((x-o.x)**2+(y-o.y)**2<=o.radius**2,0,vals)
        slope=np.where(valid,(vals-pz-offset)/d,-1)
        k=slope.argmax(axis=1)
        return np.maximum(0,np.degrees(np.arctan(slope[np.arange(len(k)),k]))),d[k]
    wall,dist=profile(z,.09)
    crown,_=profile(trees,0,True)
    prior=np.asarray(h.elevation_degrees)
    return replace(h,elevation_degrees=tuple(np.maximum(wall,prior).tolist()),
        limiting_distance_m=tuple(np.where(wall>prior,dist,h.limiting_distance_m).tolist()),
        canopy_degrees=tuple(crown.tolist()),source="NRW LoD2 + nDOM50 / DGM1 + DOM1")
