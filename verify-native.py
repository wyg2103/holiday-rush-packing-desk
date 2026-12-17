"""Exercise the installed BI library and observe a production-initiated weather delivery."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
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
    point("10:30", 74.99)
    point("10:15", 80)  # Delayed, between an open incident and its first low reading.
    point("10:15", 80)
    point("10:45", 84)
    commands.append('set r=##class(%SQL.Statement).%ExecDirect(,'
                    '"UPDATE SC_Data.Issue SET status=? WHERE uid=?","closed","PACK-RH-LIVE-202612101045")')
    point("10:45", 84)
    point("11:00", 81)
    point("11:30", 82)
    record("alerts", "live")
    commands.append("trollback")
    data = [json.loads(s.partition("|")[2]) for s in session("\n".join(commands)) if s.startswith("EPISODE|")]
    assert len(data) == 10, data
    assert [i["id"] for i in data[0]["issues"]] == ["PACK-RH-LIVE-202612090800"]
    assert [row["issue"] for row in data[1:-1]] == [
        "PACK-RH-LIVE-202612101000", None, "PACK-RH-LIVE-202612101000", "PACK-RH-LIVE-202612101000",
        "PACK-RH-LIVE-202612101045", "PACK-RH-LIVE-202612101045",
        "PACK-RH-LIVE-202612101100", "PACK-RH-LIVE-202612101130"]
    assert [i["id"] for i in data[-1]["issues"]] == [
        "PACK-RH-LIVE-202612090800", "PACK-RH-LIVE-202612101000",
        "PACK-RH-LIVE-202612101100", "PACK-RH-LIVE-202612101130"]
    assert request("/packing/alerts") == earlier
    print("Open queue, delayed high, retry, low reset, closed replay, interval gap and rollback verified.")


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
    assert any(control["targetProperty"] == "/packing/#interfaces" for control in widgets["Humidity"]["controls"])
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


def check_inventory_refresh():
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Inventory fixtures require an isolated installation")
    before = request("/packing/plan")
    commands = ['tstart']
    def execute(sql):
        commands.append(f'set r=##class(%SQL.Statement).%ExecDirect(,"{sql}") '
                        'write !,"STOCK|",r.%SQLCODE,"|",r.%ROWCOUNT,!')
    def count(table, where):
        sql = f"SELECT COUNT(*) AS N FROM {table} WHERE {where}"
        commands.append(f'set r=##class(%SQL.Statement).%ExecDirect(,"{sql}") '
                        'if r.%Next() write !,"STOCK|",r.%Get("N"),!')

    execute("INSERT INTO SC_Data.ProductInventory (uid,siteLocationId,productId,quantity,quantityUom,expirationDate) "
            "VALUES ('TEST-UNLABELLED','LOC-WARE-001','PART006',12,'Each','2027-01-05 00:00:00')")
    commands.append('write !,"PICK|",##class(Packing.API).Dispatch("lot","PART006","2026-12-14"),!')
    commands.append('do ##class(Packing.API).Seed()')
    count("Packing.StockFact", "InventoryKey='TEST-UNLABELLED' AND StockBand='Check label' AND Units=12")
    execute("UPDATE SC_Data.ProductInventory SET quantityReserved=12 WHERE uid='TEST-UNLABELLED'")
    execute("INSERT INTO Packing.DispatchFact (OrderKey,Outcome,Baskets,ReadyScore) VALUES ('TEST-OLD','Ready',1,100)")
    commands.append('do ##class(Packing.API).Seed()')
    count("Packing.StockFact", "InventoryKey='TEST-UNLABELLED'")
    count("Packing.DispatchFact", "OrderKey='TEST-OLD'")
    count("SC_Data.ProductInventory", "uid='TEST-UNLABELLED' AND quantityReserved=12")
    count("Packing.StockFact", "Units>0")
    count("Packing.DispatchFact", "Baskets>0")
    commands.append("trollback")
    lines = session("\n".join(commands))
    pick, = [json.loads(row.partition("|")[2]) for row in lines if row.startswith("PICK|")]
    assert pick["lot"] == "ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74"
    checks = [row[6:] for row in lines if row.startswith("STOCK|")]
    assert checks == ["0|1","1","0|1","0|1","0","0","1","119","140"], checks
    assert request("/packing/plan") == before
    print("Unlabelled lot skipped, derived facts refreshed, native reservation preserved, test rolled back.")


def check_poll_errors():
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Error injection requires a fresh disposable installation")
    before = request("/packing/readings")["collector"]
    assert before["attempts"] == 0 and before["stale"] and before["receipt"] is None
    commands = ["tstart"]
    for cause in ("network", "provider", "invalid", "network", "store"):
        trace = '{"tries":[429,503,503]}' if cause == "provider" else "{}"
        commands.append(f'set trace={trace} do ##class(Packing.WeatherService).Record("{cause}","",trace.%ToJSON())')
    commands.extend([
        'set q=##class(%DynamicObject).%FromJSON(##class(Packing.API).Dispatch("readings","",""))',
        'write !,"POLL_TEST|",q.collector.%ToJSON(),!',
        'set saved={"time":"2026-12-11T12:00","rh":72,"source":"Open-Meteo","issue":null}',
        'set trace={"tries":[502,"ok"]}',
        'do ##class(Packing.WeatherService).Record("success",saved.%ToJSON(),trace.%ToJSON())',
        'set q=##class(%DynamicObject).%FromJSON(##class(Packing.API).Dispatch("readings","",""))',
        'write !,"RECOVERY|",q.collector.%ToJSON(),!',
        'for i=1:1:96 do ##class(Packing.WeatherService).Record("success",saved.%ToJSON(),trace.%ToJSON())',
        'set q=##class(%DynamicObject).%FromJSON(##class(Packing.API).Dispatch("readings","",""))',
        'write !,"HISTORY|",q.collector.history.%Size(),"|",q.collector.attempts,!',
        'set q=##class(%DynamicObject).%FromJSON(##class(Packing.API).Dispatch("brief","",^PackingDesk("day")))',
        'write !,"BRIEF|",q.collector.%IsDefined("history"),"|",q.collector.attempts,!',
        "trollback"
    ])
    lines = session("\n".join(commands))
    summary, = [json.loads(row.partition("|")[2]) for row in lines if row.startswith("POLL_TEST|")]
    assert summary["errors"] == dict(network=2, provider=1, invalid=1, store=1)
    assert summary["outcome"] == summary["reason"] == "store" and summary["lastFailure"]
    assert summary["attempts"] == summary["failed"] == 5 and not summary["successes"]
    assert summary["lastHttpStatus"] == 503 and summary["history"][1]["tries"] == [429, 503, 503]
    recovered, = [json.loads(row.partition("|")[2]) for row in lines if row.startswith("RECOVERY|")]
    assert recovered["retryPolls"] == 2 and recovered["retrySuccesses"] == 1
    assert recovered["attempts"] == 6 and recovered["successes"] == 1 and recovered["failureStreak"] == 0
    assert recovered["lastRecovery"] == dict(failedAt=summary["history"][0]["at"], failures=5,
                                             recoveredAt=recovered["lastSuccess"])
    assert "HISTORY|96|102" in lines and "BRIEF|0|102" in lines
    assert request("/packing/readings")["collector"] == before
    print("Automatic error counters and separate manual/replay traffic verified with a rolled-back SC transaction.")


def check_message_errors():
    """Read back real Ens.MessageHeader objects inside a disposable, rolled-back transaction."""
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Message fixtures require an isolated installation")
    commands = ["tstart"]
    def header(name, target, code=None, reply_to=None):
        source = "Example.Service"
        if reply_to:
            source, target = target, source
        fields = [f'{name}.Type={2 if reply_to else 1}', f'{name}.Status={8 if code is not None else 9}',
                  f'{name}.SourceConfigName="{source}"', f'{name}.TargetConfigName="{target}"']
        if code is not None:
            fields.append(f'{name}.IsError=1')
            if code:
                fields.append(f'{name}.ErrorStatus=$system.Status.Error({code},"Private test detail")')
        if reply_to:
            fields.append(f'{name}.CorrespondingMessageId={reply_to}.%Id()')
        commands.append(f'set {name}=##class(Ens.MessageHeader).%New(),' + ",".join(fields))
        commands.append(f'set sc={name}.%Save() if sc=1 write !,"SAVED|{name}|",{name}.%Id(),!')
        if reply_to:
            commands.append(f'set {reply_to}.CorrespondingMessageId={name}.%Id(),sc={reply_to}.%Save() '
                            'if sc\'=1 write !,"LINK_FAILED",!')

    header("a", "Example.Weather")
    header("b", "Example.Weather", 5001)
    header("br", "Example.Weather", 5002, "b")
    header("c", "Example.Weather")
    header("cr", "Example.Weather", 5001, "c")
    header("d", "Example.Receipts", 5002)
    header("e", "Example.Receipts")
    header("er", "Example.Receipts", reply_to="e")
    header("f", "Example.Receipts")
    header("g", "Example.Unknown", 0)
    commands.extend([
        'set snap=##class(Packing.API).MessageSummary() write !,"MESSAGES|",snap.%ToJSON(),!',
        'trollback',
        'set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM Ens.MessageHeader '
        'WHERE SourceConfigName LIKE \'Example.%\' OR TargetConfigName LIKE \'Example.%\'")',
        'if r.%Next() write !,"REMAINING|",r.%GetData(1),!'
    ])
    lines = session("\n".join(commands))
    assert "REMAINING|0" in lines and "LINK_FAILED" not in lines, "Test headers must roll back"
    ids = {key:int(value) for _,key,value in (line.split("|") for line in lines if line.startswith("SAVED|"))}
    assert len(ids) == 10
    report, = [json.loads(line.partition("|")[2]) for line in lines if line.startswith("MESSAGES|")]
    assert report["limit"] == 1000 and "Private test detail" not in json.dumps(report)
    hosts = {t["name"]: t for t in report["targets"] if t["name"].startswith("Example.")}
    assert set(hosts) == {"Example.Weather", "Example.Receipts", "Example.Unknown"}
    for name, count, code, errors, last in [
            ("Example.Weather", 3, "5001", 2, "c"), ("Example.Receipts", 3, "5002", 1, "d"),
            ("Example.Unknown", 1, "Unclassified", 1, "g")]:
        assert hosts[name] == dict(name=name, requests=count, errors=[
            dict(code=code, count=errors, latestRequestId=ids[last])]), hosts[name]
    print("Seven requests and three replies gave four flagged requests. All ten test headers rolled back.")
    return dict(limit=report["limit"], targets=list(hosts.values()))


def check_collector(deferred):
    def receipt():
        lines = session('write !,"RECEIPT|",$get(^PackingDesk("lastAutomaticReceipt")),!')
        return next(line.partition("|")[2] for line in lines if line.startswith("RECEIPT|"))

    if deferred:
        assert not receipt(), "Expected a fresh verification database with collection deferred"
        require_status("##class(Packing.Install).StartWeather()")
    lines = session('set sc=##class(Ens.Director).GetProductionStatus(.name,.state)\n'
                    'set p=##class(Ens.Config.Production).%OpenId(name)\n'
                    'for n="Packing.WeatherService","Packing.WeatherOperation" { set i=p.FindItemByConfigName(n) '
                    'write !,"HOST|",i.ClassName,"|",i.Enabled,"|",i.PoolSize,! }')
    assert [row for row in lines if row.startswith("HOST|")] == [
        "HOST|Packing.WeatherService|1|1", "HOST|Packing.WeatherOperation|1|1"], "Weather hosts not enabled"
    installed = int(Path(".packing-runtime/install-start").read_text().strip())
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        readings = request("/packing/readings")
        c = readings["collector"]
        if c["outcome"] == "success" and not c["stale"] and c["receipt"] and c["lastSuccess"]:
            completed = datetime.fromisoformat(c["lastSuccess"]).timestamp()
            if completed >= installed:
                break
        time.sleep(2)
    else:
        raise AssertionError(f"No new, fresh automatic receipt after install. Last poll: {c['outcome']}, "
                             f"last success: {c['lastSuccess']}, age in minutes: {c['ageMinutes']}")
    saved = json.loads(receipt())
    assert c["receipt"] == saved and c["successes"] > 0 and c["failed"] == sum(c["errors"].values())
    assert c["attempts"] == c["successes"] + c["failed"]
    assert 1 <= len(c["history"]) <= 96 and c["history"][-1]["at"] == c["lastSuccess"]
    assert c["history"][-1]["tries"][-1] == "ok" and c["history"][-1]["outcome"] == "success"
    assert c["retrySuccesses"] <= c["retryPolls"] <= c["attempts"]
    assert "history" not in request("/packing/brief")["collector"]
    summary = request("/packing/interfaces")
    assert summary["limit"] == 1000 and 0 < sum(t["requests"] for t in summary["targets"]) <= 1000
    assert any(t["name"] == "Packing.WeatherOperation" for t in summary["targets"])
    for target in summary["targets"]:
        assert set(target) == {"name", "requests", "errors"}
        assert 0 <= sum(e["count"] for e in target["errors"]) <= target["requests"]
        assert all(set(e) == {"code", "count", "latestRequestId"} for e in target["errors"])
    assert saved["source"] == "Open-Meteo" and 0 <= saved["rh"] <= 100
    age = datetime.now(timezone.utc) - datetime.fromisoformat(saved["time"]).replace(tzinfo=timezone.utc)
    assert -900 <= age.total_seconds() < 1800
    latest = readings["weather"]
    assert latest["source"] == "Open-Meteo" and latest["time"] >= saved["time"] and not readings["stale"]
    if latest["time"] == saved["time"]:
        assert latest == saved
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
        check_inventory_refresh()
        check_poll_errors()
        check_dashboard(76)
        check_collector(deferred=True)
