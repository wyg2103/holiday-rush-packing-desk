"""Collect fixed-count weather POST timings on fresh, disposable SCO installs."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import base64
import importlib.util
import os
from pathlib import Path
import runpy
from statistics import mean
import sys
from time import monotonic

# Import the exact target revision's client, load-test checks and native database audit.
sys.path.insert(0, str(Path.cwd()))
spec = importlib.util.spec_from_file_location("load", Path.cwd() / "verify-load.py")
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)

NEW = "7bf8e65c4a0a92f9ad47d418eb02da48a006a029"


def post(site, auth, stamp, humidity):
    when = stamp.isoformat(timespec="minutes")
    uid = "PACK-RH-LIVE-" + stamp.strftime("%Y%m%d%H%M")
    expected_issue = uid if humidity >= 75 else None
    body = dict(source="Open-Meteo", latitude=site["lat"], longitude=site["lon"],
                utc_offset_seconds=0, current_units={"relative_humidity_2m": "%"},
                current={"time": when, "relative_humidity_2m": humidity})
    start = monotonic()
    reply = load.request("/packing/weather", auth, body)
    elapsed = monotonic() - start
    assert reply == dict(time=when, rh=humidity, source="Open-Meteo", issue=expected_issue), reply
    return uid, expected_issue, elapsed


def seed(site, auth, revision):
    session = runpy.run_path("verify-native.py")["session"]
    exists = session('write !,"INDEX|",##class(%Dictionary.CompiledIndex).%ExistsId("SC.Data.Issue||PackingDeskRecent"),!')
    assert "INDEX|" + str(int(revision == NEW)) in exists, exists[-8:]
    post(site, auth, datetime(2026, 12, 10, 11), 79)
    sizes = {}
    for table in ("Packing.Observation", "SC_Data.Issue", "Packing.Receipt"):
        [[count]] = load.database_rows("SELECT COUNT(*) AS N FROM " + table, ("N",))
        sizes[table] = int(count)
    load.request("/packing/brief", auth)
    load.report("COMPARE_SEED", sizes)


def probe(site, auth):
    # Each of the four writers sends the same 3:1 low/high mix, with staggered offsets.
    def worker(number):
        rows = []
        for batch in range(512):
            event = 4 * batch + number
            rh = 100 if (batch + number) % 4 == 0 else 65
            uid, issue, elapsed = post(site, auth, load.START + timedelta(minutes=event), rh)
            rows.append((uid, rh, issue or "", elapsed))
        return rows

    started = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(worker, range(4)))
    elapsed = monotonic() - started
    accepted = {}
    timings = defaultdict(list)
    for rows in batches:
        for uid, rh, issue, latency in rows:
            accepted[uid] = (rh, issue)
            timings["create_issue" if issue else "observation_only"].append(latency)
    assert {name: len(values) for name, values in timings.items()} == {"create_issue": 512, "observation_only": 1536}
    for name, values in timings.items():
        load.report("WRITE_LATENCY", dict(kind=name, count=len(values), mean_ms=round(1000 * mean(values), 2),
                                          **load.distribution(values)))
    load.report("WRITE_THROUGHPUT", dict(count=len(accepted), seconds=round(elapsed, 3),
                                         requests_per_s=round(len(accepted) / elapsed, 2)))
    load.audit(accepted, auth)


if __name__ == "__main__":
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("PACKING_CI_FIXTURES"), os.environ.get("GITHUB_REF")) != (
        "true", "1", "refs/heads/verify-packing-regressions"
    ):
        raise SystemExit("Use the isolated verification-branch job")
    mode, revision = sys.argv[1:]
    auth = "Basic " + base64.b64encode(("SuperUser:" + os.environ["PACKING_PASSWORD"]).encode()).decode()
    site = load.request("/packing/warehouse", auth)
    assert site["id"] == load.SITE
    if mode == "seed":
        seed(site, auth, revision)
    elif mode == "writes":
        probe(site, auth)
    else:
        raise ValueError(mode)
