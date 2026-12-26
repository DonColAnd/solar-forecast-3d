"""Read-only admin WebSocket for explicit vegetation candidate scans."""
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant.components import websocket_api
from .geo import GeoDataError
from .vegetation import fetch_vegetation
from .ws import _get


@websocket_api.websocket_command({"type":"solar_forecast_3d/vegetation",vol.Required("entry_id"):str})
@websocket_api.require_admin
@websocket_api.async_response
async def vegetation(hass,connection,msg):
    try:
        _,c=_get(hass,msg["entry_id"])
        if c is None:raise ValueError("Integration not loaded")
        if getattr(c,"vegetation_loading",False):raise ValueError("Vegetation scan already running")
        # Cache only in this loaded entry's memory; no saved layout or forecast
        # changes. Rescan automatically when the known roof footprint set changes.
        roofs=tuple(c.roof_cache or ())
        cache=getattr(c,"vegetation_cache",None)
        if cache is None or cache[0]!=roofs:
            c.vegetation_loading=True
            try:
                result=await hass.async_add_executor_job(fetch_vegetation,c.site,roofs)
                c.vegetation_cache=(roofs,result)
            finally:c.vegetation_loading=False
        connection.send_result(msg["id"],c.vegetation_cache[1])
    except (ValueError,GeoDataError) as exc:
        connection.send_error(msg["id"],"vegetation_unavailable",str(exc))


def register_vegetation(hass):
    websocket_api.async_register_command(hass,vegetation)
