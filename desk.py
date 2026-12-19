"""Business logic called by Packing.API inside the SC namespace."""
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import iris

from planning import dispatch_plan, first_expiry, stock_status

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
        source = sample["plan"]
        settings["planning"] = json.dumps(source, separators=(",", ":"))
        settings["defaultDay"] = source["defaultDay"]
        # The native pivots describe the Monday baseline, never a user's preview.
        day = date.fromisoformat(source["defaultDay"])
        stock = inventory()
        # Refresh only our derived snapshots. An upsert alone leaves phantom lots
        # after a reservation takes the last free unit, or orders leave the queue.
        # Embedded SQL raises on an empty DELETE (SQLCODE 100) at first install.
        for table in ("Packing.StockFact", "Packing.DispatchFact"):
            if rows("SELECT TOP 1 ID FROM " + table):
                iris.sql.exec("DELETE FROM " + table)
        for row in stock:
            iris.sql.exec(
                "INSERT INTO Packing.StockFact (InventoryKey,StockBand,Units) VALUES (?,?,?)",
                row["inventoryId"], stock_status(row, day), row["available"])
        for order in dispatch_plan(source, stock, day)["orders"]:
            waiting = bool(order["missing"])
            iris.sql.exec(
                "INSERT INTO Packing.DispatchFact (OrderKey,Outcome,Baskets,ReadyScore) VALUES (?,?,?,?)",
                order["order"], "Waiting" if waiting else "Ready", sum(order["baskets"].values()),
                0 if waiting else 100)
        iris.tcommit()
    except Exception:
        iris.trollback()
        raise


def shipping_cutoff(ship):
    return first_expiry(ship) + " 00:00:00"


def lot_record(row):
    uid, number, product, units, uom, expiry = row
    return dict(inventoryId=uid, lot=number if (number or "").strip() else None, product=product, available=float(units),
                unit=uom, expires=str(expiry)[:10] if expiry else None)


LOT_COLUMNS = "uid, lotNumber, productId, quantity-COALESCE(quantityReserved,0), quantityUom, expirationDate"
AVAILABLE_STOCK = " FROM SC_Data.ProductInventory WHERE siteLocationId=? AND quantity>COALESCE(quantityReserved,0)"


def inventory():
    return [lot_record(r) for r in rows("SELECT " + LOT_COLUMNS + AVAILABLE_STOCK +
                                      " ORDER BY expirationDate,uid", WAREHOUSE)]


def ship_date(day):
    try:
        ship = date.fromisoformat(day)
        if ship.isoformat() != day or ship.year > 9998:
            raise ValueError
    except ValueError:
        return {"error": "invalid_ship_date"}
    if day < iris.gref("^PackingDesk")["day"]:
        return {"error": "before_inventory_snapshot"}
    return ship


def eligible_lot(item, day):
    ship = ship_date(day)
    if isinstance(ship, dict):
        return ship
    query = "SELECT TOP 1 " + LOT_COLUMNS + AVAILABLE_STOCK + " AND productId=? AND expirationDate>=?"
    order = " ORDER BY expirationDate,uid"
    params = (WAREHOUSE, item, shipping_cutoff(ship))
    result = rows(query + order, *params)
    if not result:
        return {"error": "no_eligible_lot", "product": item, "shipDate": day}
    lot = lot_record(result[0])
    if not lot["lot"]:
        # Preserve the explicit null-label response when there is nothing pickable.
        # Otherwise an untraceable lot must never hide a usable one.
        candidates = rows(query.replace("TOP 1 ", "") + order, *params)
        lot = next((lot_record(row) for row in candidates if (row[1] or "").strip()), lot)
    lot.update(shipDate=day, remainingDays=(date.fromisoformat(lot["expires"])-ship).days)
    return lot


def held_lots(item, day=None):
    ship = ship_date(iris.gref("^PackingDesk")["day"] if day is None else day)
    if isinstance(ship, dict):
        return ship
    cutoff = shipping_cutoff(ship)
    result = rows("SELECT " + LOT_COLUMNS + AVAILABLE_STOCK +
                  " AND productId=? AND expirationDate<? ORDER BY expirationDate,uid", WAREHOUSE, item, cutoff)
    return [lot_record(row) for row in result]


def humidity(payload):
    try:
        doc = json.loads(payload)
        current = doc["current"]
        rh = current["relative_humidity_2m"]
        stamp = datetime.strptime(current["time"], "%Y-%m-%dT%H:%M")
        if (doc["source"] == "Open-Meteo" and
                stamp.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) + timedelta(minutes=15)):
            raise ValueError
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
        existing = rows("SELECT Humidity,IssueUid FROM Packing.Observation WHERE EventKey=?", uid)
        if existing and float(existing[0][0]) != rh:
            iris.trollback()
            return {"error": "conflicting_observation"}
        if rh >= LIMIT:
            # A retry keeps its original link even if an operator has since closed it.
            issue_id = existing[0][1] if existing else uid
            if not existing:
                # A later observation may already exist when a delayed reading arrives.
                previous = rows("SELECT TOP 1 Observed,IssueUid,Humidity FROM Packing.Observation "
                                "WHERE Site=? AND SourceName=? AND Observed<? ORDER BY Observed DESC",
                                WAREHOUSE, source, stamp.isoformat(timespec="minutes"))
                if previous and float(previous[0][2]) >= LIMIT and previous[0][1] and (
                        stamp - datetime.fromisoformat(previous[0][0]) == timedelta(minutes=15)):
                    prior_id = previous[0][1]
                    if rows("SELECT uid FROM SC_Data.Issue WHERE uid=? AND LOWER(status)='open'", prior_id):
                        issue_id = prior_id
            if not existing and issue_id == uid and not rows("SELECT uid FROM SC_Data.Issue WHERE uid=?", uid):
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
            values = (uid, WAREHOUSE, source, reading["time"], rh)
            if issue_id:
                iris.sql.exec("INSERT INTO Packing.Observation (EventKey,Site,SourceName,Observed,Humidity,IssueUid) "
                              "VALUES (?,?,?,?,?,?)", *values, issue_id)
            else:
                iris.sql.exec("INSERT INTO Packing.Observation (EventKey,Site,SourceName,Observed,Humidity) "
                              "VALUES (?,?,?,?,?)", *values)
        iris.tcommit()
    except Exception:
        iris.trollback()
        raise
    return reading


def active_alerts(source, after):
    prefix = {"live": "PACK-RH-LIVE-", "replay": "PACK-RH-DEMO-"}.get(source)
    if not prefix or (after and (not after.startswith(prefix) or len(after) != len(prefix) + 12
                                 or not after[len(prefix):].isdigit())):
        return {"error": "invalid_alert_cursor"}
    # The issue UID embeds its first observation time. Keep unresolved work
    # separate from the ten most recently created issues, oldest observation first.
    where = (" FROM SC_Data.Issue WHERE impactedObjectId=? AND uid LIKE ? "
             "AND LOWER(status) NOT IN ('closed','resolved')")
    params = (WAREHOUSE, prefix + "%")
    count = rows("SELECT COUNT(*)" + where, *params)[0][0]
    records = rows("SELECT TOP 11 uid,status,description" + where + " AND uid>? ORDER BY uid",
                   *params, after or prefix)
    issues = [dict(id=key, status=status, text=text) for key, status, text in records[:10]]
    return dict(source=source, total=int(count), issues=issues,
                next=issues[-1]["id"] if len(records) > 10 else None)


def recent_issues():
    return [dict(id=key, status=status, text=description) for key, status, description in rows(
        "SELECT TOP 10 uid,status,description FROM SC_Data.Issue WHERE impactedObjectId=? AND uid LIKE 'PACK-RH-%' "
        "ORDER BY recordCreatedTime DESC,uid DESC", WAREHOUSE)]


POLL_ERRORS = ("network", "provider", "invalid", "store")
POLL_HISTORY_LIMIT = 96


def recent_polls(state, stats):
    return json.loads(state[stats["historyKey"]]) if "historyKey" in stats else []


def record_poll(outcome, receipt, trace=None):
    # One service worker writes one atomic summary per completed automatic poll.
    # Manual uploads, message retries inside the operation and replays never count.
    if outcome not in (*POLL_ERRORS, "success", "deferred"):
        raise ValueError("Unrecognized collection outcome")
    state = iris.gref("^PackingDesk")
    stats = json.loads(state["pollStats"])
    if outcome == "deferred":
        stats["deferred"] = stats.get("deferred", 0) + 1
        state["pollStats"] = json.dumps(stats, separators=(",", ":"))
        return
    trace = trace or {}
    tries = trace.get("tries", [])
    if len(tries) > 3 or any(not (type(t) is int and 100 <= t <= 599) and
                             t not in ("network", "ok", "invalid") for t in tries):
        raise ValueError("Invalid weather attempt trace")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stats["retryNotBefore"] = trace.get("retryNotBefore")
    for t in tries:
        if type(t) is int:
            stats["lastHttpStatus"] = t
            stats["lastHttpAt"] = now
    if len(tries) > 1:
        stats["retryPolls"] = stats.get("retryPolls", 0) + 1
        if outcome == "success":
            stats["retrySuccesses"] = stats.get("retrySuccesses", 0) + 1
    stats["lastAttempt"] = now
    stats["outcome"] = outcome
    stats[outcome] = stats.get(outcome, 0) + 1
    if outcome == "success":
        if stats.get("failureStreak"):
            stats["lastRecovery"] = dict(failedAt=stats.pop("failedSince"), recoveredAt=now,
                                         failures=stats["failureStreak"])
            stats["failureStreak"] = 0
        stats["lastSuccess"] = now
        stats["receipt"] = json.loads(receipt)
    else:
        stats.setdefault("failedSince", now)
        stats["failureStreak"] = stats.get("failureStreak", 0) + 1
        stats["lastFailure"] = now
        stats["reason"] = outcome
    # Publish a complete snapshot with one pointer change. Brief never reads the history.
    history = recent_polls(state, stats)
    history.append(dict(at=now, outcome=outcome, tries=tries))
    slot = "pollHistoryB" if stats.get("historyKey") == "pollHistoryA" else "pollHistoryA"
    state[slot] = json.dumps(history[-POLL_HISTORY_LIMIT:], separators=(",", ":"))
    stats["historyKey"] = slot
    state["pollStats"] = json.dumps(stats, separators=(",", ":"))


def collector_state(details=True):
    state = iris.gref("^PackingDesk")
    stats = json.loads(state["pollStats"])
    errors = {key: stats.get(key, 0) for key in POLL_ERRORS}
    failed = sum(errors.values())
    ok = stats.get("success", 0)
    receipt = stats.get("receipt")
    age = None
    now = datetime.now(timezone.utc)
    if receipt:
        observed = datetime.fromisoformat(receipt["time"]).replace(tzinfo=timezone.utc)
        age = int((now - observed).total_seconds() // 60)
    summary = dict(attempts=ok + failed, successes=ok, failed=failed, errors=errors,
                lastAttempt=stats.get("lastAttempt"), lastSuccess=stats.get("lastSuccess"),
                lastFailure=stats.get("lastFailure"), reason=stats.get("reason"), outcome=stats.get("outcome"),
                receipt=receipt, ageMinutes=age, stale=age is None or age >= 30 or age < -15)
    if details:
        resume = stats.get("retryNotBefore")
        summary.update(retryPolls=stats.get("retryPolls", 0), retrySuccesses=stats.get("retrySuccesses", 0),
                       lastHttpStatus=stats.get("lastHttpStatus"), lastHttpAt=stats.get("lastHttpAt"),
                       failureStreak=stats.get("failureStreak", 0), lastRecovery=stats.get("lastRecovery"),
                       retryNotBefore=resume if resume and datetime.fromisoformat(resume) > now else None,
                       deferred=stats.get("deferred", 0), history=recent_polls(state, stats))
    return summary


def weather_state(details=False):
    def latest(source):
        observations = rows("SELECT TOP 1 Observed,Humidity,IssueUid FROM Packing.Observation "
                            "WHERE Site=? AND SourceName=? ORDER BY Observed DESC", WAREHOUSE, source)
        if observations:
            t, rh, issue = observations[0]
            # Older installs may have a spurious reference on readings below the limit.
            return dict(time=t, rh=float(rh), source=source, issue=(issue or None) if float(rh) >= LIMIT else None)

    live = latest("Open-Meteo")
    replay = latest("Demo replay")
    age = None
    if live:
        observed = datetime.fromisoformat(live["time"]).replace(tzinfo=timezone.utc)
        age = int((datetime.now(timezone.utc) - observed).total_seconds() // 60)
    return dict(weather=live or replay, replay=replay, liveAgeMinutes=age, issues=recent_issues(),
                collector=collector_state(details),
                stale=age is not None and (age >= 30 or age < -15))


def brief(day=None):
    state = iris.gref("^PackingDesk")
    ship = ship_date(state["day"] if day is None else day)
    if isinstance(ship, dict):
        return ship
    products = json.loads(state["items"])
    commitments = json.loads(state["commitments"])
    suppliers = [dict(code=code, name=name, due=int(total), onTime=int(ok), pct=round(float(pct), 1),
                      split=int(split), missing=float(missing), openOrders=int(unfilled))
                 for code, name, total, ok, pct, split, missing, unfilled in rows(
                     "SELECT Supplier,SupplierName,COUNT(*),SUM(CASE WHEN Score=100 THEN 1 ELSE 0 END),"
                     "AVG(Score),SUM(CASE WHEN ReceiptCount>1 THEN 1 ELSE 0 END),SUM(MissingUnits),"
                     "SUM(CASE WHEN MissingUnits>0 THEN 1 ELSE 0 END) "
                     "FROM Packing.Receipt GROUP BY Supplier,SupplierName ORDER BY AVG(Score),Supplier")]
    for supplier in suppliers:
        supplier["commitments"] = commitments.get(supplier["code"], {"due": 0, "onTime": 0})
    cutoff = shipping_cutoff(ship)
    holds = [dict(item=item, name=products.get(item,item), lots=int(n), units=float(units))
             for item,n,units in rows("SELECT productId,COUNT(*),SUM(quantity-COALESCE(quantityReserved,0))" +
                AVAILABLE_STOCK + " AND expirationDate<? GROUP BY productId ORDER BY 3 DESC,productId", WAREHOUSE, cutoff)]
    return dict(day=state["day"], shipDate=ship.isoformat(), defaultDay=state["defaultDay"],
                warehouse=json.loads(state["warehouse"]), suppliers=suppliers, holds=holds,
                items=products, **weather_state())


def reviewed_plan(day, scenario, protect):
    from decisions import annotate
    ship = ship_date(day)
    if isinstance(ship, dict):
        return ship
    source = json.loads(iris.gref("^PackingDesk")["planning"])
    stock = inventory()
    return annotate(dispatch_plan(source, stock, ship, scenario, protect), stock)


def dispatch(action, value, day, protect=""):
    if action == "lot":
        answer = eligible_lot(value, day)
    elif action == "holds":
        answer = held_lots(value, day)
    elif action == "plan":
        answer = reviewed_plan(day, value, protect)
    elif action == "alerts":
        answer = active_alerts(value, day)
    elif action == "weather":
        answer = humidity(value)
    elif action == "readings":
        answer = weather_state(details=True)
    else:
        answer = brief(day)
    return json.dumps(answer, allow_nan=False, separators=(",", ":"))
