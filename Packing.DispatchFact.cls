Class Packing.DispatchFact Extends %Persistent
{
Property OrderKey As %String;
Index ByOrder On OrderKey [ Unique ];
Property Outcome As %String;
Property Baskets As %Integer;
Property ReadyScore As %Integer;
}
