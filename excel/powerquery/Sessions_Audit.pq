// Every raw row from both cities with its cleaning outcome. dq_status = "OK" rows are the clean dataset.
let
    Combined = Table.Combine({PA_Audit, BO_Audit}),
    Typed = Table.TransformColumnTypes(Combined, {{"source_row", Int64.Type}, {"is_public", Int64.Type},
        {"start_ts", type datetime}, {"end_ts", type datetime}, {"total_hours", type number},
        {"charging_hours", type number}, {"idle_hours", type number}, {"energy_kwh", type number},
        {"no_charge", Int64.Type}, {"fee_usd", type number}}),
    Month = Table.AddColumn(Typed, "start_month", each Date.StartOfMonth(DateTime.Date([start_ts])), type date)
in
    Table.Sort(Month, {{"city_code", Order.Descending}, {"source_row", Order.Ascending}})
