"""Exercise the installed BI library and observe a production-initiated weather delivery."""
import argparse
import json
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


def check_dashboard():
    root = "/api/deepsee/v3/SC/Data/"
    data = request(root + "GetDashboard/" + quote("Packing Warehouse.dashboard"))
    assert not data["Info"]["Error"]
    board = data["Result"]
    widgets = {widget["name"]: widget for widget in board["widgets"]}
    assert board["fullName"] == "Packing Warehouse.dashboard" and set(widgets) == {"Suppliers", "Humidity"}
    assert any(control["targetProperty"] == "/packing/" for control in widgets["Humidity"]["controls"])
    brief = request("/packing/brief")
    expected = {s["code"]: [100*s["onTime"]/s["due"], s["due"]] for s in brief["suppliers"]}
    for widget, values in [("Suppliers", expected), ("Humidity", {"Open-Meteo": [76], "Demo replay": [83]})]:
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
    print("Imported dashboard executed both saved pivots: six supplier rows and separate live/replay peaks.")


def check_collector():
    def receipt():
        lines = session('write !,"RECEIPT|",$get(^PackingDesk("lastAutomaticReceipt")),!')
        return next(line.partition("|")[2] for line in lines if line.startswith("RECEIPT|"))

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
        uid = "PACK-RH-LIVE-" + saved["time"].translate(str.maketrans("", "", "-:T"))
        assert saved["issue"] == uid
        issue = request("/api/SC/scdata/v1/issues/" + uid)
        assert issue["impactedObjectId"] == "LOC-WARE-001" and issue["status"]
    else:
        assert saved["issue"] is None
    # Hold external weather constant while replaying the original load protocol.
    require_status('##class(Ens.Director).EnableConfigItem("Packing.WeatherService",0,1)')
    print("Automatic SCO weather receipt verified:", saved)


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
    parser.add_argument("check", choices=("features", "profile"))
    if parser.parse_args().check == "profile":
        check_profile()
    else:
        check_dashboard()
        check_collector()
