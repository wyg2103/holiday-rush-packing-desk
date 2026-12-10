Class Packing.WeatherService Extends Ens.BusinessService
{
Parameter ADAPTER = "Ens.InboundAdapter";

Method OnProcessInput(input As %RegisteredObject, Output output As %RegisteredObject) As %Status
{
    set ..%WaitForNextCallInterval=1
    try {
        set message=##class(Ens.StringContainer).%New()
        set message.StringValue=..Fetch(^PackingDesk("warehouse"))
        set sc=..SendRequestSync("Packing.WeatherOperation",message,.output)
        $$$ThrowOnError(sc)
        set ^PackingDesk("lastAutomaticReceipt")=output.StringValue
    } catch error {
        set sc=error.AsStatus()
    }
    quit sc
}

ClassMethod Fetch(site As %String) As %String(MAXLEN = 8192) [ Language = python ]
{
    import json
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    from weather import fetch_current
    return json.dumps(fetch_current(json.loads(site)), allow_nan=False)
}
}
