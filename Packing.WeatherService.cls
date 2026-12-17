Class Packing.WeatherService Extends Ens.BusinessService
{
Parameter ADAPTER = "Ens.InboundAdapter";

Method OnProcessInput(input As %RegisteredObject, Output output As %RegisteredObject) As %Status
{
    set ..%WaitForNextCallInterval=1
    set outcome="store",saved="",trace=""
    try {
        set poll=##class(%DynamicObject).%FromJSON(..Fetch(^PackingDesk("warehouse"),^PackingDesk("pollStats")))
        set inputBody=poll.body,trace=poll.trace.%ToJSON()
        if inputBody="deferred" {
            set outcome="deferred",sc=$$$OK
        } elseif $extract(inputBody)'="{" {
            set outcome=inputBody
            set sc=$$$ERROR($$$GeneralError,"Weather poll failed: "_outcome)
        } else {
            set message=##class(Ens.StringContainer).%New()
            set message.StringValue=inputBody
            set sc=..SendRequestSync("Packing.WeatherOperation",message,.output)
            $$$ThrowOnError(sc)
            set response=##class(%DynamicObject).%FromJSON(output.StringValue)
            if response.%IsDefined("error") {
                if response.error'="weather_busy" { set outcome="invalid" }
                set sc=$$$ERROR($$$GeneralError,response.error)
            } else {
                set saved=output.StringValue,outcome="success"
                set ^PackingDesk("lastAutomaticReceipt")=saved
            }
        }
    } catch error {
        set sc=error.AsStatus()
    }
    do ..Record(outcome,saved,trace)
    quit sc
}

/// The local envelope includes escaped JSON. Only the original 8192-character body reaches SCO.
ClassMethod Fetch(site As %String, stats As %String(MAXLEN = 32767)) As %String(MAXLEN = 32767) [ Language = python ]
{
    import json
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    from weather import scheduled_input
    return json.dumps(scheduled_input(json.loads(site), json.loads(stats).get("retryNotBefore")))
}

ClassMethod Record(outcome As %String, saved As %String, trace As %String = "") [ Language = python ]
{
    import json
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    from desk import record_poll
    record_poll(outcome, saved, json.loads(trace) if trace else {})
}
}
