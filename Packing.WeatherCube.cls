Class Packing.WeatherCube Extends %DeepSee.CubeDefinition [ DependsOn = Packing.Observation ]
{
XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube xmlns="http://www.intersystems.com/deepsee" name="PackingWeather" sourceClass="Packing.Observation">
  <dimension name="Site" type="data"><hierarchy name="H1"><level name="Code" sourceProperty="Site"/></hierarchy></dimension>
  <dimension name="Source" type="data"><hierarchy name="H1"><level name="Name" sourceProperty="SourceName"/></hierarchy></dimension>
  <measure name="PeakHumidity" sourceProperty="Humidity" aggregate="MAX" type="number"/>
</cube>
}
}
