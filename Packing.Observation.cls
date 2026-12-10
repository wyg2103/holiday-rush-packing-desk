Class Packing.Observation Extends %Persistent
{
Parameter DSTIME = "AUTO";

Property EventKey As %String;
Index Event On EventKey [ Unique ];
Property Site As %String;
Property SourceName As %String;
Property Observed As %String;
Index LatestReading On (Site, SourceName, Observed);
Property Humidity As %Numeric(SCALE = 2);
Property IssueUid As %String;
}
