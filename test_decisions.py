"""Check stale reviews and snapshot identities independently of the IRIS transport."""
import copy
import unittest

from decisions import annotate, detail, update


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.stock = [dict(lot="A", available=4)]
        self.body = dict(action="submit", day="2026-12-14", scenario="stock", protect="",
                         reason="Review the first wave", requestId="client-001")
        self.body["planToken"] = self.calculate(self.body)["planToken"]

    def calculate(self, data):
        pick = dict(item="X", lot="A", units=1, expires="2027-02-01", simulated=False)
        orders = [dict(order=k, customer="Y", picks=[pick], missing={}) for k in ("a", "b")]
        return annotate(dict(ready=2, readyCents=303, orders=orders, changes=None), self.stock)

    def send(self, body):
        return update(self.store, body, "Sam", self.calculate)

    def change(self, record, action, **extra):
        return self.send(dict(action=action, id=record["id"], version=record["version"],
                              note="Check physical stock", **extra))

    def test_recheck_stock_even_when_counts_and_value_are_unchanged(self):
        for point in ("approve", "start", "report"):
            with self.subTest(point=point):
                self.store.clear()
                self.stock[0]["available"] = 4
                record = self.send(self.body)
                if point != "approve":
                    record = self.change(record, "approve")
                if point == "report":
                    record = self.change(record, "start")
                    record = self.change(record, "report", order="a", outcome="done")
                self.stock[0]["available"] = 3
                extra = dict(order="b", outcome="done") if point == "report" else {}
                self.assertEqual(self.change(record, point, **extra), {"error": "stale_plan"})
                stale = detail(self.store, record["id"])
                self.assertEqual(stale["status"], "stale")
                self.assertEqual(stale["events"][-1]["action"], "stale")
                self.assertEqual(stale["completed"], int(point == "report"))
                self.assertNotIn("start", stale["actions"])
                self.assertNotIn("report", stale["actions"])
                self.assertFalse(self.store.get("active"))

    def test_replay_has_no_second_event_or_second_decision(self):
        first = self.send(self.body)
        approved = self.change(first, "approve")
        before = copy.deepcopy(self.store)
        self.assertEqual(self.send(self.body), approved)
        self.assertIn("error", self.change(first, "reject"))
        self.assertIn("error", self.send(dict(self.body, actor="Other")))
        self.assertEqual(self.store, before)

    def test_invalid_input_never_creates_work(self):
        for body in (None, [], {}, dict(self.body, reason=None),
                     dict(self.body, planToken="0" * 64), dict(self.body, requestId=""),
                     dict(self.body, reason="One\nTwo"), dict(self.body, protect=["a"])):
            self.assertIn("error", self.send(body))
        self.assertEqual(self.store, {})

    def test_old_version_and_unknown_order_do_not_record_outcomes(self):
        record = self.change(self.change(self.send(self.body), "approve"), "start")
        before = copy.deepcopy(self.store)
        self.assertIn("error", self.change(record, "report", order="c", outcome="done"))
        self.assertIn("error", self.change(record, "report", order="a", outcome="partial"))
        self.assertEqual(self.store, before)
        handed = self.change(record, "handoff")
        self.assertIn("error", self.change(record, "report", order="a", outcome="done"))
        self.assertEqual(handed, detail(self.store, record["id"]))
