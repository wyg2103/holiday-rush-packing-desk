"""Profile the new episode lookup in a separate, rollback-only SC session."""
from collections import defaultdict
from datetime import datetime, timedelta
import json
from statistics import mean, median
from time import perf_counter
from unittest.mock import patch

import desk
import iris


def profile():
    site = json.loads(iris.gref("^PackingDesk")["warehouse"])
    requests = []
    for i in range(256):
        stamp = datetime(2011, 1, 1) + timedelta(minutes=i)
        when = stamp.isoformat(timespec="minutes")
        rh = 100 if i % 4 == 0 else 65
        uid = "PACK-RH-LIVE-" + stamp.strftime("%Y%m%d%H%M") if rh == 100 else None
        doc = dict(source="Open-Meteo", latitude=site["lat"], longitude=site["lon"],
                   utc_offset_seconds=0, current_units={"relative_humidity_2m": "%"},
                   current={"time": when, "relative_humidity_2m": rh})
        expected = dict(source="Open-Meteo", time=when, rh=rh, issue=uid)
        requests.append((json.dumps(doc), expected, "high" if uid else "low"))

    execute = desk.rows
    reference = None
    samples = defaultdict(lambda: defaultdict(list))

    def timed(sql, *args):
        nonlocal reference
        latest = sql.startswith("SELECT TOP 1 Observed,IssueUid,Humidity FROM Packing.Observation ")
        section = "latest" if latest else ("issue" if "SC_Data.Issue" in sql else "event")
        start = perf_counter()
        if latest and mode == "fixed_result":
            assert reference and reference[:2] == (sql, args)
            result = reference[2]
        else:
            result = execute(sql, *args)
        costs[section].append(1000 * (perf_counter() - start))
        if latest and mode == "normal":
            reference = (sql, args, result)
        return result

    # No HTTP worker is patched. On 1.1.0 neither arm performs an episode lookup.
    with patch.object(desk, "rows", timed):
        for mode in ("normal", "fixed_result", "fixed_result", "normal"):
            iris.tstart()
            try:
                for payload, expected, kind in requests:
                    costs = samples[mode, kind]
                    start = perf_counter()
                    reply = desk.humidity(payload)
                    costs["total"].append(1000 * (perf_counter() - start))
                    assert reply == expected
                    # Check the reference outside the timed application transaction.
                    if kind == "high" and mode == "normal" and reference:
                        rows = reference[2]
                        assert len(rows) == 1 and rows[0][0] == "2026-12-11T13:00"
                        assert not rows[0][1] and float(rows[0][2]) == 73
            finally:
                iris.trollback()

    report = []
    for (mode, kind), costs in sorted(samples.items()):
        total = costs["total"]
        assert len(costs["event"]) == len(total) == (128 if kind == "high" else 384)
        assert len(costs["issue"]) == (128 if kind == "high" else 0)
        report.append(dict(mode=mode, kind=kind, calls=len(total), latest_calls=len(costs["latest"]),
                           mean_ms=round(mean(total), 4), median_ms=round(median(total), 4),
                           **{key + "_ms": round(sum(costs[key]) / len(total), 4)
                              for key in ("latest", "event", "issue")}))
    return json.dumps(report, separators=(",", ":"))
