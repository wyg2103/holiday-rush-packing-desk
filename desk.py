"""Business logic called by Packing.API inside the SC namespace."""
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import iris

ROOT = Path("/tmp/packing-desk")
WAREHOUSE = "LOC-WARE-001"
LIMIT = 75


def rows(sql, *args):
    return list(iris.sql.exec(sql, *args))


def seed():
    sample = json.loads((ROOT / "sample.json").read_text())
    # Install is transactional. Existing non-demo native inventory rows are untouched.
    iris.tstart()
    try:
        for r in sample["orders"]:
            iris.sql.exec(
                "INSERT OR UPDATE INTO Packing.Receipt (OrderId,Supplier,SupplierName,DueDay,"
                "Score,MissingUnits,ReceiptCount) VALUES (?,?,?,?,?,?,?)",
                r["orderId"], r["supplier"], r["name"], r["due"], r["score"], r["missing"], r["receipts"])
        for lot in sample["lots"]:
            iris.sql.exec(
                "INSERT OR UPDATE INTO SC_Data.ProductInventory (uid,siteLocationId,productId,"
                "lotNumber,quantity,quantityUom,expirationDate) VALUES (?,?,?,?,?,?,?)",
                lot["uid"], lot["location"], lot["product"], lot["uid"], lot["quantity"],
                lot["uom"], lot["expiry"])
        settings = iris.gref("^PackingDesk")
        settings["day"] = sample["snapshot"]
        settings["warehouse"] = json.dumps(sample["warehouse"])
        settings["commitments"] = json.dumps(sample["commitments"])
        settings["items"] = json.dumps({r["product"]: r["name"] for r in sample["lots"]})
        # Earlier installs could store an Embedded Python object reference for a reading without an issue.
        iris.sql.exec("UPDATE Packing.Observation SET IssueUid=NULL WHERE Humidity<? AND IssueUid IS NOT NULL", LIMIT)
        iris.tcommit()
    except Exception:
        iris.trollback()
        raise


def shipping_cutoff(ship):
    return (ship + timedelta(days=22)).isoformat() + " 00:00:00"


def lot_record(row):
    uid, number, product, units, uom, expiry = row
    return dict(inventoryId=uid, lot=number or None, product=product, available=float(units),
                unit=uom, expires=str(expiry)[:10])


LOT_COLUMNS = "uid, lotNumber, productId, quantity-COALESCE(quantityReserved,0), quantityUom, expirationDate"
AVAILABLE_STOCK = " FROM SC_Data.ProductInventory WHERE siteLocationId=? AND quantity>COALESCE(quantityReserved,0)"


def eligible_lot(item, day):
    try:
        ship = date.fromisoformat(day)
        if ship.isoformat() != day or ship.year > 9998:
            raise ValueError
    except ValueError:
        return {"error": "invalid_ship_date"}
    if day < iris.gref("^PackingDesk")["day"]:
        return {"error": "before_inventory_snapshot"}
    result = rows(
        "SELECT TOP 1 " + LOT_COLUMNS + AVAILABLE_STOCK +
        " AND productId=? AND expirationDate>=? ORDER BY expirationDate,uid", WAREHOUSE, item, shipping_cutoff(ship))
    if not result:
        return {"error": "no_eligible_lot", "product": item, "shipDate": day}
    lot = lot_record(result[0])
    lot.update(shipDate=day, remainingDays=(date.fromisoformat(lot["expires"])-ship).days)
    return lot


def held_lots(item):
    cutoff = shipping_cutoff(date.fromisoformat(iris.gref("^PackingDesk")["day"]))
    result = rows("SELECT " + LOT_COLUMNS + AVAILABLE_STOCK +
                  " AND productId=? AND expirationDate<? ORDER BY expirationDate,uid", WAREHOUSE, item, cutoff)
    return [lot_record(row) for row in result]


def humidity(payload):
    try:
        doc = json.loads(payload)
        current = doc["current"]
        rh = current["relative_humidity_2m"]
        stamp = datetime.strptime(current["time"], "%Y-%m-%dT%H:%M")
        warehouse = json.loads(iris.gref("^PackingDesk")["warehouse"])
        if (type(rh) not in (int, float) or not math.isfinite(rh) or not 0 <= rh <= 100
                or round(rh, 2) != rh
                or doc["current_units"]["relative_humidity_2m"] != "%"
                or doc["utc_offset_seconds"] != 0 or doc["source"] not in ("Open-Meteo", "Demo replay")
                or abs(float(doc["latitude"]) - warehouse["lat"]) > 0.15
                or abs(float(doc["longitude"]) - warehouse["lon"]) > 0.15
                or not all(math.isfinite(float(doc[k])) for k in ("latitude", "longitude"))):
            raise ValueError
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"error": "invalid_weather_observation"}
    source = doc["source"]
    uid = ("PACK-RH-" + ("DEMO-" if source == "Demo replay" else "LIVE-") + stamp.strftime("%Y%m%d%H%M"))
    issue_id = None
    iris.tstart()
    try:
        existing = rows("SELECT Humidity FROM Packing.Observation WHERE EventKey=?", uid)
        if existing and float(existing[0][0]) != rh:
            iris.trollback()
            return {"error": "conflicting_observation"}
        if rh >= LIMIT:
            issue_id = uid
            if not rows("SELECT uid FROM SC_Data.Issue WHERE uid=?", uid):
                description = (f"{source}: {rh}% outdoor RH at {stamp:%Y-%m-%d %H:%M} UTC. "
                               "Check indoor RH near the receiving doors and inspect unsealed bakery cases.")
                issue = iris.cls("SC.Data.Issue")._New()
                issue.uid = uid
                issue.description = description
                issue.impactedObjectType = "Location"
                issue.impactedObjectId = WAREHOUSE
                issue.triggerType = "API"
                issue.status = "open"
                issue.severity = 3
                status = issue._Save()
                if status != 1:
                    raise RuntimeError(iris.cls("%SYSTEM.Status").GetErrorText(status))
        reading = dict(time=stamp.isoformat(timespec="minutes"), rh=rh, source=source, issue=issue_id)
        if not existing:
            # Emit SQL NULL inside IRIS instead of binding Python None to a string column.
            iris.sql.exec("INSERT INTO Packing.Observation (EventKey,Site,SourceName,Observed,Humidity,IssueUid) "
                          "VALUES (?,?,?,?,?,CASE WHEN ?=1 THEN ? ELSE NULL END)",
                          uid, WAREHOUSE, source, reading["time"], rh, int(issue_id is not None), uid)
        iris.tcommit()
    except Exception:
        iris.trollback()
        raise
    return reading


def brief():
    state = iris.gref("^PackingDesk")
    products = json.loads(state["items"])
    commitments = json.loads(state["commitments"])
    suppliers = [dict(code=code, name=name, due=int(total), onTime=int(ok), pct=round(float(pct), 1),
                      split=int(split), missing=float(missing))
                 for code, name, total, ok, pct, split, missing in rows(
                     "SELECT Supplier,SupplierName,COUNT(*),SUM(CASE WHEN Score=100 THEN 1 ELSE 0 END),"
                     "AVG(Score),SUM(CASE WHEN ReceiptCount>1 THEN 1 ELSE 0 END),SUM(MissingUnits) "
                     "FROM Packing.Receipt GROUP BY Supplier,SupplierName ORDER BY AVG(Score),Supplier")]
    for supplier in suppliers:
        supplier["commitments"] = commitments.get(supplier["code"], {"due": 0, "onTime": 0})
    day = state["day"]
    cutoff = shipping_cutoff(date.fromisoformat(day))
    holds = [dict(item=item, name=products.get(item,item), lots=int(n), units=float(units))
             for item,n,units in rows("SELECT productId,COUNT(*),SUM(quantity-COALESCE(quantityReserved,0))" +
                AVAILABLE_STOCK + " AND expirationDate<? GROUP BY productId ORDER BY 3 DESC,productId", WAREHOUSE, cutoff)]
    issues = [dict(id=key, status=status, text=description) for key,status,description in rows(
        "SELECT TOP 10 uid,status,description FROM SC_Data.Issue WHERE impactedObjectId=? AND uid LIKE 'PACK-RH-%' "
        "ORDER BY recordCreatedTime DESC,uid DESC", WAREHOUSE)]
    def latest(source):
        observations = rows("SELECT TOP 1 Observed,Humidity,IssueUid FROM Packing.Observation "
                            "WHERE Site=? AND SourceName=? ORDER BY Observed DESC", WAREHOUSE, source)
        if observations:
            t, rh, issue = observations[0]
            return dict(time=t, rh=float(rh), source=source, issue=issue or None)

    live = latest("Open-Meteo")
    replay = latest("Demo replay")
    return dict(day=day, warehouse=json.loads(state["warehouse"]), suppliers=suppliers, holds=holds,
                items=products, weather=live or replay, replay=replay, issues=issues)


def dispatch(action, value, day):
    if action == "lot":
        answer = eligible_lot(value, day)
    elif action == "holds":
        answer = held_lots(value)
    elif action == "weather":
        answer = humidity(value)
    else:
        answer = brief()
    return json.dumps(answer, allow_nan=False)
