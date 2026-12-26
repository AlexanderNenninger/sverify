### An engine package prints its manifest

An engine package built on sverify's checker library now prints its engine's manifest with
`substrait-check --manifest ENGINE`: `Manifest.ofLowered` states an entry that holds its own
lowering, and `Manifest.alias` derives the manifest of an engine that runs on another engine
under its own name. The outside-engine template (`docs/templates/engine/outside/`) prints
`dummy` and `toysql` with `lake run manifest ENGINE`, and its workflow checks each file with
`--check-manifest` ([#5017](https://github.com/AlexanderNenninger/sverify/issues/5017)).
