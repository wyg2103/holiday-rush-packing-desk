Class Packing.DispatchCube Extends %DeepSee.CubeDefinition [ DependsOn = Packing.DispatchFact ]
{
XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube xmlns="http://www.intersystems.com/deepsee" name="PackingDispatch" sourceClass="Packing.DispatchFact">
  <dimension name="Allocation" type="data"><hierarchy name="H1"><level name="Name" sourceProperty="Outcome"/></hierarchy></dimension>
  <measure name="Orders" sourceExpression="1" aggregate="COUNT" type="number"/>
  <measure name="Baskets" sourceProperty="Baskets" aggregate="SUM" type="number"/>
  <measure name="ReadyPercent" sourceProperty="ReadyScore" aggregate="AVG" type="number"/>
</cube>
}
}
