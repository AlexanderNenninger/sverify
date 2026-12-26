An engine package's Lean entry (`EngineEntry`) and its rows (`EngineProfile`) state `sameLibm` as the list of the
engine facts that say the engine's doubles call the platform's `libm`. Write `sameLibm := ["myengine-libm"]` for
`true`, with the fact's id, and `sameLibm := []` for `false`. The bounds stay as they were
([#5649](https://github.com/AlexanderNenninger/sverify/issues/5649)).

An entry that states `lowered` now proves that its engine lowers by it. Add `lowers`, a proof of
`Engine.LowersAs`: `fun _ => rfl` where the engine's `lower` is written as `(lowering.lowerRel? r).toOption`. For
an engine that runs on another one, write `myEntry.runsOn duckdbEntry fun _ => rfl` in place of both.
