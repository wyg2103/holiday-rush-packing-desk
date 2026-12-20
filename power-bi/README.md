# Packing Desk for Power BI

**Which supplier should Sam call first?** Prairie Crunch has the lowest on-time PO rate, but Cocoa Ridge has the overdue line that could clear Monday’s 50-pack gap. Filter the inbound lines on page 1. On page 2, compare ten plans and find the orders that depend on the next pack passing inspection.

The two pages use the 11 December 2026 snapshot for warehouse `LOC-WARE-001` in InterSystems Supply Chain Orchestrator (SCO).

**Explore offline on Windows.** [Download the report (.pbix)](https://github.com/wyg2103/holiday-rush-packing-desk/releases/download/power-bi-snapshot-2026-12-11/Holiday-Rush-Packing-Desk.pbix), open it in Power BI Desktop and **skip Refresh**. Both pages already contain data. Try the supplier filters and ten plans without starting SCO or signing in. The refresh steps below are for the source project.

**Explore in a browser.** [Open Packing Desk](https://holiday-rush-packing-desk.developer.iris-cloud.app/packing/) without signing in. Use **Suppliers → Supplier calls** for the open Monday lines and **Dispatch → Release impact** for all ten plans. Each choice resets any priority overrides and compares against stock on that ship date. The browser uses SCO's read-only endpoints and needs no Power BI installation.

**Optional walkthrough (1:20)** · [Watch the Power BI demo](https://youtu.be/w4rB4iX0DXU) · [Preview supplier calls](../docs/bi-supplier.png) · [Preview release impact](../docs/bi-release.png)

## Open and refresh on your computer

Use the Windows Desktop project (`.pbip`) if you want to import the sample directly from your SCO installation.

1. **Start SCO.** Follow [Start from a clean clone](../README.md#start-from-a-clean-clone) in this checkout. Use the default port `52773` and the original sample. For this walkthrough, run SCO in Ubuntu on WSL 2 and [Power BI Desktop](https://learn.microsoft.com/en-us/power-bi/fundamentals/desktop-get-the-desktop) on the same Windows computer. Leave the demo running.
2. **Start the read-only adapter.** In the installed repository root, run the following command in Bash. It uses Python 3.10+ and the standard library.

   ```bash
   python3 -B power-bi/serve_sco.py
   ```

   Press Enter for `SuperUser` if you used the default demo user. Type the demo password at the hidden prompt. Expect **6 suppliers, 6 inbound lines, 10 scenarios and 1,948 movements**. Leave this terminal open.
3. **Open the project.** Copy just the `power-bi` folder to a short, writable Windows path such as `C:\DeskBI`. Keep [Packing.pbip](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/power-bi/Packing.pbip), `Packing.Report` and `Packing.SemanticModel` together. Open the copied project file in Desktop. You can also open it in place from a short Windows checkout. The project contains definitions only.
4. **Choose Home → Refresh.** If prompted for web access, select **Anonymous** for `http://127.0.0.1:52873/` and choose **Connect**. Keep the SCO password out of Power Query. Wait for all four tables before reading the cards. Desktop retains the last import until the next refresh. You can dismiss optional Microsoft sign-in prompts for this local walkthrough.
5. **Check the data.** While the adapter is running, open a second Bash terminal in the same installed repository root and run the [independent checks](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/power-bi/verify_report.py).

   ```bash
   python3 -B power-bi/verify_report.py
   ```

   Expect a PASS for each plan, the supplier and inbound checks, all 1,948 movements and the HTTP checks. Try the two decisions below. When done, stop the adapter with **Ctrl+C** in the first terminal. Follow [Local operations](../README.md#local-operations) to stop SCO. If saving a local `.pbix` with imported rows, keep it outside the checkout.

If the report is empty, confirm that the adapter is running and Windows can reach the WSL loopback address. Then refresh again. A 502 response indicates a failed SCO read or sample check. Verify the demo is running on port 52773 with the expected dataset, restart the adapter and refresh. For project support, see [Microsoft’s Power BI project guide](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview).

## Try two warehouse decisions

### 01  Supplier calls

Start with all suppliers. The unit of the first KPI is a purchase order. All ordered lines must be fulfilled by the requested date. Multiple shipments for one PO contribute to that same decision. Shipment promises are evaluated independently against their committed delivery dates.

| Filter | Complete POs by requested date | Shipments by committed date | Split POs | Incomplete POs | Missed shipment promises |
| --- | ---: | ---: | ---: | ---: | ---: |
| All suppliers | 1,006 / 1,267 (79.4%) | 994 / 1,694 (58.7%) | 410 | 32 | 700 |
| Cocoa Ridge Chocolatiers | 178 / 209 (85.2%) | 185 / 285 (64.9%) | 71 | 8 | 100 |
| Prairie Crunch Snacks | 111 / 199 (55.8%) | 153 / 270 (56.7%) | 67 | 3 | 117 |

Select **Prairie Crunch Snacks** to investigate the lowest historical PO rate. Its two open candy cane lines were committed for 13 December. Select **Cocoa Ridge Chocolatiers**. The line marked **Call** was due on 9 December. Ask about shipment `d9882c88`, purchase order `2f68421d`, line **30**. This line carries **440** packs within an **870**-unit mixed shipment. The other five open lines are alternatives at the snapshot. The table focuses on open lines relevant to the Monday gap. Some suppliers have no relevant line.

The **FIRST CALL** note always shows Monday’s warehouse priority. The cards and inbound lines follow the selected supplier. Monday needs 120 packs and has 70 usable. Ask whether 50 packs can clear inspection before counting them as available.

![Cocoa Ridge selected in Power BI, showing the overdue 440 packs on line 30](../docs/bi-supplier.png)

### 02  Release impact

Select one plan at a time. Scroll the order table horizontally if the Plan column is clipped on a narrower screen. Each simulation compares with stock on **the same ship date**. Only lots expiring strictly after 21 days qualify. For Monday 14 December the first valid expiry is 5 January 2027.

| Plan | Decision | Ready / due | Newly ready | Back to waiting | Net change in ready order value |
| --- | --- | ---: | ---: | ---: | ---: |
| 01 | 14 Dec, stock | 117 / 140 | 0 | 0 | $0.00 |
| 02 | Hold all 440 | 117 / 140 | 0 | 0 | $0.00 |
| 03 | Release 49 | 139 / 140 | 22 | 0 | $1,844.61 |
| 04 | Release 50 | 140 / 140 | 23 | 0 | $1,974.58 |
| 05 | Inspect 50, one expires on day 21 | 139 / 140 | 22 | 0 | $1,844.61 |
| 06 | Release 440 | 140 / 140 | 23 | 0 | $1,974.58 |
| 07 | 23 Dec, stock | 150 / 241 | 0 | 0 | $0.00 |
| 08 | 23 Dec, release 440 | 189 / 241 | 55 | 16 | $4,209.20 |
| 09 | 29 Dec, stock | 70 / 313 | 0 | 0 | $0.00 |
| 10 | 29 Dec, release 460 cookie packs | 114 / 313 | 44 | 0 | $2,764.40 |

- Compare **03 → 04 → 05**. Order `071ff5a0` for CUST007 needs one more pack in plans 03 and 05. Its $129.97 explains the value difference.
- Pick **08**. The additional candy frees 55 orders, but earlier allocations consume other scarce ingredients. Recheck the 16 orders moved back to waiting, including `33735183`, which now lacks three packs of gingerbread cookies. The net increase is 39 orders.
- Pick **10**. The bottleneck switches to Butter Sugar Cookies. This what-if uses line 10 of shipment `b78908ef`. No selection writes a receipt or releases a live inventory lot.

![Power BI plan 08 showing 189 ready, 55 newly ready and 16 back to waiting](../docs/bi-release.png)

Compare [the same decision in Packing Desk](../docs/trade-offs.png). The queue explains why order `33735183` moved back to waiting. The $4,209.20 increase measures the change in ready order value before dispatch.

**Why might the browser show a different count?** Power BI uses default priority for all ten plans. In Packing Desk, select **08** and **Back to waiting** to see the same 189 ready and 16 displaced. Protecting `33735183` brings that order back but displaces two others, leaving 188 ready. [Compare two more priority choices](../README.md#one-more-order-or-more-value) for 190 or 191 ready. Reselect **08** to return to 189. Use **Shift handoff** to export a supplier follow-up. The 440 packs are hypothetical, so even an approved plan 08 cannot start picking. For the [pick ticket exercise](../README.md#from-a-plan-to-a-pick-ticket), switch to stock plan **01**.

## Data path and checks

Power Query uses the Web connector in Import mode. [serve_sco.py](https://github.com/wyg2103/holiday-rush-packing-desk/blob/main/power-bi/serve_sco.py) reads a fixed set of GET routes in SCO, validates totals, and returns only the four report tables. The local adapter accepts requests only on IPv4 loopback port 52873. It refuses unrelated paths, browser origins and unexpected hosts. Anyone able to run local programs on this machine could read the sample while the adapter is running. Use isolated contest data only.

| Table | One row per | Keys and calculations |
| --- | --- | --- |
| Suppliers | Supplier in the SCO brief | Unique supplier ID. DAX divides total successes by total due for each KPI. |
| Inbound | Open PART001 line committed by 14 Dec | Filtered by supplier ID. Line and shipment quantities are separate. |
| Scenarios | Date and inspection choice | One choice filters the order queue. Prices stay in integer cents until displayed. |
| Movements | Order within one scenario | Order status compared by identity. Short references are checked for collisions. Do not sum across mutually exclusive plans. |

The verifier uses the application's read-only CSV helpers in [verify-plan.py](../verify-plan.py), SQLite in memory and a separate allocation calculation. It checks all 1,948 order and scenario combinations, the supplier and inbound totals, sale amounts, shelf-life outcomes and the adapter's HTTP boundaries. It exercises the data path only. The supplier and plan selections above test the Power BI visuals.

The [official sample](https://github.com/isc-chlangle/sc-developer-contest-setup) and [inspection scenarios](../receiving-scenarios.csv) supply the inputs. The linked offline report contains only contest data. When sharing a refreshed project, keep Desktop caches, local settings and local data exports private.
