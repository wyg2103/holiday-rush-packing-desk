/// Installed only in the disposable benchmark database. No arguments or variable values are collected.
Class Packing.KpiWaitSample
{
ClassMethod Capture()
{
    new $namespace
    set $namespace="%SYS"
    set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT Pid,State,Routine FROM %SYS.ProcessQuery WHERE NameSpace='SC'")
    if rs.%SQLCODE<0 { throw ##class(%Exception.General).%New("Cannot enumerate SC processes") }
    while rs.%Next() {
        set state=rs.%Get("State"),pid=rs.%Get("Pid"),routine=rs.%Get("Routine")
        // Sleeping/blocked requests can delegate work to a BI worker in the same namespace.
        if (state["HANG")||(state["LOCK")||(state["EVT")||(state["SEM")||(routine["DeepSee")||(routine["KPI") {
            write !,"KPI_STATE|",pid,"|",state,"|",routine,"|",$ztimestamp,!
            set idx=##class(%SYS.ProcessQuery).ExamStackByPid(pid,0,1)
            if (idx?1.N)&&($data(^mtemp(idx,"*STACK"))) {
                try {
                    for level=1:1:^mtemp(idx,"*STACK") {
                        set line=$get(^mtemp(idx,"*STACK",level,"L"))
                        // Only emit a label+offset^routine, never the source line or its arguments.
                        set match=##class(%Regex.Matcher).%New("([%A-Za-z0-9]*[+]?[0-9]*\^[%A-Za-z][%A-Za-z0-9.]*)",line)
                        if match.Locate() {
                            set op="other",code=$zstrip($piece($get(^mtemp(idx,"*STACK",level,"S")),"~",2),"<W")
                            set wait=##class(%Regex.Matcher).%New("(?i)^(HANG|H|LOCK|L|READ|R)(?=[ :])",code)
                            if wait.Locate() { set op=$zconvert(wait.Group(1),"U") }
                            write !,"KPI_FRAME|",pid,"|",level,"|",match.Group(1),"|",op,!
                        }
                    }
                } catch err {
                    kill ^mtemp(idx)
                    throw err
                }
                kill ^mtemp(idx)
            }
        }
    }
    write !,"KPI_SAMPLE_END",!
}
}
