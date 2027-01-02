import Sverify.Core.Issue
import Sverify.Core.Options

/-!
# Option scopes (D34)

Each option differs from the reference only on its scope: a predicate on a
call's arguments and the reference's result, stated here beside the option,
one row per option of `options` in its order. A profile that allows an
option a behaviour the reference does not may give another value than the
reference's at a call only where the call is in that option's scope
(`CallExtra`, `AggExtra` in `core/Sverify/Core/AllowedP.lean`); everywhere else
the call is the reference's. A plan depends on an option only where a call
may be in its scope.

A scope may be wider than where the behaviours differ, never narrower: an
option whose scope is not pinned down yet is in scope at every call
(`true`), as `rounding` is. `sum_order`'s true scope is a sum that is not
exact; it is `true` until the analyses can tell. An engine's own order of
additions, overflow to `±∞` on the way included, is `sum_order`'s
(`FloatSums`), so `agg.fsum`'s `nan_creation` and `float_overflow` are about
the correctly rounded sum. -/

namespace Substrait
variable [Boxes.Ambient]

open Functions (Ctor)

mutual
/-- A NaN of either sign (`FloatCode.isNanCode`), here or inside a list or a
struct: the two are one class (#4441 W24). -/
def Value.hasNaN : Value → Bool
  | .float c => FloatCode.isNanCode c
  | .list vs | .struct vs => Value.anyNaN vs
  | _ => false

def Value.anyNaN : List Value → Bool
  | [] => false
  | v :: vs => v.hasNaN || Value.anyNaN vs
end

mutual
/-- A double zero, `0.0` or `-0.0` (`FloatCode.isZeroCode`), here or inside
a list or a struct: where an engine's `-0.0` may arise or matter. -/
def Value.hasZero : Value → Bool
  | .float c => FloatCode.isZeroCode c
  | .list vs | .struct vs => Value.anyZero vs
  | _ => false

def Value.anyZero : List Value → Bool
  | [] => false
  | v :: vs => v.hasZero || Value.anyZero vs
end

/-- A list, or a struct, whose fields may be lists: where a NULL element's
place in an order can matter (`list_null_order`, #2439). -/
def Value.mayList : Value → Bool
  | .list _ | .struct _ => true
  | _ => false

/-- A finite double, or a value that is not a double. The code is read
canonically: `-0.0` is finite (#4441 W10). -/
def Value.finiteOrOther : Value → Bool
  | .float c => isFiniteCode (FloatCode.canon c)
  | _ => true

/-- The reference's result of a call. -/
def Functions.Ctor.result : Ctor → List Value → Value
  | .un f, [v] => f.apply v
  | .bin f, [v, w] => f.apply v w
  | .agg f, vs => f.apply vs
  | _, _ => .null

/-- The issue the reference reports at a call (`Safety.lean`). -/
def Functions.Ctor.issue : Ctor → List Value → Option Issue
  | .un f, [v] => f.issueAll v
  | .bin f, [v, w] => f.issueAll v w
  | _, _ => none

/-- A zero divisor: an integer `0`, or a double `0.0` or `-0.0`, where the
reference raises (D31). -/
def divisorZero : List Value → Bool
  | [_, .int 0] => true
  | [_, .float c] => FloatCode.canon c == 0
  | _ => false

/-- A quotient of operands of opposite signs with a remainder: where
`FLOOR` and `TRUNCATE` division differ. Doubles are read by their canonical codes: a
zero of either sign has no sign here (#4441, ruling 510). -/
def floorDiffers : List Value → Bool
  | [.int a, .int b] => decide (a * b < 0) && a.tmod b != 0
  | [.float a, .float b] => decide (FloatCode.canon a * FloatCode.canon b < 0)
  -- Decimals, which the parser brings to one scale (D62): their unscaled integers.
  | [x, y] => match x.unscaled?, y.unscaled? with
    | some a, some b => decide (a * b < 0) && a.tmod b != 0
    | _, _ => false
  | _ => false

/-- The digits of a decimal `SUM` of `m`'s argument: the result's precision,
ten more digits than the argument's and at most 38 (`Measure.kind`, #27).
None for an integer `SUM`. -/
def Measure.sumDigits (m : Measure) : Option Nat :=
  match m.arg with
  | .un (.decimal p _) _ => some (min 38 (p + 10))
  | _ => none

/-- Does a `SUM` with result digits `q` (`Measure.sumDigits`) fit its type: 64 bits for
integers, the result's precision for decimals (#316)? -/
def sumFits : Option Nat → Int → Bool
  | some q, i => fitsDigits q i
  | none, i => inI64 i

/-- Does a `SUM` of `m`'s argument fit its type (`sumFits`)? -/
def Measure.sumOk (m : Measure) (i : Int) : Bool := sumFits m.sumDigits i

/-- The fewest digits a decimal `SUM`'s result has (`Measure.sumDigits` of a
`DECIMAL(1, s)`). An aggregate's scope takes them where it is not told its measure's
digits: every type a `SUM` may have, 64 bits included, holds them, so that scope is the
widest (ruling 311). -/
def minSumDigits : Nat := 11

/-- A literal without lists or structs. -/
def Value.scalar : Value → Bool
  | .list _ | .struct _ => false
  | _ => true

/-- `=` and `<` against a scalar read the other side's canonical value
(ruling 305, N1). -/
theorem cmp_canonV_left {f : BinFn} (hf : f = .eq ∨ f = .lt) (w : Value) {v : Value}
    (hv : v.scalar = true) : BinFn.apply f w.canonV v = BinFn.apply f w v := by
  rcases hf with rfl | rfl <;> cases w <;> cases v <;>
    simp_all [Value.scalar, Value.canonV, BinFn.apply, FloatCode.canon_idem]

theorem cmp_canonV_right {f : BinFn} (hf : f = .eq ∨ f = .lt) (w : Value) {v : Value}
    (hv : v.scalar = true) : BinFn.apply f v w.canonV = BinFn.apply f v w := by
  rcases hf with rfl | rfl <;> cases w <;> cases v <;>
    simp_all [Value.scalar, Value.canonV, BinFn.apply, FloatCode.canon_idem]

/-- Is the call `=` or `<` of two scalars? It reads no zero's sign: the
reference compares canonical values (`cmp_canonV_left`, `cmp_canonV_right`),
IEEE's `==` and `<` hold `-0.0` and `0.0` equal, and so does every engine
(`duckdb-float-signs`, `polars-zero-order`, `spark-zero-order`; ruling 305). A
list or struct argument may still tell its elements' zeros apart. -/
@[simp] def scalarCmp : Ctor → List Value → Bool
  | .bin .eq, [a, b] | .bin .lt, [a, b] => a.scalar && b.scalar
  | _, _ => false

/-- Does a call of `c` read only nullness or booleans? `NOT`, `IS NULL`,
`AND` and `OR` compare, order and show no value, so a zero of either sign
gives them alike (ruling 282, C1), and so does a NaN (ruling 331:
duckdb-nan-is-null, polars-nan-is-null, spark-nan-is-null). `zero_sign`,
`nan_equality`, `nan_order` and `nan_kind` leave them out. -/
def Functions.Ctor.valueBlind : Ctor → Bool
  | .un .not | .un .isNull | .bin .and | .bin .or => true
  | _ => false

/-- Does a call of `c` read a string position? Not `starts_with`, `ends_with`,
`LIKE` and `replace`, whose results name no position (ruling 282, P3); every other
function of the groups that take `string_positions` does, closed by default. -/
def positionReads : Ctor → Bool
  | .bin .startsWith | .bin .endsWith | .bin .like | .un (.replace _ _) => false
  | _ => true

/-- Does a call of `c` read `empty_group_aggregates`? The aggregates an engine renders
through a sum, whose value of no values is the sum's: `SUM` of integers and of doubles,
`array_agg`, and the integer `AVG` (F329); and `string_agg`, whose value of no values an engine
may give as the empty string (ruling 626, amendment B). A double `AVG` the engine computes itself
does not read it (ruling 414, part 6). A window reads the option through the same
predicate, so its double `AVG` rests on the window translation, a trusted reader; if
windows get a read of their own, the windowed `AVG` takes its proved guard back (H8). -/
def emptyReads : Ctor → Bool
  | .agg .sum | .agg .fsum | .agg .collect | .agg .iavg | .agg (.concat _) => true
  | _ => false

/-- **The scope of option `o`** at a call of `c` on `args` (an aggregate's
values for `.agg`): where its behaviours may differ from the reference
(D34). A `SUM`'s type is its measure's: `sumDigits` are the measure's digits
(`Measure.sumDigits`), the fewest a decimal `SUM` has where they are not known. -/
def optionScope (o : String) (c : Ctor) (args : List Value)
    (sumDigits : Option Nat := some minSumDigits) : Bool :=
  let iss := c.issue args
  let r := c.result args
  let isAgg := match c with | .agg _ => true | _ => false
  match o with
  -- Integers and decimals: the exact result outside the type's range. A `SUM`'s is its own
  -- (`sumFits`, ruling 311); the other aggregates' are 64 bits.
  | "overflow" => iss == some .overflow || iss == some .wraps || iss == some .sumWraps ||
      (isAgg && !sumFits (if c == .agg .sum then sumDigits else none) (intSum args))
  | "on_division_by_zero" => divisorZero args
  | "division_type" => floorDiffers args
  | "min_mod_neg_one" => match args with
    | [.int a, .int b] => b == -1 && decide (a ≤ -2 ^ 63)
    | _ => false
  | "shift_range" => true
  | "decimal_rescale" => true
  -- Doubles.
  | "rounding" => true
  | "on_domain_error" => iss == some .domain
  | "on_log_zero" => iss == some .domain
  -- The arguments are not NaN and the IEEE result is: `∞ − ∞`, `0 · ∞`,
  -- `∞ / ∞`, `fmod(±∞, y)` (`nanCase`), `0 / 0`, `fmod(x, 0)`, and an
  -- aggregate's (`AggFn.nanCase`).
  | "nan_creation" => match c, args with
    -- Zeros by their canonical codes: `-0.0` is a zero too (D31).
    | .bin f, [.float a, .float b] => nanCase f a b || (f == .fmod && FloatCode.canon b == 0) ||
        ((f == .fdiv || f == .fdivIeee) && FloatCode.canon a == 0 && FloatCode.canon b == 0)
    | .agg f, vs => !Value.anyNaN vs && f.nanCase vs
    | _, _ => false
  -- A zero argument or a zero result (underflow, `x − x`, a sum rounding to
  -- zero), at a call that can show its sign: not `=` or `<` of scalars.
  | "zero_sign" => !c.valueBlind && !scalarCmp c args && (Value.anyZero args || r.hasZero)
  -- The reference's result is a zero (`round(-0.4)`, `ceil(-0.4)`); for `atan2`, a zero `y`,
  -- whose result is a zero where it does not raise. An underflow keeps its sign on every
  -- engine probed, so it is out of scope (rulings 317, 318).
  | "round_zero_sign" => match c, args with
    | .bin .fatan2, [.float y, _] => FloatCode.isZeroCode y
    | _, _ => r.hasZero
  -- `power` of `±1` to `±∞`, or of `1` to NaN (D40).
  | "pow_one_inf" => match c, args with
    | .bin .fpow, [.float a, .float b] => powOneInf a b
    | _, _ => false
  -- A NaN argument, at a call that reads values (`Ctor.valueBlind`).
  | "nan_equality" => !c.valueBlind && Value.anyNaN args
  | "nan_order" => !c.valueBlind && Value.anyNaN args
  | "nan_kind" => !c.valueBlind && (Value.anyNaN args || r.hasNaN)
  -- Strings, dates and lists.
  | "negative_start" => args.any fun | .int a => decide (a < 0) | _ => false
  | "zero_start" => match args with
    | [_, .int a] => a == 0
    | _ => false
  | "substring_range" => iss == some .domain
  | "non_ascii_text" => iss == some Issue.nonAscii
  | "case_mapping" => iss == some Issue.caseDiffers
  | "case_sensitivity" => true
  | "char_set" => true
  | "null_handling" => args.any (· == .null)
  | "date_range" => iss == some .overflow
  -- Months added to a TIME, which the parser refuses (`Parse.temporalArith`): no call.
  | "time_interval_months" => false
  -- A list among the arguments: `MIN`, `MAX` and `list_lt` of anything else order no list (#2439).
  | "list_null_order" => args.any Value.mayList
  -- Aggregates, windows and relations.
  | "sum_order" => true
  | "stat_algo" => true
  | "window_sum_algo" => true
  -- The reference's NULL branches and the one-value population variance of a
  -- NaN or an infinity (`AggFn.degenerate`, ruling 295).
  | "stat_degenerate" => match c with
    | .agg f => f.degenerate args
    | _ => true
  -- An `AVG` with an integer result (`AggFn.iavg`): a `SUM` never meets it.
  | "avg_int_result" => c == .agg .iavg
  | "quantile_interp" => true
  | "tie_pick" => true
  | "tie_order" => true
  | "null_order" => true
  | "clustered" => true
  | "float_to_int" => true
  | "cast_failure" => iss == some .badCast
  | "distribution" => true
  | "empty_group_aggregates" => emptyReads c && args.isEmpty
  -- A NULL among an aggregate's values (D78). `MeasureExtra` reads it on the
  -- values the measure keeps, NULLs included; `Measure.inputs` has none.
  | "agg_nulls" => isAgg && args.any (· == .null)
  -- Finite arguments, an infinite correctly rounded result.
  | "float_overflow" => iss == some .infinite ||
      (isAgg && args.all Value.finiteOrOther && r.isInf)
  | "string_positions" => positionReads c
  | _ => true

/-- Can option `o` apply to a call of `c` at all? A call reads only its
group's options that apply to it (`ctorReads`). `time_interval_months` is
months added to a TIME, which the parser refuses (`Parse.temporalArith`), so
it applies to no call: `addMonths` adds them to a date or a timestamp. -/
def optionApplies (o : String) (c : Ctor) : Bool :=
  match o with
  | "avg_int_result" => c == .agg .iavg
  | "empty_group_aggregates" => emptyReads c
  | "agg_nulls" => match c with | .agg _ => true | _ => false
  | "zero_sign" => !c.valueBlind
  | "string_positions" => positionReads c
  | "time_interval_months" => false
  | _ => true

-- The value-blind functions read no NaN (ruling 331): `IS NULL` of a NaN is in
-- none of the three NaN scopes, and `=` of a NaN is in each.
#guard letI := Boxes.Ambient.none; ["nan_equality", "nan_order", "nan_kind"].all fun o =>
  !optionScope o (.un .isNull) [.float FloatCode.nan] && optionScope o (.bin .eq) [.float FloatCode.nan, .float (FloatCode.ofInt 1)]

-- `division_type` reads a double's class: neither zero has a sign to differ by, over a divisor
-- of either sign, while `-4.0 % 2.0` is in its scope.
#guard letI := Boxes.Ambient.none
  let d (f : Float) : Value := .float (FloatCode.ofFloat f)
  [0.0, -0.0].all (fun z => [5.0, -5.0].all fun y =>
    !optionScope "division_type" (.bin .fmod) [d z, d y]) &&
    optionScope "division_type" (.bin .fmod) [d (-4.0), d 2.0]
-- The scopes read a double's class: the negative NaN is a NaN (#4441 W24), and `-0.0` is a
-- finite value beside two whose sum overflows, as `0.0` is (W10).
#guard letI := Boxes.Ambient.none; ["nan_equality", "nan_order", "nan_kind"].all fun o =>
  [FloatCode.negNan, FloatCode.nan].all fun c => optionScope o (.bin .eq) [.float c, .float c]
#guard letI := Boxes.Ambient.none; [FloatCode.negZero, 0].all fun z =>
  let big := Value.float (FloatCode.ofFloat 1.7e308)
  optionScope "float_overflow" (.agg .fsum) [big, big, .float z]

-- Date arithmetic does not read `time_interval_months` (#2545).
#guard letI := Boxes.Ambient.none; [Ctor.bin .dateAdd, .un (.addMonths 1 false), .un (.addMonths 1 true), .bin .dateDiff,
  .un (.bucket 1 0)].all fun c => !optionApplies "time_interval_months" c

/-- An option applies wherever a call may be in its scope. -/
theorem optionApplies_of_scope {o : String} {c : Ctor} {args : List Value} {q : Option Nat}
    (h : optionScope o c args q = true) : optionApplies o c = true := by
  unfold optionApplies
  split
  · simpa [optionScope] using h
  · simp only [optionScope, Bool.and_eq_true] at h; exact h.1
  · cases c <;> simp_all [optionScope]
  · simp only [optionScope, Bool.and_eq_true] at h; exact h.1.1
  · simpa [optionScope] using h
  · simp [optionScope] at h
  · rfl

/-- The options whose scope is stated above, in the catalogue's order. -/
def scopedOptions : List String :=
  ["overflow", "on_division_by_zero", "division_type", "min_mod_neg_one", "shift_range",
   "decimal_rescale", "rounding", "on_domain_error", "on_log_zero", "nan_creation", "zero_sign",
   "round_zero_sign", "pow_one_inf", "nan_equality", "nan_order", "nan_kind", "negative_start", "zero_start",
   "substring_range",
   "non_ascii_text", "case_mapping",
   "case_sensitivity", "char_set", "null_handling", "date_range", "time_interval_months",
   "list_null_order", "sum_order", "stat_algo", "window_sum_algo", "stat_degenerate",
   "avg_int_result", "quantile_interp", "tie_pick", "tie_order", "null_order", "clustered",
   "float_to_int", "cast_failure", "distribution", "empty_group_aggregates", "agg_nulls",
   "float_overflow", "string_positions"]

-- Every option of the catalogue has its scope here, and nothing else does.
#guard options.map (·.id) == scopedOptions

-- A profile transfer reads an option by group (`ctorReads`), so
-- `non_ascii_text` and `case_mapping` sit on the groups whose functions can report
-- `nonAscii` and `caseDiffers` (D43, D51): a call reads an option exactly when its
-- constructor has an arm for that issue. A regular expression reports by its pattern
-- (`classesDiffer`), so it is tried with a class; the texts are one the case mapping
-- treats alike on every engine and the text of each raise set (`ß`, `Σ`).
#guard letI := Boxes.Ambient.none;
  Functions.strings.all fun r =>
    [("non_ascii_text", Issue.nonAscii), ("case_mapping", Issue.caseDiffers)].all fun (o, i) =>
      match r.ctor with
      | none => !((Functions.groups.lookup r.group).getD []).contains o
      | some c =>
        let probe := match c with
          | .un (.regexMatch _) => Ctor.un (.regexMatch "\\d")
          | .un (.regexExtract _ _) => .un (.regexExtract "\\d" 0)
          | .un (.regexReplace _ _ _) => .un (.regexReplace "\\d" "" false)
          | c => c
        let reports := ["é", "ß", "Σ"].any fun t => match probe with
          | .un f => f.issue (.str t) == some i
          | .bin f => f.issue (.str t) (.str t) == some i
          | _ => false
        let reads := match Functions.rowOf probe with
          | some row => (((Functions.groups.lookup row.group).getD []).filter (optionApplies · probe)).contains o
          | none => false
        reports == reads

-- `list_null_order` is in scope where an argument is a list (#2439): a `MAX` of lists, not of
-- integers.
#guard letI := Boxes.Ambient.none;
  optionScope "list_null_order" (.agg .max) [.list [.int 1, .null], .list [.int 1]] &&
    !optionScope "list_null_order" (.agg .max) [.int 1, .int 2, .null]

-- `=` and `<` of two scalars read no zero's sign (ruling 305, N2), so `x = NaN` is exact under
-- a table with `zero_sign = IEEE`; of a list holding `-0.0`, and in arithmetic, they still do.
#guard letI := Boxes.Ambient.none;
  !optionScope "zero_sign" (.bin .eq) [.float FloatCode.negZero, .float 0] &&
    !optionScope "zero_sign" (.bin .lt) [.float FloatCode.negZero, .float 0] &&
    optionScope "zero_sign" (.bin .eq) [.list [.float FloatCode.negZero], .list [.float 0]] &&
    optionScope "zero_sign" (.bin .fadd) [.float FloatCode.negZero, .float 0]

-- `atan2` of a zero `y` is in `round_zero_sign`'s scope; of another `y` it is not, an underflow
-- to `-0.0` included (rulings 317, 318).
#guard letI := Boxes.Ambient.none;
  optionScope "round_zero_sign" (.bin .fatan2) [.float FloatCode.negZero, .float FloatCode.one] &&
    optionScope "round_zero_sign" (.bin .fatan2) [.float 0, .float FloatCode.one] &&
    !optionScope "round_zero_sign" (.bin .fatan2) [.float FloatCode.one, .float FloatCode.one] &&
    !optionScope "round_zero_sign" (.bin .fatan2)
      [.float (FloatCode.ofFloat (-1e-300)), .float (FloatCode.ofFloat 1e300)]

/-- At a `SUM`, `overflow`'s scope is where the sum leaves its measure's type: the
reference's own test (`Measure.sumOk`, ruling 311). -/
theorem optionScope_sum (m : Measure) (vs : List Value) :
    optionScope "overflow" (.agg .sum) vs m.sumDigits = !m.sumOk (intSum vs) := by
  simp [optionScope, Functions.Ctor.issue, Measure.sumOk]

/-- Only a `SUM` reads the digits. -/
theorem optionScope_sumDigits {o : String} {c : Ctor} {args : List Value} (h : c ≠ .agg .sum)
    (q q' : Option Nat) : optionScope o c args q = optionScope o c args q' := by
  have hc : (c == .agg .sum) = false := by simpa using h
  simp only [optionScope, hc, Bool.false_eq_true, ↓reduceIte]

-- Ruling 311: a `DECIMAL(15,2)` `SUM` (25 digits) past 2^63 unscaled is not in scope, past
-- 10^25 it is; a `DECIMAL(5,2)` one (15 digits) is at 10^16; an integer one past 2^63
-- is, and at 2^63 − 1 is not.
#guard letI := Boxes.Ambient.none;
  let dec (q : Nat) (i : Int) := optionScope "overflow" (.agg .sum) [.dec 2 i] (some q)
  let int (i : Int) := optionScope "overflow" (.agg .sum) [.int i] none
  !dec 25 (2 ^ 63) && dec 25 (10 ^ 25) && dec 15 (10 ^ 16) && int (2 ^ 63) && !int (2 ^ 63 - 1)

-- `pow_one_inf` is `power`'s alone (D40): it sits on the group of `power` and on no other, and
-- `atan2`, whose `zero_sign` is not the unary functions', has a group of its own (ruling 163).
#guard (Functions.groups.filter fun (_, os) => os.contains "pow_one_inf").map (·.1) == ["fp.pow"]
#guard (Functions.all.filter (·.group == "fp.pow")).map (·.name) == ["power"]
#guard (Functions.all.filter (·.group == "fp.atan2")).map (·.name) == ["atan2"]

end Substrait
