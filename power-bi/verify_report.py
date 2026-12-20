"""Compare the local BI endpoint with the original contest files. Run from the installed app root."""
from collections import Counter
import csv
from datetime import date, timedelta
import hashlib
import importlib.util
from http.client import HTTPConnection
import json
from pathlib import Path
import sys


def check(ok, label):
    if not ok:
        raise AssertionError(label)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def request(path="/", method="GET", headers=None):
    c = HTTPConnection("127.0.0.1", 52873, timeout=45)
    try:
        c.request(method, path, headers=headers or {})
        response = c.getresponse()
        return response.status, response.read()
    finally:
        c.close()


def suppliers(db, data):
    # Aggregate one line before one PO. Joining multiple shipment lines must not weight a PO twice.
    rows = db.execute("""
        WITH arrivals AS (
          SELECT x.OrderId,x.OrderLineId,h.ID AS load,date(h.DeliveryDate) AS got,x.Quantity+0 AS qty
          FROM supplyShipmentLines x JOIN supplyShipments h ON h.ID=x.ShipmentId
          WHERE date(h.DeliveryDate)<='2026-12-11'
        ), covered AS (
          SELECT p.ID,p.SupplierId,l.ID,
            sum(CASE WHEN a.got<=p.RequestedDeliveryDate THEN a.qty ELSE 0 END)>=l.Quantity+0 AS timely,
            coalesce(sum(a.qty),0)<l.Quantity+0 AS short
          FROM purchaseOrders p JOIN purchaseOrderLines l ON p.ID=l.OrderId
          LEFT JOIN arrivals a ON a.OrderLineId=l.ID
          WHERE p.RequestedDeliveryDate<='2026-12-11' GROUP BY p.ID,l.ID
        ), fulfilled AS (
          SELECT ID,SupplierId,min(timely) AS timely,max(short) AS short FROM covered GROUP BY ID
        ), loads AS (
          SELECT OrderId,count(DISTINCT load) AS n FROM arrivals GROUP BY OrderId
        )
        SELECT f.SupplierId,count(*),sum(f.timely),sum(coalesce(l.n,0)>1),sum(f.short)
        FROM fulfilled f LEFT JOIN loads l ON l.OrderId=f.ID GROUP BY f.SupplierId
    """)
    pos = {key: tuple(stats) for key, *stats in rows}
    deliveries = {key: (due, ok) for key, due, ok in db.execute("""
        SELECT h.SupplierId,count(*),sum(CASE WHEN date(h.DeliveryDate)<=date(h.CommittedDeliveryDate)
                                             THEN 1 ELSE 0 END)
        FROM supplyShipments h WHERE date(h.CommittedDeliveryDate)<='2026-12-11'
        AND EXISTS (SELECT 1 FROM supplyShipmentLines x WHERE x.ShipmentId=h.ID) GROUP BY h.SupplierId
    """)}
    expected = {key: pos[key] + deliveries[key] for key in pos}
    keys = ("Due", "OnTime", "Split", "Incomplete", "Promised", "Kept")
    actual = {row["SupplierID"]: tuple(row[k] for k in keys) for row in data["Suppliers"]}
    check(len(actual) == len(data["Suppliers"]) == 6 and expected == actual, "Supplier grain")
    totals = tuple(map(sum, zip(*actual.values())))
    check(totals == (1267, 1006, 410, 32, 1694, 994), "PO and shipment totals")
    print("PASS 6 suppliers, 1,006/1,267 POs, 410 split, 32 incomplete and 994/1,694 shipments")
    inbound = db.execute("""
        WITH open_lines AS (
          SELECT h.SupplierId,date(h.CommittedDeliveryDate) AS promised,
          substr(x.OrderId,1,8),substr(h.ID,1,8),x.lineNumber,x.Quantity+0,
          sum(x.Quantity) OVER (PARTITION BY h.ID),date(h.CommittedDeliveryDate)<'2026-12-11',
          x.ProductId
          FROM supplyShipmentLines x JOIN supplyShipments h ON h.ID=x.ShipmentId
          WHERE h.Status='Shipped' AND h.DestinationId='LOC-WARE-001' AND date(h.ShipDate)<='2026-12-11'
          AND (date(h.DeliveryDate) IS NULL OR date(h.DeliveryDate)>'2026-12-11')
          AND date(h.CommittedDeliveryDate)<='2026-12-14'
        ) SELECT * FROM open_lines WHERE ProductId='PART001'
    """)
    compare = ("SupplierID", "PromisedOn", "PO", "Shipment", "Line", "Units", "LoadUnits", "Overdue")
    check(Counter(row[:-1] for row in inbound) == Counter(tuple(r[k] for k in compare) for r in data["Inbound"]),
          "Open lines and entire shipment quantities")
    check(len(data["Inbound"]) == 6 and sum(r["Overdue"] for r in data["Inbound"]) == 1, "Call priority")
    print("PASS 6 inbound lines including the overdue 440 units on an 870-unit shipment")


def priority_check(orders, data, products, physical, gaps, supply):
    """Reallocate from CSV quantities instead of trusting the adapter's comparison fields."""
    queue = [oid for oid in orders if oid in gaps]
    original = {oid for oid in queue if not physical[oid]}
    default = {oid for oid in queue if not gaps[oid]}
    displaced = original - default
    lookup = {oid[:8]: oid for oid in displaced}
    check(len(queue) == 241 and len(lookup) == len(displaced) == 16, "December 23 queue")
    eight = "3760cbee d2896dd4 753c3570 86531c91 43e61343 c3c19dbb bb7cbb4d efede0e7".split()
    cases = [
        ("01   Default", [], 189, 1415720),
        ("02   Keep 33735183", ["33735183"], 188, 1403224),
        ("03   Keep 3760cbee", ["3760cbee"], 190, 1433217),
        ("04   Keep both", ["33735183", "3760cbee"], 188, 1411722),
        ("05   Keep displaced", displaced, 187, 1389727),
        ("06   Keep original", original, 186, 1350234),
        ("07   Keep seven", eight[:7], 191, 1428718),
        ("08   Keep eight", eight, 191, 1417220),
    ]
    by_choice = {r["Choice"]: r for r in data["Priorities"]}
    check(len(by_choice) == len(data["Priorities"]) == len(cases), "Eight distinct priority choices")
    expected_effects = []
    original_value = sum(orders[oid]["valueCents"] for oid in original)
    for label, group, ready_count, ready_value in cases:
        if group == displaced:
            protected, description = displaced, "All 16 displaced orders"
        elif group == original:
            protected, description = original, "All 150 stock-ready orders"
        else:
            protected = {lookup[prefix] for prefix in group}
            description = ", ".join(group) or "No protected orders"
        stock = supply.copy()
        absent = {}
        for oid in sorted(queue, key=lambda key: key not in protected):
            need = Counter(orders[oid]["needs"])
            absent[oid] = need - stock
            if not absent[oid]:
                stock.subtract(need)
        ready = {oid for oid in queue if not absent[oid]}
        value = sum(orders[oid]["valueCents"] for oid in ready)
        check(protected <= ready and (len(ready), value) == (ready_count, ready_value), label + " CSV allocation")
        check(by_choice[label] == dict(Choice=label, Protected=len(protected), Ready=len(ready), ReadyCents=value,
                                      DeltaCents=value - cases[0][3], VsStockCents=value - original_value,
                                      MovedIn=len(ready - default), MovedOut=len(default - ready),
                                      BackToWaiting=len(original - ready), Selection=description), label + " totals")
        rank = 0
        for direction, affected, missing, prefix in (("Now waiting", default - ready, absent, ""),
                                                      ("Now ready", ready - default, gaps, "Covered: ")):
            for oid in queue:
                if oid not in affected:
                    continue
                rank += 1
                order = orders[oid]
                reason = prefix + ", ".join(f"{int(qty)} x {products[item]}" for item, qty in sorted(missing[oid].items()))
                expected_effects.append(dict(Choice=label, Direction=direction, OrderKey=oid[:8],
                                             Customer=order["customer"], DueOn=order["due"], Reason=reason,
                                             ValueCents=order["valueCents"], QueueRank=rank))
    check(data["Effects"] == expected_effects, "Priority effects, order, reasons and cents")
    print(f"PASS 8 priority choices and {len(expected_effects)} individual changes against the default receipt")


def plan_check(db, orders, data, folder):
    products = {p["ID"]: p["Name"] for p in read_rows(folder / "products.csv")}
    qc = read_rows(Path("receiving-scenarios.csv"))
    cases = ["stock", "pending", "partial", "bridge", "short", "full", "stock", "full", "stock", "cookies"]
    days = ["2026-12-14"] * 6 + ["2026-12-23"] * 2 + ["2026-12-29"] * 2
    ready_counts = [117, 117, 139, 140, 139, 140, 150, 189, 70, 114]
    check(len(data["Scenarios"]) == len(set(r["Choice"] for r in data["Scenarios"])) == 10, "Ten scenarios")
    rows = {(r["Choice"], r["OrderKey"]): r for r in data["Movements"]}
    check(len(rows) == len(data["Movements"]) == 1948, "Unique order and scenario keys")
    checked = 0
    for number, scenario in enumerate(sorted(data["Scenarios"], key=lambda x: x["Choice"])):
        label, day, tag = scenario["Choice"], days[number], cases[number]
        check(label.startswith(f"{number+1:02d}") and scenario["ShipDay"] == day, "Scenario label")
        part = "PART003" if tag == "cookies" or number == 8 else "PART001"
        first = str(date.fromisoformat(day) + timedelta(days=22))
        stock = Counter(dict(db.execute("""
            SELECT ProductId,sum(Quantity) FROM productInventory
            WHERE LocationId='LOC-WARE-001' AND date(ExpirationDate)>=? AND Quantity+0>0 GROUP BY ProductId
        """, (first,))))
        start = stock[part]
        passed = held = short = 0
        if tag == "cookies":
            passed, = db.execute("SELECT Quantity+0 FROM supplyShipmentLines WHERE ID=? AND ProductId=?",
                                 ("b78908ef-5515-4f50-949d-a0eedda86a21-10", part)).fetchone()
        for lot in qc:
            if lot["scenario"] != tag:
                continue
            if lot["inspection"] != "released":
                held += int(lot["quantity"])
            elif lot["expires"] < first:
                short += int(lot["quantity"])
            else:
                passed += int(lot["quantity"])
        stock[part] += passed
        ready = gained = lost = delta = blocked = demand = n = value = 0
        if tag == "stock":
            base = {}
        if day == "2026-12-23" and tag == "full":
            supply = stock.copy()
            gaps = {}
        for oid, order in orders.items():
            if order["due"] > day:
                continue
            n += 1
            demand += order["needs"].get(part, 0)
            absent = Counter(order["needs"]) - stock
            if not absent:
                stock.subtract(order["needs"])
                ready += 1
                value += order["valueCents"]
            else:
                blocked += order["valueCents"]
            if tag == "stock":
                base[oid] = absent
            if day == "2026-12-23" and tag == "full":
                gaps[oid] = absent
            previous = base[oid]
            if bool(previous) == bool(absent):
                action = "2  Still waiting" if absent else "4  Ready"
            elif absent:
                action = "1  Back to waiting"
                lost += 1
                delta -= order["valueCents"]
            else:
                action = "3  Newly ready"
                gained += 1
                delta += order["valueCents"]
            row = rows[(label, oid[:8])]
            fields = ("Action", "Customer", "DueOn", "ValueCents", "QueueRank")
            check(tuple(row[k] for k in fields) == (action, order["customer"], order["due"], order["valueCents"], n),
                  f"{label} {oid[:8]} order fields")
            need = absent or previous
            check(all(int(qty) == qty for qty in need.values()), f"{label} {oid[:8]} whole units")
            stated = ("" if absent else "Covered: ") + ", ".join(
                f"{int(qty)} x {products[sku]}" for sku, qty in sorted(need.items()))
            check(row["Details"] == (stated if need else "All parts assigned"), f"{label} {oid[:8]} parts")
        expected = (products[part], first, demand, start, max(0, demand-start-passed), passed, held, short,
                    ready, n-ready, gained, lost, delta, blocked, value)
        dims = ("Part FirstExpiry Demand Available Gap Released Held ShortDated Ready Waiting "
                "Gained Lost NetCents WaitingCents ReadyCents")
        check(tuple(scenario[k] for k in dims.split()) == expected and ready == ready_counts[number], label)
        if day == "2026-12-23" and tag == "full":
            priority_check(orders, data, products, base, gaps, supply)
        print(f"PASS {label:<35} {ready}/{n} ready, +{gained} -{lost}, net USD {delta/100:,.2f}")
        checked += n
    check(checked == len(rows), "All 1,948 rows checked")
    print("PASS 1,948 order and scenario rows, including statuses, missing parts, dates and cents")


def verify_snapshot(data):
    if not Path("verify-plan.py").is_file():
        raise SystemExit("Run this check from the Packing Desk repository root, where verify-plan.py is located.")
    sys.path.insert(0, str(Path.cwd()))
    folder = Path(".packing-runtime/dataset")
    for line in Path("inputs.sha256").read_text(encoding="utf8").splitlines():
        digest, name = line.split()
        if name.startswith("dataset/"):
            check(hashlib.sha256((folder.parent / name).read_bytes()).hexdigest() == digest, name)
    check(set(data) == {"Suppliers", "Inbound", "Scenarios", "Movements", "Priorities", "Effects"}, "Report tables only")
    spec = importlib.util.spec_from_file_location("appaudit", "verify-plan.py")
    appaudit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(appaudit)
    db = appaudit.source()
    try:
        suppliers(db, data)
        plan_check(db, appaudit.balances(db), data, folder)
    finally:
        db.close()


def main():
    if not Path("verify-plan.py").is_file():
        raise SystemExit("Run this check from the Packing Desk repository root, where verify-plan.py is located.")
    status, body = request()
    check(status == 200, "Read the local BI endpoint")
    verify_snapshot(json.loads(body))
    check(request("/", "HEAD") == (200, b""), "HTTP HEAD")
    check(request("/other")[0] == 404 and request("/", "POST")[0] == 501, "No arbitrary paths or writes")
    check(request(headers={"Host": "example.invalid"})[0] == request(headers={"Origin": "http://example.invalid"})[0] == 403,
          "Reject unexpected host and browser origin")
    print("PASS adapter method, path, host and origin checks")


if __name__ == "__main__":
    main()
