An engine package's Lean entry (`EngineEntry`) and its rows (`EngineProfile`) state `sameLibm` as the list of the
engine facts that say the engine's doubles call the platform's `libm`. Write `sameLibm := ["myengine-libm"]` for
`true`, with the fact's id, and `sameLibm := []` for `false`. The bounds stay as they were
([#5649](https://github.com/AlexanderNenninger/sverify/issues/5649)).
