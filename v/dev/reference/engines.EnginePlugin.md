## engines.EnginePlugin


An engine, as sverify needs it: the parts it brings, each optional


Usage

``` python
engines.EnginePlugin(
    *,
    engine,
    title="",
    profile=None,
    dialect=None,
    sql=None,
    runner=None,
    store=None,
    functions=frozenset(),
    window_functions=frozenset(),
    refuses=dict(),
    guards=(),
    built_for=None
)
```


(`sverify.engines`). This is the plugin interface; sverify's own engines use it as a package from outside does. A package registers its plugin under the entry-point group `sverify.engines`, and `docs/build-an-engine-plugin.md` builds one. A record needs only [engine](io.Stored.md#sverify.io.Stored.engine), but sverify skips one without [built_for](engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for).

An engine has one plugin. An installed package's plugin replaces a built-in plugin of the same engine whole, so it names every part, its dialect too. Where two installed packages register one engine, or its plugin does not load, sverify warns ([EnginePluginWarning](errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning)) when it reads its plugins, and any use of the engine's name raises [PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError). The portable semantics and the other engines keep working.


## Parameter Attributes


`engine: str`  
The engine's name, the profile's in the checker's tables, in lower case.

`title: str = ``""`  
The engine's name as prose writes it (`"DuckDB"`); empty: [engine](io.Stored.md#sverify.io.Stored.engine).

`profile: Profile | None = None`  
The checker's profile of the engine, which needs a Lean package ([Profile.checker](engines.Profile.md#sverify.engines.Profile.checker)). With it, `verify(semantics=engine)` checks under the profile and `sverify.routes.choose` routes plans to the engine with their class. None: the engine only runs plans, reads or writes SQL. Its plans are verified under the portable semantics, and a route to it takes the portable profile's translation with no class claimed. That route is refused where a postcondition holds a double the plan computes, or the plan's rows depend on one, since nothing bounds the engine's doubles.

`dialect: Callable[[], Any] | None = None`  
Makes the [sverify.engines.Dialect](engines.Dialect.md#sverify.engines.Dialect) that [Node.to_sql](Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](Report.to_sql.md#sverify.Report.to_sql) write for the engine, on first use, with the engine's name: an engine that writes another's SQL gives `dataclasses.replace(dialect, name=...)`. The dialect also says whether the engine keeps a result's row order ([Dialect.rows](sql.Dialect.md#sverify.sql.Dialect.rows)), which context functions it writes natively ([Dialect.context_native](sql.Dialect.md#sverify.sql.Dialect.context_native)), and which plans its writer refuses ([Dialect.refuse_plan](sql.Dialect.md#sverify.sql.Dialect.refuse_plan)), where a route to the engine is refused too. None: [to_sql](sql.to_sql.md#sverify.sql.to_sql) refuses the engine's name.

`sql: SQLFrontEnd | None = None`  
The SQL the engine's package reads (`sverify.sql`, `sverify check query.sql`). The semantics of the dialect is the engine's own ([engine](io.Stored.md#sverify.io.Stored.engine)), accepted only where this plugin brings a profile; the front-end offers or refuses any other. None: no SQL front-end.

`runner: Runner | None = None`  
Runs plans on the engine. None: the engine runs no plan.

`store: type[Store] | None = None`  
Keeps an incremental pipeline's state on the engine. None: the engine keeps none, and a node refreshed on it is an error. A plugin with a store names a runner too. [sverify.testing.assert_store](testing.assert_store.md#sverify.testing.assert_store) tests a store.

`functions: frozenset[str] = frozenset()`  
The functions it runs that not every engine runs, by plan name (`sverify._support`): a function some engine lists here runs only on the engines that list them; any other runs everywhere.

`window_functions: frozenset[str] = frozenset()`  
The same over a window, where fewer engines run a function than as an aggregate.

`refuses: Mapping[str, tuple[str, str]] | Mapping[str | tuple[str, FrameKind], tuple[str, str]] = dict()`  
The functions it refuses with a reason of their own: by plan name, the reason and what tracks it (an issue or an upstream bug), `""` where the engine refuses the function for good.

A pair of the name and a window frame, as `("nth_value", "RANGE offset")`, refuses the function over that frame alone: `"ROWS"` or `"RANGE"` stands for every frame of the unit, and with `offset` for one with a bound of n `PRECEDING` or `FOLLOWING`.

A window without a frame has one too, over the whole partition where there is no `ORDER BY`: `"RANGE"` from SQL, `"ROWS"` from Ibis. The ranking functions, `lag` and `lead` read no frame, so a pair with one is an error.

`guards: tuple[str, …] = ()`  
Unlike [Dialect.guards](sql.Dialect.md#sverify.sql.Dialect.guards), which says whether a writer writes the run-time checks at all: the guards that raise (`sverify_raise`) it runs or writes, by the start of their message, beside the ones it runs as functions.

`built_for: int | None = None`  
The plugin interface revision the plugin is built for: [PLUGIN_API](engines.PLUGIN_API.md#sverify.engines.PLUGIN_API) of the sverify it was written against, as a number in its source. sverify loads it where `PLUGIN_API_OLDEST <= built_for <= PLUGIN_API`, and skips it otherwise, or where it is missing, with a warning that names the plugin, its revision and the range.
