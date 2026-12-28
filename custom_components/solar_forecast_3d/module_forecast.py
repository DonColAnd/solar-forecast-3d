"""Per-module direct-beam and isotropic diffuse shade, approximate bypass/string/parallel-MPPT model.

This is an engineering estimate, not a datasheet-validated electrical simulator.
Three effective bypass groups per module, piecewise linear I–V curves and
idealized bounded optimizers. The independent geometrical DC reference is
kept separate from mismatch/converter loss and shared AC clipping.
"""
from __future__ import annotations
from dataclasses import dataclass,field
import math
import numpy as np
import pandas as pd
import pvlib
from .forecast import WEATHER_FIELDS
from .layout import Module,Layout,sample_points
from .geo import Site,projected_site
from .electrical import ElectricalSimulator,block_mpp,string_summary
from .shading import sky_view_factor,solar_disc_transmission,split_geometric_loss

@dataclass
class ModuleForecast:
    aggregate:pd.DataFrame
    modules:dict[str,pd.DataFrame]
    trackers:dict[int,pd.DataFrame]=field(default_factory=dict)
    strings:list[dict]=field(default_factory=list)


def _blocks_iv(m:Module,block_power, amps):
    p=np.asarray(block_power,dtype=float); i=np.asarray(amps,dtype=float)[:,None]
    vm=m.vmp/3;vo=m.voc/3;im=p/vm;isc=im*m.isc_ratio
    # A bypass group drops approximately 0.5V once current exceeds its Isc.
    v=np.where(i<=im,vo-(vo-vm)*i/np.maximum(im,1e-12),vm*(isc-i)/np.maximum(isc-im,1e-12))
    v=np.where(i>isc,-.5,v);v=np.where((im==0)&(i==0),0,v)
    return v.sum(axis=1)


def _module_mpp(m,p):
    im=np.asarray(p)/(m.vmp/3);isc=im*m.isc_ratio
    amps=np.unique(np.r_[0.,im,isc,np.linspace(0,max(isc),64)])
    power=np.maximum(0,amps*_blocks_iv(m,p,amps))
    return min(float(np.max(power)),float(np.sum(p)))


def _string_curve(modules,powers):
    max_i=max(float(np.max(powers[m.id]/(m.vmp/3)*m.isc_ratio)) for m in modules)
    # Idealized optimizer has a conservative nominal output-current limit;
    # model is explicitly not a manufacturer-specific optimiser implementation.
    limits=[m.wp/m.vmp*m.isc_ratio for m in modules if m.mode=="optimizer"]
    if limits:max_i=min(max_i,min(limits))
    breaks=[];opt={}
    for m in modules:
        if m.mode=="optimizer":
            available=.99*_module_mpp(m,powers[m.id]);opt[m.id]=min(available,m.output_limit_w) if m.output_limit_w else available
            breaks.append(opt[m.id]/m.voc)
        else:
            im=powers[m.id]/(m.vmp/3); breaks.extend(im);breaks.extend(im*m.isc_ratio)
    amps=np.unique(np.clip(np.r_[0.,max_i,np.linspace(0,max_i,80),breaks],0,max_i))
    curves=[]
    for m in modules:
        if m.mode=="optimizer":
            v=np.zeros_like(amps)
            if opt[m.id]>0:
                v=np.minimum(m.voc,opt[m.id]/np.maximum(amps,1e-12))
            curves.append(v)
        else:curves.append(_blocks_iv(m,powers[m.id],amps))
    curves=np.stack(curves);voltage=curves.sum(axis=0)
    return amps,voltage,curves


def _at_voltage(curve,volts):
    amps,voltage,_=curve
    # Curves are non-increasing apart from bypass discontinuities; reverse for
    # interpolation on voltage. Above open circuit there is no contribution.
    order=np.argsort(voltage,kind="stable"); vv=voltage[order];ii=amps[order]
    return np.interp(volts,vv,ii,left=amps[-1],right=0.)


def _allocate_string(mods,curve,amp,expected,powers):
    amps,_,curves=curve
    positive=np.array([max(0.,amp*float(np.interp(amp,amps,c))) for c in curves])
    capacity=np.array([float(np.sum(powers[m.id])) for m in mods]);positive=np.minimum(positive,capacity)
    total=positive.sum();target=min(max(0.,expected),total)
    # Bypass diode and shared-operating-point effects are accounted for in the
    # string's deliverable power; allocate nonnegative module contributions.
    return {m.id:float(v*target/total) if total>0 else 0. for m,v in zip(mods,positive)}


def topology_dc(layout:Layout,powers:dict[str,np.ndarray],groups=None):
    """Approximate DC contribution at common operating points per MPPT."""
    if groups is None:
        groups={}
        for m in layout.modules:groups.setdefault(m.mppt,{}).setdefault(m.string,[]).append(m)
    out={m.id:0. for m in layout.modules}
    for strings in groups.values():
        if sum(len(items) for items in strings.values())==1:
            m=next(iter(strings.values()))[0]
            if m.mode=="micro":
                p=_module_mpp(m,powers[m.id]);out[m.id]=min(p,m.output_limit_w) if m.output_limit_w else p
                continue
        mods=list(strings.values());curves=[_string_curve(ms,powers) for ms in mods]
        if len(curves)==1:
            i,v,_=curves[0];w=np.maximum(0,i*v);k=int(np.argmax(w));out.update(_allocate_string(mods[0],curves[0],i[k],w[k],powers));continue
        # All parallel strings on one tracker must operate at shared voltage.
        voltages=np.unique(np.maximum(0,np.concatenate([c[1] for c in curves]+[np.linspace(0,max(c[1][0] for c in curves),100)])))
        currents=np.stack([_at_voltage(c,voltages) for c in curves]);k=int(np.argmax(voltages*currents.sum(axis=0)));v=voltages[k]
        for ms,c,i in zip(mods,curves,currents[:,k]):out.update(_allocate_string(ms,c,i,v*i,powers))
    return out


def compute_layout_forecast(site:Site,layout:Layout,horizons,weather:pd.DataFrame,ac_limit_w=None,derate=.9,sky_cache=None)->ModuleForecast:
    if weather.empty or not weather.index.is_unique or not weather.index.is_monotonic_increasing or weather.index.tz is None:raise ValueError("Invalid weather index")
    inp=weather.loc[:,list(WEATHER_FIELDS)].to_numpy(dtype=float)
    if not np.isfinite(inp).all():raise ValueError("Invalid weather values")
    ends=weather.index.tz_convert("UTC");ns=ends.to_numpy(dtype="datetime64[ns]").astype("int64")[:,None]
    offsets=pd.to_timedelta(np.arange(2.5,60,5),unit="min").to_numpy(dtype="timedelta64[ns]").astype("int64")
    times=pd.to_datetime((ns-offsets[None,:]).ravel(),utc=True);pos=pvlib.solarposition.get_solarposition(times,site.latitude,site.longitude)
    elev=pos["apparent_elevation"].to_numpy();az=pos["azimuth"].to_numpy();up=elev>0
    dni,dhi,ghi=(np.maximum(0,np.repeat(inp[:,i],12)) for i in range(3));temp=np.repeat(inp[:,3],12)
    blocks={};base={};geom={};shades={};sky_factors={};direct_losses={};diffuse_losses={}
    detailed=layout.electrical is not None
    iv={};full_iv={}
    months=times.month.to_numpy();unique_months=np.unique(months)
    # Optional entry-local cache belongs to one fixed layout/horizon identity.
    # Reuse per-group sky integration on subsequent weather refreshes.
    sky_cache={} if sky_cache is None else sky_cache
    bearing=projected_site(site)[2] if layout.obstacles else 0.
    for m in layout.modules:
        hh=horizons[m.id]
        if len(hh) not in (9,27):raise ValueError("Invalid module horizon sample count")
        points_per_group=len(hh)//3
        points=sample_points(m,bearing,points_per_group).reshape(-1,3) if layout.obstacles else [None]*len(hh)
        sun=np.stack([solar_disc_transmission(h,elev,az,months,point=p,obstacles=layout.obstacles,bearing=bearing)
                      for h,p in zip(hh,points)],axis=1).reshape(-1,3,points_per_group)
        ratio=sun.mean(axis=2);shade=1-sun.mean(axis=(1,2));shades[m.id]=np.where(up,shade,np.nan)
        # One sky factor per sample per relevant calendar month, then equal-area
        # averaging by electrical substring. Without manual objects, invariant.
        sky_ratio=np.zeros((len(times),3))
        for mo in unique_months if layout.obstacles else unique_months[:1]:
            key=(m.id,int(mo) if layout.obstacles else 0)
            sky=sky_cache.get(key)
            if sky is None:
                sky=np.array([sky_view_factor(h,m.tilt,m.azimuth,point=p,obstacles=layout.obstacles,month=int(mo),bearing=bearing)
                              for h,p in zip(hh,points)]).reshape(3,points_per_group).mean(axis=1)
                sky_cache[key]=sky
            if layout.obstacles:sky_ratio[months==mo]=sky
            else:sky_ratio[:]=sky
        sky_factors[m.id]=sky_ratio.mean(axis=1)*100
        cos_aoi=np.maximum(0,pvlib.irradiance.aoi_projection(m.tilt,m.azimuth,pos["apparent_zenith"].to_numpy(),az))
        tilt=math.radians(m.tilt)
        beam=np.where(up,dni*cos_aoi,0.)
        sky=np.where(up,dhi*(1+math.cos(tilt))/2,0.)
        ground=np.where(up,ghi*.2*(1-math.cos(tilt))/2,0.)
        full=beam+sky+ground
        partial=beam[:,None]*ratio+sky[:,None]*sky_ratio+ground[:,None]
        def dc(poa,wp,air):return wp*poa/1000*np.maximum(0,1-.004*(air+(45-20)/800*poa-25))
        if detailed:
            spec=layout.electrical.module(m.id)
            iv[m.id]=spec.block_iv(partial,temp[:,None])
            full_iv[m.id]=spec.block_iv(np.repeat(full[:,None],3,axis=1),temp[:,None])
            base[m.id]=block_mpp(full_iv[m.id]).sum(axis=1)
            blocks[m.id]=block_mpp(iv[m.id])
        else:
            base[m.id]=dc(full,m.wp,temp)
            blocks[m.id]=dc(partial,m.wp/3,temp[:,None])
        geom[m.id]=blocks[m.id].sum(axis=1)
        direct,diffuse=split_geometric_loss(base[m.id][:,None]/3-blocks[m.id],beam[:,None]*(1-ratio),sky[:,None]*(1-sky_ratio))
        direct_losses[m.id]=direct.sum(axis=1);diffuse_losses[m.id]=diffuse.sum(axis=1)
    groups={}
    for m in layout.modules:groups.setdefault(m.mppt,{}).setdefault(m.string,[]).append(m)
    dc={m.id:np.zeros(len(times)) for m in layout.modules}
    tracker_samples={};loss_samples={};trackers={}
    baseline_dc=None
    if detailed:
        # Weather intervals have descending five-minute midpoints within each
        # hour. Hysteresis must run in UTC chronological order, not row order.
        solver=ElectricalSimulator(layout);unshaded_solver=ElectricalSimulator(layout)
        ac=np.zeros(len(times));baseline=np.zeros(len(times))
        baseline_dc={m.id:np.zeros(len(times)) for m in layout.modules}
        for t in np.argsort(times.asi8):
            if not up[t]:
                solver.on=False;unshaded_solver.on=False;continue
            actual,ac[t],diagnostics,loss=solver.step({k:v[t] for k,v in iv.items()},True,ac_limit_w)
            ideal,baseline[t],_,_=unshaded_solver.step({k:v[t] for k,v in full_iv.items()},True,ac_limit_w)
            for k,v in actual.items():dc[k][t]=v
            for k,v in ideal.items():baseline_dc[k][t]=v
            for k,values in diagnostics.items():
                sample=tracker_samples.setdefault(k,{})
                for field,value in values.items():
                    # Voltage averages use only operating/illuminated samples.
                    fill=np.nan if field in ("operating_v","unconstrained_mpp_v") else 0.
                    sample.setdefault(field,np.full(len(times),fill))[t]=value
            for k,v in loss.items():loss_samples.setdefault(k,np.zeros(len(times)))[t]=v
        raw=sum(dc.values());ref=sum(baseline_dc.values())
    else:
        for t in range(len(times)):
            if not up[t]:continue
            powers={m.id:blocks[m.id][t] for m in layout.modules};actual=topology_dc(layout,powers,groups)
            for k,v in actual.items():dc[k][t]=min(v,geom[k][t])
        raw=sum(dc.values());ref=sum(base.values());ac=raw*derate;baseline=ref*derate
        if ac_limit_w is not None:ac=np.minimum(ac,ac_limit_w);baseline=np.minimum(baseline,ac_limit_w)
    idx=ends-pd.Timedelta(hours=1);md={};mean=lambda v:np.asarray(v).reshape(-1,12).mean(axis=1)
    for m in layout.modules:
        k=m.id;power=np.divide(dc[k],raw,out=np.zeros_like(raw),where=raw>0)*ac
        baseline_contribution=baseline_dc[k] if detailed else base[k]
        baseline_k=np.divide(baseline_contribution,ref,out=np.zeros_like(ref),where=ref>0)*baseline
        s=shades[k].reshape(-1,12);n=np.isfinite(s).sum(axis=1)
        shade=np.divide(np.nansum(s,axis=1)*100,n,out=np.full(len(n),np.nan),where=n>0)
        md[k]=pd.DataFrame({"wh":mean(power),"unshaded_wh":mean(baseline_k),
            "geometric_dc_loss_wh":mean(direct_losses[k]+diffuse_losses[k]),
            "direct_dc_loss_wh":mean(direct_losses[k]),"diffuse_dc_loss_wh":mean(diffuse_losses[k]),
            "electrical_dc_loss_wh":mean(np.maximum(0,geom[k]-dc[k])),"shade_pct":shade,
            "sky_view_pct":mean(sky_factors[k])},index=idx)
    solar_mid=pvlib.solarposition.get_solarposition(ends-pd.Timedelta(minutes=30),site.latitude,site.longitude)
    agg=pd.DataFrame({"wh":mean(ac),"unshaded_wh":mean(baseline),"shading_loss_wh":mean(np.maximum(0,baseline-ac)),
        "geometric_dc_loss_wh":mean(sum(direct_losses[k]+diffuse_losses[k] for k in dc)),
        "direct_dc_loss_wh":mean(sum(direct_losses.values())),"diffuse_dc_loss_wh":mean(sum(diffuse_losses.values())),
        "electrical_dc_loss_wh":mean(sum(np.maximum(0,geom[k]-dc[k]) for k in dc)),
        "ac_clipping_wh":mean(loss_samples.get("ac_clipping_w",np.zeros(len(times)))) if detailed else mean(np.maximum(0,raw*derate-ac)),
        "solar_azimuth_deg":solar_mid["azimuth"].to_numpy(),"solar_elevation_deg":solar_mid["apparent_elevation"].to_numpy()},index=idx)
    if detailed:
        for key in ("mppt_voltage_loss","mppt_current_loss","startup_loss","inverter_conversion_loss"):
            agg[key+"_wh"]=mean(loss_samples.get(key+"_w",np.zeros(len(times))))
        agg["inverter_on_fraction"]=mean(loss_samples.get("inverter_on",np.zeros(len(times))))
        agg["dc_delivered_wh"]=mean(raw)
        for tracker in groups:
            samples=tracker_samples.get(tracker,{})
            data={}
            for fld in ("operating_v","unconstrained_mpp_v","operating_a","open_circuit_v","isc_a","available_dc_w","dc_w",
                        "voltage_loss_w","current_loss_w","startup_loss_w","bypassed_groups","below_mppt_min",
                        "outside_rated_range","overvoltage","isc_rating_exceeded"):
                v=samples.get(fld,np.full(len(times),np.nan if fld in ("operating_v","unconstrained_mpp_v") else 0.))
                if fld in ("operating_v","unconstrained_mpp_v"):
                    grid=v.reshape(-1,12);n=np.isfinite(grid).sum(axis=1)
                    data[fld]=np.divide(np.nansum(grid,axis=1),n,out=np.full(len(n),np.nan),where=n>0)
                elif fld in ("open_circuit_v","isc_a"):
                    data[fld+"_max"]=v.reshape(-1,12).max(axis=1)
                elif fld.endswith("_w"):
                    data[fld+"h"]=mean(v)
                else:data[fld]=mean(v)
            trackers[tracker]=pd.DataFrame(data,index=idx)
        return ModuleForecast(agg,md,trackers,string_summary(layout))
    return ModuleForecast(agg,md)
