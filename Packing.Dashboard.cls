Class Packing.Dashboard Extends %DeepSee.UserLibrary.Container
{
XData Contents [ XMLNamespace = "http://www.intersystems.com/deepsee/library" ]
{
<items>
  <pivot xmlns="http://www.intersystems.com/deepsee/library" name="Packing Supplier Receipts" cubeName="PackingReceipts" shared="true" public="true" autoExecute="true">
    <rowLevel spec="[Supplier].[H1].[Code].Members" text="Supplier"/>
    <measure spec="[Measures].[OnTimePercent]" text="Full receipt by deadline (%)"/>
    <measure spec="[Measures].[Orders]" text="Due purchase orders"/>
  </pivot>
  <pivot xmlns="http://www.intersystems.com/deepsee/library" name="Packing Humidity" cubeName="PackingWeather" shared="true" public="true" autoExecute="true">
    <rowLevel spec="[Source].[H1].[Name].Members" text="Observation source"/>
    <measure spec="[Measures].[PeakHumidity]" text="Peak outdoor humidity (%)"/>
  </pivot>
  <pivot xmlns="http://www.intersystems.com/deepsee/library" name="Packing Dispatch" cubeName="PackingDispatch" shared="true" public="true" autoExecute="true">
    <rowLevel spec="[Allocation].[H1].[Name].Members" text="Stock only"/>
    <measure spec="[Measures].[Orders]" text="Orders"/>
    <measure spec="[Measures].[Baskets]" text="Baskets"/>
  </pivot>
  <pivot xmlns="http://www.intersystems.com/deepsee/library" name="Packing Stock" cubeName="PackingStock" shared="true" public="true" autoExecute="true">
    <rowLevel spec="[ShelfLife].[H1].[Name].Members" text="Eligibility"/>
    <measure spec="[Measures].[Lots]" text="Lots"/>
    <measure spec="[Measures].[Units]" text="Available units"/>
  </pivot>
  <dashboard xmlns="http://www.intersystems.com/deepsee/library" name="Packing Warehouse" shared="true" public="true" gridRows="4" gridCols="6" snapGrid="true" showTitleBar="true">
    <widget name="Dispatch" type="pivot" subtype="pivot" title="14 Dec • Orders ready from stock" dataSource="Packing Dispatch.pivot" homeRowL="0" homeColL="0" rowSpanL="2" colSpanL="3" showToolbar="true">
      <control name="Plan" action="newWindow" targetProperty="/packing/" location="widget" type="auto" label="Review blockers and simulate a receipt"/>
    </widget>
    <widget name="Stock" type="pivot" subtype="pivot" title="14 Dec • Hold expired and short-dated lots" dataSource="Packing Stock.pivot" homeRowL="0" homeColL="3" rowSpanL="2" colSpanL="3" showToolbar="true">
      <control name="Lots" action="newWindow" targetProperty="/packing/#inventory" location="widget" type="auto" label="Find the next usable lot or inspect held stock"/>
    </widget>
    <widget name="Suppliers" type="pivot" subtype="pivot" title="11 Dec • Supplier history by requested day" dataSource="Packing Supplier Receipts.pivot" homeRowL="2" homeColL="0" rowSpanL="2" colSpanL="3" showToolbar="true">
      <control name="History" action="newWindow" targetProperty="/packing/#suppliers" location="widget" type="auto" label="Compare split deliveries and missing units"/>
    </widget>
    <widget name="Humidity" type="pivot" subtype="pivot" title="Inspect receiving doors at 75% outdoor RH" dataSource="Packing Humidity.pivot" homeRowL="2" homeColL="3" rowSpanL="2" colSpanL="3" showToolbar="true">
      <control name="PackingDesk" action="newWindow" targetProperty="/packing/#humidity" location="widget" type="auto" label="RH and issues • Open-Meteo (CC BY 4.0)"/>
      <control name="Interfaces" action="newWindow" targetProperty="/packing/#interfaces" location="widget" type="auto" label="Message errors"/>
    </widget>
  </dashboard>
</items>
}
}
