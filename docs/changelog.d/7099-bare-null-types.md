### The report gives a value beside an untyped NULL its own type

An Ibis column made with `ibis.null()` has no type. Where a `coalesce`, an `ifelse` or a `fill_null` put text, a boolean or a decimal beside it, `Report.output` gave the result a wrong type, such as `int64` for text. The run and a stored table had the right type, and now the report does too ([#7099](https://github.com/AlexanderNenninger/sverify/issues/7099)).

`lag` and `lead` of such a column with an integer default outside -128 to 127, or one that isn't a literal, are refused. They were `proved`, and the run then stopped, because the column holds 8-bit integers. Give the column a type where you make it: `ibis.null("int16")` ([#7100](https://github.com/AlexanderNenninger/sverify/issues/7100)).
