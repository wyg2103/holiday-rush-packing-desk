"""Check the Power BI source and both guides offline. Add --live from the installed app root for CSV and SCO checks."""
import argparse
import ast
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

import verify_report

HERE = Path(__file__).resolve().parent
PAGES = HERE / "Packing.Report/definition/pages"
# The chart keeps its six-supplier context. The two detail tables cannot filter their own baselines.
PAGES_SPEC = [
    ("01  Supplier calls", "Suppliers", None,
     ("PO on time", "Shipment on time", "Split POs", "Still short", "Missed promises")),
    ("02  Release impact", "Scenarios", "01   14 Dec   Stock only",
     ("Ready orders", "Waiting orders", "Newly ready", "Back to waiting", "Net ready USD", "Ready USD")),
    ("03  Order protection", "Priorities", "07   Keep seven",
     ("Orders ready", "Ready value", "Change vs default", "Now ready", "Now waiting")),
]
# Projection order and sort (1-based projection positions, negative for descending).
TABLES = {
    "Inbound": ("Priority|Vendor|PromisedOn|Shipment|Line|Units|LoadUnits|PO", [1, 3]),
    "Scenarios": ("Part|Demand|Available|Released|Held|ShortDated|Gap|FirstExpiry", [1]),
    "Movements": ("Action|QueueRank|OrderKey|Customer|DueOn|Order USD|Details", [1, 2]),
    "Priorities": ("Protected|BackToWaiting|Change vs stock|Selection", [1]),
    "Effects": ("Direction|QueueRank|OrderKey|Customer|DueOn|Affected USD|Reason", [-1, 2]),
}


def equal(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def model_fields(model, data):
    tables = {t["name"]: t for t in model["tables"]}
    equal(len(model["tables"]), 6, "Model table count")
    equal(set(tables), set(TABLES) | {"Suppliers"}, "Imported tables")
    links = []
    for rel in model["relationships"]:
        equal((rel["fromCardinality"], rel["toCardinality"]), ("many", "one"), "Cardinality")
        equal((rel["fromColumn"], rel["crossFilteringBehavior"], rel.get("isActive", True)),
              (rel["toColumn"], "oneDirection", True), "Active one-way link")
        links.append((rel["fromTable"], rel["toTable"], rel["fromColumn"]))
    equal(sorted(links), [("Effects", "Priorities", "Choice"), ("Inbound", "Suppliers", "SupplierID"),
                          ("Movements", "Scenarios", "Choice")], "Report relationships")
    fields = {}
    for name, table in tables.items():
        part, = table["partitions"]
        query = "\n".join(part["source"]["expression"])
        equal(re.findall(r'Web\.Contents\("([^"]+)"', query), ["http://127.0.0.1:52873/"], name + " adapter")
        verify_report.check(part["mode"] == "import" and f"Table.FromRecords(Raw[{name}])" in query, name)
        casts = dict(re.findall(r'\{"([^"]+)",\s*(type text|Int64\.Type)\}', query))
        types = {}
        for col in table["columns"]:
            key = col["name"]
            fields[name, key] = "Column"
            equal(col["sourceColumn"], key, "Source field")
            if (name, key) == ("Movements", "Plan"):
                verify_report.check('Text.Start([Choice], 2)' in query and col["dataType"] == "string", "Plan code")
                continue
            types[key] = {"string": str, "int64": int}[col["dataType"]]
        equal(casts, {k: "type text" if v is str else "Int64.Type" for k, v in types.items()}, name + " import types")
        if data is not None:
            for row in data[name]:
                equal({k: type(v) for k, v in row.items()}, types, name + " adapter schema")
        for measure in table.get("measures", []):
            fields[name, measure["name"]] = "Measure"
    for table, name, key in [
        ("Scenarios", "Net ready USD", "NetCents"), ("Scenarios", "Ready USD", "ReadyCents"),
        ("Priorities", "Ready value", "ReadyCents"), ("Priorities", "Change vs default", "DeltaCents"),
        ("Priorities", "Change vs stock", "VsStockCents"), ("Effects", "Affected USD", "ValueCents"),
        ("Movements", "Order USD", "ValueCents"),
    ]:
        dax = next(m["expression"] for m in tables[table]["measures"] if m["name"] == name)
        equal(dax, f"DIVIDE(SELECTEDVALUE('{table}'[{key}]), 100)", name)
    return fields


def check_selection(objects, table, default):
    props = objects["selection"][0]["properties"]
    keys = ("singleSelect", "strictSingleSelect", "selectAllCheckboxEnabled")
    equal([props[k]["expr"]["Literal"]["Value"] for k in keys],
          ["true", "true" if default else "false", "false"], table + " selection")
    if not default:
        equal(objects.get("general", []), [], "All suppliers on open")
        return
    expr = objects["general"][0]["properties"]["filter"]["filter"]
    equal(expr["From"][0]["Entity"], table, "Default filter table")
    item = expr["Where"][0]["Condition"]["In"]
    equal(item["Expressions"][0]["Column"]["Property"], "Choice", table + " default field")
    equal(item["Values"], [[{"Literal": {"Value": repr(default)}}]], table + " default choice")


def binding(field, fields):
    (kind, node), = field.items()
    key = node["Expression"]["SourceRef"]["Entity"], node["Property"]
    equal(kind, fields[key], ".".join(key))
    return key


def check_page(page, visuals, spec, fields):
    title, owner, default, cards = spec
    equal(page["displayName"], title, "Page order")
    ids = {}
    for obj in [page, *visuals]:
        verify_report.check(not obj.get("filterConfig", {}).get("filters"), title + " hidden filters")
    for item in visuals:
        view = item["visual"]
        kind = view["visualType"]
        if kind == "textbox":
            continue
        query = view["query"]
        projections = [p for slot in query["queryState"].values() for p in slot["projections"]]
        table, _ = binding(projections[0]["field"], fields)
        refs = []
        for p in projections:
            source, field = binding(p["field"], fields)
            equal((source, p["queryRef"]), (table, table + "." + field), title + " binding")
            refs.append(field)
        if kind == "card":
            key = refs[0]
            equal((table, len(refs)), (owner, 1), key)
            labels = {"Net ready USD": "Change vs. stock", "Change vs default": "Change vs. default"}
            if key in labels:
                label = view["visualContainerObjects"]["title"][0]["properties"]["text"]["expr"]
                equal(label["Literal"]["Value"], repr(labels[key]), key + " card")
        else:
            if kind == "slicer":
                key, names, order = "selector", "Choice" if default else "Supplier", [1]
                equal(table, owner, title + " selector")
                check_selection(view["objects"], table, default)
            elif kind == "clusteredBarChart":
                key, names, order = "chart", "Supplier|PO on time|Shipment on time", [2]
                equal(table, "Suppliers", title + " chart")
            else:
                equal(kind, "tableEx", title + " table")
                key = table
                names, order = TABLES[table]
            equal(refs, names.split("|"), title + " columns")
            expected = [((table, refs[abs(i) - 1]), "Ascending" if i > 0 else "Descending") for i in order]
            actual = [(binding(s["field"], fields), s["direction"]) for s in query["sortDefinition"]["sort"]]
            equal(actual, expected, title + " " + key + " sort")
        verify_report.check(key not in ids and item["name"] not in ids.values(), "Duplicate visual " + key)
        ids[key] = item["name"]
    detail, other = {"Suppliers": ("Inbound", "chart"), "Scenarios": ("Movements", owner),
                     "Priorities": ("Effects", owner)}[owner]
    equal(set(ids), {*cards, detail, other, "selector"}, title + " visuals")
    edges = [(ids[detail], v, "NoFilter") for v in ids.values() if v != ids[detail]]
    if owner == "Suppliers":
        edges = [(ids[k], ids["chart"], "NoFilter") for k in ("Inbound", "selector")]
    equal(sorted((e["source"], e["target"], e["type"]) for e in page["visualInteractions"]),
          sorted(edges), title + " filter isolation")


def table(text, header, count):
    rows = []
    marker = "\n| " + header + " |"
    equal(text.count(marker), 1, header + " table")
    for line in text.split(marker)[1].splitlines()[2:]:
        if not line.startswith("|"):
            break
        rows.append([c.strip() for c in line.strip("|").split("|")])
    equal(len(rows), count, header + " row count")
    return rows


def cents(text):
    return Decimal(text.replace("$", "").replace(",", "").replace("−", "-")) * 100


def supplier_guide(main, guide, data):
    rows = {}
    for name, po, split, short, shipment in table(main, "Supplier", 7):
        cells = [*po.replace(",", "").split("/"), split, short, *shipment.replace(",", "").split("/")]
        rows[name] = tuple(map(int, cells))
    totals = rows.pop("Total")
    equal(totals, (1006, 1267, 410, 32, 994, 1694), "Supplier totals")
    equal(tuple(map(sum, zip(*rows.values()))), totals, "Sum across suppliers")
    if data is not None:
        keys = "OnTime Due Split Incomplete Kept Promised".split()
        equal(rows, {s["SupplierID"]: tuple(s[k] for k in keys) for s in data["Suppliers"]}, "Live supplier KPIs")

    def ratio(a, b):
        return f"{a:,} / {b:,} ({a/b:.1%})"

    filters = {"All suppliers": totals, "Cocoa Ridge Chocolatiers": rows["SUP-0003"],
               "Prairie Crunch Snacks": rows["SUP-0005"]}
    for row in table(guide, "Filter", 3):
        on_time, due, split, short, kept, promised = filters.pop(row[0])
        equal(row[1:], [ratio(on_time, due), ratio(kept, promised), str(split), str(short), str(promised - kept)], row[0])


def previews(main, guide):
    # Update only after matching the Desktop project and the reopened offline file.
    images = {
        "supplier": "fe4fe0d4dcef6132157f448cbb183f3b2c1fa559ceac92345d3f95c8da78d75e",
        "release": "47e7f18af0a406237bb04be3d7799497535368abe7a63984fd58f3388ac2cae0",
        "protection": "672ec3ea0b54d379863274b37558f84b297f5f60ce54b95d84fc39730c113871",
    }
    bonus, = [s for s in main.splitlines() if s.startswith("| Business Intelligence Visualization |")]
    for name, digest in images.items():
        path = f"docs/bi-{name}.png"
        equal(hashlib.sha256((HERE.parent / path).read_bytes()).hexdigest(), digest, path + " Desktop preview")
        verify_report.check(f"]({path})" in bonus, "Missing bonus evidence for " + path)
        verify_report.check(f"](../{path})" in guide, "Missing report guide preview for " + path)
    verify_report.check("Power BI shows the original scenarios without priority overrides" not in main,
                        "Outdated Power BI priority instructions")
    verify_report.check("**Order protection**" in main and "eight choices" in main,
                        "Missing protection page instructions")


def guides(main, guide, data):
    previews(main, guide)
    supplier_guide(main, guide, data)
    # Read the browser's acceptance vectors without executing a browser or its driver.
    tree = ast.parse((HERE.parent / "verify-browser.py").read_text(encoding="utf8"))
    plans, = [ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "plans" for t in n.targets)]
    equal(len(plans), 10, "Browser plans")
    for row, plan in zip(table(main, "Monday case", 6), plans):
        ready, waiting, _, _, _, passed, held, short = plan
        equal([int(x.replace("—", "0")) for x in row[1:]], [held, short, passed, ready, waiting], row[0])
    for i, row in enumerate(table(guide, "Plan", 10)):
        ready, total = map(int, row[2].split("/"))
        equal((row[0], ready, total - ready, int(row[3]), int(row[4]), cents(row[5])),
              (f"{i+1:02}", *plans[i][:5]), "Receipt " + row[0])
        if data is not None:
            equal(data["Scenarios"][i]["Choice"][:2], row[0], "Live plan label")
            keys = "Ready Waiting Gained Lost NetCents Released Held ShortDated".split()
            equal([data["Scenarios"][i][k] for k in keys], plans[i], "Live plan " + row[0])

    # Priority deltas use the 189-order receipt. Stock alone is the separate 150-order baseline.
    stock, receipt = 994800, 1415720
    equal((plans[6][0], plans[7][0], plans[7][4]), (150, 189, receipt - stock), "Receipt vs stock")
    verify_report.check("$9,948.00" in guide, "Stock balance")
    groups = ["Default", "33735183", "3760cbee", "Both orders", "All 16 displaced", "Original 150", "Seven", "Eight"]
    summary = table(main, "Priority", 6)
    equal([r[0] for r in summary], ["Default priority", "Keep 33735183", "Keep 3760cbee alone", "Keep both orders",
                                  "Keep displaced (16)", "Keep original list (150)"], "Main guide priorities")
    choices = table(guide, "Priority", 8)
    for i, (num, name, ready, value, delta, gained, lost) in enumerate(choices):
        equal((num, name), (f"{i+1:02}", groups[i]), "Priority identity")
        equal((int(ready), cents(value)), (189 + int(gained) - int(lost), receipt + cents(delta)), "Priority " + num)
        if i < 6:
            row = summary[i]
            equal((ready, int(row[2]), cents(delta)), (row[1], [16, 15, 15, 14, 9, 0][i], cents(row[3])), row[0])
        if data is not None:
            r = data["Priorities"][i]
            equal(r["Choice"][:2], num, "Live priority label")
            keys = "Ready ReadyCents DeltaCents VsStockCents MovedIn MovedOut".split()
            equal([r[k] for k in keys], [int(ready), cents(value), cents(delta), cents(value) - stock,
                                       int(gained), int(lost)], "Live priority " + num)
    for row, i in zip(table(main, "Orders to protect", 4), [0, 2, 6, 7]):
        _, _, ready, value, delta, _, lost = choices[i]
        equal(row[1:], [ready, value, delta, lost], row[0])
    values = [cents(row[3]) for row in choices]
    equal((values[0], values[2] - values[6], values[6] - values[7]), (receipt, 4499, 11498), "Priority trade-offs")
    for amount in ("$44.99", "$114.98", "$4,209.20"):
        verify_report.check(amount in main and amount in guide, "Missing trade-off " + amount)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use the running loopback adapter and pinned sample CSVs.")
    data = None
    if parser.parse_args().live:
        status, body = verify_report.request()
        equal(status, 200, "Local adapter status")
        data = json.loads(body)
        verify_report.verify_snapshot(data)
    fields = model_fields(read(HERE / "Packing.SemanticModel/model.bim")["model"], data)
    report = read(PAGES.parent / "report.json")
    verify_report.check(not report.get("filterConfig", {}).get("filters"), "Unexpected report filters")
    index = read(PAGES / "pages.json")
    equal({f.parent.name for f in PAGES.glob("*/page.json")}, set(index["pageOrder"]), "Declared pages")
    equal(index["activePageName"], index["pageOrder"][0], "Landing page")
    for key, spec in zip(index["pageOrder"], PAGES_SPEC, strict=True):
        page = read(PAGES / key / "page.json")
        visuals = [read(f) for f in (PAGES / key / "visuals").glob("*/visual.json")]
        check_page(page, visuals, spec, fields)
        print("PASS", spec[0], "bindings, sort, selection and interactions")
    guides((HERE.parent / "README.md").read_text(encoding="utf8"), (HERE / "README.md").read_text(encoding="utf8"), data)
    print("PASS three Desktop previews and links in the bonus table and report guide")
    print("PASS browser expectations and both guides for 6 suppliers, 10 plans, 8 priorities and both value baselines")


if __name__ == "__main__":
    main()
