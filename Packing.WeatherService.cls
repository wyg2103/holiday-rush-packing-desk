Class Packing.WeatherService Extends Ens.BusinessService
{
Parameter ADAPTER = "Ens.InboundAdapter";

Method OnProcessInput(input As %RegisteredObject, Output output As %RegisteredObject) As %Status
{
    set ..%WaitForNextCallInterval=1
    set outcome="store",saved=""
    try {
        set inputBody=..Fetch(^PackingDesk("warehouse"))
        if $extract(inputBody)'="{" {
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
    do ..Record(outcome,saved)
    quit sc
}

ClassMethod Fetch(site As %String) As %String(MAXLEN = 8192) [ Language = python ]
{
    import json
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    from weather import automatic_input
    return automatic_input(json.loads(site))
}

ClassMethod Record(outcome As %String, saved As %String) [ Language = python ]
{
    import sys
    if "/tmp/packing-desk" not in sys.path:
        sys.path.insert(0, "/tmp/packing-desk")
    from desk import record_poll
    record_poll(outcome, saved)
}
}
