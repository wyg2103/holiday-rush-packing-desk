Class Packing.StockCube Extends %DeepSee.CubeDefinition [ DependsOn = Packing.StockFact ]
{
XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube xmlns="http://www.intersystems.com/deepsee" name="PackingStock" sourceClass="Packing.StockFact">
  <dimension name="ShelfLife" type="data"><hierarchy name="H1"><level name="Name" sourceProperty="StockBand"/></hierarchy></dimension>
  <measure name="Lots" sourceExpression="1" aggregate="COUNT" type="number"/>
  <measure name="Units" sourceProperty="Units" aggregate="SUM" type="number"/>
</cube>
}
}
