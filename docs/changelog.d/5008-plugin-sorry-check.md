### A plugin's build fails on a `sorry` of its own

`#check_engine_profiles` now fails when an engine's soundness theorem rests
on a `sorry` other than a generated proof the build left unchecked, or on an
axiom outside sverify's trusted base. A plugin's Lean package that built with an unproved
soundness theorem no longer builds. Build a checker you release with the
generated proofs checked (`check_generated`) (#5008).
