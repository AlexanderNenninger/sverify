import Sverify.Core.Profile

/-!
# DuckDB's functions as a profile (#185)

What DuckDB's scalar functions give, under its settings (`Profile.duckdb`,
from `engines/duckdb/facts/`): DuckDB's own function where a fact records a
difference from the reference, and elsewhere the reference's function,
which is trusted and tested. The module also holds the
functions the SQL printer writes through the lowering's entry
(`BinFn.duckdbWritten`, `UnFn.duckdbWritten`). Definitions over the core alone,
so the lowering's lemmas and the engine tables need not wait for the analysis;
the profile as written (`Profile.duckdbWritten`, from the lowering) and the
soundness of running a verified plan on it (`Rel.duckdb_sound`) are in
`DuckDB/Profile.lean`.
-/

namespace Substrait

/-- The DuckDB settings its profile depends on. -/
structure DuckDBSettings where
  /-- `error_on_division_by_zero`, on by default since DuckDB 2.0: integer
  `//` and `%` by zero raise, else give NULL (`engines/duckdb/facts/`,
  R2, R3). Doubles follow it only with `ieeeOps` off. -/
  errorOnDivZero : Bool := true
  /-- `ieee_floating_point_ops`, on by default: doubles follow IEEE 754, so
  `x / 0.0` is `±∞` or NaN, `x % 0.0` NaN, and the elementary functions are NaN
  outside their domains (R5, R15). Off, these raise. -/
  ieeeOps : Bool := true

/-- Integer `//` and `%`, and double `/` and `%`. -/
def BinFn.divides : BinFn → Bool
  | .idiv | .imod | .fdiv | .fmod => true
  | _ => false

/-- `x / y` in IEEE arithmetic for a zero `y` (`0.0` or `-0.0`): NaN for a
zero or NaN `x`, else `±∞` by the signs of `x` and `y` (R5). The cases are
stated, not left to native floats, so that proofs can see them. -/
def ieeeDivZero (x y : Int) : Int :=
  if FloatCode.canon x = 0 ∨ FloatCode.canon x = FloatCode.nan then FloatCode.nan
  else if decide (0 < x) = decide (y = 0) then FloatCode.posInf else FloatCode.negInf

/-- A logarithm (`ln`, `log10`, `log2`)? -/
def FMath.isLog : FMath → Bool
  | .ln | .log10 | .log2 => true
  | _ => false

/-- DuckDB's elementary function of a double (DuckDB 2.0): the function in its
domain (`FMath.apply`); outside it, `-∞` for a logarithm of zero and NaN
otherwise (`sqrt(-1)`, `asin(2)`, `sin(±∞)`). -/
def duckElementary (f : FMath) (x : Int) : Int :=
  match f.apply x with
  | some r => r
  -- C's `log(±0.0)` is `-∞` (D31: `-0.0` is a zero).
  | none => if f.isLog ∧ FloatCode.canon x = 0 then FloatCode.negInf else FloatCode.nan

/-- DuckDB's `power(-∞, y)` for a finite `y` that is not an integer
(`negInfPow`): IEEE 754's `+∞` for `y > 0` and `0` for `y < 0`, under any
`ieee_floating_point_ops` (probed on DuckDB 2.0.0, fact duckdb-R15-power-neginf). -/
def duckNegInfPow (y : Int) : Int := if 0 < y then FloatCode.posInf else 0

/-- A zero divisor under `error_on_division_by_zero` (integers) or with
`ieeeOps` off (doubles): an error, or NULL. -/
def duckZero (s : DuckDBSettings) : Outcome :=
  if s.errorOnDivZero then .error .divByZero else .ok .null

/-- DuckDB's `<<` (R15): a negative shift or a negative operand raises, a shift
of 64 or more is `0` for `0` and raises otherwise, and so does shifting out a
bit; Substrait's `shift_left` drops them. -/
def duckShl (a b : Int) : Outcome :=
  if b < 0 ∨ a < 0 then .error .domain
  else if 64 ≤ b then (if a = 0 then .ok (.int 0) else .error .domain)
  else if 2 ^ 63 ≤ a * 2 ^ b.toNat then .error .overflow
  else .ok (.int (a * 2 ^ b.toNat))

/-- The functions of doubles among `duckBin`'s; the others take integers. -/
def BinFn.onFloats : BinFn → Bool
  | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fmod | .fpow | .fatan2 => true
  | _ => false

/-- **DuckDB's binary functions** on non-NULL arguments where they differ from
the reference (`none`: as the reference), from the probes of
`engines/duckdb/replay/probes.json` (FACTS R15). -/
def duckBin (s : DuckDBSettings) : BinFn → Int → Int → Option Outcome
  | .idiv, _, b => if b = 0 then some (duckZero s) else none
  -- `MIN % -1` overflows in DuckDB, as `MIN // -1` does (R3).
  | .imod, a, b =>
    if b = 0 then some (duckZero s)
    else if b = -1 ∧ a = -2 ^ 63 then some (.error .overflow) else none
  -- `∞ - ∞`, `0 · ∞`, `∞ / ∞`: NaN under any setting.
  | .fadd, a, b => if nanCase .fadd a b then some (.ok (.float FloatCode.nan)) else none
  | .fsub, a, b => if nanCase .fsub a b then some (.ok (.float FloatCode.nan)) else none
  | .fmul, a, b => if nanCase .fmul a b then some (.ok (.float FloatCode.nan)) else none
  -- DuckDB's `/` and `%` of doubles: by `0.0` or `-0.0` (equal in IEEE
  -- arithmetic), IEEE's `±∞` or NaN, or as integers without `ieeeOps`.
  | .fdiv, a, b =>
    if FloatCode.canon b = 0 then some (if s.ieeeOps then .ok (.float (ieeeDivZero a b)) else duckZero s)
    else if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  -- IEEE division (D39) is DuckDB's own `/`: by a zero IEEE's `±∞`, or NaN at
  -- `0 / 0`, where the reference raises (D76); NaN for `∞ / ∞`. Without
  -- `ieeeOps`, by a zero as `/` is (#4441 W19).
  | .fdivIeee, a, b =>
    if FloatCode.canon b = 0 then
      some (if s.ieeeOps then .ok (.float (FloatCode.fdiv a b)) else duckZero s)
    else if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  | .fmod, a, b =>
    if FloatCode.canon b = 0 then some (if s.ieeeOps then .ok (.float FloatCode.nan) else duckZero s)
    else if nanCase .fmod a b then some (.ok (.float FloatCode.nan)) else none
  -- `(-∞) ^ y` for a finite `y` that is not an integer: IEEE's `+∞` or `0`,
  -- under any setting, where the reference raises (`negInfPow`).
  | .fpow, a, b =>
    if negInfPow a b then some (.ok (.float (duckNegInfPow b)))
    else if s.ieeeOps then (if nanCase .fpow a b then some (.ok (.float FloatCode.nan)) else none)
    -- Without IEEE operations `0 ^ y` raises for a negative `y` (the reference: `∞`),
    -- either zero for either (`power('-0', -1)` raises, `power(0, '-0')` is 1).
    else if FloatCode.canon a = 0 ∧ FloatCode.canon b < 0 then some (.error .domain) else none
  -- `atan2` of two zeros: `0` for `(0.0, 0.0)`, else C's `atan2`, signed by
  -- the zeros' signs; of a zero and a negative `x`, `±π`, where the reference
  -- raises (D76).
  | .fatan2, a, b =>
    if a = 0 ∧ b = 0 then some (.ok (.float 0))
    else if FloatCode.canon a = 0 ∧ FloatCode.canon b ≤ 0 then
      some (.ok (.float (FloatCode.lift₂ Float.atan2 a b)))
    else none
  | .bit .shl, a, b => some (duckShl a b)
  | .bit .shr, _, b => if b < 0 ∨ 64 ≤ b then some (.ok (.int 0)) else none
  | _, _, _ => none

/-- The model's `CAST(x AS BIGINT)` of the double `d`: truncation toward zero,
`badCast` for NaN, `±∞` and outside 64 bits. -/
def DuckDBSQL.castOut (d : Int) : Outcome :=
  match FloatCode.toInt? (FloatCode.canon d) with
  | some i => if inI64 i then .ok (.int i) else .error .badCast
  | none => .error .badCast

/-- The model's `TRY_CAST(x AS BIGINT)` of the double `d`: `NULL` where
`castOut` raises. -/
def DuckDBSQL.castOrNull (d : Int) : Value :=
  match FloatCode.toInt? (FloatCode.canon d) with
  | some i => if fitsBits 64 i then .int i else .null
  | none => .null

/-- **DuckDB's unary functions** where they differ from the reference: with
`ieeeOps`, an elementary function outside its domain is NaN, or `-∞` for a
logarithm of zero (R15). -/
def duckUn (s : DuckDBSettings) : UnFn → Int → Option Outcome
  | .fmath f, x =>
    if s.ieeeOps ∧ f.apply x = none then some (.ok (.float (duckElementary f x))) else none
  -- `round`, `round_even`, `ceil` and `round(x, d)` are the reference's, `round(x, d)`
  -- as the SQL printer writes it (the formula at 1 to 22 digits, duckdb-round-digits-3):
  -- a negative value that rounds to zero is IEEE's `-0.0` on both (duckdb-R15-round, D75).
  -- `CAST` of a double to an integer rounds half to even (duckdb-R9, ruling 284
  -- D2), where the reference truncates: the lowering truncates first.
  | .ftoi, x => some (DuckDBSQL.castOut (FloatCode.roundEven x))
  | .ftoiOrNull, x => some (.ok (DuckDBSQL.castOrNull (FloatCode.roundEven x)))
  | _, _ => none

/-- **Where `Profile.duckdb`'s decimal cast to an integer keeps the reference's value
though DuckDB computes another** (ruling 290's P2): a decimal that is not an integer at
scale `k`, which DuckDB's `CAST` rounds half away from zero (duckdb-R9) where the
reference truncates. Covered by an option (`cast.num`'s `float_to_int`), the profile
statement deferred for proof cost. The lowering never casts such a value
(`Lowering.dtrunc_native_not_excepted`). -/
def DuckDB.dtruncExcepted (k : Nat) (v : Value) : Bool :=
  match v.unscaled? with
  | some u => !decide (u % 10 ^ k = 0)
  | none => false

variable [Boxes.Ambient]
/-- **DuckDB's profile**: what DuckDB 2.0 computes under the settings `s`.
Where a fact records a difference from the reference (`duckBin`, `duckUn`,
probed by `sverify_dev.probe`), the profile states DuckDB's own function;
elsewhere it takes the reference's function, which is trusted and tested.
On decimals it states the SQL the printer writes (a cast to the plan's type
around each operation, `TRUNC` before a cast to an integer, the exact cast to a
double), not DuckDB's own decimal functions: those compensations are tested,
and the decimal rows of `Profile.duckdb.obs` stay tracking #1985 (ruling 185). -/
def Profile.duckdb (s : DuckDBSettings) : Profile where
  un f v := match v with
    | .float x => (duckUn s f x).getD (Profile.reference.un f v)
    | _ => Profile.reference.un f v
  bin f v w := match v, w with
    | .float x, .float y =>
      if f.onFloats then (duckBin s f x y).getD (Profile.reference.bin f v w)
      else Profile.reference.bin f v w
    | .int x, .int y =>
      if f.onFloats then Profile.reference.bin f v w
      else (duckBin s f x y).getD (Profile.reference.bin f v w)
    | _, _ => Profile.reference.bin f v w

/-- A function without a row in `duckUn` is the reference's: the identity
template, proved once for every such function, so the generated lowering
needs no entry of its own for it (#2529). -/
theorem Profile.duckdb_un_same {s : DuckDBSettings} {f : UnFn} (h : ∀ x, duckUn s f x = none)
    (v : Value) : (Profile.duckdb s).un f v = Profile.reference.un f v := by
  cases v <;> first | rfl | simp only [Profile.duckdb, h, Option.getD_none]

/-- `Profile.duckdb_un_same` of a function without a row in `duckBin`. -/
theorem Profile.duckdb_bin_same {s : DuckDBSettings} {f : BinFn}
    (h : ∀ x y, duckBin s f x y = none) (v w : Value) :
    (Profile.duckdb s).bin f v w = Profile.reference.bin f v w := by
  cases v <;> cases w <;> first | rfl | simp only [Profile.duckdb, h, Option.getD_none, ite_self]

/-- DuckDB's `%` by a positive divisor is the reference's (the wrap-around
schema computes with it, `LoweringSearch.duckdbSchemas`). -/
theorem Profile.duckdb_imod_pos (s : DuckDBSettings) (a m : Int) (hm : 0 < m) :
    (Profile.duckdb s).bin .imod (.int a) (.int m) = Profile.reference.bin .imod (.int a) (.int m) := by
  have h0 : m ≠ 0 := by omega
  have h1 : m ≠ -1 := by omega
  simp [Profile.duckdb, duckBin, BinFn.onFloats, h0, h1]

/-- Where DuckDB raises though the reference gives a value (R15): `MIN % -1`,
and `<<` of a negative number or shifting out a bit. The SQL printer writes
these through their entries in DuckDB's lowering, checked or not
(`Lowering.duckdb`: `imod` as `0` at `-1`, `<<` as a wrapping product), which
are exact (`Profile.duckdbWritten`, `DuckDB/Profile.lean`). -/
def BinFn.duckdbWritten : BinFn → Bool
  | .imod | .bit .shl => true
  | _ => false

/-- The casts of a double to an integer, which the SQL printer truncates first,
through their entries in DuckDB's lowering (`Lowering.ftoiTruncT`, ruling 284). -/
def UnFn.duckdbWritten : UnFn → Bool
  | .ftoi | .ftoiOrNull => true
  | _ => false

end Substrait
