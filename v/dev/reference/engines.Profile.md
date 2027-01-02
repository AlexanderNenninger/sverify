## engines.Profile


How the checker's profile of an engine is reached (Lean's


Usage

``` python
engines.Profile(
    *, manifest=None, translation="", guard_free_theorem="", refuse_plan=None
)
```


`Profile.duckdb`, `Profile.polars`, …): the file that states it, and what the package's own Python adds. The versions, the settings, the functions and the choices of the engine are the manifest's alone. The portable semantics is no plugin's.


## Parameter Attributes


`manifest: str | Path | None = None`  
The path of the engine's manifest, a JSON file that says what the engine runs and computes: sverify's own checker loads it when it starts, so the package needs no checker of its own. `sverify manifest derive` writes one for an engine that runs on DuckDB, Polars or Spark, `sverify manifest seal` seals one written by hand, and the Lean package of an engine with proofs prints one. The engine profiles page shows all three. A manifest the checker refuses raises [PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) wherever the engine is used. A manifest's proofs count as tests where its build left generated proofs unchecked, where its header lists no axioms, or where they rest on an axiom that sverify doesn't trust.

`translation: str = ``""`  
The translation from the portable profile to the engine, with what makes it sound, as a route line names it. It is only the words: the [manifest](engines.Profile.md#sverify.engines.Profile.manifest) decides whether a route reaches the engine, and the line of one without words says that the translation is its package's own.

`guard_free_theorem: str = ``""`  
The theorem that covers `Runner.run_tables(..., guard_free=True)`, as the checker names it (`"guard_free_theorem"`); empty: no guard-free run. With a [manifest](engines.Profile.md#sverify.engines.Profile.manifest), the name in its `theorems.guardFree`: another one is refused at the engine's first use.

`refuse_plan: Callable[[Any], None] | None = None`  
Raises [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for a plan (Substrait JSON) its profile does not state what the engine computes for, called on every plan verified under the profile, whatever its frontend (ruling 403, amendment A2): DuckDB's refuses `round(x, d)` of a double where its version decides a midpoint otherwise. None: the profile refuses no plan.
