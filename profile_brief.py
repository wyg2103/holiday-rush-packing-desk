"""Run inside a dedicated IRIS SC session before and after the verification-branch load."""
import json
from statistics import median
from time import perf_counter
from unittest.mock import patch

import desk


def profile():
    queries = []

    def capture(sql, *args):
        queries.append((sql, args))
        return execute(sql, *args)

    execute = desk.rows
    with patch.object(desk, "rows", capture):
        desk.brief()

    sizes = {table: execute("SELECT COUNT(*) FROM " + table)[0][0]
             for table in ("Packing.Observation", "SC_Data.Issue", "Packing.Receipt")}
    print("BRIEF_CARDINALITY", json.dumps(sizes))
    for sql, args in queries:
        table = sql.split(" FROM ")[1].split()[0]
        label = args[-1] if table == "Packing.Observation" else table
        variants = {"normal": sql}
        if table == "Packing.Observation":
            variants["without_new_index"] = sql.replace(" FROM ", " FROM %IGNOREINDEX Packing.Observation.LatestReading ")
        if table == "SC_Data.Issue":
            variants["without_issue_index"] = sql.replace(" FROM ", " FROM %IGNOREINDEX SC_Data.Issue.PackingDeskRecent ")
        expected = execute(sql, *args)
        samples = {name: [] for name in variants}
        for repeat in range(10):
            for name in (list(variants) if repeat % 2 else reversed(variants)):
                start = perf_counter()
                actual = execute(variants[name], *args)
                samples[name].append((perf_counter() - start) * 1000)
                assert actual == expected, (label, name)
        for name, query in variants.items():
            # EXPLAIN describes the same warehouse/source predicates with literal values.
            parts = query.split("?")
            assert len(parts) == len(args) + 1
            literal = parts[0] + "".join("'" + arg.replace("'", "''") + "'" + rest
                                         for arg, rest in zip(args, parts[1:]))
            plan = execute("EXPLAIN " + literal)[0][0]
            print("BRIEF_QUERY", json.dumps(dict(section=label, variant=name, rows=len(expected),
                                                median_ms=round(median(samples[name]), 3), plan=str(plan))))
            if table == "SC_Data.Issue" and name == "normal" and sizes[table] >= 1000:
                # Require the large-table plan to read the ordered index directly.
                assert "packingdeskrecent" in str(plan).lower() and "temp-file" not in str(plan).lower(), plan
    return "BRIEF_PROFILE_OK"
