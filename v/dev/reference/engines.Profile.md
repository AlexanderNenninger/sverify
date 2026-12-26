## engines.Profile


How the checker's profile of an engine is reached (Lean's


Usage

``` python
engines.Profile(
    checker=None,
    manifest=None,
    versions=(),
    version_range=None,
    settings=(),
    translation="",
    guard_free_theorem="",
    floor_division=False,
    context_fact="",
    context_refused="",
    refuse_plan=None
)
```


`Profile.duckdb`, `Profile.polars`, …): one concept with Lean's [Profile](engines.Profile.md#sverify.engines.Profile), here with the versions and settings it assumes, its translation from the portable semantics and the facts the Python side reads. The portable semantics is no plugin's.


## Parameter Attributes


`checker: str | Path | None = None`  
A `substrait-check` built over the built-in profiles and this one; None: sverify's own, which holds the profiles of sverify's engines. A profile from outside names the checker its Lean package builds. `$SVERIFY_CHECKER` takes precedence over it, and two installed profiles that name different checkers raise [PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) until `$SVERIFY_CHECKER` names one built over both.

`manifest: str | Path | None = None`  
The engine's manifest, the file its Lean build prints (`docs/design/4928-manifest-schema.md`): sverify's own checker loads it when it starts, so the package needs no checker of its own. A manifest the checker refuses raises [PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) wherever the engine is used. A profile names a [manifest](engines.Profile.md#sverify.engines.Profile.manifest) or a [checker](engines.Profile.md#sverify.engines.Profile.checker), not both. The format is a preview: a manifest's proofs count as tests, sverify warns at the engine's first use, and the release that completes the format refuses it. A published package names a [checker](engines.Profile.md#sverify.engines.Profile.checker).

`versions: tuple[str, …] = ()`  
The engine versions its facts were probed at. Empty for a profile the checker carries the versions of (sverify's own).

`version_range: tuple[str, str] | None = None`  
The versions the profile covers: the lowest one and the first one above them, `("1.2.0", "2.0")`. For a service, whose users don't choose the version they run. A verified run on a version inside the range that is not one of [versions](Node.versions.md#sverify.Node.versions) warns ([EngineVersionWarning](errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)) and marks its route ([Route.unprobed_version](types.Route.md#sverify.types.Route.unprobed_version)); one outside it is refused. None: the minor releases that hold a probed version, each from its lowest probed patch up. Only a profile that states [versions](Node.versions.md#sverify.Node.versions) states a range, and every one of them lies in it.

`settings: tuple[Setting, …] = ()`  
The engine settings the profile assumes, checked before a routed run.

`translation: str = ``""`  
The translation from the portable profile to the engine, with what makes it sound, as a route line names it. Empty: no translation of its own, so a route takes the portable profile's.

`guard_free_theorem: str = ``""`  
The theorem that covers `Runner.run_tables(..., guard_free=True)`, as the checker names it (`"guard_free_theorem"`); empty: no guard-free run. With a [manifest](engines.Profile.md#sverify.engines.Profile.manifest), the name in its `theorems.guardFree`: another one is refused at the engine's first use.

`floor_division: bool = ``False`  
The engine's integer `//` and `%` floor (the remainder takes the divisor's sign): under its profile, the Ibis producer writes them as the engine computes them (`division_type: FLOOR`), and no division hint is given.

`context_fact: str = ``""`  
The engine fact that gives `CURRENT_TIMESTAMP` and `CURRENT_DATE` one value per statement (ruling 386, K4). Plans verified under its profile, and Ibis tables of its backend, read them from the context source (D80, `sverify._context`). Empty: no such fact, and they are refused.

`context_refused: str = ``""`  
The engine fact that says its Ibis backend gives each `ibis.now()` and `ibis.today()` a value of its own, so the context's one value would misstate a plan on it: `sverify._context.of_ibis` refuses them under this engine's semantics or on its backend, citing the fact (#3239). Never set with [context_fact](engines.Profile.md#sverify.engines.Profile.context_fact).

`refuse_plan: Callable[[Any], None] | None = None`  
Raises [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for a plan (Substrait JSON) its profile does not state what the engine computes for, called on every plan verified under the profile, whatever its frontend (ruling 403, amendment A2): DuckDB's refuses `round(x, d)` of a double where its version decides a midpoint otherwise. None: the profile refuses no plan.
