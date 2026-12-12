from client import request
from urllib.error import HTTPError

path = "/api/SC/scbi/v1/kpi/definitions"


def save(definition):
    name = definition["name"]
    resource = path + "/" + name
    try:
        current = request(resource)
    except HTTPError as err:
        if err.code != 404:
            raise
        current = None
    if current is None:
        request(path, definition, "POST")
    elif current.get("name") == name:
        request(resource, definition, "PUT")
    else:
        raise RuntimeError(f"SCO could not read {name}: {current}")
    assert request(resource)["name"] == name
    print("Registered", name)

for supplier in request("/packing/brief")["suppliers"]:
    code = supplier["code"]
    name = "PackingOTD" + code.replace("-", "")
    definition = dict(name=name, label="On-time delivery · " + supplier["name"], status="Active",
                      type="DeepSee", deepseeKpiSpec=dict(namespace="SC", cube="PackingReceipts",
                      kpiMeasure="OnTimePercent", valueType="raw",
                      kpiConditions=[f"[Supplier].[H1].[Code].&[{code}]"]))
    save(definition)

save(dict(name="PackingHumidityPeak", label="Peak live outdoor RH (%)", status="Active", type="DeepSee",
          deepseeKpiSpec=dict(namespace="SC", cube="PackingWeather", kpiMeasure="PeakHumidity", valueType="raw",
                              kpiConditions=["[Site].[H1].[Code].&[LOC-WARE-001]",
                                             "[Source].[H1].[Name].&[Open-Meteo]"])))

save(dict(name="PackingReady", label="Monday orders ready (%) · Dec 14, stock only", status="Active",
          type="DeepSee", deepseeKpiSpec=dict(namespace="SC", cube="PackingDispatch",
                                             kpiMeasure="ReadyPercent", valueType="raw", kpiConditions=[])))
save(dict(name="PackingShortDated", label="Monday short dated units · excludes expired", status="Active",
          type="DeepSee", deepseeKpiSpec=dict(namespace="SC", cube="PackingStock",
                                             kpiMeasure="Units", valueType="raw",
                                             kpiConditions=["[ShelfLife].[H1].[Name].&[Short dated]"])))
