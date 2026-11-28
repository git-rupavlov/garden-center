"""External datasets: immutable retrieval snapshots, separate from sensor observations."""
import csv,gzip,io,json,math,re
from datetime import date,datetime,timezone
from urllib.parse import urlencode
from urllib.request import urlopen
from fastapi import APIRouter,HTTPException,Query
from pydantic import BaseModel,Field
from psycopg.types.json import Jsonb
from inventory import connect
router=APIRouter(prefix="/api/external",tags=["External datasets"])
PROVIDERS=[
 {"id":"open-meteo","mode":"live","class":"forecast/reanalysis","url":"https://open-meteo.com/en/docs"},
 {"id":"copernicus-era5-land","mode":"csv import","class":"reanalysis","url":"https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries"},
 {"id":"meteostat","mode":"station-year download","class":"station series","url":"https://dev.meteostat.net/data/timeseries/hourly.html"},
 {"id":"nasa-power","mode":"live","class":"modeled historical","url":"https://power.larc.nasa.gov/docs/services/api/temporal/hourly/"},
 {"id":"isric-soilgrids","mode":"raster sample import","class":"modeled soil properties","url":"https://docs.isric.org/globaldata/soilgrids/"}]
def initialize(c):
    c.execute("""CREATE TABLE IF NOT EXISTS external_snapshots(
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      site text NOT NULL REFERENCES sites(id),provider text NOT NULL,
      data_class text NOT NULL,model text NOT NULL,source_ref text NOT NULL,
      retrieved_at timestamptz NOT NULL DEFAULT now(),
      metadata jsonb NOT NULL,payload jsonb NOT NULL);
      CREATE INDEX IF NOT EXISTS external_site_idx ON external_snapshots(site,provider,retrieved_at DESC);""")
def store(site,provider,kind,model,source,metadata,payload):
    with connect() as c:
        return c.execute("""INSERT INTO external_snapshots(site,provider,data_class,model,source_ref,metadata,payload)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id,retrieved_at""",(site,provider,kind,model,source,Jsonb(metadata),Jsonb(payload))).fetchone()
def location(site):
    with connect() as c:row=c.execute("SELECT latitude,longitude FROM sites WHERE id=%s",(site,)).fetchone()
    if not row:raise HTTPException(404,"Unknown site")
    return row
def download(url):
    try:
        with urlopen(url,timeout=35) as r:
            data=r.read(25_000_001)
        if len(data)>25_000_000:raise ValueError("Response too large")
        return data
    except (OSError,ValueError) as e:raise HTTPException(502,"Provider download failed") from e
@router.get("/providers")
def providers():return PROVIDERS
@router.get("/{site}/snapshots")
def snapshots(site:str,limit:int=Query(50,ge=1,le=200)):
    with connect() as c:return c.execute("SELECT id,site,provider,data_class,model,source_ref,retrieved_at,metadata FROM external_snapshots WHERE site=%s ORDER BY id DESC LIMIT %s",(site,limit)).fetchall()
@router.get("/{site}/snapshots/{snapshot_id}")
def snapshot(site:str,snapshot_id:int):
    with connect() as c:row=c.execute("SELECT * FROM external_snapshots WHERE site=%s AND id=%s",(site,snapshot_id)).fetchone()
    if not row:raise HTTPException(404,"Snapshot not found")
    return row
@router.post("/{site}/nasa-power")
def nasa(site:str,start:date,end:date):
    loc=location(site)
    if None in loc.values():raise HTTPException(422,"Site coordinates required")
    if not 0<=(end-start).days<=30 or end>=datetime.now(timezone.utc).date():raise HTTPException(422,"Select up to 31 historical days")
    url="https://power.larc.nasa.gov/api/temporal/hourly/point"
    params={**loc,"start":start.strftime("%Y%m%d"),"end":end.strftime("%Y%m%d"),"community":"AG","parameters":"T2M,RH2M,T2MDEW,ALLSKY_SFC_SW_DWN","format":"JSON","time-standard":"UTC"}
    try:
        raw=json.loads(download(url+"?"+urlencode(params)))
        series=raw["properties"]["parameter"]
        if not series:raise ValueError("Empty series")
    except (KeyError,TypeError,ValueError) as e:raise HTTPException(502,"Invalid POWER response") from e
    return store(site,"nasa-power","modeled historical","POWER",url,{"request":params,"time_standard":"UTC","fill_value":raw.get("header",{}).get("fill_value",-999)},raw)
@router.post("/{site}/meteostat")
def meteostat(site:str,station:str=Query(pattern=r"^[A-Za-z0-9]{5}$"),year:int=Query(ge=1900,le=2100)):
    location(site)
    url=f"https://data.meteostat.net/hourly/{year}/{station}.csv.gz"
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(download(url))) as f: raw=f.read(20_000_001)
        if len(raw)>20_000_000:raise ValueError("Expanded file too large")
        reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows=list(reader)
        if not rows or not reader.fieldnames:raise ValueError("Empty station data")
    except (OSError,UnicodeError,ValueError,csv.Error) as e:raise HTTPException(502,"Invalid station CSV") from e
    return store(site,"meteostat","station series","hourly bulk",url,{"station":station,"year":year,"site_coordinates_not_station_coordinates":True,"quality":"provider series may include estimated values"}, {"columns":reader.fieldnames,"rows":rows})
class ImportRow(BaseModel):
    metric:str=Field(min_length=1,max_length=100)
    unit:str=Field(min_length=1,max_length=40)
    value:float=Field(allow_inf_nan=False)
    valid_time:datetime|None=None
    depth_top_cm:int|None=Field(default=None,ge=0)
    depth_bottom_cm:int|None=Field(default=None,ge=0)
class ImportData(BaseModel):
    source_ref:str=Field(min_length=1,max_length=500)
    model:str=Field(min_length=1,max_length=100)
    latitude:float=Field(ge=-90,le=90)
    longitude:float=Field(ge=-180,le=180)
    rows:list[ImportRow]=Field(min_length=1,max_length=20000)
@router.post("/{site}/import/{provider}")
def import_data(site:str,provider:str,p:ImportData):
    location(site)
    if provider not in ("copernicus-era5-land","isric-soilgrids"):raise HTTPException(422,"Unsupported import provider")
    for row in p.rows:
        if provider=="copernicus-era5-land" and (row.valid_time is None or row.valid_time.utcoffset() is None):raise HTTPException(422,"Timezone-aware valid_time required")
        if (row.depth_top_cm is None)!=(row.depth_bottom_cm is None) or (row.depth_top_cm is not None and row.depth_top_cm>=row.depth_bottom_cm):raise HTTPException(422,"Invalid depth interval")
        if provider=="isric-soilgrids" and row.depth_top_cm is None:raise HTTPException(422,"Soil depth interval required")
    return store(site,provider,"reanalysis" if provider=="copernicus-era5-land" else "modeled soil properties",p.model,p.source_ref,{"latitude":p.latitude,"longitude":p.longitude,"imported":True},{"rows":[x.model_dump(mode="json") for x in p.rows]})
