"""Offline boundary cases that are easy to miss in aggregate warehouse totals."""
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from planning import dispatch_plan, first_expiry, stock_status
from prepare import purchase_facts, read_rows, receiving_cases, sales_facts


DAY = date(2026, 12, 14)


def lot(label, qty, expires="2027-02-01", item="A"):
    return dict(lot=label, product=item, available=qty, unit="Each", expires=expires)


def order(key, needs, due="2026-12-14"):
    return dict(order=key, needs=needs, due=due, baskets={"SKU": 1}, valueCents=199)


def plan(orders, stock, cases=None, case="stock"):
    source = dict(queue=orders, products={"A":"Candy", "B":"Box"}, recipes={}, cases=cases or {}, inbound=[])
    return dispatch_plan(source, stock, DAY, case)


class Allocation(TestCase):
    def test_whole_order_skip_and_lot_splitting(self):
        stock = [lot("first", 1), lot("second", 2), lot("box", 1, item="B")]
        orders = [order("blocked", {"A": 3, "B": 2}), order("ready", {"A": 2, "B": 1}),
                  order("last", {"A": 1}), order("spent", {"A": 1}), order("future", {"A": 5}, "2026-12-15")]
        initial = deepcopy((orders, stock))
        outcome = plan(orders, stock)
        self.assertEqual((orders, stock), initial)
        self.assertEqual((outcome["total"], outcome["ready"], outcome["baskets"]), (4, 2, 4))
        blocked, ready, last, spent = outcome["orders"]
        self.assertEqual((blocked["missing"], blocked["picks"]), ({"B": 1}, []))
        self.assertEqual([(r["lot"],r["units"]) for r in ready["picks"]], [("first",1),("second",1),("box",1)])
        self.assertEqual([(r["lot"],r["units"]) for r in last["picks"]], [("second",1)])
        self.assertEqual((spent["missing"], spent["picks"]), ({"A": 1}, []))

    def test_expiry_day_21_and_labels(self):
        self.assertEqual(first_expiry(DAY), "2027-01-05")
        for expiry, outcome in [(None, "Check label"), ("2026-12-13", "Expired"),
                                ("2026-12-14", "Short dated"), ("2027-01-04", "Short dated"),
                                ("2027-01-05", "Eligible")]:
            with self.subTest(expiry=expiry):
                self.assertEqual(stock_status(lot("a", 1, expiry), DAY), outcome)
        result = plan([order("one", {"A": 1})], [lot(None, 4), lot("day21", 18, "2027-01-04")])
        self.assertEqual((result["ready"], result["inventory"]), (0, {"Check label":4, "Short dated":18}))

    def test_mixed_release_and_replay_isolation(self):
        stock = [lot("real", 1)]
        orders = [order("one", {"A": 2})]
        cases = {"trial": dict(item="A", lots=[
            dict(lot="released", units=1, inspection="released", expires="2027-01-05"),
            dict(lot="pending", units=8, inspection="hold", expires="2027-01-06"),
            dict(lot="short", units=2, inspection="released", expires="2027-01-04")])}
        base = plan(orders, stock, cases)
        preview = plan(orders, stock, cases, "trial")
        self.assertEqual([(r["lot"],r["simulated"]) for r in preview["orders"][0]["picks"]],
                         [("released",True),("real",False)])
        self.assertEqual(preview["cases"]["trial"], dict(cases["trial"], released=1, held=8, short=2))
        self.assertEqual(base, plan(orders, stock, cases))
        self.assertEqual(base["ready"], 0)
        self.assertEqual(plan(orders, stock, cases, "bad"), {"error":"unknown_scenario"})

    def test_preview_reallocates_another_part_and_reports_both_directions(self):
        early = dict(order("early", {"A": 2, "B": 1}), valueCents=141)
        late = dict(order("late", {"B": 1}), valueCents=251)
        inbound = dict(item="A", line="ship-30", shipment="ship", units=3, committed=str(DAY), overdue=False)
        source = dict(queue=[early, late], products={"A": "Candy", "B": "Box"}, recipes={}, cases={},
                      inbound=[inbound, dict(inbound, line="future", committed="2026-12-15")])
        stock = [lot("box", 1, item="B")]
        before = dispatch_plan(source, stock, DAY)
        self.assertEqual((before["ready"], before["waitingCents"], before["totalCents"]), (1, 141, 392))
        self.assertEqual(before["materials"][0]["alternatives"], [inbound])
        key = "line:ship-30:2"
        after = dispatch_plan(source, stock, DAY, key)
        self.assertEqual((after["ready"], after["waitingCents"], after["cases"][key]["held"]), (1, 251, 1))
        self.assertEqual(after["changes"], dict(newlyReady=1, backToWaiting=1, netReadyCents=-110))
        self.assertEqual([o["previousMissing"] for o in after["orders"]], [{"A": 2}, {}])
        self.assertEqual(dispatch_plan(source, stock, DAY), before)
        for bad in ("future:2", "other:1", "ship-30:4", "ship-30:0", "ship-30:-1", "ship-30:2.0",
                    "ship-30:02", "ship-30:2:1", "ship-30:" + "9" * 5000):
            self.assertEqual(dispatch_plan(source, stock, DAY, "line:" + bad), {"error": "unknown_scenario"})

    def test_priority_preview_can_displace_a_different_original_order(self):
        # Adding one unit of A lets the first order take B. Protecting B for the
        # third order instead lets the second take C, which used to cover the fourth.
        queue = [order("one", {"A":1,"B":1}), order("two", {"A":1,"C":1}),
                 order("three", {"B":1}), order("four", {"C":1})]
        for n,r in enumerate(queue):
            r["valueCents"] = 100 * (n+1)
        source = dict(queue=queue, products={"A":"Candy","B":"Box","C":"Card"}, recipes={}, cases={},
                      inbound=[dict(item="A", line="dock", shipment="ship", units=1, committed=str(DAY), overdue=True)])
        stock = [lot("box",1,item="B"),lot("card",1,item="C")]
        key = "line:dock:1"
        original = deepcopy((source,stock))
        regular = dispatch_plan(source,stock,DAY,key)
        self.assertNotIn("protection",regular)
        self.assertEqual([r["order"] for r in regular["orders"] if not r["missing"]],["one","four"])
        chosen = dispatch_plan(source,stock,DAY,key,"three")
        self.assertEqual(chosen["protection"],dict(protectedOrders=["three"],displaced=["three"],
            defaultReady=2,defaultReadyCents=500,movedIn=["two","three"],movedOut=["one","four"]))
        self.assertEqual(chosen["changes"],dict(newlyReady=1,backToWaiting=1,netReadyCents=-200))
        self.assertEqual(chosen["readyCents"],500)
        self.assertEqual([r["order"] for r in chosen["orders"]],["three","one","two","four"])
        self.assertEqual([r["previousMissing"] for r in chosen["orders"] if "previousMissing" in r],[{"A":1},{}])
        self.assertEqual([p["lot"] for r in chosen["orders"] for p in r["picks"]],["box","WHAT-IF-dock","card"])
        self.assertEqual(dispatch_plan(source,stock,DAY,key,"displaced"),chosen)
        all_ready = dispatch_plan(source,stock,DAY,key,"ready")
        self.assertEqual(all_ready["changes"],dict(newlyReady=0,backToWaiting=0,netReadyCents=0))
        self.assertEqual(all_ready["protection"]["protectedOrders"],["three","four"])
        for choice in ["one","four","three,","three,three","th","THREE","unknown"]:
            self.assertEqual(dispatch_plan(source,stock,DAY,key,choice), {"error":"invalid_protection"})
        self.assertEqual(dispatch_plan(source,stock,DAY,"stock","ready"), {"error":"invalid_protection"})
        self.assertEqual(dispatch_plan(source,stock,DAY,key),regular)
        self.assertEqual((source,stock),original)

    def test_selected_group_preserves_order_and_pick_boundaries(self):
        queue = [order("first", {"A":1,"B":17})]+[order(str(n), {"B":1}) for n in range(17)]
        source = dict(queue=queue,products={"A":"Candy","B":"Box"},recipes={},inbound=[],
                      cases={"trial":dict(item="A",lots=[
                          dict(lot="new", units=1, inspection="released", expires="2027-01-05")])})
        stock = [lot("old",100,"2027-01-04","B"),lot("eligible",17,"2027-01-05","B")]
        selection = ",".join(str(n) for n in reversed(range(16)))
        preview = dispatch_plan(source,stock,DAY,"trial",selection)
        self.assertEqual(preview["protection"]["protectedOrders"],[str(n) for n in range(16)])
        self.assertEqual([p["lot"] for r in preview["orders"] for p in r["picks"]],["eligible"]*17)
        self.assertEqual(dispatch_plan(source,stock,DAY,"trial",selection+",16"),{"error":"invalid_protection"})
        self.assertEqual(dispatch_plan(source,stock,DAY,"trial","displaced")["ready"],17)
        self.assertEqual(dispatch_plan(source,stock,date(2026,12,15),"trial","0"),{"error":"invalid_protection"})

    def test_fraction_or_incompatible_unit_cannot_round_up(self):
        for row in [lot("x", 2.5), dict(lot("x", 1), unit="Case")]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "whole Each"):
                plan([order("one", {"A": 1})], [row])


class ImportFacts(TestCase):
    def test_split_receipts_count_order_only_once_and_respect_line_deficits(self):
        header = dict(ID="PO", SupplierId="S", RequestedDeliveryDate="2026-12-09")
        line = dict(OrderId="PO", UoM="Each", Quantity="5")
        rows = {
            "purchaseOrders": [header],
            "suppliers": [dict(ID="S", Name="Supplier")],
            "purchaseOrderLines": [dict(line, ID=x, ProductId=x) for x in "AB"],
            "supplyShipments": [dict(ID=x, SupplierId="S", CommittedDeliveryDate="2026-12-09", DeliveryDate=d)
                                for x,d in [("early","2026-12-08"),("late","2026-12-10")]],
            "supplyShipmentLines": [
                dict(line, ID="1", ShipmentId="early", OrderLineId="A", ProductId="A", Quantity="9"),
                dict(line, ID="2", ShipmentId="early", OrderLineId="B", ProductId="B", Quantity="1"),
                dict(line, ID="3", ShipmentId="late", OrderLineId="B", ProductId="B", Quantity="3")
            ]
        }
        with patch("prepare.read_rows", side_effect=lambda _, name: rows[name]):
            facts, commitments, _ = purchase_facts(None)
            self.assertEqual(len(facts), 1)
            self.assertEqual([facts[0][k] for k in ("onTime","receipts","missing")], [0,2,1])
            self.assertEqual(commitments["S"], {"due":2,"onTime":1})
            rows["supplyShipmentLines"][2]["Quantity"] = "4"
            late = purchase_facts(None)[0][0]
            self.assertEqual((late["missing"],late["onTime"]), (0,0))
            rows["supplyShipments"][1]["DeliveryDate"] = "2026-12-09"
            self.assertEqual(purchase_facts(None)[0][0]["onTime"], 1)

    def test_subtract_shipped_and_zero_quantity_before_recipe(self):
        order_row = dict(ID="O", CustomerId="C", ShipTo="store", PlacedDate="2026-12-02",
                         CommittedShipDate="2026-12-12", RequestedDeliveryDate="2026-12-15")
        line = dict(OrderId="O",ProductId="P",UoM="Each")
        rows = {
            "salesOrders": [order_row],
            "salesOrderLines": [dict(line, ID="L", lineNumber="1", Quantity="5", Status="Active",
                                     Value="19.95", Currency="USD")],
            "salesShipments": [dict(ID="S", CustomerId="C", DestinationId="store",
                                    OriginId="W", Status="Shipped", ShipDate="2026-12-11")],
            "salesShipmentLines": [dict(line, ID=str(i), OrderLineId="L", ShipmentId="S",
                                        OrderLineNumber="1", Quantity=q) for i,q in enumerate(("2","0"))],
            "BOM": [{"bomid":"b", "ProductId":"P", "ItemId":"A", "Quantity":"3", "Unit of Measure":"Each",
                     "Parent Item Id":"", "SubstituteFor":"", "Is Alternate":"NO"}]
        }
        with patch("prepare.read_rows", side_effect=lambda _, name: rows[name]):
            def build():
                return sales_facts(None, {"P":"Basket", "A":"Candy"}, "W")[0]
            self.assertEqual(build()[0]["needs"], {"A":9})
            self.assertEqual(build()[0]["valueCents"], 1197)
            for value, currency in (("19.94", "USD"), ("19.95", "CAD"), ("NaN", "USD")):
                with patch.dict(rows["salesOrderLines"][0], Value=value, Currency=currency):
                    with self.assertRaisesRegex(ValueError, "unit price"):
                        build()
            rows["salesShipments"][0]["ShipDate"] = "2026-12-12"
            self.assertEqual(build()[0]["needs"], {"A":15})
            rows["salesShipments"][0]["ShipDate"] = "2026-12-11"
            rows["salesShipmentLines"][1]["Quantity"] = "4"
            with self.assertRaisesRegex(ValueError, "Over-shipped"):
                build()
            rows["salesShipmentLines"][1]["ProductId"] = "A"
            with self.assertRaisesRegex(ValueError, "linkage"):
                build()

    def test_inspection_file_matches_one_inbound_shipment(self):
        rows = read_rows(Path(__file__).parent, "receiving-scenarios")
        inbound = [dict(shipment=rows[0]["shipment"], item="PART001", units=440, line="line-30")]
        self.assertEqual(len(receiving_cases(rows, inbound)), 5)
        with self.assertRaisesRegex(ValueError, "inbound stock"):
            receiving_cases(rows, inbound * 2)
        for broken in (rows[1:], rows + rows[:1], [dict(rows[0], quantity="441"), *rows[1:]],
                       [dict(rows[0], inspection="unknown"), *rows[1:]]):
            with self.assertRaises(ValueError):
                receiving_cases(broken, inbound)
