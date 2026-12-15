"""Build the contest database on loopback before installing the public gateway rules."""
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import sys


def session(commands, marker):
    proc = subprocess.run(["iris", "session", "IRIS", "-U", "SC"],
                          input=commands + "\nhalt\n", text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=240)
    if proc.returncode or marker not in proc.stdout.splitlines():
        # Never copy the interactive session or environment into build logs.
        for line in proc.stdout.splitlines():
            if "ERROR #" in line or "INSTALL ERROR:" in line or line.startswith("<"):
                print(line.replace(os.environ["PACKING_PASSWORD"], "[redacted]")[:250])
        raise RuntimeError("Missing " + marker)
    print(marker, flush=True)


sys.path.insert(0, str(Path.cwd()))
os.environ["PACKING_PASSWORD"] = "Aa1!" + secrets.token_urlsafe(27)
os.environ["PACKING_CI_FIXTURES"] = "1"
session("""
set sc=$system.OBJ.Load("/tmp/packing-desk/Packing.Install.cls","ck")
if $system.Status.IsOK(sc) do ##class(Packing.Install).Run()
""", "PACKING_INSTALL_OK")

from client import request
from weather import ingest

runpy.run_path("install-kpis.py")
suppliers = request("/packing/brief")["suppliers"]
assert len(suppliers) == 6
for row in suppliers:
    name = "PackingOTD" + row["code"].replace("-", "")
    value = float(request("/api/SC/scbi/v1/kpi/values/" + name)["values"][0]["value"])
    assert name in {"PackingOTDSUP000" + str(n) for n in range(1, 7)}
    assert abs(value - 100 * row["onTime"] / row["due"]) < .11
    session('set ^PackingCloud("' + name + '")=' + repr(value) + ' write !,"KPI_OK",!', "KPI_OK")

assert ingest(True)["issue"] == "PACK-RH-DEMO-202612111200"
session("""
set sc=$system.OBJ.Load("/opt/packing/Packing.Public.cls","ck")
if $system.Status.IsError(sc) halt
zn "%SYS"
set sc=##class(Security.Roles).Create("PackingVisitor","Read the isolated sample database","%DB_SC:R","")
if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt
set p("AutheEnabled")=64,p("MatchRoles")=":PackingVisitor",p("DispatchClass")="Packing.Public",p("UseCookies")=0
set sc=##class(Security.Applications).Modify("/packing",.p)
if $system.Status.IsError(sc) do $system.Status.DisplayError(sc) halt
set sc=##class(Security.Applications).Get("/packing",.a)
if (a("DispatchClass")="Packing.Public")&&(a("AutheEnabled")=64)&&(a("MatchRoles")=":PackingVisitor") write !,"VISITOR_CONFIG_OK",!
""", "VISITOR_CONFIG_OK")
session("""
set good=1
for table="Packing.Receipt","Packing.Observation","SC_Data.ProductInventory","SC_Data.Issue","Ens.MessageHeader" { set q=##class(%SQL.Statement).%ExecDirect(,"GRANT SELECT ON "_table_" TO PackingVisitor") if q.%SQLCODE'=0 { set good=0 } }
if good write !,"VISITOR_READ_OK",!
""", "VISITOR_READ_OK")
