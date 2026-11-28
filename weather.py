"""External weather provider, kept separate from measured telemetry."""
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import urlopen
from threading import Lock
from time import monotonic
from fastapi import APIRouter, HTTPException, Query
from inventory import connect
from external import store
router=APIRouter(prefix="/api/weather",tags=["External weather"])
FORECAST="https://api.open-meteo.com/v1/forecast"
ARCHIVE="https://archive-api.open-meteo.com/v1/archive"
COMMON="temperature_2m,relative_humidity_2m,dew_point_2m,precipitation,wind_speed_10m,shortwave_radiation"
HISTORICAL=COMMON+",soil_temperature_0_to_7cm,soil_temperature_7_to_28cm,soil_temperature_28_to_100cm,soil_temperature_100_to_255cm"
FUTURE=COMMON+",soil_temperature_0cm,soil_temperature_6cm,soil_temperature_18cm,soil_temperature_54cm"
cache={}
lock=Lock()
def fetch(url,params):
    key=url+"?"+urlencode(params)
    with lock:
        hit=cache.get(key)
        if hit and monotonic()-hit[0]<1800:return hit[1]
    try:
        with urlopen(key,timeout=25) as r:
            payload=json.load(r)
        if not isinstance(payload.get("hourly"),dict):raise ValueError("Missing hourly data")
    except (OSError,ValueError) as e:
        raise HTTPException(502,"External weather provider unavailable") from e
    with lock:
        if len(cache)>=64:cache.pop(next(iter(cache)))
        cache[key]=(monotonic(),payload)
    return payload
@router.get("/{site}")
def weather(site:str,kind:str=Query("forecast",pattern="^(forecast|reanalysis)$"),start:date|None=None,end:date|None=None,persist:bool=False):
    with connect() as c:
        location=c.execute("SELECT latitude,longitude FROM sites WHERE id=%s",(site,)).fetchone()
    if not location:raise HTTPException(404,"Unknown site")
    if location["latitude"] is None or location["longitude"] is None:raise HTTPException(422,"Site coordinates required")
    params={**location,"timezone":"UTC","temperature_unit":"celsius","wind_speed_unit":"ms","precipitation_unit":"mm"}
    if kind=="forecast":
        url=FORECAST
        params.update(hourly=FUTURE,forecast_days=7)
        model="provider-selected forecast"
    else:
        end=end or datetime.now(timezone.utc).date()-timedelta(days=7)
        start=start or end-timedelta(days=29)
        if start<date(1950,1,1) or end>datetime.now(timezone.utc).date()-timedelta(days=6) or not 0<=(end-start).days<=366:
            raise HTTPException(422,"Select a historical interval of up to 367 days, from 1950 to six days ago")
        url=ARCHIVE
        # ERA5-seamless combines land and atmospheric fields including radiation and wind.
        params.update(hourly=HISTORICAL,start_date=start.isoformat(),end_date=end.isoformat(),models="era5_seamless")
        model="era5_seamless"
    data=fetch(url,params)
    saved=store(site,"open-meteo",kind,model,url,{"request":params},data) if persist else None
    return {"snapshot":saved,"provider":"Open-Meteo","data_class":kind,"model":model,"requested_coordinates":location,"data":data}
