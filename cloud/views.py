"""Adapt the two operator-only links for the anonymous sample instance."""
from pathlib import Path


def adapt(path, replacements):
    path = Path(path)
    text = path.read_text()
    for old, new in replacements:
        if text.count(old) != 1:
            raise ValueError("Unexpected page version: " + path.name)
        text = text.replace(old, new)
    path.write_text(text)


adapt("dashboard.html", [
    ("/csp/sc/_DeepSee.UserPortal.DashboardViewer.zen?DASHBOARD=Packing%20Warehouse.dashboard",
     "https://github.com/wyg2103/holiday-rush-packing-desk"),
    (">SCO Analytics <", ">Setup guide <"),
    ("CrunchCo Distribution &nbsp; / &nbsp; Harrisburg, PA", "Read-only demo &nbsp; / &nbsp; Harrisburg, PA"),
    ("Open the native record for its details. Complete the investigation in SCO.",
     "Open a summary of the SCO issue. Only warehouse staff can update the record."),
    ('<p id="call"', '<p class="muted">On-time rates are SCO Business KPI snapshots from the fixed contest receipts.</p><p id="call"'),
])
adapt("desk.js", [
    ("const decisionRehearsal = false;", "const decisionRehearsal = true;"),
    ("/api/SC/scbi/v1/kpi/values/", "kpi/"),
    ("/api/SC/scdata/v1/issues/", "issues/"),
    ("Reading six native Business KPIs", "Reading six saved Business KPIs"),
])
