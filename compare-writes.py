"""Paired measurements for fresh, loopback-only GitHub Actions SCO installs."""
import base64
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import runpy
from statistics import mean, median
import subprocess
import sys
from time import monotonic


HERE = Path(__file__).resolve().parent
# Both revisions use the identical driver from the candidate, including its stricter 503 check.
spec = importlib.util.spec_from_file_location("load", HERE / "verify-load.py")
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)


def event_data(site, stamp, humidity):
    when = stamp.isoformat(timespec="minutes")
    uid = "PACK-RH-LIVE-" + stamp.strftime("%Y%m%d%H%M")
    expected_issue = uid if humidity >= 75 else None
    body = dict(source="Open-Meteo", latitude=site["lat"], longitude=site["lon"],
                utc_offset_seconds=0, current_units={"relative_humidity_2m": "%"},
                current={"time": when, "relative_humidity_2m": humidity})
    return uid, body, dict(time=when, rh=humidity, source="Open-Meteo", issue=expected_issue)


def post(site, auth, stamp, humidity):
    uid, body, expected = event_data(site, stamp, humidity)
    start = monotonic()
    reply = load.request("/packing/weather", auth, body)
    elapsed = monotonic() - start
    assert reply == expected, reply
    return uid, expected["issue"], elapsed


def sizes():
    totals = {}
    for table in ("Packing.Observation", "SC_Data.Issue", "Packing.Receipt"):
        [[count]] = load.database_rows("SELECT COUNT(*) AS N FROM " + table, ("N",))
        totals[table] = int(count)
    return totals


def seed(site, auth):
    native = runpy.run_path("verify-native.py")
    native["check_recent_alerts"]()
    check = ('write !,"FIXTURE|",##class(%Dictionary.CompiledIndex).%ExistsId('
             '"SC.Data.Issue||PackingDeskRecent"),"|",$data(^PackingDesk("lastAutomaticReceipt")),!')
    assert "FIXTURE|1|0" in native["session"](check)
    post(site, auth, datetime(2026, 12, 11, 13), 73)
    initial = sizes()
    assert initial == {"Packing.Observation": 17, "SC_Data.Issue": 13, "Packing.Receipt": 1267}, initial
    for name, path in load.READS:
        data = load.request(path, auth)
        assert load.check_read(name, data)
        if name == "brief":
            assert data["weather"] == dict(time="2026-12-11T13:00", rh=73, source="Open-Meteo", issue=None)
            assert len(data["issues"]) == 10 and data["replay"]["rh"] == 83
    load.report("COMPARE_SEED", initial)


def reference_ms():
    # Outside timed sections. A change in this host-only reference can reveal VM drift.
    block = bytes(1024 * 1024)
    samples = []
    for _ in range(3):
        start = monotonic()
        for _ in range(128):
            sha256(block).digest()
        samples.append((monotonic() - start) * 1000)
    return round(median(samples), 2)


def cpu_ticks():
    return list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))


def measure(label, workers, samples, elapsed):
    for kind, times in sorted(samples.items()):
        load.report("PROBE_LATENCY", dict(label=label, kind=kind, count=len(times),
                                          mean_ms=round(1000 * mean(times), 3), **load.distribution(times)))
    count = sum(map(len, samples.values()))
    load.report("PROBE_RATE", dict(label=label, workers=workers, requests=count, seconds=round(elapsed, 4),
                                   per_s=round(count / elapsed, 2)))


def reads(auth):
    def worker(number):
        results = []
        for i in range(512):
            name, path = load.READS[(i + number) % len(load.READS)]
            start = monotonic()
            reply = load.request(path, auth)
            results.append((name, monotonic() - start))
            assert load.check_read(name, reply)
        return results

    start = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(worker, range(4)))
    elapsed = monotonic() - start
    samples = defaultdict(list)
    for batch in batches:
        for name, seconds in batch:
            samples[name].append(seconds)
    assert {k: len(v) for k, v in samples.items()} == {name: 512 for name, _ in load.READS}
    measure("reads", 4, samples, elapsed)


def writes(site, auth, workers, accepted):
    offset = len(accepted)

    def worker(number):
        rows = []
        for batch in range(512):
            event = offset + workers * batch + number
            rh = 100 if (batch + number) % 4 == 0 else 65
            uid, issue, elapsed = post(site, auth, load.START + timedelta(minutes=event), rh)
            rows.append((uid, rh, issue or "", elapsed))
        return rows

    start = monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        batches = list(pool.map(worker, range(workers)))
    elapsed = monotonic() - start
    samples = defaultdict(list)
    for batch in batches:
        for uid, rh, issue, seconds in batch:
            assert uid not in accepted
            accepted[uid] = (rh, issue)
            samples["create_issue" if issue else "observation_only"].append(seconds)
    assert len(samples["create_issue"]) == 128 * workers
    assert len(samples["observation_only"]) == 384 * workers
    measure(f"writes_{workers}", workers, samples, elapsed)


def native_costs(site, accepted):
    # No competing requests. Split the two operations inside StoreWeather in a
    # single SC process, using distinct events and the same 3:1 humidity mix.
    commands = []
    expected = []
    for i in range(128):
        rh = 100 if i % 4 == 0 else 65
        stamp = load.START + timedelta(minutes=len(accepted) + i)
        uid, body, reply = event_data(site, stamp, rh)
        literal = json.dumps(body, separators=(",", ":")).replace('"', '""')
        expected.append((uid, reply))
        commands.append(
            'set a=$piece($ztimestamp,",",2),'
            f'r=##class(Packing.API).Dispatch("weather","{literal}",""),'
            'b=$piece($ztimestamp,",",2),'
            'sc=##class(%DeepSee.Utils).%SynchronizeCube("PackingWeather",0),'
            'c=$piece($ztimestamp,",",2) '
            'if sc=1 { write !,"SYNC|",b-a,"|",c-b,"|",r,! }')
    lines = runpy.run_path("verify-native.py")["session"]("\n".join(commands))
    timings = defaultdict(list)
    replies = [line.split("|", 3) for line in lines if line.startswith("SYNC|")]
    assert len(replies) == len(expected), len(replies)
    for (_, business, sync, raw), (uid, reply) in zip(replies, expected):
        assert json.loads(raw) == reply and uid not in accepted
        accepted[uid] = (reply["rh"], reply["issue"] or "")
        kind = "high" if reply["issue"] else "low"
        # $ZTIMESTAMP's time component rolls over at UTC midnight.
        timings[kind, "dispatch"].append(float(business) % 86400)
        timings[kind, "sync"].append(float(sync) % 86400)
    for (kind, step), samples in sorted(timings.items()):
        load.report("SYNC_COST", dict(kind=kind, step=step, calls=len(samples),
                                      mean_ms=round(1000 * mean(samples), 4), **load.distribution(samples)))


def isolate(site, auth):
    reads(auth)
    accepted = {}
    for workers in (1, 4):
        writes(site, auth, workers, accepted)
    load.audit(accepted, auth)
    assert sizes() == {"Packing.Observation": 2577, "SC_Data.Issue": 653, "Packing.Receipt": 1267}
    native_costs(site, accepted)
    load.audit(accepted, auth)


def transaction_profile(revision):
    before = sizes()
    subprocess.run(["docker", "compose", "cp", str(HERE / "profile_weather.py"),
                    "sco:/tmp/packing-desk/profile_weather.py"], check=True)
    session = runpy.run_path("verify-native.py")["session"]
    lines = session('do ##class(%SYS.Python).Import("sys").path.insert(0,"/tmp/packing-desk")\n'
                    'set profiler=##class(%SYS.Python).Import("profile_weather")\n'
                    'set result=profiler.profile() write !,"TX_COST|",result,!')
    records = [json.loads(line.partition("|")[2]) for line in lines if line.startswith("TX_COST|")]
    assert len(records) == 1 and len(records[0]) == 4, "SC transaction timings did not finish"
    counts = {}
    for row in records[0]:
        counts[row["mode"], row["kind"]] = row["latest_calls"]
        load.report("TX_COST", row)
    high_calls = 128 if revision == os.environ["NEW"] else 0
    assert counts == {(mode, kind): high_calls if kind == "high" else 0
                      for mode in ("normal", "fixed_result") for kind in ("high", "low")}, counts
    assert sizes() == before, "Rollback changed row counts"


def main():
    mode, revision = sys.argv[1:]
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("PACKING_CI_FIXTURES"), os.environ.get("GITHUB_REF")) != (
        "true", "1", "refs/heads/verify-packing-regressions"
    ):
        raise SystemExit("Use only the verification-branch job")
    project = os.environ["COMPOSE_PROJECT_NAME"]
    prefix = f'packing-trial-{os.environ["GITHUB_RUN_ID"]}-{os.environ["GITHUB_RUN_ATTEMPT"]}-'
    leg, trial = project.removeprefix(prefix).rsplit("-", 1)
    if (not project.startswith(prefix) or leg not in ("mixed", "isolated") or mode not in ("seed", "profile", leg)
            or trial not in ("1", "2", "3", "4")
            or revision != os.environ["OLD" if trial in ("1", "4") else "NEW"]
            or load.BASE != "http://127.0.0.1:52773"
            or subprocess.check_output(["docker", "compose", "port", "gateway", "80"],
                                       text=True).strip() != "127.0.0.1:52773"):
        raise SystemExit("Wrong trial, version or loopback gateway")
    auth = "Basic " + base64.b64encode(("SuperUser:" + os.environ["PACKING_PASSWORD"]).encode()).decode()
    site = load.request("/packing/warehouse", auth)
    assert site["id"] == load.SITE
    if mode == "seed":
        seed(site, auth)
        return
    if mode == "profile":
        transaction_profile(revision)
        return
    load.report("TRIAL_START", dict(mode=mode, trial=trial, revision=revision, reference_ms=reference_ms()))
    before = cpu_ticks()
    if mode == "mixed":
        subprocess.run([sys.executable, "-B", str(HERE / "verify-load.py")], check=True,
                       env={**os.environ, "GITHUB_SHA": revision})
    else:
        isolate(site, auth)
    diff = [b - a for b, a in zip(cpu_ticks(), before)]
    load.report("TRIAL_END", dict(mode=mode, trial=trial, revision=revision, reference_ms=reference_ms(),
                                  idle_pct=round(100 * diff[3] / sum(diff), 2),
                                  iowait_pct=round(100 * diff[4] / sum(diff), 2),
                                  steal_pct=round(100 * diff[7] / sum(diff), 2)))


if __name__ == "__main__":
    main()
