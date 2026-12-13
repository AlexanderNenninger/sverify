### An engine's own fields move to its `EngineProfile`

`ProfileTable`, the type the reference and the core share, no longer carries
`alsoProbed` or `missing`: an engine's later probed versions and the functions
it lacks are fields of its `EngineProfile` and its `EngineEntry`
([#3575](https://github.com/AlexanderNenninger/sverify/issues/3575)). Each
`EngineProfile` also states `recheckRoute`, whether a run under the engine's
own profile may take the re-check route (true for Polars, false for DuckDB and
Spark), and the checker's `--options` output reports it per profile as
`recheck_route` ([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)).
An engine package from outside sverify moves those two fields from its table
to its rows and states `recheckRoute` there; until it does, its Lean sources
don't compile. The `versions` the output reports are unchanged.
