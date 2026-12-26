### An engine's manifest has its final format, schema 1

- A manifest holds everything that sverify's checker needs of an engine: beside its tables, rows and lowering, now also the functions it runs, the settings its facts hold under, how often it reads its clock, a range of versions, and a reason for each function its lowering refuses. A file of schema 0 is refused. Print it again with the package's Lean build.
- The header lists the axioms of every theorem that the manifest names. A manifest's proofs count as proofs where its build checked the generated ones and those axioms are sverify's own trusted ones, and as tests otherwise.
- The checker refuses a manifest from outside that says a verdict stands for the engine's own run (`lift.ownVerdict`).
- `substrait-check --options` gives each engine's functions, settings, clock and version range, and its `exact_runs` names the theorems that cover an exact run in place of a Boolean. The checker's protocol is 18 ([#5649](https://github.com/AlexanderNenninger/sverify/issues/5649)).
- `substrait-check --check-manifest` tells the author where the manifest states no rerun, and that plans which tell equal values apart there are refused on the engine ([#5017](https://github.com/AlexanderNenninger/sverify/issues/5017)). The answer and the exit code stay as they are.
- A manifest states a lowering only where the build proves that it is the one the engine runs: an `EngineEntry` with `lowered` holds that proof (`lowers`), and `EngineEntry.runsOn` takes over the lowering of the engine that another one runs on.
