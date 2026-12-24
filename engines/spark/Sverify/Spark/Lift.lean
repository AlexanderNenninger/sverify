import Sverify.Engines.LiftSection
import Sverify.Spark.Lift.Table
import Sverify.Spark.Lift.Reference.Table
import Sverify.Spark.Lift.Guards
import Sverify.Spark.Lift.Reference.Guards

/-!
# The generated lift from Spark SQL (#866 C)

`generate_spark_lift` builds what each Spark function (`SparkFn`) lifts to,
under Spark's semantics (`liftSpark`) and under the reference's
(`liftSparkReference`, `semantics="portable"`, #3120). It runs in
`python/scripts/lean/RegenLift.lean` (`poe regen-lift`), which writes each entry it found,
with its proof, to `engines/spark/Sverify/Spark/Lift` and `Lift/Reference`, one module
per area. A build checks those modules without searching.
-/

namespace Substrait

/-- How Spark's SQL is read, as its manifest states it: with Spark's meaning, and with the
portable one. `Manifest.ofEntry` fills in `ownVerdict` from the engine's entry.
`refines` is the theorem that ties the two, which imports this module. -/
def SparkLift.manifest (refines : Lean.Name) : Manifest.Lift :=
  { own := LiftSurface.Table.manifest liftSpark SparkFn.all SparkFn.sql (SparkFn.refused .spark)
      (lift_entries% (liftSpark.entry) over SparkFn.all)
      SparkAgg.all SparkAgg.sql (lift_entries% (liftSpark.agg) over SparkAgg.all)
    portable := LiftSurface.Table.manifest liftSparkReference SparkFn.all SparkFn.sql (SparkFn.refused .reference)
      (lift_entries% (liftSparkReference.entry) over SparkFn.all)
      SparkAgg.all SparkAgg.sql (lift_entries% (liftSparkReference.agg) over SparkAgg.all)
    refines := reportedName refines, ownVerdict := false }

end Substrait
