"""Exercise the real Home Assistant Core flow manager and sensor platform.

No production instance, private address, actual meter or live service is used.
Only the network boundary is mocked; PVLib computation runs unchanged.
"""
from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
import pytest
pytest.importorskip("pytest_homeassistant_custom_component")
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.components.energy.websocket_api import async_get_energy_platforms
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.solar_forecast_3d.const import DOMAIN
from custom_components.solar_forecast_3d.address import Candidate
from custom_components.solar_forecast_3d.geo import Horizon
from custom_components.solar_forecast_3d.energy import async_get_solar_forecast

GENERIC = {"latitude": 51.20, "longitude": 6.69}
CANDIDATE = Candidate(51.19794, 6.69236, "Public reference, Neuss")
ADDRESS = {"municipality": "Neuss", "street": "Markt", "house_number": "2", "send_address": True}
ARRAY = {"name": "Generic test array", "location": GENERIC, "confirm_panel_center": True, "wp": 1000., "tilt": 30., "azimuth": 180., "radius_m": 150, "exclusion_m": 2.}

@pytest.fixture
def fake_services():
    end = pd.Timestamp(datetime.now(timezone.utc)).floor("h")
    index = pd.date_range(end - pd.Timedelta(hours=1), periods=48, freq="h")
    weather = pd.DataFrame({"direct_normal_irradiance": 500., "diffuse_radiation": 100., "shortwave_radiation": 400., "temperature_2m": 5., "cloud_cover": 64.}, index=index)
    horizon = Horizon(tuple(range(0, 360, 10)), (10.,) * 36, 50., 150, 1.)
    with patch("custom_components.solar_forecast_3d.coordinator.load_local",return_value=None), patch("custom_components.solar_forecast_3d.coordinator.build_horizon", return_value=horizon), patch("custom_components.solar_forecast_3d.coordinator.download_weather", return_value=weather):
        yield

@pytest.mark.asyncio
async def test_real_flow_address_consent_pin_confirmation_and_energy(hass, enable_custom_integrations, fake_services):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "address"})
    assert result["step_id"] == "address"
    with patch("custom_components.solar_forecast_3d.config_flow.search_address", return_value=[CANDIDATE]) as lookup:
        result = await hass.config_entries.flow.async_configure(flow_id, {**ADDRESS, "send_address": False})
        assert result["errors"] == {"send_address": "consent_required"}
        lookup.assert_not_called()
        result = await hass.config_entries.flow.async_configure(flow_id, ADDRESS)
        lookup.assert_called_once()
    assert result["step_id"] == "array"
    assert "Public reference" in result["description_placeholders"]["reference"]
    result = await hass.config_entries.flow.async_configure(flow_id, {**ARRAY, "confirm_panel_center": False})
    assert result["errors"] == {"confirm_panel_center": "confirm_required"}
    result = await hass.config_entries.flow.async_configure(flow_id, ARRAY)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["latitude"] == GENERIC["latitude"]
    assert "street" not in result["data"] and "send_address" not in result["data"] and "location" not in result["data"]
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success and len(coordinator.data) == 48
    sensors = [state for state in hass.states.async_all("sensor") if state.entity_id.startswith("sensor.generic_test_array_")]
    assert len(sensors) == 5
    assert all(state.state not in ("unavailable", "unknown") for state in sensors)
    platforms = await async_get_energy_platforms(hass)
    assert DOMAIN in platforms
    forecast = await platforms[DOMAIN](hass, entry.entry_id)
    assert len(forecast["wh_hours"]) == 48 and all(v >= 0 for v in forecast["wh_hours"].values())
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert await async_get_solar_forecast(hass, entry.entry_id) is None


@pytest.mark.asyncio
async def test_real_flow_multiple_results_and_manual_fallback(hass, enable_custom_integrations, fake_services):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "address"})
    with patch("custom_components.solar_forecast_3d.config_flow.search_address", return_value=[]):
        result = await hass.config_entries.flow.async_configure(flow_id, ADDRESS)
        assert result["errors"] == {"base": "address_not_found"}
    with patch("custom_components.solar_forecast_3d.config_flow.search_address", return_value=[CANDIDATE, Candidate(51.2,6.7,"Second")]):
        result = await hass.config_entries.flow.async_configure(flow_id, ADDRESS)
        assert result["step_id"] == "candidate"
        result = await hass.config_entries.flow.async_configure(flow_id, {"candidate": "1"})
        assert result["step_id"] == "array" and result["description_placeholders"]["reference"] == "Second"
    hass.config_entries.flow.async_abort(flow_id)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "address"})
    with patch("custom_components.solar_forecast_3d.config_flow.search_address") as lookup:
        result = await hass.config_entries.flow.async_configure(flow_id, {"manual_instead": True, "send_address": False})
        lookup.assert_not_called()
    assert result["step_id"] == "array"
    hass.config_entries.flow.async_abort(flow_id)


@pytest.mark.asyncio
async def test_reconfigure_existing_entry(hass, enable_custom_integrations, fake_services):
    old_data = {k:v for k,v in ARRAY.items() if k not in ("location", "confirm_panel_center")}
    entry = MockConfigEntry(domain=DOMAIN,title="Generic test array",data={**old_data, **GENERIC})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "manual"})
    assert result["step_id"] == "array"
    result = await hass.config_entries.flow.async_configure(flow_id, {**ARRAY,"wp": 1800.})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data["wp"] == 1800.
    await hass.async_block_till_done()
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

@pytest.mark.asyncio
async def test_module_studio_admin_ws_save_and_forecast(hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    old_data={k:v for k,v in ARRAY.items() if k not in ('location','confirm_panel_center')}
    entry=MockConfigEntry(domain=DOMAIN,title='Module test',data={**old_data,**GENERIC});entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id);await hass.async_block_till_done()
    client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
    await readonly.send_json_auto_id({'type':'solar_forecast_3d/entries'});ans=await readonly.receive_json();assert not ans['success']
    async def ws(command,**kw):
        await client.send_json_auto_id({'type':'solar_forecast_3d/'+command,**kw});return await client.receive_json()
    ans=await ws('entries');assert ans['success'] and ans['result'][0]['entry_id']==entry.entry_id
    ans=await ws('site',entry_id=entry.entry_id);assert ans['success'] and ans['result']['layout'] is None
    plan={'mppt_count':4,'modules':[{'id':'M1','x':0,'y':0,'z':50,'tilt':30,'azimuth':180,'width':1,'height':1.7,'wp':435,'mppt':1,'string':'1','mode':'series'},{'id':'M2','x':3,'y':0,'z':50,'tilt':30,'azimuth':180,'width':1,'height':1.7,'wp':435,'mppt':4,'string':'1','mode':'micro'}]}
    ans=await ws('save_layout',entry_id=entry.entry_id,layout=plan,confirmed=False);assert not ans['success'] and not entry.options.get('module_layout')
    az=tuple(range(0,360,5));flat=Horizon(az,(0.,)*len(az),50,150,1.);blocked=Horizon(az,(90.,)*len(az),50,150,1.)
    with patch('custom_components.solar_forecast_3d.coordinator.geometry_horizons',return_value={'M1':[flat]*27,'M2':[blocked]*27}) as geometry:
        ans=await ws('save_layout',entry_id=entry.entry_id,layout=plan,confirmed=True);assert ans['success']
        await hass.async_block_till_done()
        assert geometry.call_count==1 and entry.state is config_entries.ConfigEntryState.LOADED
        assert entry.options['module_layout']['mppt_count']==4
        ans=await ws('forecast',entry_id=entry.entry_id);assert ans['success'] and len(ans['result']['aggregate'])==48 and set(ans['result']['modules'])=={'M1','M2'}
        assert 'direct_dc_loss_wh' in ans['result']['aggregate'][0] and 'diffuse_dc_loss_wh' in ans['result']['aggregate'][0]
        ans=await ws('horizon',entry_id=entry.entry_id,module_id='M1');assert ans['success'] and ans['result']['sample_count']==27 and ans['result']['center_deg']==[0.]*len(az)
        await readonly.send_json_auto_id({'type':'solar_forecast_3d/horizon','entry_id':entry.entry_id,'module_id':'M1'});ans=await readonly.receive_json();assert not ans['success']
        ans=await ws('horizon',entry_id=entry.entry_id,module_id='missing');assert not ans['success']
        with patch('custom_components.solar_forecast_3d.shadow_ws.fetch_scene',return_value={'faces':[],'source':'synthetic','truncated':False,'radius_m':42}) as scene:
            ans=await ws('shadow_sites');assert ans['success'] and ans['result'][0]['entry_id']==entry.entry_id and len(ans['result'][0]['origin'])==2
            for _ in range(2):
                ans=await ws('shadow_scene',entry_id=entry.entry_id);assert ans['success'] and ans['result']['layout']['modules'][0]['id']=='M1'
            assert scene.call_count==1
            ans=await ws('shadow_day',entry_id=entry.entry_id);assert ans['success'] and len(ans['result']['frames']) in (276,288,300)
            ans=await ws('shadow_now',entry_id=entry.entry_id);assert ans['success'] and set(ans['result']['modules'])=={'M1','M2'}
            assert ans["result"]["weather"][0]["cloud"] == 64
            ans = await ws("shadow_day", entry_id=entry.entry_id, minutes=True)
            assert ans["success"] and len(ans["result"]["frames"]) in (1380,1440,1500)
            assert set(ans["result"]["frames"][0]["changes"]) == {"M1","M2"}
            ans=await ws('local_surface',entry_id=entry.entry_id);assert not ans['success']
            ans=await ws('shadow_day',entry_id=entry.entry_id,minutes=True,date='2026-03-29')
            assert ans['success'] and ans['result']['date']=='2026-03-29'
            assert len(ans['result']['frames']) in (1380,1440)
            ans=await ws('shadow_day',entry_id=entry.entry_id,minutes=True,date='1900-01-01');assert not ans['success']
            await readonly.send_json_auto_id({'type':'solar_forecast_3d/local_surface','entry_id':entry.entry_id})
            ans=await readonly.receive_json();assert not ans['success']

            await readonly.send_json_auto_id({'type':'solar_forecast_3d/shadow_sites'});ans=await readonly.receive_json();assert not ans['success']
            for command in ('shadow_scene','shadow_day','shadow_now'):
                await readonly.send_json_auto_id({'type':'solar_forecast_3d/'+command,'entry_id':entry.entry_id});ans=await readonly.receive_json();assert not ans['success']
            assert entry.options['module_layout']['mppt_count']==4
        invalid={**plan,'obstacles':[{'id':'O1','kind':'deciduous','confirmed':False}]}
        ans=await ws('save_layout',entry_id=entry.entry_id,layout=invalid,confirmed=True);assert not ans['success'] and not entry.options['module_layout']['obstacles']

        f=await async_get_solar_forecast(hass,entry.entry_id);assert f and len(f['wh_hours'])==48
    ans=await ws('clear_layout',entry_id=entry.entry_id,confirmed=True);assert ans['success'];await hass.async_block_till_done();assert 'module_layout' not in entry.options
    assert await hass.config_entries.async_unload(entry.entry_id);await hass.async_block_till_done()

@pytest.mark.asyncio
async def test_aerial_admin_ws_cache_and_no_layout_change(hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    old_data={k:v for k,v in ARRAY.items() if k not in ('location','confirm_panel_center')}
    entry=MockConfigEntry(domain=DOMAIN,title='Aerial test',data={**old_data,**GENERIC});entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id);await hass.async_block_till_done()
    client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
    command={'type':'solar_forecast_3d/aerial','entry_id':entry.entry_id}
    mocked={'data_url':'data:image/jpeg;base64,/9j/2Q==','half_extent_m':80,'attribution':'Geobasis NRW'}
    with patch('custom_components.solar_forecast_3d.ws.fetch_orthophoto',return_value=mocked) as fetch:
        await readonly.send_json_auto_id(command);ans=await readonly.receive_json();assert not ans['success'];fetch.assert_not_called()
        for _ in range(2):
            await client.send_json_auto_id(command);ans=await client.receive_json();assert ans['success'] and ans['result']==mocked
        assert fetch.call_count==1 and not entry.options.get('module_layout')
        await client.send_json_auto_id({**command,'entry_id':'missing'});ans=await client.receive_json();assert not ans['success'];assert fetch.call_count==1
    assert await hass.config_entries.async_unload(entry.entry_id);await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_production_learning_options_pick_source_and_raw_forecast_unchanged(hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    old={k:v for k,v in ARRAY.items() if k not in ("location","confirm_panel_center")}
    entry=MockConfigEntry(domain=DOMAIN,title="Learning array",data={**old,**GENERIC})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.generic_ac_energy",12.5,
                          {"device_class":"energy","state_class":"total_increasing","unit_of_measurement":"kWh"})
    hass.states.async_set("sensor.test_solar_irradiance",400,{"unit_of_measurement":"W/m²"})
    hass.states.async_set("binary_sensor.test_curtailment","off")
    hass.states.async_set("sensor.bad_source",400,{"unit_of_measurement":"W"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c=hass.data[DOMAIN][entry.entry_id]
    assert not c.learning.enabled
    flow=await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["step_id"]=="init"
    bad=await hass.config_entries.options.async_configure(flow["flow_id"],{"enabled":True,"energy_entity":"sensor.bad_source"})
    assert bad["errors"]=={"energy_entity":"invalid_energy"}
    good=await hass.config_entries.options.async_configure(flow["flow_id"],
            {"enabled":True,"energy_entity":"sensor.generic_ac_energy",
             "irradiance_entity":"sensor.test_solar_irradiance","exclusion_entity":"binary_sensor.test_curtailment"})
    assert good["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    c=hass.data[DOMAIN][entry.entry_id]
    assert c.learning.enabled and c.learning.loaded and c.learning.unsub
    assert c.learning.archive.samples[-1].counter_wh==12500
    assert c.learning.archive.samples[-1].ghi==400
    assert not c.learning.archive.samples[-1].excluded
    assert c.data.wh.equals(c.learning.frame.learned_wh)
    assert c.learning.status()["weather_evidence"]=="local_ghi"
    provider=await async_get_solar_forecast(hass,entry.entry_id)
    assert provider["wh_hours"]=={ts.isoformat():round(float(row.wh)) for ts,row in c.data.iterrows()}
    sensor_ids=[s.entity_id for s in hass.states.async_all("sensor") if s.entity_id.startswith("sensor.learning_array_")]
    assert len(sensor_ids)==8 and len(set(sensor_ids))==8
    client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
    cmd={"type":"solar_forecast_3d/learning","entry_id":entry.entry_id}
    await readonly.send_json_auto_id(cmd);assert not (await readonly.receive_json())["success"]
    await client.send_json_auto_id(cmd);res=await client.receive_json()
    assert res["success"] and res["result"]["status"]["enabled"]
    assert res["result"]["forecast"] and all(r["wh"]==r["corrected_wh"] for r in res["result"]["forecast"])
    previous_pending=c.learning.archive.pending.copy()
    # Persist across reload (same geometry/source), without retrofilling.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert c.learning.unsub is None
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c=hass.data[DOMAIN][entry.entry_id]
    assert c.learning.loaded and all(c.learning.archive.pending.get(k)==v for k,v in previous_pending.items())
    # Changing the data source / options resets the residual identity.
    options=await hass.config_entries.options.async_init(entry.entry_id)
    disabled=await hass.config_entries.options.async_configure(options["flow_id"],{"enabled":False})
    assert disabled["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    c=hass.data[DOMAIN][entry.entry_id]
    assert not c.learning.enabled and not c.learning.unsub and "production_learning" not in entry.options
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_learning_archives_alpha6_raw_shading_and_layout_change_resets_identity(
        hass,enable_custom_integrations,fake_services,hass_ws_client):
    old={k:v for k,v in ARRAY.items() if k not in ("location","confirm_panel_center")}
    plan={"mppt_count":1,"modules":[{"id":"M1","x":0,"y":0,"z":50,"tilt":30,
          "azimuth":180,"width":1,"height":1.7,"wp":435,"mppt":1,"string":"1","mode":"micro"}]}
    options={"module_layout":plan,"production_learning":{"energy_entity":"sensor.array_energy"}}
    entry=MockConfigEntry(domain=DOMAIN,title="Layout learning",data={**old,**GENERIC},options=options)
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.array_energy",100.,
                          {"device_class":"energy","state_class":"total_increasing","unit_of_measurement":"kWh"})
    az=tuple(range(0,360,2))
    partial=Horizon(az,(20.,)*len(az),50,150,1.)
    with patch("custom_components.solar_forecast_3d.coordinator.geometry_horizons",
               return_value={"M1":[partial]*27}) as geometry:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert c.learning.enabled and c.learning.frame is not None
        assert c.data.wh.equals(c.learning.frame.learned_wh)
        assert c.learning.archive.pending
        for f in c.learning.archive.pending.values():
            indexed=c.data.loc[pd.Timestamp(f.start,unit="s",tz="UTC")]
            assert f.wh==indexed.wh and f.unshaded_wh==indexed.unshaded_wh
            assert f.direct_dc_loss_wh==indexed.direct_dc_loss_wh
            assert f.diffuse_dc_loss_wh==indexed.diffuse_dc_loss_wh
            assert f.ac_clipping_wh==indexed.ac_clipping_wh
        previous=c.learning.identity
        layout={**plan,"obstacles":[{"id":"O1","kind":"solid","x":6.,"y":4.,"radius":.4,
                                "base_z":40.,"top_z":55.,"confirmed":True}]}
        client=await hass_ws_client()
        await client.send_json_auto_id({"type":"solar_forecast_3d/save_layout","entry_id":entry.entry_id,
                                       "layout":layout,"confirmed":True})
        assert (await client.receive_json())["success"]
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert c.learning.identity!=previous
        assert c.layout.obstacles and c.learning.enabled and not c.learning.archive.observations
        assert geometry.call_count==2
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

@pytest.mark.asyncio
async def test_vegetation_admin_ws_no_layout_or_forecast_change(hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    entry=MockConfigEntry(domain=DOMAIN,title='Vegetation test',data={**{k:v for k,v in ARRAY.items() if k not in ('location','confirm_panel_center')},**GENERIC});entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id);await hass.async_block_till_done()
    client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
    cmd={'type':'solar_forecast_3d/vegetation','entry_id':entry.entry_id}; result={'candidates':[{'id':'V01','manual_confirmation_required':True}],'manual_confirmation_required':True}
    c=hass.data[DOMAIN][entry.entry_id]; old_layout=entry.options; old_data=c.data
    with patch('custom_components.solar_forecast_3d.vegetation_ws.fetch_vegetation',return_value=result) as scan:
        await readonly.send_json_auto_id(cmd);reply=await readonly.receive_json();assert not reply['success'];scan.assert_not_called()
        for _ in range(2):
            await client.send_json_auto_id(cmd);reply=await client.receive_json();assert reply['success'] and reply['result']==result
        assert scan.call_count==1 and entry.options==old_layout and c.data is old_data
    assert await hass.config_entries.async_unload(entry.entry_id);await hass.async_block_till_done()

@pytest.mark.asyncio
async def test_electrical_profile_save_validation_forecast_and_legacy_revert(
        hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    old={k:v for k,v in ARRAY.items() if k not in ("location","confirm_panel_center")}
    modules=[]
    for group,n in ((1,7),(2,12)):
        for i in range(n):
            modules.append(dict(id=f"M{group}_{i}",x=-25+2*i,y=group*5,z=50,tilt=40,
                                azimuth=132 if group==1 else 312,width=1.1,height=1.8,
                                wp=445,mppt=group,string="s",mode="series"))
    from custom_components.solar_forecast_3d.layout import Layout
    plain=Layout.from_dict({"mppt_count":2,"modules":modules}).as_json()
    profile={"confirmed":True,"default_module":{
        "model":"Synthetic 445","vmp":32.4,"voc":39.6,"imp":445/32.4,"isc":14.4,
        "alpha_isc_pct":.045,"beta_voc_pct":-.25,"gamma_pmp_pct":-.35,
        "cells_series":54,"noct_c":45},
        "inverter":{"model":"Synthetic test SH8 limits","mppt_count":2,"start_v":250,
        "mppt_min_v":200,"mppt_max_v":950,"max_dc_v":1000,"rated_min_v":330,
        "rated_max_v":850,"max_current_a":12.5,"max_isc_a":16,"max_strings_per_mppt":1,
        "nominal_ac_w":8000,"efficiency_pct":97.9,"dc_loss_pct":0,"auxiliary_w":0,
        "start_power_w":0,"stop_power_w":0}}
    entry=MockConfigEntry(domain=DOMAIN,title="Electrical test",data={**old,**GENERIC},
                          options={"module_layout":plain})
    entry.add_to_hass(hass)
    az=tuple(range(0,360,2));flat=Horizon(az,(0.,)*len(az),50,150,1.)
    with patch("custom_components.solar_forecast_3d.coordinator.geometry_horizons",
               return_value={m["id"]:[flat]*27 for m in modules}) as geometry:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        legacy=hass.data[DOMAIN][entry.entry_id]
        assert legacy.layout.electrical is None and geometry.call_count==1
        legacy_frame=legacy.data.copy();legacy_identity=legacy.learning.identity
        client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
        async def ws(command,**kw):
            await client.send_json_auto_id({"type":"solar_forecast_3d/"+command,"entry_id":entry.entry_id,**kw})
            return await client.receive_json()
        await readonly.send_json_auto_id({"type":"solar_forecast_3d/save_layout","entry_id":entry.entry_id,
                  "layout":{**plain,"electrical":profile},"confirmed":True})
        assert not (await readonly.receive_json())["success"]
        bad={**profile,"confirmed":False}
        assert not (await ws("save_layout",layout={**plain,"electrical":bad},confirmed=True))["success"]
        assert not entry.options["module_layout"].get("electrical")
        assert (await ws("save_layout",layout={**plain,"electrical":profile},confirmed=True))["success"]
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert c.last_update_success and c.layout.electrical is not None
        assert geometry.call_count==1  # electrical-only changes do not download geometry again
        assert c.learning.identity!=legacy_identity
        ans=await ws("forecast");assert ans["success"]
        f=ans["result"]
        assert f["electrical"]["model"]=="datasheet_iv_v1"
        assert set(f["electrical"]["trackers"])=={"1","2"}
        assert [x["module_count"] for x in f["electrical"]["strings"]]==[7,12]
        assert len(f["aggregate"])==48 and "mppt_voltage_loss_wh" in f["aggregate"][0]
        energy=await async_get_solar_forecast(hass,entry.entry_id)
        assert energy["wh_hours"]=={ts.isoformat():round(float(v)) for ts,v in c.data.wh.items()}
        assert (await ws("save_layout",layout=plain,confirmed=True))["success"]
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert c.layout.electrical is None and geometry.call_count==1
        pd.testing.assert_frame_equal(c.data,legacy_frame)
        assert c.learning.identity==legacy_identity
        assert not (await ws("forecast"))["result"].get("electrical")
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_nearby_independent_meter_learning_and_missing_peer(hass,enable_custom_integrations,fake_services):
    from dataclasses import replace
    from custom_components.solar_forecast_3d.learning import Forecast,Observation
    old={k:v for k,v in ARRAY.items() if k not in ("location","confirm_panel_center")}
    a=MockConfigEntry(domain=DOMAIN,title="Roof",data={**old,**GENERIC,"wp":4000},
                      options={"production_learning":{"energy_entity":"sensor.roof_meter","meter_quantum_wh":100.}})
    b=MockConfigEntry(domain=DOMAIN,title="Balcony",data={**old,**GENERIC,"wp":1000},
                      options={"production_learning":{"energy_entity":"sensor.balcony_meter","meter_quantum_wh":1.}})
    for entry,source in ((a,"sensor.roof_meter"),(b,"sensor.balcony_meter")):
        entry.add_to_hass(hass)
        hass.states.async_set(source,"1.0",{"device_class":"energy","state_class":"total_increasing","unit_of_measurement":"kWh"})
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    roof=hass.data[DOMAIN][a.entry_id].learning
    balcony=hass.data[DOMAIN][b.entry_id].learning
    assert roof.quantum_wh==100 and balcony.quantum_wh==1
    assert roof._peer_snapshots()==[(1000.,[],1.)]
    from hashlib import sha256
    import json
    from custom_components.solar_forecast_3d.layout import HORIZON_MODEL
    # The archived physical forecast identity matches the unchanged Alpha14
    # format; a newly selected meter increment does not delete frozen data.
    previous_options={"production_learning":{"energy_entity":"sensor.roof_meter"}}
    identity={"model":"forward-residual-v1","physical_version":"0.1.0a8","horizon_model":HORIZON_MODEL,
              "config":dict(a.data),"options":previous_options}
    assert roof.identity==sha256(json.dumps(identity,sort_keys=True,default=str).encode()).hexdigest()
    base=int(datetime.now(timezone.utc).timestamp())//3600*3600
    f=Forecast(base-7200,base-10800,1000,1200,180,25,700,100,400,.75,False)
    own=Observation(f,500,None,"valid")
    peer=Observation(replace(f,wh=60,unshaded_wh=70),30,None,"valid")
    roof.archive.observations=[own]
    balcony.archive.observations=[peer]
    future=replace(f,start=base+3600,issued=base)
    results=roof._correct([future],[own],base,roof._peer_snapshots())
    assert results[0]["weather_residual"]["aligned_hours"]==1
    assert results[0]["corrected_wh"]==1000
    assert results[0]["local_factor"]==1
    assert results[0]["weather_factor"]==1
    # Invalid source reuse and distant installations cannot be independent peers.
    balcony.options["energy_entity"]="sensor.roof_meter"
    assert roof._peer_snapshots()==[]
    balcony.options["energy_entity"]="sensor.balcony_meter"
    balcony.site=replace(balcony.site,latitude=50.)
    assert roof._peer_snapshots()==[]
    for entry in (a,b):
        assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_weather_comparison_opt_in_native_unchanged_and_failure(hass,enable_custom_integrations,fake_services,hass_ws_client,hass_read_only_access_token):
    from custom_components.solar_forecast_3d.forecast import compute_forecast
    old={k:v for k,v in ARRAY.items() if k not in ("location","confirm_panel_center")}
    entry=MockConfigEntry(domain=DOMAIN,title="Comparison array",data={**old,**GENERIC},
                          options={"production_learning":{"energy_entity":"sensor.real_ac_meter"}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.real_ac_meter","1.0",{"device_class":"energy","state_class":"total_increasing","unit_of_measurement":"kWh"})
    from custom_components.solar_forecast_3d.coordinator import download_weather
    baseline_weather=download_weather.return_value
    candidate_weather=baseline_weather.copy()
    for field in ("direct_normal_irradiance","diffuse_radiation","shortwave_radiation"):
        candidate_weather[field]*=.5
    with patch("custom_components.solar_forecast_3d.weather_comparison_ha.download_comparison_weather",
               return_value=(candidate_weather,datetime.now(timezone.utc).timestamp())) as fetch:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert not c.comparison.enabled and fetch.call_count==0
        raw=c.data.copy()
        identity=c.learning.identity
        flow=await hass.config_entries.options.async_init(entry.entry_id)
        result=await hass.config_entries.options.async_configure(flow["flow_id"],{
            "enabled":True,"energy_entity":"sensor.real_ac_meter","weather_comparison":True})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert c.comparison.enabled and fetch.call_count==1
        assert c.learning.identity==identity
        assert c.data.equals(raw)
        assert c.comparison.frame.equals(compute_forecast(c.site,c.array,c.horizon,candidate_weather))
        assert not c.comparison.frame.wh.equals(raw.wh)
        provider=await async_get_solar_forecast(hass,entry.entry_id)
        assert provider["wh_hours"]=={ts.isoformat():round(float(row.wh)) for ts,row in raw.iterrows()}
        assert c.learning.frame.learned_wh.equals(raw.wh)
        client=await hass_ws_client();readonly=await hass_ws_client(access_token=hass_read_only_access_token)
        cmd={"type":"solar_forecast_3d/weather_comparison","entry_id":entry.entry_id}
        await readonly.send_json_auto_id(cmd);assert not (await readonly.receive_json())["success"]
        await client.send_json_auto_id(cmd)
        answer=await client.receive_json()
        assert answer["success"] and answer["result"]["status"]["comparison_only"]
        assert answer["result"]["forecast"] and answer["result"]["metrics"]["short_lead"]["hourly"] is None
        assert c.comparison.status()["models"]==["dwd_icon_eu","ecmwf_ifs"]
        sensor_ids=[s.entity_id for s in hass.states.async_all("sensor") if s.entity_id.startswith("sensor.comparison_array_")]
        assert len(sensor_ids)==10 and len(set(sensor_ids))==10
        assert any("experimental_weather_forecast_today" in s for s in sensor_ids)
        assert any("experimental_weather_forecast_tomorrow" in s for s in sensor_ids)
        archived=c.comparison.archive.pairs.copy()
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c=hass.data[DOMAIN][entry.entry_id]
        assert all(c.comparison.archive.pairs[k]==v for k,v in archived.items())
        fetch.side_effect=ValueError("missing model")
        await c.async_refresh()
        assert c.last_update_success and c.data.equals(raw)
        assert c.comparison.frame is None and c.comparison.error=="comparison_unavailable"
        assert c.comparison.archive.pairs
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
