Include Ensemble

/// Visitor entry point for an isolated contest sample. No writes or portal routes.
Class Packing.Public Extends %CSP.REST
{
XData UrlMap
{
<Routes>
  <Route Url="/" Method="GET" Call="Home"/>
  <Route Url="/:action" Method="GET" Call="View"/>
  <Route Url="/:action/:item" Method="GET" Call="View"/>
</Routes>
}

ClassMethod Start() As %Status
{
    if '$data(^PackingDesk("day")) { quit $$$ERROR($$$GeneralError,"Missing contest sample") }
    set sc=##class(Ens.Director).GetProductionStatus(.name,.state)
    quit:$$$ISERR(sc) sc
    if state=$$$eProductionStateRunning {
        set prod=##class(Ens.Config.Production).%OpenId(name)
        if $isobject(prod) {
            set svc=prod.FindItemByConfigName("Packing.WeatherService"),op=prod.FindItemByConfigName("Packing.WeatherOperation")
            if $isobject(svc)&&$isobject(op)&&svc.Enabled&&op.Enabled { quit $$$OK }
        }
    }
    quit ##class(Packing.Install).StartWeather()
}

ClassMethod Home() As %Status
{
    quit ##class(Packing.API).Home()
}

ClassMethod View(action As %String, item As %String = "") As %Status
{
    try {
        set sc=..ReadView(action,item)
    } catch problem {
        set %response.Status="503 Service Unavailable",%response.ContentType="application/json"
        write "{""error"":""sample_unavailable""}"
        set sc=$$$OK
    }
    quit sc
}

ClassMethod ReadView(action As %String, item As %String) As %Status [ Private ]
{
    set fields=$case(action,"brief":"shipDate","plan":"shipDate,scenario,protect","lots":"shipDate","holds":"shipDate","alerts":"after",:"")
    set key="",valid=1
    for {
        set key=$order(%request.Data(key))
        quit:key=""
        set limit=$select(key="protect":591,1:96)
        if ('$listfind($listfromstring(fields),key))||($data(%request.Data(key,2)))||($length($get(%request.Data(key,1)))>limit) { set valid=0 }
    }
    if 'valid { quit ##class(Packing.API).Result("{""error"":""invalid_query""}") }
    if action="mark" { quit ##class(Packing.API).Mark() }
    if action="style" { quit ##class(Packing.API).Styles() }
    if action="script" { quit ##class(Packing.API).Script() }
    if action="brief" { quit ##class(Packing.API).Brief() }
    if action="plan" { quit ##class(Packing.API).Plan() }
    if action="alerts" { quit ##class(Packing.API).Alerts() }
    if action="readings" { quit ##class(Packing.API).Readings() }
    if action="interfaces" { quit ##class(Packing.API).Interfaces() }
    if action="lots" { quit ##class(Packing.API).Lot(item) }
    if action="holds" { quit ##class(Packing.API).Holds(item) }
    if action="kpi" {
        if item="PackingHumidityPeak" {
            set q=##class(%SQL.Statement).%ExecDirect(,"SELECT MAX(Humidity) FROM Packing.Observation WHERE Site='LOC-WARE-001' AND SourceName='Open-Meteo'")
            set value=""
            if q.%Next() { set value=q.%GetData(1) }
        } else {
            set value=$get(^PackingCloud(item))
        }
        set result={"values":[]}
        if value'="" { do result.values.%Push({"value":(+value)}) }
        quit ##class(Packing.API).Result(result.%ToJSON())
    }
    if action="issues" {
        set q=##class(%SQL.Statement).%ExecDirect(,"SELECT uid,status,description FROM SC_Data.Issue WHERE impactedObjectId='LOC-WARE-001' AND uid LIKE 'PACK-RH-%' AND uid=?",item)
        if q.%Next() {
            set row={"id":(q.%GetData(1)),"status":(q.%GetData(2)),"description":(q.%GetData(3))}
            quit ##class(Packing.API).Result(row.%ToJSON())
        }
    }
    set %response.Status="404 Not Found",%response.ContentType="application/json"
    write "{""error"":""not_found""}"
    quit $$$OK
}
}
