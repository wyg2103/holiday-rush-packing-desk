"""A serialized, versioned decision log for one sample warehouse.

The REST entry point authenticates the caller and holds the warehouse lock.
These records never reserve stock, acknowledge a receipt or change SCO orders.
"""
import hashlib
import json
import re
from datetime import datetime, timezone


def encode(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    data = json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def annotate(plan, inventory):
    if "error" not in plan:
        # Bind the review to physical balances as well as the exact proposed picks.
        plan["planToken"] = fingerprint([inventory, plan])
    return plan


def valid_note(value):
    return isinstance(value, str) and 0 < len(value) <= 240 and value.strip() and all(
        " " <= c <= "~" for c in value)


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def summary(record):
    return {key: record[key] for key in (
        "id", "day", "scenario", "protect", "reason", "ready", "readyCents", "status",
        "version", "actor", "updated", "completed", "exceptions", "handoff")}


def actions(record):
    transitions = {
        "pending": ["approve", "reject", "cancel"],
        "approved": ["start", "cancel"],
        "conditional": ["cancel"],
        "active": ["report"],
    }
    handoff = record["handoff"]
    return transitions.get(record["status"], []) + [
        "acknowledge" if handoff and not handoff["acknowledged"] else "handoff"]


def get(store, key):
    try:
        return store[key]
    except KeyError:
        return None


def detail(store, key):
    if not matches(r"D[0-9]{6,10}", key):
        return {"error": "invalid_id"}
    value = get(store, key)
    if not value:
        return {"error": "not_found"}
    return json.loads(value)


def listing(store):
    last = int(get(store, "last") or 0)
    return {"items": [json.loads(store[f"summary:D{i:06d}"]) for i in range(last, 0, -1)]}


def new_record(store, data, actor, calculate):
    if set(data) != {"action", "requestId", "day", "scenario", "protect", "reason", "planToken"} or not (
        matches(r"[A-Za-z0-9_-]{8,80}", data["requestId"]) and valid_note(data["reason"])
        and matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", data["day"])
        and matches(r"[A-Za-z0-9:_-]{1,96}", data["scenario"])
        and matches(r"[A-Za-z0-9,-]{0,591}", data["protect"])
        and matches(r"[a-f0-9]{64}", data["planToken"])
    ):
        return {"error": "invalid_submission"}
    key = "request:" + data["requestId"]
    previous = get(store, key)
    digest = fingerprint([actor, data])
    if previous:
        saved, uid = json.loads(previous)
        return detail(store, uid) if digest == saved else {"error": "request_conflict"}
    plan = calculate(data)
    if "error" in plan or not plan["ready"]:
        return {"error": "invalid_plan"}
    if data["planToken"] != plan["planToken"]:
        return {"error": "stale_plan"}
    number = int(get(store, "last") or 0) + 1
    uid = f"D{number:06d}"
    record = dict(id=uid, day=data["day"], scenario=data["scenario"], protect=data["protect"],
                  status="pending", reason=data["reason"], actor=actor, version=0,
                  planToken=data["planToken"], ready=plan["ready"], readyCents=plan["readyCents"],
                  changes=plan["changes"], protection=plan.get("protection"),
                  tasks=[], completed=0, exceptions=0, events=[], handoff=None)
    store["last"] = number
    store[key] = encode([digest, uid])
    return save(store, record, actor, "submit", data["reason"])


def save(store, record, actor, action, note, **fields):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record["version"] += 1
    record["updated"] = now
    record["events"].append(dict(actor=actor, action=action, note=note, at=now,
                                 version=record["version"], **fields))
    record["actions"] = actions(record)
    store[record["id"]] = encode(record)
    store["summary:" + record["id"]] = encode(summary(record))
    return record


def update(store, data, actor, calculate):
    if not isinstance(data, dict) or not isinstance(data.get("action"), str):
        return {"error": "invalid_command"}
    action = data["action"]
    if action == "submit":
        return new_record(store, data, actor, calculate)
    fields = {"action", "id", "version", "note"}
    extra = {}
    if action == "report":
        fields.update(("order", "outcome"))
        if not isinstance(data.get("order"), str) or data.get("outcome") not in ("done", "exception"):
            return {"error": "invalid_report"}
        extra = dict(order=data["order"], outcome=data["outcome"])
    if set(data) != fields or type(data["version"]) is not int or not valid_note(data["note"]):
        return {"error": "invalid_command"}
    record = detail(store, data["id"])
    if "error" in record:
        return record
    if record["version"] != data["version"] or action not in actions(record):
        return {"error": "decision_conflict"}
    if action in ("approve", "start", "report"):
        plan = calculate(record)
        if plan.get("planToken") != record["planToken"]:
            if record["status"] == "active":
                store["active"] = ""
            record["status"] = "stale"
            save(store, record, actor, "stale", "Plan changed. Stop work and review Dispatch.")
            return {"error": "stale_plan"}
    if action == "approve":
        record["status"] = "approved" if record["scenario"] == "stock" else "conditional"
    elif action in ("reject", "cancel"):
        record["status"] = "rejected" if action == "reject" else "cancelled"
    elif action == "start":
        if get(store, "active"):
            return {"error": "run_active"}
        record["tasks"] = [dict(order=o["order"], customer=o["customer"], picks=o["picks"],
                                status="open", note="") for o in plan["orders"] if not o["missing"]]
        if record["scenario"] != "stock" or any(p["simulated"] for t in record["tasks"] for p in t["picks"]):
            return {"error": "invalid_plan"}
        store["active"] = record["id"]
        record["status"] = "active"
    elif action == "report":
        task = next((t for t in record["tasks"] if t["order"] == data["order"]), None)
        if not task or task["status"] != "open":
            return {"error": "task_conflict"}
        task.update(status=data["outcome"], note=data["note"])
        record["completed" if data["outcome"] == "done" else "exceptions"] += 1
        if record["completed"] + record["exceptions"] == len(record["tasks"]):
            record["status"] = "closed"
            store["active"] = ""
    elif action == "handoff":
        record["handoff"] = dict(note=data["note"], acknowledged=False)
    elif action == "acknowledge":
        record["handoff"]["acknowledged"] = True
    return save(store, record, actor, action, data["note"], **extra)


def serve(operation, value, actor):
    import iris
    from desk import reviewed_plan

    store = iris.gref("^PackingDecisions")
    if operation == "list":
        return encode(listing(store))
    if operation == "get":
        return encode(detail(store, value))
    try:
        data = json.loads(value)
    except (ValueError, RecursionError):
        return encode({"error": "invalid_json"})

    def calculate(item):
        return reviewed_plan(item["day"], item["scenario"], item["protect"])

    iris.tstart()
    try:
        result = encode(update(store, data, actor, calculate))
        iris.tcommit()
        return result
    except Exception:
        iris.trollback()
        raise
