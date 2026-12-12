Class Packing.API Extends %CSP.REST
{
XData UrlMap
{
<Routes>
  <Route Url="/" Method="GET" Call="Home"/>
  <Route Url="/mark" Method="GET" Call="Mark"/>
  <Route Url="/style" Method="GET" Call="Styles"/>
  <Route Url="/script" Method="GET" Call="Script"/>
  <Route Url="/warehouse" Method="GET" Call="Warehouse"/>
  <Route Url="/brief" Method="GET" Call="Brief"/>
  <Route Url="/plan" Method="GET" Call="Plan"/>
  <Route Url="/alerts" Method="GET" Call="Alerts"/>
  <Route Url="/readings" Method="GET" Call="Readings"/>
  <Route Url="/interfaces" Method="GET" Call="Interfaces"/>
  <Route Url="/lots/:item" Method="GET" Call="Lot"/>
  <Route Url="/holds/:item" Method="GET" Call="Holds"/>
  <Route Url="/weather" Method="POST" Call="Weather"/>
</Routes>
}

ClassMethod Home() As %Status
{
    quit ..Asset("dashboard.html","text/html")
}

ClassMethod Mark() As %Status
{
    quit ..Asset("mark.svg","image/svg+xml")
}

ClassMethod Styles() As %Status
{
    quit ..Asset("desk.css","text/css")
}

ClassMethod Script() As %Status
{
    quit ..Asset("desk.js","text/javascript")
}

ClassMethod Asset(file As %String, mime As %String) As %Status [ Private ]
{
    set %response.ContentType=mime,%response.CharSet="utf-8"
    do %response.SetHeader("Cache-Control","no-cache")
    set stream=##class(%Stream.FileCharacter).%New()
    set sc=stream.LinkToFile("/tmp/packing-desk/"_file)
    quit:$$$ISERR(sc) sc
    set stream.TranslateTable="UTF8"
    do stream.OutputToDevice()
    quit $$$OK
}

ClassMethod Warehouse() As %Status
{
    set %response.ContentType="application/json"
    write ^PackingDesk("warehouse")
    quit $$$OK
}

ClassMethod Brief() As %Status
{
    quit ..Result(..Dispatch("brief","",$get(%request.Data("shipDate",1),^PackingDesk("day"))))
}

ClassMethod Plan() As %Status
{
    set day=$get(%request.Data("shipDate",1),^PackingDesk("defaultDay"))
    quit ..Result(..Dispatch("plan",$get(%request.Data("scenario",1),"stock"),day))
}

ClassMethod Alerts() As %Status
{
    quit ..Result(..Dispatch("alerts",$get(%request.Data("source",1),"live"),$get(%request.Data("after",1))))
}

ClassMethod Readings() As %Status
{
    quit ..Result(..Dispatch("readings","",""))
}

ClassMethod Interfaces() As %Status
{
    set report=..MessageSummary()
    quit ..Result(report.%ToJSON())
}

/// Count a request and its linked response once. Never read message bodies or export status text.
ClassMethod MessageSummary() As %DynamicObject
{
    set report={"limit":1000,"targets":[]}
    set sql="SELECT TOP "_report.limit_" q.ID, q.TargetConfigName, q.IsError, q.ErrorStatus, a.IsError, a.ErrorStatus "
    set sql=sql_"FROM Ens.MessageHeader q LEFT JOIN Ens.MessageHeader a ON a.ID=q.CorrespondingMessageId AND a.Type=2 "
    set sql=sql_"WHERE q.Type=1 ORDER BY q.ID DESC"
    set rows=##class(%SQL.Statement).%ExecDirect(,sql)
    while rows.%Next() {
        set name=rows.%GetData(2),key="host:"_name
        if '$data(targets(key)) {
            set host={"requests":0,"errors":[]}
            do host.%Set("name",name,"string")
            set targets(key)=host
            do report.targets.%Push(host)
        }
        set host=targets(key),host.requests=host.requests+1
        if '(rows.%GetData(3)||rows.%GetData(5)) { continue }
        // Prefer the request's first code, then the reply's. A flag can have no usable code.
        set code=""
        for col=3,5 {
            if rows.%GetData(col) {
                set status=rows.%GetData(col+1)
                if $length(status) { set code=$piece($system.Status.GetErrorCodes(status),",",1) }
            }
            quit:code'=""
        }
        if code="" { set code="Unclassified" }
        if '$data(groups(key,code)) {
            set group={"count":0}
            do group.%Set("code",code,"string")
            set group.latestRequestId=+rows.%GetData(1),groups(key,code)=group
            do host.errors.%Push(group)
        }
        set group=groups(key,code),group.count=group.count+1
    }
    if rows.%SQLCODE<0 { throw ##class(%Exception.General).%New("Could not read SC message headers") }
    quit report
}

ClassMethod Result(result As %String(MAXLEN = 3641144)) As %Status
{
    set %response.ContentType="application/json"
    do %response.SetHeader("Cache-Control","no-store")
    if $extract(result,1)="{" {
        set data=##class(%DynamicObject).%FromJSON(result)
        if data.%IsDefined("error") { set %response.Status=$select(data.error="no_eligible_lot":"404 Not Found",1:"400 Bad Request") }
    }
    write result
    quit $$$OK
}

ClassMethod Lot(item As %String) As %Status
{
    quit ..Result(..Dispatch("lot",item,$get(%request.Data("shipDate",1),^PackingDesk("day"))))
}

ClassMethod Holds(item As %String) As %Status
{
    quit ..Result(..Dispatch("holds",item,$get(%request.Data("shipDate",1),^PackingDesk("day"))))
}

ClassMethod Weather() As %Status
{
    set %response.ContentType="application/json"
    set body=%request.Content.Read(8193)
    if ($length(body)>8192)||('%request.Content.AtEnd) { set %response.Status="413 Payload Too Large" write "{""error"":""payload_too_large""}" quit $$$OK }
    set result=..StoreWeather(body)
    set data=##class(%DynamicObject).%FromJSON(result)
    if data.%IsDefined("error") { set %response.Status=$select(data.error="weather_busy":"503 Service Unavailable",1:"400 Bad Request") }
    write result
    quit $$$OK
}

ClassMethod StoreWeather(body As %String(MAXLEN = 8192)) As %String(MAXLEN = 8192)
{
    lock +^PackingWeatherWrite:5
    if '$test { quit "{""error"":""weather_busy""}" }
    try {
        set result=..Dispatch("weather",body,"")
        set data=##class(%DynamicObject).%FromJSON(result)
        if 'data.%IsDefined("error") {
            // Retry synchronization even for a replay: a prior sync can fail after the observation commits.
            set sc=##class(%DeepSee.Utils).%SynchronizeCube("PackingWeather",0)
            $$$ThrowOnError(sc)
        }
    } catch err {
        lock -^PackingWeatherWrite
        throw err
    }
    lock -^PackingWeatherWrite
    quit result
}

ClassMethod Dispatch(action As %String, value As %String, day As %String) As %String(MAXLEN = 3641144) [ Language = python ]
{
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    import desk
    return desk.dispatch(action, value, day)
}

ClassMethod Seed() [ Language = python ]
{
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    import desk
    desk.seed()
}
}
