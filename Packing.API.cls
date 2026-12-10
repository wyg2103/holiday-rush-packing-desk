Class Packing.API Extends %CSP.REST
{
XData UrlMap
{
<Routes>
  <Route Url="/" Method="GET" Call="Home"/>
  <Route Url="/warehouse" Method="GET" Call="Warehouse"/>
  <Route Url="/brief" Method="GET" Call="Brief"/>
  <Route Url="/lots/:item" Method="GET" Call="Lot"/>
  <Route Url="/holds/:item" Method="GET" Call="Holds"/>
  <Route Url="/weather" Method="POST" Call="Weather"/>
</Routes>
}

ClassMethod Home() As %Status
{
    set %response.ContentType="text/html",%response.CharSet="utf-8"
    set stream=##class(%Stream.FileCharacter).%New()
    set sc=stream.LinkToFile("/tmp/packing-desk/dashboard.html")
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
    set %response.ContentType="application/json"
    write ..Dispatch("brief","","")
    quit $$$OK
}

ClassMethod Lot(item As %String) As %Status
{
    set %response.ContentType="application/json"
    set result=..Dispatch("lot",item,$get(%request.Data("shipDate",1),^PackingDesk("day")))
    set data=##class(%DynamicObject).%FromJSON(result)
    if data.%IsDefined("error") { set %response.Status=$select(data.error="no_eligible_lot":"404 Not Found",1:"400 Bad Request") }
    write result
    quit $$$OK
}

ClassMethod Holds(item As %String) As %Status
{
    set %response.ContentType="application/json"
    write ..Dispatch("holds",item,"")
    quit $$$OK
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
