"""Admin-only native HA websocket endpoints for Module Studio.

Geodata and config stay on the user's HA host. No writes on rendering, no
external address calls and no changes to PV equipment or other integrations.
"""
from __future__ import annotations
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
import math
from homeassistant.components import websocket_api
from .const import DOMAIN
from .layout import Layout,validate_extent,HORIZON_AZIMUTH_STEP,SAMPLES_PER_MODULE
from .geo import projected_site,GeoDataError
from .roofs import fetch_roofs
from .aerial import fetch_orthophoto


def _get(hass,entry_id):
    entry=hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain!=DOMAIN:raise ValueError("Select a Solar Forecast 3D config entry")
    return entry,hass.data.get(DOMAIN,{}).get(entry_id)


def _rows(frame):
    # JSON has no NaN/Infinity. Night-time geometric shade is unavailable.
    return [{"time":ts.isoformat(),**{k:round(float(v),3) if math.isfinite(float(v)) else None for k,v in row.items()}} for ts,row in frame.iterrows()]

@websocket_api.websocket_command({"type":"solar_forecast_3d/entries"})
@websocket_api.require_admin
def entries(hass,connection,msg):
    connection.send_result(msg["id"],[{"entry_id":e.entry_id,"name":e.title,"loaded":e.entry_id in hass.data.get(DOMAIN,{})} for e in hass.config_entries.async_entries(DOMAIN)])

@websocket_api.websocket_command({"type":"solar_forecast_3d/site",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def site(hass,connection,msg):
    try:
        entry,coordinator=_get(hass,msg["entry_id"])
        if coordinator is None:raise ValueError("Integration not loaded")
        _,_,bearing=await hass.async_add_executor_job(projected_site,coordinator.site)
        z=coordinator.site.panel_elevation_m
        if z is None and coordinator.horizon is not None:z=coordinator.horizon.observer_elevation_m
        result={"entry_id":entry.entry_id,"name":entry.title,"bearing":bearing,"latitude":coordinator.site.latitude,"longitude":coordinator.site.longitude,"default_height":z,"default_tilt":coordinator.array.tilt,"default_azimuth":coordinator.array.azimuth,"array_wp":coordinator.array.wp,"ac_limit_w":coordinator.array.ac_limit_w,"layout":entry.options.get("module_layout"),"shading_model":{"module_samples":SAMPLES_PER_MODULE,"azimuth_step_deg":HORIZON_AZIMUTH_STEP,"surface_resolution_m":1},"roofs":[r.as_json() for r in coordinator.roof_cache] if coordinator.roof_cache is not None else None}
        connection.send_result(msg["id"],result)
    except ValueError as exc:connection.send_error(msg["id"],"invalid_entry",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/roofs",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def roofs(hass,connection,msg):
    try:
        _,coordinator=_get(hass,msg["entry_id"])
        if coordinator is None:raise ValueError("Integration not loaded")
        if coordinator.roof_loading:raise ValueError("Roof lookup already in progress")
        if coordinator.roof_cache is None:
            coordinator.roof_loading=True
            try:coordinator.roof_cache=await hass.async_add_executor_job(fetch_roofs,coordinator.site,45.)
            finally:coordinator.roof_loading=False
        connection.send_result(msg["id"],[r.as_json() for r in coordinator.roof_cache])
    except (ValueError,GeoDataError) as exc:connection.send_error(msg["id"],"roof_data_unavailable",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/aerial",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def aerial(hass,connection,msg):
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None:raise ValueError("Integration not loaded")
        if c.aerial_cache is None:
            if c.aerial_loading:raise ValueError("Luftbild wird bereits geladen")
            c.aerial_loading=True
            try:c.aerial_cache=await hass.async_add_executor_job(fetch_orthophoto,c.site)
            finally:c.aerial_loading=False
        connection.send_result(msg["id"],c.aerial_cache)
    except (ValueError,GeoDataError) as exc:connection.send_error(msg["id"],"aerial_unavailable",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/forecast",vol.Required("entry_id"):str})
@websocket_api.require_admin
def forecast(hass,connection,msg):
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None or not c.last_update_success or c.module_forecast is None:
            connection.send_result(msg["id"],None);return
        f=c.module_forecast
        result={"layout":c.layout.as_json(),"aggregate":_rows(f.aggregate),"modules":{k:_rows(v) for k,v in f.modules.items()}}
        if c.layout.electrical is not None:
            result["electrical"]={"model":"datasheet_iv_v1","trackers":{str(k):_rows(v) for k,v in f.trackers.items()},"strings":f.strings}
        connection.send_result(msg["id"],result)
    except ValueError as exc:connection.send_error(msg["id"],"invalid_entry",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/horizon",vol.Required("entry_id"):str,vol.Required("module_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def horizon(hass,connection,msg):
    """Saved layout only; the center point's limiting ray intersection is anonymous DSM data."""
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None or c.layout is None or c.module_horizons is None:
            raise ValueError("Kein gespeicherter Modulhorizont verfügbar")
        module=next((m for m in c.layout.modules if m.id==msg["module_id"]),None)
        if module is None:raise ValueError("Modul nicht gefunden")
        hs=c.module_horizons.get(module.id)
        if not hs:raise ValueError("Kein Modulhorizont verfügbar")
        rep=hs[len(hs)//2];az=rep.azimuth_degrees
        if any(tuple(h.azimuth_degrees)!=tuple(az) for h in hs):raise ValueError("Horizon angular grids differ")
        columns=list(zip(*(h.elevation_degrees for h in hs)))
        point=(module.x,module.y,module.z)
        _,_,bearing=await hass.async_add_executor_job(projected_site,c.site)
        manual=[]
        for o in c.layout.obstacles:
            lo,hi,valid=o.angular_interval(point,az,bearing)
            manual.append({"id":o.id,"kind":o.kind,
                "lower_deg":[round(math.degrees(v),3) if ok else None for v,ok in zip(lo,valid)],
                "upper_deg":[round(math.degrees(v),3) if ok else None for v,ok in zip(hi,valid)]})
        connection.send_result(msg["id"],{"module_id":module.id,"point":point,"source":rep.source,
            "azimuth_deg":list(az),"center_deg":[round(v,3) for v in rep.elevation_degrees],
            "min_deg":[round(min(x),3) for x in columns],"max_deg":[round(max(x),3) for x in columns],
            "mean_deg":[round(sum(x)/len(x),3) for x in columns],
            "limiting_distance_m":[round(v,3) for v in rep.limiting_distance_m] if rep.limiting_distance_m is not None else None,
            "manual":manual,"sample_count":len(hs),"valid_fraction":rep.valid_fraction})
    except (ValueError,TypeError) as exc:connection.send_error(msg["id"],"horizon_unavailable",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/save_layout",vol.Required("entry_id"):str,vol.Required("layout"):dict,vol.Required("confirmed"):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def save_layout(hass,connection,msg):
    try:
        if not msg["confirmed"]:raise ValueError("Confirm layout before saving")
        entry,c=_get(hass,msg["entry_id"])
        if c is None:raise ValueError("Integration not loaded")
        layout=Layout.from_dict(msg["layout"]);validate_extent(c.site,layout)
        options={**entry.options,"module_layout":layout.as_json()}
        hass.config_entries.async_update_entry(entry,options=options)
        hass.config_entries.async_schedule_reload(entry.entry_id)
        connection.send_result(msg["id"],{"modules":len(layout.modules),"obstacles":len(layout.obstacles),"reloading":True})
    except ValueError as exc:connection.send_error(msg["id"],"invalid_layout",str(exc))

@websocket_api.websocket_command({"type":"solar_forecast_3d/clear_layout",vol.Required("entry_id"):str,vol.Required("confirmed"):bool})
@websocket_api.require_admin
def clear_layout(hass,connection,msg):
    try:
        if not msg["confirmed"]:raise ValueError("Confirm removal of layout")
        entry,_=_get(hass,msg["entry_id"]);options=dict(entry.options);options.pop("module_layout",None)
        hass.config_entries.async_update_entry(entry,options=options)
        hass.config_entries.async_schedule_reload(entry.entry_id)
        connection.send_result(msg["id"],{"reloading":True})
    except ValueError as exc:connection.send_error(msg["id"],"invalid_entry",str(exc))


@websocket_api.websocket_command({"type":"solar_forecast_3d/learning",vol.Required("entry_id"):str})
@websocket_api.require_admin
def learning(hass,connection,msg):
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None:raise ValueError("Integration not loaded")
        connection.send_result(msg["id"],{"status":c.learning.status(),"forecast":c.learning.rows if c.last_update_success else [],"history":c.learning.recent_history()})
    except ValueError as exc:connection.send_error(msg["id"],"invalid_entry",str(exc))


@websocket_api.websocket_command({"type":"solar_forecast_3d/weather_comparison",vol.Required("entry_id"):str})
@websocket_api.require_admin
def weather_comparison(hass,connection,msg):
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None:raise ValueError("Integration not loaded")
        experiment=c.comparison
        frame=experiment.frame
        connection.send_result(msg["id"],{"status":experiment.status(),
            "metrics":experiment.metrics,
            "forecast":[{"time":t.isoformat(),"candidate_wh":float(row.wh),
                         "baseline_wh":float(c.data.loc[t,"wh"]) if t in c.data.index else None}
                        for t,row in frame.iterrows()] if frame is not None and c.last_update_success else []})
    except ValueError as exc:connection.send_error(msg["id"],"invalid_entry",str(exc))


def register(hass):
    for fn in (entries,site,roofs,aerial,forecast,horizon,save_layout,clear_layout,learning,weather_comparison):websocket_api.async_register_command(hass,fn)
