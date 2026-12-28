from datetime import datetime, timezone
from dataclasses import replace
import json

import pandas as pd
import pytest
from custom_components.solar_forecast_3d.learning import (
    Forecast, Observation, Sample, LearningArchive, integrate_counter, infer,
    forecast_rows, RETENTION_DAYS
)
from custom_components.solar_forecast_3d.geo import Site

H=3600
DAY=24*H
START=int(datetime(2026,1,1,12,tzinfo=timezone.utc).timestamp())


def row(day=0, angle=180, elevation=25, ratio=.5, weather=None, measured=False):
    ts=START+day*DAY
    f=Forecast(ts,ts-3600,1000,1200,angle,elevation,700,100,400,.75,False)
    if weather:f=replace(f,**weather)
    return Observation(f,1000*ratio,400 if measured else None,"valid")


def query(**kw):
    return replace(row(12).forecast,**kw)


def cohort(n=6,measured=False):
    return [row(i,ratio=.50,measured=measured) for i in range(n)]+[
        row(i,angle=205,ratio=.97,measured=measured) for i in range(n)]


def test_repeated_directional_dip_vs_neighbor_angles_and_no_clock_dependency():
    samples=cohort()
    # Test identical sun geometry at a different wall clock and date; angle
    # matching must not be keyed on hour, even with DST/seasonal shift.
    f=query(start=START+12*DAY+3*H,issued=START+12*DAY+2*H)
    pred=infer(f,samples,3000)
    assert pred.classification=="suspected_additional_directional_shading"
    assert pred.confidence=="low" and pred.days==6 and .70<=pred.factor<1
    assert infer(query(azimuth=205),samples,3000).factor==1


def test_measured_irradiance_allows_earlier_but_bounded_correction():
    pred=infer(query(),cohort(4,True),3000,True)
    assert pred.classification=="suspected_additional_directional_shading"
    assert pred.confidence=="moderate" and pred.measured_irradiance_days==4
    assert .55<=pred.factor<.9


def test_cloudy_forecast_and_actual_cloud_outliers_excluded():
    samples=cohort(4,True)
    # Forecast meteorology itself says cloudy, or actual global irradiance is
    # far lower than forecast. Neither should teach directional shade.
    cloudy=[row(i,ratio=.15,weather={"beam_share":.25,"dni":100},measured=True) for i in range(5,9)]
    actual_clouds=[replace(row(i,ratio=.20,measured=True),local_ghi=180) for i in range(8,11)]
    assert infer(query(),samples+cloudy+actual_clouds,3000,True).days==4
    assert infer(query(beam_share=.20),samples,3000,True).factor==1
    assert infer(query(clipped=True),samples,3000,True).factor==1


def test_no_neighbor_or_insufficient_independent_days_no_correction():
    local=[row(i,ratio=.5) for i in range(10)]
    assert infer(query(),local,3000).classification=="repeatable_performance_deficit_not_localized"
    assert infer(query(),local,3000).factor==1
    duplicated=[row() for _ in range(50)]+[row(angle=205,ratio=.99) for _ in range(50)]
    assert infer(query(),duplicated,3000).days==1
    assert infer(query(),duplicated,3000).factor==1
    assert infer(query(),cohort(3,True),3000,True).factor==1


def test_sensor_missing_reset_outage_curtailment_clipping_and_future_no_training():
    samples=cohort(4,True)
    rejected=[
        replace(row(5,measured=True),reason="excluded"),
        replace(row(6,measured=True),reason="missing_boundary",actual_wh=None),
        replace(row(7,measured=True),actual_wh=0.),
        row(8,measured=True,weather={"clipped":True}),
        row(14,measured=True),
        row(9,measured=False),
    ]
    assert infer(query(),samples+rejected,3000,True).days==4
    assert infer(query(wh=5.),samples,3000,True).factor==1


def test_variable_or_global_loss_not_inferred_shade():
    variable=[row(i,ratio=(.97 if i%2 else .5)) for i in range(8)]+cohort(8)[8:]
    assert infer(query(),variable,3000).factor==1
    global_loss=[row(i,ratio=.5) for i in range(8)]+[row(i,angle=205,ratio=.51) for i in range(8)]
    assert infer(query(),global_loss,3000).classification=="repeatable_performance_deficit_not_localized"
    assert infer(query(),global_loss,3000).factor==1


def meter_samples():
    return [Sample(START+t,10000+750*(t+60)/H,400,False) for t in range(-60,H+61,60)]


def test_precise_hour_matching_and_sensor_coverage():
    samples=meter_samples()
    actual,ghi,quality=integrate_counter(samples,START,2000,True)
    assert quality=="valid" and actual==pytest.approx(750) and ghi==pytest.approx(400)
    assert integrate_counter(samples[2:],START,2000)[2]=="missing_boundary"
    assert integrate_counter(samples[:5]+samples[9:],START,2000)[2]=="sample_gap"
    assert integrate_counter([replace(s,counter_wh=0) if i==30 else s for i,s in enumerate(samples)],START,2000)[2]=="counter_reset"
    assert integrate_counter([replace(s,counter_wh=None) if i==30 else s for i,s in enumerate(samples)],START,2000)[2]=="invalid_counter"
    assert integrate_counter([replace(s,excluded=True) if i==30 else s for i,s in enumerate(samples)],START,2000)[2]=="excluded"
    assert integrate_counter(samples,START,100)[2]=="implausible_energy"
    assert integrate_counter([replace(s,ghi=None) if i==30 else s for i,s in enumerate(samples)],START,2000,True)[2]=="missing_irradiance"


def test_archive_is_frozen_before_observation_and_restart_round_trip():
    arc=LearningArchive()
    f=row().forecast
    arc.archive([f],f.issued)
    arc.archive([replace(f,wh=100,issued=f.start-600)],f.start-600)
    arc.archive([replace(f,start=f.start-H,issued=f.start-2*H)],f.start+1)
    assert len(arc.pending)==1 and arc.pending[f.start].wh==1000
    restored=LearningArchive.from_json(json.loads(json.dumps(arc.as_json())))
    assert restored.pending==arc.pending
    for s in meter_samples():restored.sample(s)
    restored.finalize(START+H+660,2000,True)
    assert not restored.pending and len(restored.observations)==1
    assert restored.observations[0].actual_wh==pytest.approx(750)
    assert restored.observations[0].forecast.wh==1000
    restored.finalize(START+H+800,2000,True)
    assert len(restored.observations)==1
    roundtrip=LearningArchive.from_json(json.loads(json.dumps(restored.as_json())))
    assert roundtrip.observations==restored.observations
    roundtrip.prune(START+(RETENTION_DAYS+1)*DAY)
    assert not roundtrip.observations and not roundtrip.samples


def test_weather_alignment_utc_and_dst():
    starts=pd.date_range("2026-10-25T00:00:00Z",periods=3,freq="h")
    weather=pd.DataFrame({"direct_normal_irradiance":[100,200,300],"diffuse_radiation":[20,30,40],
                          "shortwave_radiation":[100,200,300],"temperature_2m":[5,5,5]},index=starts+pd.Timedelta(hours=1))
    physical=pd.DataFrame({"wh":[50,100,200],"unshaded_wh":[75,125,250]},index=starts)
    rows=forecast_rows(physical,weather,Site(51.2,6.69,150,50,1),250,starts[0].timestamp()-1800)
    assert [r.dni for r in rows]==[100,200,300]
    assert [r.start for r in rows]==[int(t.timestamp()) for t in starts]
    assert [r.wh for r in rows]==[50,100,200]
    # The first two intervals are both 02:00 local across the DST fall-back.
    assert starts.tz_convert("Europe/Berlin")[0].hour==starts.tz_convert("Europe/Berlin")[1].hour==2


def test_season_partition_and_evidence_only_leaf_on_hypothesis():
    # Identical angle/weather but distinguish likely leaf-on/off periods.
    winter=cohort(4,True)
    summer=[]
    for i in range(4):
        for angle,ratio in ((180,.90),(205,.98)):
            o=row(i,angle,ratio=ratio,measured=True)
            ts=int(datetime(2025,8,1+i,12,tzinfo=timezone.utc).timestamp())
            summer.append(replace(o,forecast=replace(o.forecast,start=ts,issued=ts-H)))
    winter_query=query()
    p=infer(winter_query,winter+summer,3000,True)
    assert p.days==4 and p.other_season_days==4 and p.season=="likely_leaf_off"
    assert p.factor<1 and p.seasonal_hypothesis=="no_leaf_on_specific_deficit"
    # Now summer deficits stronger than winter, with independent matched
    # clear-sky evidence. No claim of actual trees or species.
    summer=[replace(o,actual_wh=500.) if o.forecast.azimuth==180 else o for o in summer]
    winter=[replace(o,actual_wh=950.) if o.forecast.azimuth==180 else o for o in winter]
    p=infer(winter_query,winter+summer,3000,True)
    assert p.factor==1 and p.seasonal_hypothesis=="stronger_residual_in_likely_leaf_on_period"
    p=infer(winter_query,[replace(o,local_ghi=None) for o in winter+summer],3000)
    assert p.seasonal_hypothesis=="insufficient_cross_season_evidence"


def test_delayed_meter_report_timestamp_not_poll_time():
    # Physical meter reports every five minutes with a two-minute phase.
    samples=[]
    for t in range(-60,H+661,60):
        report=(t-120)//300*300+120
        samples.append(Sample(START+t,10000+750*report/H,400,False,START+report,START+report))
    actual,ghi,quality=integrate_counter(samples,START,2000,True)
    assert quality=="valid" and actual==pytest.approx(750) and ghi==pytest.approx(400)
    # Ending before the first true report after the boundary isn't complete.
    assert integrate_counter([s for s in samples if s.ts<=START+H],START,2000)[2]=="missing_boundary"


def test_shared_weather_bias_and_separate_local_shade():
    from custom_components.solar_forecast_3d.learning import shared_pairs, infer_shared_weather, local_observations
    own,peer=[],[]
    for i in range(8):
        for h,az in enumerate((130,180,220)):
            a=row(i,angle=az,ratio=.60)
            a=replace(a,forecast=replace(a.forecast,start=a.forecast.start+h*H,issued=a.forecast.issued+h*H))
            own.append(a)
            peer.append(replace(a,actual_wh=620))
    pairs=shared_pairs(own,[(3000,peer,100.)],3000,query().issued)
    assert len(pairs)==24 and all(p[0]=="shared" for p in pairs.values())
    assert local_observations(own,pairs,True)==[]
    w=infer_shared_weather(query(),own,pairs,3000)
    assert w.classification=="persistent_common_weather_or_system_bias"
    assert .85<=w.factor<1 and w.days==8 and w.confidence=="low"
    # Local direction-specific deficit with independent normally performing peer.
    local=cohort()
    # cohort has duplicate hour timestamps for neighboring angles; use
    # unique neighboring hour timestamps for genuine alignment.
    local=[replace(x,forecast=replace(x.forecast,start=x.forecast.start+H,issued=x.forecast.issued+H)) if x.forecast.azimuth==205 else x for x in local]
    pairs=shared_pairs(local,[(3000,[replace(x,actual_wh=970) for x in local],100.)],3000,query().issued)
    assert infer(query(),local_observations(local,pairs,True),3000).factor<1
    assert infer_shared_weather(query(),local,pairs,3000).factor==1


def test_shared_weather_quantization_causality_and_local_ghi_veto():
    from custom_components.solar_forecast_3d.learning import shared_pairs, local_observations
    a=row()
    b=replace(a,actual_wh=500)
    now=query().issued
    assert shared_pairs([a],[(1500,[b],100.)],3000,now)[a.forecast.start][0]=="shared"
    coarse=replace(b,forecast=replace(b.forecast,wh=200),actual_wh=100)
    assert shared_pairs([a],[(1500,[coarse],100.)],3000,now)=={}
    assert shared_pairs([a],[(1500,[b],100.)],3000,a.forecast.start+H)=={}
    assert shared_pairs([a],[(1500,[replace(b,forecast=replace(b.forecast,start=b.forecast.start+H))],100.)],3000,now)=={}
    assert shared_pairs([replace(a,local_ghi=400)],[(1500,[b],100.)],3000,now)[a.forecast.start][0]=="ambiguous"
    assert local_observations([a],{},True)==[]
    assert local_observations([a],{},False)==[a]
    assert infer(query(wh=400),cohort(),3000).factor==1

def test_asymmetric_meter_resolution_for_small_balcony():
    from custom_components.solar_forecast_3d.learning import shared_pairs
    roof=row(ratio=.50)
    balcony=replace(roof,forecast=replace(roof.forecast,wh=60),actual_wh=30)
    assert shared_pairs([roof],[(1740,[balcony],1.)],8000,query().issued,100.)[roof.forecast.start][0]=="shared"
    assert shared_pairs([roof],[(1740,[balcony],100.)],8000,query().issued,100.)=={}
