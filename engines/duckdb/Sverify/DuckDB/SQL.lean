import Sverify.DuckDB.Functions
import Sverify.Engines.LiftLemmas

/-!
# What DuckDB's SQL means (#268)

The SQL lift (`sverify.sql_lift`) reads DuckDB SQL into a Substrait plan, with
DuckDB's own semantics (`semantics="duckdb"`) or the reference's
(`semantics="reference"`). This file states, for each DuckDB function at one
signature (`DuckFn`), what it means under each: the **target** the lift's
generator (`engines/duckdb/Sverify/DuckDB/LiftSearch.lean`) searches towards. For each, it
finds a Substrait expression that the parser (`Parse.parseExpr`) reads as the
same function, and proves it.

`Profile.duckdb` is a different thing: how DuckDB evaluates the *canonical*
functions. This is how DuckDB's *SQL surface* reads: `/` on integers divides
as doubles, `log` is base 10.

Trusted, as a profile is: that this is what DuckDB computes. It follows
`engines/duckdb/facts/` and the choices of `sql_lift`'s
hand-written `DUCKDB` profile it replaces; the DuckDB replay (#242) tests it against
the engine. With `semantics="reference"` a function means the reference's
function at the same types (an error where DuckDB would give `±∞` or NaN).

Covered so far: `+`, `-`, `*`, `/`, `%` of doubles, the elementary functions (`sqrt`, `exp`,
the logarithms, trigonometry) and `power`, `sign`, `greatest` and `least`,
casts between `BIGINT` and `DOUBLE`, `CAST(round(x) AS BIGINT)` (and `floor`, `ceil`)
of a double (#1655), and the aggregate `avg` of `BIGINT`s
(`DuckAgg`). A function the model cannot state
under a semantics is refused (`DuckFn.refused`), with the reason.
-/

namespace Substrait

/-- Whose semantics a lifted plan has (`sv.sql(..., semantics=...)`). -/
inductive Semantics where
  | duckdb | reference
  deriving Repr, DecidableEq, Inhabited

def Semantics.name : Semantics → String
  | .duckdb => "duckdb" | .reference => "portable"

/-- A DuckDB SQL type of the lifted functions' arguments and results. -/
inductive DuckType where
  | bigint | double | tinyint
  deriving Repr, DecidableEq, Inhabited

/-- Values of the type: `NULL` or an integer; for a `DOUBLE`, a double, whose code is (`core/Sverify/Core/Float.lean`): between `-∞`'s and `+∞`'s, or NaN's. -/
def DuckType.Has : DuckType → Value → Prop
  | _, .null => True
  -- Every double: `-0.0` and the negative NaN too, which a plan can make
  -- (`0.0 * -1.0`) or a table hold (D31).
  | .double, .float c => ((FloatCode.negInf ≤ c ∧ c ≤ FloatCode.posInf) ∨ c = FloatCode.nan) ∨
      c = FloatCode.negZero ∨ c = FloatCode.negNan
  | .bigint, .int _ | .tinyint, .int _ => True
  | _, _ => False

/-- Values of the types, one each. -/
def DuckType.HaveAll : List DuckType → List Value → Prop
  | [], [] => True
  | t :: ts, x :: xs => t.Has x ∧ HaveAll ts xs
  | _, _ => False

/-- The Substrait type. -/
def DuckType.substrait : DuckType → String
  | .bigint => "i64" | .double => "fp64" | .tinyint => "i8"

/-- A rounding of a double to an integral double: `round` (halves away from
zero), `floor`, `ceil`. -/
inductive IntRound where
  | round | floor | ceil
  deriving Repr, DecidableEq, Inhabited

def IntRound.all : List IntRound := [.round, .floor, .ceil]

def IntRound.name : IntRound → String
  | .round => "round" | .floor => "floor" | .ceil => "ceil"

/-- The model's function. -/
def IntRound.fn : IntRound → UnFn
  | .round => .fround | .floor => .ffloor | .ceil => .fceil

/-- A DuckDB SQL function at one signature. -/
inductive DuckFn where
  /-- `a / b` of `BIGINT`s, a `DOUBLE`: DuckDB divides as doubles (F1). -/
  | divInt
  /-- `a / b` of `DOUBLE`s. -/
  | divDouble
  /-- `a % b` of `DOUBLE`s: C's `fmod` (R4). -/
  | modDouble
  /-- `a + b`, `a - b` and `a * b` of `DOUBLE`s: IEEE 754's, NaN for
  `∞ - ∞` and `0 · ∞` (`nanCase`), where the reference raises. -/
  | addDouble | subDouble | mulDouble
  /-- `sqrt`, `exp`, `ln`, `log10` (DuckDB's `log(x)`), `log2` and the
  trigonometric functions of a `DOUBLE` (`FMath`). -/
  | elementary (f : FMath)
  /-- `power(x, y)` of `DOUBLE`s. -/
  | power
  /-- `sign(x)` of a `BIGINT` or a `DOUBLE`: a `TINYINT`, `-1`, `0` or `1`;
  `0` for NaN. -/
  | signBigint | signDouble
  /-- `greatest(x, y)` and `least(x, y)`: DuckDB skips `NULL`s. -/
  | greatestBigint | leastBigint | greatestDouble | leastDouble
  /-- `CAST(x AS BIGINT)` of a `DOUBLE`, and `CAST(x AS DOUBLE)` of a `BIGINT`. -/
  | castDoubleBigint | castBigintDouble
  /-- `CAST(round(x) AS BIGINT)`, and of `floor(x)` and `ceil(x)`, of a
  `DOUBLE`: the argument is integral, so DuckDB's half-to-even cast (R9)
  has no tie to break (#1655). -/
  | castRoundedBigint (r : IntRound)
  deriving Repr, DecidableEq, Inhabited

def DuckFn.all : List DuckFn :=
  [.divInt, .divDouble, .modDouble, .addDouble, .subDouble, .mulDouble] ++ FMath.all.map .elementary ++ [.power, .signBigint, .signDouble, .greatestBigint, .leastBigint,
   .greatestDouble, .leastDouble, .castDoubleBigint, .castBigintDouble] ++
  IntRound.all.map .castRoundedBigint

theorem DuckFn.mem_all (f : DuckFn) : f ∈ DuckFn.all := by
  cases f
  case elementary f => cases f <;> decide
  case castRoundedBigint r => cases r <;> decide
  all_goals decide

/-- The function as DuckDB writes it, with its argument types. -/
def DuckFn.sql : DuckFn → String
  | .divInt => "BIGINT / BIGINT" | .divDouble => "DOUBLE / DOUBLE"
  | .modDouble => "DOUBLE % DOUBLE"
  | .addDouble => "DOUBLE + DOUBLE" | .subDouble => "DOUBLE - DOUBLE"
  | .mulDouble => "DOUBLE * DOUBLE"
  -- DuckDB's `log(x)` is `log10(x)`; the lift (`sverify.sql_lift`) looks it up
  -- under DuckDB's name.
  | .elementary .log10 => "log(DOUBLE)"
  | .elementary f => s!"{f.name}(DOUBLE)"
  | .power => "power(DOUBLE, DOUBLE)"
  | .signBigint => "sign(BIGINT)" | .signDouble => "sign(DOUBLE)"
  | .greatestBigint => "greatest(BIGINT, BIGINT)" | .leastBigint => "least(BIGINT, BIGINT)"
  | .greatestDouble => "greatest(DOUBLE, DOUBLE)" | .leastDouble => "least(DOUBLE, DOUBLE)"
  | .castDoubleBigint => "CAST(DOUBLE AS BIGINT)" | .castBigintDouble => "CAST(BIGINT AS DOUBLE)"
  | .castRoundedBigint r => s!"CAST({r.name}(DOUBLE) AS BIGINT)"

def DuckFn.args : DuckFn → List DuckType
  | .divInt | .greatestBigint | .leastBigint => [.bigint, .bigint]
  | .divDouble | .modDouble | .addDouble | .subDouble | .mulDouble | .greatestDouble | .leastDouble | .power => [.double, .double]
  | .elementary _ | .signDouble | .castDoubleBigint | .castRoundedBigint _ => [.double]
  | .signBigint | .castBigintDouble => [.bigint]

def DuckFn.result : DuckFn → DuckType
  | .signBigint | .signDouble => .tinyint
  | .greatestBigint | .leastBigint | .castDoubleBigint | .castRoundedBigint _ => .bigint
  | _ => .double

/-- Functions the model cannot state under the semantics, and why: the lift
refuses them (`sverify.sql_lift` raises `Unsupported`). -/
def DuckFn.refused : Semantics → DuckFn → Option String
  | _, _ => none

/-! ## DuckDB's cast of a double to `BIGINT` (R9) -/

namespace FloatCode

/-- DuckDB's `CAST(x AS BIGINT)` of a double, before its range check: half to
even (duckdb-R9), `none` for NaN and `±∞`. `toInt?` truncates. -/
def toIntEven? (c : Int) : Option Int :=
  if maxMag < mag c then none
  else some (if c < 0 then -((evenQuot (mag c) : Nat) : Int) else ((evenQuot (mag c) : Nat) : Int))

/-- **Half to even returns an integral magnitude**: a multiple of `K` has no
fraction, so no tie to break. -/
theorem evenQuot_of_dvd {m : Nat} (h : K ∣ m) : evenQuot m = m / K := by
  have := K_pos
  simp [evenQuot, Nat.mod_eq_zero_of_dvd h, this]

/-- On an integral double, or NaN and `±∞`, DuckDB's cast is the model's
truncation. -/
theorem toIntEven?_eq_toInt? {c : Int} (h : maxMag < mag c ∨ K ∣ mag c) :
    toIntEven? c = toInt? c := by
  unfold toIntEven? toInt?
  by_cases hc : maxMag < mag c
  · simp [hc]
  · simp only [hc, ite_false, evenQuot_of_dvd (h.resolve_left hc)]

/-- **DuckDB's cast is the model's cast of the half-even round** (D55): the lift reads
`CAST(x AS BIGINT)` as `ftoi (froundEven x)`. -/
theorem toIntEven?_eq_toInt?_roundEven (c : Int) : toIntEven? c = toInt? (roundEven c) := by
  by_cases hb : maxMag < mag c
  · rw [onMag_of_big hb |> fun h => show roundEven c = c from h]
    simp [toIntEven?, toInt?, hb]
  · have hb' := evenMag_bound (mag c) (by omega)
    have hq : evenMag (mag c) / K = evenQuot (mag c) := Nat.mul_div_cancel _ K_pos
    have hr : roundEven c = if c < 0 then -code (evenMag (mag c)) else code (evenMag (mag c)) := by
      unfold roundEven onMag; simp [hb]
    have hm : mag (roundEven c) = evenMag (mag c) := by
      rw [hr]; split <;> simp [mag_neg, mag_code]
    unfold toIntEven? toInt?
    simp only [hb, hm, show ¬ maxMag < evenMag (mag c) from by omega, ↓reduceIte, hq]
    by_cases hc : c < 0
    · rw [hr]; simp only [hc, ↓reduceIte]
      by_cases h0 : evenMag (mag c) = 0
      · have : evenQuot (mag c) = 0 := by
          have := hq; rw [h0] at this; simpa using this.symm
        simp [h0, code, this]
      · have hpos : 0 < code (evenMag (mag c)) := by unfold code; simp [h0]; omega
        simp
        intro h; omega
    · rw [hr]; simp only [hc, ↓reduceIte]
      have : ¬ code (evenMag (mag c)) < 0 := by have := code_nonneg (evenMag (mag c)); omega
      simp [this]

theorem dvd_floorMag (m : Nat) : K ∣ floorMag m := Nat.dvd_mul_left _ _
theorem dvd_ceilMag (m : Nat) : K ∣ ceilMag m := Nat.dvd_mul_left _ _
theorem dvd_roundMag (m : Nat) : K ∣ roundMag m := Nat.dvd_mul_left _ _

/-- What `onMag` gives, with magnitudes that are multiples of `K`, is
integral or NaN and `±∞`; so is its canonical value. -/
theorem integral_canon_onMag {pos neg : Nat → Nat} (hp : ∀ m, K ∣ pos m) (hn : ∀ m, K ∣ neg m)
    (c : Int) : maxMag < mag (canon (onMag pos neg c)) ∨ K ∣ mag (canon (onMag pos neg c)) := by
  have hnan : maxMag < mag nan := by
    have := nan_eq; unfold mag; omega
  have hd : maxMag < mag (onMag pos neg c) ∨ K ∣ mag (onMag pos neg c) := by
    unfold onMag
    split
    · exact .inl ‹_›
    · split
      · exact .inr (by rw [mag_neg, mag_code]; exact hn _)
      · exact .inr (by rw [mag_code]; exact hp _)
  by_cases h1 : onMag pos neg c = negZero
  · have e : canon negZero = 0 := fp64.canon_negZero
    rw [h1, e]; exact .inr (by simp [mag])
  by_cases h2 : onMag pos neg c = negNan
  · have e : canon negNan = nan := fp64.canon_negNan
    rw [h2, e]; exact .inl hnan
  · have e : canon (onMag pos neg c) = onMag pos neg c := fp64.canon_eq_self ⟨h1, h2⟩
    rw [e]; exact hd

end FloatCode

/-- DuckDB's `CAST(x AS BIGINT)` of a double (duckdb-R9): halves to even, and
an error for NaN, `±∞` and values outside 64 bits, as the model's cast. -/
def duckCastBigint : Value → Outcome
  | .float c => match FloatCode.toIntEven? (FloatCode.canon c) with
    | some i => if inI64 i then .ok (.int i) else .error .badCast
    | none => .error .badCast
  | _ => .ok .null

/-! Lemmas the generated proofs compute with (`generate_lift … using`). -/

variable [Boxes.Ambient]

/-! The reference's `+`, `-` and `*` of doubles: a domain error for `∞ - ∞`
and `0 · ∞`. -/

omit [Boxes.Ambient] in
/-- A `SUM` of integers is an integer (`sumOf`). -/
theorem DuckDBSQL.sumOf_int_vals {vs : List Value} (h : ∀ v ∈ vs, ∃ i, v = .int i) :
    sumOf vs = .int (intSum vs) := by
  rcases sumOf_cases vs with ⟨s, h1, _⟩ | ⟨_, e⟩
  · exfalso
    simp only [allDecOf, Bool.and_eq_true, Bool.not_eq_true', List.isEmpty_eq_false_iff] at h1
    obtain ⟨w, hw⟩ := List.exists_mem_of_ne_nil vs h1.1
    have hd := List.all_eq_true.mp h1.2 w hw
    obtain ⟨i, rfl⟩ := h w hw
    simp [Value.isDecOf] at hd
  · exact e

omit [Boxes.Ambient] in
/-- IEEE division by a zero (D39) is DuckDB's: `±∞` by the two signs, NaN for a
zero or NaN dividend. By the dividend's class and sign, so every condition is
decided before `simp`. -/
theorem DuckDBSQL.fdiv_of_canon_zero {a b : Int} (hb : FloatCode.canon b = 0) :
    FloatCode.fdiv a b = ieeeDivZero a b := by
  have h1 := FloatCode.negZero_eq'; have h2 := FloatCode.negNan_eq'
  have h3 : FloatCode.posInf = 2 * (FloatCode.maxMag : Int) + 3 := FloatCode.posInf_eq
  have h4 : FloatCode.negInf = -(2 * (FloatCode.maxMag : Int) + 3) := FloatCode.negInf_eq
  have h5 := LiftLemmas.nan_eq
  have hnz : FloatCode.negZero < 0 := by omega
  have hnz' : ¬ FloatCode.negZero = 0 := by omega
  unfold FloatCode.fdiv FloatCode.divI ieeeDivZero
  simp only [LiftLemmas.canon_eq_zero_iff, LiftLemmas.canon_eq_nan_iff, FloatCode.isNanCode,
    FloatCode.isInfCode, FloatCode.isZeroCode, FloatCode.infOf, FloatCode.zeroOf, Bool.or_eq_true,
    Bool.and_eq_true, beq_iff_eq, bne_iff_ne, ne_eq]
  rcases (LiftLemmas.canon_eq_zero_iff b).mp hb with rfl | rfl <;>
  by_cases hN : a = FloatCode.nan ∨ a = FloatCode.negNan <;>
  by_cases hZ : a = 0 ∨ a = FloatCode.negZero <;>
  by_cases hp : 0 < a <;> by_cases hn : a < 0 <;>
  simp [hN, hZ, hp, hn, hnz, hnz'] <;> omega

/-! What DuckDB's profile gives for the functions the lift reads, computed
from `Profile.duckdb` (the lift's proofs rewrite with them). -/

theorem DuckDBSQL.duck_fdiv_float (a b : Int) :
    (Profile.duckdb {}).bin .fdiv (.float a) (.float b) =
      .ok (.float (if FloatCode.canon b = 0 then ieeeDivZero a b
        else if nanCase .fdiv a b then FloatCode.nan else FloatCode.fdiv a (FloatCode.canon b))) := by
  by_cases hb : FloatCode.canon b = 0 <;> by_cases hn : nanCase .fdiv a b <;>
    simp [Profile.duckdb, BinFn.onFloats, duckBin, Profile.reference, raiseIf, BinFn.issue, nanIssue,
      LiftLemmas.apply_fdiv_float, hb, hn, Issue.isError]

theorem DuckDBSQL.duck_fmod_float (a b : Int) :
    (Profile.duckdb {}).bin .fmod (.float a) (.float b) =
      .ok (.float (if FloatCode.canon b = 0 ∨ isInfCode a then FloatCode.nan
        else FloatCode.fmod a b)) := by
  by_cases hb : FloatCode.canon b = 0
  · simp [Profile.duckdb, BinFn.onFloats, duckBin, hb]
  · by_cases hi : isInfCode a = true
    · by_cases hn : nanCase .fmod a b
      · simp [Profile.duckdb, BinFn.onFloats, duckBin, hb, hn, hi]
      · simp [Profile.duckdb, BinFn.onFloats, duckBin, Profile.reference, raiseIf, BinFn.issue,
          nanIssue, LiftLemmas.apply_fmod_float, hb, hn, hi, LiftLemmas.fmod_of_inf b hi]
    · have hn : nanCase .fmod a b = false := by simp [nanCase, hi]
      simp [Profile.duckdb, BinFn.onFloats, duckBin, Profile.reference, raiseIf, BinFn.issue,
        nanIssue, LiftLemmas.apply_fmod_float, hb, hn, hi]

theorem DuckDBSQL.duck_arith_float (f : BinFn) (hf : f = .fadd ∨ f = .fsub ∨ f = .fmul) (a b : Int) :
    (Profile.duckdb {}).bin f (.float a) (.float b) =
      .ok (if nanCase f a b then .float FloatCode.nan else f.apply (.float a) (.float b)) := by
  by_cases hn : nanCase f a b <;> rcases hf with rfl | rfl | rfl <;>
    simp [Profile.duckdb, BinFn.onFloats, duckBin, Profile.reference, raiseIf, BinFn.issue, nanIssue,
      hn, Issue.isError]

theorem DuckDBSQL.duck_fadd_float (a b : Int) : (Profile.duckdb {}).bin .fadd (.float a) (.float b) =
    .ok (if nanCase .fadd a b then .float FloatCode.nan else BinFn.apply .fadd (.float a) (.float b)) :=
  DuckDBSQL.duck_arith_float .fadd (.inl rfl) a b
theorem DuckDBSQL.duck_fsub_float (a b : Int) : (Profile.duckdb {}).bin .fsub (.float a) (.float b) =
    .ok (if nanCase .fsub a b then .float FloatCode.nan else BinFn.apply .fsub (.float a) (.float b)) :=
  DuckDBSQL.duck_arith_float .fsub (.inr (.inl rfl)) a b
theorem DuckDBSQL.duck_fmul_float (a b : Int) : (Profile.duckdb {}).bin .fmul (.float a) (.float b) =
    .ok (if nanCase .fmul a b then .float FloatCode.nan else BinFn.apply .fmul (.float a) (.float b)) :=
  DuckDBSQL.duck_arith_float .fmul (.inr (.inr rfl)) a b

theorem DuckDBSQL.duck_fpow_float (a b : Int) :
    (Profile.duckdb {}).bin .fpow (.float a) (.float b) = .ok (.float (if negInfPow a b then
      duckNegInfPow b else if nanCase .fpow a b then FloatCode.nan
      else FloatCode.lift₂ Float.pow a b)) := by
  by_cases hi : negInfPow a b <;> by_cases hn : nanCase .fpow a b <;>
    simp [Profile.duckdb, BinFn.onFloats, duckBin, Profile.reference, raiseIf, BinFn.issue, nanIssue,
      LiftLemmas.apply_fpow_float, hi, hn, Issue.isError]

theorem DuckDBSQL.duck_fmath_float (f : FMath) (a : Int) :
    (Profile.duckdb {}).un (.fmath f) (.float a) = .ok (.float (duckElementary f a)) := by
  cases h : f.apply a <;>
    simp [Profile.duckdb, duckUn, duckElementary, Profile.reference, raiseIf, UnFn.issue, UnFn.apply,
      domainIssue, h]

theorem DuckDBSQL.duck_bin_null_l (f : BinFn) (y : Value) :
    (Profile.duckdb {}).bin f .null y = Profile.reference.bin f .null y := by
  cases y <;> rfl

theorem DuckDBSQL.duck_bin_null_r (f : BinFn) (x : Value) :
    (Profile.duckdb {}).bin f x .null = Profile.reference.bin f x .null := by
  cases x <;> rfl

theorem DuckDBSQL.duck_un_null (f : UnFn) : (Profile.duckdb {}).un f .null = Profile.reference.un f .null :=
  rfl

theorem DuckDBSQL.duck_itof (v : Value) : (Profile.duckdb {}).un .itof v = Profile.reference.un .itof v := by
  cases v <;> rfl

/-! ### The cast of a rounded double (#1655)

Both sides of `CAST(round(x) AS BIGINT)`'s entry, and of `floor`'s and
`ceil`'s, come to `castOut` of the rounded code: the reference's by its
truncating cast, DuckDB's by its half-to-even one, which agree on an integral
argument (`FloatCode.toIntEven?_eq_toInt?`). -/

/-- The rounding's code. -/
def IntRound.code : IntRound → Int → Int
  | .round => FloatCode.round | .floor => FloatCode.floor | .ceil => FloatCode.ceil

theorem DuckDBSQL.ref_ftoi_float (d : Int) : Profile.reference.un .ftoi (.float d) = DuckDBSQL.castOut d := by
  simp only [Profile.reference, raiseIf, UnFn.issue, UnFn.apply, DuckDBSQL.castOut]
  cases FloatCode.toInt? (FloatCode.canon d) with
  | none => rfl
  | some x => by_cases h : inI64 x = true <;> simp [h, Issue.isError]
omit [Boxes.Ambient] in
/-- **DuckDB's cast is the model's cast of the half-even round** (D55). -/
theorem DuckDBSQL.duckCast_eq_castOut_roundEven (c : Int) :
    duckCastBigint (.float c) = DuckDBSQL.castOut (FloatCode.roundEven c) := by
  simp only [duckCastBigint, DuckDBSQL.castOut]
  rw [← FloatCode.canon_roundEven_canon, FloatCode.canon_roundEven (FloatCode.canon_idem c),
    FloatCode.toIntEven?_eq_toInt?_roundEven]
  split <;> simp_all
omit [Boxes.Ambient] in
theorem DuckDBSQL.duckCast_null : duckCastBigint .null = .ok .null := rfl

omit [Boxes.Ambient] in
/-- The cast reads one zero (D31), so IEEE's zero under rounding (D75) is no matter. -/
theorem DuckDBSQL.castOut_ieeeZero (c x : Int) :
    DuckDBSQL.castOut (FloatCode.ieeeZero c x) = DuckDBSQL.castOut x := by
  simp only [DuckDBSQL.castOut, FloatCode.canon_ieeeZero]

theorem DuckDBSQL.ref_rounded_float (r : IntRound) (c : Int) :
    Profile.reference.un r.fn (.float c) >>= Profile.reference.un .ftoi = DuckDBSQL.castOut (r.code c) := by
  cases r
  · simp only [IntRound.fn, IntRound.code, LiftLemmas.ref_fround_float, Outcome.ok_bind,
      DuckDBSQL.ref_ftoi_float, DuckDBSQL.castOut_ieeeZero]
  · exact DuckDBSQL.ref_ftoi_float _
  · simp only [IntRound.fn, IntRound.code, LiftLemmas.ref_fceil_float, Outcome.ok_bind,
      DuckDBSQL.ref_ftoi_float, DuckDBSQL.castOut_ieeeZero]
theorem DuckDBSQL.ref_rounded_null (r : IntRound) :
    Profile.reference.un r.fn .null >>= Profile.reference.un .ftoi = .ok .null := by
  cases r <;> rfl

/-- DuckDB's rounding is the reference's (D75), whose zero the cast reads as one zero. -/
theorem DuckDBSQL.canon_duck_rounded (r : IntRound) (c : Int) :
    ∃ d, (Profile.duckdb {}).un r.fn (.float c) = .ok (.float d) ∧
      FloatCode.canon d = FloatCode.canon (r.code c) := by
  cases r
  · refine ⟨FloatCode.ieeeZero c (FloatCode.round c), ?_, FloatCode.canon_ieeeZero _ _⟩
    simp only [IntRound.fn, Profile.duckdb, duckUn, Option.getD_none]
    exact LiftLemmas.ref_fround_float c
  · exact ⟨FloatCode.floor c, rfl, rfl⟩
  · refine ⟨FloatCode.ieeeZero c (FloatCode.ceil c), ?_, FloatCode.canon_ieeeZero _ _⟩
    simp only [IntRound.fn, Profile.duckdb, duckUn, Option.getD_none]
    exact LiftLemmas.ref_fceil_float c

omit [Boxes.Ambient] in
theorem IntRound.integral (r : IntRound) (c : Int) :
    FloatCode.maxMag < FloatCode.mag (FloatCode.canon (r.code c)) ∨
      FloatCode.K ∣ FloatCode.mag (FloatCode.canon (r.code c)) := by
  cases r <;> simp only [IntRound.code, FloatCode.round, FloatCode.floor, FloatCode.ceil]
  · exact FloatCode.integral_canon_onMag FloatCode.dvd_roundMag FloatCode.dvd_roundMag c
  · exact FloatCode.integral_canon_onMag FloatCode.dvd_floorMag FloatCode.dvd_ceilMag c
  · exact FloatCode.integral_canon_onMag FloatCode.dvd_ceilMag FloatCode.dvd_floorMag c

/-- **DuckDB's cast of its rounding is the model's**: the rounded double is
integral, so half to even is truncation. -/
theorem DuckDBSQL.duck_rounded_float (r : IntRound) (c : Int) :
    (Profile.duckdb {}).un r.fn (.float c) >>= duckCastBigint = DuckDBSQL.castOut (r.code c) := by
  obtain ⟨d, hd, hc⟩ := DuckDBSQL.canon_duck_rounded r c
  rw [hd]
  show duckCastBigint (.float d) = _
  simp only [duckCastBigint, DuckDBSQL.castOut, hc, FloatCode.toIntEven?_eq_toInt? (r.integral c)]
  split <;> simp_all
theorem DuckDBSQL.duck_rounded_null (r : IntRound) :
    (Profile.duckdb {}).un r.fn .null >>= duckCastBigint = .ok .null := by
  cases r <;> rfl
/-- The same, once `duck_un_null` has made DuckDB's `NULL` case the reference's. -/
theorem DuckDBSQL.ref_rounded_null_duckCast (r : IntRound) :
    Profile.reference.un r.fn .null >>= duckCastBigint = .ok .null := by
  cases r <;> rfl

/-- `sign` of an integer, or of a double's code (codes are ordered as their
doubles; NaN's is the largest, and its sign is `0`). -/
def duckSign (x : Int) : Int := if x < 0 then -1 else if 0 < x then 1 else 0

/-- The profile a semantics evaluates DuckDB's functions with: DuckDB's own
(`Profile.duckdb`, default settings), or the reference. -/
def Semantics.profile : Semantics → Profile
  | .duckdb => Profile.duckdb {}
  | .reference => Profile.reference

/-- **What a DuckDB function means, in the model's functions**, for those whose
DuckDB side is a model function under DuckDB's profile: `/` of integers divides
their doubles (F1), DuckDB's `log(x)` is `log10`. Under either semantics the
function is this expression under `Semantics.profile`, so what DuckDB computes
is stated once, by `Profile.duckdb`. The others (`sign`, `greatest`, `least`,
the casts) mean the same under both and are stated in `DuckFn.eval`. -/
def DuckFn.meaning : DuckFn → Option Expr
  | .divInt => some (.bin .fdiv (.un .itof (.field 0)) (.un .itof (.field 1)))
  | .divDouble => some (.bin .fdiv (.field 0) (.field 1))
  | .modDouble => some (.bin .fmod (.field 0) (.field 1))
  | .addDouble => some (.bin .fadd (.field 0) (.field 1))
  | .subDouble => some (.bin .fsub (.field 0) (.field 1))
  | .mulDouble => some (.bin .fmul (.field 0) (.field 1))
  | .elementary f => some (.un (.fmath f) (.field 0))
  | .power => some (.bin .fpow (.field 0) (.field 1))
  | _ => none

/-- What the functions without a meaning in the model's functions give: the
same under both semantics, but for the reference's cast to `BIGINT`. -/
def DuckFn.evalOwn : Semantics → DuckFn → List Value → Outcome
  | _, .signBigint, [.int a] => .ok (.int (duckSign a))
  -- `x > 0 ? 1 : x < 0 ? -1 : 0`: `-0.0` and every NaN give 0 (D31).
  | _, .signDouble, [.float a] =>
    .ok (.int (if FloatCode.canon a = FloatCode.nan then 0 else duckSign (FloatCode.canon a)))
  | _, .greatestBigint, [x, y] => .ok (match x, y with
    | .int a, .int b => .int (if a < b then b else a)
    | .null, v | v, .null => v
    | _, _ => .null)
  -- Compared as DuckDB orders doubles, one zero and every NaN greatest, the
  -- first argument kept among equals (duckdb-float-signs, D31).
  | _, .greatestDouble, [x, y] => .ok (match x, y with
    | .float a, .float b => .float (if FloatCode.canon a < FloatCode.canon b then b else a)
    | .null, v | v, .null => v
    | _, _ => .null)
  | _, .leastBigint, [x, y] => .ok (match x, y with
    | .int a, .int b => .int (if b < a then b else a)
    | .null, v | v, .null => v
    | _, _ => .null)
  | _, .leastDouble, [x, y] => .ok (match x, y with
    | .float a, .float b => .float (if FloatCode.canon b < FloatCode.canon a then b else a)
    | .null, v | v, .null => v
    | _, _ => .null)
  -- DuckDB's cast (R9) under both semantics: the lifted text means DuckDB's value (D54, D55).
  | _, .castDoubleBigint, [a] => duckCastBigint a
  -- DuckDB's cast (R9) of DuckDB's rounding, which may give `-0.0` (R15).
  | .duckdb, .castRoundedBigint r, [a] => (Profile.duckdb {}).un r.fn a >>= duckCastBigint
  | .reference, .castRoundedBigint r, [a] => Profile.reference.un r.fn a >>= Profile.reference.un .ftoi
  | _, .castBigintDouble, [.int a] => .ok (.float (FloatCode.ofInt a))
  | _, _, _ => .ok .null

/-- **The lift's precondition** (U-2026-11-29-d76-division-nonzero, D76): the
arguments at which a lifted function requires what the reference requires, under
DuckDB's semantics too. A double divided by a zero gives DuckDB's `±∞`, where the
reference raises (D76); the lift means DuckDB's value wherever the reference gives
one (D54), so there the meaning is the reference's division by zero. -/
def DuckFn.excepted : DuckFn → List Value → Bool
  | .divDouble, [.float _, .float b] => FloatCode.canon b == 0
  | _, _ => false

/-- What the function gives for its arguments, under the semantics: the
reference's division by zero where `DuckFn.excepted` holds, else its meaning
under the semantics' profile, else `DuckFn.evalOwn`. `NULL` in, `NULL` out, but
for `greatest` and `least`, which skip `NULL`s. -/
def DuckFn.eval (s : Semantics) (f : DuckFn) (xs : List Value) : Outcome :=
  if f.excepted xs then .error .divByZero else
  match f.meaning with
  | some e => e.evalP s.profile xs
  | none => DuckFn.evalOwn s f xs

-- The precondition is where the reference's IEEE division raises by a zero, of
-- either zero, and nowhere else on DuckDB's division (D76).
#guard letI := Boxes.Ambient.none
  [(0 : Int), FloatCode.negZero, FloatCode.one, FloatCode.negOne, FloatCode.posInf,
    FloatCode.nan].all fun a => [(0 : Int), FloatCode.negZero, FloatCode.one, FloatCode.negInf,
    FloatCode.nan].all fun b =>
  DuckFn.excepted .divDouble [.float a, .float b] ==
    (BinFn.issue .fdivIeee (.float a) (.float b) == some Issue.divByZero)

/-! ## Aggregates -/

/-- A DuckDB aggregate at one signature. -/
inductive DuckAgg where
  /-- `avg(x)` of a `BIGINT`: a `DOUBLE`. -/
  | avgBigint
  /-- `sum(x)` of a `DOUBLE` (#341). -/
  | sumDouble
  /-- `avg(x)` of a `DOUBLE` (#341). -/
  | avgDouble
  deriving Repr, DecidableEq, Inhabited

def DuckAgg.all : List DuckAgg := [.avgBigint, .sumDouble, .avgDouble]

def DuckAgg.sql : DuckAgg → String
  | .avgBigint => "avg(BIGINT)"
  | .sumDouble => "sum(DOUBLE)"
  | .avgDouble => "avg(DOUBLE)"

def DuckAgg.arg : DuckAgg → DuckType
  | .avgBigint => .bigint
  | .sumDouble | .avgDouble => .double

def DuckAgg.result : DuckAgg → DuckType
  | .avgBigint | .sumDouble | .avgDouble => .double

/-- What the aggregate gives for its argument's values on a group's rows,
under the semantics. For `avg` of integers under DuckDB's semantics, the
lifted plan's value: the exact sum and the count as doubles, divided once.
DuckDB's own result is one of the doubles `DuckAgg.Allowed` states
(`DuckDB/AvgSet.lean`), which holds this one. The reference's is Substrait's
`avg` of their conversions to doubles (`AggFn.avg`), which rounds as it sums.
Both are `NULL` without values. -/
def DuckAgg.eval : Semantics → DuckAgg → List Value → Value
  | .duckdb, .avgBigint, vs =>
    match vs.filter (· != .null) with
    | [] => .null
    | xs => .float (FloatCode.fdiv (FloatCode.ofInt (intSum xs)) (FloatCode.ofInt xs.length))
  | .reference, .avgBigint, vs => AggFn.apply .avg ((vs.map (UnFn.apply .itof)).filter (· != .null))
  -- DuckDB's `sum` and `avg` of doubles are the reference's: the exact sum, rounded once, NaN and
  -- `±∞` as IEEE has them. What differs is that no measure has a domain error (a lift entry's `noNan`).
  | _, .sumDouble, vs => AggFn.apply .fsum (vs.filter (· != .null))
  | _, .avgDouble, vs => AggFn.apply .avg (vs.filter (· != .null))

/-- The band D52's mark carries on a lifted `avg(BIGINT)` (#1608 12d-4): every
value DuckDB may give is within `nearRel · 2⁻⁵³` of the plan's, relative to
the plan's (`DuckAgg.avgBigint_nearRel`, `DuckDB/AvgSet.lean`). -/
def DuckAgg.nearRel : Nat := 17

/-- The source mark of the aggregate `g` lifted under `s` (D52): `nearRel`
where DuckDB's construct is a set around the plan's value (`avg(BIGINT)`
under DuckDB's semantics), none where the plan states it exactly. The lift
wraps the entry's finish in `.un (.approx k)` (`LiftGen.liftAgg`). -/
def DuckAgg.mark : Semantics → DuckAgg → Option Nat
  | .duckdb, .avgBigint => some DuckAgg.nearRel
  | _, _ => none

end Substrait
