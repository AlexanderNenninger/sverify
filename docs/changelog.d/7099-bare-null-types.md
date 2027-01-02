### The report gives a value beside an untyped NULL its own type

An Ibis column made with `ibis.null()` has no type. Where a `coalesce`, an `ifelse` or a `fill_null` put text, a boolean, a date or a double beside it, `Report.output` said `int64`. The run gave the right type, and so does the report now ([#7099](https://github.com/AlexanderNenninger/sverify/issues/7099)).

`lag` and `lead` of such a column with an integer default outside -128 to 127 are refused. They were `proved`, and the run then stopped, because the column holds 8-bit integers. Give the column a type where you make it: `ibis.null("int16")` ([#7100](https://github.com/AlexanderNenninger/sverify/issues/7100)).
