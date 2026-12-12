"""A deterministic, read-only allocation for one warehouse and dispatch day."""
from collections import Counter, defaultdict
from datetime import timedelta


def first_expiry(ship):
    """Exclude the entire 21st calendar day, including late timestamps."""
    return (ship + timedelta(days=22)).isoformat()


def stock_status(lot, ship):
    if not lot["expires"]:
        return "Check label"
    if lot["expires"] < ship.isoformat():
        return "Expired"
    if lot["expires"] < first_expiry(ship):
        return "Short dated"
    if not lot["lot"]:
        return "Check label"
    return "Eligible"


def inspection(case, ship):
    accepted = []
    held = short = 0
    for lot in case["lots"]:
        if lot["inspection"] != "released":
            held += lot["units"]
        elif lot["expires"] < first_expiry(ship):
            short += lot["units"]
        else:
            accepted.append(lot)
    return dict(**case, released=sum(r["units"] for r in accepted), held=held, short=short), accepted


def allocate(orders, available, lots):
    # Test the entire basket mix before consuming even one unit. A later order
    # may still fit, and no order may reuse quantities assigned earlier.
    remaining = available.copy()
    offsets = Counter()
    results = []
    for order in orders:
        missing = {part: qty - remaining[part] for part, qty in order["needs"].items()
                   if remaining[part] < qty}
        picks = []
        if not missing:
            for part, qty in order["needs"].items():
                remaining[part] -= qty
                while qty:
                    lot = lots[part][offsets[part]]
                    take = min(qty, lot["left"])
                    picks.append(dict(item=part, lot=lot["lot"], units=take, expires=lot["expires"],
                                      simulated=lot["simulated"]))
                    qty -= take
                    lot["left"] -= take
                    if not lot["left"]:
                        offsets[part] += 1
        results.append(dict(**order, missing=missing, picks=picks))
    return results


def dispatch_plan(source, inventory, ship, scenario="stock"):
    if scenario != "stock" and scenario not in source["cases"]:
        return {"error": "unknown_scenario"}
    day = ship.isoformat()
    due = [order for order in source["queue"] if order["due"] <= day]
    need = Counter()
    for order in due:
        need.update(order["needs"])

    stock = Counter()
    lots = defaultdict(list)
    buckets = Counter()
    for row in inventory:
        if row["unit"] != "Each" or int(row["available"]) != row["available"]:
            raise ValueError("Dispatch planning requires whole Each units")
        quantity = int(row["available"])
        status = stock_status(row, ship)
        buckets[status] += quantity
        if status == "Eligible":
            part = row["product"]
            stock[part] += quantity
            lots[part].append(dict(lot=row["lot"], left=quantity, expires=row["expires"], simulated=False))

    available = stock.copy()
    cases = {}
    for key, case in source["cases"].items():
        cases[key], accepted = inspection(case, ship)
        if key == scenario:
            part = case["item"]
            available[part] += cases[key]["released"]
            lots[part].extend(dict(lot=r["lot"], left=r["units"], expires=r["expires"], simulated=True)
                              for r in accepted)
    # SQL already orders physical ties by full expiry timestamp and inventory UID.
    for rows in lots.values():
        rows.sort(key=lambda row: row["expires"])
    orders = allocate(due, available, lots)
    waiting = Counter()
    for order in orders:
        waiting.update(order["missing"].keys())
    materials = []
    for part, units in sorted(need.items()):
        materials.append(dict(item=part, name=source["products"][part], demand=units, available=stock[part],
                              added=available[part] - stock[part], gap=max(0, units - available[part]),
                              affected=waiting[part], inbound=[row for row in source["inbound"]
                                                            if row["item"] == part and row["overdue"]]))
    materials.sort(key=lambda part: (-part["affected"], -part["gap"], part["item"]))
    ready = sum(not order["missing"] for order in orders)
    return dict(day=day, firstExpiry=first_expiry(ship), scenario=scenario, cases=cases, orders=orders, materials=materials,
                products=source["products"], recipes=source["recipes"], inventory=buckets,
                total=len(orders), ready=ready, waiting=len(orders) - ready,
                baskets=sum(sum(o["baskets"].values()) for o in orders))
