Class Packing.WeatherOperation Extends Ens.BusinessOperation
{
Method Store(input As Ens.StringContainer, Output output As Ens.StringContainer) As %Status
{
    set result=##class(Packing.API).StoreWeather(input.StringValue)
    set receipt=##class(%DynamicObject).%FromJSON(result)
    if receipt.%IsDefined("error") { quit $$$ERROR($$$GeneralError,receipt.error) }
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
