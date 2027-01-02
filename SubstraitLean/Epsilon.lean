import SubstraitLean.ShardCheck
import SubstraitLean.EngineTables
import Sverify.Engines.ProfileReportCases
import Sverify.Polars.Held
import Sverify.Core.MarginCheck
import Sverify.Core.NoDouble
import Sverify.Core.NoList
import Sverify.Analysis.AsofTolerance
import Sverify.Analysis.FixedMembers
import Sverify.Analysis.PickMembers
import Sverify.Core.ExactBound
import Sverify.Analysis.EngineSign

/-!
# The float tolerance of a plan's outputs (#444, #85)

A double `SUM` or `AVG` is, in the reference, the exact sum or mean rounded
once (D25, `floatSumCR`). An engine adds in an order of its own
(`sum_order`, with the observation `{"floats": {"bound": "plan"}}`), so its
result is within a per-plan bound of the reference's. This computes that
bound per output column, from what the contract's preconditions and row caps
give (`Measure.abs`, `floatBound`):

* every order the engine profiles allow (`SEQUENTIAL`, `ANY`, `PAIRWISE`,
  DuckDB's constant run `fl(k · x)` as `SCALED_CONSTANT`, Kahan's
  compensated sum, DuckDB 2.0.0's `kahan_sum`, as `COMPENSATED`) gives a result
  within `sumTolScaled n B` (`avgTolScaled` for an `AVG`) of the exact one, for
  at most `n` values in `[-B, B]`;
* the reference's value is within `u = 2⁻⁵³` of the exact one, relatively
  (`FloatCode.ofExact_rel`), so at most `u · n · B` (`u · B` for a mean);
* so the engine's result is within the sum of the two: `"abs"`, as a
  double, rounded up. `StdModel.epsilon_sum_cr` and `StdModel.epsilon_avg_cr`
  in `float-bounds/FloatBounds/Epsilon.lean` prove it;
* a `SUM` or `AVG` of converted integers (`itof e`) with `N · max M 1 ≤ 2⁵²`
  adds exactly on every engine and in every order, and a mean divides once
  as the reference does: tolerance `0`, proved (`intMeanExact`,
  `SumOrder.int_exact`, `AvgOrder.int_exact`; D35 amended 2026-11-19);
* an integer or decimal `SUM` whose argument's range and proved row cap keep
  it inside its type (`Measure.sumFits`) is outside the `overflow` option's
  scope (D34), so every engine gives the reference's exact value: tolerance
  `0`, proved by `Measure.sumFits_sound` (ruling 197);
* where the argument's values have one sign nothing cancels, and the bound
  is also relative (`relEps`): `"rel"`, `StdModel.epsilon_sum_rel` and, for a
  mean of values at least `2⁻¹⁰²²` in magnitude, `StdModel.epsilon_avg_rel`,
  between two orders, which covers the reference's value too (`u ≤ γ n`).

`"proved"` marks a bound those theorems cover (`provedEps`): the engines'
`sum_order` behaviours are among the proved ones, the plan has no
single-precision column (Polars sums `Float32` in single precision,
polars-sum-float-streaming), and the argument, its rows and its groups are the same on
every engine (`colEps`). That an engine's algorithm is the one its
behaviour names rests on its characterization (duckdb-sum-double,
polars-sum-float, polars-sum-float-streaming).

A column the bound does not carry over to (computed from a double measure
by an expression) has `"abs": null`, as has a measure whose argument or row
count is not bounded. -/

namespace Substrait.Epsilon

open Lean (Json toJson)
open ContractCheck ShardCheck Parse ExactBound

/-- The aggregate under filters, projections, emits and sorts. -/
def findAggregate : Rel → Option (Rel × List Expr × List Measure)
  | .aggregate r gs ms => some (r, gs, ms)
  | .filter r _ | .project r _ | .emit r _ | .orderBy r _ => findAggregate r
  | _ => none

/-- A relative bound where the values cannot cancel (all `≥ 0`, or all `≤ 0`):
each order's result is within `γ = k·u/(1 − k·u)` of the exact one,
relatively, with `u = 2⁻⁵³` and `k` the number of roundings (Higham, §4.2), so
two results are within `2γ/(1 − γ)` of each other relative to either
(`StdModel.epsilon_sum_rel`, `epsilon_avg_rel`). -/
def relEps (k : Nat) : Rat :=
  let ku := (k : Rat) * unitRound
  let γ := ku / (1 - ku)
  2 * γ / (1 - γ)

/-- A relative bound between any two results the engines' orders give, relative to either
(`StdModel.epsilon_sum_rel`, `epsilon_avg_rel`): `relEps`, or `0` where every order adds
exactly (`intMeanExact`). It is the only relative bound `"epsilon"` carries (`boundJson`), and
only this file makes one, so a rerun reads it as its run-to-run bound as it stands
(`Realize.rerunBound`, ruling 281 Z6). A relative bound per run against the reference
(`epsilonByEngine`'s) is not one. -/
structure PairwiseRel where
  private mk ::
  value : Rat

/-- `relEps k`: the bound between two orders' results after `k` roundings. -/
def PairwiseRel.ofRoundings (k : Nat) : PairwiseRel := ⟨relEps k⟩

/-- No difference: every order gives the same result. -/
def PairwiseRel.exact : PairwiseRel := ⟨0⟩

variable [Boxes.Ambient]
/-- A `SUM` or `AVG` of converted integers that every engine computes
exactly (#1608 12b-1): the argument is `itof e`, `e`'s values at most `M`
in magnitude, at most `N` rows, and `N · max M 1 ≤ 2⁵²`. Then the values'
`Σ |xᵢ| ≤ 2⁵³` and every order adds exactly (`SumOrder.int_exact`), and a
mean divides once as the reference does (`AvgOrder.int_exact`), whatever
the engine's `sum_order` behaviour. -/
def intMeanExact (env : List AVal) (m : Measure) (rows : Option Nat) : Bool :=
  match m.arg, rows with
  | .un .itof e, some n => match (e.absD env []).int with
    | some ⟨some lo, some hi⟩ => n * max (max lo.natAbs hi.natAbs) 1 ≤ 2 ^ 52
    | _ => false
  | _, _ => false

/-- The bound for a double measure over rows described by `env`, at most
`rows` of them: absolute, and relative where the values have one sign, with
whether the relative bound is one `epsilon_avg_rel` covers (an `AVG`'s
values at least `2⁻¹⁰²¹` in magnitude, so its decoded doubles and mean at
least `2⁻¹⁰²²`). Outside `intMeanExact`'s case it gives no bound over more than
`2³²` rows: a `SUM` or `AVG` of a double column under a larger row cap is
unbounded (`test_a_double_sum_over_more_than_2_32_rows_has_no_bound`). -/
def measureEps (env : List AVal) (m : Measure) (rows : Option Nat) :
    Option (Rat × Option (PairwiseRel × Bool)) := do
  if intMeanExact env m rows then return (0, some (.exact, true))
  let a := m.arg.absD env []
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  let n ← rows
  let bs := max (FloatCode.scaled lo).natAbs (FloatCode.scaled hi).natAbs
  guard (n ≤ 2 ^ 32 ∧ bs ≤ 2 ^ 1474)
  -- The engine's order from the exact value, then the reference's rounding.
  let t := if m.fn = .avg then FloatCode.avgTolScaled n bs + FloatCode.ceilDiv bs (2 ^ 53)
    else FloatCode.sumTolScaled n bs + FloatCode.ceilDiv (n * bs) (2 ^ 53)
  let oneSign := 0 ≤ FloatCode.scaled lo || FloatCode.scaled hi ≤ 0
  let normal := (2 ^ 53 : Int) ≤ FloatCode.scaled lo || FloatCode.scaled hi ≤ -(2 ^ 53 : Int)
  let rel := if oneSign && n < 2 ^ 40 then
      some (.ofRoundings (if m.fn = .avg then n + 2 else n), m.fn ≠ .avg || normal)
    else none
  return (unscale t, rel)

/-- The largest magnitude `B ≤ 2³⁹⁸` of the doubles `e` gives, from its range. -/
def doubleMag (env : List AVal) (e : Expr) : Option Rat := do
  let a := e.absD env []
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  -- Finite codes only (`FloatCode.IsFin`): an infinite end has no magnitude.
  guard (FloatCode.negInf < lo && lo < FloatCode.posInf && FloatCode.negInf < hi && hi < FloatCode.posInf)
  let x := max (FloatCode.scaled lo).natAbs (FloatCode.scaled hi).natAbs
  guard (x ≤ 2 ^ (398 + 1074))
  return unscale x

/-- The bound of a statistical aggregate over at most `rows` values (D30),
`n` of them, `d` the divisor (`n − 1` of a sample, `n` of a population),
`u = 2⁻⁵³`, `t = 2⁻¹⁰²²`:

* `VAR_*` of doubles in `[-B, B]`: an engine's algorithm is within `varTol`
  of the exact `V = S / d` (`core_var_chan`), the reference's value within
  `u · V` of it (`epsilon_var_cr`). With `Q' ≤ n (B + t)²`,
  `√(Q' S) ≤ n (B + t) B` and `V ≤ n B² / d`.
* `STDDEV_*`: an engine's `fl(√v̂)` within `√τ + u (√V + √τ) + 2u t + u √V`
  of the reference's root rounded once (`epsilon_stddev_cr`), `τ` the
  variance's bound above, since `|√a − √b| ≤ √|a − b|`.
* `COVAR_*` of pairs in `[-Bx, Bx] × [-By, By]` (the pair's two sides): an
  engine is within `covTol` of `C / d` (`core_cov_chan`), the reference
  within `u · |C / d|` (`epsilon_cov_cr`), with `r₁ = n (Bx + t) By`,
  `r₂ = n (By + t) Bx`, `r_s = n Bx By ≥ |C|`, `r_q = n (Bx + t)(By + t)`.
* `CORR`: none, by D30's decision. Its error grows as a side's variance
  shrinks, and the ranges give no lower bound on it; `core_corr_chan` bounds
  it under a stated lower bound `L` on both co-moments, which waits for
  preconditions on aggregates (#918). `[-1, 1]` holds regardless.

`COVAR_*`'s constants are `t` (`Stat.StatTol`, ruling 271), `VAR_*`'s the
same for every algorithm. Evaluated exactly (`ExactBound`), the square roots
rounded up. -/
def statEps (t : Stat.StatTol) (env : List AVal) (m : Measure) (rows : Option Nat) :
    Option Rat := do
  let n ← rows
  guard (n ≤ 2 ^ 32)
  let u := unitRound
  let nf : Rat := n
  let dOf (sample : Bool) : Nat := if sample then max 1 (n - 1) else max 1 n
  match m.fn, m.arg with
  | .var sample sqrt, arg =>
    let x ← doubleMag env arg
    let d := dOf sample
    let q := nf * (x + tiny) * (x + tiny)
    let r := nf * (x + tiny) * x
    let varTol := Stat.varTol n d r q
    let v := nf * x * x / d
    let tv := varTol + u * v
    if sqrt then
      let st := sqrtUp tv
      return st + u * (sqrtUp v + st) + 2 * u * tiny + u * sqrtUp v
    else return tv
  | .cov sample, .bin .pair a b =>
    let bx ← doubleMag env a
    let byy ← doubleMag env b
    let d := dOf sample
    let r1 := nf * (bx + tiny) * byy
    let r2 := nf * (byy + tiny) * bx
    let rs := nf * bx * byy
    let rq := nf * (bx + tiny) * (byy + tiny)
    return Stat.covTol t n d r1 r2 rs rq + u * rs / d
  | _, _ => none

/-- Is `statEps` of `m` a theorem (`epsilon_var_cr`, `epsilon_stddev_cr`,
`epsilon_cov_cr`)? For `VAR_*`, `STDDEV_*` and `COVAR_*`, not for `CORR`. -/
def statProvedFn (m : Measure) : Bool :=
  match m.fn with
  | .var _ _ | .cov _ => true
  | _ => false

/-! ## Per engine: the error carried through arithmetic

`epsilon` below is the summation order's share, the same for every engine.
`epsilonByEngine` carries it, and each engine's own per-operation error,
through the double arithmetic between the aggregates and the output, from
the ranges the preconditions give (#568's propagation, forward mode). With
`|a| ≤ ma`, `|b| ≤ mb`, the inputs' errors `εa`, `εb` and `t = 2⁻¹⁰²²`, the
rules of `float-bounds/FloatBounds/Propagate.lean`:

* `+`, `-`: `(εa + εb)(1 + u) + 2u (ma + mb + t)` (`rule_add`, `rule_sub`);
* `*`: `(ma εb + mb εa + εa εb)(1 + u) + 2u (ma mb + t)` (`rule_mul`);
* `/` by a divisor the same on both sides, `|b| ≥ lb > 0`:
  `(εa / lb)(1 + u) + 2u (ma / lb + t)` (`rule_div`); Polars's `/` by a
  length-1 divisor against a longer dividend multiplies by the
  reciprocal (`fl(x · fl(1/y))`, polars-scalar-divisor): `(εa / lb)(1 + u)² +
  (3u + u²)(ma / lb) + (u (1 + u)(ma + εa) + 2u) t` (`rule_div_recip`), stated only where
  `lb ≥ t`, so `1 / y` is finite. It is at least `rule_div`'s term by term
  (`rule_div_le_recip`). An engine takes it whose table allows `RECIPROCAL` and whose row names no
  shim (`divRecip`), IEEE division too (#3691). sverify writes Polars's divisions to be exact, so it
  takes `rule_div` (ruling 673), except where the request names Polars's own semantics
  (`Parsed.ownDivision`): there only a divisor held at the frame's height is exact
  (`Rel.polarsHeld`, ruling 441);
* `abs`, negation: `εa` (`rule_abs`); `FLOOR`, `CEIL`, `ROUND`: `εa + 1`
  (`rule_floor`, `rule_ceil`, `rule_round`); a cast to an integer: `εa + 2`
  (`rule_trunc`); `sqrt` of `a ≥ εa`: `Δ (1 + u) + 2u (√ha + t)`,
  `Δ = min(√εa, εa / (√(la − εa) + √la))` (`rule_sqrt`);
* a comparison is exact where the ranges, widened by `ε`, do not straddle
  (`rule_threshold`): a filter, `CASE` or key on it keeps the same rows;
* `exp a`, `a ≤ ha`: `εa · exp(ha + εa)(1 + 2u) + 4u (exp ha + t)`
  (`rule_exp`): the platform's `libm` on both sides, trusted to one ulp
  (`NativeLink.exp`), or the engine's own `exp`, which its `elemUlps` states as close;
* `+ - * /` and `sqrt` are correctly rounded on both engines, as are
  integer-to-double conversions (the characterization's round 5), so an
  operation on exact inputs is exact there, Polars's literal division aside;
* each engine's logarithms that differ from the reference's (Polars's
  `log10`, `log2` and `log(b)` are `ln / ln`, 2.1 ulp; DuckDB's `log(b, x)`
  1.4 ulp) are probed, not modelled, and the other elementary functions but `exp` are
  the platform's `libm` (macOS `tan` up to 2.4 ulp, glibc `cos` and `tan` far
  more near zeros of `cos`): unbounded here where an input is off. The recorded
  accuracy (`EngineProfile.elemUlps`) is the engine's profile, so a bound by it
  (`rule_elem`) is as proved as its inputs are.

Each rule holds where the exact results do not overflow, which `fits`
checks. A column's bound is proved (its flag) where every step is one of
these rules, the `SUM`s and `AVG`s it reads are proved (`provedOrders`), and
no filter, sort key, `DISTINCT` or group key reads a value that may differ
between engines. The formulas are evaluated exactly (`ExactBound`, #660),
square roots rounded outward and `exp` bounded above. -/

/-- Below the largest finite double, with room: an exact result this large
does not overflow. -/
def fits (x : Rat) : Bool := x ≤ 1.0e308

/-- The `sum_order` behaviours `float-bounds` proves the bound for:
`TreeSum` and Kahan's sum (`StdModel.Summed`). -/
def provedOrders : List String := ["SEQUENTIAL", "ANY", "PAIRWISE", "SCALED_CONSTANT", "COMPENSATED"]

/-- Is every behaviour `e` allows at `option` one of `known`, those a theorem covers? Not where its
table states none: a missing fact gives no bound (ruling 409, #6327). -/
def _root_.Substrait.EngineProfile.allowsOnly (e : EngineProfile) (group option : String)
    (known : List String) : Bool :=
  let stated := e.table.allows group option []
  !stated.isEmpty && stated.all known.contains

/-- Does every engine of `es` sum doubles in one of the proved orders? -/
def ordersProved (es : List EngineProfile) : Bool :=
  es.all (·.allowsOnly "agg.fsum" "sum_order" provedOrders)

/-- The `stat_algo` behaviours `core_var_chan`, `core_cov_chan`, `core_var_spark`,
`core_cov_spark`, `core_corr_spark`, `core_var_polars`, `core_cov_polars` and `core_corr_polars` cover: the reference's own, Welford's
update with Chan's merge (Spark's in its own order of operations), and two-pass blocks with Schubert and Gertz's merge. -/
def provedStatAlgos : List String := ["EXACT", "WELFORD_CHAN", "SCHUBERT_GERTZ"]

/-- The group whose `stat_algo` row a statistic reads, as the plan does
(`AggFn.reads`): `agg.var` for `VAR_*` and `STDDEV_*`, `agg.stat` for
`COVAR_*` and `CORR`. -/
def statGroup (m : Measure) : String :=
  match (AggFn.reads m.fn).find? (·.2.1 == "stat_algo") with
  | some (g, _, _) => g
  | none => "agg.stat"

/-- The engines whose statistics of `group` a theorem bounds: the group's
`stat_algo` choices are ones the theorems cover (`core_var_chan`,
`core_var_polars`), and the `stat_algo` row the plan reads for the group
(`ObsTable.row?`: the group's own, else the option's) rests on facts about the
engine's algorithm (`Evidence.given`). An engine whose algorithm no fact settles
is not among them: its statistics' columns are tested
(`Report.epsilon[col].proved_on`). -/
def statsProvedOn (group : String) (es : List EngineProfile) : List String :=
  es.filterMap fun e =>
    let given := (e.obs.row? group "stat_algo").any (·.evidence.given)
    if e.allowsOnly group "stat_algo" provedStatAlgos && given then some e.name else none

/-- The constants of the loosest `stat_algo` the engines `es` allow for
`group`: Schubert and Gertz's where one allows `SCHUBERT_GERTZ`, else Chan's. -/
def statTolOn (group : String) (es : List EngineProfile) : Stat.StatTol :=
  if es.any fun e => (e.table.allows group "stat_algo" []).contains "SCHUBERT_GERTZ" then .sg
  else .chan

-- Polars's `COVAR_*` and `CORR` are proved at `StatTol.sg` (`core_cov_polars`,
-- `core_corr_polars`, ruling 271, #1808), Spark's statistics for its own update and merge
-- (`core_var_spark`, `core_cov_spark`, `core_corr_spark`, ruling 523, #5240).
#guard statsProvedOn "agg.var" builtinEngines == ["duckdb", "polars", "spark"]
#guard statsProvedOn "agg.stat" builtinEngines == ["duckdb", "polars", "spark"]
#guard (statTolOn "agg.stat" builtinEngines).cov == 107
#guard (statTolOn "agg.stat" (builtinEngines.filter (·.name != "polars"))).cov == 71

/-- Why a `CORR` column has no bound, and what lifts it (D30). -/
def corrWhy : String :=
  "CORR has no data-free bound: its distance to the portable profile's value is bounded only under a lower bound on both sides' variances, which no precondition can state yet (#918, after 1.0); without one only [-1, 1] holds, and a tolerance on it is tested (D30)"

/-- A bound on `|e|` from the preconditions, for a double expression. -/
def magOf (env : List AVal) (e : Expr) : Option Rat := do
  let a := e.absD env []
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  return unscale (max (FloatCode.scaled lo).natAbs (FloatCode.scaled hi).natAbs)

/-- An upper bound on `e` from the preconditions (`0` where it is negative). -/
def hiOf (env : List AVal) (e : Expr) : Option Rat := do
  let a := e.absD env []
  guard a.intsOnly
  let b ← a.int
  let hi ← b.hi
  let s := FloatCode.scaled hi
  return if s ≤ 0 then 0 else unscale s.natAbs

/-- The range of `e` from the preconditions, exactly. -/
def rangeOf (env : List AVal) (e : Expr) : Option (Rat × Rat) := do
  let a := e.absD env []
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  let (l, h) := (FloatCode.scaled lo, FloatCode.scaled hi)
  return ((l : Rat) / ((2 ^ 1074 : Nat) : Rat), (h : Rat) / ((2 ^ 1074 : Nat) : Rat))

/-- The least `|e|` from the preconditions, where `0` is outside its range. -/
def minAbsOf (env : List AVal) (e : Expr) : Option Rat := do
  let a := e.absD env []
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  let (l, h) := (FloatCode.scaled lo, FloatCode.scaled hi)
  if 0 < l then return unscale l.natAbs
  else if h < 0 then return unscale h.natAbs
  else none

/-- A bound on `|e|`: from the preconditions, else from its operation (a
quotient by a divisor bounded away from 0, a logarithm of a finite double). -/
def resultMag (env : List AVal) (e : Expr) : Option Rat :=
  (magOf env e).orElse fun _ => match e with
    | .bin .fdiv a b => do return (← magOf env a) / (← minAbsOf env b)
    | .un (.fmath .log10) _ => some 324
    | .un (.fmath .log2) _ => some 1075
    | .un (.fmath .ln) _ => some 745
    | .un (.fmath .sin) _ | .un (.fmath .cos) _ => some 1
    | .un (.fmath .asin) _ | .un (.fmath .atan) _ => some 1.5707963267948968
    | .un (.fmath .acos) _ => some 3.1415926535897936
    | _ => none

/-- The key of an elementary function in `EngineProfile.elemUlps`. `sqrt` has none: it is
correctly rounded everywhere. -/
def elemKey : Expr → Option String
  | .un (.fmath .sqrt) _ => none
  | .un (.fmath f) _ => some f.name
  | .bin .flogb _ _ => some "logb"
  | .bin .fpow _ _ => some "pow"
  | .bin .fatan2 _ _ => some "atan2"
  | _ => none

-- `elemNames`, which a manifest's bounds are held to, are the keys.
#guard ((FMath.all.map fun f => Expr.un (.fmath f) (.field 0)) ++
    [BinFn.flogb, .fpow, .fatan2].map fun f => Expr.bin f (.field 0) (.field 1)).filterMap elemKey == elemNames

/-- An engine's own error at one call, beyond the reference's, relative to `u`
and the result's bound: twice its `elemUlps` entry. An elementary function
without an entry is the reference's on an engine that calls its `libm`
(`sameLibm`), and has no bound on one that does not, nor on an engine with no
profile in `es`: a missing fact gives no bound (ruling 409). -/
def opExtra (es : List EngineProfile) (engine : String) (e : Expr) : Option Rat :=
  match elemKey e with
  | none => some 0
  | some k => do
    let ep ← engineNamed? es engine
    match ep.elemUlps.lookup k with
    | some v => some (2 * v)
    | none => if ep.sameLibm.isEmpty then none else some 0

/-- What `engine`'s table says of how it rounds a division of doubles; empty where it says nothing. -/
def divRounding (es : List EngineProfile) (engine : String) : List Behaviour :=
  ((engineNamed? es engine).map (·.table.allows "fp.div" "rounding" [])).getD []

/-- May `engine` divide a plan's doubles by multiplying with the divisor's reciprocal? Where its
table allows `RECIPROCAL` at `fp.div` `rounding` or states nothing there (#6888), and its row there
names no shim: Polars's `/` does
so by one value (polars-scalar-divisor), and sverify writes each division with a divisor of the
dividend's length, which Polars divides as IEEE does (polars-exact-division). -/
def divRecip (es : List EngineProfile) (engine : String) : Bool :=
  let stated := divRounding es engine
  (stated.isEmpty || stated.contains "RECIPROCAL") &&
    !(engineNamed? es engine).any fun ep => (ep.obs.row? "fp.div" "rounding").any (·.shim.isSome)

/-- Sverify's engines, and one whose `/` is Polars's and which no shim writes otherwise. -/
private def withOutside : List EngineProfile :=
  builtinEngines ++ (builtinEngines.filter (·.name == "polars")).map fun ep =>
    { ep with table := { ep.table with name := "outside" }, obs := [] }

#guard (withOutside.filter fun ep => divRecip withOutside ep.name).map (·.name) == ["outside"]
-- An engine whose table leaves the rounding out, and one without an entry, may divide so (#6888).
#guard
  let silent := builtinEngines.map fun ep =>
    { ep with table := { ep.table with choices := [] }, obs := [] }
  silent.all (fun ep => divRecip silent ep.name) && divRecip builtinEngines "nowhere"

/-- `rule_elem`: the bound on an engine's own error at one call: `extra` times `u` per unit of the
result's magnitude `m`, and the same multiple of `u · 2⁻¹⁰²²` absolute, since a rounding
below the smallest normal loses up to half an ulp there whatever `m` is, `2⁻¹⁰⁷⁵`, as the
sum and product rules charge it (#3958). -/
def elemErr (extra m : Rat) : Rat := extra * unitRound * (m + tiny)

/-- The largest `|x|` for which an engine's `sin`, `cos` and `tan` are bounded:
Java gives them one ulp for every argument, where glibc's large-argument
reduction, the reference's side, errs by more (ruling 132). -/
def trigArgMax : Rat := 1048576

/-- `sin`, `cos` and `tan`, which carry the guard `trigArgMax` on an engine
whose own values they are. -/
def trigArg? : Expr → Option Expr
  | .un (.fmath .sin) a | .un (.fmath .cos) a | .un (.fmath .tan) a => some a
  | _ => none

/-- An operation the engines may compute otherwise than the reference, on
the same inputs, with no rule here: the platform's `libm` (`pow`, `atan2`,
`log(b, x)`, every elementary function but `sqrt` and `exp`), rounding to
decimals, decimal conversions and black boxes. A zero bound of one is no theorem: the `libm`
is the reference's only where the plan runs on the host that checked it, which no engine's
profile states (`sameLibm`, #3654, ruling 646). Ulps that a profile states are given, and
`rule_elem` proves their bound. -/
def inexact : Expr → Bool
  | .bin .fpow _ _ | .bin .fatan2 _ _ | .bin .flogb _ _ | .bin (.bbox2 _) _ _ => true
  | .un (.fmath f) _ => f != .sqrt && f != .exp
  | .un (.froundTo _) _ | .un (.ftod _ _) _ | .un (.dtof _) _ | .un (.bbox _) _ => true
  | _ => false

/-- Exact on this engine, with a proof: the same value as the reference's. -/
def exactP : Option (Rat × Bool) → Bool
  | some (e, p) => e == 0 && p
  | none => false

/-- The columns' values where a `CASE` takes its `THEN` branch: refined by the
condition where it has the same outcome on every engine (`ec` exact), so
that, say, a mean guarded by `0 < count` reads a count of at least one. -/
def thenEnv (env : List AVal) (ec : Option (Rat × Bool)) (c : Expr) : List AVal :=
  if exactP ec then c.refine env else env

/-- Does `engine` divide by `b` through its reciprocal, `fl(x · fl(1/b))`? An engine whose
table allows `RECIPROCAL` at `fp.div` `rounding` (Polars, for a length-1 divisor against a
longer dividend, polars-scalar-divisor) may, and the plan shows which divisors it holds at
the frame's height only through the flags `held`, which are Polars's: its pass
`Rel.polarsHeld` (ruling 441) computes them. Every
other such division, IEEE division included (#3691), takes the reciprocal's bound, which
`rule_div_le_recip` says also covers the exact kernel. Where the table says nothing, the flags
don't count either. The table decides, not the engine's name (#3572). -/
def reciprocal (es : List EngineProfile) (engine : String) (held : List Bool) (b : Expr) : Bool :=
  divRecip es engine && ((divRounding es engine).isEmpty || !Polars.Expr.held held b)

/-- Does the lambda's body decide the result element by element, so that a body and a list that are
exact give an exact result (ruling 673, R5)? A new kind has to say so. -/
def _root_.Substrait.HoFn.byElement : HoFn → Bool
  | .anyMatch | .allMatch | .transform | .filter => true

/-- How far an engine's value of `e` may be from the reference's, from the
columns' errors `cols` (`none`: not bounded), and whether a rule of
`Propagate.lean` proves it. `held` flags the columns an engine holds at the frame's
height (`reciprocal`); without it no column is, which errs to the reciprocal's bound. -/
def exprEps (es : List EngineProfile) (engine : String) (env : List AVal) (cols : List (Option (Rat × Bool))) :
    Expr → (held : List Bool := []) → Option (Rat × Bool)
  | .lit _, _ => some (0, true)
  | .field i, _ => cols.getD i none
  | .un .fneg a, held => exprEps es engine env cols a held
  | .un .itof a, held => (exprEps es engine env cols a held).bind fun (x, p) =>
    if x == 0 then some (0, p) else none
  -- D52: a source mark. The source's construct is within `k · 2⁻⁵³` of the
  -- plan's value, relatively (`DuckAgg.avgBigint_nearRel` for `avg(BIGINT)`):
  -- that band over the argument's range, and `2⁻¹⁰⁷⁴` beside it. It does not test
  -- `engine`: one bound, whoever runs the SQL (ruling 82). An engine that computes the
  -- argument within `x` of the reference's (Polars's reciprocal, #3690) adds `x`, and the
  -- band widens to the range plus `x` (`rule_mark`, ruling 432); with `x = 0` it is the
  -- band alone. Proved by the theorem that states the band (ruling 85) and `rule_mark`,
  -- where the argument's bound is proved.
  | .un (.approx k) a, held => (exprEps es engine env cols a held).bind fun (x, p) => do
    let m ← doubleMag env a
    return (x + (k : Rat) * unitRound * (m + x) + pow2 (-1074), p)
  | .bin .lt a b, held | .bin .eq a b, held => do
    -- `rule_threshold`: where the ranges, widened by `ε`, do not straddle, the
    -- comparison has one outcome on both sides.
    let (ea, pa) ← exprEps es engine env cols a held
    let (eb, pb) ← exprEps es engine env cols b held
    if ea == 0 && eb == 0 then return (0, pa && pb)
    let (la, ha) ← rangeOf env a
    let (lb, hb) ← rangeOf env b
    guard (ha + ea < lb - eb || hb + eb < la - ea)
    return (0, pa && pb)
  | e@(.bin f a b), held => do
    let (ea, pa) ← exprEps es engine env cols a held
    let (eb, pb) ← exprEps es engine env cols b held
    let u := unitRound
    let recip := (f == .fdiv || f == .fdivIeee) && reciprocal es engine held b
    match f with
    | .fadd | .fsub =>
      if ea == 0 && eb == 0 then return (0, pa && pb)
      let ma ← magOf env a
      let mb ← magOf env b
      guard (fits (ma + mb + ea + eb))
      return ((ea + eb) * (1 + u) + 2 * u * (ma + mb + tiny), pa && pb)
    | .fmul =>
      if ea == 0 && eb == 0 then return (0, pa && pb)
      let ma ← magOf env a
      let mb ← magOf env b
      let d := ma * eb + mb * ea + ea * eb
      guard (fits (ma * mb + d))
      return (d * (1 + u) + 2 * u * (ma * mb + tiny), pa && pb)
    | .fdiv | .fdivIeee =>
      guard (eb == 0)
      -- IEEE division (D39) keeps a bound only where its dividend is exact, as before;
      -- on Polars that bound is the reciprocal's (#3691).
      guard (f == .fdiv || ea == 0)
      if ea == 0 && !recip then return (0, pa && pb)
      let lb ← minAbsOf env b
      -- Below the smallest normal `1 / y` overflows and Polars gives inf or NaN where the
      -- rule would state a finite bound: no bound there (the row's precondition, ruling 157).
      guard (!recip || tiny ≤ lb)
      match magOf env a with
      | some ma =>
        guard (fits (ma / lb + ea / lb))
        if recip then
          return (ea / lb * (1 + u) * (1 + u) + (3 * u + u * u) * (ma / lb)
            + (u * (1 + u) * (ma + ea) + 2 * u) * tiny, pa && pb)
        return (ea / lb * (1 + u) + 2 * u * (ma / lb + tiny), pa && pb)
      | none =>
        -- From the quotient's own bound: not a proved rule.
        let mq ← resultMag env e
        return (ea / lb + 2 * u * mq + (if recip then 3 * u * mq else 0), false)
    | _ =>
      let extra ← opExtra es engine e
      if ea == 0 && eb == 0 && extra == 0 then return (0, pa && pb && !inexact e)
      guard (ea == 0 && eb == 0)
      return (elemErr extra (← resultMag env e), pa && pb)
  | .un (.fmath .sqrt) a, held => do
    -- `rule_sqrt`: correctly rounded on both sides.
    let (ea, pa) ← exprEps es engine env cols a held
    if ea == 0 then return (0, pa)
    let (la, ha) ← rangeOf env a
    guard (la - ea ≥ 0)
    -- The roots rounded outward: `s` divides, `d1` and `√ha` add.
    let s := sqrtDown (la - ea) + sqrtDown la
    let d1 := sqrtUp ea
    let d := if s > 0 then min d1 (ea / s) else d1
    let u := unitRound
    return (d * (1 + u) + 2 * u * (sqrtUp ha + tiny), pa)
  | .un .ffloor a, held | .un .fceil a, held | .un .fround a, held | .un .froundEven a, held => do
    -- `rule_floor`, `rule_ceil`, `rule_round`: a step of one.
    let (ea, pa) ← exprEps es engine env cols a held
    if ea == 0 then return (0, pa)
    return (ea + 1, pa)
  | .un .ftoi a, held => do
    -- `rule_trunc`: each side within one of its input.
    let (ea, pa) ← exprEps es engine env cols a held
    if ea == 0 then return (0, pa)
    return (ea + 2, pa)
  | e@(.un (.fmath .exp) a), held => do
    -- `rule_exp`: one ulp on each side, which the engine must state: the reference's `libm`, or a
    -- bound S + R of at most 2 ulps (`opExtra` gives twice it).
    guard ((← opExtra es engine e) ≤ 4)
    let (ea, pa) ← exprEps es engine env cols a held
    let ha ← hiOf env a
    let u := unitRound
    guard (ha + ea ≤ 709)
    return (ea * expUp (ha + ea) * (1 + 2 * u) + 4 * u * (expUp ha + tiny), pa)
  | e@(.un _ a), held => do
    let (ea, pa) ← exprEps es engine env cols a held
    let extra ← opExtra es engine e
    -- Spark's `sin`, `cos` and `tan` are bounded for arguments up to `trigArgMax`.
    if extra != 0 then
      match trigArg? e with
      | some a' => guard ((magOf env a').any (· ≤ trigArgMax))
      | none => pure ()
    if ea == 0 && extra == 0 then return (0, pa && !inexact e)
    if ea == 0 then return (elemErr extra (← resultMag env e), pa)
    none
  | .ifThen c@(.bin .lt a (.lit (.float 0))) t@(.un .fneg a₁) f, held => do
    -- `abs` as the parser writes it (`Expr.absOf`), or a bound's `|x|`:
    -- `rule_abs`, whatever the sign of `a`.
    if a₁ == a && (f == a || f == .ifThen (.bin .eq a (.lit (.float 0))) (.lit (.float 0)) a) then
      let (ea, pa) ← exprEps es engine env cols a held
      return (ea, pa)
    let ec := exprEps es engine env cols c held
    let et ← exprEps es engine (thenEnv env ec c) cols t held
    let ef ← exprEps es engine env cols f held
    return (max et.1 ef.1, et.2 && ef.2 && exactP ec)
  | .ifThen c t f, held => do
    let ec := exprEps es engine env cols c held
    let et ← exprEps es engine (thenEnv env ec c) cols t held
    let ef ← exprEps es engine env cols f held
    -- A condition that may differ between engines may pick the other branch.
    return (max et.1 ef.1, et.2 && ef.2 && exactP ec)
  | .hof f l b, held => do
    -- The body decides each of these element by element, so an exact body over the elements of an
    -- exact list gives the reference's value, by no rule of `Propagate.lean` (ruling 673, R5). A
    -- body that rounds has no bound: a list has no distance here.
    guard f.byElement
    let (el, _) ← exprEps es engine env cols l held
    let (eb, _) ← exprEps es engine (AVal.top :: env) (some (0, false) :: cols) b (false :: held)
    guard (el == 0 && eb == 0)
    return (0, false)

/-- `x / 49` and `x` IEEE-divided by `49`, for `x = 98`, as `engine` divides them. -/
private def divBy49 (engine : String) (f : BinFn) (env : List AVal) (divisor : Expr) : Option Rat :=
  letI := Boxes.Ambient.none
  (exprEps withOutside engine env [some (0, true)]
    (.bin f (.lit (.float (FloatCode.ofInt 98))) divisor)).map (·.1)

-- Sverify's engines divide once (#6687). An engine from outside whose table allows `RECIPROCAL`
-- takes the reciprocal's bound (#3572), by IEEE division too (#3691) and by a projected constant,
-- which reaches the division as a column (#3690), `0.1` included, whose range the analysis does not
-- know.
#guard letI := Boxes.Ambient.none
  [BinFn.fdiv, .fdivIeee].all fun f =>
  let lit : Expr := .lit (.float (FloatCode.ofInt 49))
  let tenth : Expr := .lit (.float (FloatCode.ofFloat 0.1))
  let env := [lit.absD [] []]
  (builtinEngines.all fun ep =>
    divBy49 ep.name f [] lit == some 0 && divBy49 ep.name f env (.field 0) == some 0) &&
    (divBy49 "outside" f [] lit).any (0 < ·) &&
    divBy49 "outside" f env (.field 0) == divBy49 "outside" f [] lit &&
    divBy49 "outside" f [tenth.absD [] []] (.field 0) != some 0

-- Each kind of lambda over an exact list: a body that divides is exact where the division is, and one
-- that rounds has no bound (ruling 673, R5).
#guard letI := Boxes.Ambient.none
  [HoFn.anyMatch, .allMatch, .transform, .filter].all fun f =>
  let quotient : Expr := .bin .fdiv (.field 0) (.lit (.float (FloatCode.ofInt 49)))
  let eps (engine : String) (body : Expr) :=
    exprEps withOutside engine [AVal.top] [some (0, true)] (.hof f (.field 0) body)
  eps "polars" quotient == some (0, false) && eps "outside" quotient == none &&
    eps "polars" (.un (.fmath .log10) (.field 0)) == none

-- An engine's extra error keeps its absolute term where the result's bound is 0 (#3958):
-- `elemErr` at magnitude 0 is the entry's ulps at subnormal spacing, not 0. No call reaches
-- it yet: the analysis bounds no elementary result (`Bound.top`), so `resultMag` is one of
-- its constants, all at least 1, or none, and `x ** 3` at `x = 0` has no bound on Polars
-- rather than a zero one. The term keeps `opExtra` sound once a smaller magnitude reaches it;
-- #4110 pins it on a plan then.
#guard elemErr 18 0 == 18 * unitRound * tiny && 0 < elemErr 18 0
#guard letI := Boxes.Ambient.none
  let env := [(Expr.lit (.float (FloatCode.ofInt 0))).absD [] []]
  let e : Expr := .bin .fpow (.field 0) (.lit (.float (FloatCode.ofInt 3)))
  resultMag env e == none &&
    exprEps builtinEngines "polars" env [some (0, true)] e == none &&
    (exprEps builtinEngines "duckdb" env [some (0, true)] e).map (·.1) == some 0

/-- A source mark over `x / y`, for `x = 98` and `y = 49` projected, as each engine computes it. -/
private def markedQuotient (engine : String) : Option (Rat × Bool) :=
  letI := Boxes.Ambient.none
  let env := [(Expr.lit (.float (FloatCode.ofInt 98))).absD [] [],
    (Expr.lit (.float (FloatCode.ofInt 49))).absD [] []]
  exprEps withOutside engine env [some (0, true), some (0, true)]
    (.un (.approx 17) (.bin .fdiv (.field 0) (.field 1)))

-- `rule_mark` (ruling 432): sverify's engines divide exactly, so their bound is the band alone,
-- `k u m + 2⁻¹⁰⁷⁴`; a reciprocal adds its own, and both stay proved.
#guard letI := Boxes.Ambient.none
  let env := [(Expr.lit (.float (FloatCode.ofInt 98))).absD [] [],
    (Expr.lit (.float (FloatCode.ofInt 49))).absD [] []]
  let band := (doubleMag env (.bin .fdiv (.field 0) (.field 1))).map fun m =>
    17 * unitRound * m + pow2 (-1074)
  (builtinEngines.all fun ep => markedQuotient ep.name == band.map (·, true)) &&
    match markedQuotient "outside", band with
    | some (e, true), some b => b < e
    | _, _ => false

/-- `cs` with every flag cleared where `ok` fails: rows or groups that may
differ between engines. -/
def keepIf (ok : Bool) (cs : List (Option (Rat × Bool))) : List (Option (Rat × Bool)) :=
  if ok then cs else cs.map (·.map fun (e, _) => (e, false))

/-- The window algorithms that sum the frame's own values, so that the
aggregate's bound holds of the frame (`window_sum_algo`, #1032). -/
def windowSumAlgos : List String := ["RECOMPUTE", "TREE", "RUNNING_ADD"]

/-- Does every engine sum a window's frame by one of `windowSumAlgos`? -/
def windowSumsBounded (es : List EngineProfile) : Bool :=
  es.all (·.allowsOnly "win.agg" "window_sum_algo" windowSumAlgos)

/-- A threshold filter the margin check decides on `engine` (#929): one the
check covers (`Rel.marginCheck`), on an engine whose sums are in the orders
`StdModel.margin_check` covers. That it sums the reference's values is `summedExact`'s, and
`filterKept` asks both. The check runs on the data before the plan. An engine without a profile
has no check (`marginChecksJson`), so it is never covered (ruling 456). -/
def marginCovered (es : List EngineProfile) (engine : String) (cat : Catalog) (env : List AVal)
    (cs : List (Option (Rat × Bool))) (r : Rel) (c : Expr) : Bool :=
  match es.find? (·.name == engine), (Rel.filter r c).marginSite cat with
  | some e, some s =>
    ordersProved [e] && (!s.win || windowSumsBounded [e]) && exactP (exprEps es engine env cs s.thr)
  | _, _ => false

/-! ### What a measure and a window function decide by (ruling 521, amendment A)

A measure decides which rows it reads, which of them count as one and in what order; a window
function, in what order it sees its partition. `rowSites`, `computed`, `Rel.markDeps` and
`colEps` read these two definitions. Both match every field or constructor, so a new one does
not compile until it is placed here. -/

/-- Does the function decide by its argument's values, beyond computing from them? `MODE` counts
the values that are equal, and nothing is known of a black box. The others give a value near
the reference's for arguments near its own: a sum, a statistic, an extreme or a value at a
position in the order. -/
def AggFn.decidesByArg : AggFn → Bool
  | .mode | .bbox _ => true
  | .count | .sum | .fsum | .avg | .min | .max | .collect | .iavg | .bit _ | .var _ _ | .pick _
  | .cov _ | .corr | .concat _ | .quantile _ _ _ => false

/-- The expressions a measure decides by: its filter, its sort keys and, under `DISTINCT` or
where its function counts equal values, its argument. -/
def Measure.decides : Measure → List Expr
  | ⟨fn, arg, distinct, filter, sort⟩ =>
    filter.toList ++ sort.map (fun k => .field k.col) ++
      if distinct || AggFn.decidesByArg fn then [arg] else []

/-- The expressions a window function decides by: the window's sort keys, and what its
aggregate's measure decides by. A frame bounds the rows by those keys. The filter
`IGNORE NULLS` stands for (`parseWindow`) tests its argument for NULL only, which has one
outcome on every double near the reference's, as in `jumps`. -/
def WinFn.decides : WinFn → List Expr
  | .rowNumber | .lag _ _ _ | .lead _ _ _ | .ntile _ => []
  | .rank sort | .denseRank sort | .percentRank sort | .cumeDist sort
  | .firstValue _ sort _ | .lastValue _ sort _ | .nthValue _ _ sort _ => sort.map fun k => .field k.col
  | .agg m sort _ =>
    let skipsNulls := m.filter == some (.un .not (.un .isNull m.arg))
    Measure.decides (if skipsNulls then { m with filter := none } else m) ++
      sort.map fun k => .field k.col

-- `IGNORE NULLS`' filter on the function's own argument is left out, and no other filter is; a
-- `MODE` and a `DISTINCT` decide by their argument, an ordered pick by its sort key.
#guard
  let m : Measure := { fn := .fsum, arg := .field 1 }
  let notNull (e : Expr) : Option Expr := some (.un .not (.un .isNull e))
  let win (m : Measure) := WinFn.decides (.agg m [] Frame.all)
  win { m with filter := notNull (.field 1) } == [] &&
    (win { m with filter := notNull (.field 2) }).length == 1 &&
    win { m with filter := some (.bin .lt (.field 1) (.field 2)) } ==
      [.bin .lt (.field 1) (.field 2)] &&
    Measure.decides { m with filter := notNull (.field 1) } == (notNull (.field 1)).toList &&
    Measure.decides { m with fn := .mode } == [.field 1] &&
    Measure.decides { m with distinct := true } == [.field 1] && Measure.decides m == []

/-- The expressions a window decides by: its partition and sort keys, and its functions'. -/
def windowDecides (part : List Nat) (sort : List SortKey) (fns : List WinFn) : List Expr :=
  part.map (fun i => .field i) ++ sort.map (fun k => .field k.col) ++ fns.flatMap WinFn.decides

/-- Are the values of `xs` the reference's, over an input whose columns have the errors `cs?`
(`colEps`; `none` bounds nothing)? -/
def exactOver (es : List EngineProfile) (engine : String) (env : List AVal) (held : List Bool)
    (cs? : Option (List (Option (Rat × Bool)))) (xs : List Expr) : Bool :=
  cs?.any fun cs => xs.all fun x => exactP (exprEps es engine env cs x held)

/-- Does the filter `c` over `r` keep the reference's rows on `engine`, where `cs` are the errors
of `r`'s columns? Its condition is exact, or the margin check decides it on the data
(`marginCovered`) and each column it reads is exact or adds the reference's values (`summed`,
which is `summedExact` of `r`). `colEps` and `rowSites` both ask here (#5219). -/
def filterKept (es : List EngineProfile) (engine : String) (cat : Catalog) (env : List AVal)
    (cs : List (Option (Rat × Bool))) (summed : Nat → Bool) (r : Rel) (c : Expr) : Bool :=
  exactP (exprEps es engine env cs c (r.polarsHeldOver cat)) ||
    (marginCovered es engine cat env cs r c &&
      (ShardCheck.reads c).all fun j => exactP (cs.getD j none) || summed j)

mutual

/-- Each column's error on `engine`, and whether it is proved, for plans of
projections, filters, sorts and one aggregate over reads. A filter that keeps the
reference's rows (`filterKept`) keeps the bounds. -/
def colEps (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → Option (List (Option (Rat × Bool)))
  | .read t => some ((List.range (cat t).arity).map fun _ => some (0, true))
  | .values n _ => some ((List.range n).map fun _ => some (0, true))
  | .filter r c => (colEps es engine cat A F T r).map fun cs =>
      let summed := summedExact es engine cat A F T r
      keepIf (filterKept es engine cat (r.aeval cat A F T) cs summed r c) cs
  | .orderBy r keys => (colEps es engine cat A F T r).map fun cs =>
      keepIf (keys.all fun k => exactP (cs.getD k.col none)) cs
  | .distinct r => (colEps es engine cat A F T r).map fun cs => keepIf (cs.all exactP) cs
  | .fetch r _ _ => colEps es engine cat A F T r
  | .emit r m => (colEps es engine cat A F T r).map fun cs => m.map (cs.getD · none)
  | .cross a b => do
    return (← colEps es engine cat A F T a) ++ (← colEps es engine cat A F T b)
  | .join a b _ on => do
    let cs := (← colEps es engine cat A F T a) ++ (← colEps es engine cat A F T b)
    let env := a.aeval cat A F T ++ b.aeval cat A F T
    return keepIf (exactP (exprEps es engine env cs on)) cs
  | .semi a b _ on => do
    let ca ← colEps es engine cat A F T a
    let cs := ca ++ (← colEps es engine cat A F T b)
    let env := a.aeval cat A F T ++ b.aeval cat A F T
    return keepIf (exactP (exprEps es engine env cs on)) ca
  | .unionAll a b => do
    let ca ← colEps es engine cat A F T a
    let cb ← colEps es engine cat A F T b
    return (ca.zip cb).map fun
      | (some (x, p), some (y, q)) => some (max x y, p && q)
      | _ => none
  | .window r part sort fns => (colEps es engine cat A F T r).map fun cs =>
      -- The window functions' values are not bounded here; the input's are kept.
      keepIf ((part.all fun i => exactP (cs.getD i none)) &&
          sort.all fun k => exactP (cs.getD k.col none)) cs ++
        fns.map fun _ => none
  | .project r xs => (colEps es engine cat A F T r).map fun cs =>
      -- The input's description is bound once: inside the lambda every column would build it
      -- again, in a time quadratic in the width of a table (as in `Rel.aeval`, #825).
      let env := r.aeval cat A F T
      let held := r.polarsHeldOver cat
      cs ++ xs.map fun x => exprEps es engine env cs x held
  | .aggregate r gs ms => (colEps es engine cat A F T r).map fun cs =>
      let env := r.aeval cat A F T
      let held := r.polarsHeldOver cat
      -- A key keeps its own error: one that is not exact may give other groups as well.
      let keys := gs.map fun g => exprEps es engine env cs g held
      keepIf (keys.all exactP) <| keys ++ ms.map fun m => do
        -- An order or a `DISTINCT` by values that are not the reference's: other rows count,
        -- or come first, and no bound holds of the result.
        guard <| (Measure.decides { m with filter := none }).all fun e =>
          exactP (exprEps es engine env cs e held)
        let (ea, pa) ← exprEps es engine env cs m.arg held
        let pf := m.filter.all fun c => exactP (exprEps es engine env cs c held)
        match m.fn with
        | .fsum | .avg =>
          -- Outside `intMeanExact`'s case, no bound over more than `2³²` rows
          -- (`measureEps`).
          let (order, _) ← measureEps env m r.maxRows
          let n ← r.maxRows
          -- The order's bound is proved for the same doubles on both sides.
          return (order + (if m.fn = .avg then ea else (n : Rat) * ea),
            ea == 0 && pa && pf && (intMeanExact env m r.maxRows || ordersProved es))
        | .count => return (0, pf)
        -- An integer or decimal `SUM` the argument's range and the proved row
        -- cap keep inside its type (`Measure.sumFits_sound`) is outside the
        -- `overflow` option's scope, so every profile gives the reference's
        -- value (D34, ruling 197).
        | .sum => if ea == 0 then return (0, pa && pf && m.sumFits (·.absD env []) r.maxRows) else none
        | .min | .max => return (ea, pa && pf)
        -- D30: an engine's statistic is within the plan's bound of the
        -- reference's exact moments rounded once, by the theorem that `epsilon` names.
        | .var _ _ =>
          guard (ea == 0 && pf)
          let bounded := (statsProvedOn (statGroup m) es).contains engine
          return (← statEps .chan env m r.maxRows, pa && bounded)
        | .cov _ | .corr => none
        | _ => if ea == 0 then some (0, false) else none
  | _ => none

/-- Does column `j` of `r` come from a measure that reads the reference's values on `engine`: its
argument and what it decides by (`Measure.decides`), over the aggregate's input? The margin
check bounds the additions of a `SUM` or `AVG` alone, so one over an engine's own sums is not
covered (#5214), except a `SUM` whose check reaches down to the innermost values
(`Measure.nestOver`, #5223): then those are asked, and every level's measures and keys are row
decisions of their own (`rowSites`). Through the operators `Rel.traceWin` follows, which are
`Rel.nestSum`'s; `false` for anything else. -/
def summedExact (es : List EngineProfile) (engine : String) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) : Rel → Nat → Bool
  | .aggregate r gs ms, j =>
    gs.length ≤ j && (ms[j - gs.length]?).any fun m =>
      match m.arg, m.nestOver cat r with
      | .field k, some _ => summedExact es engine cat A F T r k
      | _, _ => exactOver es engine (r.aeval cat A F T) (r.polarsHeldOver cat)
        (colEps es engine cat A F T r) (m.arg :: Measure.decides m)
  | .window r part sort fns, j =>
    let n := r.arity cat
    n ≤ j && (match fns[j - n]? with
      | some f@(.agg m _ _) =>
        exactOver es engine (r.aeval cat A F T) (r.polarsHeldOver cat) (colEps es engine cat A F T r)
          (windowDecides part sort [] ++ m.arg :: WinFn.decides f)
      | _ => false)
  | .emit r m, j => (m[j]?).any fun k => summedExact es engine cat A F T r k
  | .project r xs, j =>
    let n := r.arity cat
    if j < n then summedExact es engine cat A F T r j
    else (match xs[j - n]? with
      | some (.field k) => summedExact es engine cat A F T r k
      -- The finish of a window's sum: the sum and the extremes it reads.
      | some e => (e.winCol cat (r.traceWin cat true)).isSome &&
        e.cols.eraseDups.all fun k => summedExact es engine cat A F T r k
      | none => false)
  | .filter r _, j | .orderBy r _, j => summedExact es engine cat A F T r j
  | _, _ => false

end

/-! ### The engine's own values (#5205) -/

/-- `x ≥ 0` in units of `2⁻¹⁰⁷⁴` (`FloatCode.scaled`), rounded up. -/
def unitsUp (x : Rat) : Nat := (x * ((2 ^ 1074 : Nat) : Rat)).ceil.toNat

/-- The `sum_order` behaviours whose sums keep the sign of values of one sign
(`FloatBounds.StdModel.TreeSum.sign`): every order the engines' rows name
but Kahan's (`COMPENSATED`), whose sign is a fact, not yet a theorem. -/
def signKept : List String := ["EXACT", "ANY", "PAIRWISE", "SEQUENTIAL", "SCALED_CONSTANT"]

/-- Are the engine's double sums trees of additions (`signKept`)? Not where its table names no
order: a missing fact gives no bound (ruling 409). -/
def treeSums (e : EngineProfile) : Bool := e.allowsOnly "agg.fsum" "sum_order" signKept

#guard builtinEngines.all treeSums

/-- The `sum_order` behaviours that `FloatBounds.StdModel.FitSum` has: a tree of additions, with a
constant run as one product. `EXACT`, a sum rounded once, and Kahan's sum are not among them. -/
def sizedOrders : List String := ["ANY", "PAIRWISE", "SEQUENTIAL", "SCALED_CONSTANT"]

/-- Do the engine's double sums have a size (`sizeBound`)? Not where its table names no order. -/
def sizedSums (e : EngineProfile) : Bool := e.allowsOnly "agg.fsum" "sum_order" sizedOrders

#guard builtinEngines.all sizedSums && sizedOrders.all signKept.contains

/-- How many times the size of its values an engine's mean may have, and a sum of `n` of them per
value: `FloatBounds.StdModel.FitSum.mean_size` and `FitSum.size`, for up to `2⁶⁴` values in any tree
of additions, each rounded to nearest and none overflowing (ruling 532). -/
def meanSize : Nat := 3

/-- The size of an engine's own `SUM` or `AVG` of doubles described by `a`, over at most `rows` rows
(`meanSize`): every double up to it, on both sides of 0. None where a value has no finite end, or
for a `SUM` without a row cap. A mean may lie half a unit past it (`u · tiny`), which the 1 covers. -/
def sizeBound (a : AVal) (m : Measure) (rows : Option Nat) : Option Bound := do
  guard a.intsOnly
  let b ← a.int
  let lo ← b.lo
  let hi ← b.hi
  guard (FloatCode.negInf < lo ∧ hi < FloatCode.posInf)
  let size := max (FloatCode.scaled lo).natAbs (FloatCode.scaled hi).natAbs
  let n ← if m.fn = .avg then some 1 else rows
  let most : Int := (meanSize * n * size + 1 : Nat)
  return ⟨some (FloatCode.codeLo (-most)), some (FloatCode.codeHi most)⟩

/-- The most values a sum is taken to add up, where no row cap says so (ruling 536, R4). -/
def ownRows : Nat := 2 ^ 64

/-- The size of a sum or mean that is read where no check stops an overflow of the sum itself: no
sum of up to `ownRows` values below `2¹²⁸` overflows (`FloatBounds.StdModel.TreeSum.fitSum`,
`three_mul_two_pow_le`; ruling 536, R4). Every integer and decimal type fits. -/
def ownSize : Nat := 2 ^ 128

#guard ownSize > 10 ^ 38
-- `three_mul_two_pow_le` in the core's codes: `ownRows` such values add up to a finite double.
#guard ((meanSize * ownRows * (ownSize * 2 ^ 1074) : Nat) : Int) <
  FloatCode.scaled (FloatCode.posInf - 1)

/-- Does the size stay within `ownSize`? -/
def smallSize (b : Bound) : Bool :=
  let small (x : Option Int) : Bool :=
    x.any fun c => (FloatCode.scaled c).natAbs ≤ ownSize * 2 ^ 1074
  small b.lo && small b.hi

/-- What a description reads of an engine's own sums and means of doubles beside their sign:
nothing, their size where the plan caps the rows, or the size of a sum over any table
(`rowsOfAny`). -/
inductive SumRead where
  | sign | size | anyTable
  deriving DecidableEq

/-- The rows that a double `SUM` of the values `a` describes, over at most `cap` rows, is taken to
add up: the cap, or `ownRows` without one (ruling 665, H1).
Only where the values are within `ownSize`, so that no such sum overflows. -/
def rowsOfAny (a : AVal) (m : Measure) (cap : Option Nat) : Option Nat :=
  if m.fn == .fsum && a.intsOnly && a.int.any smallSize then some (min ownRows (cap.getD ownRows))
  else none

/-- What an engine's own value of the measure `m` may be over a group of at most `rows` rows,
from the description `a` of its argument's values there. A double `SUM` is at least its smallest
value where that is at least `0` (`AVal.mem_sumEnds`), an `AVG` keeps the sign and stays away
from `0` (`AVal.mem_avgEnds`), and both are within `measureEps` of the reference's over the same
values. Where the engine may compensate its sums (`tree` is false) only the sign is taken. A
variance is at least `0`, by the clamp (`Stat.clamp_near`). A measure that isn't listed may give
anything. `sized` takes the size of a sum or a mean that `measureEps` does not bound
(`sizeBound`, on an engine of `sizedSums`): for the overflow of an operation on it alone (ruling 521, U2). -/
def engineMeasure (sized tree : Bool) (a : AVal) (m : Measure) (nonEmpty : Bool) (rows : Option Nat) :
    AVal :=
  -- `Measure.abs` asks of the filter, which reads the old columns, only whether there is one.
  let m := { m with arg := .field 0 }
  let v := m.abs [a] [] nonEmpty rows
  match m.fn with
  | .fsum | .avg =>
    let near := match measureEps [a] m rows, v.int with
      | some (e, _), some b => b.widen (unitsUp e)
      | _, _ => if sized then (sizeBound a m rows).getD Bound.top else Bound.top
    let ends := if m.fn = .avg then a.avgEnds else a.sumEnds
    { v with int := some (near.meet (if tree then ends else ends.signPart)) }
  | .count | .sum | .min | .max | .pick _ | .mode | .quantile false _ _ | .var _ _ => v
  -- A list of the argument's values, which an engine may give with the NULLs (`agg_nulls`) and,
  -- without values, as `[]` (`empty_group_aggregates`).
  | .collect => { null := true, list := true, elems := some a }
  | _ => AVal.top

/-- `FIRST` and `LAST` may be NULL whatever their argument, filter and group: an engine may keep a
NULL (`agg_nulls`), and a group or a window's frame may have no value (ruling 655, R5 and A2). -/
theorem engineMeasure_pick_null {sized tree : Bool} {a : AVal} {m : Measure} {nonEmpty : Bool}
    {rows : Option Nat} {last : Bool} (h : m.fn = .pick last) :
    (engineMeasure sized tree a m nonEmpty rows).null = true := by
  simp [engineMeasure, Measure.abs, h, AVal.nullable]

/-- An engine's list holds what the argument may be, a NULL where the argument may be one, and may
itself be NULL (ruling 655, R5). -/
theorem engineMeasure_collect {sized tree : Bool} {a : AVal} {m : Measure} {nonEmpty : Bool}
    {rows : Option Nat} (h : m.fn = .collect) :
    engineMeasure sized tree a m nonEmpty rows = { null := true, list := true, elems := some a } := by
  simp [engineMeasure, h]

/-- What `exprEps` reads of the rows of `r` on `engine`: their description, their columns' errors
and which of them Polars holds (`Rel.polarsHeldOver`). A node binds it once, for all its
expressions; `none` where `colEps` gives no errors. It is data, not a function of the expression:
the compiler may build what a returned function has bound again at each call. -/
def inputEps (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) :
    Option (List AVal × List (Option (Rat × Bool)) × List Bool) :=
  (colEps es engine cat A F T r).map fun cs => (r.aeval cat A F T, cs, r.polarsHeldOver cat)

/-- The subexpressions of an expression (a lambda's body aside: its column is not the row's). -/
def subExprs : Expr → List Expr
  | e@(.lit _) | e@(.field _) => [e]
  | e@(.un _ a) => e :: subExprs a
  | e@(.bin _ a b) => e :: (subExprs a ++ subExprs b)
  | e@(.ifThen c t f) => e :: (subExprs c ++ subExprs t ++ subExprs f)
  | e@(.hof _ l _) => e :: subExprs l

/-- `subExprs e ++ acc` (`subExprsAppend_eq`), which copies no list: `subExprs`
appends each left operand's list, so on a chain of `OR`s nested on the left
(`x IN (...)`) it copied the chain's again at every level (#1902). -/
def subExprsAppend : Expr → List Expr → List Expr
  | e@(.lit _), acc | e@(.field _), acc => e :: acc
  | e@(.un _ a), acc => e :: subExprsAppend a acc
  | e@(.bin _ a b), acc => e :: subExprsAppend a (subExprsAppend b acc)
  | e@(.ifThen c t f), acc => e :: subExprsAppend c (subExprsAppend t (subExprsAppend f acc))
  | e@(.hof _ l _), acc => e :: subExprsAppend l acc

omit [Boxes.Ambient] in
theorem subExprsAppend_eq : ∀ (e : Expr) (acc : List Expr), subExprsAppend e acc = subExprs e ++ acc
  | .lit _, _ | .field _, _ => rfl
  | .un _ a, acc => by simp [subExprsAppend, subExprs, subExprsAppend_eq a]
  | .bin _ a b, acc => by simp [subExprsAppend, subExprs, subExprsAppend_eq a, subExprsAppend_eq b]
  | .ifThen c t f, acc => by
    simp [subExprsAppend, subExprs, subExprsAppend_eq c, subExprsAppend_eq t, subExprsAppend_eq f]
  | .hof _ l _, acc => by simp [subExprsAppend, subExprs, subExprsAppend_eq l]

/-- `subExprs`, as compiled code runs it (`subExprs_csimp`). -/
def subExprsFast (e : Expr) : List Expr := subExprsAppend e []

omit [Boxes.Ambient] in
@[csimp] theorem subExprs_csimp : @subExprs = @subExprsFast := by
  funext e; simp [subExprsFast, subExprsAppend_eq]

/-- Does every call of `e` compute what the reference's does, where `same` says it of one call? A
lambda is never followed. -/
def _root_.Substrait.Expr.allSame (same : Expr → Bool) (e : Expr) : Bool :=
  (subExprs e).all fun
    | .hof _ _ _ => false
    | x => same x

/-- Any value of `a`'s kind, for one the engine makes in a way nothing here describes. -/
def anyOfKind (a : AVal) : AVal :=
  if a.nk.isSome then { null := true, int := some Bound.top, nk := a.nk } else AVal.top

/-- What the engine's own value of `e` may be, natively: `Expr.absD` over a description `env` of its
own columns, under the conditions `ks` that hold of them, but any value of its kind for a call that
isn't the reference's (`same`). A clamp around such a call still bounds it. An engine casts a number
with a fraction to one of the integers beside it: which is `float_to_int`. -/
def _root_.Substrait.Expr.ownAbs (same : Expr → Bool) (env : List AVal) (ks : Assumptions)
    (e : Expr) : AVal :=
  if e.allSame same then e.absD env [] ks else
  let described (v : AVal) : AVal := if same e then v else anyOfKind v
  match e with
  | .un .ftoi a =>
    let v := a.ownAbs same env ks
    (UnFn.ftoi.abs v).join ((UnFn.ftoi.abs (UnFn.fround.abs v)).join
      (UnFn.ftoi.abs (UnFn.froundEven.abs v)))
  | .un f a => described (f.abs (a.ownAbs same env ks))
  | .bin f a b => described (f.abs (a.ownAbs same env ks) (b.ownAbs same env ks))
  | .ifThen c t e =>
    if c.allSame same then
      (t.ownAbs same (c.refine env) (c.cstrs true ++ ks)).join
        (e.ownAbs same (c.refineNeg env) (c.cstrs false ++ ks))
    else (t.ownAbs same env ks).join (e.ownAbs same env ks)
  | _ => AVal.top

/-- What an engine's value of `e` may be, from a description of its own columns: on a translated
route `Expr.engineAbs`, and natively (`some same`) `Expr.ownAbs`. -/
def _root_.Substrait.Expr.onEngine (recip : Bool) (same : Option (Expr → Bool)) (env : List AVal)
    (e : Expr) (ks : Assumptions := []) : AVal :=
  match same with
  | none => e.engineAbs recip env
  | some same => e.ownAbs same env ks

/-- What `engine`'s own values of the columns of a plan may be: `Rel.aeval` with the engine's
measures (`engineMeasure`) and its own value of every expression over them
(`Expr.engineAbs`). `none` where every value is the reference's (`colEps` gives `0`), which
`Rel.aeval` describes with the facts of its rows; those facts are used nowhere else. `sized` says
what is read of its sums (`rowsOfAny` of a group's or a whole table's alone), `same`
`Expr.onEngine`'s. -/
def engineDesc (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (sized : SumRead) (same : Option (Expr → Bool)) :
    Rel → Option (List AVal)
  | .read _ | .values _ _ => none
  | .filter r c =>
    let d := engineDesc es engine cat A F T sized same r
    if d.isNone && zeroOn r c then none else some (narrow (d.getD (ref r)) c)
  | .orderBy r _ | .distinct r | .fetch r _ _ => engineDesc es engine cat A F T sized same r
  | .emit r m =>
    (engineDesc es engine cat A F T sized same r).map fun env => m.map (env.getD · AVal.top)
  | .unnest r c =>
    (engineDesc es engine cat A F T sized same r).map fun env => env.set c AVal.top
  | .cross a b => both (engineDesc es engine cat A F T sized same a)
      (engineDesc es engine cat A F T sized same b) a b
      true (· ++ ·)
  | .join a b ty on =>
    both (engineDesc es engine cat A F T sized same a)
      (engineDesc es engine cat A F T sized same b) a b
      (zeroOn (.cross a b) on) fun x y => match ty with
        | .inner => narrow (x ++ y) on
        | .left => x ++ y.map AVal.nullable
  | .semi a b _ on =>
    both (engineDesc es engine cat A F T sized same a)
      (engineDesc es engine cat A F T sized same b) a b
      (zeroOn (.cross a b) on) fun x _ => x
  | .unionAll a b =>
    both (engineDesc es engine cat A F T sized same a)
      (engineDesc es engine cat A F T sized same b) a b
      true (List.zipWith AVal.join)
  | n@(.project r xs) =>
    let d := engineDesc es engine cat A F T sized same r
    let zs := zeros n
    if d.isNone && zs.all id && xs.all alike then none else
      let env := d.getD (ref r)
      let fs := r.facts cat F T ++ r.ratioPart cat A F T same.isSome
      some <| env ++ xs.zipIdx.map fun (x, i) =>
        if d.isNone && zs.getD (env.length + i) false && alike x then x.absF env fs
        else x.onEngine (divRecip es engine) same env
  | n@(.aggregate r gs ms) =>
    let d := engineDesc es engine cat A F T sized same r
    let zs := zeros n
    if d.isNone && zs.all id && (gs ++ ms.map (·.arg)).all alike then none else
      let env := d.getD (ref r)
      let fs := r.facts cat F T
      let ne := aggNonEmpty gs (r.minRows fun _ => 0)
      let own := if d.isNone then inputEps es engine cat A F T r else none
      let val (i : Nat) (x : Expr) : AVal :=
        if d.isNone && zs.getD i false && alike x then x.absD env fs
        else x.onEngine (divRecip es engine) same env
      some <| gs.zipIdx.map (fun (g, i) => val i g) ++ ms.zipIdx.map fun (m, i) =>
        if d.isNone && zs.getD (gs.length + i) false && alike m.arg then m.abs env fs ne r.maxRows
        else
          let a := arg own fs env m.arg
          match (if sized == .anyTable && sizes then rowsOfAny a m r.maxRows else none) with
          | some n => engineMeasure true trees a m ne (some n)
          | none => measure a m ne r.maxRows
  | .window r _ _ fns =>
    let d := engineDesc es engine cat A F T sized same r
    let env := d.getD (ref r)
    let fs := r.facts cat F T
    let own := if d.isNone then inputEps es engine cat A F T r else none
    some <| env ++ fns.map fun
      | .agg m _ _ =>
        if (m.fn == .fsum || m.fn == .avg) && !windowSumsBounded es then AVal.top
        else measure (arg own fs env m.arg) m false r.maxRows
      | f => f.abs env (capRows same.isSome windowCap r.maxRows)
where
  /-- Are the engine's sums trees? -/
  trees : Bool := (engineNamed? es engine).any treeSums
  /-- Do the engine's sums have a size? -/
  sizes : Bool := (engineNamed? es engine).any sizedSums
  /-- The engine's own value of a measure. Natively no check stops a sum that overflows, so a size
  is read only where none can (`smallSize`). -/
  measure (a : AVal) (m : Measure) (ne : Bool) (rows : Option Nat) : AVal :=
    engineMeasure (sized != .sign && sizes &&
      (same.isNone || (sizeBound a m rows).any smallSize)) trees a m ne rows
  /-- The reference's description, natively with the size of a table, as `Rel.mayIssues`. -/
  ref (r : Rel) : List AVal := r.aeval cat A F T same.isSome
  /-- Natively, is every call the reference's? A translated route writes them so. -/
  alike (e : Expr) : Bool := same.all fun s => e.allSame s
  /-- Is each column of the node the reference's on `engine`? -/
  zeros (n : Rel) : List Bool :=
    ((colEps es engine cat A F T n).getD ((List.range (n.arity cat)).map fun _ => none)).map
      (·.any (·.1 == 0))
  /-- Is `e` the reference's on `engine` over the rows `own` tells of (`inputEps`)? -/
  zeroIn (own : Option (List AVal × List (Option (Rat × Bool)) × List Bool)) (e : Expr) : Bool :=
    own.any fun (env, cs, held) => (exprEps es engine env cs e held).any (·.1 == 0)
  /-- Is `e` over the rows of `r` the reference's on `engine`? -/
  zeroOn (r : Rel) (e : Expr) : Bool := zeroIn (inputEps es engine cat A F T r) e
  /-- The rows where the engine's value of `c` is TRUE, if it computes `c` as the reference does. -/
  narrow (env : List AVal) (c : Expr) : List AVal :=
    if (c.calls (divRecip es engine)).isEmpty then c.refine env else env
  /-- The engine's value of a measure's argument over rows described by `env`: the reference's,
  described with the facts `fs`, where `own`, the input where its columns are the reference's,
  shows it so. -/
  arg (own : Option (List AVal × List (Option (Rat × Bool)) × List Bool)) (fs : List Fact)
      (env : List AVal) (e : Expr) : AVal :=
    if zeroIn own e && alike e then e.absD env fs else e.onEngine (divRecip es engine) same env
  /-- Two inputs, described by `f`. -/
  both (x y : Option (List AVal)) (a b : Rel) (same : Bool)
      (f : List AVal → List AVal → List AVal) : Option (List AVal) :=
    if x.isNone && y.isNone && same then none else some (f (x.getD (ref a)) (y.getD (ref b)))

/-- `engineDesc`, by the reference's description where the values are the reference's. -/
def engineEnv (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) (sized : SumRead := .sign)
    (same : Option (Expr → Bool) := none) : List AVal :=
  (engineDesc es engine cat A F T sized same r).getD (r.aeval cat A F T same.isSome)

/-- Does what `Expr.refine` of `c` says of column `i` come from comparisons of the column itself with
constants, from its tests for NULL, and from its equality with columns `own` names? The engine
evaluated those on its own values, so every row it keeps satisfies them (ruling 521, X8). -/
def _root_.Substrait.Expr.narrowsByOwn (own : Nat → Bool) (i : Nat) : Expr → Bool
  | .bin .and p q | .bin .or p q => p.narrowsByOwn own i && q.narrowsByOwn own i
  | .un .not p => p.narrowsByOwn own i
  | .bin .eq (.field a) (.field b) => (a != i || own b) && (b != i || own a)
  | .bin .eq (.field _) (.lit _) | .bin .lt (.field _) (.lit _) | .bin .lt (.lit _) (.field _)
  | .bin .lt (.field _) (.field _) | .un .isNull _ => true
  | c => !c.cols.contains i

/-- Does what `engineEnv` says of each column's numbers on `engine` rest on theorems alone, value
by value? It says nothing of which rows there are, nor how near the reference's column the
values are (ruling 521, amendments J and X, #5255). It holds of a stored column, whose declared
range every row meets, of a value that is the reference's function of its row by proof, and of a
measure's own `SUM`, `AVG` or variance of such columns, a variance only where a theorem covers the
engine's (`statsProvedOn`): the measure's theorem is about any list of values. Any other column
rests on its steps as well. A column keeps it behind a condition that is exact by proof, that
leaves the column's range as it was, or that narrows it by constants alone
(`Expr.narrowsByOwn`): what another condition narrows a range by may rest on a step (`x = z` for
a computed `z`). -/
def ownCols (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) : Rel → List Bool
  | .orderBy r _ | .distinct r | .fetch r _ _ => ownCols es engine cat A F T r
  | n@(.filter r c) => behind n r c (exactOn r c) (ownCols es engine cat A F T r)
  | .emit r m => let b := ownCols es engine cat A F T r; m.map (b.getD · false)
  | .cross a b => ownCols es engine cat A F T a ++ ownCols es engine cat A F T b
  | n@(.join a b _ on) => behind n (.cross a b) on (exactOn (.cross a b) on)
      (ownCols es engine cat A F T a ++ ownCols es engine cat A F T b)
  | n@(.semi a b _ on) => (behind n a on (exactOn (.cross a b) on)
      (ownCols es engine cat A F T a ++ ownCols es engine cat A F T b)).take (a.arity cat)
  | .unionAll a b => (ownCols es engine cat A F T a).zipWith (· && ·) (ownCols es engine cat A F T b)
  | n@(.project r xs) =>
    let b := ownCols es engine cat A F T r
    let zs := exact n
    b ++ xs.zipIdx.map fun
      | (.field i, _) => b.getD i false
      | (_, i) => zs.getD (b.length + i) false
  | n@(.aggregate r gs ms) =>
    let b := ownCols es engine cat A F T r
    let zs := exact n
    let inp := if zs.all id then none else inputEps es engine cat A F T r
    gs.zipIdx.map (fun (_, i) => zs.getD i false) ++ ms.zipIdx.map fun (m, i) =>
      zs.getD (gs.length + i) false || own b inp m
  | .window r _ _ fns =>
    let b := ownCols es engine cat A F T r
    let inp := inputEps es engine cat A F T r
    b ++ fns.map fun
    | .agg m _ _ => (m.fn == .fsum || m.fn == .avg) && windowSumsBounded es && own b inp m
    | _ => false
  | n => exact n
where
  /-- Is each column of the node the reference's on `engine`, by proof? An error of `0` that is
  not proved, such as a black box's, is none. -/
  exact (n : Rel) : List Bool :=
    ((colEps es engine cat A F T n).getD ((List.range (n.arity cat)).map fun _ => none)).map exactP
  /-- Is `e` the reference's on `engine`, by proof, over the rows `inp` tells of (`inputEps`)? -/
  exactIn (inp : Option (List AVal × List (Option (Rat × Bool)) × List Bool)) (e : Expr) : Bool :=
    inp.any fun (env, cs, held) => exactP (exprEps es engine env cs e held)
  /-- Is `e` over the rows of `r` the reference's on `engine`, by proof? -/
  exactOn (r : Rel) (e : Expr) : Bool := exactIn (inputEps es engine cat A F T r) e
  /-- The columns of `r` behind the condition `c`, which makes them `n`'s. A column whose range
  `c` narrows by another's keeps its place only where that one does, so the columns that leave are
  taken out until none does. -/
  behind (n r : Rel) (c : Expr) (exactly : Bool) (own : List Bool) : List Bool :=
    if exactly || !own.any id then own else
      let old := engineEnv es engine cat A F T r
      let new := engineEnv es engine cat A F T n
      let same := (List.range own.length).map fun i =>
        (new.getD i AVal.top).int == (old.getD i AVal.top).int
      own.foldl (fun (kept : List Bool) _ => kept.zipIdx.map fun (b, i) =>
        b && (same.getD i false || c.normConst.narrowsByOwn (kept.getD · false) i)) own
  /-- Is the measure's value over the rows `inp` tells of, whose columns are `b`, its own? -/
  own (b : List Bool) (inp : Option (List AVal × List (Option (Rat × Bool)) × List Bool))
      (m : Measure) : Bool :=
    ((m.fn matches .fsum | .avg) ||
      (m.fn matches .var _ _) && (statsProvedOn (statGroup m) es).contains engine) &&
        (exactIn inp m.arg || match m.arg with
          | .field i => b.getD i false
          | _ => false)

/-! What the engines' own values keep over `SUM(x)`, `AVG(x)`, `VAR_POP(x)` and `COUNT(*)` per
group (columns 1 to 4), for `x` in `[0, 0.1]` (#5205). -/
section
open Expr
private def signsOver (e : Expr) (rows : Option Nat := some 1000) (lo : Float := 0) : List Bound :=
  let x : AVal := { int := some ⟨some (FloatCode.ofFloat lo), some (FloatCode.ofFloat 0.1)⟩, nk := some .float }
  let r := Rel.fetch (.read "t") 0 rows
  let ms := [AggFn.fsum, .avg, .var true false, .count].map fun f => ({ fn := f, arg := .field 1 } : Measure)
  letI := Boxes.Ambient.none
  builtinEngines.map fun ep =>
    ((engineEnv builtinEngines ep.name (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, x]) (fun _ => [])
      WindowKeys.none (.project (.aggregate r [.field 0] ms) [e])).getLastD AVal.top).zeroPart
private def flt (x : Float) : Expr := .lit (.float (FloatCode.ofFloat x))
private def least0 (e : Expr) (lo : Float := 0) : Bool :=
  (signsOver e (lo := lo)).all fun b => b.lo.any (0 ≤ ·) && b.hi.isNone
private def most0 (e : Expr) : Bool := (signsOver e).all (· == ⟨none, some 0⟩)
private def unsigned (e : Expr) : Bool := (signsOver e).all (· == Bound.top)
private def gap : Expr := .bin .fsub (flt 0.1) (.field 2)

-- A difference from an `AVG` has no sign, nor has what is computed from it.
#guard unsigned gap && unsigned (.bin .fsub (.field 2) (flt 0.1))
#guard unsigned (.bin .fmul gap (flt 10)) && unsigned (.un .fneg gap)
-- A `SUM` is at least its smallest value and an `AVG` of values away from `0` is, with a row
-- cap or without one, and so are a sum with a value of the same sign and a logarithm's argument.
private def positive (e : Expr) (rows : Option Nat := none) : Bool :=
  (signsOver e rows (lo := 0.01)).all (·.lo == some 1)
#guard positive (.field 1) && positive (.field 2) && positive (.field 1) (some 1000000)
#guard positive (.bin .fadd (.field 1) (.field 3)) && !positive (.field 3)
#guard positive (.bin .fsub (flt 0.2) (.field 2)) (some 1000)
#guard !positive (.bin .fsub (.field 2) (flt 0.01)) (some 1000)
#guard least0 (.bin .fdiv (.field 1) (.field 2)) (lo := 0.01)
-- A measure's own column, passed on.
#guard least0 (.field 1) && least0 (.field 2) && least0 (.field 3)
-- A negation, and a factor of known sign.
#guard most0 (.un .fneg (.field 1)) && most0 (.bin .fmul (.field 1) (flt (-2)))
#guard least0 (.bin .fmul (.field 1) (flt 2)) && least0 (.bin .fdiv (.field 1) (flt 3))
#guard most0 (.bin .fdiv (.field 1) (flt (-3))) && least0 (.bin .fdiv (.field 1) (.un .itof (.field 4)))
-- Terms of one sign.
#guard least0 (.bin .fadd (.field 1) (.field 2)) && least0 (.bin .fsub (.field 1) (.un .fneg (.field 2)))
-- `ABS`, `COALESCE`, `GREATEST` and `LEAST`.
#guard least0 (.ifThen (.bin .lt gap (flt 0)) (.un .fneg gap) gap)
#guard least0 (.ifThen (.un .isNull (.field 1)) (flt 0) (.field 1))
#guard least0 (.bin .greatest gap (flt 0)) && least0 (.bin .least (.field 1) (.field 2))
-- The sum, the mean and the variance as the measure's own column, engine by engine.
#guard letI := Boxes.Ambient.none
  (builtinEngines.map fun ep => (ep.name, ownCols builtinEngines ep.name (fun _ => ⟨2, []⟩)
    (fun _ => [AVal.top, { int := some ⟨some 0, some FloatCode.one⟩, nk := some .float }])
    (fun _ => []) WindowKeys.none (.aggregate (.read "t") [.field 0]
      ([AggFn.fsum, .avg, .var true false].map fun f => { fn := f, arg := .field 1 })))) ==
  [("duckdb", [true, true, true, true]), ("polars", [true, true, true, true]),
    ("spark", [true, true, true, true])]
-- A quotient is exact by proof, and nowhere over a black box, whose error of `0` is not proved
-- (#5233).
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some FloatCode.one⟩, nk := some .float }
  let owns (e : Expr) := builtinEngines.map fun ep =>
    ((ownCols builtinEngines ep.name (fun _ => ⟨1, []⟩) (fun _ => [x]) (fun _ => []) WindowKeys.none
      (.project (.read "t") [.bin .fdiv e (.lit (.float (FloatCode.ofFloat 3)))])).getLastD false)
  owns (.field 0) == [true, true, true] &&
    owns (.un (.bbox "entropy") (.field 0)) == [false, false, false]
-- Nor is the sum of a black box, or of a decimal cast to a double, a measure's own by proof.
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some FloatCode.one⟩, nk := some .float }
  let sums (e : Expr) := builtinEngines.map fun ep =>
    ownCols builtinEngines ep.name (fun _ => ⟨1, []⟩) (fun _ => [x]) (fun _ => []) WindowKeys.none
      (.aggregate (.read "t") [] [{ fn := .fsum, arg := e }])
  sums (.field 0) == [[true], [true], [true]] &&
    sums (.un (.bbox "entropy") (.field 0)) == [[false], [false], [false]] &&
    sums (.un (.dtof 2) (.field 0)) == [[false], [false], [false]]
-- Behind a condition that may keep other rows on the engines (`WHERE rn = 1`), the sum of a stored
-- column stays a measure's own, and so does the sum of such sums, but not the sum of a product
-- (#5255), also where the condition compares the column with a constant. A condition that takes a
-- column's range from another's (`x = z`) keeps it only where the engine's `z` is its own: a stored
-- column, and a quotient. One that narrows it otherwise (`abs(x) < 1`) doesn't.
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some FloatCode.one⟩, nk := some .float }
  let owns (r : Rel) := builtinEngines.map fun ep =>
    (ownCols builtinEngines ep.name (fun _ => ⟨2, []⟩)
      (fun _ => [{ int := some Bound.top, nk := some .float }, x]) (fun _ => []) WindowKeys.none
      r).getLastD false
  let sumOf (r : Rel) (e : Expr) : Rel := .aggregate r [] [{ fn := .fsum, arg := e }]
  let first : Rel := .filter (.window (.read "t") [0] [] [.rowNumber]) (.bin .eq (.field 2) (.lit (.int 1)))
  let equal (e : Expr) : Rel := .filter (.project (.read "t") [e]) (.bin .eq (.field 0) (.field 2))
  owns (sumOf first (.field 1)) == [true, true, true] &&
    owns (sumOf first (.bin .fmul (.field 1) (.field 1))) == [false, false, false] &&
    owns (sumOf (.aggregate first [.field 0] [{ fn := .fsum, arg := .field 1 }]) (.field 1)) ==
      [true, true, true] &&
    owns (sumOf (.filter (.window (.read "t") [0] [] [.rowNumber]) (.bin .and (.bin .eq (.field 2)
      (.lit (.int 1))) (.bin .lt (flt 0.5) (.field 1)))) (.field 1)) == [true, true, true] &&
    owns (sumOf (.filter (.window (.read "t") [0] [] [.rowNumber]) (.bin .and (.bin .eq (.field 2)
      (.lit (.int 1))) (.bin .eq (.field 0) (.field 1)))) (.field 0)) == [true, true, true] &&
    owns (sumOf (.filter (.window (.read "t") [0] [] [.rowNumber]) (.bin .and (.bin .eq (.field 2)
      (.lit (.int 1))) (.bin .lt (Expr.absOf (.field 1)) (flt 0.5)))) (.field 1)) == [false, false, false] &&
    owns (sumOf (equal (.field 1)) (.field 0)) == [true, true, true] &&
    owns (sumOf (equal (.bin .fdiv (.field 1) (flt 3))) (.field 0)) == [true, true, true]
-- A quotient under the `CASE` that keeps its divisor from `0`, also inside another call, where
-- Polars may divide by the reciprocal; and a lifted mean, which carries a mark (D52).
private def perCount (f : Expr → Expr := id) : Expr :=
  .ifThen (.bin .lt (.lit (.int 0)) (.field 4)) (f (.bin .fdiv (.field 1) (.un .itof (.field 4)))) (.lit .null)
#guard least0 (perCount) && least0 (perCount (.un (.approx 17)))
#guard least0 (.ifThen (.un .isNull (perCount)) (flt 0) (perCount))
#guard least0 (.bin .fmul (perCount) (flt 100)) && unsigned (.bin .fsub (perCount) (flt 1))
-- A call that isn't listed.
#guard unsigned (.un (.fmath .sqrt) (.field 1)) && unsigned (.un (.froundTo 2) (.field 1))
end

/-! ### Decisions on a marked value (D52, ruling 104)

A source mark (`.un (.approx k) _`) says the lifted source computes a value
within a band of the plan's. A row decision (a filter, sort key, `DISTINCT`,
join condition, grouping key or measure filter) that reads such a value has
one outcome over the band only where `rowsExact`'s check clears it; elsewhere
the source may keep other rows than the verified plan. -/

/-- Does `e` contain a mark at any depth, or read a column `d` marks? A
lambda's body reads the row shifted by one, so a lambda over a marked row
counts as marked. -/
def Expr.markDep (d : List Bool) : Expr → Bool
  | .lit _ => false
  | .field i => d.getD i true
  | .un (.approx _) _ => true
  | .un _ a => Expr.markDep d a
  | .bin _ a b => Expr.markDep d a || Expr.markDep d b
  | .ifThen c t e => Expr.markDep d c || Expr.markDep d t || Expr.markDep d e
  -- The body runs on `x :: row`: the element is as tainted as the list, an
  -- outer column as itself.
  | .hof _ l body => Expr.markDep d l || Expr.markDep (Expr.markDep d l :: d) body

/-- Does `e` contain a mark? -/
def Expr.hasMark : Expr → Bool
  | .lit _ | .field _ => false
  | .un (.approx _) _ => true
  | .un _ a => Expr.hasMark a
  | .bin _ a b => Expr.hasMark a || Expr.hasMark b
  | .ifThen c t e => Expr.hasMark c || Expr.hasMark t || Expr.hasMark e
  | .hof _ l body => Expr.hasMark l || Expr.hasMark body

/-- Does a measure's argument or filter contain a mark? -/
def Measure.hasMark (m : Measure) : Bool := Expr.hasMark m.arg || m.filter.any Expr.hasMark

/-- Does any expression of the plan contain a mark? Without one no column,
row decision or postcondition is tainted, and `sourceIssues` stops early. -/
def Rel.hasMark : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r c => Rel.hasMark r || Expr.hasMark c
  | .project r es => Rel.hasMark r || es.any Expr.hasMark
  | .emit r _ | .orderBy r _ | .fetch r _ _ | .distinct r | .unnest r _ => Rel.hasMark r
  | .aggregate r gs ms => Rel.hasMark r || gs.any Expr.hasMark || ms.any Measure.hasMark
  | .window r _ _ fns => Rel.hasMark r || fns.any fun
    | .agg m _ _ => Measure.hasMark m
    | _ => false
  | .cross a b | .unionAll a b => Rel.hasMark a || Rel.hasMark b
  | .join a b _ on | .semi a b _ on => Rel.hasMark a || Rel.hasMark b || Expr.hasMark on

/-- Which columns of `r` depend on a mark (M1, M2): every constructor has a
rule, and an operator whose columns this does not trace taints them all. -/
def Rel.markDeps (cat : Catalog) : Rel → List Bool
  | .read t => List.replicate (cat t).arity false
  | .values n _ => List.replicate n false
  | .filter r _ | .orderBy r _ | .fetch r _ _ | .distinct r | .unnest r _ => Rel.markDeps cat r
  | .project r es => let d := Rel.markDeps cat r; d ++ es.map (Expr.markDep d)
  | .emit r m => let d := Rel.markDeps cat r; m.map (d.getD · true)
  | .aggregate r gs ms =>
    let d := Rel.markDeps cat r
    gs.map (Expr.markDep d) ++
      ms.map fun m => (m.arg :: Measure.decides m).any (Expr.markDep d)
  | .window r _ _ fns => let d := Rel.markDeps cat r; d ++ fns.map fun _ => d.any id
  | .cross a b | .join a b _ _ => Rel.markDeps cat a ++ Rel.markDeps cat b
  | .semi a _ _ _ => Rel.markDeps cat a
  | .unionAll a b => List.zipWith (· || ·) (Rel.markDeps cat a) (Rel.markDeps cat b)

/-- Every row decision of the plan on `engine`: whether `rowsExact`'s check
passes there, whether it reads a value a mark taints, and what it is.
`rowsExact` is that every site passes. -/
def rowSites (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) : Rel → List (Bool × Bool × String)
  | .read _ | .values _ _ => []
  | .filter r c => rowSites es engine cat A F T r ++
      [((colEps es engine cat A F T r).any fun cs =>
        filterKept es engine cat (r.aeval cat A F T) cs (summedExact es engine cat A F T r) r c,
        Expr.markDep (Rel.markDeps cat r) c, s!"the filter {c.render}")]
  | .orderBy r keys => rowSites es engine cat A F T r ++
      [((colEps es engine cat A F T r).any fun cs => keys.all fun k => exactP (cs.getD k.col none),
        keys.any (fun k => (Rel.markDeps cat r).getD k.col true), "a sort key")]
  | .distinct r => rowSites es engine cat A F T r ++
      [((colEps es engine cat A F T r).any fun cs => cs.all exactP, (Rel.markDeps cat r).any id,
        "DISTINCT")]
  | .fetch r _ _ | .emit r _ | .project r _ | .unnest r _ =>
    rowSites es engine cat A F T r
  -- A window's partition and sort keys decide which rows its functions see and in what
  -- order (#2573, ruling 283 E2): a rank over an inexact double depends on the order of
  -- near-equal values.
  | .window r part sort fns =>
      let decided := windowDecides part sort fns
      rowSites es engine cat A F T r ++ [((colEps es engine cat A F T r).any fun cs =>
        let env := r.aeval cat A F T
        decided.all fun e => exactP (exprEps es engine env cs e),
        decided.any (Expr.markDep (Rel.markDeps cat r)),
        "a window's partition or sort key, or its aggregate's filter, sort key or DISTINCT")]
  | .cross a b | .unionAll a b => rowSites es engine cat A F T a ++ rowSites es engine cat A F T b
  | .join a b _ on | .semi a b _ on =>
    rowSites es engine cat A F T a ++ rowSites es engine cat A F T b ++
      [(match colEps es engine cat A F T a, colEps es engine cat A F T b with
        | some ca, some cb =>
          exactP (exprEps es engine (a.aeval cat A F T ++ b.aeval cat A F T) (ca ++ cb) on)
        | _, _ => false,
        Expr.markDep (Rel.markDeps cat a ++ Rel.markDeps cat b) on, s!"the join condition {on.render}")]
  | .aggregate r gs ms => rowSites es engine cat A F T r ++
      [((colEps es engine cat A F T r).any fun cs =>
        let env := r.aeval cat A F T
        let held := r.polarsHeldOver cat
        gs.all (fun g => exactP (exprEps es engine env cs g held)) &&
          ms.all fun m => (Measure.decides m).all fun c => exactP (exprEps es engine env cs c held),
        (gs ++ ms.flatMap Measure.decides).any (Expr.markDep (Rel.markDeps cat r)),
        "a grouping key, or a measure's filter, sort key or DISTINCT")]

/-- Does every filter, sort key, `DISTINCT` and grouping key of the plan, a
measure's own included (`Measure.decides`), read values that are the same on
`engine` as on the reference,
or a comparison whose outcome is (`rule_threshold`)? Then the engine keeps
the same rows and groups, and the columns' bounds compare like with like. -/
def rowsExact (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  (rowSites es engine cat A F T r).all (·.1)

/-! ### Functions that jump (ruling 275, #1849)

A function that is discontinuous in a double maps a double within `ε > 0` of the
reference's to a value that need not be near the reference's: `floor(x / 49.0)` is
`0` on Polars, whose reciprocal quotient lands one ulp below `1`. Such a value
decides an output as a filter decides rows, so the threshold rule (#568) holds for
it wherever it sits: a projection, a `CASE`, a measure's argument or a window
function's. A filter, join condition, grouping key and measure filter are
`rowSites`' already. -/

/-- What a function does with a double near the reference's (ruling 521, D7). -/
inductive DoubleUse where
  /-- Its value is near the reference's, and it is NULL or raises where the reference's does. -/
  | total
  /-- Its value may be far from the reference's. -/
  | jumps
  /-- As `total` inside its domain; at the domain's edge the engine's value may be NULL, NaN or
  a raise where the reference's is a number (#5204). -/
  | partialIn
  deriving DecidableEq

/-- What a unary function does with a double argument. No case is left out, so a new function
does not compile until it is placed. A function of another kind of value counts as one that
jumps, as a black box does, of which nothing is known. The tangent changes sign at its poles. -/
def UnFn.onDouble : UnFn → DoubleUse
  | .isNull | .fneg | .widen | .approx _ | .raise _
  | .fmath .sin | .fmath .cos | .fmath .atan => .total
  | .fmath .sqrt | .fmath .exp | .fmath .ln | .fmath .log10 | .fmath .log2 | .fmath .asin
  | .fmath .acos => .partialIn
  | .ffloor | .fceil | .fround | .froundEven | .froundTo _ | .ftoi | .ftoiOrNull | .ftod _ _
  | .isNum _ | .fmath .tan | .bbox _
  | .not | .neg | .itof | .narrow _ | .narrowOrNull _ | .wrap _ | .itos | .dtext | .dtextFull
  | .dwiden | .atUtc _ | .upper | .lower | .length | .reverse | .ascii | .replace _ _
  | .regexMatch _ | .regexExtract _ _ | .regexReplace _ _ _ | .md5 | .sha256 | .datePart _
  | .dateTrunc _ | .toDate | .dayPart _ | .dayTrunc _ | .addMonths _ _ | .timeOfDay | .asTime
  | .dateTime | .epochUs | .strftime _ | .bucket _ _ | .decimal _ _ | .dkind _ _ | .dround _
  | .dtrunc _ | .dtof _ | .structField _ | .listElement _ | .cardinality | .fit _ _ | .flatten =>
    .jumps

/-- `UnFn.onDouble` of a binary function: with doubles near the reference's on either side.
A remainder jumps to zero at a multiple of its divisor, `atan2` by `2π` at its branch cut. -/
def BinFn.onDouble : BinFn → DoubleUse
  | .fadd | .fsub | .fmul | .greatest | .least | .pair => .total
  | .fdiv | .fdivIeee | .fpow | .flogb => .partialIn
  | .fmod | .fatan2 | .eq | .lt | .bbox2 _ | .listFn _
  | .add | .sub | .mul | .and | .or | .idiv | .imod | .ipow | .concat | .strpos | .startsWith
  | .endsWith | .like | .substr _ _ | .trim _ _ | .strRepeat | .ilike | .levenshtein | .dateAdd
  | .dateDiff | .bit _ | .dadd | .dsub | .dmul | .ddiv | .dmod | .splitFirst => .jumps

/-- Does `e` jump in its double argument: a function `UnFn.onDouble` or `BinFn.onDouble` says
jumps, and every function from a double to another kind (a comparison, a cast to an
integer, a decimal or text) but `IS NULL`, which has the same outcome on every
double of an ε-neighbourhood? A comparison of lists or structs that may hold a double jumps too
(#6686). -/
def jumps (cols : List Kind) : Expr → Bool
  | .un .isNull _ => false
  | e@(.un f a) =>
    a.kind cols == .float && (UnFn.onDouble f == .jumps || e.kind cols != .float)
  | e@(.bin f a b) =>
    ((a.kind cols == .float || b.kind cols == .float) &&
      (BinFn.onDouble f == .jumps || e.kind cols != .float)) ||
      (f.compared != .no && (nested (a.kind cols) || nested (b.kind cols)))
  | _ => false
where
  nested (k : Kind) : Bool := k != .float && k.mayDouble

/-- The kind of a list's elements, which a lambda's body reads as its column 0. -/
def elemKind : Kind → Kind
  | .list k => k
  | _ => .other

/-- Does a function of `e` jump in its double argument (`jumps`), also in the body of a lambda? -/
def anyJump (cols : List Kind) : Expr → Bool
  | .lit _ | .field _ => false
  | e@(.un _ a) => jumps cols e || anyJump cols a
  | e@(.bin _ a b) => jumps cols e || anyJump cols a || anyJump cols b
  | .ifThen c t f => anyJump cols c || anyJump cols t || anyJump cols f
  | .hof _ l b => anyJump cols l || anyJump (elemKind (l.kind cols) :: cols) b

/-- Does every function of `e` that jumps (`jumps`) read a double that is exact on
`engine`, or one a precondition keeps away from the threshold (`rule_threshold`:
`exprEps` gives it no error)? A function that gives a double needs exact arguments. The rule
holds wherever the function sits (ruling 275), so also in a lambda's body, which reads the elements:
they are exact where the list is, and of any size. A body that holds a function of one argument or a
comparison needs an exact list whatever the kind of its elements. -/
def jumpsExact (es : List EngineProfile) (engine : String) : List Kind → List AVal →
    List (Option (Rat × Bool)) → Expr → (held : List Bool := []) → Bool
  | _, _, _, .lit _, _ | _, _, _, .field _, _ => true
  | cols, env, cs, x@(.un _ a), held =>
    (!jumps cols x || (x.kind cols == .float && exact env cs held a) || exact env cs held x) &&
      jumpsExact es engine cols env cs a held
  | cols, env, cs, x@(.bin _ a b), held =>
    -- An engine's own `atan2` or black box may err in its value, not in where it jumps.
    (!jumps cols x || (x.kind cols == .float && exact env cs held a && exact env cs held b) ||
        exact env cs held x) &&
      jumpsExact es engine cols env cs a held && jumpsExact es engine cols env cs b held
  | cols, env, cs, .ifThen c t f, held =>
    jumpsExact es engine cols env cs c held && jumpsExact es engine cols env cs t held &&
      jumpsExact es engine cols env cs f held
  | cols, env, cs, .hof _ l body, held =>
    let elem := exact env cs held l
    (elem || !(subExprs body).any fun
        | .un _ _ | .bin .lt _ _ | .bin .eq _ _ => true
        | _ => false) &&
      jumpsExact es engine cols env cs l held &&
      jumpsExact es engine (elemKind (l.kind cols) :: cols) (AVal.top :: env)
        ((if elem then some (0, false) else none) :: cs) body (false :: held)
where
  exact (env : List AVal) (cs : List (Option (Rat × Bool))) (held : List Bool) (y : Expr) : Bool :=
    (exprEps es engine env cs y held).any (·.1 == 0)

-- A comparison of a quotient on a column, in a lambda over an exact list and in one within another:
-- only an engine that divides by the reciprocal computes the quotient within a bound (#6687). The
-- answer is the same wherever the comparison sits (#6669), and for two lists too, one mapped to
-- quotients (#6686). One of the element itself, and one with a list mapped exactly, is exact on each.
#guard letI := Boxes.Ambient.none
  let at' (cs : Option (Rat × Bool)) (k : Kind) (e : Expr) : List String :=
    (withOutside.filter fun ep =>
      !jumpsExact withOutside ep.name [k] [AVal.top] [cs] e).map (·.name)
  let ok : Option (Rat × Bool) := some (0, true)
  let one : Expr := .lit (.float FloatCode.one)
  let by49 : Expr := .bin .fdiv (.field 0) (.lit (.float (FloatCode.ofInt 49)))
  let quotient : Expr := .bin .lt by49 one
  let plain : Expr := .bin .lt (.field 0) one
  let over (e : Expr) : Expr := .hof .filter (.field 0) e
  let mapped (f : BinFn) (e : Expr) : Expr := .bin f (.hof .transform (.field 0) e) (.field 0)
  at' ok .float quotient == ["outside"] && at' ok (.list .float) (over quotient) == ["outside"] &&
    at' ok (.list (.list .float)) (.hof .transform (.field 0) (over quotient)) == ["outside"] &&
    ([.eq, .lt, .greatest].all fun f => at' ok (.list .float) (mapped f by49) == ["outside"] &&
      at' ok (.list .float) (mapped f (.bin .fmul (.field 0) one)) == [] &&
      at' none (.list .float) (mapped f (.field 0)) == withOutside.map (·.name)) &&
    at' ok .float plain == [] && at' ok (.list .float) (over plain) == [] &&
    at' none (.list .float) (over plain) == withOutside.map (·.name) &&
    anyJump [.list .float] (over quotient) &&
    !anyJump [.list .int] (over (.bin .lt (.field 0) (.lit (.int 1)))) &&
    !anyJump [.list .int] (mapped .eq (.field 0))

/-- Does the description say that a double lies between two finite ones? -/
def _root_.Substrait.AVal.finiteEnds (a : AVal) : Bool :=
  a.int.any fun b => b.lo.any (FloatCode.negInf < ·) && b.hi.any (· < FloatCode.posInf)

/-- `a` with an end that is missing or infinite at the largest finite double of its side. -/
def _root_.Substrait.AVal.finitePart (a : AVal) : AVal :=
  { a with int := a.int.map fun b =>
      ⟨some (max (b.lo.getD FloatCode.negInf) (FloatCode.negInf + 1)),
        some (min (b.hi.getD FloatCode.posInf) (FloatCode.posInf - 1))⟩ }

/-- The part of an operand's size, one in this many, that `overflowRange` adds where the engine's
value has no proved end. Not a bound: the additions of `n` values err by about `n · 2⁻⁵³` of
their size, so by hand it covers a mean of up to `2⁴²` values, and no theorem says so. It is
read only to refuse, and nothing is proved from it (ruling 521, U). -/
def overflowSlack : Nat := 1024

/-- What an overflow is asked of, for an operand the engine describes by `eng` and the reference
by `ref`: the engine's range where it has finite ends. An `AVG` without a row cap, or a `SUM` or
`AVG` of values past `2⁴⁰⁰` (`measureEps`), has none, and there every double of the reference's
size and a little more (`overflowSlack`), up to the largest, of the sign the engine keeps. For the
overflow alone: it says nothing of a domain, a sign or a bound, nor how small the engine's value
may be. -/
def overflowRange (eng ref : AVal) : AVal :=
  let mag (x : Option Int) : Nat := (x.map fun c => (FloatCode.scaled c).natAbs).getD 0
  let sized (b : Bound) : Bound :=
    let size := max (mag b.lo) (mag b.hi)
    let most : Int := size + size / overflowSlack + 1
    let around : Bound := ⟨some (FloatCode.codeLo (-most)), some (FloatCode.codeHi most)⟩
    around.meet (eng.int.getD Bound.top)
  if eng.finiteEnds || !ref.finiteEnds then eng
  else AVal.finitePart { ref with int := ref.int.map sized }

/-- Does the function read a double as a number, and is it then asked of finite ones alone? What an
overflow gives is asked apart (`Issue.infinite`). -/
def UnFn.readsDouble (f : UnFn) : Bool :=
  UnFn.onDouble f == .partialIn || f matches .ftoi | .ftoiOrNull | .ftod _ _

/-- `UnFn.readsDouble` of a binary function. -/
def BinFn.readsDouble (f : BinFn) : Bool :=
  BinFn.onDouble f == .partialIn || f matches .fadd | .fsub | .fmul | .fmod | .fatan2

/-- May the issue stop a native run? What the reference refuses in text because the engines answer
apart gives a value there. -/
def Issue.stops : Issue → Bool
  | .nonAscii | .caseDiffers => false
  | _ => true

/-- Is the issue a value that leaves the range of its type: a cast, or integer, decimal or calendar
arithmetic past it? -/
def Issue.leavesType : Issue → Bool
  | .badCast | .overflow | .wraps | .sumWraps => true
  | _ => false

/-- The issues the engine's own operands may raise in `e`: those of a function with a domain
(`DoubleUse.partialIn`) whose argument the engine computes only near the reference's, and the
overflows of an operation on such operands, inside an argument or not. Each operand is any
value the engine may give it (`Expr.engineAbs` over `eenv`, `engineEnv`'s columns), and the
rules are the contract checker's own (`mayIssue`, `mayInf`). `exact` says which operands are
the reference's.

An overflow is asked of `overflowRange` (ruling 521, S). Where neither side has finite ends the
operation stays accepted, its operands read as finite, so a sign still decides a domain. `env`
describes the reference's columns. Past that range the run keeps its check (`engineKept`).

With `same`, for the engine's own verdict (`ownIssues`), every function that may raise is asked, and
no operand is the reference's in a branch whose condition the engine may decide otherwise; a plan
verified under the reference is refused where one that jumps reads such a double (`jumpsExact`).
A branch then knows its condition of the engine's own values (`ks`), as
`CASE WHEN d <> 0 THEN x / d END` needs. `same` says which calls the engine computes as the
reference does (`Expr.ownAbs`). `senv` describes the engine's columns with the size of its sums and
means as well (`engineEnv`, `sized`): it answers whether a value leaves the range of its type
(`Issue.leavesType`), and every other question reads `eenv` (ruling 536). -/
def engineIssues (recip : Bool) (exact : Expr → Bool) (eenv senv env : List AVal)
    (same : Option (Expr → Bool)) (ks : Assumptions) : Expr → List (Issue × Expr)
  | .lit _ | .field _ => []
  | .un f a =>
    let aa := a.onEngine recip same eenv ks
    let asked (v : AVal) : List Issue :=
      let x := if UnFn.readsDouble f then v.finitePart else v
      (f.mayIssue x (f.abs x)).filter Issue.stops
    let oa := if same.all (fun s => a.allSame s) then overflowRange aa (a.absD env []) else aa
    engineIssues recip exact eenv senv env same ks a ++
      if exact a || (same.isNone && UnFn.onDouble f != .partialIn) then []
      else ((asked aa).filter (!Issue.leavesType ·) ++
        (asked (a.onEngine recip same senv ks)).filter Issue.leavesType ++
        if oa.finiteEnds then f.mayInf oa else []).map (·, .un f a)
  | .bin f a b =>
    let (aa, ab) := (a.onEngine recip same eenv ks, b.onEngine recip same eenv ks)
    let oa := overflowRange aa (a.absD env [])
    -- How small a divisor may be is not known where the engine's has no end.
    let ob := if f matches .fdiv | .fdivIeee then ab else overflowRange ab (b.absD env [])
    -- An exact divisor is the reference's, whose zero the report lists.
    let nz := exact b || ab.int.all (!·.has0) ||
      same.any fun s => b.allSame s && b.nonZero eenv [] ks f.divKind
    let asked (own : List AVal) : List Issue :=
      let part (v : AVal) : AVal := if BinFn.readsDouble f then v.finitePart else v
      let x := part (a.onEngine recip same own ks)
      let y := part (b.onEngine recip same own ks)
      -- The whole call's description relates its operands, as in `n - n`.
      let r := match same with
        | some s => if (Expr.bin f a b).allSame s then (Expr.bin f a b).absD own [] ks else f.abs x y
        | none => AVal.top
      (f.mayIssue x y r nz a.strBytes?).filter Issue.stops
    engineIssues recip exact eenv senv env same ks a ++ engineIssues recip exact eenv senv env same ks b ++
      if (exact a && exact b) || (same.isNone && BinFn.onDouble f == .jumps) then []
      else ((if same.isSome || BinFn.onDouble f == .partialIn
          then (asked eenv).filter (!Issue.leavesType ·) ++ (asked senv).filter Issue.leavesType
          else []) ++
        if BinFn.onDouble f != .jumps && oa.finiteEnds && ob.finiteEnds
          then Expr.mayInfBin f b oa ob else []).map (·, .bin f a b)
  | .ifThen c t e =>
    -- `refine` reads the condition with the reference's functions, as `engineDesc.narrow` does.
    -- A condition the engine may decide otherwise is refused already (`jumpsExact`).
    let own := match same with | some s => c.allSame s | none => (c.calls recip).isEmpty
    let under (pos : Bool) : Assumptions := if same.isSome && own then c.cstrs pos ++ ks else ks
    let exact' := if same.isSome && !exact c then fun _ => false else exact
    -- Natively a branch the engine never takes raises nothing.
    let ac := if same.isSome then c.onEngine recip same eenv ks else AVal.top
    engineIssues recip exact eenv senv env same ks c ++
      (if ac.tt then engineIssues recip exact' (if own then c.refine eenv else eenv)
        (if own then c.refine senv else senv) (c.refine env)
        same (under true) t else []) ++
      if ac.nonBool || ac.ff then engineIssues recip exact' (if own then c.refineNeg eenv else eenv)
        (if own then c.refineNeg senv else senv)
        (c.refineNeg env) same (under false) e else []
  | .hof _ l b =>
    engineIssues recip exact eenv senv env same ks l ++
      engineIssues recip (fun _ => false) (AVal.top :: eenv) (AVal.top :: senv)
        (AVal.top :: env) same [] b

/-- Every expression that computes a value of the plan, with its input columns'
kinds, description, errors on `engine` and the flags of the columns Polars holds at the
frame's height (`Rel.polarsHeldOver`; none for a window's functions): projections,
measures' arguments and window functions' aggregates. `none` for the errors where
`colEps` gives none. Last, its input relation. -/
def valueSites (es : List EngineProfile) (engine : String) (schemas : Write.Schemas) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) :
    Rel → List (List Expr × List Kind × List AVal × Option (List (Option (Rat × Bool))) ×
      List Bool × Rel)
  | .read _ | .values _ _ => []
  | .filter r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ =>
    valueSites es engine schemas cat A F T r
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
    valueSites es engine schemas cat A F T a ++ valueSites es engine schemas cat A F T b
  | .project r xs => site r xs (r.polarsHeldOver cat) :: valueSites es engine schemas cat A F T r
  | .aggregate r _ ms =>
    site r (ms.map (·.arg)) (r.polarsHeldOver cat) :: valueSites es engine schemas cat A F T r
  | .window r _ _ fns =>
    site r (fns.filterMap fun | .agg m _ _ => some m.arg | _ => none) [] ::
      valueSites es engine schemas cat A F T r
where
  site (r : Rel) (xs : List Expr) (held : List Bool) :=
    (xs, (Write.relKinds schemas cat r).map Write.WKind.toKind, r.aeval cat A F T,
      colEps es engine cat A F T r, held, r)

/-- Does every value of the plan that a function that jumps computes come out the
same on `engine` as on the reference (`jumpsExact`), and every function with a domain
have an argument inside it there too, unless the report lists the issue (`engineIssues`)?
A site whose columns have no errors here (`colEps` gives none) passes only without a
function that jumps. -/
def valuesExact (es : List EngineProfile) (engine : String) (schemas : Write.Schemas) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  (valueSites es engine schemas cat A F T r).all fun (xs, kinds, env, cs, held, i) =>
    let exact (y : Expr) : Bool :=
      cs.any fun cs => (exprEps es engine env cs y held).any (·.1 == 0)
    let eenv := engineEnv es engine cat A F T i
    -- The report's own description of the rows, with the size of a table (`Rel.mayIssues`), built
    -- only where the engine adds an issue.
    let report : Thunk (List AVal × List Fact) :=
      Thunk.mk fun _ => (i.aeval cat A F T true, i.facts cat F T)
    xs.all fun x =>
      (match cs with
        | some cs => jumpsExact es engine kinds env cs x held
        | none => !anyJump kinds x) &&
      -- An issue the engine's own operands add to those the report lists (#5204).
      match engineIssues (divRecip es engine) exact eenv eenv env none [] x with
      | [] => true
      | new =>
        -- An issue the report's description rules out isn't listed.
        let listed := x.mayIssues report.get.1 report.get.2
        new.all listed.contains

/-- How a report names the operation of a kept check. -/
def BinFn.opName : BinFn → String
  | .fadd => "add" | .fsub => "subtract" | .fmul => "multiply" | .fdiv | .fdivIeee => "divide"
  | .fpow => "power" | _ => "operation"

/-- The operations of `e` that keep their run-time check against `±∞` on the engine
(`Issue.infinite`, #5230). One on a double the engine rounds keeps it, unless `mayInfBin` finds no
overflow in the engine's operands, each between two finite doubles, or none in any operands (a
quotient by an integer). `senv` describes the engine's columns with the size of its sums and means
(`engineEnv` with `sized`), and an operand that is the reference's lies in the reference's range.
So a check is left out by a theorem alone (`meanSize`), and `overflowSlack`, which only refuses,
is not read here (ruling 532, R4). The reference proves the operation finite on its own operands,
and nothing else says the engine's value is one. -/
def engineKept (recip : Bool) (exact : Expr → Bool) (senv env : List AVal) :
    Expr → List (String × Expr)
  | .lit _ | .field _ => []
  -- `exp` is the one function of one argument that can make an infinity (`UnFn.mayInf`).
  | .un f a =>
    engineKept recip exact senv env a ++
      (if f == .fmath .exp && !exact a && !(f.mayInf (a.engineAbs recip senv)).isEmpty
        then [("exp", .un f a)] else [])
  | .bin f a b =>
    -- The operands' ranges are described only for an operation that can make an infinity: a
    -- comparison chain of thousands of terms would describe each subtree again at every node.
    engineKept recip exact senv env a ++ engineKept recip exact senv env b ++
      (if f.makesInf then
        let own (e : Expr) : AVal := if exact e then e.absD env [] else e.engineAbs recip senv
        let (oa, ob) := (own a, own b)
        if !(exact a && exact b) &&
            !((oa.finiteEnds && ob.finiteEnds && (Expr.mayInfBin f b oa ob).isEmpty) ||
              (Expr.mayInfBin f b AVal.top AVal.top).isEmpty)
          then [(BinFn.opName f, .bin f a b)] else []
      else [])
  | .ifThen c t e =>
    let own := (c.calls recip).isEmpty
    engineKept recip exact senv env c ++
      engineKept recip exact (if own then c.refine senv else senv) (c.refine env) t ++
      engineKept recip exact (if own then c.refineNeg senv else senv) (c.refineNeg env) e
  | .hof _ l b =>
    engineKept recip exact senv env l ++
      engineKept recip (fun _ => false) (AVal.top :: senv) (AVal.top :: env) b

/-- Does `e` hold an operation that can make an infinity, also in the body of a lambda? Only such
an operation keeps a check (`engineKept_nil`), so an expression without one needs no description
of its rows (`keptInput`), which costs a walk of the plan below for each engine (#6558). -/
def _root_.Substrait.Expr.mayKeep : Expr → Bool
  | .lit _ | .field _ => false
  | .un f a => f == .fmath .exp || a.mayKeep
  | .bin f a b => f.makesInf || a.mayKeep || b.mayKeep
  | .ifThen c t e => c.mayKeep || t.mayKeep || e.mayKeep
  | .hof _ l b => l.mayKeep || b.mayKeep

theorem engineKept_nil (recip : Bool) : ∀ (e : Expr) (exact : Expr → Bool) (senv env : List AVal),
    e.mayKeep = false → engineKept recip exact senv env e = []
  | .lit _, _, _, _, _ | .field _, _, _, _, _ => rfl
  | .un f a, exact, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp [engineKept, engineKept_nil recip a exact senv env h.2, h.1]
  | .bin f a b, exact, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp [engineKept, engineKept_nil recip a exact senv env h.1.2,
      engineKept_nil recip b exact senv env h.2, h.1.1]
  | .ifThen c t e, exact, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [engineKept, engineKept_nil recip c _ _ _ h.1.1, engineKept_nil recip t _ _ _ h.1.2,
      engineKept_nil recip e _ _ _ h.2, List.append_nil]
  | .hof _ l b, exact, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [engineKept, engineKept_nil recip l _ _ _ h.1, engineKept_nil recip b _ _ _ h.2,
      List.append_nil]

/-- What `engineKeptOver` reads of the rows of `i`, bound once for every expression of its node: the
reference's description, `inputEps` and the engine's description with the size of its sums and
means (`engineEnv`, `sized`). -/
def keptInput (es : List EngineProfile) (engine : String) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (i : Rel) :
    List AVal × Option (List AVal × List (Option (Rat × Bool)) × List Bool) × List AVal :=
  (i.aeval cat A F T, inputEps es engine cat A F T i, engineEnv es engine cat A F T i (sized := .size))

/-- The operations of an expression over the rows `input` tells of (`keptInput`) that keep their
check on `engine` (`engineKept`). -/
def engineKeptOver (es : List EngineProfile) (engine : String)
    (input : List AVal × Option (List AVal × List (Option (Rat × Bool)) × List Bool) × List AVal)
    (e : Expr) : List (String × Expr) :=
  let (env, own, senv) := input
  let exact (y : Expr) : Bool :=
    own.any fun (env, cs, held) => (exprEps es engine env cs y held).any (·.1 == 0)
  engineKept (divRecip es engine) exact senv env e

-- A mean without a row cap, of values from 0 to 1e300, times a constant. It keeps no check where
-- three times the bound stays finite, and keeps it where only the exact mean's product does. The
-- same for a mean of a mean, a mean plus another, and `exp` of a mean of values up to 200 or 400; a
-- divisor whose least size is not known keeps it, and so does `exp` of a sum without a row cap,
-- which has no finite ends.
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat 1e300)⟩, nk := some .float }
  let kept (r : Rel) (e : Expr) : List (List String) := builtinEngines.map fun ep =>
    (engineKeptOver builtinEngines ep.name (keptInput builtinEngines ep.name (fun _ => ⟨2, []⟩)
      (fun _ => [AVal.top, x]) (fun _ => []) WindowKeys.none r) e).map (·.1)
  let mean (r : Rel) : Rel := .aggregate r [.field 0] [{ fn := .avg, arg := .field 1 }]
  let a := mean (.read "t")
  let none' := builtinEngines.map fun _ => ([] : List String)
  let mul := builtinEngines.map fun _ => ["multiply"]
  kept a (.bin .fmul (.field 1) (flt 1e7)) == none' && kept a (.bin .fmul (.field 1) (flt 1e8)) == mul &&
    kept (mean a) (.bin .fmul (.field 1) (flt 1e7)) == none' &&
    kept (mean a) (.bin .fmul (.field 1) (flt 5e7)) == mul &&
    kept a (.bin .fmul (.bin .fadd (.field 1) (.field 1)) (flt 1e7)) == none' &&
    kept a (.bin .fmul (.bin .fadd (.field 1) (.field 1)) (flt 5e7)) == mul &&
    kept a (.bin .fdiv (flt 1) (.field 1)) == (builtinEngines.map fun _ => ["divide"]) &&
    kept (.aggregate (.read "t") [.field 0] [{ fn := .fsum, arg := .field 1 }])
      (.un (.fmath .exp) (.field 1)) == (builtinEngines.map fun _ => ["exp"]) &&
    -- `exp` is finite up to 709.
    [(200, []), (400, ["exp"])].all fun ((hi, ops) : Float × List String) =>
      let y : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat hi)⟩, nk := some .float }
      (builtinEngines.map fun ep => (engineKeptOver builtinEngines ep.name
        (keptInput builtinEngines ep.name (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, y]) (fun _ => [])
          WindowKeys.none a) (.un (.fmath .exp) (.field 1))).map (·.1)) ==
        builtinEngines.map fun _ => ops

/-- A check a run may stop on at a limit of its engine: its kind and its operation, as
`sverify._stops` names them. -/
abbrev Stop := String × String

/-- May a value described by `a` be a subnormal double, below `2⁻¹⁰²²` and not zero? -/
def mayBeSubnormal (a : AVal) : Bool :=
  match a.int with
  | some ⟨lo, hi⟩ =>
    let least := FloatCode.ofFloat 2.2250738585072014e-308
    !(lo.any (least ≤ ·) || hi.any (· ≤ -least) || (lo == some 0 && hi == some 0))
  | none => true

/-- The divisions of `e` whose divisor may be subnormal, where the engine divides by the divisor's
reciprocal (`divRecip`), which overflows there (ruling 578). A nonzero integer or decimal is at
least `10⁻³⁸` as a double. `own` describes the engine's operand under the columns `senv` and
`env`. -/
def subnormalDivisors (own : List AVal → List AVal → Expr → AVal) (calls : Expr → Bool)
    (senv env : List AVal) : Expr → List Stop
  | .lit _ | .field _ => []
  | .un _ a => subnormalDivisors own calls senv env a
  | .bin f a b =>
    subnormalDivisors own calls senv env a ++ subnormalDivisors own calls senv env b ++
      (match f, b with
        | .fdiv, .un .itof _ | .fdiv, .un (.dtof _) _ => []
        | .fdiv, _ | .fdivIeee, _ =>
          if mayBeSubnormal (own senv env b) then [("subnormal divisor", "divide")] else []
        | _, _ => [])
  | .ifThen c t e =>
    let (cs, ns) := if calls c then (senv, senv) else (c.refine senv, c.refineNeg senv)
    subnormalDivisors own calls senv env c ++ subnormalDivisors own calls cs (c.refine env) t ++
      subnormalDivisors own calls ns (c.refineNeg env) e
  | .hof _ l b =>
    subnormalDivisors own calls senv env l ++
      subnormalDivisors own calls (AVal.top :: senv) (AVal.top :: env) b

omit [Boxes.Ambient] in
/-- A division can make an infinity, so an expression without such an operation has no divisor
listed either. -/
theorem subnormalDivisors_nil (own : List AVal → List AVal → Expr → AVal) (calls : Expr → Bool) :
    ∀ (e : Expr) (senv env : List AVal), e.mayKeep = false →
      subnormalDivisors own calls senv env e = []
  | .lit _, _, _, _ | .field _, _, _, _ => rfl
  | .un _ a, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [subnormalDivisors, subnormalDivisors_nil own calls a senv env h.2]
  | .bin f a b, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [subnormalDivisors, subnormalDivisors_nil own calls a senv env h.1.2,
      subnormalDivisors_nil own calls b senv env h.2, List.nil_append]
    split <;> first | rfl | (exact absurd h.1.1 (by simp [BinFn.makesInf]))
  | .ifThen c t e, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [subnormalDivisors, subnormalDivisors_nil own calls c _ _ h.1.1,
      subnormalDivisors_nil own calls t _ _ h.1.2, subnormalDivisors_nil own calls e _ _ h.2,
      List.append_nil]
  | .hof _ l b, senv, env, h => by
    simp only [Expr.mayKeep, Bool.or_eq_false_iff] at h
    simp only [subnormalDivisors, subnormalDivisors_nil own calls l _ _ h.1,
      subnormalDivisors_nil own calls b _ _ h.2, List.append_nil]

/-- What stops the measure `m` over the rows of `r` on the engine `e`, where the reference has a
value (ruling 578):

* a partial sum, unless no summation order overflows (`Measure.finiteAnyOrder`). The report's own
  issue is another: the exact sum;
* a variance's or covariance's sums, whose result may be finite where they are not (no theorem
  rules that out). Schubert and Gertz's merge may make a NaN of them as well;
* a correlation's spreads;
* a continuous quantile's position past `10¹⁴` values, where the engine's own function with a guard
  (`quantile_guard`) takes the neighbours of a double position (`LINEAR`);
* a decimal sum's partial sums, past 128 bits.

`desc` describes the argument and `rows` bounds the input's rows. -/
def measureStops (e : EngineProfile) (m : Measure) (desc : Expr → AVal) (rows : Option Nat)
    (sumRows : Nat) : List Stop :=
  let statistic (op : String) : List Stop :=
    ("overflow to infinity", op) ::
      if (e.table.allows (statGroup m) "stat_algo" []).contains "SCHUBERT_GERTZ"
      then [("variance computed as NaN", op)] else []
  match m.fn with
  | .avg => if m.finiteAnyOrder desc rows then [] else [("overflow to infinity", "avg")]
  | .fsum =>
    if m.finiteAnyOrder desc rows then [] else [("overflow to infinity", "sum")]
  | .var _ _ => statistic "variance"
  | .cov _ => statistic "covariance"
  | .corr => [("overflow to infinity", "corr")]
  -- The position of a fraction `k / 2ⁿ` is exact.
  | .quantile true num scale =>
    let position := (e.table.allows "agg.quant" "quantile_interp" []).contains "LINEAR" &&
      (e.obs.row? "agg.quant" "quantile_interp").any (·.shim == some "quantile_guard")
    if !position || num % 5 ^ scale == 0 || rows.any (· ≤ 10 ^ 14) then []
    else [("quantile count beyond 10^14", "quantile_cont")]
  | .sum =>
    match (desc m.arg).int with
    | none => []
    | some ⟨some lo, some hi⟩ =>
      if max lo.natAbs hi.natAbs * sumRows < 2 ^ 127 then [] else [("SUM overflow", "decimal sum")]
    | some _ => if (desc m.arg).kindOnly .int then [] else [("SUM overflow", "decimal sum")]
  | _ => []

/-- Does `engine` give a position in a list in 32 bits, a later one as a negative number
(duckdb-list-position-32-bits)? The engine that orders two lists by the position of their first
difference does (`list_lt`). -/
def countsIn32Bits (es : List EngineProfile) (engine : String) : Bool :=
  (engineNamed? es engine).any fun e =>
    (e.obs.row? "list.order" "list_null_order").any (·.shim == some "list_lt")

/-- The positions of `e` that may pass `2³¹ − 1` (#6245, ruling 623): `list_position`'s, and that of
the first difference of two lists, which is at most the shorter one's length. The writer orders two
lists where one operand is of a list's kind (`Write.writeExpr`). `env` and `cols` describe the
columns. -/
def listStops (env : List AVal) (cols : List Write.WKind) : Expr → List Stop
  | .lit _ | .field _ => []
  | .un _ a => listStops env cols a
  | .bin f a b =>
    let long (e : Expr) : Bool := !(e.absD env []).card.hi.any (· < 2 ^ 31)
    let ordered : List Stop :=
      if [a, b].any (Write.wkind cols · matches .list _) && long a && long b
      then [("list position beyond 2^31 - 1", "list order")] else []
    let searched : List Stop :=
      if long a then [("list position beyond 2^31 - 1", "list_position")] else []
    listStops env cols a ++ listStops env cols b ++
      match f with
      | .listFn .position => searched
      | .lt | .greatest | .least => ordered
      | _ => []
  | .ifThen c t e =>
    listStops env cols c ++ listStops (c.refine env) cols t ++ listStops (c.refineNeg env) cols e
  | .hof _ l b =>
    let elem := match Write.wkind cols l with | .list k => k | _ => .other
    listStops env cols l ++ listStops (AVal.top :: env) (elem :: cols) b

/-- The checks a run of `r` on `engine` may stop on although the reference has a value there and
that is at a limit of the engine (ruling 578): each operation that keeps its check against `±∞`
(`engineKept`), whether the marks leave it out or not (#5425), unless the report lists it (`listed`),
each divisor that may be subnormal where the engine divides by its reciprocal, each position in a
list where the engine counts in 32 bits (`listStops`), and each measure's own (`measureStops`). -/
def engineStops (es : List EngineProfile) (engine : String) (schemas : Write.Schemas)
    (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (caps : String → Option Nat) (listed : Issue × Expr → Bool) : Rel → List Stop
  | .read _ | .values _ _ => []
  | .filter r c => at' r [c] ++ engineStops es engine schemas cat A F T caps listed r
  | .project r xs => at' r xs ++ engineStops es engine schemas cat A F T caps listed r
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ =>
    engineStops es engine schemas cat A F T caps listed r
  | .window r _ _ fns =>
    lists r ((WinFn.aggs fns).flatMap Measure.exprs) ++ measures r (WinFn.aggs fns) ++
      engineStops es engine schemas cat A F T caps listed r
  | .cross a b | .unionAll a b =>
    engineStops es engine schemas cat A F T caps listed a ++
      engineStops es engine schemas cat A F T caps listed b
  | .join a b _ c | .semi a b _ c =>
    at' (Rel.cross a b) [c] ++ engineStops es engine schemas cat A F T caps listed a ++
      engineStops es engine schemas cat A F T caps listed b
  | .aggregate r gs ms =>
    at' r (gs ++ ms.flatMap Measure.exprs) ++ measures r ms ++
      engineStops es engine schemas cat A F T caps listed r
where
  /-- The stops of the expressions `xs` over the rows of `r`. -/
  at' (r : Rel) (xs : List Expr) : List Stop := doubles r xs ++ lists r xs
  /-- The stops of their positions in lists. -/
  lists (r : Rel) (xs : List Expr) : List Stop :=
    -- `subExprs` follows no lambda.
    if !countsIn32Bits es engine || xs.all fun x => (subExprs x).all fun
      | .bin (.listFn .position) _ _ | .bin .lt _ _ | .bin .greatest _ _ | .bin .least _ _
      | .hof _ _ _ => false
      | _ => true then [] else
    let cols := Write.relKinds schemas cat r
    let env := r.aeval cat A F T
    let nulls := r.nullFill cat fun r => (Write.relKinds schemas cat r).map Write.WKind.toKind
    xs.flatMap fun x => listStops env cols (x.fillWith nulls)
  /-- The stops of their operations on doubles. -/
  doubles (r : Rel) (xs : List Expr) : List Stop :=
    -- Most expressions hold no operation on doubles, and their rows need no description
    -- (`engineKept_nil`, `subnormalDivisors_nil`).
    let xs := xs.filter (·.mayKeep)
    if xs.isEmpty then [] else
    let input := keptInput es engine cat A F T r
    let recip := divRecip es engine
    let (env, own, senv) := input
    let exact (y : Expr) : Bool :=
      own.any fun (env, cs, held) => (exprEps es engine env cs y held).any (·.1 == 0)
    xs.flatMap fun x =>
      ((engineKeptOver es engine input x).filterMap fun (op, e) =>
        if listed (.infinite, e) then none else some ("overflow to infinity", op)) ++
      if recip then subnormalDivisors
        (fun senv env e => if exact e then e.absD env [] else e.engineAbs recip senv)
        (fun c => !(c.calls recip).isEmpty) senv env x
      else []
  /-- The stops of the measures `ms` over the rows of `r`. -/
  measures (r : Rel) (ms : List Measure) : List Stop :=
    if ms.all fun m => match m.fn with
      | .avg | .fsum | .var _ _ | .cov _ | .corr | .quantile .. | .sum => false
      | _ => true then [] else
    let env := r.aeval cat A F T true
    let fs := r.facts cat F T
    let capped := r.capReads caps
    (engineNamed? es engine).elim [] fun e =>
      ms.flatMap fun m => measureStops e m (·.absD env fs) capped.maxRows capped.sumRows

/-- Does an operation whose check the marks `m` of `r` leave out keep it on `engine`
(`engineKept`)? Then its run reads marks of its own (`uncheckedOnJson`). -/
def keepsMarked (es : List EngineProfile) (engine : String) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) : Rel → Marks → Bool
  | .read _, _ | .values _ _, _ => false
  | .filter r c, m => slots r m [(0, c)] || keepsMarked es engine cat A F T r (m.input 0)
  | .project r xs, m =>
    slots r m (xs.mapIdx fun i x => (i, x)) || keepsMarked es engine cat A F T r (m.input 0)
  | .emit r _, m | .fetch r _ _, m | .orderBy r _, m | .distinct r, m | .unnest r _, m
  | .window r _ _ _, m => keepsMarked es engine cat A F T r (m.input 0)
  | .cross a b, m | .unionAll a b, m =>
    keepsMarked es engine cat A F T a (m.input 0) || keepsMarked es engine cat A F T b (m.input 1)
  | .join a b _ c, m | .semi a b _ c, m =>
    slots (Rel.cross a b) m [(0, c)] || keepsMarked es engine cat A F T a (m.input 0) ||
      keepsMarked es engine cat A F T b (m.input 1)
  | .aggregate r gs ms, m =>
    slots r m ((gs ++ ms.flatMap Measure.exprs).map (0, ·)) ||
      keepsMarked es engine cat A F T r (m.input 0)
where
  /-- Whether one of the expressions `xs` over the rows of `r`, each at its slot, does. -/
  slots (r : Rel) (m : Marks) (xs : List (Nat × Expr)) : Bool :=
    let marked := xs.filter fun (i, x) => x.mayKeep && m.slots.contains i
    if marked.isEmpty then false else
      let input := keptInput es engine cat A F T r
      marked.any fun (_, x) => !(engineKeptOver es engine input x).isEmpty

/-- `"unchecked_on"` of the root `r`: for each of `engines`, judged among the profiles beside its
name, the checks its run may stop on at a limit of the engine (`"kept"`, `engineStops` and those of
its lowering, `ownStops`: `ExactKind.stops`), each by its kind and operation, and,
where it keeps one the reference leaves out (`Rel.marks`, with `ok`
taking it out), its `"marks"` as `Rel.marksJson` (#5230, rulings 521 T1 and 578). An engine without
either is left out. Only an engine with a marks theorem runs with marks (`EngineClaims.marks`, the
flag), and the others write every check. -/
def uncheckedOnJson (engines : List (String × List EngineProfile × Bool × (Rel → List Stop)))
    (schemas : Write.Schemas)
    (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys)
    (caps : String → Option Nat) (r : Rel) : Json :=
  let base := r.marks cat A F T caps false
  let issues : Thunk (List (Issue × Expr)) :=
    Thunk.mk fun _ => (r.capReads caps).mayIssues cat A F T false
  Json.mkObj <| engines.filterMap fun (engine, es, reads, ownStops) =>
    let listed (q : Issue × Expr) : Bool := issues.get.contains q
    let stops := (engineStops es engine schemas cat A F T caps listed r ++ ownStops r).eraseDups
    let own : Rel → Expr → Bool := fun i =>
      let input := Thunk.mk fun _ => keptInput es engine cat A F T i
      fun x => !x.mayKeep || (engineKeptOver es engine input.get x).isEmpty
    let marks := if reads && keepsMarked es engine cat A F T r base
      then [("marks", r.marksJson (r.marks cat A F T caps false own))] else []
    if stops.isEmpty && marks.isEmpty then none else
      some (engine, Json.mkObj (marks ++
        [("kept", Json.arr (stops.toArray.map fun (kind, op) =>
          Json.mkObj [("kind", Json.str kind), ("operation", Json.str op)]))]))

-- The mean of values up to 1e300 and a division by a column: which engine stops on what.
#guard letI := Boxes.Ambient.none
  let v (lo hi : Float) : AVal :=
    { int := some ⟨some (FloatCode.ofFloat lo), some (FloatCode.ofFloat hi)⟩, nk := some .float }
  let schemas : Write.Schemas := { lookup := fun _ _ => .null }
  let stops (cols : List AVal) (caps : Option Nat) (r : Rel) : List (String × List Stop) :=
    withOutside.map fun ep => (ep.name, engineStops withOutside ep.name schemas
      (fun _ => ⟨2, []⟩) (fun _ => cols) (fun _ => []) WindowKeys.none (fun _ => caps)
      (fun _ => false) r)
  let every (ss : List Stop) := withOutside.map fun ep => (ep.name, ss)
  let mean : Rel := .aggregate (.read "t") [] [{ fn := .avg, arg := .field 0 }]
  let variance : Rel := .aggregate (.read "t") [] [{ fn := .var false true, arg := .field 0 }]
  let median : Rel := .aggregate (.read "t") [] [{ fn := .quantile true 3 1, arg := .field 0 }]
  let quotient : Rel := .project (.read "t") [.bin .fdiv (.field 0) (.field 1)]
  let tiny := ("subnormal divisor", "divide")
  stops [v 0 1e300, v 0 1] none mean == every [("overflow to infinity", "avg")] &&
    stops [v 0 1e300, v 0 1] (some 1000) mean == every [] &&
    stops [v 0 1e150, v 0 1] none variance == withOutside.map (fun ep =>
      (ep.name, ("overflow to infinity", "variance") ::
        if ep.name == "polars" || ep.name == "outside" then [("variance computed as NaN", "variance")] else [])) &&
    ((stops [v 0 1, v 0 1] none median).filter (!·.2.isEmpty)).map (·.1) == ["duckdb"] &&
    stops [v 0 1, v 1 2] none quotient == every [] &&
    ((stops [v 0 1, v 0 2] none quotient).filter (·.2.contains tiny)).map (·.1) == ["outside"] &&
    -- In a lambda over a list of doubles, each alone and beside a product that can't overflow.
    [[], [.bin .fmul (.field 1) (.field 1)]].all fun (beside : List Expr) =>
      let mapped (body : Expr) := stops [AVal.top, v 0 1] none
        (.project (.read "t") (.hof .transform (.field 0) body :: beside))
      let infinite (op : String) := ("overflow to infinity", op)
      mapped (.bin .fmul (.field 0) (flt 2)) == every [infinite "multiply"] &&
        mapped (.un (.fmath .exp) (.field 0)) == every [infinite "exp"] &&
        mapped (.bin .fdiv (flt 1) (.field 0)) == withOutside.map (fun ep =>
          (ep.name, infinite "divide" :: if ep.name == "outside" then [tiny] else [])) &&
        mapped (.un .isNull (.field 0)) == every []

/-- Does the plan call a function with a domain whose argument is neither the reference's on
`engine` nor a measure's own column (`ownCols`)? What `engineIssues` says of such an argument
rests on the steps of `engineAbs`, not on the measure's theorems alone, so a route it accepts
is tested there (ruling 521, amendments J and K). -/
def domainsByRule (es : List EngineProfile) (engine : String) (schemas : Write.Schemas)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (r : Rel) :
    Bool :=
  (valueSites es engine schemas cat A F T r).any fun (xs, _, env, cs, held, i) =>
    let own := ownCols es engine cat A F T i
    let byRule (y : Expr) : Bool :=
      !(cs.any fun cs => (exprEps es engine env cs y held).any (·.1 == 0)) &&
        !(match y with | .field k => own.getD k false | _ => false)
    xs.any fun x => (subExprs x).any fun
      | .un f a => UnFn.onDouble f == .partialIn && byRule a
      | .bin f a b => BinFn.onDouble f == .partialIn && (byRule a || byRule b)
      | _ => false

/-- Does a value of the plan floor a quotient that `engine` divides through the divisor's
reciprocal (`reciprocal`), where `jumpsExact` fails? Polars's `%` and `//` of doubles floor
`x / y` (polars-double-modulus), and the floor jumps by one between the kernels: the
cause the refusal names (ruling 441). -/
def floorsReciprocal (es : List EngineProfile) (engine : String) (schemas : Write.Schemas)
    (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (r : Rel) :
    Bool :=
  (valueSites es engine schemas cat A F T r).any fun (xs, kinds, env, cs, held, _) =>
    xs.any fun x => !(cs.any fun cs => jumpsExact es engine kinds env cs x held) &&
      (subExprs x).any fun
        | .un .ffloor (.bin .fdiv _ b) | .un .ffloor (.bin .fdivIeee _ b) =>
          reciprocal es engine held b
        | _ => false

/-- Is `s` a string or a key of the JSON? -/
partial def holdsString (s : String) : Json → Bool
  | .str t => t == s
  | .arr a => a.any (holdsString s)
  | .obj kvs => kvs.any fun k v => k == s || holdsString s v
  | _ => false

/-- Does the plan read or write a single-precision column? Polars sums
`Float32` in single precision (polars-sum-float-streaming), which no bound here covers. -/
def hasFp32 (tj : Json) : Bool := holdsString "fp32" tj

#guard
  let col (type : Json) : Json := Json.mkObj [("types", Json.arr #[Json.mkObj [("i64", .null)], type])]
  hasFp32 (col (Json.mkObj [("fp32", .null)])) && hasFp32 (col "fp32") &&
    !hasFp32 (col (Json.mkObj [("fp64", .null)])) && !hasFp32 (col "an fp32")

/-- What `"epsilon"` says of a double `SUM` of exact values with no row cap,
grouped by exact keys, on engines whose orders `StdModel.Summed` covers
(#929): each group's sum is within `(γₙ + u) · Σ(|xᵢ| + 2⁻¹⁰²²)` of the
reference's, from its own `n ≤ 2³²` values (`StdModel.epsilon_group`); an
`AVG` within `(γₙ + 4u)` of that over `n` (`StdModel.epsilon_group_avg`). No
number bounds every group, so a stated tolerance is not met by it; the plan's
bound is. -/
def perGroupJson (avg : Bool) : Json := Json.mkObj [("abs", Json.null),
  ("per_group", toJson (if avg then "(γₙ + 4u) · Σ(|xᵢ| + 2⁻¹⁰²²) / n, n ≤ 2³² the group's values"
    else "(γₙ + u) · Σ(|xᵢ| + 2⁻¹⁰²²), n ≤ 2³² the group's values")),
  ("theorem", toJson (if avg then "FloatBounds.StdModel.epsilon_group_avg"
    else "FloatBounds.StdModel.epsilon_group")),
  ("proved", Json.mkObj [("abs", toJson false), ("per_group", toJson true)])]

/-- A computed bound as JSON, rounded up (`ExactBound.toJsonUp`). -/
def epsJson (e : Rat) : Json := toJsonUp e

/-- What `epsilonByEngine`, `rowsExactByEngine`, `marginChecksJson`,
`epsilon` and `depends` start from: whether a request's transformation reads or writes a
single-precision column (`fp32`), its plan, the tables'
arities (`cat`), each table's columns and facts under its preconditions (`A`,
`F`), the row caps, the plan with its reads capped (`root`) and the window
keys (`T`). -/
structure Inputs where
  fp32 : Bool
  plan : Plan
  cat : Catalog
  A : String → List AVal
  F : String → List Fact
  caps : String → Option Nat
  root : Rel
  T : WindowKeys

/-- A request's `Inputs`, from its transformation `plan` and precondition plans `reqs`. Each
table's columns and facts are computed once, as data: the analyses read them
at every read of every engine's pass, and computed there each read would parse
the table's schema again. -/
def Inputs.of (input : Json) (plan : Plan) (reqs : List Plan) : Inputs :=
  let tj := (input.getObjVal? "transform").toOption.getD .null
  let tables : Tables := (plan :: reqs).flatMap (·.tables)
  let cat := tablesCatalog tables
  let schemas : String → List AVal := fun t => match tables.lookup t with
    | some (_, s) => schemaEnv s
    | none => []
  let pre : List (String × List Expr) := reqs.filterMap (·.root.colExprs cat)
  let preOf (t : String) : List Expr := (pre.filter (·.1 == t)).flatMap (·.2)
  let byTable := (tables.map (·.1) |>.eraseDups).map fun t =>
    (t, tableEnv (schemas t) (preOf t), (preOf t).flatMap Expr.factsOf)
  let A : String → List AVal := fun t => match byTable.find? (·.1 == t) with
    | some (_, a, _) => a
    | none => tableEnv (schemas t) (preOf t)
  let F : String → List Fact := fun t => match byTable.find? (·.1 == t) with
    | some (_, _, f) => f
    | none => (preOf t).flatMap Expr.factsOf
  let caps := rowCaps ((input.getObjVal? "max_rows").toOption.getD (.obj {}))
  let root := plan.root.capReads caps
  let T := Rel.keyedWindows cat A F { keys := fun _ => [] }
  ⟨hasFp32 tj, plan, cat, A, F, caps, root, T⟩

/-- A `--contract` request as every pass reads it, parsed once (#2821): the
request (`ContractCheck.parse`) and its `Inputs`, none without a
transformation. The request's JSON repeats a table's schema at each read, so
parsing it again in each pass cost as much as most passes' work. -/
structure Parsed where
  R : Request
  I? : Option Inputs

def Parsed.of (R : Request) : Parsed :=
  ⟨R, R.transform.map fun plan => Inputs.of R.input plan R.requires⟩

/-- `es`, with `own` dividing doubles by its own operator: where its row of `fp.div` `rounding` has a
shim, the row says instead that a quotient is within the plan's bound. -/
def ownDivisionOf (own : String) (es : List EngineProfile) : List EngineProfile :=
  es.map fun ep => if ep.name != own then ep else
    { ep with obs := ep.obs.map fun (g, o, row) =>
        (g, o, if g == some "fp.div" && o == "rounding" && row.shim.isSome
          then { row with cls := .approx, q := { floats := .within "plan" }, shim := none, shimText := "" }
          else row) }

#guard !divRecip builtinEngines "polars" && divRecip (ownDivisionOf "polars" builtinEngines) "polars"
#guard ((ownDivisionOf "polars" builtinEngines).filterMap fun ep =>
  (ep.obs.row? "fp.div" "rounding").bind fun r =>
    if r.cls == .approx && r.wf && r.rerun.isSome then some ep.name else none) == ["polars"]
#guard ["duckdb", "spark"].all fun own =>
  ["duckdb", "polars", "spark"].all fun e => !divRecip (ownDivisionOf own builtinEngines) e

/-- `es`, read as the request asks. Where it names an engine's own semantics (`"profile"`), the
report speaks of the engine's own `%` and `//` too, whose floor of a quotient by one value may be one
lower than the written form's (polars-double-modulus), so they keep the reciprocal's bound and their
refusal (ruling 673, R3). `//` is a floor of a quotient in the plan, so a plain quotient keeps the
bound with it. -/
def Parsed.ownDivision (P : Parsed) (es : List EngineProfile) : List EngineProfile :=
  match (P.R.input.getObjValAs? String "profile").toOption with
  | some own => ownDivisionOf own es
  | none => es

/-- `"epsilon_by_engine"` of a `--contract` request: per engine and double
output column, how far the engine's value may be from one the reference
allows, `{"abs": …, "rel"?: …, "proved": {"abs": …, "rel"?: …}}` (`null`:
not bounded). `rel` is `abs` over the least magnitude the reference's value
may have, where its range leaves out zero: a difference of nearly equal
values loses it, as cancellation loses relative accuracy. -/
def epsilonByEngine (es : List EngineProfile) (P : Parsed) : Except String Json := do
  let some ⟨fp32, plan, cat, A, F, _, root, T⟩ := P.I? | return Json.mkObj []
  let kinds := (Write.relKinds (Write.planSchemas plan) cat plan.root).map Write.WKind.toKind
  let names := if plan.names.length == kinds.length then plan.names
    else (List.range kinds.length).map (s!"#{·}")
  -- The least magnitude of each column, for the relative bound.
  let mins : List (Option Rat) := (root.aeval cat A F T).map fun a => do
    guard a.intsOnly
    let b ← a.int
    let (l, h) := (FloatCode.scaled (← b.lo), FloatCode.scaled (← b.hi))
    if 0 < l then some (unscale l.natAbs)
    else if h < 0 then some (unscale h.natAbs) else none
  return Json.mkObj <| (es.map (·.name)).map fun engine =>
    let cols := colEps es engine cat A F T root
    (engine, Json.mkObj <| ((names.zip kinds).zipIdx.filter (·.1.2 == .float)).map
      fun ((name, _), i) => match cols.bind (·.getD i none) with
        | some (e, p) =>
          let p := p && !fp32
          -- Relative to the reference's value, at least `m` in magnitude: a value
          -- near zero (cancellation) has no relative bound.
          match mins.getD i none with
          | some m => (name, Json.mkObj [("abs", epsJson e), ("rel", epsJson (e / m)),
              ("proved", Json.mkObj [("abs", toJson p), ("rel", toJson p)])])
          | none => (name, Json.mkObj [("abs", epsJson e),
              ("proved", Json.mkObj [("abs", toJson p)])])
        | none => (name, Json.mkObj [("abs", Json.null),
            ("proved", Json.mkObj [("abs", toJson false)])]))

/-! ### Computed doubles, for an engine without a profile (ruling 456, amendment A)

Nothing says how such an engine rounds, so each double it computes may differ from the
reference's: the result of any function that takes or gives a double. A stored double and a
literal aren't computed, and neither is one that a function returns unchanged. -/

/-- Does the function return a part of its argument as it is? -/
def UnFn.returnsPart : UnFn → Bool
  | .structField _ | .listElement _ | .flatten | .cardinality => true
  | _ => false

/-- Does the function return an argument as it is, or hold both? -/
def BinFn.returnsArg : BinFn → Bool
  | .greatest | .least | .pair | .listFn _ => true
  | _ => false

/-- May the value of `e` depend on a computed double, over columns of the kinds `ks`, of which
`cs` says which may? A comparison of stored doubles computes none, nor does a literal, whose
casts the parser folds. Whether a value is NULL depends on none by itself, but a comparison inside
may (`jumpsComputed`), so a decision asks `decidesComputed`. -/
def computes (ks : List Kind) (cs : List Bool) : Expr → Bool
  | .lit _ | .un .isNull _ | .un (.raise _) _ => false
  | .field i => cs.getD i true
  | e@(.un f a) => computes ks cs a ||
      (!UnFn.returnsPart f && (holdsDouble ks a || holdsDouble ks e))
  | e@(.bin f a b) => computes ks cs a || computes ks cs b ||
      (!BinFn.returnsArg f && f.compared == .no &&
        (holdsDouble ks a || holdsDouble ks b || holdsDouble ks e))
  | .ifThen c t f => computes ks cs c || computes ks cs t || computes ks cs f
  | .hof _ l b => computes ks cs l || computes (elemKind (l.kind ks) :: ks) (false :: cs) b

/-- Does a function in `e` jump (`jumps`) in a computed double (`computes`)? -/
def jumpsComputed (ks : List Kind) (cs : List Bool) : Expr → Bool
  | .lit _ | .field _ => false
  | e@(.un _ a) => (jumps ks e && computes ks cs a) || jumpsComputed ks cs a
  | e@(.bin _ a b) => (jumps ks e && (computes ks cs a || computes ks cs b)) ||
      jumpsComputed ks cs a || jumpsComputed ks cs b
  | .ifThen c t f => jumpsComputed ks cs c || jumpsComputed ks cs t || jumpsComputed ks cs f
  | .hof _ l b => jumpsComputed ks cs l ||
      jumpsComputed (elemKind (l.kind ks) :: ks) (computes ks cs l :: cs) b

/-- Does a decision that reads `e` read a computed double: in its value, or in what a function in
it jumps in, as in `NULLIF(x * 0.1, 1) IS NULL`? -/
def decidesComputed (ks : List Kind) (cs : List Bool) (e : Expr) : Bool :=
  computes ks cs e || jumpsComputed ks cs e

/-- `computes` of a measure. `COUNT` reads no value, and the least, the greatest and a picked
value are among the argument's. -/
def _root_.Substrait.Measure.computes (ks : List Kind) (cs : List Bool) (m : Measure) : Bool :=
  match m.fn with
  | .count => false
  | .min | .max | .pick _ | .collect => Epsilon.computes ks cs m.arg
  | _ => Epsilon.computes ks cs m.arg || holdsDouble ks m.arg || (m.kind ks).mayDouble

/-- `computes` of a window function: a position in the order is no double, a share of the rows
is. -/
def _root_.Substrait.WinFn.computes (ks : List Kind) (cs : List Bool) : WinFn → Bool
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ => false
  | .percentRank _ | .cumeDist _ => true
  | .lag c _ _ | .lead c _ _ | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ =>
    cs.getD c true
  | .agg m _ _ => m.computes ks cs

/-- Which columns of the plan may depend on a computed double, and whether a decision reads one:
a filter, a sort key, `DISTINCT`, a window's key, a join's condition or a group's key, what a
measure decides by (`Measure.decides`), or a function that jumps in one. -/
def computed (schemas : Write.Schemas) (cat : Catalog) : Rel → List Bool × Bool
  | r@(.read _) | r@(.values _ _) => (List.replicate (r.arity cat) false, false)
  | .filter r c =>
    let (cs, d) := computed schemas cat r
    (cs, d || decidesComputed (kinds r) cs c)
  | .project r es =>
    let (cs, d) := computed schemas cat r
    let ks := kinds r
    (cs ++ es.map (computes ks cs), d || es.any (jumpsComputed ks cs))
  | .emit r m =>
    let (cs, d) := computed schemas cat r
    (m.map (cs.getD · true), d)
  | .fetch r _ _ | .unnest r _ => computed schemas cat r
  | .orderBy r keys =>
    let (cs, d) := computed schemas cat r
    (cs, d || keys.any fun k => cs.getD k.col true)
  | .distinct r =>
    let (cs, d) := computed schemas cat r
    (cs, d || cs.any id)
  | .cross a b =>
    let (as, d) := computed schemas cat a
    let (bs, e) := computed schemas cat b
    (as ++ bs, d || e)
  | .unionAll a b =>
    let (as, d) := computed schemas cat a
    let (bs, e) := computed schemas cat b
    (List.zipWith (· || ·) as bs, d || e)
  | .join a b _ on =>
    let (as, d) := computed schemas cat a
    let (bs, e) := computed schemas cat b
    (as ++ bs, d || e || decidesComputed (kinds a ++ kinds b) (as ++ bs) on)
  | .semi a b _ on =>
    let (as, d) := computed schemas cat a
    let (bs, e) := computed schemas cat b
    (as, d || e || decidesComputed (kinds a ++ kinds b) (as ++ bs) on)
  | .window r part sort fns =>
    let (cs, d) := computed schemas cat r
    let ks := kinds r
    let args := fns.filterMap fun
      | .agg m _ _ => some m.arg
      | _ => none
    (cs ++ fns.map (·.computes ks cs),
      d || (windowDecides part sort fns).any (decidesComputed ks cs) || args.any (jumpsComputed ks cs))
  | .aggregate r gs ms =>
    let (cs, d) := computed schemas cat r
    let ks := kinds r
    (gs.map (computes ks cs) ++ ms.map (·.computes ks cs),
      d || (gs ++ ms.flatMap Measure.decides).any (decidesComputed ks cs) ||
        ms.any fun m => jumpsComputed ks cs m.arg)
where
  kinds (r : Rel) : List Kind := (Write.relKinds schemas cat r).map Write.WKind.toKind

-- Over a stored double: a comparison, `IS NULL` and `GREATEST` compute none; each operator, a root,
-- a cast and a function in a lambda does.
#guard letI := Boxes.Ambient.none
  let c := computes [.float, .int, .list .float] [false, false, false]
  let x : Expr := .field 0
  let one : Expr := .lit (.float FloatCode.one)
  [x, one, .bin .lt x one, .un .isNull x,
    .bin .greatest x one, .bin .add (.field 1) (.field 1),
    .hof .filter (.field 2) (.bin .lt (.field 0) one)].all (!c ·) &&
  [.bin .fadd x one, .bin .fsub x one, .bin .fmul x one, .bin .fdiv x one, .un (.fmath .sqrt) x,
    .un .fneg x, .un .itof (.field 1), .un .ftoi x, .bin .lt (.bin .fmul x one) one,
    .hof .transform (.field 2) (.bin .fmul (.field 0) one)].all c

-- `x * 1 IS NULL` reads no computed value; `NULLIF(x * 1, 1) IS NULL` compares one.
#guard letI := Boxes.Ambient.none
  let d (e : Expr) := decidesComputed [.float] [false] (.un .isNull e)
  let one : Expr := .lit (.float FloatCode.one)
  let y : Expr := .bin .fmul (.field 0) one
  !d y && d (.ifThen (.bin .eq y one) (.lit .null) y)

/-- `rowsExact` and `valuesExact` of the parsed plan on `engine`, one of `es`; one without a
profile is asked `computedOn`. True without a plan. -/
def rowsExactOn (es : List EngineProfile) (P : Parsed) (engine : String) : Bool :=
  match P.I? with
  | some ⟨_, plan, cat, A, F, _, root, T⟩ =>
    let w := plan.filled root
    rowsExact es engine cat A F T root &&
      valuesExact es engine (Write.planSchemas w) cat A F T w.root
  | none => true

/-- `"rows_exact"` of a `--contract` request: per engine, whether the plan
keeps the same rows and groups under each column's `ε` (`rowsExact`), and
computes the same values where a function jumps (`valuesExact`, ruling 275).
Where it may not, a route needs a shim or a precondition on the threshold. -/
def rowsExactByEngine (es : List EngineProfile) (P : Parsed) : Except String Json := do
  let some _ := P.I? | return Json.mkObj []
  return Json.mkObj <| es.map fun e => (e.name, toJson (rowsExactOn es P e.name))

/-- `domainsByRule` of the parsed plan; false without one. -/
def domainsByRuleOn (es : List EngineProfile) (P : Parsed) (engine : String) : Bool :=
  match P.I? with
  | some ⟨_, plan, cat, A, F, _, root, T⟩ =>
    domainsByRule es engine (Write.planSchemas plan) cat A F T root
  | none => false

/-- Whether a value of the plan floors a quotient `engine` divides through the reciprocal
(`floorsReciprocal`): the cause `Realize` names where `rowsExactByEngine` fails (ruling
441). -/
def floorsReciprocalOn (es : List EngineProfile) (P : Parsed) (engine : String) : Option Bool := do
  let ⟨_, plan, cat, A, F, _, root, T⟩ ← P.I?
  let w := plan.filled root
  return floorsReciprocal es engine (Write.planSchemas w) cat A F T w.root

/-- `"margin_checks"` of a `--contract` request (#929): the margin check of
each threshold filter on a double `SUM` that no static bound decides, as a
plan of its own (`Rel.marginCheck`) in the written form, with the column it reads. `Report.run`
runs each on the engine before the plan and counts the groups it flags. -/
def marginChecksJson (es : List EngineProfile) (P : Parsed) : Except String Json := do
  let some ⟨_, plan, cat, A, F, caps, _, T⟩ := P.I? | return Json.arr #[]
  -- The filters no static bound decides on some engine, judged on the plan
  -- with its reads capped (`Rel.capReads`); the check reads the data as it is.
  let rec sites : Rel → List (Rel × MarginSite)
    | r@(.filter i c) =>
      let ic := i.capReads caps
      let static := es.all fun e => (colEps es e.name cat A F T ic).any fun cs =>
        exactP (exprEps es e.name (ic.aeval cat A F T) cs c (ic.polarsHeldOver cat))
      (if static then [] else (r.marginSite cat).toList.map (r, ·)) ++ sites i
    | .project i _ | .emit i _ | .fetch i _ _ | .window i .. | .orderBy i _ | .distinct i
    | .aggregate i _ _ | .unnest i _ => sites i
    | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => sites a ++ sites b
    | .read _ | .values _ _ => []
  return Json.arr <| (sites plan.root).toArray.map fun (node, site) =>
    let chk := site.check
    let j := site.col
    let t := site.thr
    -- The threshold, and the columns' names where the filter is the plan's output.
    let root := node == plan.root
    let tf : Option Float := if !t.evaluable then none else match t.eval [] with
      | .float code => some (FloatCode.toFloat code)
      | _ => none
    let col := if root then plan.names.getD j "the SUM" else "the SUM"
    let atT := match tf, t with
      | some f, _ => " " ++ fmtDouble f
      | none, .field k => if root then " " ++ plan.names.getD k "" else ""
      | _, _ => ""
    let what := if site.win then "row(s)" else "group(s)"
    let per := if site.win then "partition" else "group"
    -- A nest's bound has a weight for its count (`nestConditions`).
    let size := if site.nested then "weight" else "count"
    -- Per engine whose sums `StdModel.margin_check` covers: the facts behind
    -- its order, and the message of a run whose check flags `{k}` groups.
    let engines := (es.filter fun e => ordersProved [e] && (!site.win || windowSumsBounded [e])).map fun e =>
      let facts := e.obs.factsAt none "sum_order"
      let factsTxt := if facts.isEmpty then "its sum_order row" else ", ".intercalate facts
      (e.name, Json.mkObj [("facts", toJson facts), ("message", toJson (
        "{k} " ++ what ++ " have " ++ col ++ " within its bound of the threshold" ++ atT ++
        s!" (the bound per {per} from its {size} and Σ|x|), or " ++
        (if site.nested then "a weight above 2³²" else "more than 2³² values") ++
        s!", or hold an infinity or a NaN in the {per} or the threshold: " ++ e.name ++
        "'s SUM adds in an order of its own (" ++ factsTxt ++ "), so " ++ e.name ++
        " may keep other groups than the portable semantics there. A group with no values has a NULL " ++
        "sum, which the filter drops on every engine. Widen the threshold's margin, sum in " ++
        "DECIMAL, or verify with on_inferred=\"warn\" to keep them, the contract holding up " ++
        "to the bound"))])
    Json.mkObj <| Parse.Plan.writtenJson { plan with root := chk, names := ["flagged"] } ++
      [("column", if root then toJson (plan.names.getD j "") else Json.null),
      ("threshold", match tf with | some f => toJson f | none => Json.null),
      ("label", toJson (col ++ " is farther than its bound from the threshold" ++ atT ++
        (if site.win then " in every row, so the engine keeps the portable profile's rows"
        else " in every group with a value, so the engine keeps the portable profile's groups") ++
        s!" (the bound per {per} from its {size} and Σ|x|)")),
      ("conditions", toJson (if site.nested then nestConditions else marginConditions)),
      ("engines", Json.mkObj engines)]

/-- A path of child indices over `Rel` nodes (`Rel.asofSitesAt`) as a path in
the JSON `Write.writeRel` writes, from `relations[0].root.input`: the key of
each step (`input`, `left`, `right`, or `inputs` and an index), and none for
an `EMIT`, which `Write` puts on its input's `RelCommon`, nor for the
projection of an `EMIT` of a projection of an aggregate with decimal `AVG`s,
which `Write` writes as one aggregate node. -/
def _root_.Substrait.Rel.jsonPath : Rel → List Nat → List Json
  | _, [] => []
  | .emit p@(.project (.aggregate r gs ms) qs) m, 0 :: ps =>
    -- `Write` writes the three as one aggregate node where they hold decimal `AVG`s.
    match Write.decimalAvgsOf gs.length ms qs m, ps with
    | some _, 0 :: 0 :: ps' => "input" :: r.jsonPath ps'
    | some _, _ => []
    | none, _ => p.jsonPath ps
  | .emit r _, 0 :: ps => r.jsonPath ps
  | .filter r _, 0 :: ps | .project r _, 0 :: ps | .fetch r _ _, 0 :: ps
  | .orderBy r _, 0 :: ps | .distinct r, 0 :: ps | .aggregate r _ _, 0 :: ps
  | .unnest r _, 0 :: ps | .window r .., 0 :: ps => "input" :: r.jsonPath ps
  | .join a _ _ _, 0 :: ps | .cross a _, 0 :: ps | .semi a _ _ _, 0 :: ps => "left" :: a.jsonPath ps
  | .join _ b _ _, 1 :: ps | .cross _ b, 1 :: ps | .semi _ b _ _, 1 :: ps =>
    "right" :: b.jsonPath ps
  | .unionAll a _, 0 :: ps => "inputs" :: toJson 0 :: a.jsonPath ps
  | .unionAll _ b, 1 :: ps => "inputs" :: toJson 1 :: b.jsonPath ps
  | _, _ => []

/-- The as-of join sites `sites` of a plan that a builder writes
(`AsofSite.written`, rulings 162 A2 and 424), for an engine's writer: per
site, the path to its node (child indices from the root, 0 for an input or a
join's left side, 1 for the right; `json_path` the same in the written JSON,
`Rel.jsonPath`), its shape (`AsofForm`), the
keys as (left column, right column) pairs, `lon` and `ron` (the left columns
are the join's left input's, the right ones the right input's own), whether
it is a LEFT join, whether it has a tolerance (`AsofSite.tolerance`) and
whether it has the shape that keeps one row per left row (`left_exact`,
`AsofSite.left_exactly_one`), and whether a tolerance's native form is
proved for it (#3833): the builder's ranking (`ranked`, `AsofSite.ranked`)
with the bound and the `on` column numbers of one kind (`tolerance_kinded`,
`AsofSite.toleranceKinded`), in a plan whose every measure an order allows
(`closed`, `Rel.closedB`), which `Rel.tolerateSites_refines` covers only with
all three (#4265). A writer writes each as its engine's own as-of
join or refuses it; a site that is not `written` is the user's own range
join and is not listed. -/
def asofSitesJson (plan : Plan) (cat : Catalog) (sites : List (List Nat × AsofSite)) : Json :=
  Json.arr <| (sites.filter (·.2.written cat)).toArray.map fun (path, s) =>
    Json.mkObj [("path", toJson path), ("json_path", Json.arr (plan.root.jsonPath path).toArray),
      ("form", toJson s.form.name),
      ("keys", toJson (s.keys.map fun (l, r) => [l, r])), ("lon", toJson s.lon),
      ("ron", toJson s.ron), ("outer", toJson (s.type == .left)),
      ("tolerance", toJson (s.tolerance cat).isSome), ("left_exact", toJson (s.leftExact cat)),
      ("ranked", toJson (s.ranked cat)),
      ("tolerance_kinded", toJson (s.toleranceKinded cat plan.tableKinds)),
      ("closed", toJson plan.root.closedB)]

/-- `"asof_checks"` of a `--contract` request: `asofSitesJson` of its plan's
as-of joins, one per join, at its outermost node (`Rel.asofSites`). -/
def asofChecksJson (P : Parsed) : Except String Json := do
  let some ⟨_, plan, cat, _, _, _, _, _⟩ := P.I? | return Json.arr #[]
  return asofSitesJson plan cat (plan.root.asofSites cat)

/-- Where an output column comes from, as far as window aggregates of doubles
go (#1032): a window's double `SUM` or `AVG` over its input `r`, a value that
reads another window aggregate of doubles or one (no bound), or neither. -/
inductive WinSrc where
  | other
  | bounded (r : Rel) (m : Measure) (part : List Nat) (sort : List SortKey)
  /-- No bound, with what lifts it. -/
  | unbounded (why : String)

-- DuckDB, Polars and Spark each sum a window's own values (duckdb-window-sum-order,
-- polars-window-agg, spark-window-agg).
#guard windowSumsBounded builtinEngines
-- An engine that states nothing at these options has no bound that rests on them (#6327).
#guard letI := Boxes.Ambient.none
  builtinEngines.all fun e =>
  let silent := { e with table := { e.table with choices := [] }, sameLibm := [], elemUlps := [] }
  let env := [(Expr.lit (.float (FloatCode.ofInt 1))).absD [] []]
  let exp (e : EngineProfile) : Option Bool :=
    (exprEps [e] e.name env [some (0, true)] (.un (.fmath .exp) (.field 0))).map (·.2)
  !ordersProved [silent] && !windowSumsBounded [silent] && !treeSums silent && !sizedSums silent &&
    ["agg.var", "agg.stat"].all (fun g => (statsProvedOn g [silent]).isEmpty) &&
    exp e == some true && exp silent == none &&
    -- `rule_exp` allows one ulp on each side, so an engine further off has no bound.
    exp { silent with elemUlps := [("exp", 3.5)] } == none

-- The margin check covers a filter on a sum of doubles on each engine with a profile, and on no
-- other (ruling 456, #6881).
#guard letI := Boxes.Ambient.none
  let sums : Rel := .aggregate (.read "t") [.field 0] [{ fn := .fsum, arg := .field 1 }]
  let covers (engine : String) : Bool :=
    marginCovered builtinEngines engine (fun _ => ⟨2, []⟩)
      [(Expr.lit (.int 0)).absD [] [], (Expr.lit (.float (FloatCode.ofInt 1))).absD [] []]
      [some (0, true), none] sums (.bin .lt (Expr.dlit 1.0) (.field 1))
  builtinEngines.all (fun e => covers e.name) && !covers "outside"

/-- Why a window statistic of doubles, or a value computed from a window
aggregate of doubles, has no bound, and what lifts it. -/
def windowStatWhy : String := "a window statistic of doubles: no bound yet (#918)"
def derivedWhy : String := "computed from a window aggregate of doubles: no bound carries over"
def slidingWhy : String :=
  "a window sum on an engine whose window algorithm no fact bounds (window_sum_algo, #1032)"

def WinSrc.window : WinSrc → Bool
  | .other => false
  | _ => true

/-- Does a window function's value differ between engines? A double `SUM` or
`AVG` is within `measureEps` of the reference's, a statistical aggregate or
`QUANTILE_CONT` of doubles has no bound here, and a function that copies or
aggregates such a column has none either. -/
def winFnSrc (es : List EngineProfile) (r : Rel) (part : List Nat) (srcs : List WinSrc) : WinFn → WinSrc
  | .agg m sort _ =>
    if (ShardCheck.reads m.arg).any (fun i => (srcs.getD i .other).window) then .unbounded derivedWhy
    else match m.fn with
      | .fsum | .avg => if windowSumsBounded es then .bounded r m part sort else .unbounded slidingWhy
      | .var _ _ | .cov _ | .corr | .quantile true _ _ => .unbounded windowStatWhy
      | _ => .other
  | .lag c _ _ | .lead c _ _ | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ =>
    if (srcs.getD c .other).window then .unbounded derivedWhy else .other
  | _ => .other

/-- Each output column's `WinSrc`. -/
def winSrcs (es : List EngineProfile) (cat : Catalog) : Rel → List WinSrc
  | .read t => List.replicate (cat t).arity .other
  | .values n _ => List.replicate n .other
  | .filter r _ | .orderBy r _ | .fetch r _ _ | .distinct r | .unnest r _ => winSrcs es cat r
  | .emit r m => let s := winSrcs es cat r; m.map (s.getD · .other)
  | .project r xs => let s := winSrcs es cat r; s ++ xs.map (reading s)
  | .window r part _ fns => let s := winSrcs es cat r; s ++ fns.map (winFnSrc es r part s)
  | .cross a b | .join a b _ _ => winSrcs es cat a ++ winSrcs es cat b
  | .semi a _ _ _ => winSrcs es cat a
  | .unionAll a b => (winSrcs es cat a).zipWith (fun x y =>
      if x.window || y.window then .unbounded derivedWhy else .other) (winSrcs es cat b)
  | .aggregate r gs ms => let s := winSrcs es cat r
    -- An aggregate of, or grouped by, such a column has no bound here.
    let any (e : Expr) : WinSrc :=
      if (ShardCheck.reads e).any (fun i => (s.getD i .other).window) then .unbounded derivedWhy
      else .other
    gs.map any ++ ms.map fun m => any m.arg
where
  /-- A copy of a column keeps its source; anything computed from a window
  aggregate of doubles has no bound here. -/
  reading (s : List WinSrc) : Expr → WinSrc
    | .field i => s.getD i .other
    | e => if (ShardCheck.reads e).any (fun i => (s.getD i .other).window) then
        .unbounded derivedWhy else .other

/-- A bound as `"epsilon"` gives it, proved or not. -/
def boundJson (e : Rat) (rel : Option (PairwiseRel × Bool)) (p : Bool) : Json :=
  Json.mkObj ([("abs", toJsonUp e)] ++
    (match rel with | some (r, _) => [("rel", toJsonUp r.value)] | none => []) ++
    [("proved", Json.mkObj ([("abs", toJson p)] ++
      match rel with | some (_, pr) => [("rel", toJson (p && pr))] | none => []))])

/-- The bound of a column computed beside its measure, from its error on each engine: the largest,
proved where every engine's is. Where some engines' are, `"proved_on"` names them, and an
engine's own label reads its own (ruling 646): no engine's error is past the largest. Not in a
plan with single precision (`f32`), which no engine's own bound covers. -/
def columnJson (f32 : Bool) (bounds : List (String × Option (Rat × Bool))) : Json :=
  if bounds.isEmpty || bounds.any (·.2.isNone) then Json.mkObj [("abs", Json.null)] else
    let errs := bounds.filterMap fun (n, b) => b.map (n, ·)
    let on := (errs.filter (·.2.2)).map (·.1)
    let every := on.length == errs.length
    let j := boundJson (errs.foldl (fun acc b => max acc b.2.1) 0) none every
    if every || f32 || on.isEmpty then j else j.setObjVal! "proved_on" (toJson on)

/-- Whether a measure is a statistical aggregate (D30): its engine's value is
within the plan's bound of the reference's, not equal to it. -/
def isStat (m : Measure) : Bool :=
  match m.fn with
  | .var _ _ | .cov _ | .corr => true
  | _ => false

/-- The output columns that read a statistical aggregate, above the
aggregate: `some (some m)` for the measure `m`'s own column, `some none` for
a column computed from one (no bound carries over), `none` for the rest. -/
def statCols : Rel → Option (List (Option (Option Measure)))
  | .aggregate _ gs ms =>
    some (gs.map (fun _ => none) ++ ms.map fun m => if isStat m then some (some m) else none)
  | .filter r _ | .orderBy r _ => statCols r
  | .project r es => (statCols r).map fun cs => cs ++ es.map fun e =>
      match e with
      | .field i => cs.getD i none
      | _ => if (reads e).any (fun i => (cs.getD i none).isSome) then some none else none
  | .emit r m => (statCols r).map fun cs => m.map (cs.getD · none)
  | _ => none


/-- `"epsilon"` of a `--contract` request: per output column of the
transformation that is a double `SUM` or `AVG`,
`{"abs": …, "rel"?: …, "proved": {"abs": …, "rel"?: …}}`.

The bounds are a conjunction: each holds on its own, so the engine's result
is within `abs` of a result the reference allows and also within `rel` of
it, and a tolerance that either bound meets is met.

`proved` says which bounds Lean proves (`StdModel.epsilon_sum`,
`epsilon_avg`, `epsilon_sum_rel`, `epsilon_avg_rel`): those whose measure
reads, on every engine, the same values in the same rows and groups as the
reference (`colEps`), in a plan without single-precision columns, where
every engine's `sum_order` is a proved order (`ordersProved`). -/
def epsilonCore (es : List EngineProfile) (P : Parsed) : Except String Json := do
  let some ⟨fp32, plan, cat, A, F, _, root, T⟩ := P.I? | return Json.mkObj []
  let wins := winSrcs es cat root
  let winNames := if plan.names.length == wins.length then plan.names
    else (List.range wins.length).map (s!"#{·}")
  -- A window's double `SUM` or `AVG`: each frame is some of the input's rows,
  -- so the aggregate's bound for the input's row cap holds of every frame.
  let winCols := (winNames.zip wins).filterMap fun (name, w) => match w with
    | .bounded r m part sort =>
      let reads := m.arg :: part.map .field ++ sort.map (.field ·.col) ++ m.filter.toList
      let env := r.aeval cat A F T
      let p := !fp32 && ordersProved es && (es.map (·.name)).all fun engine =>
        match colEps es engine cat A F T r with
        | some cs => reads.all fun e => exactP (exprEps es engine env cs e)
        | none => false
      some (name, match measureEps env m r.maxRows with
        | some (e, rel) => boundJson e rel p
        | none => Json.mkObj [("abs", Json.null)])
    | .unbounded why => some (name, Json.mkObj [("abs", Json.null), ("why", toJson why)])
    | .other => none
  -- D52: a column that reads a marked value: its band (`exprEps`'s rule), the
  -- largest on any engine, proved where every engine's is (ruling 104's C-out).
  let mk := Rel.markDeps cat root
  let mnames := if plan.names.length == mk.length then plan.names
    else (List.range mk.length).map (s!"#{·}")
  let perEngine := es.map fun E => (E.name, colEps es E.name cat A F T root)
  let marked := ((mnames.zip mk).zipIdx).filterMap fun ((name, m), i) =>
    if m then some (name, columnJson fp32
      (perEngine.map fun (n, cs?) => (n, cs?.bind (·.getD i none)))) else none
  let some (r, gs, ms) := findAggregate root | return Json.mkObj (winCols ++ marked)
  let some (srcs, _) := colSrcs plan.root | return Json.mkObj (winCols ++ marked)
  let env := r.aeval cat A F T
  let below := Thunk.mk fun _ => es.map fun E => (E.name, colEps es E.name cat A F T r)
  -- The measure's values, rows and groups are the same on every engine.
  let same (m : Measure) : Bool := !fp32 && ordersProved es &&
    below.get.all fun (engine, cs?) => match cs? with
      | some cs => (m.arg :: gs ++ m.filter.toList).all fun e => exactP (exprEps es engine env cs e)
      | none => false
  let doubles := (doubleIdx ms).filterMap (ms[·]?)
  let names := if plan.names.length == srcs.length then plan.names
    else (List.range srcs.length).map (s!"#{·}")
  let cols := (names.zip srcs).filterMap fun (name, src) => match src with
    | .bounded j => some (name, match doubles[j]?.bind fun m =>
          (measureEps env m r.maxRows).map (·, same m) with
        | some ((e, rel), p) => boundJson e rel p
        | none =>
          -- No row cap: each group's sum still has a bound from its own values.
          match doubles[j]? with
          | some m =>
            if (m.fn == .fsum || m.fn == .avg) && !m.distinct && m.filter.isNone && same m then
              perGroupJson (m.fn == .avg)
            else Json.mkObj [("abs", Json.null)]
          | none => Json.mkObj [("abs", Json.null)])
    | .unbounded => some (name, Json.mkObj [("abs", Json.null)])
    | _ => none
  -- D30: a statistic's column is within `statEps` of the reference's on an
  -- engine, proved for `VAR_*`, `STDDEV_*` and `COVAR_*` where every engine's algorithm
  -- is one the theorems cover and the measure reads the same values; one
  -- computed from a statistic has no bound.
  let stats : List (String × Option Measure) := match statCols plan.root with
    | some cs => (names.zip cs).filterMap fun (name, (c : Option (Option Measure))) =>
        c.map fun m => (name, m)
    | none => []
  let statJson := stats.map fun (name, (m? : Option Measure)) =>
    (name, match m?.bind (fun m => statEps (statTolOn (statGroup m) es) env m r.maxRows) with
    | some e =>
      -- Proved on the engines of `statsProvedOn`, tested on the others.
      let p := m?.any fun m => statProvedFn m && same m
      let on := match m? with
        | some m => if p then statsProvedOn (statGroup m) es else []
        | none => []
      Json.mkObj [("abs", toJsonUp e), ("proved", Json.mkObj [("abs", toJson (p && on.length ==
        es.length))]), ("proved_on", toJson on)]
    | none => Json.mkObj ([("abs", Json.null), ("proved", Json.mkObj [("abs", toJson false)])] ++
        if m?.any (·.fn == .corr) then [("why", toJson corrWhy)] else []))
  let known := cols ++ statJson.filter fun (n, _) => !cols.any (·.1 == n)
  return Json.mkObj (known.filter (fun (n, _) => !winCols.any (·.1 == n)) ++ winCols ++
    marked.filter fun (n, _) => !known.any (·.1 == n) && !winCols.any (·.1 == n))

/-- The output columns of the plan as the user names them, each with its kind. -/
def outputCols (plan : Plan) (cat : Catalog) : List (String × Kind) :=
  let kinds := (Write.relKinds (Write.planSchemas plan) cat plan.root).map Write.WKind.toKind
  (if plan.names.length == kinds.length then plan.names
    else (List.range kinds.length).map (s!"#{·}")).zip kinds

/-- `computed` of the parsed plan: the output columns that may depend on a computed double, each
with its position, name and kind, and whether a decision reads one. Without a plan, none. -/
def computedOn (P : Parsed) : List (Nat × String × Kind) × Bool :=
  match P.I? with
  | none => ([], false)
  | some ⟨_, plan, cat, _, _, _, root, _⟩ =>
    let w := plan.filled root
    let (cs, decides) := computed (Write.planSchemas w) cat w.root
    ((outputCols plan cat).zipIdx.filterMap fun ((name, k), i) =>
      if cs.getD i true then some (i, name, k) else none, decides)

/-- The output columns that hold a double inside a list or a struct and may differ from the
reference's on `engine`: their error is not zero, or not known (`colEps`). No bound is
stated for such a column as a whole, so none of them meets a stated tolerance (#6668). -/
def openNested (es : List EngineProfile) (P : Parsed) (engine : String) : List String :=
  match P.I? with
  | none => []
  | some ⟨_, plan, cat, A, F, _, root, T⟩ =>
    let nested := (outputCols plan cat).zipIdx.filter fun ((_, k), _) =>
      (k matches .list _ | .struct _) && k.mayDouble
    if nested.isEmpty then [] else
      let cs? := colEps es engine cat A F T root
      nested.filterMap fun ((name, _), i) =>
        if (cs?.bind (·.getD i none)).any (·.1 == 0) then none else some name

/-- `epsilonCore`'s answer, with an entry for every double output column it leaves out
(#2573, ruling 283 E1): the column's error as `colEps` gives it, the largest over the engines
(zero where every engine computes it exactly: a maximum, a passed-through input), and no bound
where an engine's `colEps` gives none. An unhandled shape means no bound, never exact. -/
def epsilon (es : List EngineProfile) (P : Parsed) : Except String Json := do
  let core ← epsilonCore es P
  let some ⟨fp32, plan, cat, A, F, _, root, T⟩ := P.I? | return core
  let present : List String := match core with
    | .obj kvs => kvs.toList.map (·.1)
    | _ => []
  let perEngine := es.map fun E => (E.name, colEps es E.name cat A F T root)
  let extra := (outputCols plan cat).zipIdx.filterMap fun ((name, k), i) =>
    if k != .float || present.contains name then none
    else some (name, columnJson fp32
      (perEngine.map fun (n, cs?) => (n, cs?.bind (·.getD i none))))
  match core with
  | .obj kvs => return Json.mkObj (kvs.toList ++ extra)
  | _ => return core

/-! ## The dependency report of a contract

`Rel.reads` lists every option a plan's calls, aggregates, sorts and keys
meet, by syntax: it is what `Rel.transfer_of_transferB` covers. A contract
knows more, the columns' types and what the preconditions rule out, and its
`"depends"` leaves out the options the plan cannot meet:

* the keys' NaN and zeros (`rel.keys`), where no grouping or `DISTINCT` key
  may hold a double, and no join or measure compares such values;
* `empty_group_aggregates`, where every `SUM` and `AVG` is grouped or over a
  frame that holds its own row, without a filter, over an argument that cannot
  be NULL (the group or frame then has a value);
* a comparison's NaN and zeros options (`cmp`), where no comparison has a
  side that may hold a double;
* `min_mod_neg_one`, where every integer `%`'s dividend is bounded above
  `-2⁶³` by the preconditions;
* `list_null_order` in `agg.order`, where no measure that reads it takes an argument that
  may be a list (`listOrders`): its scope is a list argument (#2439);
* `zero_sign` in `agg.order`, where no `MIN`, `MAX` or other call of the group
  takes an argument that may be a double (`zeroOrders`): a value of another kind
  has no zero sign (ruling 291, by ruling 282's per-function scopes);
* `zero_sign` in `agg.order` at a `MIN`, `MAX` or `QUANTILE_DISC` whose result
  reaches the output only up to its class, through a tie-down above it
  (`liveReads`'s class-only columns, ruling 301);
* `zero_sign` in `fp.arith` at the outermost `+` or `-` of such a column (ruling 517);
* a value-side or open option of an expression whose result reaches neither
  the output nor the rows kept (`liveReads`): a projected column nothing reads.
  An error-side option counts wherever it is met, since an engine may still
  compute such a column and raise.

`avg_int_result` needs no filter: since reads are per function (D34,
`ctorReads`), only an integer `AVG` reads it. The options that depend on the kinds of what a plan
orders are added to these (`kindReads`). -/

/-- Every aggregate of a plan: its input, and its measures with whether their rows are some, as a
group's are and a frame's that holds its own row (`Frame.holdsSelf`). -/
def aggNodes : Rel → List (Rel × List (Bool × Measure))
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _
  | .distinct r | .unnest r _ => aggNodes r
  | .window r _ _ fns =>
    (r, fns.filterMap fun | .agg m _ fr => some (fr.holdsSelf, m) | _ => none) :: aggNodes r
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => aggNodes a ++ aggNodes b
  | .aggregate r gs ms => (r, ms.map (!gs.isEmpty, ·)) :: aggNodes r

/-- Does an expression compare values that may hold a double (`Kind.mayDouble`), on their own or
within a list or a struct (`cmp`)? It follows a lambda's body too, whose column 0 is the
element. -/
def cmpDouble (cols : List Kind) : Expr → Bool
  | .lit _ | .field _ => false
  | .un f a => cmpDouble cols a ||
      f.compared != .no && holdsDouble cols a
  | .bin f a b => cmpDouble cols a || cmpDouble cols b ||
      f.compared != .no && (holdsDouble cols a || holdsDouble cols b)
  | .ifThen c t e => cmpDouble cols c || cmpDouble cols t || cmpDouble cols e
  | .hof _ l b => cmpDouble cols l || cmpDouble (elemKind (l.kind cols) :: cols) b

-- `GREATEST(v, 0.0)`, `v = 1` and `v > 0.5` in a lambda over a list of doubles, of integers, of
-- lists of doubles and of a kind not known (#5604).
#guard letI := Boxes.Ambient.none
  let over (e : Expr) (b : Expr) : Expr := .hof .transform e b
  let zero : Expr := .lit (.float 0)
  let max0 := over (.field 0) (.bin .greatest (.field 0) zero)
  let one := over (.field 0) (.bin .eq (.field 0) (.lit (.int 1)))
  let nested := over (.field 0) (over (.field 0) (.bin .lt zero (.field 0)))
  cmpDouble [.list .float] max0 && cmpDouble [.list .float] one &&
    !cmpDouble [.list .int] one && cmpDouble [.list (.list .float)] nested &&
    cmpDouble [.other] one && !cmpDouble [.list .float] (over (.field 0) (.field 0))

-- The same outside a lambda, over a list and a struct (#5621). `v IS NOT NULL` compares nothing, as
-- no table gives a call that reads no value another value (`Impl.Within.un_valueBlind`).
#guard letI := Boxes.Ambient.none
  let nested : List Kind := [.list .float, .list (.list .float), .struct [.int, .float]]
  let plain : List Kind := [.int, .str, .list .int, .struct [.int, .list .str]]
  let same : Expr := .bin .eq (.field 0) (.field 0)
  let notNull : Expr := .un .not (.un .isNull (.field 0))
  (.float :: nested).all (fun k => cmpDouble [k] same && !cmpDouble [k] notNull &&
      cmpDouble [k] (.bin .and notNull same)) &&
    plain.all (fun k => !cmpDouble [k] same) &&
    -- Beside a `NULL` or a guard's raise, whose kind is unknown, an integer is still no double.
    [Expr.lit .null, .un (.raise "") (.field 0)].all fun e =>
      !cmpDouble [.int] (.bin .lt (.field 0) e) && cmpDouble [.float] (.bin .lt (.field 0) e)

/-- The kinds of a plan's sort keys: of an `ORDER BY`, a window's order and its functions', and an
ordered measure's. -/
def sortKeyKinds (schemas : Write.Schemas) (cat : Catalog) : Rel → List Kind
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .distinct r | .unnest r _ =>
    sortKeyKinds schemas cat r
  | .orderBy r ks => keyed r ks ++ sortKeyKinds schemas cat r
  | .window r _ ks fns =>
    keyed r (ks ++ fns.flatMap WinFn.sortKeys) ++ sortKeyKinds schemas cat r
  | .aggregate r _ ms => keyed r (ms.flatMap (·.sort)) ++ sortKeyKinds schemas cat r
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
    sortKeyKinds schemas cat a ++ sortKeyKinds schemas cat b
where
  keyed (r : Rel) (ks : List SortKey) : List Kind :=
    -- The input's kinds, only where there is a key.
    if ks.isEmpty then [] else
      let cols := (Write.relKinds schemas cat r).map Write.WKind.toKind
      ks.map fun k => cols.getD k.col .other

/-- **How the plan's sorts order their keys' values** (`sortKeyOptions`): NaN and the zeros where a
key may hold a double, a NULL element where one may hold a list. A key of unknown kind may hold
both. `Rel.reads` has none of them, so the dependencies (`dependsReads`) and the verdicts under a
profile's own table (`SubstraitCheck.ordersOpen`) ask here, through `kindReads` (ruling 561). -/
def sortKeyReads (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : List Read :=
  let ks := sortKeyKinds schemas cat r
  sortKeyOptions.filter fun p =>
    ks.any (if p.2.1 == "list_null_order" then Kind.mayList else Kind.mayDouble)

-- **Every place a sort key stands names its options, by the key's kind**, and no other place does:
-- `ORDER BY`, a window's order, with a rank or without, and an ordered measure, grouped or over a
-- window, each at the top of the plan and on both sides of a join.
#guard letI := Boxes.Ambient.none
  let ty (tag : String) : Json := .mkObj [(tag, .mkObj [])]
  let list (t : Json) : Json := .mkObj [("list", .mkObj [("type", t)])]
  let struct (ts : List Json) : Json := .mkObj [("struct", .mkObj [("types", .arr ts.toArray)])]
  let nans := ["nan_order", "zero_sign"]
  let kinds : List (Json × List String) := [(ty "fp64", nans), (ty "i64", []), (ty "string", []),
    (list (ty "i64"), ["list_null_order"]), (list (ty "fp64"), nans ++ ["list_null_order"]),
    (struct [ty "i64", ty "fp64"], nans ++ ["list_null_order"]),
    (ty "unheard_of", nans ++ ["list_null_order"])]
  let t : Rel := .read "t"
  let key : List SortKey := [{ col := 0 }]
  let first : Measure := { fn := .pick false, arg := .field 0, sort := key }
  let sorts : List Rel := [.orderBy t key, .window t [] key [.rowNumber],
    .window t [] key [.rank key], .aggregate t [] [first], .window t [] [] [.agg first [] .all]]
  let others : List Rel := [t, .distinct t, .window t [0] [] [.rowNumber],
    .aggregate t [.field 0] [{ fn := .count, arg := .field 0 }]]
  let below (r : Rel) : List Rel := [r, .cross r t, .cross t (.filter r (.lit (.bool true)))]
  let schemas (k : Json) : Write.Schemas :=
    { lookup := fun _ _ => .mkObj [("struct", .mkObj [("types", .arr #[k])])]
      declaresProjects := fun _ => false }
  let named (k : Json) (r : Rel) : List String :=
    (sortKeyReads (schemas k) (fun _ => ⟨1, []⟩) r).map (·.2.1)
  kinds.all fun (k, os) => (sorts.flatMap below).all (named k · == os) &&
    (others.flatMap below).all (named k · == [])

/-- May the value of `e` be a list or a struct, over columns of the kinds `cols`? A literal shows
what it is, and a raise gives no value (`holdsDouble` is the same for doubles). -/
def holdsList (cols : List Kind) : Expr → Bool
  | .lit v => v.mayList
  | .un (.raise _) _ => false
  | e => (e.kind cols).mayList

/-- Does an expression order two lists (`Ctor.ordersScalars`)? Both arguments may be one: a list
beside a value of another kind, or beside `NULL`, is not compared. It follows a lambda's body too,
whose column 0 is the element. -/
def ordersLists (cols : List Kind) : Expr → Bool
  | .lit _ | .field _ => false
  | .un _ a => ordersLists cols a
  | .bin f a b => ordersLists cols a || ordersLists cols b ||
      Functions.Ctor.ordersScalars (.bin f) && holdsList cols a && holdsList cols b
  | .ifThen c t e => ordersLists cols c || ordersLists cols t || ordersLists cols e
  | .hof _ l b => ordersLists cols l || ordersLists (elemKind (l.kind cols) :: cols) b

/-- Does an expression of the plan order two lists? A measure's and a window's among them. -/
def comparesLists (schemas : Write.Schemas) (cat : Catalog) : Rel → Bool
  | .read _ | .values _ _ => false
  | .emit r _ | .fetch r _ _ | .distinct r | .unnest r _ | .orderBy r _ => comparesLists schemas cat r
  | .filter r c => over [r] [c] || comparesLists schemas cat r
  | .project r es => over [r] es || comparesLists schemas cat r
  | .window r _ _ fns =>
    over [r] ((WinFn.aggs fns).flatMap Measure.exprs) || comparesLists schemas cat r
  | .aggregate r gs ms => over [r] (gs ++ ms.flatMap Measure.exprs) || comparesLists schemas cat r
  | .cross a b | .unionAll a b => comparesLists schemas cat a || comparesLists schemas cat b
  | .join a b _ on | .semi a b _ on =>
    over [a, b] [on] || comparesLists schemas cat a || comparesLists schemas cat b
where
  over (rs : List Rel) (es : List Expr) : Bool :=
    -- The input's kinds, only where a call orders its arguments.
    es.any (·.ctors.any (·.ordersScalars)) &&
      let cols := rs.flatMap fun r => (Write.relKinds schemas cat r).map Write.WKind.toKind
      es.any (ordersLists cols)

/-- The options a plan meets by the kinds of what it orders: its sort keys' (`sortKeyReads`) and,
where it compares lists, `listOrderOptions`. -/
def orderReads (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : List Read :=
  sortKeyReads schemas cat r ++ if comparesLists schemas cat r then listOrderOptions else []

/-- The value a `first` or `last` picks as the engine's own call reads it: `x` where the measure
picks `[x]`, which the SQL lift writes for a function that keeps NULLs. The writer calls `first` on
`x` and builds the list around the result (`_listed` in `sverify/sql/core/_base.py`, by the same
rule: a one-element constructor). -/
def pickedExpr : Expr → Expr
  | .bin (.listFn .prepend) x (.lit (.list [])) => x
  | e => e

/-- Is `e` NULL on every row: a `NULL`, or a `CASE` of them? It has one member. -/
def onlyNull : Expr → Bool
  | .lit v => v == .null
  | .ifThen _ a b => onlyNull a && onlyNull b
  | _ => false

/-- May an engine give another member of the class for the value that `m` picks, over columns of the
kinds `ks` and the widths `bits`? Where it is a list or a struct that may hold a double, or of no
known kind; and a `FLOAT`, or a double of no known width, where the measure orders its rows, since
DuckDB's ordered `first` of a `FLOAT` gives the canonical value (duckdb-first-last-ties). -/
def pickOpen (ks : List Kind) (bits : List Nat) (m : Measure) : Bool :=
  m.fn matches .pick _ &&
    let e := pickedExpr m.arg
    !onlyNull e && match e with
    | .lit v => v.hasDouble && !v.scalar
    | _ => match e.kind ks with
      | .float => !m.sort.isEmpty && e.colBits (.pure ks) bits != 64
      | k => k.mayDouble

/-- The columns of an aggregate that hold a pick whose member an engine may change (`pickOpen`),
after its keys. The parser computes a typed `NULL`, in `[NULL]` too, in a projection below
(`Parse.bindNulls`): a pick of that column is a pick of it. Over a window sverify writes `first_value` and `last_value`, which give a row's
value. -/
def pickColumns (schemas : Write.Schemas) (cat : Catalog) : Rel → List Nat
  | .aggregate r gs ms =>
    -- The input's kinds, only where there is a pick.
    if !ms.any (·.fn matches .pick _) then [] else
      let ks := (Write.relKinds schemas cat r).map Write.WKind.toKind
      let bits := (schemas.bits cat r).bits.get
      let nulls : List Nat := match r with
        | .project r es => es.zipIdx.filterMap fun (e, i) =>
            if onlyNull (pickedExpr e) then some (r.arity cat + i) else none
        | _ => []
      ms.zipIdx.filterMap fun (m, i) =>
        if pickOpen ks bits m && !nulls.any (m.arg == .field ·) then some (gs.length + i) else none
  | _ => []

/-- **The option of a pick whose member an engine may change**, where the change can reach the
result: some output column holds the pick, or an operator above may tell its members apart
(`Rel.pickCols`, whose theorem is `Rel.MemberRun.allowed`). -/
def pickReads (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : List Read :=
  match r.pickCols cat (pickColumns schemas cat) with
  | some f => if (List.range (r.arity cat)).all f then [] else pickMemberOptions
  | none => pickMemberOptions

/-- **The options a plan meets by the kinds of what it orders or picks** (`kindOptions`). -/
def kindReads (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : List Read :=
  orderReads schemas cat r ++ pickReads schemas cat r

-- **A pick names its option by the kind of what it picks**: over a list or a struct of doubles, a
-- kind not known, and a `FLOAT` in an order; over `[x]` it is `x` that counts. A filter on a column
-- beside the pick changes nothing, and a plan that drops the pick's column has none.
#guard letI := Boxes.Ambient.none
  let ty (tag : String) : Json := .mkObj [(tag, .mkObj [])]
  let list (t : Json) : Json := .mkObj [("list", .mkObj [("type", t)])]
  let struct (ts : List Json) : Json := .mkObj [("struct", .mkObj [("types", .arr ts.toArray)])]
  let schemas (k : Json) : Write.Schemas :=
    { lookup := fun _ _ => .mkObj [("struct", .mkObj [("types", .arr #[k])])]
      declaresProjects := fun _ => false }
  let (c, one) : Expr × Expr := (.field 0, .bin (.listFn .prepend) (.field 0) (.lit (.list [])))
  let two : Expr := .bin (.listFn .prepend) c one
  let pick (e : Expr) (sort : List SortKey) : Measure := { fn := .pick true, arg := e, sort }
  let over (ms : List Measure) : Rel := .aggregate (.read "t") [.lit (.int 1)] ms
  let reads (k : Json) (r : Rel) : Bool := !(pickReads (schemas k) (fun _ => ⟨1, []⟩) r).isEmpty
  let key : List SortKey := [{ col := 0 }]
  let open_ := [list (ty "fp64"), struct [ty "i64", ty "fp64"], list (list (ty "fp32")), ty "unheard_of"]
  let closed := [ty "fp64", ty "i64", ty "string", list (ty "i64"), struct [ty "i64"]]
  let forms := [pick c [], pick c key, pick one [], pick one key]
  (open_.all fun k => forms.all fun m => reads k (over [m])) &&
    (closed.all fun k => forms.all fun m => !reads k (over [m])) &&
    [c, one].all (fun e => reads (ty "fp32") (over [pick e key]) && !reads (ty "fp32") (over [pick e []])) &&
    (let null : Expr := .ifThen c (.lit .null) (.lit .null)
     let listed (e : Expr) : Expr := .bin (.listFn .prepend) e (.lit (.list []))
     [null, listed null].all fun e => !reads (ty "fp64") (over [pick e key]) &&
       !reads (ty "fp64") (.aggregate (.project (.read "t") [e]) [] [pick (.field 1) key])) &&
    reads (ty "fp64") (.aggregate (.project (.read "t") [one]) [] [pick (.field 1) []]) &&
    reads (ty "fp64") (over [pick two []]) && !reads (list (ty "fp64")) (over [{ fn := .max, arg := c }]) &&
    (let r := over [pick c []]
     reads (list (ty "fp64")) (.filter r (.bin .lt (.field 0) (.lit (.int 3)))) &&
      !reads (list (ty "fp64")) (.emit r [0]) && reads (list (ty "fp64")) (.emit r [1]) &&
      reads (list (ty "fp64")) (.emit (.cross r r) [0]) &&
      !reads (list (ty "fp64")) (.window (.read "t") [] [] [.agg (pick c []) [] .all]))

/-- Does the plan read each pick whose member an engine may change only up to its class
(`Rel.pickReadUpToClass`)? Where it doesn't, the engine must give a row's value
(`Realize.picksRead`; ruling 655, F3 and G4). -/
def picksUpToClass (P : Parse.Plan) : Bool :=
  let w := P.typed
  w.root.pickReadUpToClass P.catalog (pickColumns (Write.planSchemas w) P.catalog)

-- **Every place an expression stands names a comparison of lists**, by its arguments' kinds, and
-- `=` of lists, which `list_null_order` doesn't move, is none.
#guard letI := Boxes.Ambient.none
  let ty (tag : String) : Json := .mkObj [(tag, .mkObj [])]
  let list (t : Json) : Json := .mkObj [("list", .mkObj [("type", t)])]
  let struct (ts : List Json) : Json := .mkObj [("struct", .mkObj [("types", .arr ts.toArray)])]
  let lists := [list (ty "i64"), struct [ty "i64", ty "i64"], list (list (ty "i64")), ty "unheard_of"]
  let scalars := [ty "i64", ty "string", ty "fp64", ty "date"]
  let t : Rel := .read "t"
  let (c, zero) : Expr × Expr := (.field 0, .lit (.int 0))
  let count (e : Expr) : Measure := { fn := .count, arg := e }
  let places (e : Expr) : List Rel := [.filter t e, .project t [zero, e], .join t t .inner e,
    .semi t t false e, .aggregate t [e] [], .aggregate t [] [count e],
    .aggregate t [] [{ count zero with filter := some e }], .window t [] [] [.agg (count e) [] .all]]
  let below (r : Rel) : List Rel := [r, .cross r t, .cross t (.filter r (.lit (.bool true)))]
  let schemas (k : Json) : Write.Schemas :=
    { lookup := fun _ _ => .mkObj [("struct", .mkObj [("types", .arr #[k])])]
      declaresProjects := fun _ => false }
  let named (k : Json) (r : Rel) : List Read := orderReads (schemas k) (fun _ => ⟨1, []⟩) r
  let orders : List Expr := [BinFn.lt, .greatest, .least].flatMap fun f =>
    [.bin f c c, .un .isNull (.bin f c c), .hof .anyMatch (.lit (.list [])) (.bin f (.field 1) (.field 1))]
  let others : List Expr := [.bin .eq c c, .bin .lt c zero, .bin .greatest c (.lit .null), c]
  (orders.flatMap fun e => (places e).flatMap below).all (fun r =>
      lists.all (named · r == listOrderOptions) && scalars.all (named · r == [])) &&
    (others.flatMap fun e => (places e).flatMap below).all fun r =>
      (lists ++ scalars).all (named · r == [])

-- A lambda over a list of lists orders lists, over a list of integers it doesn't.
#guard letI := Boxes.Ambient.none
  let e : Expr := .hof .filter (.field 0) (.bin .lt (.field 0) (.field 0))
  ordersLists [.list (.list .int)] e && !ordersLists [.list .int] e && ordersLists [.other] e

/-- Does a measure that reads `list_null_order` (`ctorReads`: `MIN`, `MAX`, …), a window's among
them, take an argument that may be a list? Where none does, no call meets the option's scope
(`optionScope`, #2439). -/
def listOrders (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : Bool :=
  (aggNodes r).any fun (a, ms) => ms.any fun (_, m) =>
    (ctorReads (.agg m.fn)).any (·.2.1 == "list_null_order") &&
      holdsList ((Write.relKinds schemas cat a).map Write.WKind.toKind) m.arg

/-- Does a call that reads `zero_sign` in `agg.order` (`MIN`, `MAX`, …) take an argument
that may hold a double? Where none does, the plan picks no zero there: the call is outside
the option's scope (`Scopes.optionScope`: a zero argument or result), and the dependency
report drops the read (ruling 291). Found as `listOrders` finds its calls. -/
def zeroOrders (schemas : Write.Schemas) (cat : Catalog) (r : Rel) : Bool :=
  (aggNodes r).any fun (a, ms) => ms.any fun (_, m) =>
    (ctorReads (.agg m.fn)).any (fun (g, o, _) => g == "agg.order" && o == "zero_sign") &&
      holdsDouble ((Write.relKinds schemas cat a).map Write.WKind.toKind) m.arg

-- Only aggregates read what the two look for, so the scalar calls need no search.
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  c matches .agg _ || (ctorReads c).all fun (g, o, _) => g != "agg.order" && o != "list_null_order"

/-- Does a grouping, `DISTINCT`, join, window or measure compare values as keys that may hold a
double (`Kind.mayDouble`)? -/
def doubleKeys (schemas : Write.Schemas) (cat : Catalog) : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _
  | .unnest r _ => doubleKeys schemas cat r
  | .window r part _ fns => part.any (fun i => ((kinds r).getD i .other).mayDouble) ||
    fns.any (fun | .agg m _ _ => onDouble r m | _ => false) || doubleKeys schemas cat r
  | .distinct r => (kinds r).any Kind.mayDouble || doubleKeys schemas cat r
  | .cross a b | .unionAll a b => doubleKeys schemas cat a || doubleKeys schemas cat b
  | .join a b _ on | .semi a b _ on =>
    cmpDouble (kinds a ++ kinds b) on || doubleKeys schemas cat a ||
      doubleKeys schemas cat b
  | .aggregate r gs ms => gs.any (holdsDouble (kinds r)) ||
    ms.any (onDouble r) || doubleKeys schemas cat r
where
  onDouble (r : Rel) (m : Measure) : Bool :=
    m.comparesKeys && holdsDouble (kinds r) m.arg
  kinds (r : Rel) : List Kind := (Write.relKinds schemas cat r).map Write.WKind.toKind

section keyPlaces
open KeyPlaces (relPlace relPlans measurePlans) in
-- **Every relation and measure that compares values as keys reads `rel.keys`, and the report
-- counts it where they may hold a double, and only there** (#5621), at the top of the plan and
-- below another relation.
#guard letI := Boxes.Ambient.none
  let ty (tag : String) : Json := .mkObj [(tag, .mkObj [])]
  let list (t : Json) : Json := .mkObj [("list", .mkObj [("type", t)])]
  let struct (ts : List Json) : Json := .mkObj [("struct", .mkObj [("types", .arr ts.toArray)])]
  let double := ty "fp64"
  let doubles := [double, list double, list (list double), struct [ty "i64", double]]
  let others := [ty "i64", ty "string", list (ty "i64"), struct [ty "i64", ty "string"]]
  let keyed (t : Json) (r : Rel) : Bool :=
    doubleKeys { lookup := fun _ _ => .mkObj [("struct", .mkObj [("types", .arr #[t])])],
                 declaresProjects := fun _ => false } (fun _ => ⟨1, []⟩) r
  let plans : List (Bool × Rel) := relPlans.map (fun r => (r.compared == .keys, r)) ++ measurePlans
  let below (p : Bool × Rel) : Bool × Rel := (p.1, .filter p.2 (.lit (.bool true)))
  relPlans.map relPlace == List.range 15 && (plans.filter (·.1)).length == 11 &&
    (plans ++ plans.map below).all fun (k, r) =>
      r.reads.any (·.1 == "rel.keys") == k && doubles.all (keyed · r == k) &&
        others.all (!keyed · r)
end keyPlaces

/-- Each expression of a plan with its input columns' kinds and description. -/
def exprCtx (schemas : Write.Schemas) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) : Rel → List (Expr × List Kind × List AVal)
  | .read _ | .values _ _ => []
  | .filter r c => (c, kinds r, r.aeval cat A F T) :: exprCtx schemas cat A F T r
  | .project r es =>
    let (ks, env) := (kinds r, r.aeval cat A F T)
    es.map (·, ks, env) ++ exprCtx schemas cat A F T r
  | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _ | .distinct r | .unnest r _ =>
    exprCtx schemas cat A F T r
  | .cross a b | .unionAll a b => exprCtx schemas cat A F T a ++ exprCtx schemas cat A F T b
  | .join a b _ on | .semi a b _ on =>
    (on, kinds a ++ kinds b, a.aeval cat A F T ++ b.aeval cat A F T) ::
      (exprCtx schemas cat A F T a ++ exprCtx schemas cat A F T b)
  | .aggregate r gs ms =>
    let (ks, env) := (kinds r, r.aeval cat A F T)
    (gs ++ ms.flatMap fun m => m.arg :: m.filter.toList).map (·, ks, env) ++
      exprCtx schemas cat A F T r
where kinds (r : Rel) : List Kind := (Write.relKinds schemas cat r).map Write.WKind.toKind

/-- May an integer `%` see `MIN % -1`: a dividend not bounded above `-2⁶³`? -/
def minModPossible (env : List AVal) : Expr → Bool
  -- A lambda's body sees the elements, whose bounds `env` does not give.
  | .hof _ _ b => b.ctors.contains (.bin .imod)
  | .bin .imod a _ => match ((a.absD env []).int).bind (·.lo) with
    | some lo => lo ≤ -(2 ^ 63 : Int)
    | none => true
  | _ => false

/-- The column a expression reads, by `ShardCheck.reads`. -/
abbrev colRefs (e : Expr) : List Nat := ShardCheck.reads e

/-- Does `e` read its columns only up to their class: does its value depend on
their classes alone? A tie-down `CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN NaN
ELSE c END` does (`Expr.fixedIn` with no column flagged, ruling 301). -/
def classOnly (env : List AVal) (e : Expr) : Bool := e.fixedIn env (fun _ => false) [] []

/-- The items of `xs` (output columns from `base` on) whose values reach the
output (`live`), and those that reach it only up to their class (`cls`). -/
def usedLiveCls {α : Type} (live cls : List Nat) (base : Nat) (xs : List α) : List α × List α :=
  let ys := xs.zipIdx
  ((ys.filter fun (_, i) => live.contains (base + i)).map (·.1),
    (ys.filter fun (_, i) => !live.contains (base + i) && cls.contains (base + i)).map (·.1))

/-- Does the read `r` of the function `c` choose only which member of its class `c`'s result is
(`-0.0` or `0.0`), so that a consumer that reads only the class does not see it? `zero_sign` at a
class pick (`MIN`, `MAX`, `QUANTILE_DISC`, ruling 301) and at an addition or subtraction of
doubles (ruling 517, K1: Polars keeps `-0.0` in `x + 0.0`). -/
def memberRead (c : Functions.Ctor) (r : Read) : Bool := r.2.1 == "zero_sign" && match c with
  | .agg f => f.classPick && r.1 == "agg.order"
  | .bin .fadd | .bin .fsub => r.1 == "fp.arith"
  | _ => false

/-- The reads of an expression whose value is consumed only up to its class: its outermost
function's without the choice of a member (`memberRead`), its operands' in full, since
`1 / (x + 0.0)` tells the two zeros apart. -/
def classReads : Expr → List Read
  | .bin f a b => (ctorReads (.bin f)).filter (!memberRead (.bin f) ·) ++ a.reads ++ b.reads
  | e => e.reads

/-- The options whose behaviour can reach the plan's output columns or decide
which rows it keeps: those of the expressions computing live columns, filters,
join conditions, grouping keys, sort keys and `DISTINCT`; not those of a
projected column nothing reads. `live` are the columns whose values reach the
output; `cls` those that reach it only up to their class, through a tie-down
(`classOnly`) or a class-congruent expression above it, or a condition that reads
its input up to the class (`Expr.canonSafe`). A class pick (`MIN`, `MAX`,
`QUANTILE_DISC`) or an outermost `+` or `-` of doubles whose result is only in `cls` does
not read its `zero_sign` (`memberRead`; rulings 301 and 517). -/
def liveReads (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → List Nat → List Nat → List Read
  | .read _, _, _ | .values _ _, _, _ => []
  | .filter r c, live, cls =>
    let (l, k) := if c.canonSafe then ([], colRefs c) else (colRefs c, [])
    c.reads ++ liveReads cat A F T r (live ++ l) (cls ++ k)
  | .project r es, live, cls =>
    let n := r.arity cat
    -- The input's abstract values, only where an expression is more than a column.
    let env : Thunk (List AVal) := Thunk.mk fun _ => r.aeval cat A F T
    let (usedL, usedC) := usedLiveCls live cls n es
    let toCls (e : Expr) : Bool := !(e matches .field _) && classOnly env.get e
    let toClsC (e : Expr) : Bool := e.classCongr || classOnly env.get e
    usedL.flatMap Expr.reads ++ usedC.flatMap classReads ++
      liveReads cat A F T r
        (live.filter (· < n) ++ (usedL.filter (!toCls ·)).flatMap colRefs ++
          (usedC.filter (!toClsC ·)).flatMap colRefs)
        (cls.filter (· < n) ++ (usedL.filter toCls).flatMap colRefs ++
          (usedC.filter toClsC).flatMap colRefs)
  | .emit r m, live, cls => liveReads cat A F T r (live.filterMap (m[·]?)) (cls.filterMap (m[·]?))
  | .cross a b, live, cls =>
    let na := a.arity cat
    liveReads cat A F T a (live.filter (· < na)) (cls.filter (· < na)) ++
      liveReads cat A F T b ((live.filter (na ≤ ·)).map (· - na)) ((cls.filter (na ≤ ·)).map (· - na))
  | .unionAll a b, live, cls => liveReads cat A F T a live cls ++ liveReads cat A F T b live cls
  | .join a b _ on, live, cls | .semi a b _ on, live, cls =>
    let na := a.arity cat
    let refs := live ++ colRefs on
    on.reads ++ joinReads ++ liveReads cat A F T a (refs.filter (· < na)) (cls.filter (· < na)) ++
      liveReads cat A F T b ((refs.filter (na ≤ ·)).map (· - na)) ((cls.filter (na ≤ ·)).map (· - na))
  | .fetch r _ _, live, cls => liveReads cat A F T r live cls
  | .window r part sort fns, _, _ =>
    windowReads part sort fns ++ liveReads cat A F T r (List.range (r.arity cat)) []
  | .orderBy r keys, live, cls => sortReads keys ++ liveReads cat A F T r (live ++ keys.map (·.col)) cls
  | .distinct r, _, _ => keyReads ++ liveReads cat A F T r (List.range (r.arity cat)) []
  | .unnest r c, live, cls => liveReads cat A F T r (live ++ [c]) cls
  | .aggregate r gs ms, live, cls =>
    let k := gs.length
    let (usedL, usedC) := usedLiveCls live cls k ms
    let picks := usedC.filter (·.fn.classPick)
    let others := usedC.filter (!·.fn.classPick)
    -- What a measure filters and orders its rows by reaches the output through every one of
    -- its values, its argument through its own.
    let rowRefs (m : Measure) : List Nat :=
      (m.filter.map colRefs).getD [] ++ m.sort.map (·.col)
    gs.flatMap Expr.reads ++ (if gs.isEmpty then [] else keyReads) ++
      (usedL ++ others).flatMap Measure.reads ++
      picks.flatMap (fun m => (Measure.reads m).filter (!memberRead (.agg m.fn) ·)) ++
      liveReads cat A F T r
        (gs.flatMap colRefs ++ (usedL ++ others).flatMap (fun m => colRefs m.arg ++ rowRefs m) ++
          picks.flatMap rowRefs ++ (picks.filter (!·.arg.classCongr)).flatMap (colRefs ·.arg))
        ((picks.filter (·.arg.classCongr)).flatMap (colRefs ·.arg))

section liveReadsExamples
/-- `x + 0.0` over a table of one column `x`, as column 1. -/
private def added (e : Expr := .bin .fadd (.field 0) (.lit (.float 0))) : Rel :=
  .project (.read "t") [e]
/-- Does the plan read the sign of an addition's zero, where the columns `live` are its output? -/
private def seesSign (r : Rel) (live : List Nat) : Bool :=
  letI := Boxes.Ambient.none
  (liveReads (fun _ => ⟨1, []⟩) (fun _ => []) (fun _ => []) WindowKeys.none r live []).any
    fun p => p.1 == "fp.arith" && p.2.1 == "zero_sign"

-- A tie-down above the addition closes it; the addition alone, or beside its tie-down, is open.
#guard seesSign added [1] && !seesSign (.project added [.tieDown 1]) [2] &&
  seesSign (.project added [.tieDown 1]) [1, 2]
-- What stands above the addition may tell the zeros apart: `1 / (x + 0.0)`, within the column
-- or between the column and its tie-down.
#guard seesSign (.project (added (.bin .fdiv (.lit (.float FloatCode.one))
    (.bin .fadd (.field 0) (.lit (.float 0))))) [.tieDown 1]) [2] &&
  seesSign (.project (.project added
    [.bin .fdiv (.lit (.float FloatCode.one)) (.field 1)]) [.tieDown 2]) [3]
-- A comparison with a literal reads the class; another condition may not.
#guard !seesSign (.filter added (.bin .lt (.field 1) (.lit (.float FloatCode.one)))) [0] &&
  seesSign (.filter added (.bin .lt (.bin .fatan2 (.field 1) (.field 0)) (.lit (.float 0)))) [0]
-- `MIN` of the column itself passes the class on, `MIN` of a function of it does not.
#guard
  let least (e : Expr) : Rel :=
    .project (.aggregate added [] [{ fn := .min, arg := e }]) [.tieDown 0]
  !seesSign (least (.field 1)) [1] && seesSign (least (.bin .fdiv (.field 0) (.field 1))) [1]
end liveReadsExamples

/-- The reads `"depends"` reports for a `--contract` request: those that can
reach the output, or raise; none without a transformation. With `tied`, those that still
can where a tie-down stands above every output column. -/
def dependsReads (P : Parsed) (tied : Bool := false) : Except String (Option (List Read)) := do
  let some ⟨_, plan, cat, A, F, _, _, T⟩ := P.I? | return none
  let w := plan.typed
  let ps := Write.planSchemas w
  let keys := doubleKeys ps cat w.root
  -- The condition the decision reads, `Rel.nonEmptyAbsorbs`'s.
  let empty := (aggNodes plan.root).any fun (r, ms) => ms.any fun (held, m) =>
    (m.fn = .sum || m.fn = .fsum || m.fn = .avg) &&
      !m.nonEmptyAbsorbs (r.aeval cat A F T) (r.facts cat F T) held
  let ctx := exprCtx ps cat A F T w.root
  let cmp := ctx.any fun (e, cols, _) => cmpDouble cols e
  let minMod := ctx.any fun (e, _, env) => (subExprs e).any (minModPossible env)
  let lists := listOrders ps cat w.root
  let zeros := zeroOrders ps cat w.root
  -- Error-side options count wherever they are met (an engine may evaluate a
  -- column nothing reads, and raise); the others where they reach the output.
  -- Without its repeats: a read per call, and every read is looked up in it (#1902).
  let out := List.range (plan.root.arity cat)
  let live := (if tied then liveReads cat A F T plan.root [] out
    else liveReads cat A F T plan.root out []).eraseDups
  let raises (o : String) : Bool :=
    (Profile.reference.tools.find? (·.option == o)).any (·.tool == .raise)
  let reads := (plan.root.reads.filter fun p => raises p.2.1 || live.contains p).filter
    fun (g, o, _) =>
    !(g == "rel.keys" && !keys) && !(o == "empty_group_aggregates" && !empty) &&
      !(g == "cmp" && !cmp) &&
      !(o == "min_mod_neg_one" && !minMod) && !(o == "list_null_order" && !lists) &&
      !(g == "agg.order" && o == "zero_sign" && !zeros)
  return some (reads ++ kindReads ps cat w.root)

/-- `"depends"` of a `--contract` request. -/
def depends (P : Parsed) : Except String Json :=
  return ((← dependsReads P).map readsJson).getD .null

end Substrait.Epsilon
