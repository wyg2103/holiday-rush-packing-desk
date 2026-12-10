"""Turn official PO/receipt lines into one auditable fact per due purchase order."""
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

SNAPSHOT = date(2026, 12, 11)


def read_rows(folder, table):
    with (folder / (table + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def purchase_facts(folder):
    orders = {r["ID"]: r for r in read_rows(folder, "purchaseOrders")}
    suppliers = {r["ID"]: r["Name"] for r in read_rows(folder, "suppliers")}
    lines = {r["ID"]: r for r in read_rows(folder, "purchaseOrderLines")}
    shipments = {r["ID"]: r for r in read_rows(folder, "supplyShipments")}
    needed = defaultdict(dict)
    for key, line in lines.items():
        needed[line["OrderId"]][key] = Decimal(line["Quantity"])
    received = defaultdict(Decimal)
    timely = defaultdict(Decimal)
    receipts = defaultdict(set)
    linked_shipments = set()
    for movement in read_rows(folder, "supplyShipmentLines"):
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
    return facts, commitments


def prepare(folder):
    products = {r["ID"]: r["Name"] for r in read_rows(folder, "products")}
    lots = [dict(uid=r["id"], product=r["ProductId"], name=products[r["ProductId"]],
                 location=r["LocationId"], quantity=float(r["Quantity"]), uom=r["UoM"],
                 expiry=r["ExpirationDate"]) for r in read_rows(folder, "productInventory")]
    warehouse, = [r for r in read_rows(folder, "locations") if r["ID"] == "LOC-WARE-001"]
    lat, lon = map(float, warehouse["Coordinates"].split(","))
    facts, commitments = purchase_facts(folder)
    return dict(snapshot=str(SNAPSHOT), orders=facts, commitments=commitments, lots=lots,
                warehouse=dict(id=warehouse["ID"], name=warehouse["Name"], lat=lat, lon=lon))


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1])), sys.stdout, allow_nan=False)
