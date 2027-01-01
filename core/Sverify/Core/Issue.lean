import Sverify.Core.Rel

/-!
# The issue model

What goes wrong when a function runs on a row (`Issue`, `UnFn.issue`,
`BinFn.issue`, `Expr.issues`): where the reference raises, and an error
allows any engine's answer. Which rows an engine evaluates an expression on,
and the analysis that over-approximates the issues of a plan
(`Rel.HasIssue`, `Rel.mayIssues`), are in `analysis/Sverify/Analysis/Safety.lean`.
-/

namespace Substrait
variable [Boxes.Ambient]

open FloatCode (minI64 maxI64 castLo castHi)

inductive Issue where
  /-- Integer division or remainder by zero, or a double divided by zero. -/
  | divByZero
  /-- A result that leaves its type: outside 64 bits (`MIN / -1`, `POWER`), a
  `repeat` beyond `Text.repeatMax` bytes, a decimal of more digits than its
  precision (`UnFn.decimal`), or a calendar value outside `Time.lean`'s
  ranges. -/
  | overflow
  /-- `CAST(double AS BIGINT)` of NaN, ±∞ or an out-of-range value. -/
  | badCast
  /-- `POWER` of integers with a negative exponent. -/
  | negExponent
  /-- A regular expression outside `Text.simpleRegex`, which may not compile. -/
  | badRegex
  /-- `+`, `-`, `*` or negation whose result does not fit its declared width:
  64 bits, or narrower integers (`UnFn.wrap`). With `overflow` omitted or
  `ERROR`, the reference raises (#202; duckdb-int-narrow, spark-int-arith);
  wrapping around instead (polars-int-arith) is allowed by an error (a
  refinement). -/
  | wraps
  /-- A `SUM` leaving its type (`Measure.sumOk`): 64 bits for integers, the
  result's precision for decimals (#316). The reference raises. An error like any other:
  a plan that may raise is not proved, unless the input's rows and the
  argument's range bound the sum (`Measure.sumFits`). Kept apart from
  `wraps` because it comes from a group's rows, not from one row:
  `analysis/Sverify/Analysis/Guards.lean` drops row-level checks, never this one. -/
  | sumWraps
  /-- An argument outside a function's domain (`core/Sverify/Core/Numeric.lean`):
  `sqrt` of a negative, a logarithm of zero or a negative, `asin` or `acos`
  outside `[-1, 1]`, `atan2(0, 0)`, `logb` to a base that is not positive or
  is 1, a shift count outside `0`–`63`, a `substring` offset outside
  `[-2³², 2³²)` or length of `2³²` or more (`Text.substrInRange`, #336). The reference raises (Substrait's
  `on_domain_error` = ERROR); an engine that gives NaN, ±∞ or a wrapped
  shift instead refines it (epic #185). -/
  | domain
  /-- Raised by a shim's guard (`UnFn.raise`, #185), where an engine would
  answer while the reference raises. Plans `verify` checks have none. -/
  | raised
  /-- An operation on finite doubles whose result is `±∞` (#575): `+`, `-`,
  `*`, `/` and `power` that overflow (or `0 ^ -1`), `exp` past `709.78`, and a
  `SUM`, `AVG` or statistical aggregate of finite values that overflows. An
  error of the reference: it raises there. As for a `SUM` that leaves its
  type, verification rules it out by an inferred precondition, proved from the
  bounds where they do it (`Measure.abs`) and otherwise checked on the data
  while the job runs (`Issue.assumed`, `Report.assumed`). `Rel.eval` and
  `Profile.reference` keep the IEEE value, `±∞`, on the rows the precondition
  excludes (`Issue.isError` is false for it), so that a profile that returns `±∞` there is
  stated exactly. -/
  | infinite
  /-- Text outside ASCII where an engine's answer is its own (D43): `ILIKE`,
  `reverse`, `ascii`, `levenshtein`, and a regular expression
  with a class (`\\d`, `\\w`, `\\s`, `\\b`) on text that is not ASCII or has a
  vertical tab (`Text.classesDiffer`). The reference raises; the engines'
  mappings differ from Rust's, which the black boxes mean. Ruled out by an
  inferred precondition on a column (the text is ASCII), checked on the data. -/
  | nonAscii
  /-- A scalar value that the engines' `UPPER` or `LOWER` map differently (D51):
  `Text.upperRaises`, `Text.lowerRaises`, the sets of `CaseTable`. The reference
  raises; every other scalar has the one value all engines give. Ruled out by an
  inferred precondition on a column (no scalar of the function's set), checked on
  the data; ASCII text has none. -/
  | caseDiffers
  deriving Repr, DecidableEq

def Issue.name : Issue → String
  | .divByZero => "division by zero"
  | .overflow => "overflow"
  | .badCast => "cast out of range"
  | .negExponent => "negative exponent"
  | .badRegex => "invalid regular expression"
  | .wraps => "overflow"
  | .sumWraps => "SUM overflow"
  | .domain => "domain error"
  | .raised => "raised by a guard"
  | .infinite => "overflow to infinity"
  | .nonAscii => "non-ASCII text"
  | .caseDiffers => "text the engines' case mapping treats differently"

/-- Every issue, in the order of the constructors. -/
def Issue.all : List Issue :=
  [.divByZero, .overflow, .badCast, .negExponent, .badRegex, .wraps, .sumWraps, .domain,
   .raised, .infinite, .nonAscii, .caseDiffers]

example (i : Issue) : i ∈ Issue.all := by cases i <;> decide

/-- The constructor's name, as a guard names its issue: `divByZero`. -/
def Issue.ctor (i : Issue) : String :=
  ((reprStr i).splitOn ".").getLast!

/-- The issue's kind as a rule id: `name` in snake case (`SUM overflow` is
`sum_overflow`), as a report's findings name it. -/
def Issue.rule (i : Issue) : String :=
  (i.name.toLower.replace " " "_").replace "-" "_"

#guard Issue.sumWraps.ctor == "sumWraps" && Issue.sumWraps.rule == "sum_overflow"

/-- The aggregates among a list of window functions. -/
def WinFn.aggs (fns : List WinFn) : List Measure :=
  fns.filterMap fun
    | .agg m _ _ => some m
    | _ => none

/-- Does `q` hold of some aggregate of `fns` and the rows of a frame of `i` that the aggregate
reads (`FrameOf`)? -/
def WinFn.OnFrame (P : List SortKey → Relation → Prop) (part : List Nat) (sort : List SortKey)
    (fns : List WinFn) (i : Relation) (q : Measure → Relation → Prop) : Prop :=
  ∃ m ms fr, WinFn.agg m ms fr ∈ fns ∧ ∃ f, FrameOf P part sort ms fr i f ∧ q m f

omit [Boxes.Ambient] in
/-- What such an aggregate reads: rows of the input, at most as many as it has. -/
theorem WinFn.OnFrame.rows {P : List SortKey → Relation → Prop} {part : List Nat}
    {sort : List SortKey} {fns : List WinFn} {i : Relation} {q : Measure → Relation → Prop}
    (h : WinFn.OnFrame P part sort fns i q) :
    ∃ m ∈ WinFn.aggs fns, ∃ f : Relation, ((∀ y ∈ f, y ∈ i) ∧ f.length ≤ i.length) ∧ q m f := by
  obtain ⟨m, ms, fr, hm, f, hf, hq⟩ := h
  exact ⟨m, List.mem_filterMap.mpr ⟨_, hm, rfl⟩, f, hf.sub, hq⟩

/-- Whether `Profile.reference` gives an error outcome for the issue (`raiseIf`).
Every issue raises in the reference and a proof must rule each out. An
overflow to `±∞` (#575) keeps its IEEE value in `Rel.eval` and
`Profile.reference`: its precondition (`Issue.assumed`) rules it out, so no
verified run reaches that value. -/
def Issue.isError : Issue → Bool
  | .infinite => false
  | _ => true

/-- The errors ruled out by an inferred precondition, inferred like #244's
bounds and checked on the data while the job runs where the bounds do not
prove it (`Report.assumed`): a `SUM` that leaves its type, an overflow to
`±∞`. -/
def Issue.assumed : Issue → Bool
  | .sumWraps | .infinite => true
  | _ => false

def inI64 : Int → Bool := between minI64 maxI64

def wrapIf (i : Int) : Option Issue := if inI64 i then none else some .wraps

/-- The counts a computed timestamp may take, ±(2⁶³ − 2) (D82): at 2⁶³ − 1, −(2⁶³ − 1)
and −2⁶³ the engines disagree, two of them being one engine's infinities. A count has
no unit, so a timestamp in nanoseconds would take the same bound; the parser refuses
arithmetic on those (`nanosRefusal`). -/
def tsCountMin : Int := minI64 + 2
def tsCountMax : Int := maxI64 - 1

/-- `wraps` for a number outside 64 bits, or a timestamp outside
`tsCountMin … tsCountMax` (D82). -/
def wrapNum (v : Value) : Option Issue :=
  match v.numOf? with
  | some (.ts, i) => if between tsCountMin tsCountMax i then none else some .wraps
  | some (_, i) => wrapIf i
  | none => none

/-- A domain error where a partial function has no result. -/
def domainIssue (r : Option Int) : Option Issue := if r.isSome then none else some .domain

/-- `overflow` unless the argument `x` and the result `y` are in `[lo, hi]`:
the reference's dates or timestamps (#251, D32). -/
def rangeIssue (lo hi x y : Int) : Option Issue :=
  if between lo hi x && between lo hi y then none else some .overflow

/-! ## What goes wrong on a row -/

def UnFn.issue : UnFn → Value → Option Issue
  -- A black box that may raise, where it does (#325).
  | .bbox n, v => if BlackBox.raisesOn Boxes.Ambient.boxes n [v] then some .domain else none
  | .neg, .int i => wrapIf (-i)
  | .ftoi, .float c => match FloatCode.toInt? (FloatCode.canon c) with
    | some x => if inI64 x then none else some .badCast
    | none => some .badCast
  | .narrow n, .int i => if fitsBits n i then none else some .badCast
  | .wrap n, .int i => if fitsBits n i then none else some .wraps
  -- The pattern is compiled whatever the input.
  | .regexMatch p, .str s =>
    if !Text.simpleRegex p then some .badRegex
    else if Text.classesDiffer s p then some .nonAscii else none
  | .regexMatch p, _ => if Text.simpleRegex p then none else some .badRegex
  | .regexExtract p _, .str s | .regexReplace p _ _, .str s =>
    if Text.classesDiffer s p then some .nonAscii else none
  | .upper, .str s => if Text.upperRaises s then some .caseDiffers else none
  | .lower, .str s => if Text.lowerRaises s then some .caseDiffers else none
  | .reverse, .str s | .ascii, .str s => if Text.isAscii s then none else some .nonAscii
  | .dateTrunc u, .ts ts | .dateTrunc u, .tod ts =>
    if u.calendar then
      if ts ≤ Time.tsMax ∧ Time.tsMin ≤ Time.trunc u ts then none else some .overflow
    else wrapIf (Time.trunc u ts)
  | .dayTrunc u, .date d => rangeIssue Time.dayMin Time.dayMax d (Time.truncDay u d)
  | .addMonths m false, .date d => rangeIssue Time.dayMin Time.dayMax d (Time.addMonths m d)
  -- An integer count of microseconds is a timestamp of the reference only inside
  -- 0001 to 9999 (D32, #1947): seconds and milliseconds reach it multiplied.
  | .asTime, .int n => rangeIssue Time.tsMin Time.tsMax n n
  -- The reference's dates (#807).
  | .dateTime, .date d => rangeIssue Time.dayMin Time.dayMax d d
  -- The calendar on the reference's timestamps (D32).
  | .addMonths m true, .ts ts => rangeIssue Time.tsMin Time.tsMax ts (Time.addMonthsUs m ts)
  | .timeOfDay, .ts ts | .timeOfDay, .tod ts | .strftime _, .ts ts | .datePart _, .ts ts =>
    rangeIssue Time.tsMin Time.tsMax ts ts
  | .dayPart _, .date d => rangeIssue Time.dayMin Time.dayMax d d
  | .bucket k o, .ts ts => rangeIssue Time.tsMin Time.tsMax ts (Time.bucket k o ts)
  | .fmath f, .float c => domainIssue (f.apply c)
  | .decimal p _, v => match v.unscaled? with
    | some i => if fitsDigits p i then none else some .overflow
    | none => none
  -- NaN, ±∞ and a value past the precision have no decimal.
  | .ftod p s, .float c =>
    if (FloatCode.toDecimal? (FloatCode.canon c) p s).isSome then none else some .badCast
  | .raise _, _ => some .raised
  | _, _ => none

/-- Is `c` the code of `+∞` or `-∞`? -/
def isInfCode (c : Int) : Bool := c == FloatCode.posInf || c == FloatCode.negInf

/-- The inputs on which IEEE 754 makes a double operation's result NaN though
neither input is NaN (#257): `∞ - ∞`, `0 · ∞`, `∞ / ∞` (`0 / 0` is a division
by zero), a power of a finite negative number to a finite exponent that is
not an integer, and `fmod` of `±∞`. The reference never creates a NaN, so
these raise (a domain error). -/
def nanCase : BinFn → Int → Int → Bool
  | .fadd, a, b => (a == FloatCode.posInf && b == FloatCode.negInf) ||
      (a == FloatCode.negInf && b == FloatCode.posInf)
  | .fsub, a, b => (a == FloatCode.posInf && b == FloatCode.posInf) ||
      (a == FloatCode.negInf && b == FloatCode.negInf)
  | .fmul, a, b => ((a == 0 || a == FloatCode.negZero) && isInfCode b) ||
      (isInfCode a && (b == 0 || b == FloatCode.negZero))
  -- IEEE division's (D39) is `/`'s: `0 / 0` is a division by zero first (D76).
  | .fdiv, a, b | .fdivIeee, a, b => isInfCode a && isInfCode b
  | .fmod, a, b => isInfCode a && b != FloatCode.nan && b != FloatCode.negNan
  | .fpow, a, b => decide (FloatCode.negInf < a) && decide (a < 0) &&
      decide (FloatCode.negInf < b) && decide (b < FloatCode.posInf) && FloatCode.floor b != b
  | _, _, _ => false

/-- `+∞` or `-∞`. -/
def Value.isInf : Value → Bool
  | .float c => isInfCode c
  | _ => false

omit [Boxes.Ambient] in
theorem Value.isInf_iff {v : Value} :
    v.isInf = true ↔ v = .float FloatCode.posInf ∨ v = .float FloatCode.negInf := by
  cases v <;> simp [Value.isInf, isInfCode]

/-- A pair (`covar`'s and `corr`'s input) with an infinite side. -/
def Value.pairHasInf : Value → Bool
  | .list [a, b] => a.isInf || b.isInf
  | _ => false

/-- Are `QUANTILE_CONT`'s neighbours among the values in order `-∞` and
`+∞` (`contNeighbours`)? Its interpolation between them is NaN. -/
def quantileOpposite (num scale : Nat) (vs : List Value) : Bool :=
  match contNeighbours num scale (sortVals vs) with
  | some (l, h, _) => l == FloatCode.negInf && h == FloatCode.posInf
  | none => false

/-- The inputs on which IEEE 754 makes a double aggregate NaN though no input
is NaN (#257): a `SUM` or `AVG` of `+∞` and `-∞`, a variance of an infinity
(`∞ - ∞` in its deviations), a covariance or correlation of a pair holding
one, and `QUANTILE_CONT` between `-∞` and `+∞` (the model's clamp is `+∞`; the
reference raises, D21). The reference raises on
these, as `nanCase` has it for scalars. -/
def AggFn.nanCase : AggFn → List Value → Bool
  | .fsum, vs | .avg, vs => vs.contains (.float FloatCode.posInf) && vs.contains (.float FloatCode.negInf)
  | .var _ _, vs => vs.any Value.isInf
  | .cov _, vs | .corr, vs => vs.any Value.pairHasInf
  | .quantile true num scale, vs =>
    vs.contains (.float FloatCode.posInf) && vs.contains (.float FloatCode.negInf) &&
      quantileOpposite num scale vs
  | _, _ => false

/-- Would IEEE make the aggregate of these values NaN, from numbers (#257)?
`AggFn.nanCase`'s cases, and a black box that raises on them (#326), reported
here as the same domain error. -/
def AggFn.makesNan : AggFn → List Value → Bool
  | .bbox n, vs => BlackBox.aggRaisesOn Boxes.Ambient.boxes n vs
  | f, vs => f.nanCase vs

def nanIssue (f : BinFn) (a b : Int) : Option Issue := if nanCase f a b then some .domain else none

omit [Boxes.Ambient] in
/-- Where IEEE division's NaN case holds (`∞ / ∞`), IEEE division gives the NaN
itself: an engine computing IEEE's `/` needs no option there. -/
theorem fdiv_of_nanCase_ieee {a b : Int} (h : nanCase .fdivIeee a b = true) :
    FloatCode.fdiv a b = FloatCode.nan := by
  have hP := FloatCode.posInf_eq; have hN := FloatCode.negInf_eq
  have hZ := FloatCode.negZero_eq'; have hY := FloatCode.negNan_eq'
  have hQ : FloatCode.nan = 2 * (FloatCode.maxMag : Int) + 5 := fp64.nan_eq
  have hinf : ∀ c, isInfCode c = FloatCode.isInfCode c := fun _ => rfl
  simp only [nanCase, Bool.and_eq_true, hinf] at h
  unfold FloatCode.fdiv FloatCode.divI
  split
  · rfl
  simp [h.1, h.2]

omit [Boxes.Ambient] in
/-- IEEE division of a zero by a zero is the NaN, either zero's sign (the case
`nanCase` no longer names, since a zero divisor raises first, D76). With
`fdiv_of_nanCase_ieee` it states what that theorem stated before D76's part 2. -/
theorem fdiv_zero_zero {a b : Int} (ha : FloatCode.canon a = 0) (hb : FloatCode.canon b = 0) :
    FloatCode.fdiv a b = FloatCode.nan := by
  have hP := FloatCode.posInf_eq; have hN := FloatCode.negInf_eq
  have hZ := FloatCode.negZero_eq'; have hY := FloatCode.negNan_eq'
  have hQ : FloatCode.nan = 2 * (FloatCode.maxMag : Int) + 5 := fp64.nan_eq
  have zero : ∀ {c : Int}, FloatCode.canon c = 0 →
      FloatCode.isZeroCode c = true ∧ FloatCode.isInfCode c = false := by
    intro c hc
    have hz : c = 0 ∨ c = FloatCode.negZero := by
      rcases FloatCode.canon_cases c with ⟨h', _⟩ | ⟨_, h'⟩ | h'
      · exact .inr h'
      · omega
      · exact .inl (h'.symm.trans hc)
    simp only [FloatCode.isZeroCode, FloatCode.isInfCode, Bool.or_eq_true, beq_iff_eq,
      Bool.or_eq_false_iff, beq_eq_false_iff_ne]
    omega
  unfold FloatCode.fdiv FloatCode.divI
  split
  · rfl
  obtain ⟨za, ia⟩ := zero ha
  obtain ⟨zb, ib⟩ := zero hb
  simp [za, zb, ia, ib]

omit [Boxes.Ambient] in
/-- **IEEE division's NaN at `∞ / ∞` and at `0 / 0`**: the statement
`fdiv_of_nanCase_ieee` had before D76's part 2, when `nanCase .fdivIeee` named
`0 / 0` too, from it and `fdiv_zero_zero`. No case of it is lost. -/
theorem fdiv_nan_of_inf_or_zero {a b : Int}
    (h : (isInfCode a && isInfCode b) || (FloatCode.canon a == 0 && FloatCode.canon b == 0)) :
    FloatCode.fdiv a b = FloatCode.nan := by
  simp only [Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at h
  rcases h with ⟨h1, h2⟩ | ⟨h1, h2⟩
  · exact fdiv_of_nanCase_ieee (by simp [nanCase, h1, h2])
  · exact fdiv_zero_zero h1 h2

/-- `power(-∞, y)` for a finite `y` that is not an integer. IEEE 754 gives
`+∞` for `y > 0` and `0` for `y < 0`; the tier-1 engines differ (D21). The
reference raises (a domain error, as for a finite negative base). -/
def negInfPow (a b : Int) : Bool :=
  decide (a = FloatCode.negInf) && decide (FloatCode.negInf < b) && decide (b < FloatCode.posInf) &&
    FloatCode.floor b != b

/-- `power(±1, ±∞)` or `power(1, NaN)`: `1` by C's `pow`, NaN by IEEE 754's
`powr` and Java's `StrictMath.pow` (`pow_one_inf`, D40). -/
def powOneInf (a b : Int) : Bool :=
  ((FloatCode.canon a == FloatCode.one || FloatCode.canon a == FloatCode.negOne) && isInfCode b) ||
    (FloatCode.canon a == FloatCode.one && FloatCode.canon b == FloatCode.nan)

def BinFn.issue : BinFn → Value → Value → Option Issue
  | .bbox2 n, v, w => if BlackBox.raisesOn Boxes.Ambient.boxes n [v, w] then some .domain else none
  -- Integers, and timestamps, times of day and dates moved by an interval.
  | .add, v, w => wrapNum (BinFn.add.apply v w)
  -- Subtracting −2⁶³ from a timestamp raises, as negating that count does (D82).
  -- A `match`, which `simp` reduces on constructors, so that proofs unfolding
  -- `BinFn.issue` on other operands need nothing new.
  | .sub, v, w =>
    if (match v, w with | .ts _, .int b => b == minI64 | _, _ => false) then some .wraps
    else wrapNum (BinFn.sub.apply v w)
  | .mul, v, w => wrapNum (BinFn.mul.apply v w)
  | .dateAdd, .date a, .int b => rangeIssue Time.dayMin Time.dayMax a (a + b)
  | .idiv, .int a, .int b =>
    if b = 0 then some .divByZero else if inI64 (a.tdiv b) then none else some .overflow
  | .imod, .int _, .int b | .imod, .tod _, .int b => if b = 0 then some .divByZero else none
  -- Decimals at one scale (D62): a zero divisor raises, as for `imod`; a NULL
  -- dividend gives NULL.
  | .dmod, v, w => if v.unscaled?.isSome ∧ w.unscaled? = some 0 then some .divByZero else none
  -- A double divided by zero, `0.0` or `-0.0` (the one zero of `ONE_ZERO`,
  -- D31): Substrait's `on_division_by_zero` = ERROR. The parser writes the
  -- other options as a `CASE` around this (`Parse.divByZero`).
  -- IEEE division (D39) raises where `/` does: by a zero, whose `±∞` would
  -- tell the two zeros apart (D76), and at `±∞ / ±∞` (D37).
  | .fdiv, .float a, .float b | .fdivIeee, .float a, .float b =>
    if FloatCode.canon b = 0 then some .divByZero else nanIssue .fdiv a b
  | .fmod, .float a, .float b =>
    if FloatCode.canon b = 0 then some .divByZero else nanIssue .fmod a b
  | .fadd, .float a, .float b => nanIssue .fadd a b
  | .fsub, .float a, .float b => nanIssue .fsub a b
  | .fmul, .float a, .float b => nanIssue .fmul a b
  | .fpow, .float a, .float b => if negInfPow a b then some .domain else nanIssue .fpow a b
  | .ipow, .int a, .int b =>
    if b < 0 then some .negExponent
    else if 64 < b ∧ 1 < a.natAbs then some .overflow
    else if inI64 (a ^ b.toNat) then none else some .overflow
  | .ilike, .str a, .str b | .levenshtein, .str a, .str b =>
    if Text.isAscii a && Text.isAscii b then none else some .nonAscii
  | .strRepeat, .str s, .int n => if Text.repeatFits s n then none else some .overflow
  | .substr n _, .str _, .int a => if Text.substrInRange a n then none else some .domain
  | .fatan2, .float y, .float x => domainIssue (atan2? y x)
  | .flogb, .float x, .float b => domainIssue (logb? x b)
  | .bit op, .int a, .int b => domainIssue (op.apply a b)
  | _, _, _ => none

/-- Is `c` the code of a finite double? -/
def isFiniteCode (c : Int) : Bool := decide (FloatCode.negInf < c) && decide (c < FloatCode.posInf)

/-- The operations of doubles that may overflow to `±∞` (#575). -/
def BinFn.makesInf : BinFn → Bool
  | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fpow => true
  | _ => false

/-- An operation on finite doubles whose IEEE result is `±∞` (#575). -/
def BinFn.infIssue (f : BinFn) (v w : Value) : Option Issue :=
  match v, w, f.apply v w with
  | .float a, .float b, .float r =>
    -- A division by a zero raises first (`issueAll`), IEEE's too (D76).
    if f.makesInf && isFiniteCode (FloatCode.canon a) && isFiniteCode (FloatCode.canon b) && isInfCode r then
      some .infinite
    else none
  | _, _, _ => none

/-- `exp` of a finite double whose result is `±∞` (#575): the other
elementary functions of a finite double are finite, or a domain error. -/
def UnFn.infIssue (f : UnFn) (v : Value) : Option Issue :=
  match f, v, f.apply v with
  | .fmath .exp, .float a, .float r =>
    if isFiniteCode (FloatCode.canon a) && isInfCode r then some .infinite else none
  | _, _, _ => none

/-- The issue of a call: the error first, else an overflow to `±∞`. -/
def UnFn.issueAll (f : UnFn) (v : Value) : Option Issue := (f.issue v).or (f.infIssue v)

def BinFn.issueAll (f : BinFn) (v w : Value) : Option Issue := (f.issue v w).or (f.infIssue v w)

/-- Where a NaN case holds (`∞ - ∞`, `0 · ∞`, `∞ / ∞`, …), the reference
reports an issue: an engine's own NaN there is on the error side. -/
theorem nanCase_issue {f : BinFn} {a b : Int} (hn : nanCase f a b = true) :
    f.issue (.float a) (.float b) ≠ none := by
  cases f <;> simp only [nanCase, Bool.false_eq_true] at hn <;>
    simp only [BinFn.issue, nanIssue, nanCase] at * <;> (try split) <;> simp_all

theorem UnFn.infIssue_eq {f : UnFn} {v : Value} {k : Issue} (h : f.infIssue v = some k) :
    k = .infinite := by
  unfold UnFn.infIssue at h; split at h <;> (try split at h) <;> simp_all

theorem BinFn.infIssue_eq {f : BinFn} {v w : Value} {k : Issue} (h : f.infIssue v w = some k) :
    k = .infinite := by
  unfold BinFn.infIssue at h; split at h <;> (try split at h) <;> simp_all

/-- The issues evaluating `e` on `row` runs into, each with the operation
that raises it. A `CASE` only evaluates the branch it takes. -/
def Expr.issues (row : Row) : Expr → List (Issue × Expr)
  | .lit _ | .field _ => []
  | .un f a => a.issues row ++ ((f.issueAll (a.eval row)).map (·, .un f a)).toList
  | .bin f a b =>
    a.issues row ++ b.issues row ++ ((f.issueAll (a.eval row) (b.eval row)).map (·, .bin f a b)).toList
  | .ifThen c t e => c.issues row ++ if (c.eval row).isTrue then t.issues row else e.issues row
  -- The lambda runs on every element.
  | .hof _ l b => l.issues row ++ (l.eval row).elems.flatMap fun x => b.issues (x :: row)

/-- The subexpressions that evaluating `e` always evaluates: the arguments of
its calls, a `CASE`'s condition and a lambda's list, and theirs. -/
def Expr.eager : Expr → List Expr
  | .lit _ | .field _ => []
  | .un _ a => a :: a.eager
  | .bin _ a b => a :: b :: (a.eager ++ b.eager)
  | .ifThen c _ _ => c :: c.eager
  | .hof _ l _ => l :: l.eager

/-- The issues of a subexpression evaluating `e` always evaluates are among
`e`'s. -/
theorem Expr.issues_eager {row : Row} {p : Issue × Expr} :
    ∀ {e d : Expr}, d ∈ e.eager → p ∈ d.issues row → p ∈ e.issues row
  | .lit _, _, hd, _ | .field _, _, hd, _ => by simp [eager] at hd
  | .un f a, _, hd, hp => by
    simp only [eager, List.mem_cons] at hd
    simp only [Expr.issues, List.mem_append]
    rcases hd with rfl | hd
    · exact .inl hp
    · exact .inl (issues_eager (e := a) hd hp)
  | .bin f a b, _, hd, hp => by
    simp only [eager, List.mem_cons, List.mem_append] at hd
    simp only [Expr.issues, List.mem_append]
    rcases hd with rfl | rfl | hd | hd
    · exact .inl (.inl hp)
    · exact .inl (.inr hp)
    · exact .inl (.inl (issues_eager (e := a) hd hp))
    · exact .inl (.inr (issues_eager (e := b) hd hp))
  | .ifThen c t e, _, hd, hp => by
    simp only [eager, List.mem_cons] at hd
    simp only [Expr.issues, List.mem_append]
    rcases hd with rfl | hd
    · exact .inl hp
    · exact .inl (issues_eager (e := c) hd hp)
  | .hof f l b, _, hd, hp => by
    simp only [eager, List.mem_cons] at hd
    simp only [Expr.issues, List.mem_append]
    rcases hd with rfl | hd
    · exact .inl hp
    · exact .inl (issues_eager (e := l) hd hp)

-- `AND` and `OR` evaluate both operands (D19, #604): `x <> 0 AND 10 / x > 1`
-- divides by zero on `x = 0`; guarding the division with a `CASE` does not.
#guard letI := Boxes.Ambient.none; (Expr.issues [.int 0] (.bin .and (.un .not (.bin .eq (.field 0) (.lit (.int 0))))
  (.bin .lt (.lit (.int 1)) (.bin .idiv (.lit (.int 10)) (.field 0))))).length == 1
#guard letI := Boxes.Ambient.none; (Expr.issues [.int 0] (.bin .lt (.lit (.int 1))
  (.ifThen (.un .not (.bin .eq (.field 0) (.lit (.int 0)))) (.bin .idiv (.lit (.int 10)) (.field 0))
    (.lit .null)))).isEmpty

/-! ## What a row's issue is not

`Issue.sumWraps` is an aggregate's and `Issue.infinite` an overflow to `±∞`
(`infIssue`): no call's own issue is either, so neither is an expression's on
a row. Guard elimination and the correctness of a lowered expression read
this. -/

-- D82's edges: a timestamp moved to ±(2⁶³ − 2) is a value; one count further, and at the
-- other two counts past it, the reference raises, as it does on subtracting −2⁶³. An
-- integer keeps 64 bits, and so does a difference of timestamps.
#guard letI := Boxes.Ambient.none; BinFn.add.issue (.ts (2 ^ 63 - 3)) (.int 1) == none
#guard letI := Boxes.Ambient.none; BinFn.add.issue (.ts (2 ^ 63 - 2)) (.int 1) == some .wraps
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.ts (-(2 ^ 63) + 3)) (.int 1) == none
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.ts (-(2 ^ 63) + 2)) (.int 1) == some .wraps
#guard letI := Boxes.Ambient.none; BinFn.add.issue (.int (-(2 ^ 63))) (.ts 0) == some .wraps
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.ts (-5)) (.int (-(2 ^ 63))) == some .wraps
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.ts 5) (.int 3) == none
#guard letI := Boxes.Ambient.none; BinFn.add.issue (.int (2 ^ 63 - 2)) (.int 1) == none
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.int 0) (.int (-(2 ^ 63) + 1)) == none
#guard letI := Boxes.Ambient.none; BinFn.sub.issue (.ts 0) (.ts (-(2 ^ 63) + 1)) == none

-- The other functions that give a timestamp keep it inside ±(2⁶³ − 2) or raise (D82):
-- `addMonths`, `asTime`, `dateTime`, `bucket` and a truncation to a week or longer raise
-- outside 0001 to 9999 (D32), and a cast to a timestamp reads 0001 to 9999. A truncation
-- to a millisecond or longer gives a multiple of 1,000 µs, and the multiples next to
-- −2⁶³ are −2⁶³ − 192, past 64 bits, and −2⁶³ + 808, inside; at the top, 2⁶³ − 808. To a
-- microsecond it is its operand.
#guard letI := Boxes.Ambient.none; (UnFn.dateTrunc .millisecond).issue (.ts (-(2 ^ 63) + 2)) == some .wraps
#guard letI := Boxes.Ambient.none; (UnFn.dateTrunc .millisecond).issue (.ts (-(2 ^ 63) + 808)) == none
#guard Time.trunc .millisecond (2 ^ 63 - 2) == 2 ^ 63 - 808

theorem UnFn.issue_ne_sumWraps (f : UnFn) (v : Value) : f.issue v ≠ some .sumWraps := by
  unfold UnFn.issue wrapIf rangeIssue domainIssue
  split <;> (try split) <;> (try split) <;> simp

theorem BinFn.issue_ne_sumWraps (f : BinFn) (v w : Value) : f.issue v w ≠ some .sumWraps := by
  unfold BinFn.issue wrapNum wrapIf rangeIssue domainIssue nanIssue
  split <;> (repeat' split) <;> simp

theorem UnFn.issueAll_ne_sumWraps (f : UnFn) (v : Value) : f.issueAll v ≠ some .sumWraps := by
  intro h
  unfold UnFn.issueAll at h
  cases hi : f.issue v with
  | some k => rw [hi] at h; exact f.issue_ne_sumWraps v (hi.trans h)
  | none => rw [hi, Option.none_or] at h; cases UnFn.infIssue_eq h

theorem BinFn.issueAll_ne_sumWraps (f : BinFn) (v w : Value) : f.issueAll v w ≠ some .sumWraps := by
  intro h
  unfold BinFn.issueAll at h
  cases hi : f.issue v w with
  | some k => rw [hi] at h; exact f.issue_ne_sumWraps v w (hi.trans h)
  | none => rw [hi, Option.none_or] at h; cases BinFn.infIssue_eq h

/-- Row-level issues are never `SUM`s. -/
theorem Expr.issues_ne_sumWraps {row : Row} :
    ∀ {e : Expr} {p : Issue × Expr}, p ∈ e.issues row → p.1 ≠ .sumWraps
  | .lit _, _, h | .field _, _, h => by simp [issues] at h
  | .un f a, p, h => by
    simp only [issues, List.mem_append, Option.mem_toList, Option.map_eq_some_iff] at h
    rcases h with h | ⟨i, hi, rfl⟩
    · exact issues_ne_sumWraps h
    · rintro rfl; exact f.issueAll_ne_sumWraps _ hi
  | .bin f a b, p, h => by
    simp only [issues, List.mem_append, Option.mem_toList, Option.map_eq_some_iff] at h
    rcases h with (h | h) | ⟨i, hi, rfl⟩
    · exact issues_ne_sumWraps h
    · exact issues_ne_sumWraps h
    · rintro rfl; exact f.issueAll_ne_sumWraps _ _ hi
  | .ifThen c t e, p, h => by
    simp only [issues, List.mem_append] at h
    rcases h with h | h
    · exact issues_ne_sumWraps h
    · split at h
      · exact issues_ne_sumWraps h
      · exact issues_ne_sumWraps h
  | .hof _ l b, p, h => by
    simp only [issues, List.mem_append, List.mem_flatMap] at h
    rcases h with h | ⟨_, _, h⟩
    · exact issues_ne_sumWraps h
    · exact issues_ne_sumWraps h

theorem UnFn.issue_ne_infinite (f : UnFn) (v : Value) : f.issue v ≠ some .infinite := by
  unfold UnFn.issue wrapIf rangeIssue domainIssue
  split <;> (try split) <;> (try split) <;> simp

theorem BinFn.issue_ne_infinite (f : BinFn) (v w : Value) : f.issue v w ≠ some .infinite := by
  unfold BinFn.issue wrapNum wrapIf rangeIssue domainIssue nanIssue
  split <;> (repeat' split) <;> simp

end Substrait
