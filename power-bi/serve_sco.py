"""Read only the Packing Desk contest sample. Python 3.10+, standard library."""
import base64
from datetime import datetime
from getpass import getpass
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sys
from urllib.parse import urlencode

HOST = "127.0.0.1"
SCO_PORT = 52773
REPORT_PORT = 52873
MONDAY = "2026-12-14"
REVIEW_DAY = "2026-12-23"
COOKIE_LINE = "line:b78908ef-5515-4f50-949d-a0eedda86a21-10:460"
CHOICES = (
    ("01   14 Dec   Stock only", MONDAY, "stock"),
    ("02   14 Dec   Hold all", MONDAY, "pending"),
    ("03   14 Dec   Release 49", MONDAY, "partial"),
    ("04   14 Dec   Release 50", MONDAY, "bridge"),
    ("05   14 Dec   50, one short dated", MONDAY, "short"),
    ("06   14 Dec   Release 440", MONDAY, "full"),
    ("07   23 Dec   Stock only", REVIEW_DAY, "stock"),
    ("08   23 Dec   Release 440", REVIEW_DAY, "full"),
    ("09   29 Dec   Stock only", "2026-12-29", "stock"),
    ("10   29 Dec   Release 460 cookies", "2026-12-29", COOKIE_LINE),
)
EIGHT = ("3760cbee", "d2896dd4", "753c3570", "86531c91", "43e61343", "c3c19dbb", "bb7cbb4d", "efede0e7")
PRIORITIES = (
    ("01   Default", ()),
    ("02   Keep 33735183", ("33735183",)),
    ("03   Keep 3760cbee", ("3760cbee",)),
    ("04   Keep both", ("33735183", "3760cbee")),
    ("05   Keep displaced", "displaced"),
    ("06   Keep original", "ready"),
    ("07   Keep seven", EIGHT[:7]),
    ("08   Keep eight", EIGHT),
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_api(auth, route, **params):
    # Direct loopback only. No environment proxies, redirects or incoming request forwarding.
    path = "/packing/" + route + "?" + urlencode(params)
    connection = HTTPConnection(HOST, SCO_PORT, timeout=20)
    try:
        connection.request("GET", path, headers={"Authorization": auth, "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"SCO returned HTTP {response.status} for {route}")
        result = json.loads(response.read())
        require(isinstance(result, dict) and "error" not in result, "Unexpected SCO response")
        return result
    finally:
        connection.close()


def missing_text(missing, names):
    return ", ".join(f"{qty} x {names[item]}" for item, qty in sorted(missing.items()))


def priority_tables(auth, stock, default):
    """Compare the same receipt with different priorities, retaining the stock baseline too."""
    normal = {r["order"]: r for r in default["orders"]}
    original = {oid for oid, row in stock.items() if not row["missing"]}
    usual = {oid for oid, row in normal.items() if not row["missing"]}
    displaced = original - usual
    keys = {oid[:8]: oid for oid in displaced}
    require(len(keys) == len(displaced) == 16 and len(original) == 150, "Unexpected protection sample")
    original_value = sum(stock[oid]["valueCents"] for oid in original)
    priorities, effects = [], []
    for label, selection in PRIORITIES:
        if selection == "displaced":
            chosen, query, description = displaced, selection, "All 16 displaced orders"
        elif selection == "ready":
            chosen, query, description = original, selection, "All 150 stock-ready orders"
        else:
            ids = [keys[prefix] for prefix in selection]
            chosen, query = set(ids), ",".join(ids)
            description = ", ".join(selection) or "No protected orders"
        plan = read_api(auth, "plan", shipDate=REVIEW_DAY, scenario="full", protect=query) if query else default
        require((plan["day"], plan["scenario"], plan["inventory"], plan["cases"]["full"]) ==
                (REVIEW_DAY, "full", default["inventory"], default["cases"]["full"]), "Receipt or inventory changed")
        orders = {r["order"]: r for r in plan["orders"]}
        require(len(plan["orders"]) == len(normal) and orders.keys() == normal.keys() and
                all((r["customer"], r["due"], r["valueCents"]) ==
                    (normal[k]["customer"], normal[k]["due"], normal[k]["valueCents"]) for k, r in orders.items()),
                "Order population or balances changed between priority previews")
        ready = {oid for oid, r in orders.items() if not r["missing"]}
        value = sum(orders[oid]["valueCents"] for oid in ready)
        changes = plan["changes"]
        require(chosen <= ready and (plan["ready"], plan["readyCents"]) == (len(ready), value) and
                (changes["newlyReady"], changes["backToWaiting"], changes["netReadyCents"]) ==
                (len(ready - original), len(original - ready), value - original_value), "Priority stock comparison")
        # The browser displays changes in the original queue order, even after a priority override.
        moved_out = [oid for oid in normal if oid in usual and oid not in ready]
        moved_in = [oid for oid in normal if oid not in usual and oid in ready]
        if query:
            info = plan["protection"]
            require(info["protectedOrders"] == [oid for oid in normal if oid in chosen] and
                    info["displaced"] == [oid for oid in normal if oid in displaced] and
                    (info["defaultReady"], info["defaultReadyCents"]) == (default["ready"], default["readyCents"]) and
                    info["movedOut"] == moved_out and info["movedIn"] == moved_in, "Priority comparison mismatch")
        priorities.append(dict(Choice=label, Protected=len(chosen), Ready=len(ready), ReadyCents=value,
                               DeltaCents=value - default["readyCents"], VsStockCents=value - original_value,
                               MovedIn=len(moved_in), MovedOut=len(moved_out), BackToWaiting=len(original - ready),
                               Selection=description))
        for rank, oid in enumerate(moved_out + moved_in, 1):
            row = orders[oid]
            waiting = bool(row["missing"])
            reason = missing_text(row["missing"] if waiting else normal[oid]["missing"], default["products"])
            effects.append(dict(Choice=label, Direction="Now waiting" if waiting else "Now ready", OrderKey=oid[:8],
                                Customer=row["customer"], DueOn=row["due"], Reason=reason if waiting else "Covered: " + reason,
                                ValueCents=row["valueCents"], QueueRank=rank))
    return priorities, effects


def snapshot(user, password):
    auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    brief = read_api(auth, "brief", shipDate=MONDAY)
    require(brief["day"] == "2026-12-11" and brief["shipDate"] == MONDAY, "Expected the contest snapshot")
    suppliers, inbound, scenarios, movements = [], [], [], []
    names = {}
    for row in brief["suppliers"]:
        code = row["code"]
        require(code not in names, "Duplicate supplier")
        names[code] = row["name"].title() if row["name"].isupper() else row["name"]
        order, promise = row["due"], row["commitments"]
        require(0 <= row["onTime"] <= order and 0 <= promise["onTime"] <= promise["due"],
                "Invalid supplier totals")
        suppliers.append(dict(SupplierID=code, Supplier=names[code], Due=order, OnTime=row["onTime"],
                              Split=row["split"], Incomplete=row["openOrders"],
                              Promised=promise["due"], Kept=promise["onTime"]))
    require(len(names) == 6, "Load the six-supplier contest sample")
    baselines = {}
    default = None
    for choice, day, tag in CHOICES:
        plan = read_api(auth, "plan", shipDate=day, scenario=tag)
        require((plan["day"], plan["scenario"]) == (day, tag), "Unexpected scenario")
        if tag == "stock":
            baselines[day] = {o["order"]: o for o in plan["orders"]}
        before = baselines[day]
        require(len(before) == len(plan["orders"]) == plan["total"], "Order population changed")
        case = {} if tag == "stock" else plan["cases"][tag]
        material = next(m for m in plan["materials"] if m["item"] == ("PART003" if day.endswith("-29") else "PART001"))
        if day == MONDAY and tag == "stock":
            for x in material["inbound"] + material["alternatives"]:
                sid = x["supplier"]
                require(names[sid].casefold() == x["name"].casefold() and x["item"] == material["item"],
                        "Unexpected inbound line")
                overdue = x["overdue"]
                inbound.append(dict(SupplierID=sid, Vendor=names[sid], Priority="1  Call" if overdue else "2  Check",
                                    PromisedOn=x["committed"], PO=x["po"][:8], Shipment=x["shipment"][:8],
                                    Line=x["line"].rsplit("-", 1)[1], Units=x["units"],
                                    LoadUnits=x["shipmentUnits"], Overdue=int(overdue)))
        gained = lost = ready = net = value = blocked = 0
        seen = set()
        for rank, order in enumerate(plan["orders"], 1):
            oid = order["order"]
            short = oid[:8]
            require(short not in seen and oid in before, "Order key missing or ambiguous")
            seen.add(short)
            old_gap, gap = before[oid]["missing"], order["missing"]
            cents = order["valueCents"]
            value += cents
            if gap:
                blocked += cents
            else:
                ready += 1
            if gap and not old_gap:
                action = "1  Back to waiting"
                lost += 1
                net -= cents
            elif old_gap and not gap:
                action = "3  Newly ready"
                gained += 1
                net += cents
            else:
                action = "2  Still waiting" if gap else "4  Ready"
            detail = missing_text(gap, plan["products"]) if gap else (
                "Covered: " + missing_text(old_gap, plan["products"]) if old_gap else "All parts assigned")
            movements.append(dict(Choice=choice, Action=action, OrderKey=short, Customer=order["customer"],
                                  DueOn=order["due"], Details=detail, ValueCents=cents, QueueRank=rank))
        changes = plan["changes"] or dict(newlyReady=0, backToWaiting=0, netReadyCents=0)
        require((gained, lost, net) == (changes["newlyReady"], changes["backToWaiting"], changes["netReadyCents"]),
                "Order movements do not match SCO")
        require((ready, len(seen) - ready, value, value - blocked, blocked) ==
                (plan["ready"], plan["waiting"], plan["totalCents"], plan["readyCents"], plan["waitingCents"]),
                "Order counts or USD balances do not match SCO")
        require(material["added"] == case.get("released", 0), "QA release mismatch")
        scenarios.append(dict(Choice=choice, ShipDay=day, Part=material["name"], FirstExpiry=plan["firstExpiry"],
                              Demand=material["demand"], Available=material["available"], Gap=material["gap"],
                              Released=material["added"], Held=case.get("held", 0), ShortDated=case.get("short", 0),
                              Ready=ready, Waiting=len(seen) - ready, Gained=gained, Lost=lost, NetCents=net,
                              WaitingCents=blocked, ReadyCents=value - blocked))
        if day == REVIEW_DAY and tag == "full":
            default = plan
    require(len({(x["Shipment"], x["Line"]) for x in inbound}) == len(inbound), "Duplicate shipment line")
    require(default is not None, "Missing default receipt")
    priorities, effects = priority_tables(auth, baselines[REVIEW_DAY], default)
    return dict(Suppliers=suppliers, Inbound=inbound, Scenarios=scenarios, Movements=movements,
                Priorities=priorities, Effects=effects)


def handler(get_data):
    class ReadOnly(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.respond(False)

        def do_GET(self):
            self.respond(True)

        def respond(self, with_data):
            if self.headers.get("Host") != f"{HOST}:{REPORT_PORT}" or self.headers.get("Origin"):
                self.send_error(403, "Only a local Power Query request is supported")
                return
            if self.path != "/":
                self.send_error(404, "Unknown report path")
                return
            try:
                data = json.dumps(get_data(), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
            except (ValueError, KeyError, TypeError, StopIteration, OSError) as exc:
                print("Could not read the contest sample:", type(exc).__name__, flush=True)
                self.send_error(502, "Check the local SCO demo and sample")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if with_data:
                self.wfile.write(data)
                print(datetime.now().isoformat(timespec="seconds"), "Refreshed from SCO", len(data), "bytes", flush=True)

    return ReadOnly


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Run this in an interactive terminal to enter the password privately.")
    user = input("SCO demo user [SuperUser]: ").strip() or "SuperUser"
    password = getpass("Local SCO demo password: ")

    def read():
        return snapshot(user, password)

    totals = read()
    print("SCO rows:", {table: len(rows) for table, rows in totals.items()})
    with HTTPServer((HOST, REPORT_PORT), handler(read)) as server:
        print(f"Refresh in Power BI via http://{HOST}:{REPORT_PORT}/. Press Ctrl+C here to stop.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Local report adapter stopped.")


if __name__ == "__main__":
    main()
