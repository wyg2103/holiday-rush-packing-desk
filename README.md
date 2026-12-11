# Holiday Rush Packing Desk

**TL;DR** — Open one shift brief to decide which supplier to call, which lot to release and which stock to inspect. Packing Desk runs in the SC namespace of InterSystems Supply Chain Orchestrator Community Edition. Two Analytics cubes power six supplier Business KPIs and one humidity KPI. The dashboard reads their native SCO values, the IRIS lot API finds the earliest shippable stock, and high humidity opens a native warehouse issue.

## Start from a clean clone

Use Bash on Linux, macOS or WSL with Docker Engine, Docker Compose v2, Python 3.10+, curl and Git. The installer downloads the contest data and official gateway configuration at fixed revisions. Allow outbound HTTPS for these downloads and the two InterSystems container images. Port 52773 must be free on the local machine.

The checkout below selects the exact application revision used in the linked acceptance runs.

```bash
git clone https://github.com/wyg2103/holiday-rush-packing-desk.git
cd holiday-rush-packing-desk
git checkout --detach fd8c2032781176a3e054f47518732ec4fce4bef3
export PACKING_USER=SuperUser
read -rsp "Choose a new password for this local SCO demo: " PACKING_PASSWORD
echo
export PACKING_PASSWORD
bash install.sh
python3 -B weather.py --replay
```

Choose a new demo-only password of at least 12 characters. The installer sets it for SuperUser on the first installation in this project's SCO container. The dedicated Compose project binds the gateway to loopback. The installer compiles the ObjectScript classes, imports the receipt facts and native inventory, builds the receipt and weather cubes, registers the web application and creates the KPI definitions. Open [the shift brief](http://127.0.0.1:52773/packing/) and sign in with SuperUser and your demo password.

## Run the shift

Start with **Call suppliers**. In the December 11 snapshot, Prairie Crunch Snacks (`SUP-0005`) received full credit on 111 of 199 due purchase orders (55.8%). The desk puts it first on the call list because 88 orders missed full receipt by their deadline. Then use **Release a lot** to make the packing decision.

1. **Call suppliers.** Read the lowest full-receipt rate and its sample size. The metric counts each PO whose requested delivery date is on or before the December 11 snapshot. For every order line, add actual quantities delivered by its deadline across every linked shipment. A PO earns 100 only if every line is complete, otherwise 0. The cube averages these scores per supplier. A future-due PO contributes no observation. Undelivered or late quantities cannot rescue the deadline score. The split count reports POs with multiple distinct received shipments as of the snapshot.
2. **Release a lot.** Select Shortbread Tin (`PART006`) and December 11. The pick should show lot `ff7cdb7c-2da2-42eb-978b-c5a4f0ccee74`, 250 available, expiring January 10. Change the ship date to December 19, then December 20. The lot qualifies with 22 days left and drops out at 21. On December 20 the next eligible lot has 670 units and expires January 11. Ship dates before the inventory snapshot are rejected. The API subtracts reserved quantity, limits stock to CrunchCo's warehouse, and breaks equal expiry timestamps by inventory UID. Selection is a read-only packing recommendation. It does not reserve stock.
3. **Hold stock.** Expand Shortbread Tin in the hold table. The December 11 snapshot shows three lots with 780, 920 and 1,149 units expiring December 19, 24 and 30 respectively. Use their lot numbers to set those units aside. The December 11 release recommendation for the same item remains eligible.
4. **Check humidity.** The replay posts an explicitly labeled 83% outdoor observation at the distribution center. At 75% RH or higher the integration opens an issue against `LOC-WARE-001` in native SCO Issue Management. Repeat the same observation to check idempotency. Refresh the brief to see its status. A low reading does not close a warehouse investigation. The SC interoperability production polls the warehouse coordinates every 15 minutes. To request an additional live reading run `python3 -B weather.py`. This uses the [Open-Meteo forecast API](https://open-meteo.com/en/docs) without an API key. Once a live observation exists, the brief shows the most recent live reading and the peak across live readings. Replay data is labeled separately and cannot displace a live reading. The live observation timestamp is separate from the frozen inventory and receipt dates. A failed weather request reports an error. Use the replay explicitly for an offline weather demonstration.

## Verify results

In the lot and hold responses, `lot` is the physical lot number and `inventoryId` identifies the SCO inventory record. The official CSV has a single identifier, which the sample import uses for both fields. Native stock may use different values. A missing lot number is returned as `null`; the desk directs the picker to verify the inventory record. `GET /packing/holds/{item}` lists held lots for the inventory snapshot, ordered by expiry and inventory ID.

The weather collector checks the saved time, source, humidity and issue reference against the submitted reading. At or above 75% it also reads the native issue by its event ID and verifies its warehouse and status. The collection command exits with an error if these checks fail. In the SC Management Portal, open **Interoperability → Configure → Production**. The `Packing.WeatherService` business service calls Open-Meteo over HTTPS and sends each observation to `Packing.WeatherOperation`. Open the message trace to inspect a delivery and the event log to investigate a failed poll. The next interval retries collection. The installer adds both hosts to the running or last-used SC production. On a fresh namespace without a previous production it starts its own auto-start production.

Open [Packing Warehouse](http://127.0.0.1:52773/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=Packing%20Warehouse.dashboard) or choose **Analytics → User Portal → Packing Warehouse** in SC. The importable dashboard pairs each supplier's full-receipt rate with its order count and separates live and replay humidity peaks. Use **Open picks, holds and current alerts** to inspect the latest reading, issue status and eligible lot. To restore the packaged dashboard and both pivots from the SC terminal, run `do $system.Status.DisplayError(##class(Packing.Dashboard).%Process(1,1))` after installation. This replaces the three named BI library items with their packaged definitions.

During installation, Packing Desk adds the `PackingDeskRecent` index to the SCO customization class `SC.Data.Issue` and builds it for existing issues. This takes a table lock during the build. The desk reads current issue details directly from SCO, ordered by creation time and then UID, both descending.

The supplier table keeps each supplier's receipt counts visible if a native KPI request fails. Missing rates are marked as unavailable and suspend the call recommendation. The issues panel shows the ten most recent warehouse alerts. The verification script checks the replay's UID directly in the Compose database and checks its status through the native API, including when that alert has left the panel.

```bash
python3 -B verify.py
curl --user "$PACKING_USER" 'http://127.0.0.1:52773/packing/lots/PART006?shipDate=2026-12-11'
```

The CLI requests the password interactively for the curl example. The automated check uses the exported environment variables. The verification-branch workflow defers automatic collection until the deterministic weather and browser checks finish. It executes both imported pivots, starts the production collector, checks its live receipt, then pauses that host in the disposable database. It measures the brief's SQL sections before and after the same eight-minute read/write load. On the same rows it compares the latest weather and the ten most recent alerts with their respective indexes enabled or ignored.

The public [end-to-end runs](https://github.com/wyg2103/holiday-rush-packing-desk/actions/workflows/packing-desk.yml) repeat the clean installation and test the real gateway, native Business KPI values, date boundary, duplicate observation and native issue readback. With Chrome and a matching ChromeDriver on your PATH, run `python3 -B verify-browser.py` after `verify.py` to exercise the dashboard controls.

| Supplier | On time | Due POs | Due POs with split receipts | Shipments on promise / due |
|---|---:|---:|---:|---:|
| SUP-0001 | 219 | 237 | 67 | 169 / 307 |
| SUP-0002 | 128 | 221 | 72 | 165 / 297 |
| SUP-0003 | 178 | 209 | 71 | 185 / 285 |
| SUP-0004 | 173 | 195 | 69 | 160 / 265 |
| SUP-0005 | 111 | 199 | 67 | 153 / 270 |
| SUP-0006 | 197 | 206 | 64 | 162 / 270 |

The last column uses the supplier's shipment-level commitment. Join shipment lines to purchase orders, then count distinct shipment IDs with a committed delivery day on or before the snapshot. A shipment meets its promise when its actual delivery date is on or before that commitment. Missing actual receipts count as missed once due. No commitment means the shipment is outside this denominator.

`GET /packing/brief` serves the dashboard data. `GET /packing/lots/{item}?shipDate=YYYY-MM-DD` returns 200 with a pick, 404 when none qualifies, or 400 for an invalid date. The default ship date is the sample snapshot. `POST /packing/weather` accepts the Open-Meteo UTC current-reading schema illustrated by the replay in `weather.py`. The humidity value must be in percent from 0 to 100 with at most two decimal places. The collector reads the site coordinates from `GET /packing/warehouse`. The issue UID contains the source mode and UTC minute. The source reports the outdoor model grid cell near the warehouse, not an indoor sensor.

The supplier cube is `PackingReceipts`. Native KPI names run from `PackingOTDSUP0001` through `PackingOTDSUP0006`. Query a value via `GET /api/SC/scbi/v1/kpi/values/PackingOTDSUP0005`. Read the demo issue via `GET /api/SC/scdata/v1/issues/PACK-RH-DEMO-202612111200`.

To stop while retaining demo state, run `docker compose stop`; resume with `docker compose start`. The app and sample data reside in the SCO container. Removing it discards this demo database. Downloaded vendor configuration and input files are kept locally under `.packing-runtime/`, excluded from Git.

## Source and license

Original application code is MIT licensed. The [official starter dataset](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset) and [gateway configuration](https://github.com/intersystems-community/sco-community-setup-example/tree/6e0119435e209739f59cb325ce68c5f5433b1f76) are downloaded from their respective upstream projects. Container images are distributed by InterSystems.

## Technology bonus table

| Bonus Title | Proof | Added |
|---|---|---|
| Docker Container Usage | The [Compose configuration](https://github.com/wyg2103/holiday-rush-packing-desk/blob/fd8c2032781176a3e054f47518732ec4fce4bef3/compose.yaml) and [installer](https://github.com/wyg2103/holiday-rush-packing-desk/blob/fd8c2032781176a3e054f47518732ec4fce4bef3/install.sh) launch SCO and its gateway. The [clean-install run](https://github.com/wyg2103/holiday-rush-packing-desk/actions/runs/48542192528) installs this revision into an empty environment and verifies the Shortbread Tin pick in Chrome. | + |
| Embedded Python | [Packing.API](https://github.com/wyg2103/holiday-rush-packing-desk/blob/fd8c2032781176a3e054f47518732ec4fce4bef3/Packing.API.cls) runs [Python](https://github.com/wyg2103/holiday-rush-packing-desk/blob/fd8c2032781176a3e054f47518732ec4fce4bef3/desk.py) inside the IRIS SC namespace to select eligible inventory and create native humidity issues. The [API checks](https://github.com/wyg2103/holiday-rush-packing-desk/blob/fd8c2032781176a3e054f47518732ec4fce4bef3/verify.py) and [end-to-end results](https://github.com/wyg2103/holiday-rush-packing-desk/actions/runs/48542192320) cover the 21-day cutoff and duplicate alerts. | + |
