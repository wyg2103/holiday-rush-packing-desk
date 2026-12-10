Class Packing.Receipt Extends %Persistent
{
Property OrderId As %String;
Index OrderKey On OrderId [ Unique ];
Property Supplier As %String;
Property SupplierName As %String;
Property DueDay As %String;
Property Score As %Integer;
Property MissingUnits As %Numeric;
Property ReceiptCount As %Integer;
}
