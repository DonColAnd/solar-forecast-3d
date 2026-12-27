from dataclasses import replace
import math
import numpy as np
import pandas as pd
import pytest

from custom_components.solar_forecast_3d.electrical import (
    ModuleSpec, InverterSpec, ElectricalSimulator, StringCurve,
    operate, block_voltage, block_mpp, string_summary,
)
from custom_components.solar_forecast_3d.layout import Layout
from custom_components.solar_forecast_3d.module_forecast import compute_layout_forecast
from custom_components.solar_forecast_3d.geo import Site,Horizon

# Deliberately synthetic: these are not Andi's confirmed module datasheet values.
MODULE=dict(model="Illustrative 445 Wp",vmp=32.4,voc=39.6,imp=445/32.4,
            isc=14.4,alpha_isc_pct=.045,beta_voc_pct=-.25,gamma_pmp_pct=-.35,
            cells_series=54,noct_c=45,diode_ideality=1.2,bypass_drop_v=.5,beta_vmp_pct=None)
INVERTER=dict(model="SH8.0RT limits (illustrative loss assumptions)",mppt_count=2,
              start_v=250.,mppt_min_v=200.,mppt_max_v=950.,max_dc_v=1000.,
              rated_min_v=330.,rated_max_v=850.,max_current_a=12.5,max_isc_a=16.,
              max_strings_per_mppt=1,nominal_ac_w=8000.,efficiency_pct=97.9,
              dc_loss_pct=0.,auxiliary_w=0.,start_power_w=0.,stop_power_w=0.,
              efficiency_curve=[],tracker_overrides={})


def mod(id,x,tracker=1,string="s",mode="series",wp=445):
    return dict(id=id,x=x,y=0,z=10,tilt=40,azimuth=132,width=1.1,height=1.8,
          wp=wp,mppt=tracker,string=string,mode=mode)


def make(counts=(7,12), inv=None, module=None, overrides=None, **layout_kw):
    modules=[];x=-40
    for tracker,n in enumerate(counts,1):
        for i in range(n):
            modules.append(mod(f"T{tracker}M{i}",x,tracker));x+=2
    raw=dict(mppt_count=len(counts),modules=modules)
    raw.update(layout_kw)
    if inv is not False:
        raw["electrical"]={"confirmed":True,"default_module":module or MODULE,
            "inverter":{**INVERTER,"mppt_count":len(counts),**(inv or {})},"module_overrides":overrides or {}}
    return Layout.from_dict(raw)


def ivall(layout, short=(31.,34.,2.,2.2), long=None):
    """Exact controlled points: module-level values, split into three groups."""
    result={}
    for m in layout.modules:
        vm,vo,im,isc=long if m.mppt==2 and long else short
        result[m.id]=np.tile([vm/3,vo/3,im,isc,.5],(3,1))
    return result


def test_datasheet_stc_points_temperature_and_low_light():
    s=ModuleSpec.from_dict(MODULE)
    ambient_stc=25-(s.noct_c-20)/800*1000
    iv=s.block_iv(np.full(3,1000.),ambient_stc)
    assert iv[:,0].sum()==pytest.approx(MODULE["vmp"])
    assert iv[:,1].sum()==pytest.approx(MODULE["voc"])
    assert block_mpp(iv).sum()==pytest.approx(445)
    assert s.block_iv(np.full(3,1000.),35)[:,0].sum()<iv[:,0].sum()
    assert s.block_iv(np.full(3,20.),15)[:,1].sum()<iv[:,1].sum()
    assert block_mpp(s.block_iv(np.zeros(3),15)).sum()==0
    hot=s.block_iv(np.full(3,1000.),45);assert np.all(hot[:,1]>hot[:,0])


def test_profile_opt_in_round_trip_and_invalid_data():
    old=make(inv=False)
    assert old.electrical is None and "electrical" not in old.as_json()
    l=make();assert Layout.from_dict(l.as_json())==l
    assert old.geometry_json()==l.geometry_json()
    data=l.as_json();data["electrical"]["confirmed"]=False
    with pytest.raises(ValueError,match="Confirm"):Layout.from_dict(data)
    for inv in ({"mppt_min_v":300,"start_v":250},{"max_current_a":20,"max_isc_a":16},
                {"efficiency_curve":[[10,90],[5,80]]},{"mppt_count":3}):
        with pytest.raises(ValueError):make(inv=inv)
    with pytest.raises(ValueError,match="Vmp × Imp"):make(module={**MODULE,"imp":10})
    with pytest.raises(ValueError,match="unknown module"):make(overrides={"invalid":MODULE})
    data=l.as_json();data["modules"][0]["mode"]="optimizer"
    with pytest.raises(ValueError,match="conventional strings"):Layout.from_dict(data)
    data=l.as_json();data["modules"][0]["string"]="extra"
    with pytest.raises(ValueError,match="too many"):Layout.from_dict(data)
    with pytest.raises(ValueError):ModuleSpec.from_dict({**MODULE,"voc":30})
    with pytest.raises(ValueError):ModuleSpec.from_dict({**MODULE,"alpha_isc_pct":True})
    rows=string_summary(l)
    assert [r["module_count"] for r in rows]==[7,12]
    assert rows[0]["vmp_stc_v"]==pytest.approx(226.8)
    assert rows[0]["mppt_min_margin_v"]==pytest.approx(26.8)
    assert rows[1]["rated_min_margin_v"]>0


def test_start_is_global_and_rated_voltage_is_not_cutoff():
    # 7 × Voc 34 = 238 V: cannot start alone, but MPP 217 V inside working window.
    short=make(counts=(7,));s=ElectricalSimulator(short);iv=ivall(short)
    _,ac,diag,loss=s.step(iv,True)
    assert ac==0 and diag[1]["startup_loss_w"]>0
    assert diag[1]["voltage_loss_w"]==pytest.approx(0)
    # Longer string wakes the inverter; short one can now run below start V.
    both=make();s=ElectricalSimulator(both)
    a,ac,d,loss=s.step(ivall(both),True)
    assert s.on and ac>0 and d[1]["operating_v"]==pytest.approx(217)
    assert d[1]["outside_rated_range"] and d[1]["startup_loss_w"]==0
    # After startup, long side can drop below startup threshold while short
    # side still sustains MPPT operation.
    d2=ivall(both,long=(15.,17.,.2,.22));_,_,d,_=s.step(d2,True)
    assert s.on and d[1]["dc_w"]>0
    s.step(ivall(both,short=(0,0,0,0)),False)
    assert not s.on
    _,_,d,_=s.step(d2,True)
    assert not s.on and d[1]["dc_w"]==0


def test_voltage_window_search_does_not_zero_short_string_just_below_mpp():
    both=make();s=ElectricalSimulator(both)
    _,ac,d,_=s.step(ivall(both,short=(27,32,3,3.3),long=(31,38,3,3.3)),True)
    assert ac>0 and d[1]["below_mppt_min"]
    assert d[1]["operating_v"]>=200 and d[1]["voltage_loss_w"]>0
    _,_,d,_=s.step(ivall(both,short=(20,27,3,3.3),long=(31,38,3,3.3)),True)
    assert d[1]["dc_w"]==0 and d[2]["dc_w"]>0


def test_current_and_voltage_limits_parallel_and_overvoltage():
    both=make(inv={"max_strings_per_mppt":2})
    d=both.as_json();d["modules"]=[mod(f"M{i}",i*2,1,"a" if i<7 else "b") for i in range(14)]
    l=Layout.from_dict(d)
    sim=ElectricalSimulator(l);_,_,diag,loss=sim.step(ivall(l,short=(31,40,9,10)),True)
    assert diag[1]["operating_a"]<=12.5+1e-8
    assert diag[1]["current_loss_w"]>0
    assert diag[1]["isc_rating_exceeded"]
    # Excess open-circuit voltage is not disguised by clamping it to MPPT max.
    bad=ivall(both,short=(110.,160.,2.,2.2),long=(31.,34.,2.,2.2))
    _,_,row,_=ElectricalSimulator(both).step(bad,True)
    assert row[1]["overvoltage"] and row[1]["dc_w"]==0
    assert row[2]["dc_w"]>0


def test_bypass_and_global_peak_search_against_dense_reference():
    l=make(counts=(7,))
    iv=ivall(l,short=(32,40,10,11))
    # heavily shaded substring; if bypassed its voltage contribution vanishes.
    iv[l.modules[0].id][0]=[1.,2.,.05,.06,.5]
    c=StringCurve.build(l.modules,iv)
    p=operate([c]);dense=np.linspace(0,c.voc,20001);w=dense*c.amps(dense)
    assert p.power>=w.max()-1e-6
    assert p.voltage>0 and p.current>0
    a,b=c.contributions(p.voltage,p.current)
    assert b>=1 and abs(sum(a.values())-p.power)<1e-6
    assert all(v>=0 for v in a.values())


def test_conversion_curve_auxiliary_and_ac_cap_explain_losses():
    l=make(inv={"auxiliary_w":30,"dc_loss_pct":2,"nominal_ac_w":800,
                "efficiency_curve":[[0,50],[10,90],[100,98]]})
    sim=ElectricalSimulator(l)
    p,ac,diag,loss=sim.step(ivall(l,short=(31,38,8,9)),True,ac_limit_w=600)
    assert ac==600 and loss["ac_clipping_w"]>0
    assert sum(p.values())==pytest.approx(ac+loss["inverter_conversion_loss_w"]+loss["ac_clipping_w"])
    q=make(inv={"auxiliary_w":30,"start_power_w":40,"stop_power_w":10})
    sim=ElectricalSimulator(q);_,ac,diag,loss=sim.step(ivall(q,short=(31,38,.04,.05)),True)
    assert ac==0 and loss["startup_loss_w"]>0


def test_integrated_forecast_diagnostics_and_conservation():
    site=Site(51.20,6.69,50,10.,1.0)
    l=make(inv={"auxiliary_w":20})
    az=tuple(range(0,360,5));flat=Horizon(az,(0,)*len(az),10,50,1);blocked=Horizon(az,(60,)*len(az),10,50,1)
    horizons={m.id:[flat if m.mppt==1 else blocked]*9 for m in l.modules}
    # Three daylight hours and one night. The backward-within-hour order
    # historically used for weather must not reset start hysteresis.
    w=pd.DataFrame({"direct_normal_irradiance":[0,60,650,800],
        "diffuse_radiation":[0,20,90,120],"shortwave_radiation":[0,40,400,700],
        "temperature_2m":[0,0,5,10]},
        index=pd.DatetimeIndex(["2026-03-21T02:00Z","2026-03-21T08:00Z","2026-03-21T09:00Z","2026-03-21T12:00Z"]))
    f=compute_layout_forecast(site,l,horizons,w,ac_limit_w=3000)
    assert len(f.aggregate)==4 and set(f.trackers)=={1,2}
    assert f.aggregate.wh.iloc[0]==0 and f.aggregate.wh.max()>0
    assert f.aggregate.wh.max()<=3000
    assert np.allclose(f.aggregate.wh,sum(m.wh for m in f.modules.values()))
    assert np.allclose(f.aggregate.wh+f.aggregate.ac_clipping_wh+f.aggregate.inverter_conversion_loss_wh,f.aggregate.dc_delivered_wh)
    assert np.all(f.aggregate.electrical_dc_loss_wh+1e-5>=f.aggregate.mppt_voltage_loss_wh+f.aggregate.mppt_current_loss_wh+f.aggregate.startup_loss_wh)
    assert math.isnan(f.trackers[1].operating_v.iloc[0]) and f.trackers[1].open_circuit_v_max.max()>200
    assert np.allclose(f.aggregate.geometric_dc_loss_wh,f.aggregate.direct_dc_loss_wh+f.aggregate.diffuse_dc_loss_wh)
    assert np.isfinite(f.aggregate.select_dtypes("number")).all().all()
