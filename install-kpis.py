from client import request

path = "/api/SC/scbi/v1/kpi/definitions"
existing = {row["name"] for row in request(path)}
def save(definition):
    name = definition["name"]
    if name in existing:
        request(path + "/" + name, definition, "PUT")
    else:
        request(path, definition, "POST")
    assert request(path + "/" + name)["name"] == name
    print("Registered", name)

for supplier in request("/packing/brief")["suppliers"]:
    code = supplier["code"]
    name = "PackingOTD" + code.replace("-", "")
    definition = dict(name=name, label="On-time delivery · " + supplier["name"], status="Active",
                      type="DeepSee", deepseeKpiSpec=dict(namespace="SC", cube="PackingReceipts",
                      kpiMeasure="OnTimePercent", valueType="raw",
                      kpiConditions=[f"[Supplier].[H1].[Code].&[{code}]"]))
    save(definition)

save(dict(name="PackingHumidityPeak", label="Peak observed outdoor RH (%)", status="Active", type="DeepSee",
          deepseeKpiSpec=dict(namespace="SC", cube="PackingWeather", kpiMeasure="PeakHumidity", valueType="raw",
                              kpiConditions=["[Site].[H1].[Code].&[LOC-WARE-001]"])))
