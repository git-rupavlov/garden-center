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
