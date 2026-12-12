Class Packing.StockFact Extends %Persistent
{
Property InventoryKey As %String;
Index ByInventory On InventoryKey [ Unique ];
Property StockBand As %String;
Property Units As %Numeric;
}
