import json,time,urllib.request
BASE="http://localhost:8080"
def get(path):
    with urllib.request.urlopen(BASE+path,timeout=5) as r:
        return json.load(r)
def eventually(fn, seconds=120):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        try:
            if fn(): return
        except (OSError,ValueError): pass
        time.sleep(2)
    raise AssertionError("timed out: "+fn.__name__)
eventually(lambda:get("/api/health")["status"]=="ok")
eventually(lambda:"demo-outdoor" in get("/api/sites"))
q="?site=demo-outdoor"
eventually(lambda:any(d["online"] for d in get("/api/devices"+q)))
assert {5,10,20,40,60} <= {r["depth_cm"] for r in get("/api/latest"+q) if r["metric"]=="soil_temperature"}
assert get("/api/history"+q+"&hours=1")
with urllib.request.urlopen(BASE,timeout=5) as r:
    assert b"Garden Center" in r.read()
print("Telemetry and dashboard smoke checks passed")

def write(path,body,method="POST"):
    req=urllib.request.Request(BASE+path,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"},method=method)
    with urllib.request.urlopen(req,timeout=5) as r:return json.load(r)
prefix="/api/design/demo-outdoor"
assert get(prefix+"/sensors")
area=write(prefix+"/zones",{"name":"Test area","kind":"area","frost_c":-3,"stale_seconds":45})
bed=write(prefix+"/zones",{"name":"Test bed","kind":"bed","parent_id":area["id"]})
write(prefix+"/profiles/sim-01",{"zone_id":bed["id"]},"PUT")
assert get(prefix+"/profiles/sim-01/policy")=={"frost_c":-3,"stale_seconds":45}
point=write(prefix+"/points",{"label":"Test location","metric":"soil_temperature","depth_cm":10,"zone_id":bed["id"]})
assert point["id"] in [p["id"] for p in get(prefix+"/points")]
sensor=get(prefix+"/sensors")[0]
cal=write("/api/design/sensors/"+sensor["id"]+"/calibrations",{"metric":"air_temperature","scale":1,"offset_value":0.2})
assert get("/api/design/sensors/"+sensor["id"]+"/calibrations")[0]["id"]==cal["id"]
print("Design inventory and policy checks passed")

assert len(get("/api/external/providers"))==5
sample={"source_ref":"synthetic-test","model":"test fixture","latitude":0,"longitude":0,"rows":[{"metric":"soil_temperature","unit":"degC","value":12,"valid_time":"2020-01-01T00:00:00Z","depth_top_cm":0,"depth_bottom_cm":7}]}
saved=write("/api/external/demo-outdoor/import/copernicus-era5-land",sample)
assert get("/api/external/demo-outdoor/snapshots/"+str(saved["id"]))["payload"]["rows"][0]["value"]==12
sample["rows"]=[{"metric":"clay","unit":"g/kg","value":300,"depth_top_cm":0,"depth_bottom_cm":5}]
saved=write("/api/external/demo-outdoor/import/isric-soilgrids",sample)
assert get("/api/external/demo-outdoor/snapshots/"+str(saved["id"]))["provider"]=="isric-soilgrids"
print("External snapshot persistence checks passed")

from datetime import datetime,timezone
today=datetime.now(timezone.utc).date().isoformat()
j="/api/journal/demo-outdoor"
cycle=write(j+"/cycles",{"crop":"Tomato","variety":"Test","season":2026,"zone_id":bed["id"]})
event=write(j+"/events",{"cycle_id":cycle["id"],"event_date":today,"kind":"sowing","note":"Test"})
assert any(x["id"]==event["id"] for x in get(j+"/events?start="+today+"&end="+today))
write(j+"/events/"+event["id"],{"cycle_id":cycle["id"],"event_date":today,"kind":"germination","note":"Updated"},"PUT")
assert any(x["id"]==event["id"] and x["kind"]=="germination" for x in get(j+"/events"))
assert get("/api/history/range?site=demo-outdoor&start="+today+"&end="+today+"&resolution=day")
write(j+"/events/"+event["id"],{},"DELETE")
assert not any(x["id"]==event["id"] for x in get(j+"/events"))
print("Journal and absolute history range checks passed")
