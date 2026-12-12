"""Offline regression tests for inventory identity and weather receipt validation."""
import io
import json
import runpy
import sqlite3
import sys
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from types import SimpleNamespace
from unittest.mock import patch

import weather


class InventoryContract(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("ATTACH ':memory:' AS SC_Data")
        db.execute("CREATE TABLE SC_Data.ProductInventory(uid,lotNumber,productId,quantity,quantityReserved,"
                   "quantityUom,expirationDate,siteLocationId)")
        def execute(query, *params):
            if query.startswith("SELECT TOP 1 "):
                query = query.replace("SELECT TOP 1 ", "SELECT ", 1) + " LIMIT 1"
            return db.execute(query, params)
        iris = SimpleNamespace(sql=SimpleNamespace(exec=execute), gref=lambda key: {"day": "2026-12-11"})
        with patch.dict(sys.modules, iris=iris):
            self.desk = runpy.run_path(str(Path(__file__).with_name("desk.py")))
        def add(uid, number, days, reserved=0, site="LOC-WARE-001"):
            db.execute("INSERT INTO SC_Data.ProductInventory VALUES(?,?,?,15,?,'Each',?,?)",
                       (uid, number, "PART006", reserved, days + " 00:00:00", site))
        self.add = add
        add("row-short", "BOX-A", "2027-01-01", 5)
        add("row-good", "BOX-B", "2027-01-02", 3)
        add("row-missing", None, "2027-01-03")
        add("row-used", "BOX-C", "2027-01-01", 15)
        add("row-elsewhere", "BOX-D", "2026-12-20", site="another warehouse")

    def test_pick_uses_label_and_hold_is_complementary(self):
        pick = self.desk["eligible_lot"]("PART006", "2026-12-11")
        self.assertEqual((pick["inventoryId"], pick["lot"], pick["available"], pick["remainingDays"]),
                         ("row-good", "BOX-B", 12, 22))
        self.assertEqual(self.desk["held_lots"]("PART006"), [
            dict(inventoryId="row-short", lot="BOX-A", product="PART006", available=10, unit="Each", expires="2027-01-01")
        ])

    def test_unlabelled_lots_do_not_hide_a_later_pick(self):
        self.add("row-blank", "   ", "2027-01-04")
        self.add("row-later", "BOX-E", "2027-01-05", 2)
        pick = self.desk["eligible_lot"]("PART006", "2026-12-12")
        self.assertEqual((pick["lot"], pick["inventoryId"], pick["available"]), ("BOX-E", "row-later", 13))

    def test_missing_lot_number_is_explicit(self):
        pick = self.desk["eligible_lot"]("PART006", "2026-12-12")
        self.assertEqual(pick["inventoryId"], "row-missing")
        self.assertIsNone(pick["lot"])


class WeatherContract(unittest.TestCase):
    site = {"id": "LOC-WARE-001", "lat": 40.26407, "lon": -76.79541}
    time = "2026-12-10T12:00"
    uid = "PACK-RH-LIVE-202612101200"

    def collect(self, rh, receipt, issue=None):
        raw = {"current": {"time": self.time, "relative_humidity_2m": rh}}
        def request(path, body=None):
            if path == "/packing/warehouse":
                return self.site
            if path == "/packing/weather":
                self.assertEqual(body, dict(raw, source="Open-Meteo"))
                return receipt
            self.assertEqual(path, "/api/SC/scdata/v1/issues/" + self.uid)
            return issue
        with patch.object(weather.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(raw).encode())), \
                patch.object(weather, "request", side_effect=request) as calls:
            result = weather.ingest(False)
        return result, calls.call_count

    @patch.object(weather.time, "sleep")
    def test_automatic_poll_failure_categories(self, sleep):
        for error, expected in [(TimeoutError(), "network"), (URLError("unreachable"), "network"),
                                (HTTPError("example", 429, "rate limit", {}, io.BytesIO()), "provider"),
                                (ValueError("bad payload"), "invalid")]:
            with self.subTest(error=error), patch.object(weather, "fetch_current", side_effect=error) as fetch:
                self.assertEqual(weather.automatic_input(self.site), expected)
                self.assertEqual(fetch.call_count, 2 if expected == "network" else 1)
        sleep.reset_mock()
        with patch.object(weather, "fetch_current", side_effect=[URLError("temporary"), {"ok": True}]) as fetch:
            self.assertEqual(json.loads(weather.automatic_input(self.site)), {"ok": True})
            sleep.assert_called_once_with(2)
            self.assertEqual(fetch.call_count, 2)
        for invalid in ({"bad": float("nan")}, {"bad": "A" * 8193}):
            with patch.object(weather, "fetch_current", return_value=invalid):
                self.assertEqual(weather.automatic_input(self.site), "invalid")
        with patch.object(weather, "fetch_current", return_value={"test": 200}):
            self.assertEqual(json.loads(weather.automatic_input(self.site)), {"test": 200})

    def test_automatic_attempts_are_independent_of_newer_manual_weather(self):
        state = {"pollStats": "{}"}
        iris = SimpleNamespace(gref=lambda _: state)
        with patch.dict(sys.modules, iris=iris):
            desk = runpy.run_path(str(Path(__file__).with_name("desk.py")))
        read, record = desk["collector_state"], desk["record_poll"]
        self.assertEqual((read()["attempts"], read()["stale"]), (0, True))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        def success(minutes):
            stamp = (now - timedelta(minutes=minutes)).isoformat(timespec="minutes")
            record("success", json.dumps(dict(time=stamp, rh=70, source="Open-Meteo", issue=None)))
        success(30)
        self.assertTrue(read()["stale"])
        success(1)
        self.assertFalse(read()["stale"])
        last_good = read()["receipt"]
        for key in ["network", "network", "provider", "invalid", "store"]:
            record(key, "")
        c = read()
        self.assertEqual((c["attempts"], c["successes"], c["failed"]), (7, 2, 5))
        self.assertEqual(c["errors"], {"network":2, "provider":1, "invalid":1, "store":1})
        self.assertEqual((c["outcome"], c["reason"], c["receipt"]), ("store", "store", last_good))
        success(0)
        self.assertEqual((read()["attempts"], read()["outcome"], read()["reason"]), (8, "success", "store"))
        with self.assertRaisesRegex(ValueError, "outcome"):
            record("replay", "")
        self.assertEqual(read()["attempts"], 8)

    def test_threshold_and_closed_issue(self):
        for rh, uid, calls in [(0, None, 2), (74.99, None, 2), (75, self.uid, 3)]:
            with self.subTest(rh=rh):
                expected = dict(time=self.time, rh=rh, source="Open-Meteo", issue=uid)
                self.assertEqual(self.collect(rh, expected, {"impactedObjectId": self.site["id"], "status": "closed"}),
                                 (expected, calls))

    def test_merge_matches_a_real_cadence_and_the_correct_channel(self):
        self.time = "2026-12-10T12:30"
        expected = dict(time=self.time, rh=79, source="Open-Meteo", issue=self.uid)
        issue = {"impactedObjectId": self.site["id"], "status": "open"}
        self.assertEqual(self.collect(79, expected, issue), (expected, 3))
        for key in ("PACK-RH-DEMO-202612101200", "PACK-RH-LIVE-202612101229",
                    "PACK-RH-LIVE-202612101245", "PACK-RH-LIVE-2026121012"):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "episode"):
                self.collect(79, dict(expected, issue=key), issue)

    def test_invalid_acknowledgements_and_native_readback(self):
        valid = dict(time=self.time, rh=83, source="Open-Meteo", issue=self.uid)
        for receipt in (None, {}, dict(valid, rh=12), dict(valid, issue=None),
                        dict(valid, source="Demo replay"), dict(valid, time="2026-12-10T11:00")):
            with self.subTest(receipt=receipt), self.assertRaisesRegex(RuntimeError, "receipt"):
                self.collect(83, receipt)
        for native in (None, {}, {"impactedObjectId": "other", "status": "open"}):
            with self.subTest(issue=native), self.assertRaisesRegex(RuntimeError, "native"):
                self.collect(83, valid, native)


if __name__ == "__main__":
    unittest.main()
