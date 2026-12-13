### An unbound `ibis.param` is proved for every value

`sv.verify` no longer refuses an `ibis.param` left unbound: it proves the
contract for every value of the parameter's type, NULL included unless the
type is non-null, and `Report.run(con, params={p: value})` binds it at each
run ([parameters](reference-semantics.md#parameters),
[the context source](decisions.md#d80-environment-values-are-inputs-the-context-source)).
A run refuses a missing value, a value of the wrong type or a key the plan
does not read before anything runs. The report's notes and counterexamples
show each parameter as `param1 (int64) = 5`. It runs on DuckDB, Polars and
Spark. `to_sql`, transforms, pipelines and sinks still refuse an unbound
parameter, as do the types `time`, timestamps with a time zone, `binary`,
arrays and intervals. A `requires` on a parameter follows
([#354](https://github.com/AlexanderNenninger/sverify/issues/354)).
