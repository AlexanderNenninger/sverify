import Sverify.Core.Robust
import Sverify.Core.Float
import Sverify.Core.Rel

/-!
# The margin check of a threshold on a double `SUM` (#929)

A filter `SUM(x) > t` over an aggregate keeps a group on an engine as on the
reference when the engine's sum is far enough from `t`, which the data
decides, not the plan. `Rel.marginCheck` writes the check as a plan of its
own: the filter's input aggregate with each group's `SUM(x)` (or `AVG(x)`), `COUNT(x)` and
`SUM(ABS(x))`, the groups that fail

  `|fl(v − t)| > fl(cₙ · fl(A + n · tiny))`, `cₙ = (8n + 16) · 2⁻⁵³`,

or have more than `2³²` values, and their count. A group with no values has a
NULL sum, which the filter drops on the reference and on every engine; the
check decides the others, whose `n ≥ 1` gives `mag xs ≥ tiny`, as
`StdModel.check_sound` needs. On an engine whose sums are
`StdModel.Summed` (its `sum_order` row), a count of `0` puts every group's
sum, in the check and in the sink alike, on the reference's side of `t`
(`StdModel.margin_check` in `float-bounds/FloatBounds/Margin.lean`): the
filter keeps the reference's groups.

The check runs on the same engine and the same inputs as the sink, before
it (`Report.run`). Its constants are an integer times a power of two, exact
in doubles, given as codes (`marginEight`, `marginC0`, `marginUlp`,
`marginTiny`) that `MarginSound` reads; `|·|` is written with `fneg`, also
exact. `MarginSound` proves the check in the core's doubles: a group's row
the check does not flag passes it (`margin_row`), and a group that passes it
has every sum `Rel.AllowedP` allows on the reference's side of `t`
(`margin_sum`, `margin_avg`). `tests/test_margin.py` runs the check against
Python's arithmetic.

A sum of double sums has the same check over its innermost values (`Rel.nestSum`), with a
weight in the count's place (`margin_nest`).
-/

namespace Substrait

/-- `|e|` of a double, exact (`0.0`'s code is `0`). -/
def Expr.fabs (e : Expr) : Expr := .ifThen (.bin .lt e (.lit (.float 0))) (.un .fneg e) e

/-- A double literal. -/
def Expr.dlit (f : Float) : Expr := .lit (.float (FloatCode.ofFloat f))

/-- A condition of the finish's shape: an exact column (`ex`) compared with a literal, by `<` or `=`,
combined with `and` and `not`. Each such comparison takes the reference's branch on every engine: the
column holds the same value there, and a comparison reads a zero of either sign as `0.0`. A condition
that computes with the column (`1.0 / max(x) < 0`) is not of this shape. -/
def Expr.exactCond (ex : Nat → Bool) : Expr → Bool
  | .bin .and a b => a.exactCond ex && b.exactCond ex
  | .un .not c => c.exactCond ex
  | .bin .lt a b | .bin .eq a b =>
    match a, b with
    | .field j, .lit _ => ex j
    | .lit _, .field j => ex j
    | _, _ => false
  | _ => false

/-- What an expression passes of the aggregate's columns, where `ex` says which columns are exact on
every engine (`exactMeasure`, and the keys): `some none` for a constant, `some (some j)` for
the double sum's column `j` itself, `none` for anything else. A `CASE` passes the one column its
branches end in when its conditions are of the finish's shape over exact columns
(`Expr.exactCond`). -/
def Expr.passes (ex : Nat → Bool) : Expr → Option (Option Nat)
  | .lit _ => some none
  | .field j => some (some j)
  | .ifThen c t e =>
    if c.exactCond ex then
      match t.passes ex, e.passes ex with
      | some a, some b =>
        match a, b with
        | none, none => some none
        | some j, none | none, some j => some (some j)
        | some j, some k => if j == k then some (some j) else none
      | _, _ => none
    else none
  | _ => none

/-- A comparison of an aggregate's column `j` with a constant `t`, the
condition of a threshold filter: `(j, t)`. The column is a bare column, or an expression that passes
it (`Expr.passes`): the finishing `CASE` a lowering writes for `SUM` and `AVG` of doubles (#341), whose
conditions read the extremes and whose branches are NaN, `+∞` or the sum. Both sides of such a
filter agree on every engine: the conditions read exact columns, so each takes the reference's branch,
and a branch is a constant, the same on every engine, or the sum, which the check bounds. -/
def Expr.thresholdOf (col : Expr → Option Nat) : Expr → Option (Nat × Expr)
  | .bin .lt a b | .bin .eq a b =>
    match col a, col b with
    | some j, none => if b.cols.isEmpty then some (j, b) else none
    | none, some j => if a.cols.isEmpty then some (j, a) else none
    | _, _ => none
  | .un .not c => c.thresholdOf col
  | _ => none

/-- The column an expression passes (`Expr.passes`), when it is the sum's. -/
def Expr.sumCol (ex : Nat → Bool) (e : Expr) : Option Nat :=
  match e.passes ex with
  | some (some j) => some j
  | _ => none

/-- The values a sum's measure adds are the same on every engine: a column, or a column kept where
it is below a constant (the guard of the lift of #341, whose comparison is exact). -/
def Expr.exactArg : Expr → Bool
  | .field _ => true
  | .ifThen (.bin .lt (.field i) (.lit _)) (.field j) (.lit .null) => i == j
  | _ => false

/-- The measures whose value is the same on every engine: a count, an integer sum, a minimum
and a maximum (by `Value.le`; their zero's sign is open, which a comparison with a constant does
not read, `Expr.exactCond`). -/
def AggFn.exactMeasure : AggFn → Bool
  | .count | .sum | .min | .max => true
  | _ => false

/-- The constant `c₀` of the check's `cₙ = (8n + c₀) · 2⁻⁵³`: `16` for a
`SUM`, `32` for an `AVG`. -/
def marginConst (avg : Bool) : Nat := if avg then 32 else 16

/-- The check's constants as codes, read by the check and by its proof
(`MarginSound`): `8`, `c₀`, `2⁻⁵³` and `2⁻¹⁰²²`. -/
def marginEight : Int := FloatCode.posCode (8 * 2 ^ 1074)
def marginC0 (avg : Bool) : Int := FloatCode.posCode (marginConst avg * 2 ^ 1074)
def marginUlp : Int := FloatCode.posCode (2 ^ 1021)
def marginTiny : Int := FloatCode.posCode (2 ^ 52)

#guard marginEight == FloatCode.ofFloat 8.0 && marginC0 false == FloatCode.ofFloat 16.0 &&
  marginC0 true == FloatCode.ofFloat 32.0 && marginUlp == FloatCode.ofFloat (Float.scaleB 1.0 (-53)) &&
  marginTiny == FloatCode.ofFloat (Float.scaleB 1.0 (-1022)) && FloatCode.ofFloat 0.0 == 0

/-- `TRUE` where `x` is a finite double: between `-∞` and `+∞` by canonical
codes, as `isFiniteCode (canon x)` (NaN's code is above `+∞`). -/
def Expr.finiteE (x : Expr) : Expr :=
  .bin .and (.bin .lt (.lit (.float FloatCode.negInf)) x) (.bin .lt x (.lit (.float FloatCode.posInf)))

/-- The check's `v − t`, of the sum or mean in column `s`. -/
def marginDiff (s : Nat) (t : Expr) : Expr := .bin .fsub (.field s) t

/-- The check's margin `fl(cₙ · fl(A + n · 2⁻¹⁰²²))` (divided by `n` first for
an `AVG`), from `COUNT(x)` in column `s + 1` and `SUM(ABS(x))` in `s + 2`;
`MarginSound.marginCode` is its value. -/
def marginExpr (s : Nat) (avg : Bool) : Expr :=
  let n := Expr.un .itof (.field (s + 1))
  let c := Expr.bin .fmul (.bin .fadd (.bin .fmul (.lit (.float marginEight)) n)
    (.lit (.float (marginC0 avg)))) (.lit (.float marginUlp))
  let p := Expr.bin .fadd (.field (s + 2)) (.bin .fmul n (.lit (.float marginTiny)))
  .bin .fmul c (if avg then .bin .fdiv p n else p)

/-- The check's flag over a row whose `v − t` is at `k` and margin at `k + 1`:
a group with values that fails the margin, or has more than `2³²` values. -/
def marginFlag (k s : Nat) : Expr :=
  let pass := Expr.bin .or (.bin .lt (.field (k + 1)) (.field k))
    (.bin .lt (.field (k + 1)) (.un .fneg (.field k)))
  let some := Expr.un .not (.bin .lt (.field (s + 1)) (.lit (.int 1)))
  .bin .or (.bin .and some (.un .not pass)) (.bin .lt (.lit (.int (2 ^ 32))) (.field (s + 1)))

/-- Is a group's sum or threshold an infinity or a NaN, the group having a value? `v − t` may then
be an error (`-∞ − -∞`), and no bound compares them. -/
def marginInf (s : Nat) (t : Expr) : Expr :=
  .bin .and (.un .not (.bin .lt (.field (s + 1)) (.lit (.int 1))))
    (.un .not (.bin .and (Expr.field s).finiteE t.finiteE))

/-- The columns the check projects at `k`, `k + 1` and `k + 2`: `v − t`, `0.0` in its place where
`marginInf` holds, the margin, and `marginInf`. -/
def marginCols (s : Nat) (t : Expr) (avg : Bool) : List Expr :=
  [.ifThen (marginInf s t) (.lit (.float 0)) (marginDiff s t), marginExpr s avg, marginInf s t]

/-- The check over `inner`, whose columns `s`, `s + 1`, `s + 2` hold the sum
or mean, `COUNT(x)` and `SUM(ABS(x))`, and whose arity is `k`: the difference
`v − t` and the margin are projected once, at `k` and `k + 1`, so that an
engine's SQL computes each once (a window's aggregate is not repeated), then
the groups (or rows) with a value whose sum or mean is within the margin of
`t`, that have more than `2³²` values, or whose sum or `t` isn't finite
(`marginInf`, ruling 667 H), are counted. A group with no values
(`n = 0`, its sum NULL) is not flagged: the filter drops it everywhere. -/
def marginCount (inner : Rel) (k s : Nat) (t : Expr) (avg : Bool) : Rel :=
  .aggregate (.filter (.project inner (marginCols s t avg)) (.bin .or (.field (k + 2)) (marginFlag k s))) []
    [{ fn := .count, arg := .lit (.int 1) }]

/-! ### Sums of sums (#5223)

A `SUM` over double sums is checked against the exact sum of the innermost values
(`margin_nest` in `MarginSound`, ruling 524): the same margin, with a weight in the count's
place. A plain sum's weight is its count, and a sum of values of weights `wᵢ` has the weight
`Σ (wᵢ + 3)`. -/

/-- A double `SUM` that adds each of its values once, in no order of its own: one a nest may
hold at any level. -/
def Measure.nests (m : Measure) : Bool :=
  m.fn == .fsum && !m.distinct && m.filter.isNone && m.sort.isEmpty

/-- The weight and the sum of magnitudes of a `SUM` over nested sums whose own are in the
columns `n` and `n + 1`. -/
def nestMeasures (n : Nat) : List Measure :=
  [{ fn := .sum, arg := .bin .add (.field n) (.lit (.int 3)) }, { fn := .fsum, arg := .field (n + 1) }]

/-- `r`, whose column `j` is a double `SUM`, with two more columns at its end: the sum's weight
and the sum of its innermost values' magnitudes. Through the operators that pass a column on
(emits, projections of fields, filters and sorts), and through a `SUM` over such a sum; `none`
for every other operator. Its base adds a column (`Expr.exactArg`), whose values the caller
asks to be exact (`Epsilon.summedExact`). -/
def Rel.nestSum (cat : Catalog) : Rel → Nat → Option Rel
  | .aggregate r gs ms, j => do
    guard (gs.length ≤ j)
    let m ← ms[j - gs.length]?
    guard m.nests
    match (match m.arg with | .field k => r.nestSum cat k | _ => none) with
    | some r' => some (.aggregate r' gs (ms ++ nestMeasures (r.arity cat)))
    | none =>
      guard m.arg.exactArg
      some (.aggregate r gs (ms ++ [{ fn := .count, arg := m.arg }, { fn := .fsum, arg := m.arg.fabs }]))
  | .emit r m, j => do
    let k ← m[j]?
    let r' ← r.nestSum cat k
    let n := r.arity cat
    some (.emit r' (m ++ [n, n + 1]))
  | .project r xs, j => do
    let n := r.arity cat
    let k ← if j < n then some j else match xs[j - n]? with
      | some (.field k) => some k
      | _ => none
    let r' ← r.nestSum cat k
    -- The two columns of `r'` come before the projected ones: put them last.
    some (.emit (.project r' xs)
      (List.range n ++ (List.range xs.length).map (n + 2 + ·) ++ [n, n + 1]))
  | .filter r c, j => (r.nestSum cat j).map (.filter · c)
  | .orderBy r keys, j => (r.nestSum cat j).map (.orderBy · keys)
  | _, _ => none

/-- The input a measure's nested sum is checked over: `r` with the weight and the magnitudes of
the column the measure adds (`Rel.nestSum`), where the measure is a `SUM` over double sums. -/
def Measure.nestOver (cat : Catalog) (r : Rel) (m : Measure) : Option Rel :=
  match m.arg with
  | .field k => if m.nests then r.nestSum cat k else none
  | _ => none

/-- A threshold filter the margin check covers (#929): the check, the
filter input's column of the double aggregate (`col`), the threshold in the
filter input's columns (`thr`, a constant or an exact column), whether
the aggregate is a window's (`win`, which needs `window_sum_algo` too), and
whether it adds double sums (`nested`, #5223). -/
structure MarginSite where
  check : Rel
  col : Nat
  thr : Expr
  win : Bool
  nested : Bool := false

/-- The two sides of a comparison. -/
def Expr.cmpSides : Expr → Option (Expr × Expr)
  | .bin .lt a b | .bin .eq a b => some (a, b)
  | .un .not c => c.cmpSides
  | _ => none

/-- Is the output column a window's `MAX` or `MIN` over the whole partition, over every value? -/
def Rel.wholeExtreme (cat : Catalog) : Rel × Nat → Bool
  | (.window r _ _ fns, a) => r.arity cat ≤ a && match fns[a - r.arity cat]? with
    | some (.agg m _ frame) => (m.fn == .max || m.fn == .min) && !m.distinct && m.filter.isNone &&
        frame.lo == .unboundedPreceding && frame.hi == .unboundedFollowing
    | _ => false
  | _ => false

/-- The window column that `e` passes (`Expr.sumCol`), where `trace` says which one each column it
reads is: a bare column's, or the sum's of a finishing `CASE` whose conditions read only the
extremes of the same window's whole partition. -/
def Expr.winCol (cat : Catalog) (trace : Nat → Option (Rel × Nat)) (e : Expr) :
    Option (Rel × Nat) := do
  let j ← e.sumCol fun k => (trace k).any (Rel.wholeExtreme cat)
  let (w, a) ← trace j
  guard (e.cols.all fun k => (trace k).any (·.1 == w))
  some (w, a)

/-- Where column `j` of `r` comes from through emits, projections of
fields, filters and sorts: a window node and its output column. With `finish`, also through the
finishing `CASE` of a sum (`Expr.winCol`): the column may then be a constant in its place. -/
def Rel.traceWin (cat : Catalog) (finish : Bool) : Rel → Nat → Option (Rel × Nat)
  | w@(.window ..), j => some (w, j)
  | .emit r m, j => m[j]?.bind (r.traceWin cat finish)
  | .project r es, j =>
    if j < r.arity cat then r.traceWin cat finish j
    else match es[j - r.arity cat]? with
      | some (.field k) => r.traceWin cat finish k
      | some e => if finish then e.winCol cat (r.traceWin cat finish) else none
      | none => none
  | .filter r _, j | .orderBy r _, j => r.traceWin cat finish j
  | _, _ => none

/-- The check of `x` against `y` in a filter over `i`: `x` a window's `SUM` or
`AVG` of a column over the whole partition, finished by a `CASE` or not, `y` a
constant or a column of the window's input. Per row, the partition's sum or mean against the row's `y`. -/
def marginWin (cat : Catalog) (i : Rel) (x y : Expr) : Option MarginSite := do
  let jx ← match x with | .field j => some j | _ => none
  let (w, a) ← i.traceWin cat true jx
  -- `y` over the window's own columns.
  let t ← match y with
    | .field j => do
      let (w', b) ← i.traceWin cat false j
      guard (w == w')
      some (.field b)
    | _ => if y.cols.isEmpty then some y else none
  let (r, part, sort, fns) ← match w with
    | .window r part sort fns => some (r, part, sort, fns)
    | _ => none
  let n := r.arity cat
  guard (n ≤ a && t.cols.all (· < n))
  let (m, s, frame) ← match fns[a - n]? with
    | some (.agg m s frame) => some (m, s, frame)
    | _ => none
  guard (frame.lo == .unboundedPreceding && frame.hi == .unboundedFollowing)
  guard ((m.fn == .fsum || m.fn == .avg) && !m.distinct && m.filter.isNone)
  let xi ← match m.arg with | .field xi => some xi | _ => none
  -- The frame is the whole partition, so any order gives its values; one by the
  -- partition's keys where the window has none (an engine may need one).
  let sort' := if sort.isEmpty then part.map fun p => ({ col := p } : SortKey) else sort
  -- `|x|` is a column below the window: the writers take a column as a window's argument.
  let w2 := Rel.window (.project r [(Expr.field xi).fabs]) part sort'
    [.agg m s frame, .agg { fn := .count, arg := .field xi } s frame,
      .agg { fn := .fsum, arg := .field n } s frame]
  some ⟨marginCount w2 (n + 4) (n + 1) t (m.fn == .avg), jx, y, true, false⟩

/-- **The margin check of a threshold filter**: the count of the groups (or
rows, for a window's aggregate) that fail it, a plan of one row and one
column. A filter over an aggregate whose condition compares a double `SUM`
or `AVG` of a column (not `DISTINCT`, no `FILTER`) with a constant, or a
filter comparing a window's `SUM` or `AVG` over the whole partition with a
constant or a column of the window's input. `none` otherwise. -/
def Rel.marginSite (cat : Catalog) : Rel → Option MarginSite
  | .filter (.aggregate r gs ms) c => do
    -- Keys, counts, integer sums and extremes are exact on every engine. A variance,
    -- a covariance, a quantile, a first or last value and a black box are not: engines
    -- differ in them, so a condition that reads one has no check.
    let ex (col : Nat) : Bool :=
      col < gs.length || (ms[col - gs.length]?.map (·.fn.exactMeasure)).getD false
    let (j, t) ← c.thresholdOf (·.sumCol ex)
    guard (gs.length ≤ j)
    let m ← ms[j - gs.length]?
    guard ((m.fn == .fsum || m.fn == .avg) && !m.distinct && m.filter.isNone && m.arg.exactArg)
    let (inner, nested) := match m.nestOver cat r with
      | some r' => (Rel.aggregate r' gs (m :: nestMeasures (r.arity cat)), true)
      | none => (.aggregate r gs
        [m, { fn := .count, arg := m.arg }, { fn := .fsum, arg := m.arg.fabs }], false)
    some ⟨marginCount inner (gs.length + 3) gs.length t (m.fn == .avg), j, t, false, nested⟩
  | .filter i c => do
    let (x, y) ← c.cmpSides
    (marginWin cat i x y).orElse fun _ => marginWin cat i y x
  | _ => none

/-- The check alone. -/
def Rel.marginCheck (cat : Catalog) (r : Rel) : Option Rel := (r.marginSite cat).map (·.check)

/-- What the margin check decides, for the report (#929): the conditions of
`StdModel.margin_check` it checks on each group. -/
def marginConditions : List String :=
  [s!"|SUM(x) − t| > (8n + {marginConst false}) · 2⁻⁵³ · (SUM(|x|) + n · 2⁻¹⁰²²), computed in doubles",
   "n ≤ 2³² values", "SUM(x) and t are finite", "n ≥ 1, or the group's sum is NULL and the filter drops it everywhere"]

/-- `marginConditions` of a sum of sums, whose margin has a weight for its count (#5223). -/
def nestConditions : List String :=
  [s!"|SUM(s) − t| > (8w + {marginConst false}) · 2⁻⁵³ · (Σ|x| + w · 2⁻¹⁰²²), computed in doubles, " ++
     "with x the innermost values",
   "w, the weight: COUNT(x) of an innermost sum, and SUM(w + 3) at each level above it",
   "w ≤ 2³²", "SUM(s) and t are finite", "the group has a value, or its sum is NULL and the filter drops it everywhere"]

/-- A double as a report prints it: an integer without its `.0`. -/
def fmtDouble (f : Float) : String :=
  if f == f.round && f.abs < 1.0e15 then
    (if f < 0 then "-" else "") ++ toString f.abs.toUInt64
  else toString f

/-- The margin checks of a plan's threshold filters, outermost first. -/
def Rel.marginChecks (cat : Catalog) : Rel → List Rel
  | r@(.filter i _) => (r.marginCheck cat).toList ++ i.marginChecks cat
  | .project i _ | .emit i _ | .fetch i _ _ | .window i .. | .orderBy i _ | .distinct i
  | .aggregate i _ _ | .unnest i _ => i.marginChecks cat
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ =>
    a.marginChecks cat ++ b.marginChecks cat
  | .read _ | .values _ _ => []

/-! ## Examples -/

private def exCat : Catalog := fun _ => ⟨2, []⟩

private def having (c : Expr) : Rel :=
  .filter (.aggregate (.read "orders") [.field 0] [{ fn := .fsum, arg := .field 1 }]) c

-- An `AVG` threshold has one too.
#guard (Rel.filter (.aggregate (.read "orders") [.field 0] [{ fn := .avg, arg := .field 1 }])
  (.bin .lt (Expr.dlit 50.0) (.field 1))).marginCheck exCat |>.isSome
-- `SUM(amount) > 1000`, `>=` and `=` have a check; a threshold on the key,
-- a `COUNT`, or a column on both sides has none.
#guard (having (.bin .lt (.un .itof (.lit (.int 1000))) (.field 1))).marginCheck exCat |>.isSome
#guard (having (.un .not (.bin .lt (.field 1) (Expr.dlit 1000.0)))).marginCheck exCat |>.isSome
#guard (having (.bin .eq (.field 1) (Expr.dlit 1000.0))).marginCheck exCat |>.isSome
#guard (having (.bin .lt (.lit (.int 3)) (.field 0))).marginCheck exCat |>.isNone
#guard (Rel.filter (.aggregate (.read "orders") [.field 0] [{ fn := .count, arg := .field 1 }])
  (.bin .lt (.lit (.int 3)) (.field 1))).marginCheck exCat |>.isNone
#guard (having (.bin .lt (.field 0) (.field 1))).marginCheck exCat |>.isNone
-- A finish whose condition reads a measure the engines compute differently (`stddev(x) > 0.5`:
-- `CASE WHEN 0.5 < stddev THEN sum ELSE 0 END > 10`) has no check, and one that reads a maximum
-- through arithmetic has none either; a maximum compared with a constant has one.
private def finish (cond : Expr) (f : AggFn) : Rel :=
  .filter (.aggregate (.read "orders") [.field 0]
    [{ fn := .fsum, arg := .field 1 }, { fn := f, arg := .field 1 }])
    (.bin .lt (Expr.dlit 10.0) (.ifThen cond (.field 1) (.lit (.float 0))))
#guard (finish (.bin .lt (Expr.dlit 0.5) (.field 2)) (.var true true)).marginCheck exCat |>.isNone
#guard (finish (.bin .lt (Expr.dlit 0.5) (.field 2)) .max).marginCheck exCat |>.isSome
#guard (finish (.bin .lt (.bin .fdiv (Expr.dlit 1.0) (.field 2)) (Expr.dlit 0.0)) .max).marginCheck
  exCat |>.isNone
-- A constant that is computed (a cast) may differ between engines: only a literal counts.
#guard (finish (.bin .lt (.un .itof (.lit (.int 1))) (.field 2)) .max).marginCheck exCat |>.isNone
-- A row's value against its partition's mean, through the projection and
-- emit that put them side by side (`readings`: sensor, value).
#guard (Rel.filter (.emit (.window (.read "r") [0] []
  [.agg { fn := .avg, arg := .field 1 } [] ⟨false, .unboundedPreceding, .unboundedFollowing⟩]) [0, 1, 2])
  (.bin .lt (.field 2) (.field 1))).marginCheck exCat |>.isSome
-- A partition's sum against a constant has one too (#6684), and one against the sum itself none.
private def winSum (hi : FrameBound) (distinct : Bool := false) (c : Expr) : Rel :=
  .filter (.window (.read "r") [0] []
    [.agg { fn := .fsum, arg := .field 1, distinct } [] ⟨false, .unboundedPreceding, hi⟩]) c
#guard [.bin .lt (Expr.dlit 0.5) (.field 2), .un .not (.bin .lt (.field 2) (Expr.dlit 0.5)),
    .bin .eq (.field 2) (.un .itof (.lit (.int 1)))].all fun c =>
  ((winSum .unboundedFollowing false c).marginSite exCat).any fun s => s.win && s.thr.cols.isEmpty
#guard ((winSum .unboundedFollowing false (.bin .lt (.field 2) (.field 2))).marginCheck exCat).isNone
#guard ((winSum .unboundedFollowing true (.bin .lt (.field 2) (Expr.dlit 0.5))).marginCheck exCat).isNone
-- The finish of a window's sum (`finishSum`'s shape, #341) is read as a grouped sum's is, against a
-- constant and a column. Its condition may read that window's extremes over the whole partition
-- alone, and a column a `CASE` passes is no threshold: the check would read another value there.
private def winFinish (cond : Expr) (c : Expr) (f : AggFn := .max)
    (hi : FrameBound := .unboundedFollowing) : Option MarginSite :=
  let all : Frame := ⟨false, .unboundedPreceding, .unboundedFollowing⟩
  (Rel.filter (.project (.window (.read "r") [0] []
      [.agg { fn := .fsum, arg := .field 1 } [] all,
       .agg { fn := f, arg := .field 1 } [] ⟨false, .unboundedPreceding, hi⟩])
    [.ifThen cond (.lit (.float FloatCode.posInf)) (.field 2),
     .ifThen cond (Expr.dlit 0.0) (.field 1)]) c).marginSite exCat
private def isInf (j : Nat) : Expr := .bin .eq (.field j) (.lit (.float FloatCode.posInf))
#guard [.bin .lt (Expr.dlit 0.5) (.field 4), .bin .lt (.field 4) (.field 1)].all fun c =>
  (winFinish (isInf 3) c).any fun s => s.win && s.col == 4
#guard (winFinish (isInf 1) (.bin .lt (Expr.dlit 0.5) (.field 4))).isNone
#guard (winFinish (isInf 2) (.bin .lt (Expr.dlit 0.5) (.field 4))).isNone
#guard (winFinish (isInf 3) (.bin .lt (Expr.dlit 0.5) (.field 4)) .avg).isNone
#guard (winFinish (isInf 3) (.bin .lt (Expr.dlit 0.5) (.field 4)) .max (.preceding 0)).isNone
#guard (winFinish (isInf 3) (.bin .lt (.field 5) (.field 4))).isNone
-- A running mean or sum (a frame that ends at the row) has none.
#guard (Rel.filter (.window (.read "r") [0] []
  [.agg { fn := .avg, arg := .field 1 } [] ⟨false, .unboundedPreceding, .preceding 0⟩])
  (.bin .lt (.field 2) (.field 1))).marginCheck exCat |>.isNone
#guard ((winSum (.preceding 0) false (.bin .lt (.field 2) (Expr.dlit 0.5))).marginCheck exCat).isNone
-- The finish a lowering writes for a `SUM` of doubles (#341): a guarded sum, the maximum and the minimum, and a
-- `CASE` on the extremes; the threshold on it has the check, and a `CASE` whose condition reads the
-- sum has none.
private def guardedSum : Rel := .aggregate (.read "orders") [.field 0]
  [{ fn := .fsum, arg := .ifThen (.bin .lt (.field 1) (.lit (.float FloatCode.posInf))) (.field 1) (.lit .null) },
   { fn := .max, arg := .field 1 }, { fn := .min, arg := .field 1 }]
private def finishSum : Expr :=
  .ifThen (.bin .eq (.field 2) (.lit (.float FloatCode.nan))) (.lit (.float FloatCode.nan))
    (.ifThen (.bin .and (.bin .eq (.field 2) (.lit (.float FloatCode.posInf)))
        (.bin .eq (.field 3) (.lit (.float FloatCode.negInf)))) (.lit (.float FloatCode.nan))
      (.ifThen (.bin .eq (.field 2) (.lit (.float FloatCode.posInf))) (.lit (.float FloatCode.posInf))
        (.field 1)))
#guard (Rel.filter guardedSum (.bin .lt (Expr.dlit 1.0) finishSum)).marginCheck exCat |>.isSome
#guard (Rel.filter guardedSum (.un .not (.bin .lt finishSum (Expr.dlit 1.0)))).marginCheck exCat |>.isSome
#guard (Rel.filter guardedSum (.bin .lt (Expr.dlit 1.0)
  (.ifThen (.bin .lt (.field 1) (Expr.dlit 0.0)) (.field 1) (Expr.dlit 0.0)))).marginCheck exCat |>.isNone
-- A sum of sums (#5223): the check over it is nested, through a projection and a filter too, at
-- every level; one of means, of distinct sums, or over a join is checked as a plain sum, which
-- `Epsilon.summedExact` refuses, since its values are not exact.
private def perPair (f : AggFn := .fsum) : Rel :=
  .aggregate (.read "orders") [.field 0, .field 1] [{ fn := f, arg := .field 1 }]
private def total (r : Rel) (k : Nat := 2) (distinct : Bool := false) : Rel :=
  .aggregate r [.field 0] [{ fn := .fsum, arg := .field k, distinct }]
private def nestedCheck (r : Rel) (c : Expr := .bin .lt (Expr.dlit 10.0) (.field 1)) : Option Bool :=
  ((Rel.filter r c).marginSite exCat).map (·.nested)
#guard nestedCheck (total perPair) == some true
#guard nestedCheck (total (.filter (.emit (.project perPair [.field 2]) [0, 3]) (.lit (.bool true))) 1) ==
  some true
#guard nestedCheck (total (total perPair) 1) == some true
#guard nestedCheck (total (perPair .avg)) == some false
#guard nestedCheck (total perPair 2 true) == none
#guard nestedCheck (total (.cross perPair (.read "orders"))) == some false
#guard nestedCheck (total (.read "orders") 1) == some false
-- The added columns are the last two, and the others stay where they were.
#guard (Rel.nestSum exCat (.project perPair [.field 2, .field 0]) 3).map (·.arity exCat) == some 7
#guard match Rel.nestSum exCat (.project perPair [.field 2, .field 0]) 3 with
  | some (.emit _ m) => m == [0, 1, 2, 5, 6, 3, 4]
  | _ => false
-- A check for each threshold filter, nested ones included.
#guard ((Rel.project (having (.bin .lt (Expr.dlit 1.0) (.field 1))) []).marginChecks exCat).length == 1

end Substrait
