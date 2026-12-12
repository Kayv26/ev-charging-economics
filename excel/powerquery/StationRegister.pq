// Master data maintained on the Station_Register sheet (one row per raw spelling of a station)
let
    Source = Excel.CurrentWorkbook(){[Name = "tblStationRegister"]}[Content],
    Typed = Table.TransformColumnTypes(Source, {{"raw_station_name", type text}, {"station_key", type text},
        {"site_key", type text}, {"is_public", Int64.Type}})
in
    Table.SelectColumns(Typed, {"raw_station_name", "station_key", "site_key", "is_public"})
