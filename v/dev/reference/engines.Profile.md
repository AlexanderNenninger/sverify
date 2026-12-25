## engines.Profile


How the checker's profile of an engine is reached (Lean's


Usage

``` python
engines.Profile(
    checker=None,
    versions=(),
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

`versions: tuple[str, …] = ()`  
The engine versions its facts were probed at. Empty for a profile the checker carries the versions of (sverify's own).

`settings: tuple[Setting, …] = ()`  
The engine settings the profile assumes, checked before a routed run.

`translation: str = ``""`  
The translation from the portable profile to the engine, with what makes it sound, as a route line names it. Empty: no translation of its own, so a route takes the portable profile's.

`guard_free_theorem: str = ``""`  
The theorem that covers `Runner.run_tables(..., guard_free=True)`, as the checker names it (`"guard_free_theorem"`); empty: no guard-free run.

`floor_division: bool = ``False`  
The engine's integer `//` and `%` floor (the remainder takes the divisor's sign): under its profile, the Ibis producer writes them as the engine computes them (`division_type: FLOOR`), and no division hint is given.

`context_fact: str = ``""`  
The engine fact that gives `CURRENT_TIMESTAMP` and `CURRENT_DATE` one value per statement (ruling 386, K4). Plans verified under its profile, and Ibis tables of its backend, read them from the context source (D80, `sverify._context`). Empty: no such fact, and they are refused.

`context_refused: str = ``""`  
The engine fact that says its Ibis backend gives each `ibis.now()` and `ibis.today()` a value of its own, so the context's one value would misstate a plan on it: `sverify._context.of_ibis` refuses them under this engine's semantics or on its backend, citing the fact (#3239). Never set with [context_fact](engines.Profile.md#sverify.engines.Profile.context_fact).

`refuse_plan: Callable[[Any], None] | None = None`  
Raises [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for a plan (Substrait JSON) its profile does not state what the engine computes for, called on every plan verified under the profile, whatever its frontend (ruling 403, amendment A2): DuckDB's refuses `round(x, d)` of a double where its version decides a midpoint otherwise. None: the profile refuses no plan.
