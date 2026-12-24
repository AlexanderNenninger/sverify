import Sverify.Spark.Profile
import Sverify.Spark.LoweringLemmas
import Sverify.Engines.LiftLemmas

/-!
# What Spark's SQL functions mean (#866 C)

The functions the Spark SQL lift (`sverify_spark.sql`) reads through a
generated entry (`Sverify.Spark.LiftSearch`), each at one signature, and what
Spark 4.3.0 computes for them under `SPARK_CONF` (ANSI on): the expression
`SparkFn.meaning` under `Profile.spark`, so what Spark computes is stated once,
by Spark's profile and its facts (ruling 288 F1). Lifted Spark SQL means
Spark's value (D54, D73).

The double arithmetic, `/` of `BIGINT`s, the elementary functions, `power`, `sign`,
the casts between `BIGINT` and `DOUBLE`, and `sum` and `avg` of doubles and `avg` of
`BIGINT`s (ruling 304). `greatest` and `least` wait for their facts.
-/

namespace Substrait

/-- Whose semantics a lifted Spark plan has: Spark's own (`semantics="spark"`), or the
reference's (`semantics="portable"`, #3120). -/
inductive SparkSem where
  | spark | reference
  deriving Repr, DecidableEq, Inhabited

/-- The semantics' name in the lift's cache (`sparkLiftCache`), and in `semantics=`. -/
def SparkSem.name : SparkSem → String
  | .spark => "spark" | .reference => "portable"

variable [Boxes.Ambient] in
/-- The profile a semantics evaluates Spark's functions with: Spark's own, or the
reference. -/
def SparkSem.profile : SparkSem → Profile
  | .spark => Profile.spark
  | .reference => Profile.reference

/-- A Spark SQL type of the lifted functions' arguments and results. -/
inductive SparkType where
  | bigint | double
  deriving Repr, DecidableEq, Inhabited

/-- Values of the type: `NULL` or an integer; for a `DOUBLE`, every double,
`-0.0` and the negative NaN too (D31). -/
def SparkType.Has : SparkType → Value → Prop
  | _, .null => True
  | .double, .float c => ((FloatCode.negInf ≤ c ∧ c ≤ FloatCode.posInf) ∨ c = FloatCode.nan) ∨
      c = FloatCode.negZero ∨ c = FloatCode.negNan
  | .bigint, .int _ => True
  | _, _ => False

/-- Values of the types, one each. -/
def SparkType.HaveAll : List SparkType → List Value → Prop
  | [], [] => True
  | t :: ts, x :: xs => t.Has x ∧ HaveAll ts xs
  | _, _ => False

/-- The Substrait type. -/
def SparkType.substrait : SparkType → String
  | .bigint => "i64" | .double => "fp64"

/-- A Spark SQL function at one signature, with the fact that states what
Spark computes for it. -/
inductive SparkFn where
  /-- `a / b` of `BIGINT`s, a `DOUBLE`: Spark divides as doubles, and a zero
  divisor raises `DIVIDE_BY_ZERO` (spark-int-divide). -/
  | divInt
  /-- `a / b` of `DOUBLE`s: a zero divisor raises (spark-double-divide). -/
  | divDouble
  /-- `a % b` of `DOUBLE`s (spark-double-modulus). -/
  | modDouble
  /-- `a + b`, `a - b` and `a * b` of `DOUBLE`s: IEEE's NaN for `∞ - ∞` and
  `0 · ∞` (spark-double-arith). -/
  | addDouble | subDouble | mulDouble
  /-- `sqrt`, `exp`, `ln` (Spark's `log(x)`), `log10`, `log2` and the
  trigonometric functions of a `DOUBLE`: NaN outside the domain, NULL for a
  logarithm of `x ≤ 0` (spark-math-domain). -/
  | elementary (f : FMath)
  /-- `power(x, y)` of `DOUBLE`s: `StrictMath.pow` (spark-float-power-atan2). -/
  | power
  /-- `sign(x)` (and `signum(x)`) of a `DOUBLE`: `Math.signum`, a `DOUBLE` that is `-1.0`
  or `1.0`, or the argument itself at NaN and either zero (spark-sign). -/
  | sign
  /-- `CAST(x AS DOUBLE)` of a `BIGINT`: the nearest double (spark-bigint-to-double). -/
  | castBigintDouble
  /-- `CAST(x AS BIGINT)` of a `DOUBLE`: truncated, and raising outside `BIGINT`, NaN and
  `±∞` (spark-cast-double-to-int). Spark saturates the double `2⁶³` to `2⁶³ - 1`, where the
  reference raises (`Spark.ftoiExcepted`): the lifted cast gives a value only where Spark's
  is the reference's (`SparkFn.castDoubleBigint_not_excepted`, ruling 304). -/
  | castDoubleBigint
  deriving Repr, DecidableEq, Inhabited

def SparkFn.all : List SparkFn :=
  [.divInt, .divDouble, .modDouble, .addDouble, .subDouble, .mulDouble] ++
    FMath.all.map .elementary ++ [.power, .sign, .castBigintDouble, .castDoubleBigint]

theorem SparkFn.mem_all (f : SparkFn) : f ∈ SparkFn.all := by
  cases f
  case elementary f => cases f <;> decide
  all_goals decide

/-- The function as Spark writes it, with its argument types: the key the lift
(`sverify_spark.sql`) looks it up by. -/
def SparkFn.sql : SparkFn → String
  | .divInt => "BIGINT / BIGINT" | .divDouble => "DOUBLE / DOUBLE"
  | .modDouble => "DOUBLE % DOUBLE"
  | .addDouble => "DOUBLE + DOUBLE" | .subDouble => "DOUBLE - DOUBLE"
  | .mulDouble => "DOUBLE * DOUBLE"
  | .elementary f => s!"{f.name}(DOUBLE)"
  | .power => "power(DOUBLE, DOUBLE)"
  | .sign => "sign(DOUBLE)"
  | .castBigintDouble => "CAST(BIGINT AS DOUBLE)"
  | .castDoubleBigint => "CAST(DOUBLE AS BIGINT)"

def SparkFn.args : SparkFn → List SparkType
  | .divInt => [.bigint, .bigint]
  | .divDouble | .modDouble | .addDouble | .subDouble | .mulDouble | .power => [.double, .double]
  | .elementary _ | .sign | .castDoubleBigint => [.double]
  | .castBigintDouble => [.bigint]

def SparkFn.result : SparkFn → SparkType
  | .castDoubleBigint => .bigint
  | _ => .double

/-- Functions the lift refuses under the semantics, and why: `power` under Spark's own
(ruling 389's amendment). Spark's `power` is `StrictMath.pow` and its domain behaviour has no
fact yet (no ulp row, `sparkRows.elemUlps`), so under `semantics="spark"` it stays refused; under
the reference's `semantics="portable"` it lifts guarded (`SparkFn.meaningIn`). -/
def SparkFn.refused : SparkSem → SparkFn → Option String
  | .spark, .power => some "no fact pins Spark's power(x, y) beyond powOneInf yet (ruling 389)"
  | _, _ => none

/-- **What a Spark function means, in the model's functions**, evaluated under
`Profile.spark` (`SparkFn.eval`). -/
def SparkFn.meaning : SparkFn → Expr
  | .divInt => .bin .fdiv (.un .itof (.field 0)) (.un .itof (.field 1))
  | .divDouble => .bin .fdiv (.field 0) (.field 1)
  | .modDouble => .bin .fmod (.field 0) (.field 1)
  | .addDouble => .bin .fadd (.field 0) (.field 1)
  | .subDouble => .bin .fsub (.field 0) (.field 1)
  | .mulDouble => .bin .fmul (.field 0) (.field 1)
  | .elementary f => .un (.fmath f) (.field 0)
  | .power => .bin .fpow (.field 0) (.field 1)
  | .sign =>
    .ifThen (.bin .eq (.field 0) (.lit (.float FloatCode.nan))) (.field 0)
      (.ifThen (.bin .lt (.field 0) (.lit (.float 0))) (.lit (.float FloatCode.negOne))
        (.ifThen (.bin .lt (.lit (.float 0)) (.field 0)) (.lit (.float FloatCode.one)) (.field 0)))
  | .castBigintDouble => .un .itof (.field 0)
  | .castDoubleBigint => .un .ftoi (.field 0)

/-- `powOneInf`'s class as an expression of `power`'s arguments: `x = ±1` with
`y = ±∞`, or `x = 1` with `y` NaN (`is_nan` is `= NaN`, as the parser reads it). -/
def SparkFn.powOneInfE : Expr :=
  .bin .or
    (.bin .and
      (.bin .or (.bin .eq (.field 0) (.lit (.float FloatCode.one)))
        (.bin .eq (.field 0) (.lit (.float FloatCode.negOne))))
      (.bin .or (.bin .eq (.field 1) (.lit (.float FloatCode.posInf)))
        (.bin .eq (.field 1) (.lit (.float FloatCode.negInf)))))
    (.bin .and (.bin .eq (.field 0) (.lit (.float FloatCode.one)))
      (.bin .eq (.field 1) (.lit (.float FloatCode.nan))))

/-- **What the function means under the semantics** (ruling 389, D54). Under Spark's,
`SparkFn.meaning`. Under the reference's, `power` is guarded on `powOneInf`'s class,
where the reference's `power` gives `1` and Spark's NaN (`pow_one_inf`, D40): there it
is `y - y`, which raises on `±∞ - ±∞` (the reference creates no NaN) and is NaN for
`y` NaN, Spark's value. So it gives Spark's value wherever it gives one. -/
def SparkFn.meaningIn : SparkSem → SparkFn → Expr
  | .reference, .power =>
    .ifThen SparkFn.powOneInfE (.bin .fsub (.field 1) (.field 1)) (.bin .fpow (.field 0) (.field 1))
  | _, f => f.meaning

section
attribute [local instance] Boxes.Ambient.none
-- `SparkFn.powOneInfE` is `powOneInf`'s class on the edge values (ruling 389, P1).
#guard
  let edge := [FloatCode.one, FloatCode.negOne, 0, FloatCode.negZero, FloatCode.posInf,
    FloatCode.negInf, FloatCode.nan, FloatCode.negNan, FloatCode.ofFloat 2, FloatCode.ofFloat (-2)]
  edge.all fun a => edge.all fun b =>
    match SparkFn.powOneInfE.evalP Profile.reference [.float a, .float b] with
    | .ok (.bool t) => t == powOneInf a b
    | _ => false
end

variable [Boxes.Ambient]

/-- What the function gives for its arguments: its meaning under the semantics
(`SparkFn.meaningIn`), evaluated under the semantics' profile (`SparkSem.profile`). -/
def SparkFn.eval (s : SparkSem) (f : SparkFn) (xs : List Value) : Outcome :=
  (f.meaningIn s).evalP s.profile xs

/-- **Ruling 304: the lifted `CAST(DOUBLE AS BIGINT)` gives a value only where Spark's
is the reference's.** Where the cast gives a value under `Profile.spark`, its argument is
not the double `2⁶³`, where Spark saturates (`Spark.ftoiExcepted`): there the reference's
`ftoi` raises (`badCast`), so a plan whose cast runs without error never reaches it, and the
preconditions inferred for it rule it out. -/
theorem SparkFn.castDoubleBigint_not_excepted {v x : Value}
    (h : SparkFn.eval .spark .castDoubleBigint [v] = .ok x) : Spark.ftoiExcepted v = false := by
  cases v
  case float c =>
    cases hb : (FloatCode.canon c == Spark.code2_63)
    · simp [Spark.ftoiExcepted, hb]
    · have hc : FloatCode.canon c = Spark.code2_63 := beq_iff_eq.mp hb
      simp only [SparkFn.eval, SparkSem.profile, SparkFn.meaningIn, SparkFn.meaning, Expr.evalP, List.getD_cons_zero, Outcome.ok_bind,
        Spark.spark_ftoi, Profile.reference, UnFn.issue, raiseIf, hc, Spark.toInt?_code2_63] at h
      simp [inI64, between, FloatCode.minI64, FloatCode.maxI64, Issue.isError] at h
  all_goals rfl

/-! ## Aggregates

Spark's `sum` and `avg` of doubles add in the order the rows reach a task, with partial sums
merged plainly (spark-sum-double, spark-avg-double): an order of additions, which
`sum_order` holds (D34, ruling 304), so they lift to the reference's `SUM` and `AVG`. Its
`avg` of `BIGINT`s converts each value to a double and sums the doubles (spark-avg-int): the
`avg` of `CAST(x AS DOUBLE)`, the conversion spark-bigint-to-double's. No entry carries a
D52 mark. -/

/-- A Spark aggregate at one signature. -/
inductive SparkAgg where
  /-- `sum(x)` of a `DOUBLE` (spark-sum-double). -/
  | sumDouble
  /-- `avg(x)` of a `DOUBLE` (spark-avg-double). -/
  | avgDouble
  /-- `avg(x)` of a `BIGINT`: a `DOUBLE`, the average of the values as doubles (spark-avg-int). -/
  | avgBigint
  deriving Repr, DecidableEq, Inhabited

def SparkAgg.all : List SparkAgg := [.sumDouble, .avgDouble, .avgBigint]

def SparkAgg.sql : SparkAgg → String
  | .sumDouble => "sum(DOUBLE)"
  | .avgDouble => "avg(DOUBLE)"
  | .avgBigint => "avg(BIGINT)"

def SparkAgg.arg : SparkAgg → SparkType
  | .sumDouble | .avgDouble => .double
  | .avgBigint => .bigint

def SparkAgg.result : SparkAgg → SparkType
  | _ => .double

/-- What the aggregate gives for its argument's values on a group's rows: the reference's
`SUM` and `AVG` of the non-`NULL` values (of their conversions to doubles for `BIGINT`),
`NULL` without values. -/
def SparkAgg.eval : SparkSem → SparkAgg → List Value → Value
  | _, .sumDouble, vs => AggFn.apply .fsum (vs.filter (· != .null))
  | _, .avgDouble, vs => AggFn.apply .avg (vs.filter (· != .null))
  | _, .avgBigint, vs => AggFn.apply .avg ((vs.map (UnFn.apply .itof)).filter (· != .null))

/-- No Spark aggregate carries a D52 mark (ruling 304). -/
def SparkAgg.mark : SparkSem → SparkAgg → Option Nat
  | _, _ => none

/-! ## What Spark's profile gives, for the lift's proofs

`Profile.spark` is the reference with `sparkBin` and `sparkUn` over it: the
proofs rewrite with these two equations and reduce `sparkBin`, `sparkUn` and
`sparkPow` on the constructors. -/

theorem SparkSQL.spark_bin (f : BinFn) (x y : Value) :
    Profile.spark.bin f x y = (sparkBin f x y).getD (Profile.reference.bin f x y) := rfl

theorem SparkSQL.spark_un (f : UnFn) (x : Value) :
    Profile.spark.un f x = (sparkUn f x).getD (Profile.reference.un f x) := rfl

end Substrait
