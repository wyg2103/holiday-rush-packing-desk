"""Join the pinned CrunchCo snapshot, preserving shipment and sales-line identity."""
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

SNAPSHOT = date(2026, 12, 11)


def read_rows(folder, table):
    with (folder / (table + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def unique(rows, key="ID"):
    records = {row[key]: row for row in rows}
    if len(records) != len(rows) or "" in records:
        raise ValueError(f"Duplicate or missing {key}")
    return records


def each(value, unit, minimum=1):
    qty = Decimal(value)
    if not qty.is_finite() or qty != int(qty) or qty < minimum or unit.upper() != "EACH":
        raise ValueError(f"Expected whole units: {value} {unit}")
    return int(qty)


def sales_facts(folder, products, warehouse):
    # A basket already shipped is no longer waiting to be packed, even in transit.
    orders = unique(read_rows(folder, "salesOrders"))
    lines = unique(read_rows(folder, "salesOrderLines"))
    shipments = unique(read_rows(folder, "salesShipments"))
    shipped = Counter()
    for movement in unique(read_rows(folder, "salesShipmentLines")).values():
        line = lines[movement["OrderLineId"]]
        order = orders[line["OrderId"]]
        ship = shipments[movement["ShipmentId"]]
        if ((line["OrderId"], line["ProductId"], line["UoM"], line["lineNumber"])
                != (movement["OrderId"], movement["ProductId"], movement["UoM"], movement["OrderLineNumber"])
                or (ship["CustomerId"], ship["DestinationId"], ship["OriginId"])
                != (order["CustomerId"], order["ShipTo"], warehouse)):
            raise ValueError(f"Outbound linkage mismatch at {movement['ID']}")
        if ship["Status"] in ("Shipped", "Delivered") and date.fromisoformat(ship["ShipDate"][:10]) <= SNAPSHOT:
            shipped[line["ID"]] += each(movement["Quantity"], movement["UoM"], minimum=0)

    recipes = defaultdict(dict)
    for r in unique(read_rows(folder, "BOM"), "bomid").values():
        sku, part = r["ProductId"], r["ItemId"]
        if (sku not in products or part not in products or part in recipes[sku]
                or r["Is Alternate"] != "NO"
                or r["Parent Item Id"] or r["SubstituteFor"]):
            raise ValueError(f"Expected a flat, non-alternative Each BOM: {r['bomid']}")
        recipes[sku][part] = each(r["Quantity"], r["Unit of Measure"])

    remaining = defaultdict(Counter)
    value = Counter()
    for key, line in lines.items():
        order = orders[line["OrderId"]]
        if line["Status"] != "Active" or date.fromisoformat(order["PlacedDate"]) > SNAPSHOT:
            continue
        ordered = each(line["Quantity"], line["UoM"])
        amount = ordered - shipped[key]
        if amount < 0 or line["ProductId"] not in recipes:
            raise ValueError(f"Over-shipped or missing recipe: {key}")
        if amount:
            # Value is the entire order line. Already shipped units have left the desk.
            cents = Decimal(line["Value"]) * 100
            if (line["Currency"] != "USD" or not cents.is_finite() or cents < 0
                    or cents != int(cents) or int(cents) % ordered):
                raise ValueError(f"Expected a whole-cent USD unit price: {key}")
            value[order["ID"]] += amount * (int(cents) // ordered)
            remaining[order["ID"]][line["ProductId"]] += amount

    queue = []
    for key, baskets in remaining.items():
        order = orders[key]
        needs = Counter()
        for sku, count in baskets.items():
            for part, per_basket in recipes[sku].items():
                needs[part] += per_basket * count
        queue.append(dict(order=key, customer=order["CustomerId"], baskets=baskets, needs=needs,
                          valueCents=value[key],
                          due=date.fromisoformat(order["CommittedShipDate"]).isoformat(),
                          requested=date.fromisoformat(order["RequestedDeliveryDate"]).isoformat()))
    queue.sort(key=lambda o: (o["due"], o["requested"], o["order"]))
    return queue, recipes


def receiving_cases(rows, inbound):
    # The rows are mutually exclusive inspection outcomes for one real inbound line.
    by_product = defaultdict(list)
    for row in inbound:
        by_product[row["shipment"], row["item"]].append(row)
    cases = {}
    for r in rows:
        key, item, shipment = r["scenario"], r["item"], r["shipment"]
        case = cases.setdefault(key, dict(label=r["label"], item=item, shipment=shipment, lots=[]))
        if (not key or key == "stock" or not r["lot"] or not r["label"]
                or (item, shipment, r["label"]) != (case["item"], case["shipment"], case["label"])
                or any(lot["lot"] == r["lot"] for lot in case["lots"])
                or r["inspection"] not in ("hold", "released")):
            raise ValueError(f"Inconsistent inspection scenario: {key}")
        case["lots"].append(dict(lot=r["lot"], units=each(r["quantity"], "Each"), inspection=r["inspection"],
                                 expires=date.fromisoformat(r["expires"]).isoformat()))
    for key, case in cases.items():
        matches = by_product[case["shipment"], case["item"]]
        if len(matches) != 1 or sum(lot["units"] for lot in case["lots"]) != matches[0]["units"]:
            raise ValueError(f"Inspection quantity does not match inbound stock for {key}")
        case["line"] = matches[0]["line"]
    required = {"pending", "partial", "bridge", "short", "full"}
    if not required.issubset(cases) or len({(c["shipment"], c["item"]) for c in cases.values()}) != 1:
        raise ValueError("The five receipt previews must refer to one inbound shipment and item")
    return cases


def purchase_facts(folder, warehouse="LOC-WARE-001"):
    orders = unique(read_rows(folder, "purchaseOrders"))
    suppliers = {r["ID"]: r["Name"] for r in read_rows(folder, "suppliers")}
    lines = unique(read_rows(folder, "purchaseOrderLines"))
    shipments = unique(read_rows(folder, "supplyShipments"))
    needed = defaultdict(dict)
    for key, line in lines.items():
        needed[line["OrderId"]][key] = Decimal(line["Quantity"])
    received = defaultdict(Decimal)
    timely = defaultdict(Decimal)
    receipts = defaultdict(set)
    linked_shipments = set()
    inbound = []
    for movement in unique(read_rows(folder, "supplyShipmentLines")).values():
        shipment = shipments[movement["ShipmentId"]]
        order = orders[movement["OrderId"]]
        key = movement["OrderLineId"]
        line = lines[key]
        if (line["OrderId"], line["ProductId"], line["UoM"], order["SupplierId"]) != (
            order["ID"], movement["ProductId"], movement["UoM"], shipment["SupplierId"]
        ):
            raise ValueError(f"Receipt linkage mismatch at {movement['ID']}")
        linked_shipments.add(shipment["ID"])
        actual = shipment["DeliveryDate"][:10]
        if not actual or date.fromisoformat(actual) > SNAPSHOT:
            if (shipment["Status"] == "Shipped" and shipment["DestinationId"] == warehouse
                    and date.fromisoformat(shipment["ShipDate"][:10]) <= SNAPSHOT):
                promised = date.fromisoformat(shipment["CommittedDeliveryDate"][:10])
                inbound.append(dict(item=line["ProductId"], supplier=order["SupplierId"],
                                    name=suppliers[order["SupplierId"]], shipment=shipment["ID"],
                                    line=movement["ID"], po=order["ID"],
                                    units=each(movement["Quantity"], movement["UoM"]),
                                    committed=promised.isoformat(),
                                    overdue=promised < SNAPSHOT, eta=shipment["ETA"][:10]))
            continue
        receipts[order["ID"]].add(shipment["ID"])
        quantity = Decimal(movement["Quantity"])
        received[key] += quantity
        if actual <= order["RequestedDeliveryDate"][:10]:
            timely[key] += quantity
    facts = []
    for key, order in orders.items():
        due = date.fromisoformat(order["RequestedDeliveryDate"][:10])
        if due > SNAPSHOT:
            continue
        required = needed[key]
        if not required:
            raise ValueError(f"No ordered lines for {key}")
        on_time = all(timely[line] >= qty for line, qty in required.items())
        outstanding = sum(max(0, qty - received[line]) for line, qty in required.items())
        facts.append(dict(orderId=key, supplier=order["SupplierId"], name=suppliers[order["SupplierId"]],
                          due=str(due), onTime=int(on_time), score=100 * int(on_time),
                          missing=float(outstanding), receipts=len(receipts[key])))
    # A shipment can contain several PO lines. Count its commitment once.
    commitments = defaultdict(lambda: {"due": 0, "onTime": 0})
    for key in linked_shipments:
        shipment = shipments[key]
        promised = shipment["CommittedDeliveryDate"][:10]
        if not promised or date.fromisoformat(promised) > SNAPSHOT:
            continue
        actual = shipment["DeliveryDate"][:10]
        totals = commitments[shipment["SupplierId"]]
        totals["due"] += 1
        totals["onTime"] += int(bool(actual) and actual <= promised)
    shipment_units = Counter()
    for row in inbound:
        shipment_units[row["shipment"]] += row["units"]
    for row in inbound:
        row["shipmentUnits"] = shipment_units[row["shipment"]]
    inbound.sort(key=lambda x: (x["committed"], x["eta"], x["shipment"], x["line"]))
    return facts, commitments, inbound


def prepare(folder):
    products = {r["ID"]: r["Name"] for r in read_rows(folder, "products")}
    lots = [dict(uid=r["id"], product=r["ProductId"], name=products[r["ProductId"]],
                 location=r["LocationId"], quantity=float(r["Quantity"]), uom=r["UoM"],
                 expiry=r["ExpirationDate"]) for r in read_rows(folder, "productInventory")]
    warehouse, = [r for r in read_rows(folder, "locations") if r["ID"] == "LOC-WARE-001"]
    lat, lon = map(float, warehouse["Coordinates"].split(","))
    facts, commitments, inbound = purchase_facts(folder, warehouse["ID"])
    queue, recipes = sales_facts(folder, products, warehouse["ID"])
    cases = receiving_cases(read_rows(Path(__file__).parent, "receiving-scenarios"), inbound)
    plan = dict(queue=queue, recipes=recipes, products=products, inbound=inbound, cases=cases,
                defaultDay="2026-12-14")
    return dict(snapshot=str(SNAPSHOT), orders=facts, commitments=commitments, lots=lots, plan=plan,
                warehouse=dict(id=warehouse["ID"], name=warehouse["Name"], lat=lat, lon=lon))


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1])), sys.stdout, allow_nan=False)
