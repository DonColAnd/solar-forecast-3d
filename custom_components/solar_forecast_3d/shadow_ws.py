"""Read-only native HA websocket endpoints for Live Shadow."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant.components import websocket_api
from .ws import _get
from .const import DOMAIN
from .geo import projected_site, GeoDataError
from .shadow_scene import fetch_scene, day_times, shadow_frames, minute_track


def _coordinator(hass, entry_id):
    _,c=_get(hass,entry_id)
    if c is None or c.layout is None or c.module_horizons is None:
        raise ValueError("Save a module layout and wait for its horizon calculation.")
    return c


@websocket_api.websocket_command({"type":"solar_forecast_3d/shadow_sites"})
@websocket_api.require_admin
@websocket_api.async_response
async def sites(hass,connection,msg):
    # Only entries with calculated module horizons. Coordinates remain in HA
    # and are provided solely to its authenticated admin dashboard.
    result=[]
    for entry in hass.config_entries.async_entries(DOMAIN):
        c=hass.data.get(DOMAIN,{}).get(entry.entry_id)
        if c is None or c.layout is None or c.module_horizons is None:continue
        try:
            x,y,b=await hass.async_add_executor_job(projected_site,c.site)
            result.append({"entry_id":entry.entry_id,"name":entry.title,"origin":[x,y],"bearing":b,
                           "module_count":len(c.layout.modules)})
        except (ValueError,TypeError):
            continue
    connection.send_result(msg["id"],result)


@websocket_api.websocket_command({"type":"solar_forecast_3d/shadow_scene",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def scene(hass,connection,msg):
    try:
        c=_coordinator(hass,msg["entry_id"])
        x,y,bearing=await hass.async_add_executor_job(projected_site,c.site)
        if getattr(c,"shadow_scene_cache",None) is None:
            if getattr(c,"shadow_scene_loading",False):
                raise ValueError("3D building model is loading; retry shortly.")
            c.shadow_scene_loading=True
            try:
                c.shadow_scene_cache=await hass.async_add_executor_job(fetch_scene,c.site)
            except GeoDataError:
                # Not an invented building: use the already cached, actual roof
                # polygons if available. Shading sample data remains unchanged.
                c.shadow_scene_cache={"faces":[{"kind":"roof","points":r.points} for r in c.roof_cache or []],
                    "source":"LoD2 unavailable; saved roof geometry only","truncated":False,"radius_m":42}
            finally:
                c.shadow_scene_loading=False
        connection.send_result(msg["id"],{**c.shadow_scene_cache,"bearing":bearing,
              "layout":c.layout.geometry_json(),"timezone":hass.config.time_zone,"origin":[x,y]})
    except (ValueError,TypeError) as exc:
        connection.send_error(msg["id"],"scene_unavailable",str(exc))


@websocket_api.websocket_command({"type":"solar_forecast_3d/shadow_day",vol.Optional("date"):str,vol.Optional("minutes", default=False):bool,vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def day(hass,connection,msg):
    try:
        c=_coordinator(hass,msg["entry_id"])
        tz=hass.config.time_zone
        date=datetime.now(ZoneInfo(tz)).date()
        if "date" in msg:
            date = datetime.strptime(msg["date"], "%Y-%m-%d").date()
            if not 2000 <= date.year <= 2100:
                raise ValueError("Datum außerhalb 2000–2100")
        if msg.get("minutes"):
            cache = getattr(c, "minute_cache", None)
            if not cache or cache[0] != date:
                _, _, bearing = await hass.async_add_executor_job(projected_site, c.site)
                rows = await hass.async_add_executor_job(
                    minute_track, c.site, c.layout, c.module_horizons, date, tz, bearing)
                cache = c.minute_cache = (date, rows)
            connection.send_result(msg["id"], {"date": date.isoformat(), "frames": cache[1]})
            return
        if getattr(c,"shadow_day_cache",None) is None or c.shadow_day_cache[0]!=date:
            _,_,bearing=await hass.async_add_executor_job(projected_site,c.site)
            rows=await hass.async_add_executor_job(shadow_frames,c.site,c.layout,c.module_horizons,day_times(date,tz),bearing)
            c.shadow_day_cache=(date,rows)
        connection.send_result(msg["id"],{"date":date.isoformat(),"frames":c.shadow_day_cache[1]})
    except (ValueError,TypeError) as exc:
        connection.send_error(msg["id"],"shadow_unavailable",str(exc))


@websocket_api.websocket_command({"type":"solar_forecast_3d/shadow_now",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def live(hass,connection,msg):
    try:
        c=_coordinator(hass,msg["entry_id"])
        _,_,bearing=await hass.async_add_executor_job(projected_site,c.site)
        rows=await hass.async_add_executor_job(shadow_frames,c.site,c.layout,c.module_horizons,[datetime.now(timezone.utc)],bearing)
        rows[0]["weather"] = getattr(c, "shadow_weather", []) if getattr(c, "last_update_success", True) else []
        connection.send_result(msg["id"],rows[0])
    except (ValueError,TypeError) as exc:
        connection.send_error(msg["id"],"shadow_unavailable",str(exc))


@websocket_api.websocket_command({"type":"solar_forecast_3d/local_surface",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def local_surface(hass,connection,msg):
    try:
        c=_coordinator(hass,msg["entry_id"])
        if not getattr(c,"local_surface",None):
            raise ValueError("Keine vollständigen NRW-Daten. Prognose verwendet DOM1.")
        _,_,bearing=await hass.async_add_executor_job(projected_site,c.site)
        connection.send_result(msg["id"],dict(surface=c.local_surface[0],layout=c.layout.geometry_json(),
            timezone=hass.config.time_zone,bearing=bearing))
    except (ValueError,TypeError) as e:
        connection.send_error(msg["id"],"surface_unavailable",str(e))

def register_shadow(hass):
    for fn in (sites,scene,day,live,local_surface):
        websocket_api.async_register_command(hass,fn)
