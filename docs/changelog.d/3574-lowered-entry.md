### An engine package's entry states how its plans are lowered

`EngineEntry` has a new optional field, `lowered`: the engine's lowering, and the theorems by
which its translation leaves out checks. The checker's `exact_lowering`, `exact_route` and
`d77_branch` answers now cover every engine it is built with. An engine without the field gets
the cautious answer: none of its plans is lowered exactly, and every check is written.
`exactRuns` names the theorem that covers the engine's exact run, or `none`, in place of a
boolean: an engine package writes `exactRuns := none` for `false`, and until then its Lean
sources don't build. `substrait-check --outcomes-<engine>` evaluates expressions under any of the
checker's engine profiles
([#3574](https://github.com/AlexanderNenninger/sverify/issues/3574)).
