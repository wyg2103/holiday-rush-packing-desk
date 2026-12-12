Class Packing.WeatherOperation Extends Ens.BusinessOperation
{
Method Store(input As Ens.StringContainer, Output output As Ens.StringContainer) As %Status
{
    set result=##class(Packing.API).StoreWeather(input.StringValue)
    // Return the structured rejection to the service so it can report the cause.
    set output=##class(Ens.StringContainer).%New()
    set output.StringValue=result
    quit $$$OK
}

XData MessageMap
{
<MapItems>
  <MapItem MessageType="Ens.StringContainer"><Method>Store</Method></MapItem>
</MapItems>
}
}
