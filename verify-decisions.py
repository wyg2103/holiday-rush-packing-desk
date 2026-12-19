"""Exercise the local decision API on the disposable end-to-end database only."""
import base64
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from client import BASE, request

PATH = "/packing/decisions"


def post(body, allowed=(200, 201), *, authenticated=True, marked=True):
    if not __debug__ or os.environ.get("PACKING_CI_FIXTURES") != "1":
        raise RuntimeError("Decision writes require an isolated CI installation with assertions enabled")
    headers = {"Content-Type": "application/json"}
    if marked:
        headers["X-Packing-Action"] = "decision"
    if authenticated:
        pair = os.environ.get("PACKING_USER", "SuperUser") + ":" + os.environ["PACKING_PASSWORD"]
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
    req = urllib.request.Request(BASE + PATH, data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=45) as res:
            assert res.status in allowed, (body["action"], res.status, allowed)
            return json.load(res)
    except urllib.error.HTTPError as err:
        with err:
            assert err.code in allowed, (body["action"], err.code, allowed)
            return err.code


def submit(plan, protect=""):
    assert re.fullmatch("[0-9a-fA-F]{64}", plan["planToken"])
    return dict(action="submit", requestId=str(uuid.uuid4()), day=plan["day"], scenario=plan["scenario"],
                protect=protect, reason="Check the packing sequence", planToken=plan["planToken"])


def change(detail, action, note="Shift review", **extra):
    return dict(action=action, id=detail["id"], version=detail["version"], note=note, **extra)


def read(detail):
    return request(PATH + "/" + detail["id"])


def advance(detail, action, status, note="Shift review", **extra):
    assert action in detail["actions"], (action, detail["status"])
    result = post(change(detail, action, note, **extra))
    assert result["id"] == detail["id"] and result["version"] == detail["version"] + 1
    assert result["status"] == status and result["events"][:-1] == detail["events"]
    event = result["events"][-1]
    assert event["actor"] and event["at"] and event["action"] == action and event["note"] == note
    return result


def race(*bodies):
    start = Barrier(len(bodies))

    def send(body):
        start.wait(timeout=10)
        return post(body, (200, 201, 409))

    with ThreadPoolExecutor(max_workers=len(bodies)) as pool:
        return list(pool.map(send, bodies))


def main():
    stock = request("/packing/plan")
    assert stock["ready"] == 117 and stock["scenario"] == "stock"
    before = request(PATH)["items"]
    body = submit(stock)
    post(body, (401, 403), authenticated=False)
    post(body, (400, 403), marked=False)
    for bad in (dict(actor="Different user"), dict(reason=" "), dict(reason="x" * 241), dict(ready=300)):
        post(dict(body, **bad), (400,))
    token = body["planToken"]
    other = ("0" if token[0] != "0" else "1") + token[1:]
    post(dict(body, planToken=other), (409,))
    assert request(PATH)["items"] == before

    # A retry can arrive while the original request is still in progress.
    first, duplicate = race(body, body)
    assert first == duplicate and first["status"] == "pending" and not first["tasks"]
    assert len(first["events"]) == 1 and first["events"][0]["action"] == "submit"
    assert request(PATH)["items"][0]["id"] == first["id"]
    post(dict(body, reason="Different decision"), (409,))
    post(change(first, "approve", " "), (400,))
    post(change(first, "start"), (409,))
    assert read(first) == first
    attempts = race(change(first, "approve"), change(first, "reject"))
    assert attempts.count(409) == 1
    final = read(first)
    assert final in attempts and final["status"] in ("approved", "rejected") and len(final["events"]) == 2
    assert post(body) == final
    if final["status"] == "approved":
        advance(final, "cancel", "cancelled")
    rejected = advance(post(submit(stock)), "reject", "rejected")
    post(change(rejected, "approve"), (409,))
    assert read(rejected) == rejected

    # An approved hypothetical receipt can never issue picking work.
    choice = "3760cbee-dbec-426d-b4cf-cfc5b3079987"
    preview = request("/packing/plan?shipDate=2026-12-23&scenario=full&protect=" + choice)
    conditional = advance(post(submit(preview, choice)), "approve", "conditional")
    assert (conditional["ready"], conditional["readyCents"]) == (190, 1433217)
    assert conditional["protection"] == preview["protection"]
    assert "start" not in conditional["actions"] and not conditional["tasks"]
    post(change(conditional, "start"), (409,))
    assert read(conditional) == conditional
    advance(conditional, "cancel", "cancelled")

    # Contending starts must never issue two pick lists for the same physical stock.
    approved = [advance(post(submit(stock)), "approve", "approved") for _ in range(2)]
    started = race(*(change(item, "start") for item in approved))
    assert started.count(409) == 1
    index = started.index(409)
    active = started[1 - index]
    assert read(approved[index]) == approved[index]
    advance(approved[index], "cancel", "cancelled")
    post(change(approved[1 - index], "start"), (409,))
    assert active["status"] == "active" and read(active) == active
    expected = {o["order"]: o["picks"] for o in stock["orders"] if not o["missing"]}
    assert len(active["tasks"]) == len(expected) == 117
    assert {t["order"]: t["picks"] for t in active["tasks"]} == expected
    assert all(t["status"] == "open" and not any(p["simulated"] for p in t["picks"]) for t in active["tasks"])

    blocked, *rest = expected
    state = advance(active, "report", "active", "Damaged carton", order=blocked, outcome="exception")
    post(change(state, "report", order=blocked, outcome="done"), (409,))
    assert state["exceptions"] == 1 and state["completed"] == 0 and read(state) == state
    state = advance(state, "handoff", "active", "Check the damaged carton")
    assert not state["handoff"]["acknowledged"]
    post(change(state, "handoff"), (409,))
    state = advance(state, "acknowledge", "active")
    assert state["handoff"]["acknowledged"] and read(state) == state
    for i, order in enumerate(rest, 1):
        state = advance(state, "report", "closed" if i == len(rest) else "active",
                        "Picked from sample stock", order=order, outcome="done")
        assert state["completed"] == i and state["exceptions"] == 1
    assert read(state) == state
    assert {t["order"]: t["status"] for t in state["tasks"]} == {
        order: "exception" if order == blocked else "done" for order in expected
    }
    post(change(state, "start"), (409,))
    assert read(state) == state and request("/packing/plan") == stock
    print("Decision API checked concurrent writes, stale input, conditional receipts, 117 tasks, "
          "116 completions, one exception, handoff and unchanged stock.")


if __name__ == "__main__":
    main()
