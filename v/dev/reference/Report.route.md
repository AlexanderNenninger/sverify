## Report.route()


The route by which [run](Report.run.md#sverify.Report.run) would take the plan to [engine](io.Stored.md#sverify.io.Stored.engine), and the


Usage

``` python
Report.route(
    engine=None,
    route="auto",
    *,
    reproducible=None,
)
```


plan's class there, without running it: the route `report.routes` records after a run.


## Parameters


`engine: Any = None`  
The engine's name (`"duckdb"`, `"polars"`, …) or a Spark session. Default: the default engine (`sv.connect()`'s).

`route: RouteKind | Literal[``"auto"]`` = ``"auto"`  
`"auto"` (the default) tries the routes in turn; a route by name (`"native"`, `"translated"`, `"transfer"`) is taken or refused.

`reproducible: Lenses | None = None`  
What a rerun must reproduce, as [run](Report.run.md#sverify.Report.run) takes it.


## Returns


`Route`  
The [Route](types.Route.md#sverify.types.Route): its [taken](types.Route.md#sverify.types.Route.taken) (the route, None for a refusal), [cls](types.Route.md#sverify.types.Route.cls)

(`"exact"`, `"observed"`, `"shim"` or `"refused"`), [lenses](types.Route.md#sverify.types.Route.lenses) and

[why](types.Route.md#sverify.types.Route.why). A plan that is not proved is refused, with [why](types.Route.md#sverify.types.Route.why) saying so.


## Raises


`EngineMissingError`  
The checker in use has no profile of the engine, though its package names one: a run raises too.

`EngineVersionError`  
The engine's version is outside its profile's range (D70).

`EngineSettingsError`  
A setting the engine's profile depends on differs from its facts'.
