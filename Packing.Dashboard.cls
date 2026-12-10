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
  <dashboard xmlns="http://www.intersystems.com/deepsee/library" name="Packing Warehouse" shared="true" public="true" gridRows="4" gridCols="6" snapGrid="true" showTitleBar="true">
    <widget name="Suppliers" type="pivot" subtype="pivot" title="Call suppliers with the lowest on-time rate" dataSource="Packing Supplier Receipts.pivot" homeRowL="0" homeColL="0" rowSpanL="4" colSpanL="3" showToolbar="true"/>
    <widget name="Humidity" type="pivot" subtype="pivot" title="Inspect receiving doors at 75% outdoor RH" dataSource="Packing Humidity.pivot" homeRowL="0" homeColL="3" rowSpanL="4" colSpanL="3" showSidebar="true" sidebarContent="Peak by source. Check current live RH and issue status on the packing desk before acting." showToolbar="true">
      <control name="PackingDesk" action="newWindow" targetProperty="/packing/" location="widget" type="auto" label="Open picks, holds and current alerts"/>
    </widget>
  </dashboard>
</items>
}
}
