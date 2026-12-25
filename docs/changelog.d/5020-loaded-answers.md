### The checker decides a plan's exact lowering for an engine loaded from a manifest

For an engine that `--load-manifests` loaded, the checker's `exact_lowering`, `exact_route` and `d77_branch`
were always no. They are now read from the manifest's `lowering` section and rows, as they are from the
entry of an engine that the checker is built with
([#5020](https://github.com/AlexanderNenninger/sverify/issues/5020)). `exact_lowering` and `run_exact_lowering`
now have a key for every engine with a lowering, also for DuckDB.

An engine package's build now refuses an entry that cites a theorem about another engine. `guardFree` and
`marks` moved from `LoweredEntry` to `EngineEntry`, where `cited%` writes each with its proof. `with_axioms%` takes
the package's entries: `with_axioms% [dummy]`.
