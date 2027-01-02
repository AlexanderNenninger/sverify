## engines.Runner


Runs plans on an engine ([EnginePlugin.runner](engines.EnginePlugin.md#sverify.engines.EnginePlugin.runner)). Only [run](Report.run.md#sverify.Report.run) is required;


Usage

``` python
engines.Runner(
    *,
    run,
    local=False,
    modules=(),
    credentials=MappingProxyType({}),
    issue_free=False,
    run_tables=None,
    fallbacks=None,
    read_route=None,
    session=None,
    version=None,
    run_version=None,
    read_settings=None,
    restore=None,
    refuse_plan=None,
    refuse_declared_types=None,
    fired_check=None
)
```


each hook left out is None, which means the engine does not have it.


## Parameter Attributes


`run: Callable[…, Any]`  
`run(con, plan_json, session, *, keep, finite, tie_free, **extra)` runs a plan in Lean's written form over a [Connection](engines.Connection.md#sverify.engines.Connection)'s tables, with [session](engines.Runner.md#sverify.engines.Runner.session) the object [session](engines.Runner.md#sverify.engines.Runner.session) recognised (None: the engine's own); [sverify.engines.run](engines.run.md#sverify.engines.run) runs plans with it. Beside the three keywords it always takes, the core passes these, each only where it applies, so a runner declares the ones its engine meets (#4279):

- [rows](io.Fact.md#sverify.io.Fact.rows), `"sequence"` or `"multiset"`: to a runner whose rows are Lean's order ([Dialect.rows](sql.Dialect.md#sverify.sql.Dialect.rows) is `"sequence"`, and every engine without a dialect), where the caller says whether the result needs the ordinal ([Report.run](Report.run.md#sverify.Report.run), an incremental view);
- `unchecked`, the plan's marks (`Rel.marks`): on a checked run, to an engine the checker names a `"marks_theorem"` for, a manifest's `theorems.marks` (ruling 223). A runner that doesn't declare it writes every check;
- [issue_free](sql.Dialect.md#sverify.sql.Dialect.issue_free) and [credentials](Node.credentials.md#sverify.Node.credentials): where the fields of those names say.

`local: bool = ``False`  
Whether a [Connection](engines.Connection.md#sverify.engines.Connection) takes the engine as the one it runs plans on.

`modules: tuple[str, …] = ()`  
The modules a run needs ([sverify.testing.installed_engines](testing.installed_engines.md#sverify.testing.installed_engines)).

`credentials: Mapping[str, str] = MappingProxyType({})`  
The secrets [run](Report.run.md#sverify.Report.run) takes, by keyword, each with the name the caller's configuration looks it up by ([sverify.io.Secret](io.Secret.md#sverify.io.Secret), \#775). A run passes each as a [Secret](io.Secret.md#sverify.io.Secret) (the caller's own reference where `sverify.engines.run(credentials=)` gives one), so the runner reads the value through the configured resolver when it connects and no value passes through sverify.

`issue_free: bool = ``False`  
[run](Report.run.md#sverify.Report.run) takes the keyword [issue_free](sql.Dialect.md#sverify.sql.Dialect.issue_free): True where the report found no runtime error in the plan, assumes none, and its preconditions were checked on the run's tables, so that no check the runner writes can fire. A writer may then take a form it writes only for such a plan: an as-of join with a tolerance as the engine's own join and a condition on the matched pair (ruling 424, amendment G).

`run_tables: Callable[…, Any] | None = None`  
`run_tables(plan_json, tables, *, guard_free=False, finite=True, rows=…)` runs a plan over Arrow tables by name. `guard_free=True` leaves out the per-row checks a `guard_free` contract report discharged, keeping the assumed issues' checks ([Profile.guard_free_theorem](engines.Profile.md#sverify.engines.Profile.guard_free_theorem)). [finite](sql.Dialect.md#sverify.sql.Dialect.finite) is a [Finite](engines.Finite.md#sverify.engines.Finite): True checks every overflow to ±∞, False none, and "aggregates" only a `SUM`'s or `AVG`'s. [rows](io.Fact.md#sverify.io.Fact.rows) as [run](Report.run.md#sverify.Report.run)'s, passed on a guard-free run where the caller gives it. For [sverify.engines.run_sharded](engines.run_sharded.md#sverify.engines.run_sharded) and guard-free runs, both on the engine's own session: a run on a session of the caller's goes through [run](Report.run.md#sverify.Report.run), with its checks.

`fallbacks: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[str]] | None = None`  
`fallbacks(plan, tables)`: the nodes of a plan (Lean's written form, parsed) the engine runs outside its chosen executor over these tables (Polars's in-memory nodes of a streaming plan). Each table comes as the engine reads it: the connection's [Native](engines.Native.md#sverify.engines.Native) table where [read_route](engines.Runner.md#sverify.engines.Runner.read_route) says `"native"`, else Arrow. A route records them; `streaming="require"` refuses a plan with any.

`read_route: Callable[[Any, str, Any], tuple[str, str]] | None = None`  
`read_route(con, name, session)`: how [run](Report.run.md#sverify.Report.run) reads table [name](io.Secret.md#sverify.io.Secret.name) of the [Connection](engines.Connection.md#sverify.engines.Connection) on [session](engines.Runner.md#sverify.engines.Runner.session) (None: the engine's own), as a `sverify.routes.ReadRoute` and why: `("native", "Parquet files")`, `("arrow", "a filter the scan doesn't apply")`, `("refused", …)`. [run](Report.run.md#sverify.Report.run) reads each table so, and [Report.run](Report.run.md#sverify.Report.run) records it ([Route.read_routes](types.Route.md#sverify.types.Route.read_routes)).

`session: Callable[[Any], bool] | None = None`  
`session(obj)`: whether `obj` is a session of the engine passed as `engine=` in place of its name (a Spark session).

`version: Callable[[], str | None] | None = None`  
The engine version this process runs, where it can tell.

`run_version: Callable[[Any], str | None] | None = None`  
The engine's version on the connection a run uses: the caller's session it is given, or with None this package's own, which it opens. For an engine whose version only a connection tells ([version](types.Reading.md#sverify.types.Reading.version) is None before): a verified run or refresh reads it before anything runs (`sverify.routes.run_version`) and checks it against the profile (D70).

`read_settings: Callable[[Sequence[str], Any], Mapping[str, Any]] | None = None`  
`read_settings(names, session)`: the values of the named settings in [session](engines.Runner.md#sverify.engines.Runner.session), or with None in the engine's own session, the one the next run uses. It answers every name and opens that session if it must; a runner that starts its own session with fixed values reports those. A verified run treats a setting without a value as one that differs from the profile's, and refuses where the plan relies on it. Only an engine whose profile assumes no settings leaves the hook out.

`restore: Callable[[Setting], str] | None = None`  
`restore(setting)`: how the user puts a setting back.

`refuse_plan: Callable[[dict, Mapping[str, Any]], None] | None = None`  
`refuse_plan(plan, tables)`: raise `ValueError` for a plan (Substrait JSON, parsed) this runner cannot run, without running it (#4359). [tables](types.Counterexample.md#sverify.types.Counterexample.tables) holds an empty Arrow table of the declared types for each table the plan reads. The route asks it, after [Dialect.refuse_plan](sql.Dialect.md#sverify.sql.Dialect.refuse_plan) where the engine has a dialect, and the first refusal is the one shown. Where the plan doesn't give a column's type (a struct, a binary, a map), the table has the type of the schema the plan was verified for, and the run asks again with the types of its own tables, before it runs anything. So in a refresh of several nodes an earlier one may be written already when the run of a later one is refused, which writes nothing of that node.

It must refuse only what the runner refuses at the run anyway: a path without a route ([sverify.engines.run](engines.run.md#sverify.engines.run), a sharded run) then loses no refusal.

`refuse_declared_types: Callable[[Any, Any], None] | None = None`  
`refuse_declared_types(backend, table_op)` refuses an Ibis base table of the engine's backend by the types the engine declares for its columns (those of `table_op.schema`, which may leave some out), which Ibis may type as another kind (DuckDB's ENUM is `string` to Ibis), raising `ValueError` with the exit. Called once for each base table of an expression that [to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) compiles, and for the columns of one that a SQL query of [verify](verify.md#sverify.verify) reads.

`fired_check: Callable[[BaseException], str | None] | None = None`  
Whether an error is one of the engine's run-time checks firing (ruling 258, `sverify._fired.fired_check`): the guard's message as the guard wrote it, without the value it fired on, or None. It is given one exception; the core follows `__cause__` and skips sverify's own errors. It recognises only its own engine's errors, by their type or by a pattern anchored at the start of their text, never by a search: another error may quote the SQL or the data that holds a guard's literal. None: no run-time check of this engine holds a node (ruling 408).
