"""Cross-check the live REST service with the pinned CSVs, independently of the importer and planner."""
import csv
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
from urllib.parse import urlencode

from client import request

START = date(2026, 12, 11)
MONDAY = date(2026, 12, 14)
END = date(2027, 1, 31)
FULL_LOTS = (("QC-A", "2027-12-31", 49), ("QC-B", "2027-12-31", 1), ("QC-C", "2028-01-31", 390))


def source():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA temp_store=MEMORY")
    tables = ("purchaseOrders purchaseOrderLines supplyShipments supplyShipmentLines "
              "salesOrders salesOrderLines salesShipments salesShipmentLines BOM productInventory")
    for name in tables.split():
        with Path(".packing-runtime/dataset", name + ".csv").open(encoding="utf-8-sig", newline="") as fh:
            rows = csv.reader(fh)
            fields = next(rows)
            columns = ",".join('"' + field.replace('"', '""') + '"' for field in fields)
            db.execute(f"CREATE TABLE {name} ({columns})")
            db.executemany(f"INSERT INTO {name} VALUES ({','.join('?' for _ in fields)})", rows)
    return db


def check_receipts(db):
    db.executescript("""
        CREATE TABLE Received AS
          SELECT x.OrderLineId, x.OrderId, h.ID AS Shipment, date(h.DeliveryDate) AS Arrived, x.Quantity
          FROM supplyShipments h JOIN supplyShipmentLines x ON h.ID=x.ShipmentId
          WHERE date(h.DeliveryDate)<='2026-12-11';
        CREATE TABLE Lines AS
          SELECT p.ID, p.SupplierId,
            sum(CASE WHEN r.Arrived<=p.RequestedDeliveryDate THEN r.Quantity ELSE 0 END)>=l.Quantity+0 AS timely,
            max(0,l.Quantity-coalesce(sum(r.Quantity),0)) AS missing
          FROM purchaseOrders p JOIN purchaseOrderLines l ON p.ID=l.OrderId
          LEFT JOIN Received r ON r.OrderLineId=l.ID
          WHERE p.RequestedDeliveryDate<='2026-12-11' GROUP BY p.ID,l.ID;
        CREATE TABLE Filled AS
          SELECT ID,SupplierId,min(timely) AS complete,sum(missing) AS missing
          FROM Lines GROUP BY ID;
    """)
    expected = {r[0]: r[1:] for r in db.execute("""
        SELECT f.SupplierId,count(*),sum(f.complete),sum(Shipments.n>1),sum(f.missing>0),sum(f.missing)
        FROM Filled f LEFT JOIN (SELECT OrderId,count(DISTINCT Shipment) AS n FROM Received GROUP BY OrderId) Shipments
        ON Shipments.OrderId=f.ID GROUP BY f.SupplierId
    """)}
    brief = request("/packing/brief")
    actual = {s["code"]: (s["due"],s["onTime"],s["split"],s["openOrders"],s["missing"]) for s in brief["suppliers"]}
    assert expected == actual, (expected, actual)
    assert tuple(map(sum, zip(*actual.values())))[:4] == (1267, 1006, 410, 32)
    print("Independent receipts: 1,267 due POs, 1,006 on time, 410 split, 32 still unfilled.")


def balances(db):
    db.executescript("""
        CREATE TABLE Remaining AS
          SELECT o.ID,o.CustomerId,o.CommittedShipDate,o.RequestedDeliveryDate,l.ProductId,
                 sum(l.Quantity-coalesce(shipped,0)) AS qty,
                 sum(round(l.Value*100*(1.0-coalesce(shipped,0)*1.0/l.Quantity))) AS cents
          FROM salesOrders o JOIN salesOrderLines l ON l.OrderId=o.ID
          LEFT JOIN (
            SELECT OrderLineId,sum(x.Quantity) AS shipped FROM salesShipmentLines x JOIN salesShipments h ON h.ID=x.ShipmentId
            WHERE h.Status IN ('Shipped','Delivered') AND date(h.ShipDate)<='2026-12-11'
            GROUP BY OrderLineId
          ) s ON s.OrderLineId=l.ID
          WHERE o.Status IN ('Open','PartialShip') AND l.Status='Active' AND o.PlacedDate<='2026-12-11'
          GROUP BY o.ID,l.ProductId HAVING qty>0;
    """)
    orders = {}
    for key, customer, due, requested, sku, qty, cents in db.execute("""
            SELECT * FROM Remaining ORDER BY CommittedShipDate,RequestedDeliveryDate,ID"""):
        orders.setdefault(key, dict(customer=customer, due=due, requested=requested, baskets={}, needs={}, valueCents=0))
        orders[key]["valueCents"] += int(cents)
        orders[key]["baskets"][sku] = qty
    for key, part, n in db.execute("""
            SELECT r.ID,b.ItemId,sum(r.qty*b.Quantity)
            FROM Remaining r JOIN BOM b ON r.ProductId=b.ProductId GROUP BY r.ID,b.ItemId"""):
        orders[key]["needs"][part] = n
    assert len(orders) == 504 and all(o["needs"] for o in orders.values())
    return orders


def lot_lookup(part, day, eligible):
    try:
        result = request(f"/packing/lots/{part}?shipDate={day}")
    except HTTPError as exc:
        with exc:
            assert not eligible and exc.code == 404 and json.load(exc)["error"] == "no_eligible_lot"
        return
    key, expiry, qty = eligible[0]
    assert result == dict(product=part, inventoryId=key, lot=key, expires=expiry, available=qty, unit="Each",
                          shipDate=str(day), remainingDays=(date.fromisoformat(expiry)-day).days), result


def audit(plan, orders, day, eligible, extra=(), added_part="PART001"):
    due = {key: order for key, order in orders.items() if order["due"] <= str(day)}
    assert plan["day"] == str(day) and plan["firstExpiry"] == str(day + timedelta(days=22))
    assert [order["order"] for order in plan["orders"]] == list(due)
    assert plan["total"] == len(due)
    assert plan["baskets"] == sum(sum(o["baskets"].values()) for o in due.values())
    stock = {key: sum(n for _, _, n in rows) for key, rows in eligible.items()}
    available = stock.copy()
    lots = {key: [(uid, end, False) for uid, end, _ in rows] for key, rows in eligible.items()}
    units = {uid: n for rows in eligible.values() for uid, _, n in rows}
    for uid, end, n in extra:
        lots[added_part].append((uid, end, True))
        units[uid] = n
        available[added_part] += n
    lots[added_part].sort(key=lambda entry: entry[1])
    demand = Counter()
    waiting = blocked_value = total_value = 0
    for order in plan["orders"]:
        key = order["order"]
        assert all(order[k] == value for k, value in due[key].items()), key
        total_value += due[key]["valueCents"]
        needs = Counter(due[key]["needs"])
        demand.update(needs)
        assert order["missing"] == dict(needs - Counter(available)), key
        if order["missing"]:
            waiting += 1
            blocked_value += due[key]["valueCents"]
            assert not order["picks"]
            continue
        picked = Counter()
        for p in order["picks"]:
            part, qty = p["item"], p["units"]
            first = next(row for row in lots[part] if units[row[0]])
            assert (p["lot"], p["expires"], p["simulated"]) == first
            assert 0 < qty <= units[p["lot"]]
            picked[part] += qty
            units[p["lot"]] -= qty
            available[part] -= qty
        assert picked == needs, key
    assert (plan["totalCents"], plan["waitingCents"], plan["readyCents"]) == (
        total_value, blocked_value, total_value - blocked_value)
    assert (plan["ready"], plan["waiting"]) == (len(due) - waiting, waiting)
    assert {r["item"]: r["demand"] for r in plan["materials"]} == demand
    for m in plan["materials"]:
        part = m["item"]
        addition = sum(r[2] for r in extra) if part == added_part else 0
        assert (m["available"], m["added"], m["gap"]) == (
            stock[part], addition, max(0, demand[part] - stock[part] - addition))


def check_monday(orders, eligible, baseline):
    assert request("/packing/plan") == baseline
    assert (baseline["total"],baseline["baskets"],baseline["ready"],baseline["waiting"]) == (140,186,117,23)
    assert (baseline["readyCents"], baseline["waitingCents"], baseline["totalCents"]) == (725856,197458,923314)
    assert baseline["changes"] is None and baseline["labelChecks"] == []
    part = baseline["materials"][0]
    assert (part["item"],part["available"],part["demand"],part["gap"],part["affected"]) == ("PART001",70,120,50,23)
    shipment, = part["inbound"]
    assert (shipment["supplier"],shipment["units"],shipment["committed"]) == ("SUP-0003",440,"2026-12-09")
    assert shipment["shipment"] == "d9882c88-e199-4d8b-a7c6-42243814230c"
    assert shipment["shipmentUnits"] == 870 and shipment["line"] == shipment["shipment"] + "-30"
    assert [(r["supplier"],r["units"]) for r in part["alternatives"][:2]] == [("SUP-0004",210),("SUP-0002",430)]
    assert shipment["po"] == "2f68421d-1b40-48d9-ad24-8b4606521a6e"
    a, b, c = FULL_LOTS
    for key, lots, held, short, ready in [
        ("pending", [], 440, 0, 117), ("partial", [a], 391, 0, 139),
        ("bridge", [a,b], 390, 0, 140), ("short", [a], 390, 1, 139), ("full", [a,b,c], 0, 0, 140)
    ]:
        preview = request("/packing/plan?scenario=" + key)
        case = preview["cases"][key]
        assert case["shipment"] == shipment["shipment"] and preview["scenario"] == key
        assert (case["held"], case["short"], case["released"], preview["ready"]) == (held, short, 440-held-short, ready)
        assert preview["inventory"] == baseline["inventory"]
        audit(preview, orders, MONDAY, eligible, lots)
        last, = [o for o in preview["orders"] if o["order"] == "071ff5a0-6ecb-4285-beaa-13667d974de6"]
        if key in ("partial", "short"):
            assert preview["waitingCents"] == last["valueCents"] == 12997
            assert last["missing"] == {"PART001": 1} and last["customer"] == "CUST007"
        if key == "bridge":
            picks = [p for p in last["picks"] if p["item"] == "PART001"]
            assert [(p["lot"],p["units"],p["simulated"]) for p in picks] == [
                ("94ea57b8-c0b9-432c-bfbf-e45e708efe9a", 3, False)]
    assert request("/packing/plan") == baseline
    print("Monday: 117 from stock, 139 with 49 released, 140 with 50. QA holds and day 21 excluded.")


def check_changes(before, after):
    original = {o["order"]: o for o in before["orders"]}
    counts = Counter()
    net = 0
    for order in after["orders"]:
        other = original[order["order"]]
        if bool(other["missing"]) == bool(order["missing"]):
            assert "previousMissing" not in order
            continue
        assert order["previousMissing"] == other["missing"]
        counts["backToWaiting" if order["missing"] else "newlyReady"] += 1
        net += (-1 if order["missing"] else 1) * other["valueCents"]
    assert after["changes"] == dict(newlyReady=counts["newlyReady"], backToWaiting=counts["backToWaiting"],
                                    netReadyCents=net)
    assert after["readyCents"] - before["readyCents"] == net


def check_protection(stock, day, orders, eligible):
    def ready_ids(plan):
        return {o["order"] for o in plan["orders"] if not o["missing"]}

    url = f"/packing/plan?shipDate={day}&scenario=full"
    default = request(url)
    audit(default, orders, day, eligible, FULL_LOTS)
    check_changes(stock, default)
    assert "protection" not in stock and "protection" not in default
    assert (stock["ready"], default["ready"], default["readyCents"]) == (150, 189, 1415720)
    assert default["changes"] == dict(newlyReady=55, backToWaiting=16, netReadyCents=420920)
    original, usual = ready_ids(stock), ready_ids(default)
    displaced = original - usual
    first = "33735183-9ff2-45e1-9060-dcd002153c5d"
    second = "3760cbee-dbec-426d-b4cf-cfc5b3079987"
    assert {first, second} <= displaced
    # Match the guide's short labels to full order IDs without guessing a suffix.
    chosen = []
    for prefix in ("3760cbee", "d2896dd4", "753c3570", "86531c91", "43e61343", "c3c19dbb", "bb7cbb4d", "efede0e7"):
        match, = [key for key in displaced if key.startswith(prefix)]
        chosen.append(match)
    for choice, protected, ready, cents, lost in [
        (first, {first}, 188, 1403224, 15),
        (second, {second}, 190, 1433217, 15),
        (second + "," + first, {first, second}, 188, 1411722, 14),
        ("displaced", displaced, 187, 1389727, 9),
        ("ready", original, 186, 1350234, 0),
        (",".join(chosen[:7]), set(chosen[:7]), 191, 1428718, None),
        (",".join(chosen), set(chosen), 191, 1417220, None),
    ]:
        plan = request(url + "&" + urlencode(dict(protect=choice)))
        assert plan["scenario"] == "full" and plan["inventory"] == stock["inventory"]
        # Keep the original priority within each group, even for a reversed selection.
        queued = {key: orders[key] for key in sorted(orders, key=lambda k: k not in protected)}
        audit(plan, queued, day, eligible, FULL_LOTS)
        check_changes(stock, plan)
        actual = ready_ids(plan)
        assert protected <= actual
        if lost is None:
            # The guide measures these two trades against the default receipt, not stock.
            assert actual - usual == protected and len(usual - actual) == len(protected) - 2
        else:
            assert len(original - actual) == lost
        assert (plan["ready"], plan["readyCents"]) == (ready, cents), choice
        comparison = plan["protection"]
        assert comparison["defaultReady"] == default["ready"]
        assert comparison["defaultReadyCents"] == default["readyCents"]
        for field, expected in (("protectedOrders", protected), ("displaced", displaced),
                                ("movedIn", actual - usual), ("movedOut", usual - actual)):
            assert sorted(comparison[field]) == sorted(expected), (choice, field)

    for path in (url + "&protect=", url + "&protect=unknown", url + "&protect=" + first[:8],
                 url + "&protect=" + first + "," + first, url + "&protect=ready&protect=displaced",
                 url + "&protect=" + min(original & usual), f"/packing/plan?shipDate={day}&protect=ready",
                 f"/packing/plan?shipDate={day + timedelta(days=1)}&scenario=full&protect={first}"):
        try:
            request(path)
        except HTTPError as exc:
            with exc:
                assert exc.code == 400 and json.load(exc)["error"], path
        else:
            raise AssertionError(f"Unexpectedly accepted {path}")
    assert request(url) == default and request(f"/packing/plan?shipDate={day}") == stock
    print("Verified seven protection previews, both 191-order values, displaced orders, picks and unchanged defaults.")


def check_inbound(db, plan, day, orders, eligible):
    expected = set(db.execute("""
        SELECT l.ID, l.ProductId, l.OrderId, h.SupplierId, l.Quantity+0, date(h.CommittedDeliveryDate),
               date(h.CommittedDeliveryDate)<'2026-12-11', sum(l.Quantity) OVER (PARTITION BY h.ID)
        FROM supplyShipmentLines l JOIN supplyShipments h ON h.ID=l.ShipmentId
        WHERE h.Status='Shipped' AND h.DestinationId='LOC-WARE-001' AND date(h.ShipDate)<='2026-12-11'
          AND (date(h.DeliveryDate) IS NULL OR date(h.DeliveryDate)>'2026-12-11')
          AND date(h.CommittedDeliveryDate)<=?""", (str(day),)))
    materials = {m["item"] for m in plan["materials"]}
    actual = []
    for m in plan["materials"]:
        for group in ("inbound", "alternatives"):
            for r in m[group]:
                assert r["item"] == m["item"] and r["overdue"] == (group == "inbound")
                actual.append((r["line"], m["item"], r["po"], r["supplier"], r["units"], r["committed"],
                               r["overdue"], r["shipmentUnits"]))
    assert len(set(actual)) == len(actual) and set(actual) == {r for r in expected if r[1] in materials}
    first = next((m for m in plan["materials"] if m["gap"] and (m["inbound"] or m["alternatives"])), None)
    if first is None:
        return 0
    options = first["inbound"] + first["alternatives"]
    trials = [(options[0], options[0]["units"])]
    if day == MONDAY:
        trials.extend((row, 50) for row in first["alternatives"][:2])
    for row, qty in trials:
        key = f"line:{row['line']}:{qty}"
        preview = request("/packing/plan?" + urlencode(dict(shipDate=day, scenario=key)))
        assert preview["scenario"] == key and preview["inventory"] == plan["inventory"]
        case = preview["cases"][key]
        assert (case["line"], case["released"], case["held"], case["short"]) == (
            row["line"], qty, row["units"] - qty, 0)
        extra = [("WHAT-IF-" + row["line"], str(day + timedelta(days=22)), qty)]
        audit(preview, orders, day, eligible, extra, first["item"])
        check_changes(plan, preview)
        if day == MONDAY:
            assert preview["ready"] == 140 and preview["changes"]["netReadyCents"] == 197458
        if str(day) == "2026-12-29":
            assert (first["item"], first["gap"], plan["ready"], preview["ready"]) == ("PART003",415,70,114)
    return len(trials)


def check_days(db):
    orders = balances(db)
    lots = defaultdict(list)
    for part, key, end, n in db.execute("""
        SELECT ProductId,id,date(ExpirationDate),Quantity+0 FROM productInventory
        WHERE LocationId='LOC-WARE-001' AND Quantity+0>0 ORDER BY ExpirationDate,id"""):
        lots[part].append((key,end,n))
    assert len(lots) == 16
    lookups = trials = 0
    for i in range((END - START).days + 1):
        day = START + timedelta(days=i)
        eligible = {}
        held = {}
        for part, rows in lots.items():
            boundary = str(day + timedelta(weeks=3))
            eligible[part] = [r for r in rows if r[1] > boundary]
            bad = [qty for _, expiry, qty in rows if expiry <= boundary]
            if bad:
                held[part] = (len(bad), sum(bad))
            lot_lookup(part, day, eligible[part])
            lookups += 1
        brief = request(f"/packing/brief?shipDate={day}")
        assert {g["item"]: (g["lots"], g["units"]) for g in brief["holds"]} == held
        plan = request(f"/packing/plan?shipDate={day}")
        assert plan["scenario"] == "stock"
        audit(plan, orders, day, eligible)
        trials += check_inbound(db, plan, day, orders, eligible)
        if day == MONDAY:
            check_monday(orders, eligible, plan)
        if day == date(2026, 12, 23):
            check_protection(plan, day, orders, eligible)
    print(f"Audited {trials} custom lines, order value, both directions of reallocation and inbound identity.")
    print(f"Verified {lookups} item/date REST lookups and every order and lot on all 52 ship dates.")


if __name__ == "__main__":
    connection = source()
    try:
        check_receipts(connection)
        check_days(connection)
    finally:
        connection.close()
