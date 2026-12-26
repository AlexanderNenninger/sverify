import Sverify.Core.Functions
import Sverify.Engines.Families
import Sverify.Engines.LoweringExport
import Sverify.Spark.LoweringOn.Table

/-!
# The generated lowering to Spark (#271)

The table for Spark's profile, `sparkOn`, is generated: the search
(`generate_lowering`, `engines/Sverify/Engines/LoweringSearch.lean`) runs in
`python/scripts/lean/RegenLoweringSpark.lean` (`poe regen-lowering`) and writes each entry
it found, with its proof, to `engines/spark/Sverify/Spark/LoweringOn`, which a
build checks without searching. Where `Profile.spark` differs from the
reference, an entry is a template over Spark's functions
(`Sverify.Spark.LoweringSchemas`); elsewhere the native function.

Two kinds of entry are not exact on every value (rulings 249 and 254), and
the flags say which (`Lowering.spark_exact_except`, `Lowering.spark_onDbl_only`):

* IEEE division is `/`'s entry, which raises at a zero divisor of either sign,
  as Spark does under ANSI (`spark.sql.ansi.enabled`, `sverify_spark.dialect.SPARK_CONF`,
  fact spark-double-divide), where IEEE gives `±∞`: it agrees with the
  reference or raises.
* `floor` and `ceil` give a `BIGINT` on Spark, which raises past `2⁶³`: their
  template passes doubles of `2⁵²` or more through, exact on doubles' codes.

`power` and `atan2` of doubles are Java's, within an ulp of C's: the table is
partial, and `Lowering.lowerRel?` refuses a plan that calls them, naming them.
So the soundness (`Rel.spark_lowered_sound`) is `Lowering.lowerRel?_sound_dbl`:
on a catalog of doubles, for a plan whose constants are doubles.

`Engine.spark` runs the plan this table lowers (`Spark/Engine.lean`), and the
writer reads its templates (`--lowering-table`, `SparkDialect.lowered`).
`ftod`, a double to a decimal, is refused here (`refusing`, ruling 278): Spark's
own cast rounds the double's shortest text (`1.005` to `1.01`), the reference the
product `x · 10ˢ`, and `Profile.spark` states nothing of it (ruling 414). The writer
keeps the dialect's `decimal_cast`, which rounds the product: a named rendering
(`Lowering.sparkRenderings`, ruling 454).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- The generated lowering to Spark. -/
def Lowering.spark : Lowering Profile.spark := sparkOn

/-- **The entries that are not exact** (ruling 250, J1): IEEE division alone. -/
theorem Lowering.spark_exact_except :
    (∀ f, (Lowering.spark.un f).all (·.exact) = true) ∧
      ∀ f, (Lowering.spark.bin f).all (·.exact) = true ∨ f = .fdivIeee :=
  ⟨fun f => by cases f <;> repeat (first | rfl | (rename_i a; cases a)),
   fun f => by cases f <;> repeat (first | exact .inl rfl | exact .inr rfl | (rename_i a; cases a))⟩

/-- **The entries stated on doubles only** (ruling 254, M1): `floor` and `ceil`. -/
theorem Lowering.spark_onDbl_only :
    (∀ f, (Lowering.spark.un f).all (!·.onDbl) = true ∨ f = .ffloor ∨ f = .fceil) ∧
      ∀ f, (Lowering.spark.bin f).all (!·.onDbl) = true :=
  ⟨fun f => by
     cases f <;> repeat (first | exact .inl rfl | exact .inr (.inl rfl) | exact .inr (.inr rfl) |
       (rename_i a; cases a)),
   fun f => by cases f <;> repeat (first | rfl | (rename_i a; cases a))⟩

/-- The table has no entry for `power` and `atan2` of doubles. -/
theorem Lowering.spark_refuses :
    Lowering.spark.bin .fpow = none ∧ Lowering.spark.bin .fatan2 = none := ⟨rfl, rfl⟩

/-- **The lowered plan runs correctly on Spark, or raises.** A plan the table
lowers (`Lowering.lowerRel?`) gives `Rel.eval`'s rows under Spark's functions,
on a catalog of doubles, for a plan whose constants are doubles, unless one of
its expressions raises on a row Spark evaluates it on. Trusted: that
`Profile.spark` is Spark's under `SPARK_CONF` (ANSI on), and that the
translation writes each template's functions as Spark's. -/
theorem Rel.spark_lowered_sound {cat : Catalog} (hcat : cat.Dbl) {r r' : Rel} (hc : r.ConstsDbl)
    (hr : Lowering.spark.lowerRel? r = .ok r') (h : ¬r'.Raises Profile.spark cat) :
    r'.eval cat Profile.spark.impl = r.eval cat :=
  Lowering.lowerRel?_sound_dbl hcat hc hr h

/-! ## True where reached (ruling 290)

`Profile.spark` keeps the reference's casts of a double to `BIGINT` at `2⁶³`, where Spark
saturates (`Spark.ftoiExcepted`, spark-cast-double-to-int). The table's entries for them
are the guarded templates (`Spark.ftoiEntry`, `Spark.ftoiOrNullEntry`), whose native cast
is reached only below `2⁶³` (`Spark.ftoi_native_not_excepted`), and no other entry calls
them: a regeneration that drops `excluding [UnFn.ftoi, UnFn.ftoiOrNull]`
(`python/scripts/lean/RegenLoweringSpark.lean`) fails here; that no other entry calls them is
`Spark/Engine.lean`'s guard (P4). -/

#guard letI := Boxes.Ambient.none
  (Lowering.spark.un .ftoi).any (·.tmpl == Spark.ftoiTemplate) &&
    (Lowering.spark.un .ftoiOrNull).any (·.tmpl == Spark.ftoiOrNullTemplate)

/-! ## Tests (rulings 248 G6, 249 H5)

The entries evaluated under `Profile.spark` beside the reference's outcome. -/

/-- The entry's outcome and the reference's, as a check: the same value, or
both raise (`exact`), or the entry raises (`AgreeOrRaises`). -/
def Spark.checkOutcome (exact : Bool) : Outcome → Outcome → Bool
  | .ok v, .ok w => v == w
  | .error _, .error _ => true
  | .error _, .ok _ => !exact
  | .ok _, .error _ => false

-- `floor` and `ceil` at NaN, `±∞`, `±0`, `-0.5`, `2⁵² ± 1`, `2⁶³` and the largest
-- double: exact, on doubles' codes.
#guard letI := Boxes.Ambient.none
  [0.0 / 0.0, 1.0 / 0.0, -1.0 / 0.0, 0.0, -0.0, -0.5, 4503599627370497.0, 4503599627370495.0,
    -4503599627370497.0, 9223372036854775808.0, -9223372036854775808.0,
    1.7976931348623157e308, -1.7976931348623157e308].all fun (x : Float) =>
    let v := Value.float (FloatCode.ofFloat x)
    Spark.checkOutcome true (Spark.ffloorEntry.tmpl.evalP Profile.spark [v]) (Profile.reference.un .ffloor v) &&
    Spark.checkOutcome true (Spark.fceilEntry.tmpl.evalP Profile.spark [v]) (Profile.reference.un .fceil v)

-- The casts to `BIGINT` at the 64-bit edges (spark-cast-double-to-int's probe): `2⁶³`, the
-- doubles beside it and beside `-2⁶³`, NaN, `±∞`, `-0.0`: exact.
#guard letI := Boxes.Ambient.none
  [9223372036854775808.0, 9223372036854777856.0, 9223372036854774784.0, -9223372036854775808.0,
    -9223372036854777856.0, -9223372036854774784.0, 0.0 / 0.0, 1.0 / 0.0, -1.0 / 0.0, -0.0, -1.5,
    2.5].all fun (x : Float) =>
    let v := Value.float (FloatCode.ofFloat x)
    Spark.checkOutcome true (Spark.ftoiEntry.tmpl.evalP Profile.spark [v]) (Profile.reference.un .ftoi v) &&
    Spark.checkOutcome true (Spark.ftoiOrNullEntry.tmpl.evalP Profile.spark [v])
      (Profile.reference.un .ftoiOrNull v)

-- IEEE division: a zero divisor of either sign raises, for a finite, infinite or
-- NaN dividend; a divisor that is not zero gives the reference's value, NaN and
-- `±∞` operands included.
#guard letI := Boxes.Ambient.none
  let en := sparkOn.fdivIeee
  let xs : List Float := [1.5, -2.0, 0.0, -0.0, 1.0 / 0.0, -1.0 / 0.0, 0.0 / 0.0]
  xs.all fun a => [0.0, -0.0].all fun b =>
    match en.tmpl.evalP Profile.spark [.float (FloatCode.ofFloat a), .float (FloatCode.ofFloat b)] with
    | .error _ => true
    | .ok _ => false
#guard letI := Boxes.Ambient.none
  let en := sparkOn.fdivIeee
  let xs : List Float := [1.5, -2.0, 0.0, -0.0, 1.0 / 0.0, -1.0 / 0.0, 0.0 / 0.0, 1e308]
  xs.all fun a => [2.0, -0.5, 1.0 / 0.0, -1.0 / 0.0, 0.0 / 0.0, 1e-308].all fun b =>
    let x := Value.float (FloatCode.ofFloat a)
    let y := Value.float (FloatCode.ofFloat b)
    Spark.checkOutcome true (en.tmpl.evalP Profile.spark [x, y]) (Profile.reference.bin .fdivIeee x y)

/-- Spark's named renderings (ruling 314): what `sverify_spark.dialect` writes
for these native entries, tested against the reference in
`engines/spark/tests/test_spark_renderings.py`. -/
def Lowering.sparkRenderings : List Rendering :=
  let test := "engines/spark/tests/test_spark_renderings.py"
  let measured := "python/tests/test_composed_measures.py"
  [ { construct := "BinFn.ddiv", hook := "decimal_div", facts := ["spark-decimal-div-rendering"], test },
    { construct := "UnFn.datePart", hook := "date_part, time_part",
      facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.dateTrunc", hook := "date_trunc", facts := ["spark-temporal-renderings"], test },
    -- The parts and truncations of a DATE, by the same hooks.
    { construct := "UnFn.dayPart", hook := "date_part", facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.dayTrunc", hook := "date_trunc", facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.addMonths", hook := "add_months", facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.timeOfDay", hook := "time_add", facts := ["spark-time-type"], test },
    { construct := "BinFn.ipow", hook := "int_pow, int_pow_var, int_product",
      facts := ["spark-int-pow"], test },
    { construct := "UnFn.froundTo", hook := "float_round_to", facts := ["spark-round"], test },
    { construct := "UnFn.dtrunc", hook := "decimal_to_wide", facts := ["spark-decimal-trunc-wide"],
      test := "engines/spark/tests/test_spark_decimal_wide.py" },
    { construct := "UnFn.upper", hook := "collated", facts := ["spark-case-collated"], test },
    { construct := "UnFn.lower", hook := "collated", facts := ["spark-case-collated"], test },
    { construct := "UnFn.listElement", hook := "list_element", facts := ["spark-list-index"], test },
    { construct := "BinFn.pair", hook := "pair", facts := ["spark-covar"], test },
    { construct := "BinFn.like", hook := "like_pattern", facts := ["spark-match-functions"], test },
    { construct := "BinFn.substr", hook := "substring", facts := ["spark-substring"], test },
    { construct := "UnFn.bucket", hook := "date_bin", facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.strftime", hook := "strftime", facts := ["spark-temporal-renderings"], test },
    { construct := "UnFn.neg", hook := "decimal_neg, decimal_abs", facts := ["spark-decimal-negate"],
      test, operands := [.decimal] },
    { construct := "BinFn.imod", hook := "int_mod", facts := ["spark-int-modulus"],
      test },
    -- A check the writer holds beside the engine's own call (ruling 576, C).
    { construct := "BinFn.add", hook := "ts_sum", facts := ["spark-composed-functions"],
      test, operands := [.timestamp] },
    { construct := "BinFn.sub", hook := "ts_sum", facts := ["spark-composed-functions"],
      test, operands := [.timestamp] },
    { construct := "BinFn.idiv", hook := "int_div", facts := ["spark-composed-functions"],
      test },
    { construct := "BinFn.levenshtein", hook := "ascii_only", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.reverse", hook := "ascii_only", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.ascii", hook := "ascii_only", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.asTime", hook := "as_time", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.dateTime", hook := "date_time", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.narrow", hook := "narrowed", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.wrap", hook := "narrowed", facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.narrowOrNull", hook := "narrow_or_null",
      facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.regexMatch", hook := "regex_match, ascii_only",
      facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.regexExtract", hook := "regex_extract, ascii_only",
      facts := ["spark-composed-functions"],
      test },
    { construct := "UnFn.regexReplace", hook := "regex_replace, ascii_only",
      facts := ["spark-composed-functions"],
      test },
    { construct := "BinFn.ilike", hook := "ilike, ascii_only",
      facts := ["spark-composed-functions"],
      test },
    { construct := "BinFn.strRepeat", hook := "repeat", facts := ["spark-composed-functions"],
      test },
    { construct := "BinFn.dateDiff", hook := "date_diff_days", facts := ["spark-temporal-micros"],
      test },
    { construct := "BinFn.flogb", hook := "float_logb", facts := ["spark-composed-functions"],
      test },
    -- A double cast to a decimal: the lowering refuses it (Spark's own cast rounds the
    -- double's shortest text, ruling 278), and the writer rounds the double product half away
    -- from zero, the reference's value, at 18 digits or fewer (ruling 454, H4).
    { construct := "UnFn.ftod", hook := "decimal_cast", facts := ["spark-double-to-decimal"],
      test := "engines/spark/tests/test_spark_decimal.py" },
    -- A named exception (ruling 369, R2): an aggregate the writer composes from a sort and a
    -- rank, which a plan's reads cannot label without demoting the group's `MIN` and `MAX`.
    { construct := "quantile_disc", hook := "quantile", exception := true,
      facts := ["spark-quantile", "spark-nan-order"],
      test := "python/tests/test_quantile_mode.py" },
    -- Aggregates and window functions, which the lowering has no entry for.
    { construct := "AggFn.sum", hook := "int_sum, window_int_sum", facts := ["spark-sum-int"],
      test := measured },
    { construct := "AggFn.min", hook := "bool_extreme", facts := ["spark-composed-measures"],
      test := measured, operands := [.bool] },
    { construct := "AggFn.max", hook := "bool_extreme", facts := ["spark-composed-measures"],
      test := measured, operands := [.bool] },
    { construct := "AggFn.collect", hook := "_sorted", facts := ["spark-collect-empty"],
      test := measured },
    { construct := "AggFn.pick", hook := "_sorted", facts := ["spark-first-last-rendering"],
      test := measured },
    { construct := "WinFn.percentRank", hook := "percent_rank", facts := ["spark-composed-measures"],
      test := measured },
    { construct := "WinFn.cumeDist", hook := "cume_dist", facts := ["spark-composed-measures"],
      test := measured },
    { construct := "Measure.filter", hook := "kept_values", facts := ["spark-filter-argument"],
      test := measured },
    { construct := "Measure.distinct", hook := "first_of_value", facts := ["spark-composed-measures"],
      test := measured },
    { construct := "Measure.countDistinct", hook := "first_of_value", facts := ["spark-composed-measures"],
      test := measured, operands := [.double, .list] },
    { construct := "WinFn.lag", hook := "same_row", facts := ["spark-composed-measures"],
      test := measured, params := some (0, 0) },
    { construct := "WinFn.lead", hook := "same_row", facts := ["spark-composed-measures"],
      test := measured, params := some (0, 0) } ]

/-- The refused constructs a rendering stands for: those where Spark's profile states its
own function (`sparkUn`'s `ftod`, `Spark.doubleToDecimal`, ruling 414), which the run path
does not call. -/
def Lowering.sparkStated (c : String) : Bool :=
  c == "UnFn.ftod" && (sparkUn (.ftod 1 0) (.float 0)).isSome

/-- The constructs `sverify_spark.dialect` writes as Spark's own call or operator: one of them, with no
branch, no check that raises and no cast that can change a value or raise. -/
def Lowering.sparkOwn : List String :=
  ["UnFn.not", "UnFn.isNull", "UnFn.neg", "UnFn.itof", "UnFn.fneg", "UnFn.fround",
   "UnFn.froundEven", "UnFn.itos", "UnFn.dtext", "UnFn.dtextFull", "UnFn.dwiden", "UnFn.widen",
   "UnFn.atUtc", "UnFn.length", "UnFn.replace", "UnFn.md5", "UnFn.sha256", "UnFn.toDate",
   "UnFn.decimal", "UnFn.dkind", "UnFn.dround", "UnFn.dtof", "UnFn.cardinality", "UnFn.raise",
   "UnFn.isNum", "UnFn.approx", "BinFn.add", "BinFn.sub", "BinFn.mul", "BinFn.eq", "BinFn.lt",
   "BinFn.and", "BinFn.or", "BinFn.concat", "BinFn.strpos", "BinFn.startsWith", "BinFn.endsWith",
   "BinFn.trim", "BinFn.dadd", "BinFn.dsub", "BinFn.dmul", "BinFn.dmod", "BinFn.greatest",
   "BinFn.least", "AggFn.count", "AggFn.min", "AggFn.max", "AggFn.bit", "AggFn.concat",
   "AggFn.mode", "WinFn.rowNumber", "WinFn.lag", "WinFn.lead", "WinFn.rank", "WinFn.denseRank",
   "WinFn.ntile", "WinFn.agg", "WinFn.firstValue", "WinFn.lastValue", "WinFn.nthValue",
   "Measure.countDistinct"]

/-- The native constructs the Spark writer refuses. -/
def Lowering.sparkUnwritten : List String :=
  ["UnFn.epochUs", "UnFn.fit", "UnFn.bbox", "UnFn.flatten", "BinFn.bbox2", "BinFn.listFn",
   "UnFn.structField", "AggFn.bbox", "HoFn.anyMatch", "HoFn.allMatch", "HoFn.transform",
   "HoFn.filter"]

/-- The aggregates whose composition or check a row of `Profile.spark` states, or a named exception
(`quantile_disc`). -/
def Lowering.sparkJudged : List String :=
  ["AggFn.fsum", "AggFn.avg", "AggFn.iavg", "AggFn.var", "AggFn.cov", "AggFn.corr",
   "AggFn.quantile"]

#guard Rendering.onNative Lowering.sparkRenderings sparkOn.coverage Lowering.sparkStated
#guard Rendering.partition Lowering.sparkRenderings Lowering.sparkOwn Lowering.sparkUnwritten
  Lowering.sparkJudged sparkOn.coverage

/-- The Spark table, exported: its entries that are not the native call. -/
def Lowering.sparkTableJson : Lean.Json := LoweringExport.tableJson sparkOn

/-- Why Spark's lowering has no entry for a function (`LoweredEntry.refusals`). -/
def Lowering.sparkRefusals : List (Functions.Ctor × String) :=
  [(.bin .fpow, "Java's power is within an ulp of C's, and not the same value (spark-ulp-libm)"),
   (.bin .fatan2, "Spark's ATAN2 adds 0.0 to its arguments, so -0.0 is 0.0 (spark-zero-sign)"),
   (.bin .splitFirst, "sverify's own function for strpos on Polars, which no plan for Spark calls")]

/-! ## The entries with a parameter, as cases (#5013) -/

/-- **Spark's functions with a parameter**: a double cast to a decimal, which the lowering refuses,
and every other as Spark's own. -/
def Lowering.sparkFamilies : List Family := Family.all [
  { fn := "Substrait.UnFn.ftod", cases := [⟨.any, .refused
    "Spark's cast rounds the double's shortest text, the model the product (spark-double-to-decimal)"⟩] }]

#guard Lowering.sparkFamilies.all Family.wf

/-- **The families are the entries of Spark's lowering** (`Family.Of`). -/
theorem Lowering.spark_families : Family.Of Lowering.sparkFamilies Lowering.spark where
  un f t _ h := by
    cases f <;> simp only [Family.un, UnFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals rfl
  bin f t h := by
    cases f <;> simp only [Family.bin, BinFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals rfl

end Substrait
