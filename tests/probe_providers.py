"""Opt-in network probe using public test coordinates, not a private garden."""
import csv,gzip,io,json
from urllib.request import urlopen
from urllib.parse import urlencode
def load(url,params=None):
    with urlopen(url+("?" + urlencode(params) if params else ""),timeout=45) as r:return r.read()
loc={"latitude":48.1,"longitude":11.6}
common={**loc,"timezone":"UTC"}
checks=[
 ("Open-Meteo forecast",lambda:json.loads(load("https://api.open-meteo.com/v1/forecast",{**common,"hourly":"temperature_2m,soil_temperature_0cm,soil_temperature_6cm,soil_temperature_18cm,soil_temperature_54cm","forecast_days":1}))["hourly"]["time"]),
 ("Open-Meteo archive",lambda:json.loads(load("https://archive-api.open-meteo.com/v1/archive",{**common,"start_date":"2024-01-01","end_date":"2024-01-01","models":"era5_seamless","hourly":"temperature_2m,soil_temperature_0_to_7cm,soil_temperature_7_to_28cm,soil_temperature_28_to_100cm,soil_temperature_100_to_255cm"}))["hourly"]["time"]),
 ("NASA POWER",lambda:json.loads(load("https://power.larc.nasa.gov/api/temporal/hourly/point",{**loc,"start":"20240101","end":"20240101","community":"AG","parameters":"T2M,RH2M,T2MDEW,ALLSKY_SFC_SW_DWN","format":"JSON","time-standard":"UTC"}))["properties"]["parameter"]["T2M"]),
 ("Meteostat",lambda:list(csv.DictReader(io.StringIO(gzip.decompress(load("https://data.meteostat.net/hourly/2024/10637.csv.gz")).decode("utf-8-sig")))))
]
failed=[]
for name,fn in checks:
    try:
        assert fn(), "empty dataset"
        print(name+": PASS",flush=True)
    except Exception as e:
        failed.append(name)
        print(name+": FAIL: "+str(e),flush=True)
if failed:raise SystemExit("Failed: "+", ".join(failed))
