Class Packing.Install
{
ClassMethod Run()
{
    try {
        for file="Packing.Receipt","Packing.ReceiptCube","Packing.Observation","Packing.WeatherCube","Packing.API" {
            set sc=$system.OBJ.Load("/tmp/packing-desk/"_file_".cls","ck")
            $$$ThrowOnError(sc)
        }
        do ##class(Packing.API).Seed()
        set sc=##class(%DeepSee.Utils).%BuildCube("PackingReceipts")
        $$$ThrowOnError(sc)
        set sc=##class(%DeepSee.Utils).%BuildCube("PackingWeather")
        $$$ThrowOnError(sc)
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
        write !,"PACKING_INSTALL_OK",!
    } catch err {
        write !,"INSTALL ERROR: ",err.DisplayString(),!
    }
}
}
