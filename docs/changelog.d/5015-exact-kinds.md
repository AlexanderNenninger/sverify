### An engine selects its exactness decision by name

`EngineEntry.lowered` has a new optional field, `decision`: the kind of exactness decision
(`ExactKind`) by which the checker accepts more plans as lowered exactly, with the proof of what the
kind asks of the engine. There is one kind, `decimal_avg_divided_first`, which Polars uses. An
engine's manifest lists it under `lowering.decisions`. `#check_engine_profiles` now also refuses an
entry that cites a constant that is no theorem
([#5015](https://github.com/AlexanderNenninger/sverify/issues/5015)).
