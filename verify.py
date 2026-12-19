"""Black-box checks against the running IRIS app, native KPI and Issue APIs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic
import base64
import json
import os
import subprocess
import urllib.error
import urllib.request
from client import BASE, request
from weather import ingest


def issue_count(uid):
    # Query the installed SC database directly. The shift brief only lists ten recent issues.
    assert uid in ("PACK-RH-DEMO-202612111200", "PACK-RH-LIVE-202612090800")
    commands = (
        'set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) AS N FROM SC_Data.Issue WHERE uid=?",'
        f'"{uid}")\n'
        'if r.%Next() write !,"PACKING_COUNT=",r.%Get("N"),!\nhalt\n'
    )
    session = subprocess.run(
        ["docker", "compose", "exec", "-T", "sco", "iris", "session", "IRIS", "-U", "SC"],
        input=commands, capture_output=True, text=True, timeout=45, check=True,
        cwd=os.path.dirname(os.path.abspath(__file__)),
    )
    counts = [line for line in session.stdout.splitlines() if line.startswith("PACKING_COUNT=")]
    assert len(counts) == 1, (uid, counts)
    return int(counts[0].split("=")[1])


def expect_error(path, status, error, payload=None):
    try:
        request(path, payload)
    except urllib.error.HTTPError as exc:
        assert exc.code == status and json.load(exc)["error"] == error
    else:
        raise AssertionError(path)


b = request("/packing/brief")
assert request("/packing/warehouse") == b["warehouse"]
expected = [(237,219,67),(221,128,72),(209,178,71),(195,173,69),(199,111,67),(206,197,64)]
promise_counts = [(169,307),(165,297),(185,285),(160,265),(153,270),(162,270)]
for supplier, counts, promises in zip(sorted(b["suppliers"], key=lambda s:s["code"]), expected, promise_counts, strict=True):
    assert (supplier["due"],supplier["onTime"],supplier["split"]) == counts, supplier
    assert (supplier["commitments"]["onTime"], supplier["commitments"]["due"]) == promises
    kpi = "PackingOTD" + supplier["code"].replace("-", "")
    value = request("/api/SC/scbi/v1/kpi/values/" + kpi)["values"][0]["value"]
    assert abs(float(value) - 100*counts[1]/counts[0]) < 0.11, (kpi, value, counts)
print("All six native Business KPI values agree with full-quantity PO receipt counts.")

def native_value(name):
    return float(request("/api/SC/scbi/v1/kpi/values/" + name)["values"][0]["value"])


assert abs(native_value("PackingReady") - 100 * 117 / 140) < 0.01
assert native_value("PackingShortDated") == 65426
assert b["defaultDay"] == "2026-12-14"
assert [(r["code"], r["openOrders"], r["missing"]) for r in b["suppliers"] if r["code"] in ("SUP-0005", "SUP-0003")] == [
    ("SUP-0005", 3, 1020), ("SUP-0003", 8, 4630)]
for path in ("brief", "plan", "holds/PART006", "lots/PART006"):
    for bad in ("", "20261214", "2026-02-29", "9999-12-31"):
        expect_error("/packing/" + path + "?shipDate=" + bad, 400, "invalid_ship_date")
    expect_error("/packing/" + path + "?shipDate=2026-12-10", 400, "before_inventory_snapshot")
expect_error("/packing/plan?scenario=unrecognized", 400, "unknown_scenario")
for units in ("0", "441", "2.5", "-1"):
    expect_error("/packing/plan?scenario=line:d9882c88-e199-4d8b-a7c6-42243814230c-30:" + units,
                 400, "unknown_scenario")
expect_error("/packing/alerts?source=unknown", 400, "invalid_alert_cursor")
expect_error("/packing/alerts?source=live&after=PACK-RH-DEMO-202612111200", 400, "invalid_alert_cursor")
print("Two dispatch and shelf-life KPIs and REST error contracts match the pinned snapshot.")

lot = request("/packing/lots/PART006?shipDate=2026-12-11")
assert (lot["lot"], lot["available"],lot["remainingDays"]) == ("ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74",250,30), lot
assert request("/packing/lots/PART006") == lot
assert lot["inventoryId"] == lot["lot"]  # The starter CSV supplies a single identifier.
held = request("/packing/holds/PART006")
assert [(r["lot"], r["expires"], r["available"]) for r in held] == [
    ("372c1c4a-8e8c-4073-8847-c591e4355023", "2026-12-19", 780),
    ("91befc82-0db9-4f84-9598-06d004377434", "2026-12-24", 920),
    ("6f26d1d3-4d7d-4430-ba80-458ca83ffc97", "2026-12-30", 1149),
], held
assert request("/packing/holds/UNKNOWN") == []
assert request("/packing/lots/PART006?shipDate=2026-12-19")["lot"] == lot["lot"]
expect_error("/packing/lots/UNKNOWN?shipDate=2026-12-11",404,"no_eligible_lot")
expect_error("/packing/lots/PART006?shipDate=2026-02-30",400,"invalid_ship_date")
following = request("/packing/lots/PART006?shipDate=2026-12-20")
assert (following["lot"], following["available"], following["expires"], following["remainingDays"]) == (
    "37cc8de1-a77f-4486-a07b-b07cfdb335d2", 670, "2027-01-11", 22), following
expect_error("/packing/lots/PART015?shipDate=2026-10-01",400,"before_inventory_snapshot")
expect_error("/packing/lots/PART006?shipDate=2026-12-10",400,"before_inventory_snapshot")
expect_error("/packing/lots/PART006?shipDate=2035-01-01",404,"no_eligible_lot")
print("FEFO verified at 22 and 21 days; malformed dates and empty inventory verified.")

normal = {"source":"Demo replay","latitude":40.26407,"longitude":-76.79541,"utc_offset_seconds":0,
          "current_units":{"relative_humidity_2m":"%"},"current":{"time":"2026-12-11T10:00","relative_humidity_2m":54}}
assert request("/packing/weather", normal)["issue"] is None
expect_error("/packing/weather",400,"invalid_weather_observation",{"current":{}})
def reading(time, rh):
    return dict(normal, current={"time": time, "relative_humidity_2m": rh})

for _ in range(2):
    expect_error("/packing/weather",400,"invalid_weather_observation",reading("2026-12-11T09:59", 74.999))
assert request("/packing/weather", reading("2026-12-11T09:59", 74.99))["issue"] is None
at_limit = reading("2026-12-11T09:58", 75)
event = request("/packing/weather", at_limit)
assert event["issue"] and request("/packing/weather", at_limit) == event
expect_error("/packing/weather",400,"conflicting_observation",reading("2026-12-11T09:58", 76))
demo_uid = "PACK-RH-DEMO-202612111200"
issue_path = "/api/SC/scdata/v1/issues/" + demo_uid
previous_status = request(issue_path)["status"] if issue_count(demo_uid) else "open"
first = ingest(True)
again = ingest(True)
assert first == again and first["issue"] == demo_uid
native = request(issue_path)
assert native["impactedObjectId"] == b["warehouse"]["id"] and native["status"].lower() == previous_status.lower(), native
assert issue_count(demo_uid) == 1, demo_uid
after = request("/packing/brief")
assert after["replay"]["time"] >= first["time"]
if after["replay"]["time"] == first["time"]:
    assert after["replay"] == first
print("High humidity created one native SCO issue; normal RH and duplicate replay verified.")

# Only seed synthetic live-channel inputs in the disposable Actions database.
if os.environ.get("PACKING_CI_FIXTURES") == "1":
    assert after["weather"] == first
    def send_live(time, rh):
        payload = dict(normal, source="Open-Meteo", current={"time": time, "relative_humidity_2m": rh})
        return request("/packing/weather", payload)

    future = dict(reading("2099-01-01T00:00", 80), source="Open-Meteo")
    expect_error("/packing/weather", 400, "invalid_weather_observation", future)
    expected_live = send_live("2026-12-09T09:00", 65)
    assert float(request("/api/SC/scbi/v1/kpi/values/PackingHumidityPeak")["values"][0]["value"]) == 65

    # Send the same previously unseen observation from independent HTTP requests.
    start = Barrier(3)
    def submit_duplicate():
        start.wait(timeout=10)
        begin = monotonic()
        try:
            result = send_live("2026-12-09T08:00", 76)
        except urllib.error.HTTPError as exc:
            if exc.code != 503:
                raise
            result = None
        return result, monotonic() - begin

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(submit_duplicate) for _ in range(3)]
        attempts = [future.result() for future in futures]

    busy = 0
    expected_uid = "PACK-RH-LIVE-202612090800"
    for result, elapsed in attempts:
        if result is None:
            busy += 1
            result = send_live("2026-12-09T08:00", 76)
        assert result["issue"] == expected_uid and result["rh"] == 76, result
    assert busy < len(attempts), "All initial concurrent requests were rejected"
    saved = request("/api/SC/scdata/v1/issues/" + expected_uid)
    assert saved["impactedObjectId"] == b["warehouse"]["id"] and saved["status"].lower() == "open"
    print("Concurrent POST times (s):", [round(seconds, 3) for _, seconds in attempts], "503 retries:", busy)
    ingest(True)
    mixed = request("/packing/brief")
    assert issue_count(expected_uid) == 1, expected_uid
    assert mixed["weather"] == expected_live and mixed["replay"] == first, mixed["weather"]
    peak = request("/api/SC/scbi/v1/kpi/values/PackingHumidityPeak")["values"][0]["value"]
    assert float(peak) == 76, peak

    # Older observation times preserve the latest reading while new issues fill the shift brief.
    write_times = []
    for minute in range(10):
        start_write = monotonic()
        send_live(f"2026-12-08T09:{minute:02}", 75)
        write_times.append(monotonic() - start_write)
    print("Ten distinct humidity POSTs including cube sync (s):", [round(t, 3) for t in write_times])
    recent = request("/packing/brief")["issues"]
    assert len(recent) == 10 and all(i["id"] != demo_uid for i in recent)
    feed = request("/packing/readings")
    assert feed["collector"]["attempts"] == 0 and feed["collector"]["receipt"] is None
    assert feed["stale"] and feed["liveAgeMinutes"] >= 30 and feed["issues"] == recent
    alerts = request("/packing/alerts")
    assert alerts["total"] == 11 and len(alerts["issues"]) == 10
    assert [i["id"] for i in alerts["issues"]] == [f"PACK-RH-LIVE-2026120809{m:02}" for m in range(10)]
    assert alerts["next"] == alerts["issues"][-1]["id"]
    tail = request("/packing/alerts?after=" + alerts["next"])
    assert [issue["id"] for issue in tail["issues"]] == [expected_uid] and tail["next"] is None
    assert all(row["id"].startswith("PACK-RH-DEMO-") for row in request("/packing/alerts?source=replay")["issues"])
    assert ingest(True) == first
    assert request(issue_path)["status"] == native["status"] and issue_count(demo_uid) == 1

    import runpy
    runpy.run_path(os.path.join(os.path.dirname(__file__), "verify-decisions.py"), run_name="__main__")

auth = base64.b64encode((os.environ.get("PACKING_USER","SuperUser")+":"+os.environ["PACKING_PASSWORD"]).encode()).decode()
with urllib.request.urlopen(urllib.request.Request(BASE+"/packing/",headers={"Authorization":"Basic "+auth})) as res:
    html = res.read().decode()
assert all(s in html for s in ("Dispatch plan","Release a lot","Hold short-dated stock","Inspect humidity exposure"))
assert "Packing Desk · CrunchCo" in html, "The gateway did not preserve the dashboard title"
assert sum(h["lots"] for h in after["holds"]) == 62
assert sum(h["units"] for h in after["holds"]) == 69660
assert len(after["items"])
print("The warehouse dashboard, action data and native issue readback are available.")
