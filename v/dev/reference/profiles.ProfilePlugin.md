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
    fired_check=None
)
```


(`sverify.profiles`). This is the plugin interface; sverify's own engines use it as a package from outside does.


## Parameter Attributes


`engine: str`  
The engine's name, the profile's in the checker's tables.

`title: str = ``""`  
The engine's name as prose writes it (`"DuckDB"`); empty: [engine](io.Stored.md#sverify.io.Stored.engine).

`default: bool = ``False`  
The engine that runs plans where none is named (`sv.connect()`, [Node.refresh()](Node.refresh.md#sverify.Node.refresh), `sverify refresh`): `sverify._engines.default`.

`profile: Profile | None = None`  
The checker's profile of the engine. None: the engine only runs plans or writes SQL.

`dialect: Callable[[], Any] | None = None`  
The [sverify.sql.Dialect](sql.Dialect.md#sverify.sql.Dialect) that [to_sql](sql.to_sql.md#sverify.sql.to_sql) writes for it, made on first use.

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
