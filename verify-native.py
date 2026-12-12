"""Exercise the installed BI library and observe a production-initiated weather delivery."""
import argparse
import json
import os
import subprocess
import time
from urllib.parse import quote

from client import request


def session(commands):
    run = subprocess.run(["docker", "compose", "exec", "-T", "sco", "iris", "session", "IRIS", "-U", "SC"],
                         input=commands + "\nhalt\n", text=True, capture_output=True, timeout=120, check=True)
    return run.stdout.splitlines()


def require_status(expression):
    lines = session('set sc=' + expression + '\nwrite !,$select(sc=1:"NATIVE_OK",1:$system.Status.GetErrorText(sc)),!')
    if "NATIVE_OK" not in lines:
        raise AssertionError(lines[-12:])


def check_recent_alerts():
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Recent alert migration check requires the disposable fixture database")
    before = request("/packing/brief")["issues"]
    assert len(before) == 10
    # Rebuild on populated data, as on an upgrade; preserve the ordered rows and all visible fields.
    require_status("##class(Packing.Install).BuildRecentIssueIndex()")
    assert request("/packing/brief")["issues"] == before
    fixture_ids = {f"PACK-RH-LIVE-2026120809{i:02}" for i in range(10)}
    alert = next(row for row in before if row["id"] in fixture_ids and row["status"].lower() == "open")
    # Only the disposable fixture is touched. Read through the application in the same
    # transaction, then roll it back before checking the public endpoint again.
    commands = (
        'tstart\n'
        'set r=##class(%SQL.Statement).%ExecDirect(,"UPDATE SC_Data.Issue SET status=? WHERE uid=?",'
        f'"closed","{alert["id"]}")\n'
        'if (r.%SQLCODE=0)&&(r.%ROWCOUNT=1) { set b=##class(%DynamicObject).%FromJSON('
        '##class(Packing.API).Dispatch("brief","",^PackingDesk("day"))) write !,"ALERT_TEST|",b.issues.%ToJSON(),! }\n'
        'trollback'
    )
    snapshots = [json.loads(line.partition("|")[2]) for line in session(commands)
                 if line.startswith("ALERT_TEST|")]
    expected = [dict(row, status="closed") if row["id"] == alert["id"] else row for row in before]
    assert snapshots == [expected], "Updated native status or top-ten ordering differs"
    assert request("/packing/brief")["issues"] == before
    print("Recent alert index rebuilt on existing issues; ordered native details and status updates verified.")


def check_episode():
    """Exercise the native issue lifecycle without changing the fixture cube or history."""
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Weather episode checks require the disposable fixture database")
    earlier = request("/packing/alerts")
    commands = ["tstart"]
    def record(action, value):
        literal = value.replace('"', '""')
        commands.append(f'set result=##class(Packing.API).Dispatch("{action}","{literal}","") '
                        'write !,"EPISODE|",result,!')

    def point(minute, rh):
        doc = dict(source="Open-Meteo", latitude=40.26407, longitude=-76.79541, utc_offset_seconds=0,
                   current_units={"relative_humidity_2m": "%"},
                   current={"time": "2026-12-10T" + minute, "relative_humidity_2m": rh})
        record("weather", json.dumps(doc))

    # One old issue must still be visible after closing the ten most recently seeded fixtures.
    commands.append('set r=##class(%SQL.Statement).%ExecDirect(,'
                    '"UPDATE SC_Data.Issue SET status=? WHERE uid LIKE ?","closed","PACK-RH-LIVE-2026120809%")')
    record("alerts", "live")
    point("10:00", 75)
    point("10:15", 80)
    point("10:30", 74.99)
    point("10:45", 84)
    commands.append('set r=##class(%SQL.Statement).%ExecDirect(,'
                    '"UPDATE SC_Data.Issue SET status=? WHERE uid=?","closed","PACK-RH-LIVE-202612101045")')
    point("10:45", 84)
    point("11:00", 81)
    point("11:30", 82)
    record("alerts", "live")
    commands.append("trollback")
    data = [json.loads(s.partition("|")[2]) for s in session("\n".join(commands)) if s.startswith("EPISODE|")]
    assert len(data) == 9, data
    assert [i["id"] for i in data[0]["issues"]] == ["PACK-RH-LIVE-202612090800"]
    assert [row["issue"] for row in data[1:-1]] == [
        "PACK-RH-LIVE-202612101000", "PACK-RH-LIVE-202612101000", None,
        "PACK-RH-LIVE-202612101045", "PACK-RH-LIVE-202612101045",
        "PACK-RH-LIVE-202612101100", "PACK-RH-LIVE-202612101130"]
    assert [i["id"] for i in data[-1]["issues"]] == [
        "PACK-RH-LIVE-202612090800", "PACK-RH-LIVE-202612101000",
        "PACK-RH-LIVE-202612101100", "PACK-RH-LIVE-202612101130"]
    assert request("/packing/alerts") == earlier
    print("Open queue, continuous high, low reset, closed replay, interval gap and rollback verified.")


def check_dashboard(live_peak):
    root = "/api/deepsee/v3/SC/Data/"
    data = request(root + "GetDashboard/" + quote("Packing Warehouse.dashboard"))
    assert not data["Info"]["Error"]
    board = data["Result"]
    widgets = {widget["name"]: widget for widget in board["widgets"]}
    assert board["fullName"] == "Packing Warehouse.dashboard" and set(widgets) == {"Suppliers", "Humidity", "Dispatch", "Stock"}
    targets = {"Dispatch": "/packing/", "Stock": "/packing/#inventory",
               "Suppliers": "/packing/#suppliers", "Humidity": "/packing/#humidity"}
    for name, url in targets.items():
        assert any(control["targetProperty"] == url for control in widgets[name]["controls"])
    brief = request("/packing/brief")
    expected = {s["code"]: [100*s["onTime"]/s["due"], s["due"]] for s in brief["suppliers"]}
    assert min(expected, key=lambda code: expected[code][0]) == "SUP-0005"
    for widget, values in [
        ("Suppliers", expected),
        ("Humidity", {"Open-Meteo": [live_peak], "Demo replay": [83]}),
        ("Dispatch", {"Ready": [117, 144], "Waiting": [23, 42]}),
        ("Stock", {"Eligible": [54, 49666], "Expired": [10, 7691], "Short dated": [55, 65426]}),
    ]:
        pivot = widgets[widget]["dataSource"]
        data = request(root + "PivotExecute", {"PIVOT": pivot.removesuffix(".pivot"), "WAIT": 1})
        assert not data["Info"]["Error"] and int(data["Info"]["ResultsComplete"]) == 1
        result = data["Result"]
        labels = [row["Members"][0]["Name"] for row in result["Axes"][1]["Tuples"]]
        cells = [float(cell["ValueLogical"]) for cell in result["CellData"]]
        width = int(data["Info"]["ColCount"])
        assert len(labels) == len(values) and set(labels) == set(values)
        assert width == len(next(iter(values.values()))) and len(cells) == len(labels)*width
        for row, label in enumerate(labels):
            for actual, wanted in zip(cells[row*width:(row+1)*width], values[label]):
                assert abs(actual-wanted) < 0.11, (pivot, label, actual, wanted)
    print("All four native pivots agree with the order, stock, receipt and weather values.")


def check_collector(deferred):
    def receipt():
        lines = session('write !,"RECEIPT|",$get(^PackingDesk("lastAutomaticReceipt")),!')
        return next(line.partition("|")[2] for line in lines if line.startswith("RECEIPT|"))

    if deferred:
        assert not receipt(), "Expected a fresh verification database with collection deferred"
        require_status("##class(Packing.Install).StartWeather()")
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        saved = receipt()
        if saved:
            break
        time.sleep(2)
    else:
        raise AssertionError("No automatic Open-Meteo receipt within 100 seconds; inspect the SC production event log")
    saved = json.loads(saved)
    assert saved["source"] == "Open-Meteo" and 0 <= saved["rh"] <= 100
    assert request("/packing/brief")["weather"] == saved
    if saved["rh"] >= 75:
        uid = saved["issue"]
        assert uid.startswith("PACK-RH-LIVE-")
        issue = request("/api/SC/scdata/v1/issues/" + uid)
        assert issue["impactedObjectId"] == "LOC-WARE-001" and issue["status"]
    else:
        assert saved["issue"] is None
    # Hold external weather constant while replaying the original load protocol.
    if deferred:
        require_status('##class(Ens.Director).EnableConfigItem("Packing.WeatherService",0,1)')
    print("Automatic SCO weather receipt verified:", saved)
    return saved


def check_profile():
    subprocess.run(["docker", "compose", "cp", "profile_brief.py", "sco:/tmp/packing-desk/profile_brief.py"], check=True)
    lines = session('do ##class(%SYS.Python).Import("sys").path.insert(0,"/tmp/packing-desk")\n'
                    'set report=##class(%SYS.Python).Import("profile_brief")\n'
                    'set marker=report.profile() write !,marker,!')
    for line in lines:
        if "BRIEF_" in line:
            print(line)
    if "BRIEF_PROFILE_OK" not in lines:
        raise AssertionError(lines[-12:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=("features", "profile", "judge"))
    mode = parser.parse_args().check
    if mode == "profile":
        check_profile()
    elif mode == "judge":
        if os.environ.get("PACKING_CI_FIXTURES") == "1":
            raise RuntimeError("Judge mode requires a regular installation")
        saved = check_collector(deferred=False)
        peak = float(request("/api/SC/scbi/v1/kpi/values/PackingHumidityPeak")["values"][0]["value"])
        assert saved["rh"] <= peak <= 100
        check_dashboard(peak)
    else:
        check_recent_alerts()
        check_episode()
        check_dashboard(76)
        check_collector(deferred=True)
