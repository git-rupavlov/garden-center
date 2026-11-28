"""Persistent site design and discovered hardware inventory."""
from uuid import uuid4, UUID
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import psycopg
from psycopg.rows import dict_row
import os
DB=os.environ.get("DATABASE_URL","postgresql://garden:garden-dev@localhost/garden")
router=APIRouter(prefix="/api/design",tags=["Design"])
def connect():
    return psycopg.connect(DB,row_factory=dict_row)
def initialize(c):
    c.execute("""
    CREATE TABLE IF NOT EXISTS sites (
      id text PRIMARY KEY, name text NOT NULL, timezone text NOT NULL DEFAULT 'UTC',
      latitude double precision, longitude double precision);
    CREATE TABLE IF NOT EXISTS zones (
      id uuid PRIMARY KEY, site text NOT NULL REFERENCES sites(id),
      parent_id uuid, name text NOT NULL, kind text NOT NULL,
      frost_c double precision, stale_seconds int CHECK(stale_seconds>=10),
      UNIQUE(site,id), FOREIGN KEY(site,parent_id) REFERENCES zones(site,id));
    CREATE TABLE IF NOT EXISTS device_profiles (
      site text NOT NULL, device text NOT NULL, zone_id uuid,
      model text, firmware text, label text,
      PRIMARY KEY(site,device), FOREIGN KEY(site,device) REFERENCES devices(site,device),
      FOREIGN KEY(site,zone_id) REFERENCES zones(site,id));
    CREATE TABLE IF NOT EXISTS sensor_registry (
      id uuid PRIMARY KEY, site text NOT NULL, device text NOT NULL, sensor text NOT NULL,
      model text, serial text, last_seen timestamptz NOT NULL,
      UNIQUE(site,device,sensor), FOREIGN KEY(site,device) REFERENCES devices(site,device));
    CREATE TABLE IF NOT EXISTS measurement_points (
      id uuid PRIMARY KEY, site text NOT NULL REFERENCES sites(id), zone_id uuid,
      label text NOT NULL, metric text NOT NULL, depth_cm int NOT NULL DEFAULT -1,
      FOREIGN KEY(site,zone_id) REFERENCES zones(site,id));
    CREATE TABLE IF NOT EXISTS calibrations (
      id uuid PRIMARY KEY, sensor_id uuid NOT NULL REFERENCES sensor_registry(id),
      metric text NOT NULL, scale double precision NOT NULL, offset_value double precision NOT NULL,
      recorded_at timestamptz NOT NULL DEFAULT now());
    INSERT INTO sites(id,name) SELECT DISTINCT site,site FROM devices ON CONFLICT DO NOTHING;
    INSERT INTO device_profiles(site,device) SELECT site,device FROM devices ON CONFLICT DO NOTHING;
    """)
    for row in c.execute("SELECT site,device,sensor,max(ts) AS ts FROM readings GROUP BY 1,2,3").fetchall():
        discover_sensor(c,row["site"],row["device"],row["sensor"],row["ts"])
def discover_sensor(c,site,device,sensor,ts):
    c.execute("""INSERT INTO sensor_registry(id,site,device,sensor,last_seen) VALUES(%s,%s,%s,%s,%s)
       ON CONFLICT(site,device,sensor) DO UPDATE SET last_seen=greatest(sensor_registry.last_seen,excluded.last_seen)""",(uuid4(),site,device,sensor,ts))
def discover_device(c,site,device):
    c.execute("INSERT INTO sites(id,name) VALUES(%s,%s) ON CONFLICT DO NOTHING",(site,site))
    c.execute("INSERT INTO device_profiles(site,device) VALUES(%s,%s) ON CONFLICT DO NOTHING",(site,device))
class Site(BaseModel):
    id:str=Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    name:str=Field(min_length=1,max_length=120)
    timezone:str="UTC"
    latitude:float|None=Field(default=None,ge=-90,le=90)
    longitude:float|None=Field(default=None,ge=-180,le=180)
class Zone(BaseModel):
    name:str=Field(min_length=1,max_length=120)
    kind:str=Field(pattern=r"^(area|bed|greenhouse|room|compost|other)$")
    parent_id:UUID|None=None
    frost_c:float|None=Field(default=None,ge=-50,le=50)
    stale_seconds:int|None=Field(default=None,ge=10,le=86400)
class Profile(BaseModel):
    zone_id:UUID|None=None
    label:str|None=Field(default=None,max_length=120)
    model:str|None=Field(default=None,max_length=120)
    firmware:str|None=Field(default=None,max_length=120)
class Point(BaseModel):
    label:str=Field(min_length=1,max_length=120)
    zone_id:UUID|None=None
    metric:str=Field(pattern=r"^(air_temperature|relative_humidity|soil_temperature|soil_moisture|illuminance|pressure)$")
    depth_cm:int=Field(default=-1,ge=-1,le=1000)
class Calibration(BaseModel):
    metric:str=Field(pattern=r"^(air_temperature|relative_humidity|soil_temperature|soil_moisture|illuminance|pressure)$")
    scale:float=Field(allow_inf_nan=False)
    offset_value:float=Field(allow_inf_nan=False)
def check_zone(c,site,z):
    if z and not c.execute("SELECT 1 FROM zones WHERE site=%s AND id=%s",(site,z)).fetchone():
        raise HTTPException(422,"Zone does not belong to site")
@router.get("/sites")
def sites():
    with connect() as c:return c.execute("SELECT * FROM sites ORDER BY name").fetchall()
@router.post("/sites",status_code=201)
def create_site(p:Site):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:ZoneInfo(p.timezone)
    except (ZoneInfoNotFoundError,ValueError):raise HTTPException(422,"Invalid IANA timezone")
    with connect() as c:
        row=c.execute("INSERT INTO sites VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *",(p.id,p.name,p.timezone,p.latitude,p.longitude)).fetchone()
        if not row:raise HTTPException(409,"Site exists")
        return row
@router.get("/{site}/zones")
def zones(site:str):
    with connect() as c:return c.execute("SELECT * FROM zones WHERE site=%s ORDER BY name,id",(site,)).fetchall()
@router.post("/{site}/zones",status_code=201)
def create_zone(site:str,p:Zone):
    with connect() as c:
        if not c.execute("SELECT 1 FROM sites WHERE id=%s",(site,)).fetchone():raise HTTPException(404,"Site not found")
        check_zone(c,site,p.parent_id)
        return c.execute("INSERT INTO zones VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *",(uuid4(),site,p.parent_id,p.name,p.kind,p.frost_c,p.stale_seconds)).fetchone()
@router.get("/{site}/profiles")
def profiles(site:str):
    with connect() as c:return c.execute("SELECT * FROM device_profiles WHERE site=%s ORDER BY device",(site,)).fetchall()
@router.put("/{site}/profiles/{device}")
def profile(site:str,device:str,p:Profile):
    with connect() as c:
        check_zone(c,site,p.zone_id)
        row=c.execute("UPDATE device_profiles SET zone_id=%s,label=%s,model=%s,firmware=%s WHERE site=%s AND device=%s RETURNING *",(p.zone_id,p.label,p.model,p.firmware,site,device)).fetchone()
        if not row:raise HTTPException(404,"Device not found")
        return row
@router.get("/{site}/sensors")
def sensors(site:str):
    with connect() as c:return c.execute("SELECT * FROM sensor_registry WHERE site=%s ORDER BY device,sensor",(site,)).fetchall()
@router.get("/{site}/points")
def points(site:str):
    with connect() as c:return c.execute("SELECT * FROM measurement_points WHERE site=%s ORDER BY label",(site,)).fetchall()
@router.post("/{site}/points",status_code=201)
def create_point(site:str,p:Point):
    with connect() as c:
        if not c.execute("SELECT 1 FROM sites WHERE id=%s",(site,)).fetchone():raise HTTPException(404,"Site not found")
        check_zone(c,site,p.zone_id)
        return c.execute("INSERT INTO measurement_points VALUES(%s,%s,%s,%s,%s,%s) RETURNING *",(uuid4(),site,p.zone_id,p.label,p.metric,p.depth_cm)).fetchone()
@router.get("/sensors/{sensor_id}/calibrations")
def calibrations(sensor_id:UUID):
    with connect() as c:return c.execute("SELECT * FROM calibrations WHERE sensor_id=%s ORDER BY recorded_at DESC",(sensor_id,)).fetchall()
@router.post("/sensors/{sensor_id}/calibrations",status_code=201)
def calibrate(sensor_id:UUID,p:Calibration):
    with connect() as c:
        if not c.execute("SELECT 1 FROM sensor_registry WHERE id=%s",(sensor_id,)).fetchone():raise HTTPException(404,"Sensor not found")
        return c.execute("INSERT INTO calibrations(id,sensor_id,metric,scale,offset_value) VALUES(%s,%s,%s,%s,%s) RETURNING *",(uuid4(),sensor_id,p.metric,p.scale,p.offset_value)).fetchone()
def effective_policy(c,site,device):
    row=c.execute("""WITH RECURSIVE ancestry AS (
      SELECT z.*,0 AS distance FROM zones z JOIN device_profiles p ON p.site=z.site AND p.zone_id=z.id WHERE p.site=%s AND p.device=%s
      UNION ALL SELECT z.*,a.distance+1 FROM zones z JOIN ancestry a ON z.site=a.site AND z.id=a.parent_id)
      SELECT (SELECT frost_c FROM ancestry WHERE frost_c IS NOT NULL ORDER BY distance LIMIT 1) AS frost_c,
      (SELECT stale_seconds FROM ancestry WHERE stale_seconds IS NOT NULL ORDER BY distance LIMIT 1) AS stale_seconds""",(site,device)).fetchone()
    return {"frost_c":row["frost_c"] if row["frost_c"] is not None else 2,"stale_seconds":row["stale_seconds"] if row["stale_seconds"] is not None else 45}
@router.get("/{site}/profiles/{device}/policy")
def policy(site:str,device:str):
    with connect() as c:return effective_policy(c,site,device)

@router.put("/sites/{site}/location")
def update_location(site:str,p:Site):
    if p.id!=site:raise HTTPException(422,"Site identity mismatch")
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:ZoneInfo(p.timezone)
    except (ZoneInfoNotFoundError,ValueError):raise HTTPException(422,"Invalid IANA timezone")
    with connect() as c:
        row=c.execute("UPDATE sites SET name=%s,timezone=%s,latitude=%s,longitude=%s WHERE id=%s RETURNING *",(p.name,p.timezone,p.latitude,p.longitude,site)).fetchone()
        if not row:raise HTTPException(404,"Site not found")
        return row
