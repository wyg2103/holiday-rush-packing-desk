"""Measure sustained warehouse traffic against a disposable loopback SCO install."""
import argparse
import base64
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import itertools
import json
import math
import os
import platform
import re
import subprocess
from time import monotonic
import urllib.error
import urllib.request

from client import BASE

START = datetime(2010, 1, 1)
SITE = "LOC-WARE-001"
READS = (
    ("brief", "/packing/brief"),
    ("pick", "/packing/lots/PART006?shipDate=2026-12-11"),
    ("holds", "/packing/holds/PART006"),
    ("supplier_kpi", "/api/SC/scbi/v1/kpi/values/PackingOTDSUP0001"),
)


def report(label, data):
    print(label, json.dumps(data, separators=(",", ":"), allow_nan=False), flush=True)


def request(path, auth, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={
        "Authorization": auth, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as reply:
        return json.load(reply)


def check_read(name, data):
    if name == "brief":
        return (data["warehouse"]["id"] == SITE and len(data["suppliers"]) == 6
                and sum(group["lots"] for group in data["holds"]) == 62)
    if name == "pick":
        return data["lot"] == "ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74" and data["available"] == 250
    if name == "holds":
        return len(data) == 3 and sum(lot["available"] for lot in data) == 2849
    return abs(float(data["values"][0]["value"]) - 100 * 219 / 237) < 0.11


def distribution(samples):
    ordered = sorted(samples)
    def percentile(p):
        return round(1000 * ordered[math.ceil(len(ordered) * p) - 1], 1)
    return dict(p50_ms=percentile(.50), p95_ms=percentile(.95), p99_ms=percentile(.99), max_ms=percentile(1))


def run_phase(name, seconds, pairs, sequence, site, auth, accepted):
    begin = monotonic()
    def worker(number):
        results = []
        local_writes = {}
        read_index = number // 2
        while monotonic() < begin + seconds:
            writing = number % 2 == 1
            if writing:
                event = next(sequence)
                stamp = START + timedelta(minutes=event)
                uid = "PACK-RH-LIVE-" + stamp.strftime("%Y%m%d%H%M")
                rh = 100 if event % 4 == 0 else 65
                when = stamp.isoformat(timespec="minutes")
                body = dict(source="Open-Meteo", latitude=site["lat"], longitude=site["lon"],
                            utc_offset_seconds=0, current_units={"relative_humidity_2m": "%"},
                            current={"time": when, "relative_humidity_2m": rh})
                operation, path = "weather", "/packing/weather"
            else:
                operation, path = READS[read_index % len(READS)]
                read_index += 1
                body = None
            sent = monotonic()
            try:
                data = request(path, auth, body)
                if writing:
                    issue = uid if rh >= 75 else None
                    valid = data == dict(time=when, rh=rh, source="Open-Meteo", issue=issue)
                    if valid:
                        local_writes[uid] = (rh, issue or "")
                else:
                    valid = check_read(operation, data)
                status = "ok" if valid else "incorrect_response"
            except urllib.error.HTTPError as exc:
                status = "http_" + str(exc.code)
                with exc:
                    if exc.code == 503 and writing:
                        try:
                            if json.load(exc).get("error") == "weather_busy":
                                status = "weather_busy_503"
                        except (ValueError, AttributeError):
                            pass
            except (TimeoutError, OSError, ValueError, IndexError, KeyError, TypeError) as exc:
                status = type(exc).__name__
            end = monotonic()
            results.append((operation, status, end - sent, min(int((sent - begin) // 60), (seconds - 1) // 60)))
        return results, local_writes

    with ThreadPoolExecutor(max_workers=2 * pairs) as pool:
        batches = list(pool.map(worker, range(2 * pairs)))
    elapsed = monotonic() - begin
    samples = []
    for rows, writes in batches:
        samples.extend(rows)
        accepted.update(writes)
    grouped = defaultdict(list)
    windows = defaultdict(list)
    for operation, status, latency, minute in samples:
        grouped[operation].append((status, latency))
        windows[minute].append((status, latency))
    statuses = Counter(row[1] for row in samples)
    report("LOAD_PHASE", dict(phase=name, seconds=round(elapsed, 2), readers=pairs, writers=pairs,
                              requests=len(samples), correct_per_s=round(statuses["ok"] / elapsed, 2),
                              status=dict(statuses), **distribution([r[2] for r in samples])))
    for operation, rows in grouped.items():
        report("LOAD_ENDPOINT", dict(phase=name, endpoint=operation, status=dict(Counter(s for s, _ in rows)),
                                     **distribution([t for _, t in rows])))
    for minute, rows in sorted(windows.items()):
        report("LOAD_MINUTE", dict(phase=name, minute=minute + 1, count=len(rows),
                                   status=dict(Counter(s for s, _ in rows)), **distribution([t for _, t in rows])))
    return statuses


def database_rows(statement, columns):
    values = ',"|",'.join(f'r.%Get("{column}")' for column in columns)
    command = (f'set r=##class(%SQL.Statement).%ExecDirect(,"{statement}")\n'
               f'while r.%Next() {{ write !,"LOAD_ROW|",{values} }}\n'
               'write !,"LOAD_END|",r.%SQLCODE,!\nhalt\n')
    result = subprocess.run(["docker", "compose", "exec", "-T", "sco", "iris", "session", "IRIS", "-U", "SC"],
                            input=command, capture_output=True, text=True, check=True, timeout=90)
    lines = result.stdout.splitlines()
    if "LOAD_END|100" not in lines:
        raise RuntimeError("The native SQL audit did not reach the end of its result set")
    return [line.split("|")[1:] for line in lines if line.startswith("LOAD_ROW|")]


def audit(accepted, auth):
    observations = database_rows(
        "SELECT EventKey,Humidity,IssueUid FROM Packing.Observation WHERE Site='LOC-WARE-001' "
        "AND SourceName='Open-Meteo' AND EventKey LIKE 'PACK-RH-LIVE-2010%'",
        ("EventKey", "Humidity", "IssueUid"))
    issues = database_rows("SELECT uid,impactedObjectId,status FROM SC_Data.Issue WHERE uid LIKE 'PACK-RH-LIVE-2010%'",
                          ("uid", "impactedObjectId", "status"))
    observed = Counter((uid, float(rh), issue) for uid, rh, issue in observations)
    expected = Counter((uid, rh, issue) for uid, (rh, issue) in accepted.items())
    expected_issues = Counter((uid, SITE, "open") for uid, (_, issue) in accepted.items() if issue)
    native_issues = Counter((uid, site, status.lower()) for uid, site, status in issues)
    peak = float(request("/api/SC/scbi/v1/kpi/values/PackingHumidityPeak", auth)["values"][0]["value"])
    totals = dict(acked=len(accepted), stored=len(observations), expected_issues=sum(expected_issues.values()),
                  native_issues=len(issues), missing_obs=sum((expected-observed).values()),
                  extra_obs=sum((observed-expected).values()), missing_issues=sum((expected_issues-native_issues).values()),
                  extra_issues=sum((native_issues-expected_issues).values()), peak=peak)
    report("LOAD_AUDIT", totals)
    if not expected_issues or expected != observed or expected_issues != native_issues or peak != 100:
        raise RuntimeError("Stored SCO observations, native issues or cube peak disagree with acknowledged writes")


def dispatch_load(auth, seconds=60):
    # Keep this out of the original 1/6/1-minute protocol. It runs on the populated database.
    head = request("/packing/alerts", auth)
    cursor = head["next"]
    assert cursor and head["total"] > 20
    collector = request("/packing/readings", auth)["collector"]
    jobs = [
        ("plan", "/packing/plan", lambda d: (d["ready"],d["waitingCents"]) == (117,197458)),
        ("tradeoff", "/packing/plan?shipDate=2026-12-23&scenario=full",
         lambda d: d["changes"] == dict(newlyReady=55,backToWaiting=16,netReadyCents=420920)),
        ("line", "/packing/plan?shipDate=2026-12-29&scenario=line:b78908ef-5515-4f50-949d-a0eedda86a21-10:460",
         lambda d: d["ready"] == 114 and d["changes"]["newlyReady"] == 44),
        ("alerts", "/packing/alerts", lambda d: d == head),
        ("cursor", "/packing/alerts?after=" + cursor, lambda d: len(d["issues"]) == 10
         and d["total"] == head["total"] and d["issues"][0]["id"] > cursor and d["next"] == d["issues"][-1]["id"]),
        ("readings", "/packing/readings", lambda d: len(d["issues"]) == 10 and
         d["collector"]["attempts"] == collector["attempts"] and d["collector"]["receipt"] == collector["receipt"])
    ]
    start = monotonic()

    def worker(i):
        samples = defaultdict(list)
        while monotonic() - start < seconds:
            name, path, valid = jobs[i % len(jobs)]
            i += 1
            begin = monotonic()
            result = request(path, auth)
            samples[name].append(monotonic() - begin)
            if not valid(result):
                raise AssertionError(f"Wrong response under load: {name}")
        return samples

    metrics = defaultdict(list)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch in pool.map(worker, range(4)):
            for name, values in batch.items():
                metrics[name].extend(values)
    elapsed = monotonic() - start
    assert len(metrics) == len(jobs)
    for name in sorted(metrics):
        report("DISPATCH_ENDPOINT", dict(endpoint=name, correct=len(metrics[name]), **distribution(metrics[name])))
    total = sum(map(len, metrics.values()))
    report("DISPATCH_PHASE", dict(seconds=round(elapsed,2), readers=4, correct=total,
                                  correct_per_s=round(total / elapsed,2), open_issues=head["total"]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--isolated", action="store_true", help="Require a dedicated local verification project and matching loopback port")
    local = parser.parse_args().isolated
    if os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise SystemExit("Use only a fresh fixture database")
    if local:
        project = os.environ.get("COMPOSE_PROJECT_NAME", "")
        if re.fullmatch(r"packing-120-load[0-9]*", project):
            port = "52775"
        elif re.fullmatch(r"packing-120-final-load[0-9]*", project):
            port = "52778"
        else:
            raise SystemExit("Not a dedicated local load project")
        gateway = subprocess.check_output(["docker", "compose", "port", "gateway", "80"], text=True).strip()
        if BASE != "http://127.0.0.1:" + port or gateway != "127.0.0.1:" + port:
            raise SystemExit("Unexpected local load gateway")
    elif (os.environ.get("GITHUB_ACTIONS") != "true"
          or os.environ.get("GITHUB_REF") != "refs/heads/verify-packing-regressions"):
        raise SystemExit("Use only the disposable verification-branch Actions database")
    auth = "Basic " + base64.b64encode(("SuperUser:" + os.environ["PACKING_PASSWORD"]).encode()).decode()
    site = request("/packing/warehouse", auth)
    assert site["id"] == SITE
    if database_rows("SELECT TOP 1 EventKey FROM Packing.Observation WHERE EventKey LIKE 'PACK-RH-LIVE-2010%'",
                     ("EventKey",)):
        raise SystemExit("This database already has synthetic load data. Start a fresh test project.")
    report("LOAD_ENV", dict(sha="local-worktree" if local else os.environ["GITHUB_SHA"], cpu_count=os.cpu_count(), architecture=platform.machine()))
    accepted = {}
    counts = Counter()
    sequence = itertools.count()
    for name, seconds, pairs in (("baseline", 60, 1), ("sustained", 360, 4), ("recovery", 60, 1)):
        counts.update(run_phase(name, seconds, pairs, sequence, site, auth, accepted))
    audit(accepted, auth)
    if set(counts) != {"ok"}:
        raise RuntimeError("Unexpected responses during the load test; see LOAD_PHASE")
    dispatch_load(auth)


if __name__ == "__main__":
    main()
