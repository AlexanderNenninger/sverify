### An engine package prints its manifest

An engine package built on sverify's checker library now prints its engine's manifest with
`substrait-check --manifest ENGINE`: `Manifest.ofEntry` states an entry, and `with_axioms%` adds
the axioms its theorems rest on. An engine that runs on another one takes over that engine's lowering
with `EngineEntry.runsOn`. The outside-engine template (`docs/templates/engine/outside/`) prints
`dummy` and `toysql` with `lake run manifest ENGINE`, and its workflow checks each file with
`--check-manifest` ([#5017](https://github.com/AlexanderNenninger/sverify/issues/5017)).
