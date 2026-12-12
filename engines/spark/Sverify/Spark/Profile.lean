import Sverify.Core.Profile

/-!
# Spark's profile (#271, #739)

`Profile.spark` states what Spark 4.3.0 computes under
`sverify_spark.dialect.SPARK_CONF` (ANSI mode on), as its facts record it
(`engines/spark/facts/`): a diff against the reference, `sparkBin` and
`sparkUn`, as DuckDB's profile is (`DuckDB/Profile.lean`). It is an engine
fact, a sibling of the reference: no profile refines another
(`docs/core-semantics.md`, "Terminology").

Where Spark differs, by its facts:

* `∞ - ∞`, `0 · ∞`, `∞ / ∞` and `fmod(±∞, y)` are NaN, where the reference
  raises (spark-double-arith, spark-double-divide, spark-double-modulus).
* `/` by a zero raises `DIVIDE_BY_ZERO` under ANSI, also where a plan asks
  for IEEE division (spark-double-divide), as the reference does (D76).
* `power` is `StrictMath.pow`: a negative finite base to a finite power that
  is not an integer is NaN, `(-∞) ^ y` is `+∞` or `0` (spark-math-domain).
* The elementary functions are NaN outside their domains (`sqrt(-1)`,
  `asin(2)`, `sin(±∞)`); the logarithms of `x ≤ 0`, `-0.0` included, are
  NULL (spark-math-domain).
* `floor` and `ceil` return a `BIGINT`: `±∞` and values past 64 bits raise
  `ARITHMETIC_OVERFLOW` (spark-round, spark-floor-ceil-bigint). A rounded
  negative value that reaches zero is `0.0` (`round_zero_sign` = `POSITIVE`),
  where the reference's `eval` gives IEEE's `-0.0` (D75): the profile keeps the
  reference's member, and `Spark.roundOwn` states Spark's own.
* `<<` and `>>` take the count modulo 64 (spark-int-shift), where the
  reference raises outside `[0, 64)`. The profile keeps the reference's value
  there, for inputs the lowering never reaches (`Spark.shiftExcepted`, ruling
  290's form, ruling 414).
* `power(±1, ±∞)` and `power(1, NaN)` are NaN (`StrictMath.pow`), where C's
  `pow` gives `1` (`pow_one_inf`, D40); `floor` and `ceil` of NaN are `0`, a
  `BIGINT` (`float_to_int`). The lowering refuses double `power` and passes NaN
  through `floor` and `ceil` (`Lowering.spark_refuses`, `Spark.ffloorEntry`).

* `atan2` adds `0.0` to its arguments, so `-0.0` is `0.0`: `atan2(-0.0, -1)`
  is `π`, and `atan2(0, 0)` is `0` (`zero_sign`, `on_domain_error`). The
  writer refuses double `atan2`.
* A double cast to a decimal of scale `s` rounds the double's shortest
  decimal text half up, where the reference rounds the double product `x · 10ˢ`
  half away from zero: `1.005` at scale 2 is `1.01` there, `1.00` in the
  reference (spark-double-to-decimal, ruling 278). The profile states it
  loosely, as a value within one unit at scale `s` of the reference's
  (`Spark.doubleToDecimal`), in `decimal_rescale`'s scope. The writer writes
  the reference's (`SparkDialect.decimal_cast`).

Integer arithmetic, `div` and `%` raise where the reference raises
(spark-int-arith, spark-int-divide, spark-int-modulus): no diff. Functions
the facts do not cover are taken to be the reference's.

Every value Spark gives where the reference's differs is in the scope of an
option Spark's table allows (`Profile.spark_withinOk`, `Engine.lean`).
-/

namespace Substrait

/-- Spark's `date_add(d, CAST(n AS INT))`: the days added as 32-bit `int`s,
wrapping past 2³¹ - 1 (SP-2, spark-date-range). -/
def Spark.wrap32 (x : Int) : Int := (x + 2 ^ 31) % 2 ^ 32 - 2 ^ 31

theorem Spark.wrap32_of_small {x : Int} (h1 : -2 ^ 31 ≤ x) (h2 : x < 2 ^ 31) :
    Spark.wrap32 x = x := by
  unfold Spark.wrap32; omega

/-- Spark's `power` of doubles (`StrictMath.pow`) where it differs from the
reference: `(-∞) ^ y` for a finite `y` that is not an integer is `+∞` for
`y > 0` and `0` for `y < 0`, and a negative finite base to such a power is
NaN; the reference raises on both. -/
def sparkPow (a b : Int) : Option Outcome :=
  if negInfPow a b then some (.ok (.float (if 0 < b then FloatCode.posInf else 0)))
  else if nanCase .fpow a b then some (.ok (.float FloatCode.nan))
  -- `power(±1, ±∞)` and `power(1, NaN)`: NaN, where C's `pow` gives `1`
  -- (`pow_one_inf` = `NAN`, D40).
  else if powOneInf a b then some (.ok (.float FloatCode.nan)) else none

/-- **Spark's binary functions** on non-NULL arguments where they differ from
the reference (`none`: as the reference). Doubles: IEEE's NaN where the
reference raises on a created NaN, and no IEEE division. -/
def sparkBin : BinFn → Value → Value → Option Outcome
  | .fadd, .float a, .float b => if nanCase .fadd a b then some (.ok (.float FloatCode.nan)) else none
  | .fsub, .float a, .float b => if nanCase .fsub a b then some (.ok (.float FloatCode.nan)) else none
  | .fmul, .float a, .float b => if nanCase .fmul a b then some (.ok (.float FloatCode.nan)) else none
  -- A zero divisor raises, as the reference's does.
  | .fdiv, .float a, .float b => if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  -- ANSI checks the divisor first: `±∞ % 0` raises `REMAINDER_BY_ZERO`, as the
  -- reference does (spark-double-modulus).
  | .fmod, .float a, .float b =>
    if FloatCode.canon b = 0 then none
    else if nanCase .fmod a b then some (.ok (.float FloatCode.nan)) else none
  -- No IEEE division: a zero divisor raises `DIVIDE_BY_ZERO`, as the
  -- reference's does (D76).
  | .fdivIeee, .float a, .float b => if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  | .fpow, .float a, .float b => sparkPow a b
  -- Spark adds `0.0` to both arguments, so `-0.0` is `0.0` (spark-math-domain,
  -- spark-zero-sign): `atan2(0, 0)` is `0`, and `atan2(-0.0, -1)` is `π`, as is
  -- `atan2(0.0, -1)`, where the reference raises (D76); `atan2(-0.0, 1)` is `+0.0`
  -- (`round_zero_sign`, ruling 316). A `-0.0` divisor gives IEEE's `±π/2`, the
  -- reference's value.
  | .fatan2, .float a, .float b =>
    if FloatCode.canon a = 0 ∧ FloatCode.canon b = 0 then some (.ok (.float 0))
    else if a = FloatCode.negZero ∨ (FloatCode.canon a = 0 ∧ FloatCode.canon b < 0) then
      some (.ok (.float (FloatCode.lift₂ Float.atan2 (FloatCode.canon a) (FloatCode.canon b))))
    else none
  -- `date_add` counts days as a 32-bit `int` (spark-date-range, SP-2): the
  -- sum wraps, where the reference raises past its date range. A count past
  -- `int` fails the cast, which is no value of its own.
  | .dateAdd, .date a, .int b =>
    if -2 ^ 31 ≤ b ∧ b < 2 ^ 31 then some (.ok (.date (Spark.wrap32 (a + b)))) else none
  | _, _, _ => none

/-- **Ruling 290's form (ruling 414)**: the shift counts at which `Profile.spark`
keeps the reference's value though Spark computes another. Java's `<<` and `>>`
on a `BIGINT` read the count's low six bits (`Spark.shiftOwn`, spark-int-shift),
where the reference raises outside `[0, 64)`. The lowering never runs Spark's
shift at such a count: `Spark.shiftTemplate` raises first (`Spark.shift_agree`). -/
def Spark.shiftExcepted (b : Int) : Bool := !decide (0 ≤ b ∧ b < 64)

/-- Spark's own `<<` and `>>` of a `BIGINT`: the count modulo 64 (spark-int-shift). -/
def Spark.shiftOwn : BitOp → Int → Int → Option Int
  | .shl, a, b => some ((BitVec.ofInt 64 a) <<< (b % 64).toNat).toInt
  | .shr, a, b => some ((BitVec.ofInt 64 a).sshiftRight (b % 64).toNat).toInt
  | _, _, _ => none

-- spark-int-shift's probe: `1 << 64` is `1`, `1 << -1` is `MIN`, `-8 >> 65` is `-4`;
-- inside `[0, 64)` the count is the reference's.
#guard Spark.shiftOwn .shl 1 64 == some 1 && Spark.shiftOwn .shl 1 (-1) == some (-2 ^ 63) &&
  Spark.shiftOwn .shr (-8) 65 == some (-4) && Spark.shiftExcepted 64 && Spark.shiftExcepted (-1) &&
  !Spark.shiftExcepted 0 && !Spark.shiftExcepted 63

/-- A cast of doubles to decimals within one unit at its scale of the
reference's (`FloatCode.toDecimal?`), with a value wherever the reference has
one. Spark's may have a value where the reference has none: it reads the
double's shortest text, which does not overflow where the product `x · 10ˢ`
does; only its later precision check fails. -/
structure Spark.DoubleToDecimal where
  conv : Int → Nat → Option Int
  defined : ∀ c s, (FloatCode.toDecimal? c s).isSome → (conv c s).isSome
  near : ∀ {c s a b}, conv c s = some a → FloatCode.toDecimal? c s = some b → (a - b).natAbs ≤ 1

/-- **Spark's native cast of a double to a decimal**, as the profile states it:
some cast within one unit at the scale of the reference's. Spark rounds the
double's shortest decimal text half up (`BigDecimal(Double.toString(x))`), so
it differs from the product's rounding only at a near-tie (`1.005`, `0.285`),
and the opaque constant states no more than the bound. The reference's cast
shows that such a cast exists. -/
opaque Spark.doubleToDecimal : Spark.DoubleToDecimal :=
  ⟨FloatCode.toDecimal?, fun _ _ h => h, fun ha hb => by simp_all⟩

/-- A logarithm (`ln`, `log10`, `log2`), which Spark makes NULL at `x ≤ 0`. -/
def FMath.sparkNull : FMath → Bool
  | .ln | .log10 | .log2 => true
  | _ => false

/-- **Spark's unary functions** on non-NULL arguments where they differ from
the reference: an elementary function outside its domain is NaN, or NULL for
a logarithm (Hive's rule); `floor` and `ceil` of `±∞`, or past 64 bits,
raise `ARITHMETIC_OVERFLOW`, as their `BIGINT` result overflows. -/
def sparkUn : UnFn → Value → Option Outcome
  | .fmath f, .float x =>
    if f.apply x = none then some (.ok (if f.sparkNull then .null else .float FloatCode.nan)) else none
  -- A `BIGINT` (`float_to_int`): NaN is `0`; `±∞`, and a value whose floor
  -- or ceiling leaves 64 bits (no double strictly between `2⁶³ - 1` and
  -- `2⁶³`), overflow.
  | .ffloor, .float x | .fceil, .float x =>
    if FloatCode.canon x = FloatCode.nan then some (.ok (.float 0))
    else if isInfCode x ∨ (FloatCode.ofInt (2 ^ 63) ≤ x ∧ x < FloatCode.posInf) ∨
        (FloatCode.negInf < x ∧ x < FloatCode.ofInt (-(2 ^ 63)))
    then some (.error .overflow) else none
  -- A double to a decimal: within one unit of the reference's (`decimal_rescale`),
  -- with a value wherever the reference has one; where Spark's gives none, `badCast`.
  | .ftod s, .float x => some (match Spark.doubleToDecimal.conv (FloatCode.canon x) s with
    | some m => .ok (.int m)
    | none => .error .badCast)
  | _, _ => none

/-- The code of the double `2⁶³`, just above `FloatCode.castHi`. -/
def Spark.code2_63 : Int := FloatCode.castHi + 1

/-- **Where `Profile.spark` keeps the reference's value though Spark computes another**
(ruling 290's P2, "true where reached"): the double `2⁶³`, which Spark's `CAST` and
`TRY_CAST` to `BIGINT` saturate to `2⁶³ - 1` under ANSI (spark-cast-double-to-int), where
the reference's `ftoi` raises and its `ftoiOrNull` gives NULL. The lowering never calls
the native cast there (`Spark.ftoi_native_not_excepted`, `Spark.ftoiEntry`). Every other
double casts as the reference does (the fact's probe of the 64-bit edges). -/
def Spark.ftoiExcepted : Value → Bool
  | .float c => FloatCode.canon c == Spark.code2_63
  | _ => false

variable [Boxes.Ambient]
/-- **Spark's profile**: what Spark 4.3.0 computes under ANSI, as a diff
against the reference (`sparkBin`, `sparkUn`). It keeps the reference's casts of a
double to `BIGINT` at `2⁶³`, where Spark saturates, which the lowering never reaches
(`Spark.ftoiExcepted`, ruling 290). -/
def Profile.spark : Profile where
  un f v := (sparkUn f v).getD (Profile.reference.un f v)
  bin f v w := (sparkBin f v w).getD (Profile.reference.bin f v w)

/-- A function without a row in `sparkUn` is the reference's: the identity
template, proved once for every such function, so the generated lowering
needs no entry of its own for it (#2529). -/
theorem Profile.spark_un_same {f : UnFn} (h : ∀ x, sparkUn f x = none) (v : Value) :
    Profile.spark.un f v = Profile.reference.un f v := by
  simp only [Profile.spark, h, Option.getD_none]

/-- `Profile.spark_un_same` of a function without a row in `sparkBin`. -/
theorem Profile.spark_bin_same {f : BinFn} (h : ∀ x y, sparkBin f x y = none) (v w : Value) :
    Profile.spark.bin f v w = Profile.reference.bin f v w := by
  simp only [Profile.spark, h, Option.getD_none]

-- Spark adds `0.0` to `atan2`'s arguments: `atan2(-0.0, -1)` is `+π` there, where
-- the reference raises (D76, `atan2?`), and `atan2(-0.0, 1)` is `+0.0`.
#guard match sparkBin .fatan2 (.float FloatCode.negZero) (.float FloatCode.negOne) with
  | some (.ok (.float c)) => c == FloatCode.ofFloat 3.141592653589793
  | _ => false
#guard match sparkBin .fatan2 (.float FloatCode.negZero) (.float FloatCode.one) with
  | some (.ok (.float c)) => c == 0
  | _ => false

/-! ## Within an open class (ruling 298)

Where Spark's own function gives another member of a class the reference leaves open,
`Profile.spark` keeps the reference's member, and the engine's own function is written
here as data beside it (W1), with a proof that the two are equal after `canon`: its value
is within the class (D47 rule 1, as amended). It is one of the registry's rows "within an
open class" (`docs/trusted-base.md`): `Engine.Sound` for Spark speaks of the model, whose
member is the reference's, and real Spark gives the other member of the class there. -/

/-- The functions of the row: Spark's `ROUND`, `BROUND`, `CEIL` and `ROUND(x, d)`. -/
def Spark.roundOwnFn : UnFn → Bool
  | .fround | .froundEven | .fceil | .froundTo _ => true
  | _ => false

/-- **The inputs where Spark's own rounding gives the class's other member** (W5): those
where `Profile.spark`, the reference's there, gives `-0.0`, a `-0.0` input and a negative
value that rounds to zero (D75). Spark gives `+0.0`: its `ROUND` and `BROUND` round a
`BigDecimal`, and its `CEIL` is a `BIGINT`, cast back to a double (spark-round,
spark-floor-ceil-bigint, #2685). Below `d = -308` both give `+0.0`. -/
def Spark.roundOwnExcepted (f : UnFn) (v : Value) : Bool :=
  Spark.roundOwnFn f && match Profile.spark.un f v with
    | .ok (.float c) => c == FloatCode.negZero
    | _ => false

/-- **Spark's own `ROUND`, `BROUND`, `CEIL` and `ROUND(x, d)`** of a double (W1): `+0.0`
where `Profile.spark` keeps the reference's `-0.0`; `Profile.spark`'s value everywhere
else. -/
def Spark.roundOwn (f : UnFn) (v : Value) : Outcome :=
  if Spark.roundOwnExcepted f v then .ok (.float 0) else Profile.spark.un f v

/-- **Spark's own rounding is `Profile.spark`'s after `canon`**, on every input (W1): the
two differ only by a zero's sign, which `round_zero_sign` leaves open. -/
theorem Spark.roundOwn_canon (f : UnFn) (v : Value) :
    (Spark.roundOwn f v).map Value.canonV = (Profile.spark.un f v).map Value.canonV := by
  unfold Spark.roundOwn
  split
  · rename_i h
    simp only [Spark.roundOwnExcepted, Bool.and_eq_true] at h
    obtain ⟨-, h⟩ := h
    split at h
    · rename_i c hc
      simp only [beq_iff_eq] at h
      subst h
      rw [hc]
      simp only [Except.map, Value.canonV, FloatCode.canon_negZero', FloatCode.canon_zero]
    · cases h
  · rfl

end Substrait
