// Palo Alto: every raw row kept with a dq_status explaining whether it survives cleaning
let
    Folder = Excel.CurrentWorkbook(){[Name = "DataFolder"]}[Content]{0}[Column1],
    Source = Csv.Document(File.Contents(Folder & "\raw\paloalto_sessions.csv"),
        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    NoBom = Table.RenameColumns(Promoted, {{Table.ColumnNames(Promoted){0}, "Station Name"}}),
    DataCols = Table.ColumnNames(NoBom),
    Indexed = Table.AddIndexColumn(NoBom, "source_row", 1, 1, Int64.Type),

    // R1 exact duplicate rows: group on every source column, remember the first row number
    R1Group = Table.Group(Indexed, DataCols, {{"rows", each [source_row], type list},
        {"first_row", each List.Min([source_row]), Int64.Type}}),
    R1Expand = Table.ExpandListColumn(R1Group, "rows"),
    R1 = Table.AddColumn(Table.RenameColumns(R1Expand, {{"rows", "source_row"}}), "r1_dup",
        each [source_row] <> [first_row], type logical),

    // R2 timestamps: 'M/d/yyyy H:mm', except 40 end dates exported as Excel serial numbers
    Starts = Table.AddColumn(R1, "start_ts",
        each DateTime.FromText([Start Date], [Format = "M/d/yyyy H:mm", Culture = "en-US"]), type datetime),
    EndFmt = Table.AddColumn(Starts, "date_format",
        each if Text.Contains([End Date], "/") then "text" else "excel_serial", type text),
    Ends = Table.AddColumn(EndFmt, "end_ts", each
        if [date_format] = "text" then DateTime.FromText([End Date], [Format = "M/d/yyyy H:mm", Culture = "en-US"])
        else #datetime(1899, 12, 30, 0, 0, 0)
             + #duration(0, 0, Number.Round(Number.FromText([End Date], "en-US") * 1440), 0), type datetime),

    // R3 map raw station name -> station_key through the register
    Reg = Table.NestedJoin(Ends, {"Station Name"}, StationRegister, {"raw_station_name"}, "reg", JoinKind.LeftOuter),
    RegX = Table.ExpandTableColumn(Reg, "reg", {"station_key", "site_key", "is_public"}),
    Energy = Table.AddColumn(RegX, "energy_kwh", each Number.FromText([#"Energy (kWh)"], "en-US"), type number),

    // R4 same session recorded under two station names (station, start, end, energy)
    Cand = Table.SelectRows(Energy, each not [r1_dup] and [station_key] <> null),
    R4Group = Table.Group(Cand, {"station_key", "start_ts", "end_ts", "energy_kwh"},
        {{"r4_first", each List.Min([source_row]), Int64.Type}}),
    R4Join = Table.NestedJoin(Energy, {"station_key", "start_ts", "end_ts", "energy_kwh"}, R4Group,
        {"station_key", "start_ts", "end_ts", "energy_kwh"}, "r4", JoinKind.LeftOuter),
    R4 = Table.ExpandTableColumn(R4Join, "r4", {"r4_first"}),

    // R5 durations
    Hours = Table.AddColumn(Table.AddColumn(R4, "total_raw_h", each fxHmsToHours([#"Total Duration (hh:mm:ss)"]), type number),
        "charging_raw_h", each fxHmsToHours([#"Charging Time (hh:mm:ss)"]), type number),

    // R6-R8 validity, evaluated in the same order as the Python reference
    Status = Table.AddColumn(Hours, "dq_status", each
        if [r1_dup] then "R1 duplicate row"
        else if [station_key] = null then "R3 station not in register"
        else if [source_row] <> [r4_first] then "R4 duplicate under second station name"
        else if [charging_raw_h] > [total_raw_h] + 1 / 60 then "R6 charging > plug-in time"
        else if [total_raw_h] > 24 then "R7 plug-in > 24 h"
        else if [total_raw_h] <= 0 or [energy_kwh] < 0 then "R8 invalid duration or energy"
        else "OK", type text),

    Out = Table.AddColumn(Status, "rec", each
        let tot = [total_raw_h], chg = List.Min({[charging_raw_h], tot}), e = [energy_kwh],
            fee = Number.FromText([Fee], "en-US"), zip = Text.Start([Driver Postal Code], 5) in
        [session_id = "PA-" & Text.PadStart(Text.From([source_row]), 6, "0"),
         city_code = "PA",
         user_id = if [User ID] = "" then null else [User ID],
         total_hours = Number.Round(tot, 4),
         charging_hours = Number.Round(chg, 4),
         idle_hours = Number.Round(tot - chg, 4),
         no_charge = if e = 0 then 1 else 0,
         fee_usd = fee,
         fee_flag = if e > 0 and fee > e then "fee_above_1_usd_per_kwh" else null,
         ended_by = if [Ended By] = "" then null else [Ended By],
         driver_zip = if Text.Length(zip) = 5 and Text.Select(zip, {"0".."9"}) = zip then zip else null]),
    Expanded = Table.ExpandRecordColumn(Out, "rec", {"session_id", "city_code", "user_id", "total_hours",
        "charging_hours", "idle_hours", "no_charge", "fee_usd", "fee_flag", "ended_by", "driver_zip"}),
    Final = Table.RenameColumns(Expanded, {{"Station Name", "raw_station_name"}})
in
    Table.SelectColumns(Final, SessionColumns)
