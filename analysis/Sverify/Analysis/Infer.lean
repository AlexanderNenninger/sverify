import Sverify.Analysis.Safety
import Sverify.Core.Pretty

/-!
# Inferring the bounds a contract needs (#244)

Since #202, integer overflow at the declared width is an error, so a contract
on `amount * 2` must bound `amount`. This file finds such bounds: for each
overflow `Rel.mayIssues` reports, the range each base-table column must stay
in to rule it out. It is the forward range analysis of
`analysis/Sverify/Analysis/Contracts.lean` run backwards: `amount * 2` fits 64 bits when
`amount ∈ [-2⁶², 2⁶² - 1]`.

The inference is **untrusted**. Its bounds are candidates: the caller adds
them to the contract's preconditions, exactly as if the user had written
them, and proves the contract again (`contract_sound`, `Rel.mayIssues_sound`).
A wrong bound makes that proof fail; it can never make it pass wrongly. So
nothing here needs a proof, and nothing here is.

Each overflow gets a `Bounds`:

* `needs`, the columns and ranges, with `split := false` when the ranges
  follow from the operation alone (`+`, `-` and `*` with a constant or with a
  value the preconditions already bound, negation, `ABS`, chains of them,
  timestamp truncation);
* `split := true` when the operation has no unique weakest bound, such as the
  product or sum of two unbounded columns: the ranges are a suggestion (an
  even split), which the caller shows and does not assume;
* `why`, when no column range rules it out (an aggregate's or a window
  function's value): the caller suggests a bound in words.

Besides overflow, `atIssue` covers other errors the same way: a divisor
`$j + c` needs `$j ≠ -c` (`nes`); domain errors (`sqrt`, logarithms, `asin`,
a fractional power, `fmod` of `±∞`) and casts to narrower integers or from
doubles need ranges of codes; so do `repeat`'s count, `substring`'s offset
and a decimal's digits.
-/

namespace Substrait.Infer

open FloatCode (minI64 maxI64)

/-- Columns of a relation's input and the ranges they must stay in. -/
abbrev Cols := List (Nat × Bound)

/-- What a text column must satisfy for a text issue not to arise: the condition of the
declared column facts (`AVal.ascii`, `plain`, `upperAgreed`, `lowerAgreed`). `plain` implies
`ascii`, which implies both agreed alphabets (`AVal.upperOk`). -/
inductive TextNeed
  | ascii | plain | upperAgreed | lowerAgreed
  deriving BEq, Repr

/-- The condition's name in the checker's JSON, as the request's declared facts. -/
def TextNeed.name : TextNeed → String
  | .ascii => "ascii" | .plain => "plain" | .upperAgreed => "upper_agreed"
  | .lowerAgreed => "lower_agreed"

structure Found where
  cols : Cols := []
  /-- An arbitrary choice was made (two unbounded operands). -/
  split : Bool := false
  /-- Columns that must not hold a value (a divisor's column, `$j ≠ k`). -/
  nes : List (Nat × Int) := []

/-- What rules out one overflow. -/
structure Bounds where
  /-- Base-table columns (`table`, column) and their ranges. -/
  needs : List (String × Nat × Bound) := []
  split : Bool := false
  /-- Base-table columns and a value each must not hold. -/
  nes : List (String × Nat × Int) := []
  /-- Why no column range rules it out, if none does. -/
  why : Option String := none
  /-- Base-table columns that must not be NULL (a divisor's `COUNT` of them). -/
  notNull : List (String × Nat) := []
  /-- Base-table text columns that must hold the `TextNeed` for a `nonAscii` or
  `caseDiffers` issue not to arise (D43, D51). -/
  text : List (String × Nat × TextNeed) := []
  /-- How many lambdas enclose the expression: its first columns are their elements
  (`Expr.renderAt`), and the row's follow. -/
  lambdas : Nat := 0

def Found.append (a b : Found) : Found := ⟨a.cols ++ b.cols, a.split || b.split, a.nes ++ b.nes⟩

/-- The ranges without the sides `env` already implies. -/
def Found.within (f : Found) (env : List AVal) : Found :=
  { f with cols := f.cols.filterMap fun (j, b) =>
    let known := ((env.getD j AVal.top).int).getD ⟨some 0, some (-1)⟩
    let lo := b.lo.filter fun l => !(known.lo.any (l ≤ ·))
    let hi := b.hi.filter fun h => !(known.hi.any (· ≤ h))
    if lo.isNone && hi.isNone then none else some (j, ⟨lo, hi⟩) }

/-- `⌈a / b⌉` and `⌊a / b⌋` for `b > 0`. -/
def ceilDiv (a b : Int) : Int := -((-a) / b)
def floorDiv (a b : Int) : Int := a / b

/-- A forward bound the preconditions give, if it is finite and inside
`[l₀, h₀]`, the middle half of its type's range (a type's own limits are no use
to divide by). -/
def usableIn (l₀ h₀ : Int) (a : AVal) : Option (Int × Int) :=
  match a.int with
  | some ⟨some l, some h⟩ => if l₀ ≤ l ∧ h ≤ h₀ then some (l, h) else none
  | _ => none

/-- `usableIn` for 64 bits. -/
def usable : AVal → Option (Int × Int) := usableIn (-2 ^ 62) (2 ^ 62)

/-- A forward bound the preconditions give, if it is finite and at most `w` wide,
wherever it lies: a date fixed near the calendar's end is as good a bound as one
in its middle, and a date left anywhere in it is none. -/
def usableWithin (w : Int) (a : AVal) : Option (Int × Int) :=
  match a.int with
  | some ⟨some l, some h⟩ => if h - l ≤ w then some (l, h) else none
  | _ => none

/-- The largest `|x|` with `x · x ≤ m`. -/
def isqrt (m : Nat) : Nat := Id.run do
  -- Newton's method from above.
  let mut x := m
  let mut y := (m + 1) / 2
  for _ in [0:200] do
    if y < x then
      x := y
      y := (x + m / x) / 2
  return x

#guard isqrt (2 ^ 62) == 2 ^ 31 && isqrt 15 == 3 && isqrt 0 == 0

/-- How far `Time.trunc u ts` may be below `ts`, in microseconds. -/
def span : Time.TimeUnit → Int
  | .microsecond => 0
  | .millisecond => 1000
  | .second => 1_000_000
  | .minute => 60_000_000
  | .hour => 3_600_000_000
  | .day => Time.usPerDay
  | .week => 7 * Time.usPerDay
  | .month => 31 * Time.usPerDay
  | .quarter => 92 * Time.usPerDay
  | .year => 366 * Time.usPerDay

/-- In days, for truncating a DATE. -/
def spanDays (u : Time.TimeUnit) : Int := span u / Time.usPerDay

/-- An open side of a postcondition's range, far beyond every code: the
ranges it leads to are cut off at the base tables (`openSide`). -/
def far : Int := 2 ^ 128

/-- Whether a side comes from `far`: a postcondition's range open above, or
below. Codes and the ranges against errors stay far inside. -/
def opensAbove (hi : Int) : Bool := 2 ^ 120 ≤ hi
def opensBelow (lo : Int) : Bool := lo ≤ -(2 ^ 120)

/-- The least `r ≥ 0` with `r · r ≥ m`. -/
def ceilSqrt (m : Int) : Int :=
  if m ≤ 0 then 0 else
  let r : Int := isqrt m.toNat
  if r * r < m then r + 1 else r

#guard ceilSqrt 0 == 0 && ceilSqrt 1 == 1 && ceilSqrt 2 == 2 && ceilSqrt 16 == 4 && ceilSqrt 17 == 5

variable [Boxes.Ambient]
/-- Ranges of the columns of `env` that keep `e` in `[lo, hi]`, or why there
are none. Over-strict is fine; too weak only fails the proof. -/
partial def need (env : List AVal) (fs : List Fact) (lo hi : Int) : Expr → Except String Found
  | .field i => pure { cols := [(i, ⟨some lo, some hi⟩)] }
  | .lit (.int v) => if lo ≤ v ∧ v ≤ hi then pure {} else throw "it adds a constant that is out of range"
  | .lit _ => pure {}
  | .un .neg a => need env fs (-hi) (-lo) a
  | .un (.wrap _) a | .un .widen a | .un (.atUtc _) a => need env fs lo hi a
  -- A decimal's check keeps its value (its digits are another issue).
  | .un (.decimal _ _) a | .un (.dkind _ _) a => need env fs lo hi a
  -- `trunc u x ∈ (x - span u, x]`.
  | .un (.dateTrunc u) a => need env fs (lo + span u) hi a
  | .un (.dayTrunc u) a => need env fs (lo + spanDays u) hi a
  | .un (.bucket k _) a => need env fs (lo + k) hi a
  | .un (.addMonths m time) a =>
    let d := (if time then Time.usPerDay else 1) * 31 * m.natAbs
    need env fs (lo + d) (hi - d) a
  | e@(.bin .add a b) | e@(.bin .dateAdd a b) =>
    -- A date's own calendar is no more use to divide by than 64 bits are: a date
    -- the preconditions leave anywhere in it would leave its day count `[0, 0]` (#4383).
    -- A date they bound to at most half the calendar is used, wherever it lies.
    let (ua, ub) : (AVal → Option (Int × Int)) × (AVal → Option (Int × Int)) :=
      if e matches .bin .dateAdd _ _ then
        let h := floorDiv (Time.dayMax - Time.dayMin) 4
        (usableWithin (2 * h), usableIn (-h) h)
      else (usable, usable)
    match a, b with
    | _, .lit (.int c) => need env fs (lo - c) (hi - c) a
    | .lit (.int c), _ => need env fs (lo - c) (hi - c) b
    | _, _ =>
      match ub (b.absD env fs), ua (a.absD env fs) with
      | some (bl, bh), _ => need env fs (lo - bl) (hi - bh) a
      | none, some (al, ah) => need env fs (lo - al) (hi - ah) b
      | none, none => do
        -- No unique split: half the range each, rounded inwards.
        let x ← need env fs (ceilDiv lo 2) (floorDiv hi 2) a
        let y ← need env fs (ceilDiv lo 2) (floorDiv hi 2) b
        pure { (x.append y) with split := true }
  | .bin .sub a b =>
    match a, b with
    | _, .lit (.int c) => need env fs (lo + c) (hi + c) a
    | .lit (.int c), _ => need env fs (c - hi) (c - lo) b
    | _, _ =>
      match usable (b.absD env fs), usable (a.absD env fs) with
      | some (bl, bh), _ => need env fs (lo + bh) (hi + bl) a
      | none, some (al, ah) => need env fs (ah - hi) (al - lo) b
      | none, none => do
        -- No unique split: half the range each, rounded inwards.
        let x ← need env fs (ceilDiv lo 2) (floorDiv hi 2) a
        let y ← need env fs (-floorDiv hi 2) (-ceilDiv lo 2) b
        pure { (x.append y) with split := true }
  | .bin .mul a b =>
    match a, b with
    | x, .lit (.int c) | .lit (.int c), x =>
      if c = 0 then pure {}
      else if 0 < c then need env fs (ceilDiv lo c) (floorDiv hi c) x
      else need env fs (ceilDiv (-hi) (-c)) (floorDiv (-lo) (-c)) x
    -- A postcondition's half-line `[lo, ∞)`: factors of one sign. A factor
    -- the preconditions keep on one side decides the other's sign; else
    -- both are at least `r` with `r · r ≥ lo` (both at most `-r` would do
    -- as well, so it is a choice).
    | _, _ =>
      if opensAbove hi ∧ ¬opensBelow lo then
        let one (x : Expr) : Option (Int × Int) → Except String Found
          | some (l, h) =>
            if 0 ≤ l then
              if lo ≤ 0 then need env fs 0 far x
              else if 0 < l then need env fs (ceilDiv lo l) far x
              else throw "it needs a product that is not 0"
            else if h ≤ 0 then
              if lo ≤ 0 then need env fs (-far) 0 x
              else if h < 0 then need env fs (-far) (-ceilDiv lo (-h)) x
              else throw "it needs a product that is not 0"
            else throw "it needs a product of one sign"
          | none => throw "it needs a product of one sign"
        match usable (b.absD env fs), usable (a.absD env fs) with
        | some kb, _ => one a (some kb)
        | none, some ka => one b (some ka)
        | none, none => do
          let r := ceilSqrt lo
          let x ← need env fs r far a
          let y ← need env fs r far b
          pure { (x.append y) with split := true }
      -- `(-∞, hi]` is `[-hi, ∞)` for `(-a) · b`.
      else if opensBelow lo ∧ ¬opensAbove hi then
        need env fs (-hi) far (.bin .mul (.un .neg a) b)
      else
      if lo > 0 ∨ hi < 0 then throw "it needs a product that is not 0" else
      let k := min hi (-lo)
      match usable (b.absD env fs), usable (a.absD env fs) with
      | some (bl, bh), _ =>
        let m := max bl.natAbs bh.natAbs
        if m = 0 then pure {} else need env fs (-(k / m)) (k / m) a
      | none, some (al, ah) =>
        let m := max al.natAbs ah.natAbs
        if m = 0 then pure {} else need env fs (-(k / m)) (k / m) b
      | none, none => do
        let r : Int := isqrt k.toNat
        let x ← need env fs (-r) r a
        let y ← need env fs (-r) r b
        pure { (x.append y) with split := true }
  -- Decimals are their unscaled integers, added and multiplied exactly.
  | .bin .dadd a b => need env fs lo hi (.bin .add a b)
  | .bin .dsub a b => need env fs lo hi (.bin .sub a b)
  | .bin .dmul a b => need env fs lo hi (.bin .mul a b)
  -- `a / c`: only `c = ±1` can leave the range (`ABS` is `a / -1`).
  | .bin .idiv a (.lit (.int c)) =>
    if c = 1 then need env fs lo hi a
    else if c = -1 then need env fs (-hi) (-lo) a
    else if lo ≤ 0 ∧ 0 ≤ hi then pure {} else throw "it needs a quotient out of range"
  -- A branch runs only on rows its condition lets through: what the
  -- condition implies there needs no precondition. When each branch's
  -- ranges would also restrict the other branch's rows, there is no single
  -- weakest bound (`substring`'s offset from the start or from the end).
  | .ifThen c t e => do
    let et := c.refine env
    let ee := c.refineNeg env
    let x := (← need et fs lo hi t).within et
    let y := (← need ee fs lo hi e).within ee
    let both := !(x.within ee).cols.isEmpty && !(y.within et).cols.isEmpty
    pure { x.append y with split := x.split || y.split || both }
  -- `a / b` with `b` a column: `|a / b| ≤ |a|`, so `a` in a range symmetric
  -- about 0 within `[lo, hi]` keeps it in (`MIN / -1` is the overflow).
  | .bin .idiv a _ => need env fs (max lo (-hi)) (min hi (-lo)) a
  | e => throw s!"it reads {e.render}, which the inference does not look into"

/-- `need` with an open side: `none` stands for no bound. Codes of doubles
lie in `[negInf, nan]`, so those are the open ends, and the sides that stay
open are dropped from the result. -/
def needD (env : List AVal) (fs : List Fact) (lo hi : Option Int) (e : Expr) :
    Except String Found := do
  let l := lo.getD (FloatCode.negInf - 1)
  let h := hi.getD (FloatCode.nan + 1)
  let f ← need env fs l h e
  pure { f with cols := f.cols.map fun (j, b) =>
    (j, ⟨if lo.isNone && b.lo == some l then none else b.lo,
         if hi.isNone && b.hi == some h then none else b.hi⟩) }

/-- The finite doubles. -/
def finiteD (env : List AVal) (fs : List Fact) : Expr → Except String Found :=
  needD env fs (some (FloatCode.negInf + 1)) (some (FloatCode.posInf - 1))

/-- A divisor that must not be 0: `$j + c` needs `$j ≠ -c`. -/
def nonZero : Expr → Except String Found
  -- A conversion to a double is 0 exactly where its integer or decimal is.
  | .un .itof x | .un (.dtof _) x => nonZero x
  | x => match x.linTerm with
    | some (j, c) => pure { nes := [(j, -c)] }
    | none => throw s!"it divides by {x.render}, which the inference does not look into"

/-- The range an expression with an issue must stay in, applied to its
operand where the issue is about the operand: overflow, division by zero,
domain errors, casts out of range, and a `SUM` excepted. -/
def atIssue (env : List AVal) (fs : List Fact) : Issue × Expr → Except String Found
  | (.wraps, .un (.wrap n) a) => need env fs (-(2 ^ (n - 1))) (2 ^ (n - 1) - 1) a
  | (.wraps, .un (.dateTrunc u) a) => need env fs (minI64 + span u) maxI64 a
  -- A timestamp's sum or difference stays inside ±(2⁶³ − 2), and the count it
  -- subtracts above −2⁶³ (D82, `BinFn.mayIssue`).
  | (.wraps, e@(.bin .add _ _)) =>
    if (e.absD env fs).mayTs then need env fs tsCountMin tsCountMax e
    else need env fs minI64 maxI64 e
  | (.wraps, e@(.bin .sub a b)) =>
    if (e.absD env fs).mayTs then do
      let x ← need env fs tsCountMin tsCountMax e
      if (a.absD env fs).mayTs then pure (x.append (← need env fs (minI64 + 1) maxI64 b))
      else pure x
    else need env fs minI64 maxI64 e
  | (.wraps, e) => need env fs minI64 maxI64 e
  -- 0001-01-01 is a Monday and starts every month, quarter and year, so the
  -- truncation of an operand in the reference's range is in it (D32).
  | (.overflow, .un (.dateTrunc _) a) => need env fs Time.tsMin Time.tsMax a
  | (.overflow, .un (.dayTrunc _) a) =>
    need env fs Time.dayMin Time.dayMax a
  | (.overflow, .un (.addMonths m false) a) =>
    need env fs Time.dayMin Time.dayMax (.un (.addMonths m false) a)
  | (.overflow, .un (.addMonths m true) a) =>
    need env fs Time.tsMin Time.tsMax (.un (.addMonths m true) a)
  | (.overflow, .un .timeOfDay a) | (.overflow, .un (.strftime _) a) | (.overflow, .un .asTime a)
  | (.overflow, .un (.datePart _) a) =>
    need env fs Time.tsMin Time.tsMax a
  | (.overflow, .un (.dayPart _) a) => need env fs Time.dayMin Time.dayMax a
  | (.overflow, .un (.bucket k _) a) => need env fs (Time.tsMin + k) Time.tsMax a
  | (.overflow, .bin .dateAdd a b) => do
    -- Both the date and the result are in range.
    let x ← need env fs Time.dayMin Time.dayMax a
    let y ← need env fs Time.dayMin Time.dayMax (.bin .dateAdd a b)
    pure (x.append y)
  | (.overflow, e@(.bin .idiv _ _)) => need env fs minI64 maxI64 e
  | (.overflow, .un (.decimal p _) a) => need env fs (1 - 10 ^ p) (10 ^ p - 1) a
  | (.overflow, .bin .strRepeat s n) => match s.strBytes? with
    | some m => if m = 0 then pure {} else need env fs minI64 (Text.repeatMax / m) n
    | none => throw "it repeats a string that is not a constant"
  | (.divByZero, .bin _ _ b) => nonZero b
  | (.badCast, .un .ftoi a) => needD env fs (some FloatCode.castLo) (some FloatCode.castHi) a
  | (.badCast, .un (.narrow n) a) => need env fs (-(2 ^ (n - 1))) (2 ^ (n - 1) - 1) a
  | (.negExponent, .bin .ipow _ b) => need env fs 0 maxI64 b
  | (.domain, .un (.fmath f) a) => needD env fs f.lo? f.hi? a
  -- A negative base needs an integer exponent; a base ≥ 0 needs none.
  | (.domain, .bin .fpow a _) => needD env fs (some 0) none a
  -- `fmod(±∞, y)`.
  | (.domain, .bin .fmod a _) => finiteD env fs a
  -- `∞ - ∞`, `0 · ∞`, `∞ / ∞`: either side finite rules it out.
  | (.domain, .bin .fadd a b) | (.domain, .bin .fsub a b) | (.domain, .bin .fmul a b)
  | (.domain, .bin .fdiv a b) => do
    let x ← finiteD env fs a
    let y ← finiteD env fs b
    pure { x.append y with split := true }
  -- A logarithm of a positive number to a finite positive base other than 1:
  -- of `+∞` to base `+∞` it raises (`logb?`, #4441 W3).
  | (.domain, .bin .flogb x b) => do
    let fx ← needD env fs (some 1) none x
    let fb ← needD env fs (some 1) (some (FloatCode.posInf - 1)) b
    let one ← match b.linTerm with
      | some (j, c) => pure ({ nes := [(j, FloatCode.one - c)] } : Found)
      | none => throw s!"its base is {b.render}, which the inference does not look into"
    pure ((fx.append fb).append one)
  | (.domain, .bin (.substr n _) _ a) =>
    if n.all fun n => decide ((n : Int) < Text.substrMax) then
      need env fs (-Text.substrMax) (Text.substrMax - 1) a
    else throw "its length is a constant out of range"
  | (k, _) => throw s!"the inference does not cover this kind of {k.name}"

/-! ## Down to the base tables -/

/-- The reason no bound on a base column reaches a window function's value. -/
def readsWindow : String := "it reads the value of a window function"

/-- The base-table columns behind a node's input columns `f.cols`, each
pulled down by `pull`, and whether a choice was made on the way. -/
def pullCols (pull : Nat → Bound → Except String (List (String × Nat × Bound) × Bool))
    (f : Except String Found) : Except String (List (String × Nat × Bound) × Bool) := do
  let f ← f
  f.cols.foldlM (init := ([], f.split)) fun (out, split) (j, c) => do
    let (n, s) ← pull j c
    pure (out ++ n, split || s)

/-- The base-table columns `(table, column, range)` behind column `i` of
`r` that keep it in `b`, and whether a choice was made on the way. -/
def pullNeeds (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    Rel → Nat → Bound → Except String (List (String × Nat × Bound) × Bool)
  | .read t, i, b => pure ([(t, i, b)], false)
  | .values _ _, _, _ => throw "it reads a value written in the query (VALUES)"
  | .filter r _, i, b | .fetch r _ _, i, b | .orderBy r _, i, b | .distinct r, i, b
  | .semi r _ _ _, i, b => pullNeeds cat A F T r i b
  | .emit r m, i, b => match m[i]? with
    | some j => pullNeeds cat A F T r j b
    | none => throw "it reads a column out of range"
  | .project r es, i, b =>
    if i < r.arity cat then pullNeeds cat A F T r i b
    else match es[i - r.arity cat]?, b.lo, b.hi with
      | some e, some lo, some hi =>
        pullCols (pullNeeds cat A F T r) (need (r.aeval cat A F T true) (r.facts cat F T) lo hi e)
      | _, _, _ => throw "it needs an unbounded range"
  | .cross a c, i, b | .join a c _ _, i, b =>
    if i < a.arity cat then pullNeeds cat A F T a i b
    else pullNeeds cat A F T c (i - a.arity cat) b
  | .unionAll a c, i, b => do
    let (x, s) ← pullNeeds cat A F T a i b
    let (y, s') ← pullNeeds cat A F T c i b
    pure (x ++ y, s || s')
  | .window r _ _ fs, i, b =>
    if i < r.arity cat then pullNeeds cat A F T r i b
    else match fs[i - r.arity cat]?, b.hi with
      -- A row number or rank is between 1 and the window input's row count:
      -- no column bound rules out its upper end, a row bound does (#4770).
      | some .rowNumber, some hi | some (.rank _), some hi | some (.denseRank _), some hi
      | some (.ntile _), some hi =>
        if decide (1 ≤ hi) && b.lo.all fun lo => decide (lo ≤ 1) then
          throw s!"it reads a row number or rank, which is at most the window input's row \
            count: a bound of {hi} rows on that input rules it out"
        else throw readsWindow
      | _, _ => throw readsWindow
  | .unnest r col, i, b =>
    if i ≠ col then pullNeeds cat A F T r i b else throw "it reads an UNNEST element"
  | .aggregate r gs ms, i, b =>
    let pull (lo hi : Int) (e : Expr) :=
      pullCols (pullNeeds cat A F T r) (need (r.aeval cat A F T true) (r.facts cat F T) lo hi e)
    let go (e : Expr) : Except String (List (String × Nat × Bound) × Bool) :=
      match b.lo, b.hi with
      | some lo, some hi => pull lo hi e
      | _, _ => throw "it needs an unbounded range"
    let other : Except String (List (String × Nat × Bound) × Bool) :=
      throw "it reads the value of an aggregate other than MIN or MAX"
    match gs[i]? with
    | some g => go g
    | none => match ms[i - gs.length]? with
      -- MIN and MAX are values of their argument.
      | some m => if m.fn = .min ∨ m.fn = .max then go m.arg
        -- A `SUM` of values of one sign keeps that sign (or is NULL), and
        -- a `COUNT` is never negative: for a postcondition's half-line.
        else match m.fn, b.lo, b.hi with
          | .sum, some lo, some hi =>
            if opensAbove hi ∧ lo ≤ 0 then pull 0 far m.arg
            else if opensBelow lo ∧ 0 ≤ hi then pull (-far) 0 m.arg
            else other
          | .count, some lo, some hi => if opensAbove hi ∧ lo ≤ 0 then pure ([], false) else other
          | _, _, _ => other
      | none => throw "it reads a column out of range"

/-- What keeps a divisor at column `i` of `r` from holding `k`: base-table
columns that must not hold a value, ranges (a `SUM` of integers that are
each at least 1 is not 0), and columns that must not be NULL (a grouped
`COUNT` of them is at least 1). -/
structure Pulled where
  nes : List (String × Nat × Int) := []
  needs : List (String × Nat × Bound) := []
  notNull : List (String × Nat) := []

def Pulled.append (a b : Pulled) : Pulled :=
  ⟨a.nes ++ b.nes, a.needs ++ b.needs, a.notNull ++ b.notNull⟩

/-- The base-table columns behind column `i` of `r` that must not be NULL
for it not to be NULL. -/
def pullNotNull (cat : Catalog) : Rel → Nat → Except String (List (String × Nat))
  | .read t, i => pure [(t, i)]
  | .values _ _, _ => throw "it reads a value written in the query (VALUES)"
  | .filter r _, i | .fetch r _ _, i | .orderBy r _, i | .distinct r, i
  | .semi r _ _ _, i => pullNotNull cat r i
  | .emit r m, i => match m[i]? with
    | some j => pullNotNull cat r j
    | none => throw "it reads a column out of range"
  | .project r es, i =>
    if i < r.arity cat then pullNotNull cat r i
    else match es[i - r.arity cat]?.bind Expr.linTerm with
      | some (j, _) => pullNotNull cat r j
      | none => throw "it counts a computed value"
  | .cross a c, i =>
    if i < a.arity cat then pullNotNull cat a i else pullNotNull cat c (i - a.arity cat)
  | .join a c t _, i =>
    if i < a.arity cat then pullNotNull cat a i
    else if t = .inner then pullNotNull cat c (i - a.arity cat)
    else throw "it counts a column a LEFT JOIN may leave NULL"
  | .unionAll a c, i => do pure ((← pullNotNull cat a i) ++ (← pullNotNull cat c i))
  | .window r _ _ _, i =>
    if i < r.arity cat then pullNotNull cat r i else throw readsWindow
  | .unnest r col, i =>
    if i ≠ col then pullNotNull cat r i else throw "it reads an UNNEST element"
  | .aggregate r gs ms, i =>
    let go (e : Expr) := match e.linTerm with
      | some (j, _) => pullNotNull cat r j
      | none => throw "it counts a computed value"
    match gs[i]? with
    | some g => go g
    | none => match ms[i - gs.length]? with
      | some m => if (m.fn = .min ∨ m.fn = .max) ∧ m.filter.isNone then go m.arg
        else throw "it counts the value of an aggregate other than MIN or MAX"
      | none => throw "it reads a column out of range"

/-- The base-table columns behind text column `i` of `r`: their values are its
values, or NULL. -/
def pullText (cat : Catalog) : Rel → Nat → Except String (List (String × Nat))
  | .read t, i => pure [(t, i)]
  | .values _ _, _ => throw "it reads text written in the query (VALUES)"
  | .filter r _, i | .fetch r _ _, i | .orderBy r _, i | .distinct r, i
  | .semi r _ _ _, i => pullText cat r i
  | .emit r m, i => match m[i]? with
    | some j => pullText cat r j
    | none => throw "it reads a column out of range"
  | .project r es, i =>
    if i < r.arity cat then pullText cat r i
    else match es[i - r.arity cat]? with
      | some (.field j) => pullText cat r j
      | _ => throw "it reads computed text"
  | .cross a c, i | .join a c _ _, i =>
    if i < a.arity cat then pullText cat a i else pullText cat c (i - a.arity cat)
  | .unionAll a c, i => do pure ((← pullText cat a i) ++ (← pullText cat c i))
  | .window r _ _ _, i =>
    if i < r.arity cat then pullText cat r i else throw readsWindow
  | .unnest r col, i =>
    if i ≠ col then pullText cat r i else throw "it reads an UNNEST element"
  | .aggregate r gs ms, i =>
    let go (e : Expr) := match e with
      | .field j => pullText cat r j
      | _ => throw "it reads computed text"
    match gs[i]? with
    | some g => go g
    | none => match ms[i - gs.length]? with
      | some m => if (m.fn = .min ∨ m.fn = .max) ∧ m.filter.isNone then go m.arg
        else throw "it reads the value of an aggregate other than MIN or MAX"
      | none => throw "it reads a column out of range"

/-- Is the function a regular expression with a class (`Text.classesDiffer`)? -/
def classRegex : Expr → Bool
  | .un (.regexMatch _) _ | .un (.regexExtract _ _) _ | .un (.regexReplace _ _ _) _ => true
  | _ => false

/-- The text operands of a `nonAscii` issue's expression. -/
def textOperands : Expr → List Expr
  | .un _ a => [a]
  | .bin _ a b => [a, b]
  | _ => []

/-- What keeps a text issue away (`nonAscii`, D43; `caseDiffers`, D51): the base-table
columns behind its text operands must satisfy the function's `TextNeed`; a literal
operand needs nothing if it satisfies it. -/
def textNeeds (cat : Catalog) (env : List AVal) (r : Rel) (e : Expr) : Bounds :=
  let need : TextNeed := match e with
    | .un .upper _ => .upperAgreed
    | .un .lower _ => .lowerAgreed
    | e => if classRegex e then .plain else .ascii
  let literalOk (s : String) : Bool := match need with
    | .plain => Text.isPlain s
    | .ascii => Text.isAscii s
    | .upperAgreed => !Text.upperRaises s
    | .lowerAgreed => !Text.lowerRaises s
  let columnOk (a : AVal) : Bool := match need with
    | .plain => a.plainOk
    | .ascii => a.asciiOk
    | .upperAgreed => a.upperOk
    | .lowerAgreed => a.lowerOk
  let step := fun (acc : Except String (List (String × Nat × TextNeed))) (x : Expr) => do
    let out ← acc
    match x with
    | .lit (.str s) =>
      if literalOk s then pure out
      else throw "it reads a literal that the text function treats differently on engines"
    | .field j =>
      if columnOk (env.getD j AVal.top) then pure out
      else pure (out ++ (← pullText cat r j).map fun (t, c) => (t, c, need))
    | _ => throw "it reads computed text, which the inference does not look into"
  match (textOperands e).foldl step (pure []) with
  | .ok out => { text := out }
  | .error why => { why := some why }

/-- What keeps column `i` of `r` from holding `k` (`Pulled`). -/
def pullNe (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    Rel → Nat → Int → Except String Pulled
  | .read t, i, k => pure { nes := [(t, i, k)] }
  | .values _ _, _, _ => throw "it reads a value written in the query (VALUES)"
  | .filter r _, i, k | .fetch r _ _, i, k | .orderBy r _, i, k | .distinct r, i, k
  | .semi r _ _ _, i, k => pullNe cat A F T r i k
  | .emit r m, i, k => match m[i]? with
    | some j => pullNe cat A F T r j k
    | none => throw "it reads a column out of range"
  | .project r es, i, k =>
    if i < r.arity cat then pullNe cat A F T r i k
    else match es[i - r.arity cat]?.bind Expr.linTerm with
      | some (j, c) => pullNe cat A F T r j (k - c)
      | none => throw "it divides by a computed value"
  | .cross a c, i, k | .join a c _ _, i, k =>
    if i < a.arity cat then pullNe cat A F T a i k else pullNe cat A F T c (i - a.arity cat) k
  | .unionAll a c, i, k => do
    pure ((← pullNe cat A F T a i k).append (← pullNe cat A F T c i k))
  | .window r _ _ _, i, k =>
    if i < r.arity cat then pullNe cat A F T r i k
    else throw readsWindow
  | .unnest r col, i, k =>
    if i ≠ col then pullNe cat A F T r i k else throw "it reads an UNNEST element"
  | .aggregate r gs ms, i, k =>
    let go (e : Expr) := match e.linTerm with
      | some (j, c) => pullNe cat A F T r j (k - c)
      | none => throw "it divides by a computed value"
    match gs[i]? with
    | some g => go g
    | none => match ms[i - gs.length]? with
      | some m =>
        if m.fn = .min ∨ m.fn = .max then go m.arg
        -- A `SUM` of integers that are each at least 1 is not 0; without
        -- values it is NULL, which divides to NULL.
        else if m.fn = .sum ∧ k = 0 then do
          let f ← need (r.aeval cat A F T true) (r.facts cat F T) 1 maxI64 m.arg
          if f.split then throw "it divides by the SUM of a computed value"
          let (out, _) ← pullCols (pullNeeds cat A F T r) (pure f)
          pure { needs := out }
        -- A grouped `COUNT` of a value that is never NULL is at least 1:
        -- every group has a row.
        else if m.fn = .count ∧ k = 0 ∧ !gs.isEmpty ∧ m.filter.isNone then
          match m.arg with
          | .lit v => if v == .null then throw "it divides by a COUNT of NULL" else pure {}
          | e => match e.linTerm with
            | some (j, _) => do pure { notNull := ← pullNotNull cat r j }
            | none => throw "it divides by the COUNT of a computed value"
        else throw "it reads the value of an aggregate other than MIN or MAX"
      | none => throw "it reads a column out of range"

/-- The base-table columns behind a node's input columns `cols`. -/
def pullAll (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (r : Rel) (f : Found) : Bounds :=
  let nes := f.nes.foldl (init := pure ({} : Pulled)) fun acc (j, k) => do
    pure ((← acc).append (← pullNe cat A F T r j k))
  match pullCols (pullNeeds cat A F T r) (pure f), nes with
  | .ok (needs, split), .ok p =>
    { needs := needs ++ p.needs, split, nes := p.nes, notNull := p.notNull }
  | .error why, _ | _, .error why => { why := some why }

/-- The reason no bound on a base column reaches a list's element. -/
def readsElement : String := "it reads an element of a list, and the inference bounds columns only"

/-- Does `e` hold a lambda? -/
def hasLambda : Expr → Bool
  | .lit _ | .field _ => false
  | .un _ a => hasLambda a
  | .bin _ a b => hasLambda a || hasLambda b
  | .ifThen c t e => hasLambda c || hasLambda t || hasLambda e
  | .hof _ _ _ => true

/-- `e` with each lambda's body left out: its element unchanged. -/
def withoutBodies : Expr → Expr
  | .un f a => .un f (withoutBodies a)
  | .bin f a b => .bin f (withoutBodies a) (withoutBodies b)
  | .ifThen c t e => .ifThen (withoutBodies c) (withoutBodies t) (withoutBodies e)
  | .hof k l _ => .hof k (withoutBodies l) (.field 0)
  | e => e

/-- How many lambdas enclose the call `x`, for each place it stands in, below `d` lambdas. -/
def lambdasAround (x : Expr) : Nat → Expr → List Nat
  | _, .lit _ | _, .field _ => []
  | d, .un f a => if Expr.un f a == x then [d] else lambdasAround x d a
  | d, .bin f a b =>
    if Expr.bin f a b == x then [d] else lambdasAround x d a ++ lambdasAround x d b
  | d, .ifThen c t e => lambdasAround x d c ++ lambdasAround x d t ++ lambdasAround x d e
  | d, .hof _ l b => lambdasAround x d l ++ lambdasAround x (d + 1) b

#guard
  let cast (i : Nat) := Expr.un (.decimal 10 0) (.field i)
  let list := Expr.hof .transform (.field 1) (cast 0)
  lambdasAround (cast 0) 0 (.bin .eq list (cast 0)) == [1, 0] &&
    lambdasAround (cast 1) 0 list == [] && hasLambda list &&
    lambdasAround (cast 0) 0 (withoutBodies list) == []

/-- Why no bound rules out an issue under `d` lambdas, whose first columns are elements and
no table's (#5664): the inference's own reason where it names no column, such as a divisor
that is 0. -/
def underLambdas (env : List AVal) (d : Nat) (ie : Issue × Expr) : Bounds :=
  let why := match atIssue (List.replicate d AVal.top ++ env) [] ie with
    | .ok _ => readsElement
    | .error why => if why.toList.any (· == '$') then readsElement else why
  { why := some why, lambdas := d }

/-- The bounds that rule out each overflow `e.mayIssues` reports on the rows
of `r`. -/
def onRows (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (r : Rel) (e : Expr) : List (Issue × Expr × Bounds) :=
  let env := r.aeval cat A F T true
  let fs := r.facts cat F T
  -- An issue is a list's element's only where it doesn't arise outside the list too: that one
  -- has a column to bound, and once the bound is stated the element's is left.
  let lists := hasLambda e
  let outside := if lists then (withoutBodies e).mayIssues env fs else []
  (e.mayIssues env fs).map fun ie =>
    let d := if !lists || outside.contains (ie.1, withoutBodies ie.2) then 0 else
      ((lambdasAround ie.2 0 e).filter (· ≠ 0)).min?.getD 0
    (ie.1, ie.2, if d ≠ 0 then underLambdas env d ie else
      if ie.1 == .nonAscii || ie.1 == .caseDiffers then textNeeds cat env r ie.2 else
      match atIssue env fs ie with
      | .ok f => pullAll cat A F T r f
      | .error why => { why := some why })

/-- Each issue of `Rel.mayIssues` with what would rule it out, in the same
walk. -/
def Rel.bounds (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    Bool → Rel → List (Issue × Expr × Bounds)
  | _, .read _ | _, .values _ _ => []
  | _, .filter r c => Rel.bounds cat A F T true r ++ onRows cat A F T (r.loose cat) c
  | u, .project r es =>
    let s := if u then r.loose cat else r
    Rel.bounds cat A F T u r ++ es.flatMap (onRows cat A F T s)
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r
  | u, .unnest r _ | u, .window r _ _ _ => Rel.bounds cat A F T u r
  | u, .cross a b | u, .unionAll a b => Rel.bounds cat A F T u a ++ Rel.bounds cat A F T u b
  | _, .join a b _ on | _, .semi a b _ on =>
    Rel.bounds cat A F T true a ++ Rel.bounds cat A F T true b ++
      onRows cat A F T (Rel.cross (a.loose cat) (b.loose cat)) on
  | u, .aggregate r gs ms =>
    let s := if u then r.loose cat else r
    Rel.bounds cat A F T u r ++ (gs ++ ms.flatMap Measure.exprs).flatMap (onRows cat A F T s)

/-! ## Suggestions for postconditions

An unproved postcondition that compares a value with a constant would hold
if the value stayed in a range: `_.x * 2 <= 100` holds when `x <= 50`. The
same backward analysis finds that range on the base-table columns. Unlike a
bound against an error it is never assumed, only suggested
(`Report.suggestions` in `sverify`): it changes what the transformation
promises, which only its author can decide.

A postcondition's range is a half-line (`opensAbove`, `opensBelow`), which a
product reaches with factors of one sign and a `SUM` with values of one
sign (#663). Where several ranges would do, the result is marked `split`:
the caller still suggests it, since it confirms every suggestion by a proof
before showing it. -/

/-- Drop the sides that come from `far`. -/
def openSide (b : Bound) : Bound :=
  ⟨b.lo.filter (! opensBelow ·), b.hi.filter (! opensAbove ·)⟩

/-- Ranges of the columns of `env` that make the condition TRUE: a
conjunction of comparisons of a value with a constant. -/
partial def holds (env : List AVal) (fs : List Fact) : Expr → Except String Found
  | .bin .and p q => do pure ((← holds env fs p).append (← holds env fs q))
  | .bin .lt a (.lit (.int k)) => need env fs (-far) (k - 1) a
  | .bin .lt (.lit (.int k)) a => need env fs (k + 1) far a
  | .un .not (.bin .lt a (.lit (.int k))) => need env fs k far a
  | .un .not (.bin .lt (.lit (.int k)) a) => need env fs (-far) k a
  | .bin .eq a (.lit (.int k)) | .bin .eq (.lit (.int k)) a => need env fs k k a
  | e => throw s!"it is {e.render}, not a comparison with a constant"

/-- The base-table ranges that make column `i` of a postcondition's plan
TRUE (the plan selects the condition from the transformation's output). -/
def suggest (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    Rel → Nat → Bounds
  | .emit r m, i => match m[i]? with
    | some j => suggest cat A F T r j
    | none => { why := some "it reads a column out of range" }
  | .project r es, i =>
    if i < r.arity cat then { why := some "it is a column, not a comparison" }
    else match es[i - r.arity cat]? with
      | some c => match holds (r.aeval cat A F T true) (r.facts cat F T) c with
        | .ok f =>
          let b := pullAll cat A F T r f
          { b with needs := b.needs.map fun (t, i, r) => (t, i, openSide r) }
        | .error why => { why := some why }
      | none => { why := some "it reads a column out of range" }
  | _, _ => { why := some "the postcondition's plan is not a selection" }

/-- The intersection of two ranges. -/
def meet (a b : Bound) : Bound :=
  ⟨match a.lo, b.lo with
    | some x, some y => some (max x y) | x, none => x | none, y => y,
   match a.hi, b.hi with
    | some x, some y => some (min x y) | x, none => x | none, y => y⟩

/-- The ranges without the sides each column's schema and preconditions
already imply. -/
def trim (A : String → List AVal) (needs : List (String × Nat × Bound)) :
    List (String × Nat × Bound) :=
  needs.filterMap fun (t, i, b) =>
    let known := ((A t).getD i AVal.top).int.getD Bound.top
    let lo := b.lo.filter fun l => !(known.lo.any (l ≤ ·))
    let hi := b.hi.filter fun h => !(known.hi.any (· ≤ h))
    if lo.isNone && hi.isNone then none else some (t, i, ⟨lo, hi⟩)

/-- One range per column for the overflows that have exact bounds, without
the sides the column's schema and preconditions already imply. -/
def merged (A : String → List AVal) (bs : List (Issue × Expr × Bounds)) :
    List (String × Nat × Bound) :=
  let exact := bs.filterMap fun (_, _, b) => if b.split || b.why.isSome then none else some b.needs
  let all := exact.flatten.foldl (init := ([] : List (String × Nat × Bound))) fun acc (t, i, b) =>
    match acc.find? (fun (t', i', _) => t' == t && i' == i) with
    | some (_, _, b') => acc.map fun x => if x.1 == t && x.2.1 == i then (t, i, meet b b') else x
    | none => acc ++ [(t, i, b)]
  trim A all

/-- The base-table columns that must not be NULL, for the issues that have
exact bounds. -/
def mergedNotNull (bs : List (Issue × Expr × Bounds)) : List (String × Nat) :=
  (bs.filterMap fun (_, _, b) => if b.split || b.why.isSome then none else some b.notNull).flatten.eraseDups

/-- The base-table text columns that must satisfy a `TextNeed`, for the issues that have
exact bounds. A column keeps its strongest need: `plain` over `ascii` over the
function-specific `upperAgreed` and `lowerAgreed` (`ascii` implies both), and those two both
if both are needed. -/
def mergedText (bs : List (Issue × Expr × Bounds)) : List (String × Nat × TextNeed) :=
  let all := (bs.filterMap fun (_, _, b) => if b.split || b.why.isSome then none else some b.text).flatten
  (all.map fun (t, c, _) => (t, c)).eraseDups.flatMap fun (t, c) =>
    let ks := all.filterMap fun (t', c', k) => if t' == t && c' == c then some k else none
    if ks.contains .plain then [(t, c, .plain)]
    else if ks.contains .ascii then [(t, c, .ascii)]
    else ([TextNeed.upperAgreed, .lowerAgreed].filter ks.contains).map (t, c, ·)

/-- The values each base-table column must not hold, for the issues that
have exact bounds. -/
def mergedNes (bs : List (Issue × Expr × Bounds)) : List (String × Nat × Int) :=
  (bs.filterMap fun (_, _, b) => if b.split || b.why.isSome then none else some b.nes).flatten.eraseDups

-- The aggregates whose overflow to `±∞` the inferred precondition covers
-- (`AggFn.infAgg`) are the ones whose function group lists `float_overflow`
-- (`Functions.groups`), so an engine's table can state what it gives there (#1601).
#guard [AggFn.count, .sum, .fsum, .avg, .min, .max, .iavg, .var false false, .var true true,
  .cov false, .cov true, .corr].all fun f =>
    f.infAgg == ((Functions.rowOf (.agg f)).map fun r =>
      ((Functions.groups.lookup r.group).getD []).contains "float_overflow").getD false

end Substrait.Infer
