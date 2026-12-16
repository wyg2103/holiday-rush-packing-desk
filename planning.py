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
    if not (lot["lot"] or "").strip():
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


def line_case(inbound, ship, scenario):
    fields = scenario.split(":")
    if len(fields) != 3 or fields[0] != "line":
        return None
    _, line, qty = fields
    row = next((r for r in inbound if r["line"] == line and r["committed"] <= ship.isoformat()), None)
    if (not row or not qty.isascii() or not qty.isdigit() or qty.startswith("0")
            or len(qty) > len(str(row["units"])) or int(qty) > row["units"]):
        return None
    # No receipt date or QC certificate exists yet. Model only the minimum safe life.
    lots = [dict(lot="WHAT-IF-" + line, inspection="released", units=int(qty), expires=first_expiry(ship))]
    if int(qty) < row["units"]:
        lots.append(dict(lot="PENDING-" + line, inspection="hold", units=row["units"] - int(qty), expires=None))
    return dict(label="Assumed QC release", item=row["item"], line=line, shipment=row["shipment"], lots=lots)


def impact(orders, baseline):
    # An earlier order may consume a different scarce part. Compare by order identity,
    # never equate the change in total ready orders with the number newly ready.
    gained = lost = net = 0
    by_id = {r["order"]: r for r in baseline}
    for order in orders:
        before = by_id[order["order"]]
        was_waiting = bool(before["missing"])
        if was_waiting != bool(order["missing"]):
            order["previousMissing"] = before["missing"]
            if was_waiting:
                gained += 1
                net += order["valueCents"]
            else:
                lost += 1
                net -= order["valueCents"]
    return dict(newlyReady=gained, backToWaiting=lost, netReadyCents=net)


def priority_preview(due, stock_plan, regular, protect, available, lots):
    # Stock readiness is the starting list. The operator decides which promises to simulate.
    # A new receipt can change who fits even when the total ready count goes up.
    stock_ready = {r["order"] for r in stock_plan if not r["missing"]}
    normal = {r["order"] for r in regular if not r["missing"]}
    displaced = [r["order"] for r in regular if r["missing"] and r["order"] in stock_ready]
    if not displaced:
        return None
    if protect == "ready":
        chosen = stock_ready
    elif protect == "displaced":
        chosen = set(displaced)
    else:
        ids = protect.split(",")
        chosen = set(ids)
        if len(ids) > 16 or len(chosen) != len(ids) or not chosen.issubset(displaced):
            return None
    # Stable partition. Allocate once against fresh lots and keep the actual pick sequence.
    priority = sorted(due, key=lambda r: r["order"] not in chosen)
    orders = allocate(priority, available, lots)
    after = {r["order"] for r in orders if not r["missing"]}
    summary = dict(protectedOrders=[r["order"] for r in due if r["order"] in chosen],
                   displaced=displaced, defaultReady=len(normal),
                   defaultReadyCents=sum(r["valueCents"] for r in regular if not r["missing"]),
                   movedIn=[r["order"] for r in due if r["order"] in after and r["order"] not in normal],
                   movedOut=[r["order"] for r in due if r["order"] in normal and r["order"] not in after])
    return orders, summary


def dispatch_plan(source, inventory, ship, scenario="stock", protect=""):
    day = ship.isoformat()
    if protect and scenario == "stock":
        return {"error": "invalid_protection"}
    options = source["cases"].copy()
    if scenario != "stock" and scenario not in options:
        selected = line_case(source["inbound"], ship, scenario)
        if not selected:
            return {"error": "unknown_scenario"}
        options[scenario] = selected
    due = [order for order in source["queue"] if order["due"] <= day]
    need = Counter()
    for order in due:
        need.update(order["needs"])

    stock = Counter()
    lots = defaultdict(list)
    buckets = Counter()
    checks = []
    for row in inventory:
        if row["unit"] != "Each" or int(row["available"]) != row["available"]:
            raise ValueError("Dispatch planning requires whole Each units")
        quantity = int(row["available"])
        status = stock_status(row, ship)
        buckets[status] += quantity
        if status == "Check label":
            checks.append(row)
        if status == "Eligible":
            part = row["product"]
            stock[part] += quantity
            lots[part].append(dict(lot=row["lot"], left=quantity, expires=row["expires"], simulated=False))

    baseline = None
    if scenario != "stock":
        original = {part: [row.copy() for row in rows] for part, rows in lots.items()}
        baseline = allocate(due, stock, original)
    available = stock.copy()
    cases = {}
    for key, case in options.items():
        cases[key], accepted = inspection(case, ship)
        if key == scenario:
            part = case["item"]
            available[part] += cases[key]["released"]
            lots[part].extend(dict(lot=r["lot"], left=r["units"], expires=r["expires"], simulated=True)
                              for r in accepted)
    # SQL already orders physical ties by full expiry timestamp and inventory UID.
    for rows in lots.values():
        rows.sort(key=lambda row: row["expires"])
    if protect:
        unprotected = {part: [row.copy() for row in rows] for part, rows in lots.items()}
        regular = allocate(due, available, unprotected)
        preview = priority_preview(due, baseline, regular, protect, available, lots)
        if preview is None:
            return {"error": "invalid_protection"}
        orders, comparison = preview
    else:
        orders = allocate(due, available, lots)
    waiting = Counter()
    for order in orders:
        waiting.update(order["missing"].keys())
    inbound = defaultdict(list)
    alternatives = defaultdict(list)
    for row in source["inbound"]:
        if row["committed"] <= day:
            (inbound if row["overdue"] else alternatives)[row["item"]].append(row)
    materials = []
    for part, units in sorted(need.items()):
        materials.append(dict(item=part, name=source["products"][part], demand=units, available=stock[part],
                              added=available[part] - stock[part], gap=max(0, units - available[part]),
                              affected=waiting[part], inbound=inbound[part], alternatives=alternatives[part]))
    materials.sort(key=lambda part: (-part["affected"], -part["gap"], part["item"]))
    ready = sum(not order["missing"] for order in orders)
    total_value = sum(o["valueCents"] for o in orders)
    waiting_value = sum(o["valueCents"] for o in orders if o["missing"])
    result = dict(day=day, firstExpiry=first_expiry(ship), scenario=scenario, cases=cases, orders=orders, materials=materials,
                products=source["products"], recipes=source["recipes"], inventory=buckets, labelChecks=checks,
                totalCents=total_value, readyCents=total_value - waiting_value, waitingCents=waiting_value,
                changes=impact(orders, baseline) if baseline is not None else None,
                total=len(orders), ready=ready, waiting=len(orders) - ready,
                baskets=sum(sum(o["baskets"].values()) for o in orders))
    if protect:
        result["protection"] = comparison
    return result
