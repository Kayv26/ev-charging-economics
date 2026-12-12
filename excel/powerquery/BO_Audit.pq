// Boulder: same rules; this file has no fee, user, or ended-by fields
let
    Folder = Excel.CurrentWorkbook(){[Name = "DataFolder"]}[Content]{0}[Column1],
    Source = Csv.Document(File.Contents(Folder & "\raw\boulder_sessions.csv"),
        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    NoBom = Table.RenameColumns(Promoted, {{Table.ColumnNames(Promoted){0}, "Station_Name"}}),
    // R1 ignores the two record-id columns: every session before June 2023 was published twice
    DataCols = List.Select(Table.ColumnNames(NoBom), each not Text.StartsWith(Text.Lower(_), "objectid")),
    Indexed = Table.AddIndexColumn(NoBom, "source_row", 1, 1, Int64.Type),
    R1Group = Table.Group(Indexed, DataCols, {{"rows", each [source_row], type list},
        {"first_row", each List.Min([source_row]), Int64.Type}}),
    R1Expand = Table.ExpandListColumn(R1Group, "rows"),
    R1 = Table.AddColumn(Table.RenameColumns(R1Expand, {{"rows", "source_row"}}), "r1_dup",
        each [source_row] <> [first_row], type logical),

    // R2 two text formats: 'M/d/yyyy H:mm' (to May 2023) and ISO 'yyyy-MM-dd HH:mm:ss' (from June 2023)
    Fmt = Table.AddColumn(R1, "date_format",
        each if [End_Date___Time] = "" then "missing_end"
        else if Text.Contains([Start_Date___Time], "/") then "text" else "iso", type text),
    Parse = (t as text) as datetime =>
        if Text.Contains(t, "/") then DateTime.FromText(t, [Format = "M/d/yyyy H:mm", Culture = "en-US"])
        else DateTime.FromText(t, [Format = "yyyy-MM-dd HH:mm:ss", Culture = "en-US"]),
    Starts = Table.AddColumn(Fmt, "start_ts", each Parse([Start_Date___Time]), type datetime),
    // R2b 4 rows have no end timestamp: recovered exactly as start + plug-in duration
    Ends = Table.AddColumn(Starts, "end_ts", each
        if [End_Date___Time] = "" then [start_ts]
            + #duration(0, 0, 0, Number.Round(fxHmsToHours([Total_Duration__hh_mm_ss_]) * 3600))
        else Parse([End_Date___Time]), type datetime),

    Reg = Table.NestedJoin(Ends, {"Station_Name"}, StationRegister, {"raw_station_name"}, "reg", JoinKind.LeftOuter),
    RegX = Table.ExpandTableColumn(Reg, "reg", {"station_key", "site_key", "is_public"}),
    Energy = Table.AddColumn(RegX, "energy_kwh", each Number.FromText([Energy__kWh_], "en-US"), type number),

    // R4 'COMM VITALITY / X' and 'MUNICIPAL SC / X' are one charger: the second copy is dropped
    Cand = Table.SelectRows(Energy, each not [r1_dup] and [station_key] <> null),
    R4Group = Table.Group(Cand, {"station_key", "start_ts", "end_ts", "energy_kwh"},
        {{"r4_first", each List.Min([source_row]), Int64.Type}}),
    R4Join = Table.NestedJoin(Energy, {"station_key", "start_ts", "end_ts", "energy_kwh"}, R4Group,
        {"station_key", "start_ts", "end_ts", "energy_kwh"}, "r4", JoinKind.LeftOuter),
    R4 = Table.ExpandTableColumn(R4Join, "r4", {"r4_first"}),
    Hours = Table.AddColumn(Table.AddColumn(R4, "total_raw_h", each fxHmsToHours([Total_Duration__hh_mm_ss_]), type number),
        "charging_raw_h", each fxHmsToHours([Charging_Time__hh_mm_ss_]), type number),
    // R5 June-Aug 2023: every session was published twice, once with minute-precision text dates and
    // once with second-precision ISO dates. The ISO copy is dropped when a text row has the same
    // station, energy and plug-in duration and starts within 5 minutes.
    Live = Table.SelectRows(Hours, each not [r1_dup] and [station_key] <> null and [source_row] = [r4_first]),
    Secs = Table.AddColumn(Live, "total_s", each Number.Round([total_raw_h] * 3600), type number),
    IsoRows = Table.SelectColumns(Table.SelectRows(Secs, each not Text.Contains([Start_Date___Time], "/")),
        {"source_row", "station_key", "energy_kwh", "total_s", "start_ts"}),
    TxtRows = Table.RenameColumns(Table.SelectColumns(Table.SelectRows(Secs, each Text.Contains([Start_Date___Time], "/")),
        {"station_key", "energy_kwh", "total_s", "start_ts"}), {{"start_ts", "txt_start"}}),
    Pairs = Table.ExpandTableColumn(Table.NestedJoin(IsoRows, {"station_key", "energy_kwh", "total_s"},
        TxtRows, {"station_key", "energy_kwh", "total_s"}, "t", JoinKind.Inner), "t", {"txt_start"}),
    Near = Table.SelectRows(Pairs, each Number.Abs(Duration.TotalMinutes([start_ts] - [txt_start])) <= 5),
    R5Rows = Table.AddColumn(Table.Distinct(Table.SelectColumns(Near, {"source_row"})), "r5_dup", each true, type logical),
    R5 = Table.ExpandTableColumn(Table.NestedJoin(Hours, {"source_row"}, R5Rows, {"source_row"}, "r5", JoinKind.LeftOuter),
        "r5", {"r5_dup"}),
    Status = Table.AddColumn(R5, "dq_status", each
        if [r1_dup] then "R1 duplicate row"
        else if [station_key] = null then "R3 station not in register"
        else if [source_row] <> [r4_first] then "R4 duplicate under second station name"
        else if [r5_dup] = true then "R5 republished with ISO dates"
        else if [charging_raw_h] > [total_raw_h] + 1 / 60 then "R6 charging > plug-in time"
        else if [total_raw_h] > 24 then "R7 plug-in > 24 h"
        else if [total_raw_h] <= 0 or [energy_kwh] < 0 then "R8 invalid duration or energy"
        else "OK", type text),
    Out = Table.AddColumn(Status, "rec", each
        let tot = [total_raw_h], chg = List.Min({[charging_raw_h], tot}), e = [energy_kwh] in
        [session_id = "BO-" & Text.PadStart(Text.From([source_row]), 6, "0"),
         city_code = "BO", user_id = null,
         total_hours = Number.Round(tot, 4), charging_hours = Number.Round(chg, 4),
         idle_hours = Number.Round(tot - chg, 4), no_charge = if e = 0 then 1 else 0,
         fee_usd = null, fee_flag = null, ended_by = null, driver_zip = null]),
    Expanded = Table.ExpandRecordColumn(Out, "rec", {"session_id", "city_code", "user_id", "total_hours",
        "charging_hours", "idle_hours", "no_charge", "fee_usd", "fee_flag", "ended_by", "driver_zip"}),
    Final = Table.RenameColumns(Expanded, {{"Station_Name", "raw_station_name"}})
in
    Table.SelectColumns(Final, SessionColumns)
