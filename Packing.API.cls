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
  <Route Url="/decisions" Method="GET" Call="Decisions"/>
  <Route Url="/decisions/:id" Method="GET" Call="Decision"/>
  <Route Url="/decisions" Method="POST" Call="ChangeDecision"/>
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
    set protect=$get(%request.Data("protect",1))
    if $data(%request.Data("protect")) {
        // Up to 16 full order IDs and 15 commas fit the public gateway's request line.
        if (protect="")||($length(protect)>591)||($data(%request.Data("protect",2)))||($data(%request.Data("shipDate",2)))||($data(%request.Data("scenario",2))) {
            quit ..Result("{""error"":""invalid_protection""}")
        }
    }
    quit ..Result(..Dispatch("plan",$get(%request.Data("scenario",1),"stock"),day,protect))
}

ClassMethod Decisions() As %Status
{
    quit ..DecisionReply("list","")
}

ClassMethod Decision(id As %String) As %Status
{
    quit ..DecisionReply("get",id)
}

ClassMethod ChangeDecision() As %Status
{
    if ($get(%request.CgiEnvs("HTTP_X_PACKING_ACTION"))'="decision") {
        set %response.Status="403 Forbidden"
        quit $$$OK
    }
    set body=%request.Content.Read(8193)
    if ($length(body)>8192)||('%request.Content.AtEnd) {
        set %response.Status="413 Payload Too Large"
        quit $$$OK
    }
    quit ..DecisionReply("change",body)
}

ClassMethod DecisionReply(operation As %String, value As %String(MAXLEN = 8192)) As %Status [ Private ]
{
    set %response.ContentType="application/json"
    do %response.SetHeader("Cache-Control","no-store")
    // Only the authenticated local installer account may use the sample log.
    if $zconvert($username,"U")'="SUPERUSER" {
        set %response.Status="403 Forbidden"
        write "{""error"":""forbidden""}"
        quit $$$OK
    }
    // One warehouse. Readers must see the task set, summary and audit event together.
    lock +^PackingDecisionLock:5
    if '$test {
        set %response.Status="503 Service Unavailable"
        write "{""error"":""decision_busy""}"
        quit $$$OK
    }
    try {
        set result=..DecisionStore(operation,value,$username)
    } catch err {
        lock -^PackingDecisionLock
        throw err
    }
    lock -^PackingDecisionLock
    if $extract(result,1,9)="{""error"":" {
        set data=##class(%DynamicObject).%FromJSON(result)
        set %response.Status=$select(data.error="not_found":"404 Not Found",data.error["invalid":"400 Bad Request",1:"409 Conflict")
    }
    write result
    quit $$$OK
}

ClassMethod DecisionStore(operation As %String, value As %String(MAXLEN = 8192), actor As %String) As %String(MAXLEN = 3641144) [ Language = python ]
{
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    import decisions
    return decisions.serve(operation, value, actor)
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

ClassMethod MessageSummary() As %DynamicObject
{
    quit ##class(HolidayRush.Interfaces).MessageSummary()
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

ClassMethod Dispatch(action As %String, value As %String, day As %String, protect As %String = "") As %String(MAXLEN = 3641144) [ Language = python ]
{
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    import desk
    return desk.dispatch(action, value, day, protect)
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
