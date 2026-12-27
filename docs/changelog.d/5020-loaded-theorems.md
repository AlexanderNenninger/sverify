### An engine loaded from a manifest runs without the checks its theorems discharge

For an engine from outside, the checker now names the theorems of its manifest, `theorems.guardFree` and
`theorems.marks`, as it does for an engine it is built with. A checked run then leaves out the per-row checks
that the report shows can't fire, where the engine's package says that its writer can
(`Profile.guard_free_theorem`, a runner with the keyword `unchecked`). Before, such an engine kept every check
([#5020](https://github.com/AlexanderNenninger/sverify/issues/5020)).

A manifest that names `theorems.guardFree` and has no `lowering` section is refused.
