from client import request

path = "/api/SC/scbi/v1/kpi/definitions"
existing = {row["name"] for row in request(path)}
for supplier in request("/packing/brief")["suppliers"]:
    code = supplier["code"]
    name = "PackingOTD" + code.replace("-", "")
    definition = dict(name=name, label="On-time delivery · " + supplier["name"], status="Active",
                      type="DeepSee", deepseeKpiSpec=dict(namespace="SC", cube="PackingReceipts",
                      kpiMeasure="OnTimePercent", valueType="raw",
                      kpiConditions=[f"[Supplier].[H1].[Code].&[{code}]"]))
    if name in existing:
        request(path + "/" + name, definition, "PUT")
    else:
        request(path, definition, "POST")
    assert request(path + "/" + name)["name"] == name
    print("Registered", name)
