Class Packing.ReceiptCube Extends %DeepSee.CubeDefinition [ DependsOn = Packing.Receipt ]
{
XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube xmlns="http://www.intersystems.com/deepsee" name="PackingReceipts" sourceClass="Packing.Receipt">
  <dimension name="Supplier" type="data"><hierarchy name="H1"><level name="Code" sourceProperty="Supplier" /></hierarchy></dimension>
  <measure name="OnTimePercent" sourceProperty="Score" aggregate="AVG" type="number"/>
  <measure name="Orders" sourceExpression="1" aggregate="COUNT" type="number"/>
</cube>
}
}
