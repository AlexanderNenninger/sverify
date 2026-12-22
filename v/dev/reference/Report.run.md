## Report.run()


Run the plan this report checked ([plan](io.Stored.md#sverify.io.Stored.plan)) over the tables of


Usage

``` python
Report.run(
    con,
    engine=None,
    *,
    route="auto",
    unverified=False,
    reproducible=None,
    check_requires=True,
    streaming="allow",
    optimize=True,
    params=None
)
```


`con`, so the result is the one the report is about.

The plan reads the tables by the names it was verified with, and runs on [engine](io.Stored.md#sverify.io.Stored.engine) as [sverify.engines.run](engines.run.md#sverify.engines.run) runs a plan, with the meaning `Rel.eval` gives it.

A plan is refused ([UnverifiedRunError](errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError)), with what was not proved in the message, unless its verdict is [PROVED](Verdict.md#sverify.Verdict.PROVED) or [PROVED_WITH_CHECKS](Verdict.md#sverify.Verdict.PROVED_WITH_CHECKS), or its only unproved postconditions are checked on the output (`on_unproved="check"`); `unverified=True` runs it anyway, and says so: a warning ([UnverifiedRunWarning](errors.UnverifiedRunWarning.md#sverify.errors.UnverifiedRunWarning)), the route `"unverified"` in `routes`, and `sverify.verified: false` in the result's schema metadata.

The run first chooses how the proof reaches the engine (`sverify.routes.choose`): `"auto"` takes the plan natively where it was verified under the engine's profile, through the portable profile's translation where it was verified under the portable semantics, by the option-wise transfer check, or by a re-check under the engine's profile, and refuses it otherwise. The route goes into `routes`. Where `ensures` names no observation (`sv.equivalent`), the engine's doubles may differ from the portable profile's within the plan's bound (`epsilon`), except in the columns a postcondition reads.


## Parameters


`con: Connection`  
The connection whose tables the plan reads (`sv.connect()`).

`engine: Engine | Any = None`  
`"duckdb"`, `"polars"`, `"spark"`, or a Spark session. Default: the connection's engine.

`route: RouteKind | Literal[``"auto"]`` = ``"auto"`  
`"auto"` (the default) chooses a route; `"native"`, `"translated"`, `"transfer"` or `"recheck"` takes that one or refuses.

`unverified: bool = ``False`  
Run a plan that is not proved, or an engine version outside its profile's range (D70), without a route. Default False: such a run is refused.

`reproducible: Lenses | None = None`  
What a rerun must reproduce: the engine's run-to-run variation must refine it, as a sink's `reproducible=` states it; `sv.equivalent()` asks for the same rows and bits. Default None: determinism is only reported ([deterministic](types.Route.md#sverify.types.Route.deterministic)).

`check_requires: bool = ``True`  
Check the preconditions ([requires](ContractedTransform.md#sverify.ContractedTransform.requires), the inferred bounds among them) and the assumed `SUM`s on the tables of `con` before the run, and refuse a batch that breaks one ([check_inputs](Report.check_inputs.md#sverify.Report.check_inputs)), as `transform(check_requires=)` does on bound inputs. Default True. False skips the check, for a caller that has made it already (the tables are still checked against the schema the plan was verified for: types, NULLs, integer widths). The report's guarantee then holds only on data that meets the preconditions, and a batch that does not may raise on the engine. With the check, a guard-free plan on the portable profile's route runs without the per-row checks the checker discharged on data that meets them, on an engine where a theorem covers the lowering without them (`guard_free`; Polars, `Rel.polars_sound_divided`; the writer itself is tested); the checks of the assumed `SUM`s and `±∞` stay. Without it, and on the other engines, every check stays.

`streaming: Literal[``"allow", `<span class="st">`"require"``]`</span>` = ``"allow"`  
On Polars, `"require"` refuses a plan any of whose nodes runs on the in-memory engine (`sverify_polars.engine.fallback_nodes`); `"allow"` (the default) runs it. Either way a chosen route records the nodes in [Route.fallbacks](types.Route.md#sverify.types.Route.fallbacks).

`optimize: bool = ``True`  
Run the plan the checker rewrote with the facts of the preconditions (`docs/optimizations.md`, "When an engine runs a rewrite"), where it gave one and this run checks the preconditions on the data (`check_requires`): a rewrite is taken by default exactly where its preconditions are checked on the data. Default True; False runs the plan as written.

`params: Mapping[Any, Any] | None = None`  
A value for each `ibis.param` [verify](verify.md#sverify.verify) left unbound, as `verify(params=...)` and Ibis's `execute(params=...)` take them. The run reads them from the context, and the report's notes show the binding. Default: none, which a plan with an unbound parameter refuses.


## Returns


`pa.Table`  
The result as an Arrow table, with the transformation's output

names.


## Raises


`ValueError`  
The report has no plan (it was not made by [verify](verify.md#sverify.verify)), or [engine](io.Stored.md#sverify.io.Stored.engine) is unknown.

`sverify.errors.UnverifiedRunError`  
The plan is not proved, and `unverified` is False. It is a [VerificationError](errors.VerificationError.md#sverify.errors.VerificationError) and a [RouteError](errors.RouteError.md#sverify.errors.RouteError).

`sverify.errors.RouteError`  
No route takes the plan to [engine](io.Stored.md#sverify.io.Stored.engine), or, with `streaming="require"`, a node of its Polars plan runs on the in-memory engine.

`sverify.routes.EngineVersionError`  
The engine's version is outside its profile's range (D70), and `unverified` is False.

`sverify.errors.PreconditionError`  
With [check_inputs](Report.check_inputs.md#sverify.Report.check_inputs), a precondition does not hold on the data: nothing ran.

`sverify.errors.PostconditionError`  
The result breaks a postcondition `on_unproved="check"` left to the output: the result is not returned.

`TypeError`  
A key of `params` is not an `ibis.param`, or its value is not of the parameter's type.


## Examples

Verify a query, then run what was verified:

``` python
con = sv.connect()
con.put("t", pa.table({"host": ["a", "a", "b"], "cpu": [1, 5, 7]}))
report = sv.verify(
    "SELECT host, max(cpu) AS m FROM t WHERE cpu > 3 GROUP BY host",
    tables={"t": con.table("t")},
    ensures=[sv.unique("host")],
)
result = report.run(con)  # refused if report.verdict is unproved
```
