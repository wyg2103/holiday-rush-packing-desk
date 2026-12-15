Include Ensemble

Class Packing.Install
{
/// Disable autostart for the two app hosts on the upcoming container restart.
/// Updating a running host here can time out while its weather request is in flight.
ClassMethod PrepareRestart()
{
    try {
        if $data(^PackingDesk("day")) {
            set sc=##class(Ens.Director).GetProductionStatus(.active,.state)
            $$$ThrowOnError(sc)
            if active="" { set active=##class(Ens.Director).GetActiveProductionName() }
            if active'="" {
                set prod=##class(Ens.Config.Production).%OpenId(active)
                if '$isobject(prod) { throw ##class(%Exception.General).%New("Cannot read active SC production") }
                for host="Packing.WeatherService","Packing.WeatherOperation" {
                    set item=prod.FindItemByConfigName(host)
                    if $isobject(item) {
                        if item.ClassName'=host { throw ##class(%Exception.General).%New("Weather host name already in use: "_host) }
                        if item.Enabled { set pause(host)=1 }
                    }
                }
                set prod="",item=""
                for host="Packing.WeatherService","Packing.WeatherOperation" {
                    if $data(pause(host)) {
                        set sc=##class(Ens.Director).EnableConfigItem(host,0,0)
                        $$$ThrowOnError(sc)
                    }
                }
            }
        }
        write !,"PACKING_RESTART_READY",!
    } catch err {
        write !,"INSTALL ERROR: ",err.DisplayString(),!
    }
}

ClassMethod Run()
{
    try {
        for file="Packing.Receipt","Packing.ReceiptCube","Packing.Observation","Packing.WeatherCube","Packing.DispatchFact","Packing.DispatchCube","Packing.StockFact","Packing.StockCube","HolidayRush.Interfaces","Packing.API","Packing.WeatherOperation","Packing.WeatherService","Packing.Dashboard" {
            set sc=$system.OBJ.Load("/tmp/packing-desk/"_file_".cls","ck")
            $$$ThrowOnError(sc)
        }
        // Backfill observations already present in an installation from an earlier release.
        set sc=##class(Packing.Observation).%BuildIndices($listbuild("LatestReading"),1,1)
        $$$ThrowOnError(sc)
        set sc=..BuildRecentIssueIndex()
        $$$ThrowOnError(sc)
        if '$data(^PackingDesk("pollStats")) { set ^PackingDesk("pollStats")="{}" }
        do ##class(Packing.API).Seed()
        for cube="PackingReceipts","PackingWeather","PackingDispatch","PackingStock" {
            set sc=##class(%DeepSee.Utils).%BuildCube(cube)
            $$$ThrowOnError(sc)
        }
        if $system.Util.GetEnviron("PACKING_CI_FIXTURES")'="1" {
            set sc=..StartWeather()
            $$$ThrowOnError(sc)
        }
        new $namespace
        set $namespace="%SYS"
        if '$data(^PackingDeskInstalled) {
            set demo("Password")=$system.Util.GetEnviron("PACKING_PASSWORD"),demo("ChangePassword")=0
            if demo("Password")="" { throw ##class(%Exception.General).%New("Missing local demo password") }
            set sc=##class(Security.Users).Modify("SuperUser",.demo)
            $$$ThrowOnError(sc)
            set ^PackingDeskInstalled=1
        }
        set props("NameSpace")="SC",props("DispatchClass")="Packing.API",props("AutheEnabled")=32,props("Enabled")=1
        if '##class(Security.Applications).Exists("/packing") {
            set sc=##class(Security.Applications).Create("/packing",.props)
            $$$ThrowOnError(sc)
        }
        set analytics("DeepSeeEnabled")=1
        set sc=##class(Security.Applications).Modify("/csp/sc",.analytics)
        $$$ThrowOnError(sc)
        write !,"PACKING_INSTALL_OK",!
    } catch err {
        write !,"INSTALL ERROR: ",err.DisplayString(),!
    }
}

/// SC.Data is SCO's customization layer. Add one index without replacing the site's class definition.
ClassMethod BuildRecentIssueIndex() As %Status
{
    set class="SC.Data.Issue",name="PackingDeskRecent",fields="impactedObjectId,recordCreatedTime,uid"
    set key=class_"||"_name
    try {
        set owner=##class(%Dictionary.ClassDefinition).%OpenId(class,4,.sc)
        $$$ThrowOnError(sc)
        set definition=##class(%Dictionary.IndexDefinition).%OpenId(key)
        if '$isobject(definition) {
            if ##class(%Dictionary.CompiledIndex).%ExistsId(key) {
                throw ##class(%Exception.General).%New("PackingDeskRecent collides with an inherited index")
            }
            set definition=##class(%Dictionary.IndexDefinition).%New()
            set definition.Name=name,definition.Properties=fields
            do owner.Indices.Insert(definition)
            set sc=owner.%Save()
            $$$ThrowOnError(sc)
        } elseif $translate(definition.Properties," ")'=fields {
            throw ##class(%Exception.General).%New("Existing PackingDeskRecent index has different columns")
        }
        set owner="",definition=""
        if '##class(%Dictionary.CompiledIndex).%ExistsId(key) {
            set sc=$system.OBJ.Compile(class,"ck")
            $$$ThrowOnError(sc)
        }
        // A prior install may have compiled the definition without finishing the backfill.
        set sc=##class(SC.Data.Issue).%BuildIndices($listbuild(name),1,1)
    } catch err {
        set sc=err.AsStatus()
    }
    quit sc
}

ClassMethod StartWeather() As %Status
{
    try {
        set sc=##class(Ens.Director).GetProductionStatus(.name,.state)
        $$$ThrowOnError(sc)
        if (state'=$$$eProductionStateRunning)&&(state'=$$$eProductionStateStopped) {
            throw ##class(%Exception.General).%New("Cannot configure weather while the production is suspended or troubled")
        }
        if name="" { set name=##class(Ens.Director).GetActiveProductionName() }
        if name="" { set name="Packing.WeatherProduction" }
        if (name="Packing.WeatherProduction")&&('##class(%Dictionary.CompiledClass).%ExistsId(name)) {
            set sc=$system.OBJ.Load("/tmp/packing-desk/Packing.WeatherProduction.cls","ck")
            $$$ThrowOnError(sc)
        }
        set prod=##class(Ens.Config.Production).%OpenId(name)
        if '$isobject(prod) { throw ##class(%Exception.General).%New("Cannot open SC production "_name) }
        for host="Packing.WeatherOperation","Packing.WeatherService" {
            set item=prod.FindItemByConfigName(host)
            if '$isobject(item) {
                set item=##class(Ens.Config.Item).%New()
                set item.Name=host,item.ClassName=host,item.PoolSize=1
                if host="Packing.WeatherService" {
                    set interval=##class(Ens.Config.Setting).%New()
                    set interval.Target="Adapter",interval.Name="CallInterval",interval.Value=900
                    do item.Settings.Insert(interval)
                }
                set item.Enabled=1
                do prod.Items.Insert(item)
            } else {
                if item.ClassName'=host { throw ##class(%Exception.General).%New("Weather host name already in use: "_host) }
                if 'item.Enabled { set enable(host)=1 }
            }
        }
        set sc=prod.%Save()
        $$$ThrowOnError(sc)
        set prod="",item=""
        // Saving a production does not reliably persist changes to both existing children.
        for host="Packing.WeatherOperation","Packing.WeatherService" {
            if $data(enable(host)) {
                set sc=##class(Ens.Director).EnableConfigItem(host,1,0)
                $$$ThrowOnError(sc)
            }
        }
        if state=$$$eProductionStateRunning {
            set sc=##class(Ens.Director).UpdateProduction()
        } else {
            set sc=##class(Ens.Director).StartProduction(name)
        }
        $$$ThrowOnError(sc)
        if name="Packing.WeatherProduction" {
            set sc=##class(Ens.Director).SetAutoStart(name)
            $$$ThrowOnError(sc)
        }
    } catch error {
        set sc=error.AsStatus()
    }
    quit sc
}
}
