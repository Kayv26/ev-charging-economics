// Independent Python cleaner output, aggregated, for the Reconciliation sheet
let
    Folder = Excel.CurrentWorkbook(){[Name = "DataFolder"]}[Content]{0}[Column1],
    Source = Csv.Document(File.Contents(Folder & "\clean\sessions_clean_reference.csv"),
        [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"energy_kwh", type number}, {"idle_hours", type number},
        {"total_hours", type number}, {"fee_usd", type number}}, "en-US"),
    Grouped = Table.Group(Typed, {"city_code"}, {
        {"ref_sessions", each Table.RowCount(_), Int64.Type},
        {"ref_energy_kwh", each List.Sum([energy_kwh]), type number},
        {"ref_total_hours", each List.Sum([total_hours]), type number},
        {"ref_idle_hours", each List.Sum([idle_hours]), type number},
        {"ref_fee_usd", each List.Sum([fee_usd]), type number}})
in
    Table.Sort(Grouped, {{"city_code", Order.Descending}})
