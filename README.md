# Holiday Rush Packing Desk

**TL;DR** — On Monday, Sam can pack **117 of 140 orders**. The other 23 have **$1,974.58** outstanding. Call Cocoa Ridge about the overdue candy canes. If 50 packs arrive and pass inspection, all 140 orders fit. Until then, Sam can issue 117 pick tickets from stock and hand off exceptions in **Decisions**.

**[Try the live demo](https://holiday-rush-packing-desk.developer.iris-cloud.app/packing/)** · **[Watch the packing walkthrough (4:30)](https://youtu.be/Jj5cEBJjWJU)** · **[Install locally](https://github.com/wyg2103/holiday-rush-packing-desk#start-from-a-clean-clone)**

1. **Check the last pack.** In **Dispatch**, select **+49**, then **+50**. One order still waits at +49. The 50th pack clears the queue. Under **Set a quantity or inspect lots**, choose **Test short date**. One pack expires on day 21, so one order waits again.
2. **Start with stock.** In **Release impact**, select **01 · 14 Dec · Stock only**. Choose **Review this plan in Decisions**. [Try the two-minute picking exercise](https://github.com/wyg2103/holiday-rush-packing-desk#from-a-plan-to-a-pick-ticket) to flag a damaged carton and acknowledge the handoff. A simulated receipt cannot start picking.

The live demo uses InterSystems Supply Chain Orchestrator (SCO) sample data without sign-in. Reloading clears the browser rehearsal. The local Docker installation saves decision history in IRIS. Neither mode reserves stock or ships orders. The 4:30 walkthrough follows Sam from the first supplier call to the damaged carton. All shorter recordings are optional earlier examples.

![Dispatch plan showing the Monday stock shortfall and the receipt simulator](docs/dispatch.png)

**Who waits if Sam protects an order?** In **Suppliers**, compare Prairie Crunch with Cocoa Ridge. In **Dispatch → Release impact**, choose **08** for 23 December. Open **Review 16 displaced orders** and choose **Keep 33735183**. The ready count drops from 189 to 188. [Compare two other priorities](https://github.com/wyg2103/holiday-rush-packing-desk#one-more-order-or-more-value) to see why 190 ready orders can be worth $44.99 more than 191.

**Four screenshots** · [Supplier calls](docs/supplier-calls.png) · [Release impact](docs/release-impact.png) · [Order protection](docs/order-protection.png) · [Shift handoff](docs/shift-handoff.png)

**Optional Power BI report** · [Download the earlier two-page snapshot (.pbix)](https://github.com/wyg2103/holiday-rush-packing-desk/releases/download/power-bi-snapshot-2026-12-11/Holiday-Rush-Packing-Desk.pbix) · [Supplier preview](docs/bi-supplier.png) · [Release preview](docs/bi-release.png) · [Order protection preview](docs/bi-protection.png)

Open the snapshot in Power BI Desktop on Windows and **skip Refresh**. It includes supplier calls and ten preset plans at default priority for the 11 December 2026 sample. No sign-in or SCO installation is needed. For interactive protection choices without Power BI, use **Dispatch → Release impact** in the live demo.

The [Power BI source project](power-bi/README.md) adds a third page, **Order protection**, for plan **08**. Compare eight fixed choices there or choose individual orders in the browser. The earlier download and the Power BI segment at 2:02 in the main film use the two-page report. Follow the project guide for a fresh import from SCO.

## Start from a clean clone

Use Bash on Linux or in Ubuntu on WSL 2, with Git, curl, sha256sum, Python 3.10+, Docker Engine and the Docker Compose plugin with `--wait` support. Use a dedicated local demo environment. Outbound HTTPS is needed for the InterSystems images, the pinned GitHub inputs and [Open-Meteo](https://open-meteo.com/). No API key or Python package installation is required.

**On Windows**, clone from an Ubuntu terminal with Linux Git in your WSL home directory. This keeps LF line endings for the installer and IPM scripts. A Windows checkout with CRLF can cause Bash to stop at `pipefail`.

1. Clone the default branch (`main`) for the full application. GitHub's **Source code** archives on the [two-page report release](https://github.com/wyg2103/holiday-rush-packing-desk/releases/tag/power-bi-snapshot-2026-12-11) contain an older checkout without **Decisions**. The IPM package installs only the interface summary. Use the [same commands on GitHub](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/README.md#start-from-a-clean-clone) if you need a plain copy. Run the scripts from the project root.

   ```bash
   git clone https://github.com/wyg2103/holiday-rush-packing-desk.git
   cd holiday-rush-packing-desk
   ```

2. Pick a new demo-only password of at least 12 characters. Keep this shell open for the verification commands. Links to `127.0.0.1` throughout this guide require a running local installation. Leave port 52773 free or set `PACKING_PORT` to an unused port before installation and substitute it in those links.

   ```bash
   export PACKING_USER=SuperUser
   read -rsp "Choose a local demo password " PACKING_PASSWORD
   printf '\n'
   export PACKING_PASSWORD
   bash install.sh
   python3 -B weather.py --replay
   ```

3. Wait for `Packing Desk is ready`. Open [Packing Desk](http://127.0.0.1:52773/packing/) and sign in as `SuperUser` with the password you chose. Select **SCO Analytics** to open [Packing Warehouse](http://127.0.0.1:52773/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=Packing%20Warehouse.dashboard) in the native IRIS BI viewer. Sign in again if prompted.

The [installer](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/install.sh) checks 13 CSV files and two gateway files against the [pinned SHA-256 hashes](inputs.sha256), reuses matching copies, starts SCO Community Edition `2026.1-1.7.3` and binds its gateway to loopback. The installer waits for the first SC start and performs one clean restart of the demo SCO. This lets the image finish journal recovery and refreshes Embedded Python on upgrades. In namespace `SC` it imports the data, adds REST routes, builds four cubes, imports four saved pivots and their dashboard, starts the weather integration and registers nine native Business KPIs. The replay adds a clearly labeled 83% example so you can inspect a real SCO issue even in dry weather.

## A Monday shift in two minutes

The inventory and receipt snapshot is **Friday, 11 December 2026**. The plan looks ahead to **Monday, 14 December**. It assumes no more shipments or receipts after the snapshot. Change the ship date to recheck demand and shelf life. Weather follows the actual observation clock.

The **public demo** has a **Setup guide** link in the header. The supplier rates are saved SCO Business KPI results for the fixed snapshot. In **local Docker**, **SCO Analytics** opens the native dashboard and the supplier view reads the six KPIs directly. For a tour of that dashboard, see the [optional local walkthrough from version 1.2.0 (3:21)](https://youtu.be/9SJ_O3PwwfY). The 83% alert is a replay.

1. **Choose the first call.** Open **Dispatch**. The 140 orders due through Monday need 186 baskets. 117 complete orders can ship, covering 144 baskets. Expand **View 6 inbound lines & purchase orders**. Cocoa Ridge (`SUP-0003`) committed 440 units of Candy Canes (12 ct) for 9 December. The snapshot has no receipt. These 440 packs are line 30 of an 870-unit shipment. Demand is 120 and usable stock is 70. The **Suppliers** view explains why the lowest historical rate, Prairie Crunch at 55.8%, answers a different question. Only three of its 88 missed POs remain short.
2. **Test a receipt.** Choose **+49**, then **+50**. At +49, only order `071ff5a0` for `CUST007` is waiting. It lacks one unit and has $129.97 outstanding. At +50, search for that ID in **Ready**. The order now gets three units from existing lot `94ea57b8`. Earlier orders took the simulated stock first because it expires sooner. Open **Set a quantity or inspect lots** and choose **Test short date**. The last unit expires on 4 January, exactly 21 days after shipping, so one order waits again. Confirm the physical receipt and QA decision before acting.
3. **Trace a pick.** Switch to **Stock**, open a waiting order to see its missing components, then open a ready order for its basket recipe and assigned lots. Search by order ID or customer. A skipped order consumes nothing. The plan is read-only. It never reserves stock.
4. **Check the shelf-life boundary.** In **Inventory**, choose Shortbread Tin (`PART006`). On 19 December, the next usable lot contains 250 units and expires on 10 January. Advance one day. The desk now selects 670 units expiring on 11 January. Expand any held product for its lot IDs. Inventory always uses physical stock.
5. **Inspect the receiving doors.** Open **Humidity**. Check the source, UTC timestamp and stale warning. Follow an issue ID to a summary in the public demo or the native SCO record in the local installation. Check indoor humidity and inspect unsealed packages before deciding whether to isolate goods. A weather reading alone cannot establish damage.

| Monday case | QA hold | Too short | Extra eligible units | Ready orders | Waiting |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock only | — | — | 0 | 117 | 23 |
| Hold all | 440 | 0 | 0 | 117 | 23 |
| +49 | 391 | 0 | 49 | 139 | 1 |
| +50 | 390 | 0 | 50 | 140 | 0 |
| Test short date | 390 | 1 | 49 | 139 | 1 |
| +440 | 0 | 0 | 440 | 140 | 0 |

The [13 original inspection rows](receiving-scenarios.csv) describe five alternative outcomes for **one line** of shipment `d9882c88-e199-4d8b-a7c6-42243814230c`. Its other lines carry 370 units of PART002 and 60 of PART015. Lot IDs, inspection outcomes, quantities per lot and expiry dates are synthetic. The importer checks the totals against the shipment line. The desk marks every preview and its simulated picks. Cases replace one another. They cannot change the actual lot, native snapshot or stored quantities.

## From a plan to a pick ticket

**Two minutes in Decisions.** In **Dispatch → Release impact**, select **01** (Monday, stock only). Choose **Review this plan in Decisions → New decision**, enter `Check Monday's first wave` and **Submit for review**. Use a single line of 1–240 printable ASCII characters for the reason and each action note. Use straight quotes when entering the examples.

1. **Approve plan** with `Stock list checked`. Choose **Recheck & start picking** with `Begin the first wave`. There are 117 tickets, one per ready order. Each lists the customer, components, quantities, lots and expiry dates.
2. On the first ticket, select **Exception · explain in the note**, enter `Damaged carton` and **Record result**. On the next open ticket, record **Completed as planned** with `Labels checked`. Expect 1 completed, 1 exception and 115 open. The order IDs and notes remain in **Activity**.
3. **Leave handoff** with `Recheck the damaged carton`. Filter the queue by **Unclaimed handoffs**, open the record and **Acknowledge handoff** with `Taking the next shift`. Acknowledgment records receipt of the handoff. It leaves the exception visible under **With exceptions**.
4. **Try a promise Sam cannot make yet.** In **Dispatch**, select plan **08**, open **Review 16 displaced orders** and prioritize only `3760cbee`. Submit and approve the 190-order plan worth $14,332.17. At 3:07 in the video, Sam tries the seven-order selection instead (191 ready). Both plans are **conditional**. Neither offers a start button because the 440 packs are hypothetical. Confirm the physical receipt and QA in the source system, then review a fresh stock-only plan.

**Browser rehearsal.** You play every role as **Visitor** in one tab. **Recheck & start picking** uses the plan held in that tab. It does not fetch fresh stock or contact an approval service. **Reset rehearsal** clears the decisions. Reloading also clears supplier call drafts. The public demo has no access to the local decision log.

![Browser rehearsal with one exception, one completed ticket and a handoff awaiting acknowledgment](docs/decision-rehearsal.png)

**Local Docker installation.** Only the authenticated demo `SuperUser` can read and write the decision log. One account submits, approves, reports results and acknowledges the handoff. Neither mode enforces separation of duties. Each local revision records the account, UTC time, action and note in IRIS. Use sample notes only. Recreating the database discards its history.

**Resume a local shift.** After step 3, we stopped and restarted the same SCO and gateway containers. The active record still had 115 tickets open, one completion, one exception and an acknowledged handoff. The ticket list, history and stock matched the pre-restart records. In **Decisions**, choose **Refresh decisions**, filter **Decision queue** by **Picking in progress** and open the active record. Continue those tickets before starting another run. The conditional plan in step 4 creates no tickets.

**Local API.** Read `GET /packing/decisions` for the queue and `GET /packing/decisions/{id}` for tickets and activity. The UI sends `POST /packing/decisions` with `X-Packing-Action: decision`. Submissions carry the `planToken` from `/packing/plan` and a request ID. Later actions carry the current revision. The public service blocks these routes.

**When does a run close?** A result on the last open ticket closes the run. For example, 116 completions and one damaged carton close a 117-ticket run. The carton still needs investigation. Use **With exceptions** to find the record even after closure. A handoff can still await acknowledgment. Only one run may be active at a time in the local log or in a rehearsal tab.

Tickets record instructions and operator-reported results. They never reserve inventory, post a receipt, ship an order or update an external warehouse system. You can replay the sample after closure.

The local server rebuilds the plan on submission, approval, start and outcome entry. A change in balances, lots or the allocation stops further picking against that review. Review the affected tickets before submitting a replacement. A version check rejects competing edits and an exact submission retry returns the existing record. See the [decision rules](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/decisions.py). The end-to-end workflow runs the write checks in [`verify-decisions.py`](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-decisions.py) only on a disposable database with test fixtures enabled.

## Hand over a shift

**[Optional walkthrough of the supplier call and export (1:31)](https://youtu.be/hUZ1NC7sn04)** · Follow a receipt from the buyer's call to a downloadable checklist. This earlier recording shows the original navigation with English captions and synthesized narration. **Dispatch → Shift handoff** prepares this checklist. **Decisions → Leave handoff** attaches a note to a decision for the next shift to acknowledge. Neither workflow contacts a supplier or authorizes shipment.

### 1. Who should the buyer call?

Set **Ship date** to **14 December 2026**. In **Suppliers**, compare Prairie Crunch (55.8% of purchase orders on time) with Cocoa Ridge (85.2%). Call Cocoa Ridge first. Its shipment `d9882c88`, line 30, was due on 9 December. The 440 overdue packs could cover Monday's 50-pack gap.

![Cocoa Ridge has 440 overdue packs on line 30 and a separate 160 packs due on 14 December](docs/supplier-calls.png)

### 2. What changes when receiving releases the stock?

In **Dispatch → Release impact**, try plans **03**, **04** and **05**. With 49 eligible packs Sam can fill 139 orders. The 50th pack clears the queue, unless it expires on day 21. Then order `071ff5a0` has to wait again. Check the receipt, lot labels and QA approval before committing stock.

Now select **08 · 23 Dec · Release 440**. Of 241 orders, stock alone covers 150. With the full receipt, 55 move in and 16 move out, leaving 189 ready. Select **Back to waiting** to see the 16 displaced orders.

![Plan 08 shows 189 ready and 52 waiting, with order 33735183 missing three packs of gingerbread cookies](docs/release-impact.png)

### 3. Who waits if Sam keeps a promise?

Open **Review 16 displaced orders** and choose **Keep 33735183**. The order due on 18 December returns, but two due on 17 December lose their place. With the same receipt, 188 orders are ready and their combined value falls by $124.96. Check both earlier commitments before changing the pick list.

![Order 33735183 worth $114.98 moves in while orders 9ad1f6cd and b27fa38f worth $239.94 together move out](docs/order-protection.png)

### 4. What should the next shift check?

Leave the priority preview in place. Selecting plan **08** again clears protection. Open **Shift handoff**, choose **Awaiting reply** and set **Next check** to **22 December 2026**.

Scroll through the exceptions. Of the original 150 orders, 15 still have to wait. Compared with the same receipt at default priority, two orders lose their places and one regains its place. These comparisons can overlap. Use **Download text** or **Print handoff** before reloading.

The sheet lists every order **Back to waiting vs. stock**. With a priority override it also lists all orders newly waiting or ready compared with default priority. Paging and queue filters do not shorten those lists. With no override and no displaced orders, the sheet shows at most the first three waiting orders by due date. Open the queue to review the rest.

![Shift handoff for 23 December shows the buyer's next check, the first eligible expiry date and the dispatch review](docs/shift-handoff.png)

A **Next check** after the ship date displays **Escalate now** on the sheet. **Cannot supply** prompts the buyer to check alternatives. Neither sends a notification, contacts the supplier or removes a line from the plan. The buyer must follow up separately.

**Dispatch → Shift handoff** keeps the call outcome and next check in this tab for each snapshot, ship date and shipment line. Switch back to restore that draft. Reloading clears it, even in local Docker. Share the exported copy yourself. **Decisions → Leave handoff** records a separate note for acknowledgment. Only the local decision log retains that note after reload. Use the warehouse's own approval process for real actions.

**Proposed pilot.** In an isolated test environment, have a buyer and a dispatch lead independently review the same shift using the existing process and the desk. Time each decision and compare the call target, short-dated lots, displaced orders and unacknowledged commitments. Reconcile differences against actual receipts and QA records before any operational trial. This walkthrough uses sample data. No customer deployment or measured time savings are claimed.

## When the first call falls through

- **14 December.** Use the receipt selector to try the 210-unit line from SUP-0004 or the 430-unit line from SUP-0002. Both were due on 11 December. In either case 50 usable units cover Monday. Call to confirm actual arrival, then check the labels. A supplier commitment alone adds nothing to stock.
- **23 December.** Select **+440** on the Cocoa Ridge candy cane line. The ready count goes from 150 to 189. The order queue shows **55 newly ready and 16 back to waiting**, a net increase of $4,209.20 in ready order value. Select **Back to waiting** and open `33735183`. Earlier orders now consume the three packs of gingerbread cookies it needs. Call North Pole Confections before promising dispatch. [Compare the queue](docs/trade-offs.png) with [Power BI plan 08](docs/bi-release.png).
- **29 December.** The main shortage switches to 415 units of Butter Sugar Cookies. Preview the 460-unit SUP-0004 line on shipment `b78908ef`. Ready orders rise from 70 to 114. Choosing a different line resets the preview to stock.

The selector lists in-transit lines for short items with a commitment on or before dispatch. Overdue status is fixed at 11 December. The suggestions follow affected order count, unit gap and item ID, then commitment date, ETA and shipment ID. A custom quantity uses a hypothetical lot expiring on the first acceptable day. Unreleased units remain on hold. In the five sample cases the dates come from the CSV instead.

## Before changing the packing list

On **23 December**, use the same **+440** receipt throughout. The default receipt makes 55 orders ready and displaces 16 that previously fit. All 16 now need gingerbread cookies. The warehouse has 140 eligible packs for demand of 233. [Inspect the original gap](docs/trade-offs.png).

| Priority | Ready | Original 150 now waiting | Change in ready value vs. default receipt |
|---|---:|---:|---:|
| Default priority | 189 | 16 | $0.00 |
| Keep 33735183 | 188 | 15 | −$124.96 |
| Keep 3760cbee alone | 190 | 15 | +$174.97 |
| Keep both orders | 188 | 14 | −$39.98 |
| Keep displaced (16) | 187 | 9 | −$259.93 |
| Keep original list (150) | 186 | 0 | −$654.86 |

1. **Keep 33735183** moves $114.98 in and $239.94 out. Orders `9ad1f6cd` and `b27fa38f` were due to ship on 17 December, a day earlier than the protected order. Open an affected order to see its recipe and shortage or planned picks. The protected order gets three packs from lot `258f96f8`. On 23 December it has 22 days left. On 24 December, that lot is too short-dated.
2. Open **Choose individual orders**, clear `33735183`, select only `3760cbee` and click **Preview selected (1)**. Compared with default priority, one more order is ready and ready value increases by $174.97. Order `b27fa38f` still loses its place. Verify the customer commitment with dispatch before prioritizing it.
3. **Keep displaced (16)** restores those orders but moves 18 others back to waiting compared with the default receipt. Nine of those 18 were on the original stock-only list. **Keep original list (150)** preserves all 150 and adds 36 others. Compared with the default receipt, this restores 16 orders at the expense of 19 with earlier ship dates.

The protected group is a hypothetical selection. The snapshot does not establish which orders Sam has promised. The planner keeps the usual order within each group and allocates the protected group first. **Now waiting** and **Now ready** compare against the same receipt under default priority. The queue filters still compare against stock alone. **Default priority** removes the override. Changing the date or receipt also clears it. In the Power BI project, **Release impact** uses default priority. **Order protection** compares eight choices for the same receipt.

### One more order or more value?

With the same 440 packs on 23 December, Sam can get **191 orders** ready by protecting seven orders. Protecting just `3760cbee` gets **190** ready, worth **$44.99 more**. Only one earlier order loses its place instead of five.

| Orders to protect | Ready | Ready order value | Change vs. default | Now waiting vs. default |
|---|---:|---:|---:|---:|
| None (default priority) | 189 | $14,157.20 | $0.00 | 0 |
| One (highest value) | 190 | $14,332.17 | +$174.97 | 1 |
| Seven (most orders) | 191 | $14,287.18 | +$129.98 | 5 |
| Eight (same count) | 191 | $14,172.20 | +$15.00 | 6 |

**Try it in the [live demo](https://holiday-rush-packing-desk.developer.iris-cloud.app/packing/).** In **Dispatch → Release impact**, select **08 · 23 Dec · Release 440**. Open **Review 16 displaced orders**. After each preview, read **Same receipt vs. default priority** for the change from 189. **Ready value vs. stock** compares against the original 150. To check the dollar totals, subtract the waiting amount from the $19,761.05 unshipped balance.

1. Open **Choose individual orders**. Select only `3760cbee` and click **Preview selected (1)**. Two orders become ready. Order `b27fa38f`, due 17 December, now waits.
2. Reopen **Choose individual orders**. Leave `3760cbee` checked and add `d2896dd4`, `753c3570`, `86531c91`, `43e61343`, `c3c19dbb` and `bb7cbb4d`. Click **Preview selected (7)**. Seven orders become ready. Expand **Now waiting** to see the five orders due on 16–17 December that lose their places.
3. Reopen the choices, add `efede0e7` and click **Preview selected (8)**. Expand **Now ready** and **Now waiting**. Compared with step 2, `efede0e7` ($39.99) replaces `91ed0913` ($154.97). The count stays at 191 and the value falls by $114.98. Click **Default priority** to return to 189. No stock changes.

**Before dispatch.** If Sam must ship `b27fa38f`, keep the default plan. All three previews delay it. If the team chooses the seven-order plan, check the departure date. All seven protected orders use stock expiring on 14 January 2027. On 24 December that stock has only 21 days left and no longer qualifies.

**Repeat the comparison in [Power BI Desktop](power-bi/README.md).** Follow the guide to start the local adapter, open [Packing.pbip](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/power-bi/Packing.pbip) from the complete project folder and import the SCO sample.

1. **Supplier calls** keeps all six suppliers in the delivery ranking when you filter the inbound lines. Compare Prairie Crunch with Cocoa Ridge to see why the lowest historical rate and the first call differ.
2. **Release impact** compares ten preset plans across three ship dates. Three are stock baselines. Compare plans **07** and **08** for 23 December. Within each action group, orders follow the browser queue by ship date, requested delivery date and full order ID.
3. **Order protection** uses plan **08** as its baseline (440 packs released, 189 ready). It opens with priority **07** selected and 191 ready. Its selector has its own numbering. Compare **01** default, **02** keep `33735183`, **03** keep `3760cbee`, **04** keep both, **05** keep all 16 displaced orders, **06** keep the original 150, **07** keep seven or **08** keep eight. Choose **03** for the higher ready value or **07** for one more order. Check the changes against default priority in the same order as the browser, **Now waiting** followed by **Now ready**. Default has no changes to list.

**Scope of the comparison.** We ran the [allocator](planning.py) locally for all 65,536 subsets of the 16 displaced orders, including the empty selection. Selected orders go first, keeping the usual sequence within each group. The maximum was 191 ready orders. Of the 259 selections that reached it, the seven-order example has the highest value. Two selections tie for the highest value overall, protecting either `3760cbee` or `bb7cbb4d` alone. These results apply only to this sample, date, receipt and priority rule. Values are open order balances. The simulation does not estimate profit or realized sales.

## How the numbers are built

**Supplier history.** [The import script](prepare.py) joins purchase lines to shipment lines and headers. A due PO gets 100 only if every ordered line arrived in full by the buyer’s requested delivery date. Partial receipts accumulate by line. A surplus on one line cannot cover another. Each PO contributes once to its supplier’s average. A second measure compares each distinct shipment with its own committed date. Both measures count overdue, unreceived deliveries as misses.

| Supplier | Full POs on time / due | Split receipts¹ | POs still short | Shipments on promise / due |
| --- | ---: | ---: | ---: | ---: |
| SUP-0001 | 219 / 237 | 67 | 4 | 169 / 307 |
| SUP-0002 | 128 / 221 | 72 | 6 | 165 / 297 |
| SUP-0003 | 178 / 209 | 71 | 8 | 185 / 285 |
| SUP-0004 | 173 / 195 | 69 | 8 | 160 / 265 |
| SUP-0005 | 111 / 199 | 67 | 3 | 153 / 270 |
| SUP-0006 | 197 / 206 | 64 | 3 | 162 / 270 |
| Total | 1,006 / 1,267 | 410 | 32 | 994 / 1,694 |

¹ Due POs with more than one distinct shipment received by the snapshot.

**Dispatch.** Subtract quantities already shipped by the snapshot, including in-transit sales shipments. Expand the remaining baskets through the bill of materials. [Embedded Python](planning.py) considers complete orders by committed ship day, then requested delivery, then order ID. It allocates each component from the earliest usable stock without double-counting. This deterministic priority protects earlier commitments. It does not optimize for the maximum possible number of small orders. The material gap covers all due demand. Each order’s shortage reflects the stock left at its turn. These shortages cannot be added to calculate total need.

**Value.** Each active sales line provides its full USD value. Divide by ordered quantity in whole cents and multiply by the unshipped quantity. Monday’s $9,233.14 balance splits into $7,258.56 ready and $1,974.58 waiting. This measures outstanding order value. Actual revenue and loss depend on fulfillment. A preview compares each order with the same physical snapshot, including orders displaced by earlier commitments.

**Inventory.** [The REST implementation](desk.py) reads `SC_Data.ProductInventory` at `LOC-WARE-001`, subtracts reservations, and orders positive balances by expiration timestamp and inventory ID. The first valid expiry is ship day + 22 calendar days. The starter has one identifier per lot, used as both the inventory key and the lot number. A row without a lot label cannot block a later labeled pick. If none of the date-qualified rows has a label, the API returns the first record with `lot: null` for inspection. The desk lists affected inventory IDs under **Inventory** and excludes them from picks. On Monday, 54 eligible lots contain 49,666 units. Hold 55 short-dated lots (65,426 units) and 10 expired lots (7,691 units). The 59.5% hold share includes both categories. The six supplier KPIs, live humidity peak, Monday readiness and Monday short-dated units are defined in [the KPI setup script](install-kpis.py). The [native dashboard](Packing.Dashboard.cls) shows the fixed Monday stock plan, Friday receipt history and humidity peaks by source.

**Humidity.** [Packing.WeatherService](Packing.WeatherService.cls) contacts Open-Meteo every 15 minutes using the starter warehouse coordinates. [Packing.WeatherOperation](Packing.WeatherOperation.cls) stores observations and links high readings (≥75% RH) to native warehouse issues. A high reading reuses the preceding open incident when the immediately preceding observation was also high and exactly 15 minutes earlier. This works for delayed arrivals too. Existing issue links are preserved. A low reading, a gap or an operator closure breaks that chain. Reposting the same source and minute with the same RH preserves the original link and status. A conflicting value is rejected. Readings at least 30 minutes old are marked stale. The browser refreshes the weather and unresolved live issues every minute while visible. Recent activity shows the latest ten issues by creation time and UID. The open queue independently pages through unresolved live issues, oldest observation first. Replay never replaces a live reading. Refreshing rechecks all the open pages you have loaded.

### Automatic collection and repeated errors

[Community Idea DPI-I-772](https://ideas.intersystems.com/ideas/DPI-I-772) asks for repeated integration errors grouped by cause. Open **Humidity → Automatic collection**. The [SCO service](Packing.WeatherService.cls) counts each completed automatic poll once. The [summary](desk.py) reports the failure rate and [breaks down failures by cause](desk.js). Manual readings and demo replays never clear an automatic failure.

Expand **Recent automatic polls** to compare up to 96 completed polls, newest first. A retry can save a poll before it fails. **Last recovery** shows the first successful poll after one or more failed polls. A successful fetch can still return an old observation. If the reading is stale, verify conditions indoors before releasing stock.

The [weather client](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/weather.py) retries only the download. A first connection error gets a second try after two seconds. HTTP 408, 429, 500, 502, 503 and 504 can trigger up to two retries with increasing delays and jitter. Each poll makes at most three requests. The client reserves a 20-second request timeout before scheduling a retry within an 85-second budget. It respects `Retry-After` in seconds or HTTP date form. Scheduled checks skipped during a longer wait count separately. Other HTTP errors and malformed observations end the poll immediately.

In [readings](http://127.0.0.1:52773/packing/readings), `collector.history` runs oldest first. Each entry records the UTC completion time, final outcome and request sequence. For example, `[503, "ok"]` means the second request fetched a payload. Check the final outcome for SCO processing errors. `lastHttpStatus` can refer to an earlier request even when the feed is current. The log excludes response bodies and request headers. Upgrades retain the existing counters and start collecting new diagnostics from the next poll.

| Cause | Sam’s next check |
| --- | --- |
| Network | Verify connectivity and check indoor humidity while the feed is down. |
| Provider HTTP | Check the status code and next permitted request time. For 429, respect the service limit. For 5xx, check upstream availability. |
| Invalid data | Check coordinates, UTC timestamps, units and conflicting observations. |
| SCO processing | Inspect the SC production event log, writes and cube synchronization. |

In this [recorded recovery from version 1.2](docs/collector.png) one of two automatic polls failed. A successful poll after restarting the service restored the current reading and kept the network error visible. The [isolated native test](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-native.py) checks five failed polls, a successful retry, recovery and the 96-poll history limit inside an SC transaction. It rolls back all synthetic results.

### Find repeated errors across the SC production

Open [Interfaces](http://127.0.0.1:52773/packing/#interfaces) in Packing Desk or choose **Message errors** on the native Humidity widget. This view addresses [DPI-I-772](https://ideas.intersystems.com/ideas/DPI-I-772) across production targets, including business processes and operations.

1. Select **All targets** to find the most frequent error code. Select a target to see its share of requests with an error flag and how those errors split by code. Use **Refresh messages** for a new sample.
2. Give the target and latest request ID to the SC operator for lookup in Message Viewer. If **Packing.WeatherOperation** has errors, check indoor humidity at receiving and inspect unsealed cases. Check **Humidity → Automatic collection** as well. A network failure before a message is sent appears only in the poll counters.
3. Compare the chart with [the read-only summary](http://127.0.0.1:52773/packing/interfaces). A clean install can have no flagged requests. An empty history and a failed read have separate messages.

The [query](src/cls/HolidayRush/Interfaces.cls) takes the latest 1,000 retained requests by descending ID from [SC message headers](https://docs.intersystems.com/irislatest/csp/docbook/DocBook.UI.Page.cls?KEY=EMONITOR_message). A request counts once if either it or its linked reply has `IsError` set. The first request error code takes precedence over the first reply code. A missing code appears as **Unclassified**. The rate uses all sampled requests for the selection, including those still in flight. Bar percentages use only flagged requests. The summary omits message bodies and error text. It runs separately from the shift brief.

**Trace a recurring error.** The [disposable workflow](.github/workflows/packing-desk.yml) sets `PACKING_CI_FIXTURES=1` on a fresh SC instance. Its [browser check](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-browser.py) calls [`check_message_errors()`](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-native.py). The test captures the counts and rolls back seven requests and three linked replies before showing the results. A normal installation skips these three example targets.

| View of the same sample | Requests flagged | Flags with first code 5001 |
| --- | ---: | ---: |
| [All targets](docs/interface-errors.png) | 4 of 7 (57.1%) | 2 of 4 (50%) |
| [Example.Weather](docs/interface-weather.png) | 2 of 3 (66.7%) | 2 of 2 (100%) |

One request and its reply both failed. Another request failed only on the reply. Each contributes one flag. Both instances of code 5001 point to the weather target. Sam can check humidity indoors while the operator looks up the latest request in Message Viewer to investigate the cause.

![Isolated SC test showing the counts for three targets and the two requests with code 5001](docs/interface-errors.png)

## Verify on your installation

From the same shell, run the checks below. The first uses only the Python standard library. The next two require the running demo. `verify.py` adds labeled test readings and issues via the replay channel. `verify-plan.py` reads the original CSVs into in-memory SQLite and compares independent expectations against 52 ship dates, all 16 materials, all five receipt scenarios, 54 line previews and the USD balances.

```bash
python3 -B -m unittest discover -v
python3 -B verify.py
python3 -B verify-plan.py
```

With internet access and automatic collection enabled, run `python3 -B verify-native.py judge` to require a fresh automatic receipt from the current installation and execute all four saved pivots. With Chrome and a matching `chromedriver` on your PATH, run `python3 -B verify-browser.py` for the UI, mobile layout and recovery checks. See [normal installation checks](.github/workflows/judge-install.yml) and [disposable test workflow](.github/workflows/packing-desk.yml). The latter delays collection to isolate known readings, then checks actual weather. On the verification branch, the latter also runs eight minutes of mixed traffic, audits the database and then runs one minute of plan, preview, reading and paginated alert checks. Sustained synthetic writes are restricted to a dedicated test database. Keep them off your demo.

Try the lot lookup directly. Curl prompts for the password.

```bash
curl --user "$PACKING_USER" 'http://127.0.0.1:52773/packing/lots/PART006?shipDate=2026-12-20'
```

Expect lot `37cc8de1-a77f-4486-a07b-b07cfdb335d2`, 670 available and 22 days remaining.

| Authenticated GET | What to check |
| --- | --- |
| `/packing/brief?shipDate=2026-12-14` | The selected day changes holds. Supplier history stays fixed. |
| `/packing/plan` | Monday stock baseline, ranked gaps, inbound evidence and allocated picks. |
| `/packing/plan?shipDate=2026-12-14&scenario=bridge` | 140 ready. Valid alternatives are `stock`, `pending`, `partial`, `short` and `full`. |
| `/packing/plan?shipDate=2026-12-23&scenario=full` | Inspect `changes` and the changed orders’ `previousMissing` fields. |
| `/packing/plan?shipDate=2026-12-23&scenario=full&protect=ready` | Keep all stock-ready orders. Use `displaced` for the original 16 or a comma-separated list of 1–16 distinct full IDs from that group. The optional `protection` object compares with the same receipt under default priority. Invalid, duplicate or ineligible selections return HTTP 400. |
| `/packing/plan?shipDate=2026-12-29&scenario=line:b78908ef-5515-4f50-949d-a0eedda86a21-10:460` | 114 ready. Use `line:<shipment-line-ID>:<whole units>` up to that line’s quantity. |
| `/packing/holds/PART006` | At the Friday snapshot, three lots totaling 2,849 units. |
| `/packing/readings` | Live and replay timestamps, age, stale flag, recent issues and automatic poll statistics. |
| `/packing/interfaces` | SC request counts by target, grouped error codes and the latest request ID in each group. |
| `/packing/alerts` | Unresolved live issues. Pass `after=<next>` to continue or `source=replay` for demo issues. |
| `/api/SC/scbi/v1/kpi/values/PackingOTDSUP0005` | About 55.78%. A missing KPI is marked unavailable and suspends the historical ranking. |
| `/api/SC/scdata/v1/issues/PACK-RH-DEMO-202612111200` | Warehouse and current status of the 83% example. |

Without a date, brief, lots and holds use 11 December. The plan starts on 14 December. A date before the snapshot or an invalid date returns HTTP 400. A lot lookup with no eligible stock returns HTTP 404.

## IPM installation for the interface summary

The [IPM package](module.xml) installs the [read-only component](src/cls/HolidayRush/Interfaces.cls) that powers **Interfaces**. The full Docker demo already includes this class. Use a separate, disposable SCO instance to try IPM so that uninstalling it cannot remove the class from the running dashboard. The component uses the current namespace's message headers. It requires no demo data, web gateway, new users or weather service.

**Test from a clone.** Run this [round-trip check](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-ipm.sh) from the project root with Docker running. It uses a temporary SCO container with no published ports and checks the SHA-256 of the [IPM 0.10.11 installer](https://github.com/intersystems/ipm/releases/tag/v0.10.11). It loads the source, exports an archive, uninstalls the module and loads the archive. Look for `PACKING_IPM_OK`.

```bash
bash verify-ipm.sh
```

**Install by name.** To install version 1.4.0 from the [community registry](https://docs.openexchange.intersystems.com/apps/ipm/), use an interoperability-enabled SCO test instance with IPM 0.10.11 installed in `%SYS`. On the contest image, run this in a fresh `%SYS` terminal to map IPM into `SC`. A version number alone does not prove the mapping works.

```objectscript
zpm "enable -map -ns SC"
zn "SC"
zpm "repo -list"
```

If the community registry is absent, add it in `SC` with `zpm "repo -r -n community -url https://pm.community.intersystems.com/"`. Run the following commands in `SC`.

```objectscript
zpm "install holiday-rush-packing-desk 1.4.0"
zpm "list"
set report=##class(HolidayRush.Interfaces).MessageSummary()
write report.%ToJSON(),!
```

Verify that the list includes `holiday-rush-packing-desk` version `1.4.0`. The JSON must have `limit` equal to 1000 and a `targets` array. An idle system may return an empty array or only a scheduler target. Each target shows its request count and groups flagged requests by code. The [worked example](https://github.com/wyg2103/holiday-rush-packing-desk#find-repeated-errors-across-the-sc-production) shows how seven requests and three linked replies produce four flagged requests.

On the standalone test instance only, run `zpm "uninstall holiday-rush-packing-desk"` to remove the component. No message history is deleted.

## Local operations

- Run `docker compose ps` to check SCO and its gateway. Inspect `.packing-runtime/restart.log` and `.packing-runtime/install.log` if installation fails. Resolve any download or checksum error before retrying. On WSL, the installer can retry the pinned downloads through Windows curl if Linux TLS fails.
- If the first automatic poll fails, the humidity card can show **Demo replay · Auto feed failed**. The 83% example is a replay. Only Open-Meteo observations have a source link on the card. Check the SC production event log for `Packing.WeatherService` and HTTPS access to `api.open-meteo.com`. The native check waits 110 seconds, while polls run every 15 minutes. After connectivity returns, wait for a fresh successful automatic reading in **Humidity** and repeat the check. A manual reading (`python3 -B weather.py`) or replay cannot satisfy it.
- Use `docker compose stop` to stop and `docker compose start` to resume. The data lives inside the container. Removing it discards the database. Run `unset PACKING_PASSWORD` when finished.
- To upgrade an existing **dedicated demo**, use the same project, port and original password. Run `bash install.sh` from the updated checkout during a quiet period. Reinstallation restarts the demo SCO to refresh Python workers. It pauses the two Packing weather hosts during the rebuild, refreshes the Monday facts, rebuilds indices and cubes, retains native issues and restarts collection. Building `PackingDeskRecent` on the SCO customization class `SC.Data.Issue` takes a table lock. Do not install into a production namespace.

## Source and license

The application and original QA scenarios are [MIT licensed](LICENSE). The [starter dataset](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset) and [gateway configuration](https://github.com/intersystems-community/sco-community-setup-example/tree/6e0119435e209739f59cb325ce68c5f5433b1f76) come from their upstream projects. InterSystems distributes the container images. Weather data by [Open-Meteo](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Technology bonus table

| Bonus Title | Proof | Added |
| --- | --- | :---: |
| Build Your Own Dataset | [Original QA lots](receiving-scenarios.csv) are [matched to line 30 of the official sample shipment](prepare.py) and drive the [five independently checked outcomes](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/verify-plan.py). Select **+49**, **+50** and **Test short date** to reproduce the change. | + |
| Business Intelligence Visualization | [Open the three-page project](power-bi/README.md) and import SCO data through the [read-only adapter](power-bi/serve_sco.py). Find [Cocoa Ridge line 30](docs/bi-supplier.png), check why [plan 08](docs/bi-release.png) displaces 16 orders and compare priorities 03 and 07 in [Order protection](docs/bi-protection.png). [Verify ten plans and eight priorities](power-bi/verify_consistency.py) or [compare in a browser](https://holiday-rush-packing-desk.developer.iris-cloud.app/packing/). The [earlier offline report (.pbix)](https://github.com/wyg2103/holiday-rush-packing-desk/releases/download/power-bi-snapshot-2026-12-11/Holiday-Rush-Packing-Desk.pbix) and [optional 1:20 film](https://youtu.be/w4rB4iX0DXU) cover the first two pages only. For the download, open Power BI Desktop on Windows and **skip Refresh**. | + |
| Embedded Python | [Packing.API.Dispatch and Seed](Packing.API.cls) run [inventory queries](desk.py) and [order allocation](planning.py) inside IRIS. Compare [the stock plan](http://127.0.0.1:52773/packing/plan) with [the 50-unit preview](http://127.0.0.1:52773/packing/plan?scenario=bridge). | + |
| Docker Container Usage | [Compose](compose.yaml) and [the installer](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/install.sh) start SCO and the gateway. Follow the clean-clone steps above, then [check the Shortbread Tin pick](http://127.0.0.1:52773/packing/#inventory). | + |
| IPM Package Deployment | [Install and verify the interface summary](https://github.com/wyg2103/holiday-rush-packing-desk#ipm-installation-for-the-interface-summary) with `zpm "install holiday-rush-packing-desk 1.4.0"`. The [manifest](module.xml) packages the same [SCO query](src/cls/HolidayRush/Interfaces.cls) the dashboard uses. Run `bash verify-ipm.sh` from a clone to test the archive independently. | + |
| Online Demo | [Open the read-only SCO demo](https://holiday-rush-packing-desk.developer.iris-cloud.app/packing/) without signing in. In **Dispatch**, **+49** leaves order `071ff5a0` waiting for one pack. **+50** clears it. The simulation leaves stock unchanged. | + |
| Implement an InterSystems Community Idea | [DPI-I-772](https://ideas.intersystems.com/ideas/DPI-I-772) · Compare [all targets](docs/interface-errors.png) with [one target](docs/interface-weather.png) in the isolated sample. Both requests flagged with code 5001 belong to `Example.Weather`. In [Interfaces](http://127.0.0.1:52773/packing/#interfaces), give the operator the target and latest request ID to investigate. [SCO query](src/cls/HolidayRush/Interfaces.cls) · [Test workflow](.github/workflows/packing-desk.yml). | + |
| Find a Bug in Supply Chain Orchestrator | [Issue #67](https://github.com/intersystems-community/sco-bug-reports/issues/67) includes steps to reproduce inconsistent `IssueCube` results on SCO Community 2026.1-1.7.3. When four readers queried the same zone concurrently, 2 of 400 responses were marked complete but had a blank count, and 4 reported error 5002. All 400 counts were correct when each reader queried a different zone. In [Issue #74](https://github.com/intersystems-community/sco-bug-reports/issues/74), 3 of 4 in-transit shipments met the documented four-hour rule. `SupplyShipmentCube` counted only 1 as `Early` and classified ETAs 5 and 8 hours ahead of schedule as `OnTime`. | + |
| Complete the Survey | Submitted the [SCO participant questionnaire](https://forms.cloud.microsoft/r/AGuRKF5Jpn) on 12 December 2026 with the [Open Exchange entry](https://openexchange.intersystems.com/package/Holiday-Rush-Packing-Desk) as the project link. | + |
| First Article on Developer Community | | |
| Second Article on Developer Community | | |
| Video | [Watch the packing walkthrough (4:30)](https://youtu.be/Jj5cEBJjWJU). Sam checks supplier receipts, shelf life and humidity, compares 190 and 191 ready orders, then flags a damaged carton. See the earlier Power BI report at 2:02, browser priorities at 2:26 and saved IRIS history from a separate local run at 4:11. Includes English captions and synthesized narration. | + |
