import os, json, logging, math
import inventory
import weather
import external
import journal
from datetime import datetime, timezone, timedelta, date
from contextlib import asynccontextmanager
import psycopg
from psycopg.rows import dict_row
import paho.mqtt.client as mqtt
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, AwareDatetime, Field

DB = os.environ.get("DATABASE_URL", "postgresql://garden:garden-dev@localhost/garden")
log = logging.getLogger(__name__)
METRICS = {"air_temperature":"degC","relative_humidity":"percent","soil_temperature":"degC","soil_moisture":"percent","illuminance":"lux","pressure":"hPa"}
class Measurement(BaseModel):
    sensor_id: str = Field(min_length=1,max_length=100)
    metric: str
    value: float = Field(allow_inf_nan=False)
    unit: str
    depth_cm: int = Field(default=-1,ge=-1,le=1000)
class Packet(BaseModel):
    schema_version: int
    device_id: str
    timestamp: AwareDatetime
    measurements: list[Measurement] = Field(min_length=1,max_length=100)
def connect():
    return psycopg.connect(DB,row_factory=dict_row)
def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS devices (
        site text NOT NULL, device text NOT NULL, last_seen timestamptz NOT NULL,
        PRIMARY KEY(site,device));
        CREATE TABLE IF NOT EXISTS readings (
        ts timestamptz NOT NULL, site text NOT NULL, device text NOT NULL,
        sensor text NOT NULL, metric text NOT NULL, depth_cm int NOT NULL,
        value double precision NOT NULL, unit text NOT NULL,
        PRIMARY KEY(ts,site,device,sensor,metric,depth_cm));""")
        c.execute("CREATE INDEX IF NOT EXISTS readings_site_time ON readings(site,ts DESC)")
        inventory.initialize(c)
        external.initialize(c)
        journal.initialize(c)
def ingest(topic, payload):
    parts = topic.split("/")
    if len(parts)!=5 or parts[:2]!=["agro","v1"] or parts[4]!="telemetry":
        raise ValueError("invalid topic")
    site, device = parts[2:4]
    p = Packet.model_validate_json(payload)
    if p.schema_version!=1 or p.device_id!=device or p.timestamp>datetime.now(timezone.utc)+timedelta(minutes=5):
        raise ValueError("invalid packet identity or timestamp")
    for m in p.measurements:
        if METRICS.get(m.metric)!=m.unit or (m.metric in ("relative_humidity","soil_moisture") and not 0<=m.value<=100):
            raise ValueError("invalid measurement")
    with connect() as c:
        c.execute("""INSERT INTO devices VALUES (%s,%s,now()) ON CONFLICT(site,device)
        DO UPDATE SET last_seen=now()""",(site,device))
        inventory.discover_device(c,site,device)
        for m in p.measurements:
            inventory.discover_sensor(c,site,device,m.sensor_id,p.timestamp)
            c.execute("""INSERT INTO readings VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT DO NOTHING""",(p.timestamp,site,device,m.sensor_id,m.metric,m.depth_cm,m.value,m.unit))
def on_message(client, userdata, msg):
    try:
        ingest(msg.topic,msg.payload)
    except Exception:
        log.exception("Telemetry rejected or storage failed")
def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code==0:
        client.subscribe("agro/v1/+/+/telemetry",qos=1)
@asynccontextmanager
async def lifespan(app):
    init_db()
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect=on_connect
    client.on_message=on_message
    client.connect_async(os.environ.get("MQTT_HOST","localhost"),1883)
    client.loop_start()
    yield
    client.disconnect()
    client.loop_stop()
app=FastAPI(title="Garden Center",version="0.4.0-dev",lifespan=lifespan)
app.include_router(inventory.router)
app.include_router(weather.router)
app.include_router(external.router)
app.include_router(journal.router)
@app.get("/")
def home():
    return FileResponse("frontend/dist/index.html")
app.mount("/assets", StaticFiles(directory="frontend/dist/assets", check_dir=False), name="assets")
@app.get("/api/health")
def health():
    with connect() as c:
        c.execute("SELECT 1")
    return {"status":"ok"}
@app.get("/api/sites")
def sites():
    with connect() as c:
        return [r["site"] for r in c.execute("SELECT id AS site FROM sites ORDER BY id")]
@app.get("/api/devices")
def devices(site: str):
    with connect() as c:
        rows=c.execute("""SELECT * FROM devices WHERE site=%s ORDER BY device""",(site,)).fetchall()
        for d in rows:
            d["online"]=d["last_seen"]>=datetime.now(timezone.utc)-timedelta(seconds=inventory.effective_policy(c,site,d["device"])["stale_seconds"])
        return rows
@app.get("/api/latest")
def latest(site: str):
    with connect() as c:
        return c.execute("""SELECT DISTINCT ON (device,sensor,metric,depth_cm) * FROM readings WHERE site=%s ORDER BY device,sensor,metric,depth_cm,ts DESC""",(site,)).fetchall()
@app.get("/api/history")
def history(site: str, hours: int=Query(24,ge=1,le=720)):
    with connect() as c:
        return c.execute("""SELECT date_bin(make_interval(secs => %s),ts,timestamptz '2000-01-01') AS ts,device,sensor,metric,depth_cm,avg(value) AS value,unit FROM readings WHERE site=%s AND ts>=now()-make_interval(hours => %s) GROUP BY 1,2,3,4,5,7 ORDER BY 1""",(max(10,hours*3600//300),site,hours)).fetchall()
@app.get("/api/issues")
def issues(site: str):
    result=[]
    with connect() as c:
        policies={d["device"]:inventory.effective_policy(c,site,d["device"]) for d in devices(site)}
    for d in devices(site):
        if d["last_seen"]<datetime.now(timezone.utc)-timedelta(seconds=policies.get(d["device"],{}).get("stale_seconds",45)):
            result.append({"severity":"critical","message":d["device"]+" offline"})
    for r in latest(site):
        p=policies.get(r["device"],{"stale_seconds":45,"frost_c":2})
        if r["ts"]<datetime.now(timezone.utc)-timedelta(seconds=p["stale_seconds"]):
            result.append({"severity":"warning","message":r["sensor"]+" stale telemetry"})
        elif r["metric"]=="air_temperature" and r["value"]<=p["frost_c"]:
            result.append({"severity":"warning","message":r["sensor"]+" near freezing"})
    return result

@app.get("/api/history/range")
def history_range(site:str,start:date,end:date,resolution:str=Query("day",pattern="^(hour|day|month)$")):
    if end<start or (end-start).days>366*40 or (resolution=="hour" and (end-start).days>366):
        raise HTTPException(422,"Invalid range; hourly maximum 367 days, daily/monthly maximum 40 years")
    with connect() as c:
        return c.execute("""SELECT date_trunc(%s,ts AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS ts,
        device,sensor,metric,depth_cm,avg(value) AS value,min(value) AS minimum,max(value) AS maximum,
        count(*) AS samples,unit FROM readings WHERE site=%s AND ts >= (%s::date::timestamp AT TIME ZONE 'UTC')
        AND ts < ((%s::date+1)::timestamp AT TIME ZONE 'UTC') GROUP BY 1,2,3,4,5,10 ORDER BY 1""",
        (resolution,site,start,end)).fetchall()
