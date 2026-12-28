from dataclasses import replace
from datetime import datetime, timezone
from io import BytesIO
import json
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pandas as pd
import pytest

from custom_components.solar_forecast_3d.forecast import WEATHER_FIELDS
from custom_components.solar_forecast_3d.geo import Site
from custom_components.solar_forecast_3d.learning import Forecast,Observation
from custom_components.solar_forecast_3d.weather_comparison import (
    blend_weather,download_comparison_weather,_download,MODELS,ComparisonArchive
)

UTC=timezone.utc

def weather(index):
    return pd.DataFrame(dict(zip(WEATHER_FIELDS,[500.,100.,400.,10.])),index=index)


def test_blend_hour_end_utc_missing_and_inconsistent():
    ts=pd.date_range("2026-10-25T00:00Z",periods=5,freq="h")
    a=weather(ts);b=weather(ts.tz_convert("Europe/Berlin"))
    b.loc[ts[0],"temperature_2m"]=20.
    b.loc[ts[1],"shortwave_radiation"]=600.
    b.loc[ts[2],"diffuse_radiation"]=600.  # DHI may not exceed GHI
    b=b.drop(ts[3]);b.loc[ts[4],"temperature_2m"]=float("nan")
    out=blend_weather(a,b)
    assert list(out.index)==list(ts[:2])
    assert out.iloc[0].temperature_2m==15.
    assert out.iloc[1].shortwave_radiation==500.
    assert a.iloc[0].temperature_2m==10.
    with pytest.raises(ValueError):blend_weather(a,b.iloc[0:0])


def test_explicit_multimodel_suffixes_and_same_location_cache():
    _download.cache_clear()
    ts=pd.date_range("2026-12-29T00:00Z",periods=3,freq="h")
    body={"utc_offset_seconds":0,"hourly":{"time":[t.isoformat() for t in ts]},"hourly_units":{}}
    for model in MODELS:
        for field in WEATHER_FIELDS:
            key=f"{field}_{model}"
            body["hourly"][key]=weather(ts)[field].tolist()
            body["hourly_units"][key]="°C" if field=="temperature_2m" else "W/m²"
    with patch("custom_components.solar_forecast_3d.weather_comparison.urlopen",
               side_effect=lambda *a,**k:BytesIO(json.dumps(body).encode())) as fetch:
        site=Site(51.2,6.69)
        a,_=download_comparison_weather(site);a.iloc[0,0]=999.
        b,_=download_comparison_weather(site)
        assert b.iloc[0,0]==500.
        assert fetch.call_count==1 and "models=dwd_icon_eu%2Cecmwf_ifs" in fetch.call_args[0][0].full_url
    _download.cache_clear()
    del body["hourly"]["temperature_2m_ecmwf_ifs"]
    with patch("custom_components.solar_forecast_3d.weather_comparison.urlopen",
               side_effect=lambda *a,**k:BytesIO(json.dumps(body).encode())):
        with pytest.raises(KeyError):download_comparison_weather(site)
    _download.cache_clear()


def test_frozen_short_and_day_ahead_pairs_no_recalculation():
    tz=ZoneInfo("Europe/Berlin")
    issued=datetime(2026,10,24,17,0,tzinfo=UTC).timestamp()
    starts=pd.date_range("2026-10-24T22:00Z",periods=25,freq="h") # 25-hour DST day
    short=pd.Timestamp(issued+3600,unit="s",tz="UTC")
    idx=starts.union(pd.DatetimeIndex([short]))
    baseline=pd.DataFrame({"wh":200.},index=idx)
    candidate=pd.DataFrame({"wh":150.},index=idx)
    archive=ComparisonArchive()
    archive.archive(baseline,candidate,issued,issued-500,tz)
    assert len(archive.pairs)==26
    archive.archive(baseline*4,candidate*4,issued+600,issued-500,tz)
    assert len(archive.pairs)==26 and all(p.baseline_wh==200 for p in archive.pairs.values())
    # Returned observations are independently measured, never inferred.
    observations=[]
    for t in idx:
        ts=int(t.timestamp())
        obs=Observation(Forecast(ts,ts-3600,999,999,180,25,500,100,400,.75,False),100.,None,"valid")
        observations.append(obs)
    restored=ComparisonArchive.load(json.loads(json.dumps(archive.dump())))
    assert restored.pairs==archive.pairs
    metrics=restored.metrics(observations,int(starts[-1].timestamp())+7200,tz)
    assert metrics["day_ahead"]["complete_calendar_days"]==1
    assert metrics["day_ahead"]["meter_matched_hours"]==25
    assert metrics["day_ahead"]["hourly"]["baseline_mae_wh"]==100
    assert metrics["day_ahead"]["hourly"]["candidate_mae_wh"]==50
    assert metrics["day_ahead"]["candidate_daily_mae_wh"]==1250
    assert metrics["short_lead"]["meter_matched_hours"]==1
    removed=restored.metrics(observations[:-1],int(starts[-1].timestamp())+7200,tz)
    assert removed["day_ahead"]["complete_calendar_days"]==0
    assert removed["day_ahead"]["meter_matched_hours"]==24
    assert restored.metrics([],int(starts[-1].timestamp())+7200,tz)["day_ahead"]["hourly"] is None
