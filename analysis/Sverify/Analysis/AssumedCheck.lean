import Sverify.Analysis.Safety
import Sverify.Analysis.Keys
import Sverify.Core.MarginCheck

/-!
# The check of the assumed issues, as a plan (#2018, ruling 195)

An assumed issue (`Issue.assumed`: a `SUM` that leaves its type, an operation
on finite doubles that gives `±∞`) is a precondition on the data the job
checks before it runs (`Report.assumed`, `Rel.AssumedHold`). The reference
raises wherever the plan as written evaluates such an operation, whatever
sits above it (`Rel.HasIssue`). An engine evaluates lazily: it prunes a column
nothing reads, pushes a filter or a limit below a projection and skips one
side of a join whose other side is empty, so a guard inside the plan the
engine runs is a side effect it may never take.

The check is therefore a plan of its own, whose result is the verdict: one
row, with one column per site of an assumed issue, `1` where the issue occurs
on some row the site evaluates and `0` otherwise. Each column is an aggregate
without groups at the root, which every engine computes and returns.

* `Expr.assumedFlag p e`: a condition on a row that is `TRUE` exactly where
  evaluating `e` runs into the issue `p` (`Expr.issues`): a `CASE` counts the
  branch it takes, a lambda every element.
* `Rel.assumedSites p u r`: the sites where `Rel.HasIssue` looks for `p`, each a
  plan of rows and the flag over them: an operator's input (its loose input
  under a filter or join, `Rel.loose`), the groups of a `SUM` (summed in
  38 digits, `Measure.wide`, which says how many rows they hold), and the
  frames the plan's windows compute.
* `assumedCheck`: the sites of a list of issues as one plan, and the issue
  each column checks.

On expressions the flags are sound: where evaluating `e` overflows to `±∞`
on a row, `e.assumedFlag p` holds on that row (`Expr.assumedFlag_of_issue`).
`AssumedCheckSound.lean` carries this through the plan's sites to the
check's row (`assumedCheck_sound`). The report and `Report._check_assumed` rest on the plan's output
values, never on an optimizer setting.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- `TRUE` where `x` is `+∞` or `-∞` (`Value.isInf`). -/
def Expr.infE (x : Expr) : Expr :=
  .bin .or (.bin .eq x (.lit (.float FloatCode.posInf))) (.bin .eq x (.lit (.float FloatCode.negInf)))

/-- `TRUE` where both doubles of a pair (`covar`'s and `corr`'s input, `x`
and `y` paired by `BinFn.pair`) are finite, as `finiteValue` has it: on the
two operands, which every writer can state (a lambda has no SQL form, #94). -/
def Expr.finitePairE : Expr → Expr
  | .bin .pair a b => .bin .and a.finiteE b.finiteE
  | x => .hof .allMatch x (Expr.field 0).finiteE

/-- `TRUE` where `x` is NULL; a pair, where one of its operands is
(`BinFn.pair`), stated on them, as the writers take a pair only as an
aggregate's argument. -/
def Expr.nullE : Expr → Expr
  | .bin .pair a b => .bin .or (.un .isNull a) (.un .isNull b)
  | x => .un .isNull x

/-- `p ∨ q`, of optional conditions. -/
def orFlag : Option Expr → Option Expr → Option Expr
  | some p, some q => some (.bin .or p q)
  | some p, none | none, some p => some p
  | none, none => none

/-- The condition under which the call `e` (its operands already evaluated)
runs into the overflow to `±∞` itself (`UnFn.infIssue`, `BinFn.infIssue`,
`issueAll`: an error of the call comes first, so a double divided by zero is
not an overflow). None where `e` cannot overflow. -/
def Expr.infFlag : Expr → Option Expr
  | e@(.un (.fmath .exp) a) => some (.bin .and a.finiteE e.infE)
  | e@(.bin f a b) =>
    if f.makesInf then
      let base := Expr.bin .and (.bin .and a.finiteE b.finiteE) e.infE
      -- A division by a zero is a division by zero, IEEE's too (D76).
      if f == .fdiv || f == .fdivIeee then
        some (.bin .and base (.un .not (.bin .eq b (.lit (.float 0)))))
      else some base
    else none
  | _ => none

/-- `1` where the optional condition is `TRUE`, `0` elsewhere. -/
def Expr.oneIf : Option Expr → Expr
  | some f => .ifThen f (.lit (.int 1)) (.lit (.int 0))
  | none => .lit (.int 0)

/-- **Where evaluating `e` runs into `p`**, as `Expr.issues` finds it: the
operands' conditions, and the call's own where the call is `p`'s expression.
A `CASE` evaluates its condition and the branch it takes. Its flag is a `CASE`
of `1` and `0`, compared outside it: the parser reads a boolean `CASE` as
evaluating every branch (`Parse.eagerly`), and the check would then divide on
the rows that the `CASE` guards (#6678). A lambda's body runs on every element
of its list. Only overflows to `±∞` arise in an expression;
a `SUM` that leaves its type arises in an aggregate (`Rel.assumedSites`). -/
def Expr.assumedFlag (p : Issue × Expr) : Expr → Option Expr
  | .lit _ | .field _ => none
  | e@(.un _ a) => orFlag (a.assumedFlag p) (if p == (.infinite, e) then e.infFlag else none)
  | e@(.bin _ a b) =>
    orFlag (orFlag (a.assumedFlag p) (b.assumedFlag p))
      (if p == (.infinite, e) then e.infFlag else none)
  | .ifThen c t e => orFlag (c.assumedFlag p) <|
      match t.assumedFlag p, e.assumedFlag p with
      | none, none => none
      | ft, fe => some (.bin .lt (.lit (.int 0)) (.ifThen c (.oneIf ft) (.oneIf fe)))
  | .hof _ l b => orFlag (l.assumedFlag p) ((b.assumedFlag p).map (.hof .anyMatch l ·))

/-- The scale of `m`'s argument (0 for an integer) and its unscaled integer. -/
def Measure.unscaledArg (m : Measure) : Nat × Expr :=
  match m.arg with
  | .un (.decimal _ sc) x => (sc, x)
  | a => (0, a)

/-- Can `m`'s `SUM` be summed in more digits than its own type has: an
integer `SUM` (64 bits), or a decimal one of fewer than 38 digits? A decimal
`SUM` of 38 digits cannot: the engines' widest decimal has 38, and the
engine's own sum of it raises where it leaves them. -/
def Measure.widens (m : Measure) : Bool :=
  match m.sumDigits with
  | some q => q < 38
  | none => true

/-- `m` summed in 38 digits where it widens (`Measure.widens`): its argument
as a `DECIMAL(38, s)` of the same value, at its own scale.

No partial sum of fewer than `2⁶³` 64-bit values leaves 38 digits
(`2⁶³ · 2⁶³ < 10³⁸`, the bound of `Spark.partial_sums_fit`), so for an
integer `SUM` the size hypothesis covers the widened sum (`Rel.Small`). A
`DECIMAL(p, s)` widens only for `p ≤ 27`, and its partial sums stay in 38
digits for fewer than `10^(38 - p)` values, at least `10¹¹`, below `2⁶³`.
Past that count each engine's decimal `SUM` raises past 38 digits
(duckdb-decimal-arith, polars-decimal-arith, and spark-decimal-arith under
ANSI, which Spark's runs require), so the check stops the run instead of
passing it. `Measure.wide_sum` relates the two sums. -/
def Measure.wide (m : Measure) : Measure :=
  if m.widens then
    let (sc, x) := m.unscaledArg
    { m with arg := .un (.decimal 38 sc) x }
  else m

/-- `TRUE` where `s`, `m.wide`'s `SUM`, leaves the type of `m`'s own `SUM`
(`Measure.sumOk`): 64 bits for integers, the result's digits for decimals. -/
def Measure.sumOutE (m : Measure) (s : Expr) : Expr :=
  let sc := m.unscaledArg.1
  .bin .or (.bin .lt s (.lit (.dec sc m.sumMin))) (.bin .lt (.lit (.dec sc m.sumMax)) s)

/-- `1` where none of `m`'s inputs is anything but a finite double (or a pair
of them), `0` where one is; NULL on a row the measure does not read. -/
def Measure.nonFiniteE (m : Measure) : Expr :=
  let fin := match m.fn with
    | .cov _ | .corr => m.arg.finitePairE
    | _ => m.arg.finiteE
  .ifThen m.arg.nullE (.lit .null) (.ifThen fin (.lit (.int 0)) (.lit (.int 1)))

/-- A site: rows, and the condition on each that says the issue occurs. -/
abbrev Site := Rel × Expr

/-- The arguments of the plan's aggregate and window measures: where an
overflow to `±∞` is an issue under every profile (`Request.underReference`),
and where `Rel.HasIssue` has its measure clauses (`Rel.ExprIssue`). -/
def Rel.aggArgs : Rel → List Expr
  | .read _ | .values _ _ => []
  | .fetch r _ _ | .filter r _ | .project r _ | .emit r _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.aggArgs
  | .window r _ _ fns => r.aggArgs ++ (WinFn.aggs fns).map (·.arg)
  | .aggregate r _ ms => r.aggArgs ++ ms.map (·.arg)
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.aggArgs ++ b.aggArgs

/-- Does the order of tied rows leave each frame's rows as they are: the frame is the whole
partition or a `RANGE` one, or the partition and sort columns contain a key of the window's input?
Then the frames of one order, which the check sees, are every frame (ruling 692, R6). -/
def Rel.framesFixedAt (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) (part : List Nat) (sort ms : List SortKey) (fr : Frame) : Bool :=
  ms.all (·.col < r.arity cat) &&
    (fr.range || decide (fr.lo = .unboundedPreceding ∧ fr.hi = .unboundedFollowing) ||
      (r.keys cat A F K).any fun k => k.all (· ∈ part ++ sort.map (·.col)))

/-- Does the check see the sum of `m`, as the plan's own? It sums an integer as a decimal, and
`DISTINCT` might merge values there that the plan's own `SUM` keeps apart. -/
def Measure.sumSeen (m : Measure) : Bool := !m.distinct || m.sumDigits.isSome

/-- Does the check of a `SUM` of `e` that leaves its type see every such `SUM` of the plan
(ruling 512, A1): none is a `SUM(DISTINCT e)` of anything but a decimal (`Measure.sumSeen`), and
`w` holds for each of a window? -/
def Rel.sumCoveredBy (w : Rel → List Nat → List SortKey → Measure → List SortKey → Frame → Bool)
    (e : Expr) : Rel → Bool
  | .read _ | .values _ _ => true
  | .fetch r _ _ | .filter r _ | .project r _ | .emit r _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.sumCoveredBy w e
  | .window r part sort fns => r.sumCoveredBy w e && fns.all fun
      | .agg m ms fr => !decide (m.fn = .sum ∧ m.arg = e) || w r part sort m ms fr
      | _ => true
  | .aggregate r _ ms => r.sumCoveredBy w e && ms.all fun m =>
      !decide (m.fn = .sum ∧ m.arg = e) || m.sumSeen
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
      a.sumCoveredBy w e && b.sumCoveredBy w e

/-- `Rel.sumCoveredBy` where no window sums `e`: it needs nothing of the tables. -/
def Rel.sumCovered (e : Expr) (r : Rel) : Bool := r.sumCoveredBy (fun _ _ _ _ _ _ => false) e

/-- `Rel.sumCoveredBy` with the window sums whose frames are the same under every order of tied
rows (`Rel.framesFixedAt`), on tables with the columns `A`, the facts `F` and the keys `K`. -/
def Rel.sumCoveredIn (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (e : Expr) (r : Rel) : Bool :=
  r.sumCoveredBy (fun r part sort m ms fr => m.sumSeen && r.framesFixedAt cat A F K part sort ms fr) e

/-- **The assumed issues whose check is proved with no condition on the tables**
(`Rel.assumedHold_of_check`, ruling 512, A1): an overflow to `±∞` outside the measures' arguments,
or a `SUM` that leaves its type at an aggregate (`Rel.sumCovered`). -/
def Rel.AssumedCovered (r : Rel) (p : Issue × Expr) : Prop :=
  (p.1 = .infinite ∧ p.2 ∉ r.aggArgs) ∨ (p.1 = .sumWraps ∧ r.sumCovered p.2 = true)

/-- **The assumed issues whose check is proved on the plan's tables**
(`Rel.assumedHold_of_check_in`): as `Rel.AssumedCovered`, and a window's `SUM` too
(`Rel.sumCoveredIn`; ruling 692, R6). -/
def Rel.AssumedCoveredIn (r : Rel) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (K : TableCond) (p : Issue × Expr) : Prop :=
  (p.1 = .infinite ∧ p.2 ∉ r.aggArgs) ∨ (p.1 = .sumWraps ∧ r.sumCoveredIn cat A F K p.2 = true)

instance (r : Rel) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (p : Issue × Expr) : Decidable (r.AssumedCoveredIn cat A F K p) :=
  inferInstanceAs (Decidable (_ ∨ _))

/-- The site of the expressions `es` evaluated on the rows of `r`. -/
def exprSite (p : Issue × Expr) (r : Rel) (es : List Expr) : List Site :=
  match es.foldl (fun acc e => orFlag acc (e.assumedFlag p)) none with
  | some f => [(r, f)]
  | none => []

/-- `|x|` of a double. -/
def Expr.fabsE (x : Expr) : Expr := .ifThen (.bin .lt x (.lit (.float 0))) (.un .fneg x) x

/-- `TRUE` where the double `x` is at least `t`. -/
def Expr.atLeastE (x : Expr) (t : Float) : Expr :=
  .un .not (.bin .lt x (.lit (.float (FloatCode.ofFloat t))))

/-- **Where an aggregate of finite doubles may be `±∞`** (`Measure.makesInf`),
failing closed. The reference's value is the exact aggregate rounded once; an
engine's own value may stay finite where it overflows, near the largest
double, so the check reads bounds that hold whatever order the engine sums in
(ruling 195, G3, review of #2029):

* `SUM` and `AVG`: the exact sum is within `n·u·Σ|x|` of any summation's
  `ŝ` (`u = 2⁻⁵³`, `n` values; `n` and `Σ|x|` taken over every kept row bound
  those of the distinct values). The check flags where `ŝ` is not finite
  (`±∞`, or NaN where partial sums overflow both ways: ruling 200, A4(3)), or
  where `|ŝ|` or `2·n·u·Σ|x|` reaches a quarter of the largest double: below
  both, the
  exact sum is below half of it, so its rounding is finite. An `AVG` lies
  within its values' range; it shares the `SUM`'s check, which refuses more.
* `VARIANCE`, `STDDEV`, `COVAR` and `CORR` are at most `4·M²` for
  `M = max |x|`: the check flags where `M` reaches `2⁵¹⁰`.

An input that is not finite (`Measure.nonFiniteE`) is no overflow. The
result: the columns to project below the aggregate (from column `k`), the
measures over them, and the flag over the measures' columns (from `o`). -/
def Measure.infCheck (m : Measure) (k o : Nat) : List Expr × List Measure × Expr :=
  let finite (c : Nat) := Expr.un .not (.bin .eq (.field c) (.lit (.int 1)))
  let mx (c : Nat) : Measure := { fn := .max, arg := .field c, filter := m.filter }
  match m.fn, m.arg with
  | .fsum, a | .avg, a =>
    ([a.fabsE, m.nonFiniteE],
      [{ m with fn := .fsum }, { fn := .fsum, arg := .field k, filter := m.filter },
        { fn := .count, arg := .field k, filter := m.filter }, mx (k + 1)],
      .bin .and (.bin .or (.bin .or (.un .not (Expr.field o).finiteE)
          ((Expr.field o).fabsE.atLeastE 4.49423283715579e307))
        ((Expr.bin .fmul (.bin .fmul (.lit (.float (FloatCode.ofFloat 2.220446049250313e-16)))
          (.un .itof (.field (o + 2)))) (.field (o + 1))).atLeastE 4.49423283715579e307))
        (finite (o + 3)))
  | .cov _, .bin .pair a b | .corr, .bin .pair a b =>
    ([a.fabsE, b.fabsE, m.nonFiniteE], [mx k, mx (k + 1), mx (k + 2)],
      .bin .and (.bin .or ((Expr.field o).atLeastE 3.3519519824856493e153)
        ((Expr.field (o + 1)).atLeastE 3.3519519824856493e153)) (finite (o + 2)))
  | _, a =>
    ([a.fabsE, m.nonFiniteE], [mx k, mx (k + 1)],
      .bin .and ((Expr.field o).atLeastE 3.3519519824856493e153) (finite (o + 1)))

/-- The sites of the aggregates of `r` (`k` columns) grouped by `gs` (the
aggregate's output after its `gs.length` group columns): a `SUM` that leaves
its type, summed in 38 digits per group, and an aggregate of finite doubles
that may be `±∞` (`Measure.infCheck`). -/
def aggSites (p : Issue × Expr) (r : Rel) (k : Nat) (gs : List Expr) (ms : List Measure) :
    List Site :=
  let n := gs.length
  ms.flatMap fun m =>
    (if m.fn = .sum ∧ p = (.sumWraps, m.arg) then
      [(Rel.aggregate r gs [m.wide], m.sumOutE (.field n))] else []) ++
    (if m.fn.infAgg ∧ p = (.infinite, m.arg) then
      let (cols, aggs, flag) := m.infCheck k n
      [(Rel.aggregate (.project r cols) gs aggs, flag)]
    else [])

/-- The same for a window's aggregates, per frame the plan computes (`k`
columns before the window's). The values a measure checks are projected as
columns below the window first, as the writers take a window's arguments. -/
def winSites (p : Issue × Expr) (r : Rel) (k : Nat) (part : List Nat) (sort : List SortKey) :
    List WinFn → List Site
  | [] => []
  | .agg m s fr :: fns =>
    (if m.fn = .sum ∧ p = (.sumWraps, m.arg) then
      [(Rel.window (.project r [m.wide.arg]) part sort [.agg { m with arg := .field k } s fr],
        m.sumOutE (.field (k + 1)))] else []) ++
    (if m.fn.infAgg ∧ p = (.infinite, m.arg) then
      -- The window's own columns follow the projected ones.
      let (cols, aggs, flag) := m.infCheck k (k + (m.infCheck k 0).1.length)
      [(Rel.window (.project r cols) part sort (aggs.map (.agg · s fr)), flag)]
    else []) ++ winSites p r k part sort fns
  | _ :: fns => winSites p r k part sort fns

/-- **The sites of `p` in `r`**, as `Rel.HasIssue` looks for it: filter and
join conditions on the loose input, projections on their input (its loose
input under a filter or a join, `u`), an aggregate's grouping expressions,
arguments and filters like a projection's, and its `SUM`s and aggregates of
doubles per group; a window's per frame. -/
def Rel.assumedSites (cat : Catalog) (p : Issue × Expr) : Bool → Rel → List Site
  | _, .read _ | _, .values _ _ => []
  | _, .filter r c => r.assumedSites cat p true ++ exprSite p (r.loose cat) [c]
  | u, .project r es =>
    r.assumedSites cat p u ++ exprSite p (if u then r.loose cat else r) es
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r | u, .unnest r _ =>
    r.assumedSites cat p u
  | u, .window r part sort fns =>
    r.assumedSites cat p u ++ winSites p r (r.arity cat) part sort fns
  | u, .cross a b | u, .unionAll a b => a.assumedSites cat p u ++ b.assumedSites cat p u
  | _, .join a b _ on | _, .semi a b _ on =>
    a.assumedSites cat p true ++ b.assumedSites cat p true ++
      exprSite p (.cross (a.loose cat) (b.loose cat)) [on]
  | u, .aggregate r gs ms =>
    r.assumedSites cat p u ++
      exprSite p (if u then r.loose cat else r) (gs ++ ms.flatMap Measure.exprs) ++
      aggSites p r (r.arity cat) gs ms

/-- A site as one row: `1` where its condition holds on some row, else `0`
(`MAX` of nothing is NULL: no row, no issue). -/
def Site.verdict (s : Site) : Rel :=
  .aggregate s.1 [] [{ fn := .max, arg := .ifThen s.2 (.lit (.int 1)) (.lit (.int 0)) }]

/-- The rows of the cross of relations, each row one row of every relation in
order (`crossRows` from the right; the one empty row for none). -/
def crossProd : List Relation → Relation
  | [] => [[]]
  | x :: xs => crossRows x (crossProd xs)

omit [Boxes.Ambient] in
theorem crossRows_assoc (x y z : Relation) :
    crossRows (crossRows x y) z = crossRows x (crossRows y z) := by
  simp [crossRows, List.flatMap_assoc, List.map_flatMap, List.flatMap_map, Function.comp_def,
    List.append_assoc]

omit [Boxes.Ambient] in
theorem crossRows_unit_left (y : Relation) : crossRows [[]] y = y := by
  simp [crossRows]

omit [Boxes.Ambient] in
theorem crossRows_unit_right (x : Relation) : crossRows x [[]] = x := by
  simp [crossRows]

omit [Boxes.Ambient] in
theorem crossProd_append (xs ys : List Relation) :
    crossProd (xs ++ ys) = crossRows (crossProd xs) (crossProd ys) := by
  induction xs with
  | nil => simp [crossProd, crossRows_unit_left]
  | cons x xs ih => simp [crossProd, ih, crossRows_assoc]

/-- **The cross of `rs` as a balanced tree**, in their order: as deep as the
logarithm of their number, where `List.foldl` of `.cross` is as deep as their
number, and an engine's writer or planner recurses per level (#2769). -/
def crossTree : List Rel → Rel
  | [] => .values 0 [[]]
  | [r] => r
  | a :: b :: t =>
    let h := (t.length + 2) / 2
    .cross (crossTree ((a :: b :: t).take h)) (crossTree ((a :: b :: t).drop h))
termination_by rs => rs.length
decreasing_by all_goals simp only [List.length_take, List.length_drop, List.length_cons]; omega

theorem eval_crossTree (cat : Catalog) (I : Impl) :
    ∀ rs : List Rel, (crossTree rs).eval cat I = crossProd (rs.map (·.eval cat I))
  | [] => by simp [crossTree, Rel.eval, crossProd]
  | [r] => by simp [crossTree, crossProd, crossRows_unit_right]
  | a :: b :: t => by
    rw [crossTree]
    simp only [Rel.eval]
    rw [eval_crossTree cat I, eval_crossTree cat I, ← crossProd_append, ← List.map_append,
      List.take_append_drop]
termination_by rs => rs.length
decreasing_by all_goals simp only [List.length_take, List.length_drop, List.length_cons]; omega

/-- The balanced tree gives the rows of the left fold `((s ∪ r₁) ∪ r₂) ...`, in
the same order: the same row, its columns where the fold has them. -/
theorem eval_crossTree_foldl (cat : Catalog) (I : Impl) (s : Rel) (rest : List Rel) :
    (crossTree (s :: rest)).eval cat I = (rest.foldl .cross s).eval cat I := by
  rw [eval_crossTree]
  suffices ∀ (acc : Rel) (l : List Rel),
      (l.foldl .cross acc).eval cat I = crossRows (acc.eval cat I) (crossProd (l.map (·.eval cat I))) by
    rw [this]; simp [crossProd]
  intro acc l
  induction l generalizing acc with
  | nil => simp [crossProd, crossRows_unit_right]
  | cons r l ih => simp [ih, Rel.eval, crossProd, crossRows_assoc]

/-- **The check of the issues `ps`** in the plan `r` as written: one row, one
column per site (`Site.verdict`), and for each column the index in `ps` of
the issue it checks. None where no issue has a site. -/
def assumedCheck (cat : Catalog) (r : Rel) (ps : List (Issue × Expr)) : Option (Rel × List Nat) :=
  match ps.zipIdx.flatMap fun (p, i) => (r.assumedSites cat p false).map (·, i) with
  | [] => none
  | (s, i) :: rest =>
    -- A balanced tree of the one-row verdicts, whose row is the left fold's
    -- (`eval_crossTree_foldl`): the flags in the order of `ps`'s sites.
    some (crossTree ((s, i) :: rest |>.map (·.1.verdict)), i :: rest.map (·.2))

/-! ## The flags are sound (#4020, ruling 444)

Where evaluating `e` runs into an overflow to `±∞`, `Expr.assumedFlag`
names a condition, and the condition is `TRUE` on that row: a check whose
flags are all false rules the issue out. -/

theorem orFlag_left {a b : Option Expr} {f : Expr} {row : Row} (ha : a = some f)
    (hf : (f.eval row).isTrue = true) : ∃ g, orFlag a b = some g ∧ (g.eval row).isTrue = true := by
  subst ha
  cases b with
  | none => exact ⟨f, rfl, hf⟩
  | some q => exact ⟨_, rfl, by simp [Expr.eval, BinFn.apply, isTrue_or3, hf]⟩

theorem orFlag_right {a b : Option Expr} {f : Expr} {row : Row} (hb : b = some f)
    (hf : (f.eval row).isTrue = true) : ∃ g, orFlag a b = some g ∧ (g.eval row).isTrue = true := by
  subst hb
  cases a with
  | none => exact ⟨f, rfl, hf⟩
  | some q => exact ⟨_, rfl, by simp [Expr.eval, BinFn.apply, isTrue_or3, hf]⟩

theorem Expr.finiteE_eval {x : Expr} {row : Row} {c : Int} (hx : x.eval row = .float c)
    (hc : isFiniteCode (FloatCode.canon c) = true) : (x.finiteE.eval row).isTrue = true := by
  simp only [isFiniteCode, Bool.and_eq_true, decide_eq_true_eq] at hc
  simp [Expr.finiteE, Expr.eval, hx, BinFn.apply, and3, Value.isTrue, FloatCode.canon_negInf,
    FloatCode.canon_posInf, hc.1, hc.2]

theorem Expr.infE_eval {x : Expr} {row : Row} {c : Int} (hx : x.eval row = .float c)
    (hc : isInfCode c = true) : (x.infE.eval row).isTrue = true := by
  have hne : FloatCode.negInf ≠ FloatCode.posInf := by
    have := fp64.negInf_lt_zero; have := fp64.zero_lt_posInf
    show fp64.negInf ≠ fp64.posInf; omega
  simp only [isInfCode, Bool.or_eq_true, beq_iff_eq] at hc
  rcases hc with rfl | rfl
  · simp [Expr.infE, Expr.eval, hx, BinFn.apply, or3, Value.isTrue, FloatCode.canon_negInf,
      FloatCode.canon_posInf]
  · simp [Expr.infE, Expr.eval, hx, BinFn.apply, or3, Value.isTrue, FloatCode.canon_negInf,
      FloatCode.canon_posInf, hne]

omit [Boxes.Ambient] in
/-- `ANY_MATCH` is `TRUE` where its lambda is `TRUE` on some element. -/
theorem anyMatch_isTrue {p : Value → Value} :
    ∀ {vs : List Value} {x : Value}, x ∈ vs → (p x).isTrue = true →
      (HoFn.anyMatch.apply (.list vs) p).isTrue = true
  | y :: vs, x, hx, hp => by
    simp only [HoFn.apply, List.foldr_cons, isTrue_or3, Bool.or_eq_true]
    rcases List.mem_cons.mp hx with rfl | hx
    · exact .inl hp
    · exact .inr (by simpa [HoFn.apply] using anyMatch_isTrue (p := p) hx hp)

/-- The call `e` of finite operands whose value is `±∞`, which `infIssue`
reports where the call raises nothing first, satisfies `e.infFlag`. -/
theorem Expr.infFlag_un {f : UnFn} {a : Expr} {row : Row}
    (h : f.infIssue (a.eval row) = some .infinite) :
    ∃ g, (Expr.un f a).infFlag = some g ∧ (g.eval row).isTrue = true := by
  unfold UnFn.infIssue at h
  split at h
  · rename_i x r hv hr
    split at h
    · rename_i hc
      simp only [Bool.and_eq_true] at hc
      refine ⟨_, rfl, ?_⟩
      have he : (Expr.un (.fmath .exp) a).eval row = .float r := by simpa [Expr.eval, hv] using hr
      simp only [Expr.eval, BinFn.apply, isTrue_and3, Bool.and_eq_true]
      exact ⟨Expr.finiteE_eval hv hc.1, Expr.infE_eval he hc.2⟩
    · cases h
  · cases h

theorem Expr.infFlag_bin {f : BinFn} {a b : Expr} {row : Row} (hi : f.issue (a.eval row) (b.eval row) = none)
    (h : f.infIssue (a.eval row) (b.eval row) = some .infinite) :
    ∃ g, (Expr.bin f a b).infFlag = some g ∧ (g.eval row).isTrue = true := by
  unfold BinFn.infIssue at h
  split at h
  · rename_i x y r hx hy hr
    split at h
    · rename_i hc
      simp only [Bool.and_eq_true] at hc
      obtain ⟨⟨⟨hm, hfa⟩, hfb⟩, hinf⟩ := hc
      have he : (Expr.bin f a b).eval row = .float r := by simpa [Expr.eval, hx, hy] using hr
      have base : ((Expr.bin .and (.bin .and a.finiteE b.finiteE) (Expr.bin f a b).infE).eval row).isTrue
          = true := by
        simp only [Expr.eval, BinFn.apply, isTrue_and3, Bool.and_eq_true]
        exact ⟨⟨Expr.finiteE_eval hx hfa, Expr.finiteE_eval hy hfb⟩, Expr.infE_eval he hinf⟩
      simp only [Expr.infFlag, hm, ↓reduceIte]
      split
      · rename_i hdiv
        refine ⟨_, rfl, ?_⟩
        -- A division by a zero raises first (`BinFn.issue`), so `b` is not zero.
        have hb : FloatCode.canon y ≠ 0 := by
          intro h0
          simp only [Bool.or_eq_true, beq_iff_eq] at hdiv
          rcases hdiv with rfl | rfl <;> simp [BinFn.issue, hx, hy, h0] at hi
        have hb' : (FloatCode.canon y == 0) = false := by simpa using hb
        simp only [Expr.eval, BinFn.apply, isTrue_and3, Bool.and_eq_true] at base ⊢
        refine ⟨base, ?_⟩
        simp [UnFn.apply, hy, FloatCode.canon_zero, hb', Value.isTrue]
      · exact ⟨_, rfl, base⟩
    · cases h
  · cases h

/-- A flag that compares its `1` or `0` holds where it is `1`. -/
theorem Expr.isTrue_one {x : Expr} {row : Row} (h : x.eval row = .int 1) :
    ((Expr.bin .lt (.lit (.int 0)) x).eval row).isTrue = true := by
  simp only [Expr.eval, h]
  rfl

/-- **Where evaluating `e` overflows to `±∞`, its flag is `TRUE`.** For an
issue `p` of the kind `.infinite` (the one assumed issue an expression
raises; a `SUM` that leaves its type arises in an aggregate), `p` among the
issues of `e` on `row` gives a flag that holds on `row`. -/
theorem Expr.assumedFlag_of_issue {p : Issue × Expr} (hp : p.1 = .infinite) :
    ∀ (e : Expr) {row : Row}, p ∈ e.issues row →
      ∃ f, e.assumedFlag p = some f ∧ (f.eval row).isTrue = true
  | .lit _, _, h | .field _, _, h => by simp [Expr.issues] at h
  | .un f a, row, h => by
    simp only [Expr.issues, List.mem_append, Option.mem_toList, Option.map_eq_some_iff]
      at h
    rcases h with h | ⟨k, hk, rfl⟩
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp a h
      exact orFlag_left hg hgt
    · simp only at hp; subst hp
      simp only [UnFn.issueAll] at hk
      cases hi : f.issue (a.eval row) with
      | some k => rw [hi] at hk; cases hk; exact absurd hi (f.issue_ne_infinite _)
      | none =>
        rw [hi] at hk
        obtain ⟨g, hg, hgt⟩ := Expr.infFlag_un (a := a) (row := row) (by simpa using hk)
        exact orFlag_right (by simp [hg]) hgt
  | .bin f a b, row, h => by
    simp only [Expr.issues, List.mem_append, Option.mem_toList, Option.map_eq_some_iff]
      at h
    rcases h with (h | h) | ⟨k, hk, rfl⟩
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp a h
      obtain ⟨g', hg', hgt'⟩ := orFlag_left (b := b.assumedFlag p) hg hgt
      exact orFlag_left hg' hgt'
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp b h
      obtain ⟨g', hg', hgt'⟩ := orFlag_right (a := a.assumedFlag p) hg hgt
      exact orFlag_left hg' hgt'
    · simp only at hp; subst hp
      simp only [BinFn.issueAll] at hk
      cases hi : f.issue (a.eval row) (b.eval row) with
      | some k => rw [hi] at hk; cases hk; exact absurd hi (f.issue_ne_infinite _ _)
      | none =>
        rw [hi] at hk
        obtain ⟨g, hg, hgt⟩ := Expr.infFlag_bin hi (by simpa using hk)
        exact orFlag_right (by simp [hg]) hgt
  | .ifThen c t e, row, h => by
    simp only [Expr.issues, List.mem_append] at h
    rcases h with h | h
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp c h
      exact orFlag_left hg hgt
    · simp only [Expr.assumedFlag]
      by_cases hc : (c.eval row).isTrue = true
      · simp only [hc] at h
        obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp t h
        refine orFlag_right (f := .bin .lt (.lit (.int 0))
            (.ifThen c (.oneIf (some g)) (.oneIf (e.assumedFlag p))))
          (by rw [hg]) ?_
        exact Expr.isTrue_one (by simp [Expr.oneIf, Expr.eval, hc, hgt])
      · simp only [hc] at h
        obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp e h
        refine orFlag_right (f := .bin .lt (.lit (.int 0))
            (.ifThen c (.oneIf (t.assumedFlag p)) (.oneIf (some g))))
          (by rw [hg]; cases t.assumedFlag p <;> rfl) ?_
        exact Expr.isTrue_one (by simp [Expr.oneIf, Expr.eval, hc, hgt])
  | .hof _ l b, row, h => by
    simp only [Expr.issues, List.mem_append, List.mem_flatMap] at h
    rcases h with h | ⟨x, hx, h⟩
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp l h
      exact orFlag_left hg hgt
    · obtain ⟨g, hg, hgt⟩ := assumedFlag_of_issue hp b h
      refine orFlag_right (f := .hof .anyMatch l g) (by simp [hg]) ?_
      cases hl : l.eval row with
      | list vs =>
        rw [hl] at hx
        simp only [Value.elems] at hx
        simpa [Expr.eval, hl] using anyMatch_isTrue (p := fun y => g.eval (y :: row)) hx hgt
      | _ => rw [hl] at hx; simp [Value.elems] at hx

/-! ## Checks of the flags

`Expr.finiteE` and `Expr.infE` say what `isFiniteCode` and `Value.isInf` say,
on the reference's comparisons; a product that overflows is flagged, one of
`+∞` is not (no finite operands), nor one of finite doubles that stays
finite; a `CASE` flags the branch a row takes. -/

section

private def big : Value := .float (FloatCode.ofFloat 1e308)
private def ten : Expr := .lit (.float (FloatCode.ofFloat 10.0))
private def prod : Expr := .bin .fmul (.field 0) ten
private def flagOn (e : Expr) (row : Row) : Bool :=
  match e.assumedFlag (.infinite, prod) with
  | some f => (f.eval row).isTrue
  | none => false

#guard letI := Boxes.Ambient.none; [big, .float FloatCode.posInf, .float FloatCode.negInf, .float FloatCode.nan, .null].map
  (fun v => ((Expr.field 0).finiteE.eval [v]).isTrue) == [true, false, false, false, false]
#guard letI := Boxes.Ambient.none; [big, .float FloatCode.posInf, .float FloatCode.negInf, .float FloatCode.nan].map
  (fun v => ((Expr.field 0).infE.eval [v]).isTrue) == [false, true, true, false]
#guard letI := Boxes.Ambient.none; flagOn prod [big] && !flagOn prod [.float FloatCode.posInf] &&
  !flagOn prod [.float (FloatCode.ofFloat 2.0)] && !flagOn prod [.null]
-- `CASE WHEN x < 1 THEN x * 10 ELSE 0`: the product is in the branch not taken.
#guard letI := Boxes.Ambient.none; !flagOn (.ifThen (.bin .lt (.field 0) (.lit (.float (FloatCode.ofFloat 1.0)))) prod
  (.lit (.float 0))) [big]
#guard letI := Boxes.Ambient.none; flagOn (.ifThen (.bin .lt (.lit (.float (FloatCode.ofFloat 1.0))) (.field 0)) prod
  (.lit (.float 0))) [big]
-- No `CASE` of a flag has a boolean value: the parser would evaluate its branches (#6678).
#guard letI := Boxes.Ambient.none;
  (Expr.ifThen (.field 1) prod (.lit (.float 0))).assumedFlag (.infinite, prod) ==
    some (.bin .lt (.lit (.int 0)) (.ifThen (.field 1) (.oneIf prod.infFlag) (.lit (.int 0))))
-- A `SUM` of finite doubles whose total is NaN (partial sums overflowing both
-- ways, ruling 200 A4(3)) is flagged; a small finite total is not, nor a NaN
-- total of a NaN input. The flag reads `[ŝ, Σ|x|, n, an input not finite]`.
#guard letI := Boxes.Ambient.none;
  let flag := (({ fn := .fsum, arg := .field 0 } : Measure).infCheck 0 0).2.2
  let one := Value.float (FloatCode.ofFloat 1.0)
  [[.float FloatCode.nan, one, .int 2, .int 0], [one, one, .int 2, .int 0],
    [.float FloatCode.nan, one, .int 2, .int 1]].map (fun r => (flag.eval r).isTrue) ==
    [true, false, false]

end

end Substrait
