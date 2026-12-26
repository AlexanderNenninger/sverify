import FloatBounds

/-!
# The theorems that engines' rows name, and their axioms (#5649)

An engine's row names a theorem of this package by a string (`floatBoundsTheorems` in
`engines/Sverify/Engines/Tables.lean`), and a manifest that names one lists its axioms
(`floatBoundsAxioms`). The checker's build has neither, so both lists stand here again: this build
fails where a theorem is missing or rests on another axiom, and `tests/test_float_bounds.py` compares
the lists. The file is no `module`, since a module does not see the axioms of an imported proof.
-/

open Lean in
run_cmd do
  let axioms : List Name := [``propext, ``Classical.choice, ``Quot.sound]
  let cited : List Name := [
    ``FloatBounds.StdModel.epsilon_sum, ``FloatBounds.StdModel.epsilon_avg,
    ``FloatBounds.StdModel.epsilon_sum_rel, ``FloatBounds.StdModel.epsilon_avg_rel,
    ``FloatBounds.StdModel.core_var_chan, ``FloatBounds.StdModel.core_cov_chan,
    ``FloatBounds.StdModel.core_corr_chan, ``FloatBounds.StdModel.epsilon_sum_cr,
    ``FloatBounds.StdModel.epsilon_avg_cr, ``FloatBounds.StdModel.epsilon_var_cr,
    ``FloatBounds.StdModel.epsilon_stddev_cr, ``FloatBounds.StdModel.epsilon_cov_cr,
    ``FloatBounds.StdModel.core_var_polars, ``FloatBounds.StdModel.epsilon_var_polars,
    ``FloatBounds.StdModel.epsilon_stddev_polars, ``FloatBounds.StdModel.core_cov_polars,
    ``FloatBounds.StdModel.core_corr_polars, ``FloatBounds.StdModel.core_var_spark,
    ``FloatBounds.StdModel.epsilon_var_spark, ``FloatBounds.StdModel.epsilon_stddev_spark,
    ``FloatBounds.StdModel.core_cov_spark, ``FloatBounds.StdModel.epsilon_cov_spark,
    ``FloatBounds.StdModel.core_corr_spark, ``FloatBounds.StdModel.TreeSum.sign,
    ``FloatBounds.StdModel.TreeSum.avg_sign]
  for thm in cited do
    unless (← getEnv).find? thm matches some (.thmInfo _) do throwError "{thm} is no theorem"
    for a in ← collectAxioms thm do
      unless axioms.contains a do throwError "{thm} rests on the axiom {a}"
