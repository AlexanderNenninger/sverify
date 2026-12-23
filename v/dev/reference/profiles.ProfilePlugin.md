## profiles.ProfilePlugin


An engine, as sverify needs it: the parts it brings, each optional


Usage

``` python
profiles.ProfilePlugin(
    engine,
    title="",
    default=False,
    profile=None,
    dialect=None,
    sql=None,
    runtime=None,
    functions=frozenset(),
    window_functions=frozenset(),
    refuses=dict(),
    guards=(),
    fired_check=None,
    built_for=None
)
```


(`sverify.profiles`). This is the plugin interface; sverify's own engines use it as a package from outside does. A package registers its plugin under the entry-point group `sverify.profiles`, and `docs/build-an-engine-plugin.md` builds one. A record needs only [engine](io.Stored.md#sverify.io.Stored.engine), but sverify skips one without [built_for](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.built_for).

An engine has one plugin. An installed package's plugin replaces a built-in plugin of the same engine whole, so it names every part, its dialect too. Where two installed packages register one engine, or its plugin does not load, sverify warns ([ProfilePluginWarning](errors.ProfilePluginWarning.md#sverify.errors.ProfilePluginWarning)) when it reads its plugins, and any use of the engine's name raises [PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError). The portable semantics and the other engines keep working.


## Parameter Attributes


`engine: str`  
The engine's name, the profile's in the checker's tables, in lower case.

`title: str = ``""`  
The engine's name as prose writes it (`"DuckDB"`); empty: [engine](io.Stored.md#sverify.io.Stored.engine).

`default: bool = ``False`  
The engine that runs plans where none is named (`sv.connect()`, [Node.refresh()](Node.refresh.md#sverify.Node.refresh), `sverify refresh`): `sverify._engines.default`.

`profile: Profile | None = None`  
The checker's profile of the engine, which needs a Lean package ([Profile.checker](profiles.Profile.md#sverify.profiles.Profile.checker)). With it, `verify(semantics=engine)` checks under the profile and `sverify.routes.choose` routes plans to the engine with their class. None: the engine only runs plans, reads or writes SQL. Its plans are verified under the portable semantics, and a route to it takes the portable profile's translation with no class claimed. That route is refused where a postcondition holds a double the plan computes, or the plan's rows depend on one, since nothing bounds the engine's doubles.

`dialect: Callable[[], Any] | None = None`  
Makes the [sverify.engines.Dialect](engines.Dialect.md#sverify.engines.Dialect) that [Node.to_sql](Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](Report.to_sql.md#sverify.Report.to_sql) write for the engine, on first use. The dialect also says whether the engine keeps a result's row order ([Dialect.rows](sql.Dialect.md#sverify.sql.Dialect.rows)), which context functions it writes natively ([Dialect.context_native](sql.Dialect.md#sverify.sql.Dialect.context_native)), and which plans its writer refuses ([Dialect.refuse_plan](sql.Dialect.md#sverify.sql.Dialect.refuse_plan)), where a route to the engine is refused too. None: [to_sql](sql.to_sql.md#sverify.sql.to_sql) refuses the engine's name.

`sql: SQLFrontEnd | None = None`  
The SQL the engine's package reads (`sverify.sql`, `sverify check query.sql`). The semantics of the dialect is the engine's own ([engine](io.Stored.md#sverify.io.Stored.engine)), accepted only where this plugin brings a profile; the front-end offers or refuses any other. None: no SQL front-end.

`runtime: type[Runtime] | None = None`  
Runs plans on the engine and keeps pipeline state there. None: the engine runs no plan, and a view refreshed on it is an error.

`functions: frozenset[str] = frozenset()`  
The functions it runs that not every engine runs, by plan name (`sverify._support`): a function some engine lists here runs only on the engines that list them; any other runs everywhere.

`window_functions: frozenset[str] = frozenset()`  
The same over a window, where fewer engines run a function than as an aggregate.

`refuses: Mapping[str, tuple[str, str]] = dict()`  
The functions it refuses with a reason of their own: by plan name, the reason and what tracks it (an issue or an upstream bug).

`guards: tuple[str, …] = ()`  
The guards that raise (`sverify_raise`) it runs or writes, by the start of their message, beside the ones it runs as functions.

`fired_check: Callable[[BaseException], str | None] | None = None`  
Whether an error is one of the engine's run-time checks firing (ruling 258, `sverify._fired.fired_check`): the guard's message as the guard wrote it, without the value it fired on, or None. It is given one exception; the core follows `__cause__` and skips sverify's own errors. It recognises only its own engine's errors, by their type or by a pattern anchored at the start of their text, never by a search: another error may quote the SQL or the data that holds a guard's literal. None: no run-time check of this engine holds a node (ruling 408).

`built_for: int | None = None`  
The plugin interface revision the plugin is built for: [PLUGIN_API](profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) of the sverify it was written against, as a number in its source. sverify loads it where `PLUGIN_API_OLDEST <= built_for <= PLUGIN_API`, and skips it otherwise, or where it is missing, with a warning that names the plugin, its revision and the range.
