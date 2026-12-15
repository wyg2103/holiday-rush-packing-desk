/// Read-only summary of the current interoperability namespace.
Class HolidayRush.Interfaces Extends %RegisteredObject
{
/// Count a request and its linked response once. Never read message bodies or export status text.
ClassMethod MessageSummary() As %DynamicObject
{
    set report={"limit":1000,"targets":[]}
    set sql="SELECT TOP "_report.limit_" q.ID, q.TargetConfigName, q.IsError, q.ErrorStatus, a.IsError, a.ErrorStatus "
    set sql=sql_"FROM Ens.MessageHeader q LEFT JOIN Ens.MessageHeader a ON a.ID=q.CorrespondingMessageId AND a.Type=2 "
    set sql=sql_"WHERE q.Type=1 ORDER BY q.ID DESC"
    set rows=##class(%SQL.Statement).%ExecDirect(,sql)
    while rows.%Next() {
        set name=rows.%GetData(2),key="host:"_name
        if '$data(targets(key)) {
            set host={"requests":0,"errors":[]}
            do host.%Set("name",name,"string")
            set targets(key)=host
            do report.targets.%Push(host)
        }
        set host=targets(key),host.requests=host.requests+1
        if '(rows.%GetData(3)||rows.%GetData(5)) { continue }
        // Prefer the request's first code, then the reply's. A flag can have no usable code.
        set code=""
        for col=3,5 {
            if rows.%GetData(col) {
                set status=rows.%GetData(col+1)
                if $length(status) { set code=$piece($system.Status.GetErrorCodes(status),",",1) }
            }
            quit:code'=""
        }
        if code="" { set code="Unclassified" }
        if '$data(groups(key,code)) {
            set group={"count":0}
            do group.%Set("code",code,"string")
            set group.latestRequestId=+rows.%GetData(1),groups(key,code)=group
            do host.errors.%Push(group)
        }
        set group=groups(key,code),group.count=group.count+1
    }
    if rows.%SQLCODE<0 { throw ##class(%Exception.General).%New("Could not read SC message headers") }
    quit report
}
}
