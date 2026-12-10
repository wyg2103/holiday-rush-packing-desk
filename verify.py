"""Black-box checks against the running IRIS app, native KPI and Issue APIs."""
import base64
import json
import os
import urllib.error
import urllib.request
from client import BASE, request
from weather import ingest


def expect_error(path, status, error, payload=None):
    try:
        request(path, payload)
    except urllib.error.HTTPError as exc:
        assert exc.code == status and json.load(exc)["error"] == error
    else:
        raise AssertionError(path)


b = request("/packing/brief")
expected = [(237,219,67),(221,128,72),(209,178,71),(195,173,69),(199,111,67),(206,197,64)]
promise_counts = [(169,307),(165,297),(185,285),(160,265),(153,270),(162,270)]
for supplier, counts, promises in zip(sorted(b["suppliers"], key=lambda s:s["code"]), expected, promise_counts, strict=True):
    assert (supplier["due"],supplier["onTime"],supplier["split"]) == counts, supplier
    assert (supplier["commitments"]["onTime"], supplier["commitments"]["due"]) == promises
    kpi = "PackingOTD" + supplier["code"].replace("-", "")
    value = request("/api/SC/scbi/v1/kpi/values/" + kpi)["values"][0]["value"]
    assert abs(float(value) - 100*counts[1]/counts[0]) < 0.11, (kpi, value, counts)
print("All six native Business KPI values agree with full-quantity PO receipt counts.")

lot = request("/packing/lots/PART006?shipDate=2026-12-11")
assert (lot["lot"], lot["available"],lot["remainingDays"]) == ("ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74",250,30), lot
assert request("/packing/lots/PART006?shipDate=2026-12-19")["lot"] == lot["lot"]
expect_error("/packing/lots/UNKNOWN?shipDate=2026-12-11",404,"no_eligible_lot")
expect_error("/packing/lots/PART006?shipDate=2026-02-30",400,"invalid_ship_date")
try:
    following = request("/packing/lots/PART006?shipDate=2026-12-20")
    assert following["lot"] != lot["lot"] and following["remainingDays"] > 21
except urllib.error.HTTPError as exc:
    assert exc.code == 404
print("FEFO verified at 22 and 21 days; malformed dates and empty inventory verified.")

normal = {"source":"Demo replay","latitude":40.26407,"longitude":-76.79541,"utc_offset_seconds":0,
          "current_units":{"relative_humidity_2m":"%"},"current":{"time":"2026-12-11T10:00","relative_humidity_2m":54}}
assert request("/packing/weather", normal)["issue"] is None
expect_error("/packing/weather",400,"invalid_weather_observation",{"current":{}})
first = ingest(True)
again = ingest(True)
assert first["issue"] == again["issue"] and first["issue"]
native = request("/api/SC/scdata/v1/issues/" + first["issue"])
peak = request("/api/SC/scbi/v1/kpi/values/PackingHumidityPeak")["values"][0]["value"]
assert float(peak) >= 83, peak
assert native["impactedObjectId"] == b["warehouse"]["id"] and native["status"].lower() == "open", native
after = request("/packing/brief")
assert after["weather"]["rh"] == 83 and sum(i["id"] == first["issue"] for i in after["issues"]) == 1
print("High humidity created one native SCO issue; normal RH and duplicate replay verified.")

auth = base64.b64encode((os.environ.get("PACKING_USER","SuperUser")+":"+os.environ["PACKING_PASSWORD"]).encode()).decode()
with urllib.request.urlopen(urllib.request.Request(BASE+"/packing/",headers={"Authorization":"Basic "+auth})) as res:
    html = res.read().decode()
assert all(s in html for s in ("Call suppliers","Release a lot","Hold short-dated stock","Inspect humidity exposure"))
assert sum(h["lots"] for h in after["holds"]) == 62
assert sum(h["units"] for h in after["holds"]) == 69660
assert len(after["items"])
print("The warehouse dashboard, action data and native issue readback are available.")
