// 'h:mm:ss' text (hours may exceed 24) -> decimal hours
(t as text) as number =>
let
    p = Text.Split(Text.Trim(t), ":")
in
    Number.From(p{0}) + Number.From(p{1}) / 60 + Number.From(p{2}) / 3600
