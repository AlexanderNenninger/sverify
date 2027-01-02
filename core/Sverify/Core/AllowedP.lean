import Sverify.Core.Allowed
import Sverify.Core.Options
import Sverify.Core.Scopes

/-!
# What a profile allows (#444, step 1c)

`Rel.Allowed` is the reference's relation. `Rel.AllowedP t` is the same
relation with every choice point read from a profile's table `t`
(`core/Sverify/Core/Options.lean`):

* a call takes the reference's value, or, where `t` allows a behaviour of
  one of its group's options that the reference does not and the call is in
  that option's scope (`optionScope`, D34), a value of that behaviour
  (`Impl.Within`). The values of those behaviours are not modelled yet, so
  such a call may take any value there: an over-approximation that each
  engine profile narrows as its behaviours get their semantics (step 3a);
* `agg_nulls` lets a `FIRST`, `LAST` or list keep the NULLs among its values
  (`Measure.KeptP`), and `tie_pick` lets a `FIRST` or `LAST` give another
  member of the class of the value it picks (`AggFn.TieOpen`), since a measure
  takes its rows in any order that keeps its sort (`callInterpreted`);
* `sum_order`, `stat_algo` and `quantile_interp` give the doubles a `SUM`,
  `AVG`, statistical aggregate or `QUANTILE_CONT` may return;
* `null_order` gives an `ORDER BY` key's NULL placement, from the key's own
  where it states one; `clustered` allows a clustered key's groups in any
  order.

Three theorems:

* `Rel.AllowedP_mono`: a table that allows no more (`ProfileTable.Le`) allows
  no more results. Its premise is decidable (`ProfileTable.le_of_leB`).
* `Rel.allowedP_reference`: under `Profile.reference.table`, `AllowedP` is
  `Rel.Allowed`, so `Rel.eval_allowed`, `Rel.allowed_perm_eval` and
  `Rel.Refines` hold of it as they are.
* `Rel.allowed_core`: hence everything the reference allows the core allows.

`Rel.RefinesP` is `⊑` on (profile, plan) pairs (`docs/core-semantics.md`,
"Translations between profiles"), on results; raise sets come with the
engine profiles of step 3. -/

namespace Substrait
variable [Boxes.Ambient]

/-! ## The relational options' behaviours -/

/-- The doubles an engine's `SUM` of `vs` may give when it adds in an order
of its own: the values added one by one in any order, or two such sums of a
split of `vs` added together (a two-phase or a tree sum). The reference does
not (D25); `float-bounds` bounds this set's distance from it
(`epsilon_sum_cr`). -/
inductive FloatSums : List Value → Int → Prop
  | seq {vs ws : List Value} : ws.Perm vs → FloatSums vs (floatSum ws)
  | split {vs xs ys : List Value} {a b : Int} : vs.Perm (xs ++ ys) → FloatSums xs a →
      FloatSums ys b → FloatSums vs (FloatCode.fadd a b)

/-- `Σ |xᵢ|` over the doubles among `vs`, in units of `2⁻¹⁰⁷⁴`. -/
def scaledAbsSum : List Value → Nat
  | [] => 0
  | .float c :: vs => (FloatCode.scaled c).natAbs + scaledAbsSum vs
  | _ :: vs => scaledAbsSum vs

set_option exponentiation.threshold 2100 in
/-- **The bound every engine summation order meets (D35).** On `n ≤ 2³²`
finite doubles whose `2 · Σ(|xᵢ| + 2⁻¹⁰²²)` stays below the largest double,
a sum `c` is finite and within `(γₙ + u) · Σ(|xᵢ| + 2⁻¹⁰²²)` of the exact sum,
`u = 2⁻⁵³`, `γₙ = nu / (1 − nu)`: in units of `2⁻¹⁰⁷⁴` and multiplied out,
an exact inequality on integers. `float-bounds` proves it of every order the
engines' facts record (`StdModel.Summed.near`: trees, a sequential sum,
Kahan's, a constant run's `fl(k · x)`). For the orders with a shape
(`FloatSums`) `float-bounds/FloatBridge/Sums.lean` proves it
(`FloatSums.sumBound`); for Kahan's and a constant run it is trusted
(docs/trusted-base.md) until #1196 writes those algorithms on codes.
`SumBound` states it of the codes as they are and of the canonical codes
(ruling 242). -/
def SumBoundRaw (vs : List Value) (c : Int) : Prop :=
  (∀ x, Value.float x ∈ vs → FloatCode.IsFin x) → vs.length ≤ 2 ^ 32 →
    2 * (scaledAbsSum vs + vs.length * 2 ^ 52) ≤ FloatCode.maxMag →
    FloatCode.IsFin c ∧
      (FloatCode.scaled c - exactSum vs).natAbs * (2 ^ 53 * (2 ^ 53 - vs.length)) ≤
        (vs.length * 2 ^ 53 + (2 ^ 53 - vs.length)) * (scaledAbsSum vs + vs.length * 2 ^ 52)

/-- D35's bound of a sum `c` of `vs`, of the codes as they are and of the
canonical codes (D35, amended 2026-11-21, ruling 242): IEEE addition treats
`-0.0` and `+0.0` alike but for the sign of a zero result, so an engine's sum
of `vs` is, up to `canon`, a sum in the same order of the canonical values,
which `SumBoundRaw` bounds. A group holding `-0.0` meets the second clause's
premise where it fails the first's (`IsFin` excludes `-0.0`'s code). The first
clause reads the sum's own code, so it excludes a sum of `-0.0` over values without
one: rounding to nearest gives `-0.0` only from `-0.0`s. -/
def SumBound (vs : List Value) (c : Int) : Prop :=
  SumBoundRaw vs c ∧ SumBoundRaw (vs.map Value.canonV) (FloatCode.canon c)

/-- Every value of `vs` a finite double that is an integer, and
`Σ |vᵢ| ≤ 2⁵³`: a sum of them, in any order, adds exactly (D35, amended
2026-11-19). The values are read by their canonical codes, so `-0.0` is the integer
`0` (#4441, ruling 510). -/
def SmallInts (vs : List Value) : Prop :=
  (∀ v ∈ vs.map Value.canonV,
    ∃ c, v = .float c ∧ FloatCode.IsFin c ∧ ∃ k : Int, FloatCode.scaled c = k * FloatCode.unitK) ∧
    scaledAbsSum (vs.map Value.canonV) ≤ 2 ^ 53 * FloatCode.unitK

/-- The doubles a `SUM` of `vs` gives under a `sum_order` behaviour: the
correctly rounded exact sum for `EXACT`, the reference's (D25); for every
other behaviour a sum within `SumBound` (D35) and, where the behaviour has
one, of its shape: a tree (`ANY`, `PAIRWISE`) or a sequential sum in some
order (`SEQUENTIAL`). Kahan's compensated sum (`COMPENSATED`) and a constant
run's product (`SCALED_CONSTANT`) are the bound and exactness on small
integers (D35, amended 2026-11-19): where `vs` are `SmallInts`, the exact
sum. The shapes prove that (`SumOrder.int_exact`); for these two, the
algorithms on codes (`kahanSum`, `FloatSumsK`) meet both clauses
(`float-bounds/FloatBridge/Orders.lean`, #1196). -/
def SumOrder (b : Behaviour) (vs : List Value) (c : Int) : Prop :=
  if b = "EXACT" then c = floatSumCR vs
  else SumBound vs c ∧
    if b = "ANY" ∨ b = "PAIRWISE" then FloatSums vs c
    else if b = "SEQUENTIAL" then ∃ ws, ws.Perm vs ∧ c = floatSum ws
    else SmallInts vs → FloatCode.canon c = FloatCode.canon (floatSumCR vs)

/-- The doubles an `AVG` of `vs` gives under a `sum_order` behaviour: the
exact mean rounded once for `EXACT`, else a sum `SumOrder` allows divided by
the count. -/
def AvgOrder (b : Behaviour) (vs : List Value) (c : Int) : Prop :=
  if b = "EXACT" then c = floatAvgCR vs
  else ∃ s, SumOrder b vs s ∧ c = FloatCode.fdiv s (FloatCode.ofInt vs.length)

/-- What a statistical aggregate gives under a `stat_algo` behaviour: the
exact moments rounded once for `EXACT`, the reference's (D30). An engine's
own algorithm is not modelled here: it meets the generic properties
(`StatProps`), which is all this allows of it, at Chan's constants for
`WELFORD_CHAN` and Schubert and Gertz's for `SCHUBERT_GERTZ` (ruling 271). -/
def StatAlgo (b : Behaviour) (f : AggFn) (vs : List Value) (v : Value) : Prop :=
  if b = "EXACT" then v = f.apply vs
  else if b = "GENERIC" ∨ b = "WELFORD_CHAN" then StatProps .chan f vs v
  else if b = "SCHUBERT_GERTZ" then StatProps .sg f vs v else True

/-- What `lo + (hi − lo)·w` (`LINEAR_DIFF`) gives beyond a
double between the neighbours `nb`, each value conditioned on them: NaN where
`lo` is `-∞` and `hi` is greater (`hi − lo` is `+∞`, and `-∞ + ∞·w` is NaN),
and `+∞` where `hi − lo` overflows to `+∞` (`[-1e308, 1e308]` gives `+∞` at
every fraction between, polars-quantile, spark-quantile). -/
def contDiffExtra (nb : Option (Int × Int × Int)) (v : Value) : Prop :=
  match nb with
  | some (l, h, _) =>
      (v = .float FloatCode.nan ∧ l = FloatCode.negInf ∧ FloatCode.canon l < FloatCode.canon h) ∨
      (v = .float FloatCode.posInf ∧ FloatCode.fsub h l = FloatCode.posInf)
  | none => False

/-- What the interpolation `lo·(1 − w) + hi·w` in doubles gives beyond a double between the
neighbours `nb`: an ulp above `hi` or below `lo` (the weight `1 − w` rounds
where `lo` is the first value, finding B of duckdb-quantile-cont-interpolation).
The fact's condition "`lo` is the group's first value" is left out on purpose:
at later positions the weight `1 − w` is exact (`w` is a multiple of 2^-52
below 1), but the two products and the sum still round, and no proof excludes
an ulp there. Sampling found none (190,880 groups). -/
def contLinearExtra (nb : Option (Int × Int × Int)) (v : Value) : Prop :=
  match nb with
  | some (l, h, _) => v = .float (FloatCode.nextUp h) ∨ v = .float (FloatCode.nextDown l)
  | none => False

/-- What `QUANTILE_CONT` gives under a `quantile_interp` behaviour. `BETWEEN`
(the reference) is a double between the neighbours of the exact position.
`LINEAR` (duckdb-quantile-cont-interpolation) takes the neighbours of its double
position (`RN = (n − 1)·q` in doubles, `contNeighboursD`), and is a double
between them or an ulp past them (`contLinearExtra`).
`LINEAR_DIFF` (polars-quantile, spark-quantile) takes the same neighbours, and is a double
between them or what the difference `hi − lo` makes of an infinite or
overflowing pair (`contDiffExtra`). -/
def QuantInterp (b : Behaviour) (num scale : Nat) (vs : List Value) (v : Value) : Prop :=
  if b = "BETWEEN" then contAllowed num scale (sortVals vs) v
  else if b = "LINEAR" then
    contAllowedOf (contNeighboursD num scale (sortVals vs)) v ∨
      contLinearExtra (contNeighboursD num scale (sortVals vs)) v
  else if b = "LINEAR_DIFF" then
    contAllowedOf (contNeighboursD num scale (sortVals vs)) v ∨
      contDiffExtra (contNeighboursD num scale (sortVals vs)) v
  else True

-- The double position of `LINEAR_DIFF` misses a whole exact position by an
-- ulp for some `q` (polars-quantile, spark-quantile): `n = 26`, `q = 0.28`
-- lands above it, `n = 51`, `q = 0.58` below.
#guard ((contNeighboursD 28 2 ((List.range 26).map fun i => .float (FloatCode.ofInt (Int.ofNat i)))).map
  fun (l, h, _) => (l, h)) = some (FloatCode.ofInt 7, FloatCode.ofInt 8)
#guard ((contNeighboursD 58 2 ((List.range 51).map fun i => .float (FloatCode.ofInt (Int.ofNat i)))).map
  fun (l, h, _) => (l, h)) = some (FloatCode.ofInt 28, FloatCode.ofInt 29)
#guard ((contNeighbours 28 2 ((List.range 26).map fun i => .float (FloatCode.ofInt (Int.ofNat i)))).map
  fun (l, h, _) => (l, h)) = some (FloatCode.ofInt 7, FloatCode.ofInt 7)
-- With the null count added inside the sum (polars-quantile): one null at `n = 26`, `q = 0.28` gives
-- `8.0` (pair `(7, 7)` over the values without it, inside `[s 7, s 8]`), four nulls
-- at `n = 51`, `q = 0.58` give `33.0` (pair `(29, 29)`).
#guard FloatCode.floorNat (FloatCode.fadd (contPosD 28 2 26) (FloatCode.ofInt 1)) = 8
  && FloatCode.ceilNat (FloatCode.fadd (contPosD 28 2 26) (FloatCode.ofInt 1)) = 8
#guard FloatCode.floorNat (FloatCode.fadd (contPosD 58 2 51) (FloatCode.ofInt 4)) = 33
  && FloatCode.ceilNat (FloatCode.fadd (contPosD 58 2 51) (FloatCode.ofInt 4)) = 33
-- `q` is the nearest double at every scale: `fdiv 1 10^23` is not (`10^23` is not a double).
#guard FloatCode.fdiv (FloatCode.ofInt 1) (FloatCode.ofInt ((10 ^ 23 : Nat) : Int)) ≠
  FloatCode.ofDecimal 1 23
#guard contPosD 2800000000000000 16 26 = contPosD 28 2 26

/-- The options `AggFn.AllowedP` interprets. -/
def aggInterpreted : List String := ["sum_order", "stat_algo", "quantile_interp"]

/-- The options that open not every value (`ExtraAt`): `aggInterpreted`, and `tie_pick`, which
row of a tie `FIRST`, `LAST` or `MODE` takes. `Measure.PickP` takes the rows in any order that
keeps the measure's sort, so the first row read is one it allows already, and `AggFn.TieOpen`
reads the option for the member of the row's class (ruling 655, B3 and C1). -/
def callInterpreted : List String := "tie_pick" :: aggInterpreted

omit [Boxes.Ambient] in
theorem not_mem_aggInterpreted {o : String} (h : o ∉ callInterpreted) : o ∉ aggInterpreted :=
  fun hm => h (List.mem_cons_of_mem _ hm)

-- `tie_pick` has only these behaviours, each a row of the tie, and every aggregate that reads it
-- takes its rows in an order `Measure.PickP` chooses.
#guard (OptionSpec.find? "tie_pick").map (·.core) == some ["ANY_ROW", "FIRST_READ"]
#guard (Functions.all.filter fun f =>
  ((Functions.groups.lookup f.group).getD []).contains "tie_pick").all fun f =>
    match f.ctor with
    | some (.agg g) => g.sorts
    | some _ => false
    | none => true

/-- The relational options `Rel.AllowedI` reads a table at, by group: each
sort's `null_order` and `clustered` (`SortedP`, `NullsSortedP`), and a window
sum's `window_sum_algo` (`SlidingSum`). A function group's options are all read,
a call's through `CallExtra`, an aggregate's through `AggExtra` and
`aggInterpreted`, and `agg_nulls` at the measure, before its NULLs are dropped
(`MeasureExtra`, D78). At every other option a plan reads (a key's `zero_sign` and
`nan_equality`), `AllowedI` takes the reference's
behaviour, so a table must be within the reference there
(`ProfileTable.unmodelled`, ruling 289 N2). -/
def relInterpreted : List (String × String) :=
  [("rel.sort", "null_order"), ("rel.sort", "clustered"), ("win.agg", "window_sum_algo")]

/-- **An extra behaviour**: does `t` allow `c`, at its group's option `o` (one the aggregate
semantics does not interpret), a behaviour the reference does not? Both are read at the
behaviour the call itself asks for (`Ctor.asks`). An option that `c`'s group lists and where `t`
gives this call nothing extra moves no value of it. `extraAtB` decides it. -/
def ExtraAt (t : ProfileTable) (c : Functions.Ctor) (o : String) : Prop :=
  ∃ r, Functions.rowOf c = some r ∧ ∃ os, Functions.groups.lookup r.group = some os ∧
    o ∈ os ∧ o ∉ callInterpreted ∧ ∃ b ∈ t.allows r.group o (c.asks o),
      b ∉ Profile.reference.table.allows r.group o (c.asks o)

/-- `ExtraAt`, decidably. -/
def extraAtB (t : ProfileTable) (c : Functions.Ctor) (o : String) : Bool :=
  match Functions.rowOf c with
  | some r => match Functions.groups.lookup r.group with
    | some os => os.contains o && !callInterpreted.contains o &&
        (t.allows r.group o (c.asks o)).any fun b =>
          !(Profile.reference.table.allows r.group o (c.asks o)).contains b
    | none => false
  | none => false

omit [Boxes.Ambient] in
theorem extraAtB_iff {t : ProfileTable} {c : Functions.Ctor} {o : String} :
    extraAtB t c o = true ↔ ExtraAt t c o := by
  unfold extraAtB ExtraAt
  cases hr : Functions.rowOf c with
  | none => simp
  | some r =>
    cases hg : Functions.groups.lookup r.group with
    | none => simp [hg]
    | some os => simp [hg, and_assoc]

/-- Does `t` give a call of `c` on `args` an extra behaviour (`ExtraAt`) at an option whose
scope the call is in (D34)? Then the call may give another value than the reference's. At an
aggregate, `q` are its measure's `SUM` digits (`optionScope`). -/
def CallExtra (t : ProfileTable) (c : Functions.Ctor) (args : List Value)
    (q : Option Nat := some minSumDigits) : Prop :=
  ∃ o, ExtraAt t c o ∧ optionScope o c args q = true

/-- Does `t` allow an aggregate of `vs` a behaviour the reference does not,
at an option `AggFn.AllowedP` does not interpret (`overflow`, `avg_int_result`,
`empty_group_aggregates`, …), with `vs` in that option's scope (D34)? Then it
may give any value, as a call may. `q` are the measure's `SUM` digits
(`Measure.sumDigits`), which `overflow`'s scope reads (ruling 311). -/
abbrev AggExtra (t : ProfileTable) (f : AggFn) (q : Option Nat) (vs : List Value) : Prop :=
  CallExtra t (.agg f) vs q

/-- Does `t` allow `m`'s function a behaviour the reference does not at `empty_group_aggregates`,
over `rows` that hold no value of `m`? It is the one option of `AggExtra` that an aggregate reads
over a frame where the window's order decides its value (`WinFn.AllowedP`). -/
def Measure.EmptyExtra (t : ProfileTable) (m : Measure) (rows : Relation) (I : Impl) : Prop :=
  ExtraAt t (.agg m.fn) "empty_group_aggregates" ∧
    optionScope "empty_group_aggregates" (.agg m.fn) (m.inputs rows I) m.sumDigits = true

theorem Measure.EmptyExtra.aggExtra {t : ProfileTable} {m : Measure} {rows : Relation} {I : Impl}
    (h : m.EmptyExtra t rows I) : AggExtra t m.fn m.sumDigits (m.inputs rows I) := ⟨_, h⟩

theorem Measure.EmptyExtra.inputs_nil {t : ProfileTable} {m : Measure} {rows : Relation} {I : Impl}
    (h : m.EmptyExtra t rows I) : m.inputs rows I = [] := by
  have hs : (emptyReads (.agg m.fn) && (m.inputs rows I).isEmpty) = true := h.2
  simpa using (Bool.and_eq_true_iff.mp hs).2

/-- The argument's values on the rows `m` keeps, NULLs included: where
`agg_nulls` is read (D78), before `Measure.inputs` drops the NULLs. -/
def Measure.keptVals (m : Measure) (rows : Relation) (I : Impl) : List Value :=
  (m.kept rows I).map fun row => m.arg.eval row I

/-- The values `m` aggregates where an engine keeps the NULLs (D78): `Measure.inputs` without the
NULL drop. -/
def Measure.keptInputs (m : Measure) (rows : Relation) (I : Impl) : List Value :=
  if m.distinct then distinctVals (m.keptVals rows I) else m.keptVals rows I

/-- Does `t` allow `m`'s function a behaviour the reference does not at
`agg_nulls`, with a NULL among the values `m` keeps (D78)? Then the measure
may keep them (`Measure.KeptP`). `AggExtra` sees only `Measure.inputs`, which hold no NULL,
so the option is read here, at its scope (`optionScope "agg_nulls"`) over the
kept values. -/
def MeasureExtra (t : ProfileTable) (m : Measure) (rows : Relation) (I : Impl) : Prop :=
  ∃ r, Functions.rowOf (.agg m.fn) = some r ∧ ∃ os, Functions.groups.lookup r.group = some os ∧
    "agg_nulls" ∈ os ∧ (∃ b ∈ t.allows r.group "agg_nulls" [],
      b ∉ Profile.reference.table.allows r.group "agg_nulls" []) ∧
    optionScope "agg_nulls" (.agg m.fn) (m.keptVals rows I) = true

/-- What `m` may give where `t` lets it keep the NULLs among its values (`MeasureExtra`): what its
function gives over them, such as a NULL first value for `FIRST` (D78 as ruling 655 amends it). -/
def Measure.KeptP (t : ProfileTable) (m : Measure) (rows : Relation) (I : Impl) (v : Value) : Prop :=
  MeasureExtra t m rows I ∧ m.fn.Picks (m.keptInputs rows I) v

/-! ## Sorts -/

/-- The NULL placement a key asks for: none where it leaves it open. -/
def SortKey.nullPrefs (k : SortKey) : List Behaviour :=
  if k.nullsOpen then [] else [if k.nullsFirst then "NULLS_FIRST" else "NULLS_LAST"]

/-- May the key put NULLs first (`nf`) under `t`? -/
def NullOk (t : ProfileTable) (k : SortKey) (nf : Bool) : Prop :=
  (if nf then "NULLS_FIRST" else "NULLS_LAST") ∈ t.allows "rel.sort" "null_order" k.nullPrefs

/-- The orders `t` allows for a window's or a measure's sort on `keys`: a NULL
placement per key that `t` allows (`null_order`, as an `ORDER BY` reads it),
ties in any order. A clustered key's groups keep the key's direction, as
`Rel.Allowed` has them there (`sortLe`). -/
def NullsSortedP (t : ProfileTable) (keys : List SortKey) (out : Relation) : Prop :=
  ∃ nfs, Forall2 (NullOk t) keys nfs ∧
    out.Pairwise (sortLeWith Value.le (keys.zip nfs) · · = true)

/-- The orders `t` allows for an `ORDER BY` on `keys`: a NULL placement per
key that `t` allows, a clustered key's groups in any order (where `t` allows
clustering), ties in any order. -/
def SortedP (t : ProfileTable) (keys : List SortKey) (out : Relation) : Prop :=
  ∃ cmp, ValidCmp cmp ∧ ∃ nfs, Forall2 (NullOk t) keys nfs ∧
    (∀ k ∈ keys, k.clustered = true → "ADJACENT" ∈ t.allows "rel.sort" "clustered" []) ∧
    out.Pairwise (sortLeWith cmp (keys.zip nfs) · · = true)

/-- Does `t` allow a clustered key's groups to stand together (`SortedP`)? -/
def ProfileTable.clusters (t : ProfileTable) : Bool :=
  (t.allows "rel.sort" "clustered" []).contains "ADJACENT"

/-! ## Aggregates -/

/-- `AggFn.Allowed` with the choices of `t` at the options it interprets. -/
def AggFn.AllowedChoice (t : ProfileTable) (f : AggFn) (vs : List Value) (v : Value) : Prop :=
  match f with
  | .fsum => if vs = [] then v = .null else
      ∃ b ∈ t.allows "agg.fsum" "sum_order" [], ∃ c, SumOrder b vs c ∧ v = .float c
  | .avg => if vs = [] then v = .null else
      ∃ b ∈ t.allows "agg.fsum" "sum_order" [], ∃ c, AvgOrder b vs c ∧ v = .float c
  | .var _ _ => ∃ b ∈ t.allows "agg.var" "stat_algo" [], StatAlgo b f vs v
  | .cov _ | .corr => ∃ b ∈ t.allows "agg.stat" "stat_algo" [], StatAlgo b f vs v
  | .quantile true num scale => if vs = [] then v = .null else
      ∃ b ∈ t.allows "agg.quant" "quantile_interp" [], QuantInterp b num scale vs v
  | _ => f.Picks vs v

/-- `AggFn.Allowed` with the choices of `t`, or any value where `t` allows a
behaviour this does not model (`AggExtra`). -/
def AggFn.AllowedP (t : ProfileTable) (f : AggFn) (q : Option Nat) (vs : List Value)
    (v : Value) : Prop :=
  f.AllowedChoice t vs v ∨ AggExtra t f q vs

-- Every function that reads `agg_nulls` picks from its values, under any table: `Measure.KeptP`
-- leaves out none of its choices (ruling 655, B2).
example (t : ProfileTable) (vs : List Value) (v : Value) :
    (∀ last, (AggFn.pick last).AllowedChoice t vs v ↔ (AggFn.pick last).Picks vs v) ∧
      (AggFn.collect.AllowedChoice t vs v ↔ AggFn.collect.Picks vs v) :=
  ⟨fun _ => .rfl, .rfl⟩
#guard ((Functions.all.filter fun f =>
    ((Functions.groups.lookup f.group).getD []).contains "agg_nulls").map (·.ctor)) ==
  [some (.agg .collect), some (.agg (.pick false)), some (.agg (.pick true))]

/-- The value `m` picks from `rows`, with the choices of `t` and the functions of `I`, in an
order `t` allows. -/
def Measure.PickP (t : ProfileTable) (I : Impl) (m : Measure) (rows : Relation)
    (v : Value) : Prop :=
  ∃ s, s.Perm rows ∧ (m.fn.sorts = true → NullsSortedP t m.sort s) ∧
    (m.fn.AllowedP t m.sumDigits (m.inputs s I) v ∨ m.KeptP t s I v)

/-- Does `t` allow `FIRST` or `LAST` a behaviour at `tie_pick` that the reference doesn't? Then the
engine may give another member of the class of the value it picks (`Measure.SameClass`), such as the
canonical value of a list or a struct (`duckdb-first-last-ties`; ruling 655, C1). -/
def AggFn.TieOpen (t : ProfileTable) (f : AggFn) : Prop :=
  (∃ last, f = .pick last) ∧ ∃ b ∈ t.allows "agg.first" "tie_pick" [],
    b ∉ Profile.reference.table.allows "agg.first" "tie_pick" []

/-- `AggFn.TieOpen`, decidably. -/
def AggFn.tieOpenB (t : ProfileTable) (f : AggFn) : Bool :=
  f matches .pick _ && (t.allows "agg.first" "tie_pick" []).any fun b =>
    !(Profile.reference.table.allows "agg.first" "tie_pick" []).contains b

omit [Boxes.Ambient] in
theorem AggFn.tieOpenB_iff {t : ProfileTable} {f : AggFn} : f.tieOpenB t = true ↔ f.TieOpen t := by
  cases f <;> simp [tieOpenB, TieOpen]

/-- `v` is in the class of `w` (`Value.canonV`): one of the values `m` keeps, before a `DISTINCT`
takes one of each class, or the class's canonical value. -/
def Measure.SameClass (m : Measure) (rows : Relation) (I : Impl) (w v : Value) : Prop :=
  v.canonV = w.canonV ∧ (v ∈ m.keptVals rows I ∨ v = w.canonV)

/-- `Measure.Allowed` with the choices of `t` and the functions of `I`: the value `m` picks, or
where `t` leaves it open another of its class. -/
def Measure.AllowedP (t : ProfileTable) (I : Impl) (m : Measure) (rows : Relation)
    (v : Value) : Prop :=
  ∃ w, m.PickP t I rows w ∧ (v = w ∨ m.fn.TieOpen t ∧ m.SameClass rows I w v)

theorem Measure.PickP.allowed {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {v : Value} (h : m.PickP t I rows v) : m.AllowedP t I rows v := ⟨v, h, .inl rfl⟩

/-- Where `t` leaves no member open, a measure gives the value it picks. -/
theorem Measure.AllowedP.pick {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {v : Value} (hn : ¬m.fn.TieOpen t) (h : m.AllowedP t I rows v) : m.PickP t I rows v :=
  let ⟨_, hw, hv⟩ := h; (hv.resolve_right fun h => hn h.1) ▸ hw

/-- What a measure may give is in the class of a value it picks. -/
theorem Measure.AllowedP.canon {t : ProfileTable} {I : Impl} {m : Measure} {rows : Relation}
    {v : Value} (h : m.AllowedP t I rows v) : ∃ w, m.PickP t I rows w ∧ v.canonV = w.canonV :=
  let ⟨w, hw, hv⟩ := h; ⟨w, hw, hv.elim (· ▸ rfl) (·.2.1)⟩

/-- The values a measure keeps don't depend on the order of its rows. -/
theorem Measure.keptVals_perm (m : Measure) (I : Impl) {xs ys : Relation} (h : xs.Perm ys) :
    (m.keptVals xs I).Perm (m.keptVals ys I) := by
  unfold Measure.keptVals Measure.kept; split
  · exact h.map _
  · exact (h.filter _).map _

theorem Measure.SameClass.perm {m : Measure} {I : Impl} {xs ys : Relation} (h : xs.Perm ys)
    {w v : Value} (hc : m.SameClass xs I w v) : m.SameClass ys I w v :=
  ⟨hc.1, hc.2.imp_left (m.keptVals_perm I h).mem_iff.mp⟩

/-- `aggAllowed` with the choices of `t` and the functions of `I`. -/
def aggAllowedP (t : ProfileTable) (I : Impl) (gs : List Expr) (ms : List Measure)
    (rows out : Relation) : Prop :=
  if gs.isEmpty then ∃ vs, out = [vs] ∧ Forall2 (fun m v => m.AllowedP t I rows v) ms vs
  else ∃ ks, IsReps Row.canon (rows.map fun row => groupKey gs row I) ks ∧
    Forall2 (fun k row => ∃ vs, row = k ++ vs ∧
      Forall2 (fun m v => m.AllowedP t I (groupRows gs rows k I) v) ms vs) ks out

/-! ## Windows -/

/-- Is `m` a double `SUM` or `AVG` over a frame that `t` lets the engine keep
as a sliding sum, adding the rows entering the frame and subtracting those
leaving it (`window_sum_algo = SLIDING`, #1032)? Such a sum is no sum of the
frame's values, and may give any value. -/
def SlidingSum (t : ProfileTable) (m : Measure) : Prop :=
  (m.fn = .fsum ∨ m.fn = .avg) ∧ "SLIDING" ∈ t.allows "win.agg" "window_sum_algo" []

/-- What a window function may give at `x`, from its partition's rows before
(`pb`) and after (`pa`) it, under `t`. An order-free aggregate over the frame
takes its measure's choice (`Measure.AllowedP`), as a grouped aggregate does:
a double `SUM` or `AVG` any sum `sum_order` allows, a `MIN` or `MAX` any
member of its class (D45). Every other aggregate gives what the reference
allows (`WinFn.Allowed`), or what it gives with the NULLs its measure skips where
`t` lets it keep them (`Measure.KeptP`, #4441 W20): `FIRST` over a frame that starts
with one. Where `t` leaves the member of the class open (`AggFn.TieOpen`), `FIRST` and `LAST`
may give another one, as over a group, such as the canonical value of a list or a struct
(ruling 655, E8). Over a frame of no values it may give any value where `t` allows a behaviour
at `empty_group_aggregates` that the reference doesn't (`Measure.EmptyExtra`), such as the empty
string for `STRING_AGG`. Every other window function gives its value. The frame's rows come from the
window's own columns, so the measure reads them with Lean's functions, as
`WinFn.valueIn` does.

Left out: `tie_pick` and `tie_order`, which a grouped aggregate reads through `AggExtra`. A
frame's rows come in the window's order, so its aggregate breaks no tie of its own (ruling
513). -/
def WinFn.AllowedP (t : ProfileTable) (pb : List Row) (x : Row) (pa : List Row) (f : WinFn)
    (v : Value) : Prop :=
  match f with
  | .agg m sort fr =>
    if m.orderFree then m.AllowedP t Impl.lean (fr.rows sort pb x pa) v ∨ SlidingSum t m
    else (∃ w, (f.Allowed pb x pa w ∨ m.KeptP t (fr.rows sort pb x pa) Impl.lean w) ∧
      (v = w ∨ m.fn.TieOpen t ∧ m.SameClass (fr.rows sort pb x pa) Impl.lean w v)) ∨
      m.EmptyExtra t (fr.rows sort pb x pa) Impl.lean
  | _ => v = f.valueIn pb x pa

/-- `windowRows` with each function's value one `WinFn.AllowedP` allows. -/
abbrev windowRowsP (t : ProfileTable) := windowRowsWith (WinFn.AllowedP t)

/-! ## Calls -/

/-- The functions `I` are ones `t` allows: each call gives the reference's
value, unless `t` allows it another behaviour in whose option's scope it is. -/
def Impl.Within (t : ProfileTable) (I : Impl) : Prop :=
  (∀ f v, I.un f v = f.apply v ∨ CallExtra t (.un f) [v]) ∧
    ∀ f v w, I.bin f v w = f.apply v w ∨ CallExtra t (.bin f) [v, w]

/-- Lean's functions are within every table. -/
theorem Impl.lean_within (t : ProfileTable) : Impl.lean.Within t :=
  ⟨fun _ _ => .inl rfl, fun _ _ _ => .inl rfl⟩

/-! ## Plans -/

/-- `Rel.Allowed` with the choices of `t` and the functions of `I`. -/
def Rel.AllowedI (t : ProfileTable) (I : Impl) (cat : Catalog) : Rel → Relation → Prop
  | .read tb, out => out.Perm (cat tb).rows
  | .values _ rows, out => out.Perm rows
  | .filter r c, out => ∃ i, r.AllowedI t I cat i ∧ out = i.filter fun row => (c.eval row I).isTrue
  | .project r es, out => ∃ i, r.AllowedI t I cat i ∧
      out = i.map fun row => row ++ es.map (·.eval row I)
  | .emit r m, out => ∃ i, r.AllowedI t I cat i ∧ out = i.map fun row => m.map (row.getD · .null)
  | .cross a b, out => ∃ x y, a.AllowedI t I cat x ∧ b.AllowedI t I cat y ∧
      out.Perm (crossRows x y)
  | .join a b .inner on, out => ∃ x y, a.AllowedI t I cat x ∧ b.AllowedI t I cat y ∧
      out.Perm ((crossRows x y).filter fun row => (on.eval row I).isTrue)
  | .join a b .left on, out => ∃ x y, a.AllowedI t I cat x ∧ b.AllowedI t I cat y ∧
      out.Perm (x.flatMap fun row => leftJoinRow on (b.arity cat) y row I)
  | .fetch r off cnt, out => ∃ i, r.AllowedI t I cat i ∧ out = match cnt with
      | none => i.drop off
      | some n => (i.drop off).take n
  | .unionAll a b, out => ∃ x y, a.AllowedI t I cat x ∧ b.AllowedI t I cat y ∧ out.Perm (x ++ y)
  | .window r part sort fns, out => ∃ i, r.AllowedI t I cat i ∧ ∃ s, s.Perm i ∧
      NullsSortedP t sort s ∧ ∃ o, out.Perm o ∧ windowRowsP t part fns [] s o
  | .semi a b anti on, out => ∃ x y, a.AllowedI t I cat x ∧ b.AllowedI t I cat y ∧
      out.Perm (x.filter fun row => hasMatch on y row I != anti)
  | .orderBy r keys, out => ∃ i, r.AllowedI t I cat i ∧ out.Perm i ∧ SortedP t keys out
  | .distinct r, out => ∃ i, r.AllowedI t I cat i ∧ ∃ d, IsReps Row.canon i d ∧ out.Perm d
  | .aggregate r gs ms, out => ∃ i, r.AllowedI t I cat i ∧ ∃ o, out.Perm o ∧
      aggAllowedP t I gs ms i o
  | .unnest r c, out => ∃ i, r.AllowedI t I cat i ∧ out.Perm (i.flatMap (unnestRow c))

/-- **The results the profile `t` allows** for `r` on `cat`: those of some
functions `t` allows. -/
def Rel.AllowedP (t : ProfileTable) (cat : Catalog) (r : Rel) (out : Relation) : Prop :=
  ∃ I, I.Within t ∧ r.AllowedI t I cat out

/-! ## Monotonicity -/

section Mono
variable {t u : ProfileTable} (h : t.Le u)
include h

omit [Boxes.Ambient] in
theorem ExtraAt.mono {c : Functions.Ctor} {o : String} : ExtraAt t c o → ExtraAt u c o :=
  fun ⟨r, hr, os, hos, ho, hi, b, hb, hn⟩ => ⟨r, hr, os, hos, ho, hi, b, h _ _ _ _ hb, hn⟩

theorem AggExtra.mono {f : AggFn} {q : Option Nat} {vs : List Value} :
    AggExtra t f q vs → AggExtra u f q vs := fun ⟨o, hx, hs⟩ => ⟨o, hx.mono h, hs⟩

theorem Measure.EmptyExtra.mono {m : Measure} {rows : Relation} {I : Impl} :
    m.EmptyExtra t rows I → m.EmptyExtra u rows I := And.imp_left (ExtraAt.mono h)

theorem MeasureExtra.mono {m : Measure} {rows : Relation} {I : Impl} :
    MeasureExtra t m rows I → MeasureExtra u m rows I :=
  fun ⟨r, hr, os, hos, ho, ⟨b, hb, hn⟩, hs⟩ => ⟨r, hr, os, hos, ho, ⟨b, h _ _ _ _ hb, hn⟩, hs⟩

theorem AggFn.AllowedChoice.mono {f : AggFn} {vs : List Value} {v : Value} :
    f.AllowedChoice t vs v → f.AllowedChoice u vs v := by
  have hb : ∀ {g o : String} {P : Behaviour → Prop}, (∃ b ∈ t.allows g o [], P b) →
      ∃ b ∈ u.allows g o [], P b := fun ⟨b, hb, rest⟩ => ⟨b, h _ _ _ _ hb, rest⟩
  intro hf
  cases f
  case quantile cont num scale =>
    cases cont
    · exact hf
    · simp only [AggFn.AllowedChoice] at hf ⊢
      split at hf
      · rw [ite_eq_left_of_eq_true _ _ (eq_true (by assumption))]; exact hf
      · rw [ite_eq_right_of_eq_false _ _ (eq_false (by assumption))]; exact hb hf
  case fsum | avg =>
    simp only [AggFn.AllowedChoice] at hf ⊢
    split at hf
    · rw [ite_eq_left_of_eq_true _ _ (eq_true (by assumption))]; exact hf
    · rw [ite_eq_right_of_eq_false _ _ (eq_false (by assumption))]; exact hb hf
  case var | cov | corr => exact hb hf
  all_goals exact hf

theorem AggFn.AllowedP.mono {f : AggFn} {q : Option Nat} {vs : List Value} {v : Value} :
    f.AllowedP t q vs v → f.AllowedP u q vs v :=
  Or.imp (AggFn.AllowedChoice.mono h) (AggExtra.mono h)

omit [Boxes.Ambient] in
theorem NullsSortedP.mono {keys : List SortKey} {out : Relation} :
    NullsSortedP t keys out → NullsSortedP u keys out := fun ⟨nfs, hn, hs⟩ =>
  ⟨nfs, Forall2.imp (fun _ _ hk => h _ _ _ _ hk) hn, hs⟩

omit [Boxes.Ambient] in
theorem AggFn.TieOpen.mono {f : AggFn} : f.TieOpen t → f.TieOpen u :=
  fun ⟨hf, b, hb, hn⟩ => ⟨hf, b, h _ _ _ _ hb, hn⟩

theorem Measure.AllowedP.mono {I : Impl} {m : Measure} {rows : Relation} {v : Value} :
    m.AllowedP t I rows v → m.AllowedP u I rows v := fun ⟨w, ⟨s, hs, hsort, hf⟩, hv⟩ =>
  ⟨w, ⟨s, hs, fun hm => NullsSortedP.mono h (hsort hm),
    hf.imp (AggFn.AllowedP.mono h) (And.imp_left (MeasureExtra.mono h))⟩,
    hv.imp_right (And.imp_left (AggFn.TieOpen.mono h))⟩

theorem aggAllowedP.mono {I : Impl} {gs : List Expr} {ms : List Measure} {rows out : Relation} :
    aggAllowedP t I gs ms rows out → aggAllowedP u I gs ms rows out := by
  unfold aggAllowedP
  split
  · rintro ⟨vs, rfl, hv⟩
    exact ⟨vs, rfl, Forall2.imp (fun _ _ => Measure.AllowedP.mono h) hv⟩
  · rintro ⟨ks, hks, hk⟩
    exact ⟨ks, hks, Forall2.imp (fun _ _ ⟨vs, hrow, hv⟩ =>
      ⟨vs, hrow, Forall2.imp (fun _ _ => Measure.AllowedP.mono h) hv⟩) hk⟩

theorem WinFn.AllowedP.mono {pb : List Row} {x : Row} {pa : List Row} {f : WinFn} {v : Value} :
    f.AllowedP t pb x pa v → f.AllowedP u pb x pa v := by
  cases f <;> simp only [WinFn.AllowedP] <;> try exact id
  split
  · exact Or.imp (Measure.AllowedP.mono h) fun ⟨hf, hb⟩ => ⟨hf, h _ _ _ _ hb⟩
  · exact Or.imp (fun ⟨w, hw, hv⟩ => ⟨w, hw.imp id (And.imp_left (MeasureExtra.mono h)),
      hv.imp_right (And.imp_left (AggFn.TieOpen.mono h))⟩) (Measure.EmptyExtra.mono h)

theorem windowRowsP.mono {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {out : Relation},
      windowRowsP t part fns before s out → windowRowsP u part fns before s out
  | _, [], _, ho => ho
  | _, _ :: _, _, ⟨vs, rest, he, hv, hr⟩ =>
    ⟨vs, rest, he, Forall2.imp (fun _ _ => WinFn.AllowedP.mono h) hv, windowRowsP.mono hr⟩

omit [Boxes.Ambient] in
theorem SortedP.mono {keys : List SortKey} {out : Relation} :
    SortedP t keys out → SortedP u keys out := fun ⟨cmp, hc, nfs, hn, hcl, hs⟩ =>
  ⟨cmp, hc, nfs, Forall2.imp (fun _ _ hk => h _ _ _ _ hk) hn,
    fun k hk hck => h _ _ _ _ (hcl k hk hck), hs⟩

theorem Impl.Within.mono {I : Impl} : I.Within t → I.Within u := by
  have hx : ∀ c args, CallExtra t c args → CallExtra u c args :=
    fun _ _ ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩ =>
      ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, h _ _ _ _ hb, hn⟩⟩, hs⟩
  exact fun ⟨hu, hb⟩ => ⟨fun f v => (hu f v).imp_right (hx _ _),
    fun f v w => (hb f v w).imp_right (hx _ _)⟩

theorem Rel.AllowedI.mono {I : Impl} {cat : Catalog} :
    ∀ {r : Rel} {out : Relation}, r.AllowedI t I cat out → r.AllowedI u I cat out
  | .read _, _, ho | .values _ _, _, ho => ho
  | .filter _ _, _, ⟨i, hi, ho⟩ | .project _ _, _, ⟨i, hi, ho⟩ | .emit _ _, _, ⟨i, hi, ho⟩
  | .fetch _ _ _, _, ⟨i, hi, ho⟩ | .distinct _, _, ⟨i, hi, ho⟩ | .unnest _ _, _, ⟨i, hi, ho⟩ =>
    ⟨i, Rel.AllowedI.mono hi, ho⟩
  | .cross _ _, _, ⟨x, y, hx, hy, ho⟩ | .unionAll _ _, _, ⟨x, y, hx, hy, ho⟩
  | .semi _ _ _ _, _, ⟨x, y, hx, hy, ho⟩ | .join _ _ .inner _, _, ⟨x, y, hx, hy, ho⟩
  | .join _ _ .left _, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, Rel.AllowedI.mono hx, Rel.AllowedI.mono hy, ho⟩
  | .window _ _ _ _, _, ⟨i, hi, s, hs, hsort, o, hp, ho⟩ =>
    ⟨i, Rel.AllowedI.mono hi, s, hs, NullsSortedP.mono h hsort, o, hp, windowRowsP.mono h ho⟩
  | .orderBy _ _, _, ⟨i, hi, hp, hs⟩ => ⟨i, Rel.AllowedI.mono hi, hp, SortedP.mono h hs⟩
  | .aggregate _ _ _, _, ⟨i, hi, o, hp, ha⟩ =>
    ⟨i, Rel.AllowedI.mono hi, o, hp, aggAllowedP.mono h ha⟩

/-- **Monotonicity**: a profile whose choices are within another's allows no
more results. -/
theorem Rel.AllowedP_mono {cat : Catalog} {r : Rel} {out : Relation} :
    r.AllowedP t cat out → r.AllowedP u cat out := fun ⟨I, hI, ho⟩ =>
  ⟨I, Impl.Within.mono h hI, Rel.AllowedI.mono h ho⟩

end Mono

/-! ## The reference -/

omit [Boxes.Ambient] in
/-- The reference's choices of the relational options. -/
theorem reference_allows_sum :
    Profile.reference.table.allows "agg.fsum" "sum_order" [] = ["EXACT"] := by
  decide +kernel
omit [Boxes.Ambient] in
theorem reference_allows_var :
    Profile.reference.table.allows "agg.var" "stat_algo" [] = ["EXACT"] := by decide +kernel
omit [Boxes.Ambient] in
theorem reference_allows_stat :
    Profile.reference.table.allows "agg.stat" "stat_algo" [] = ["EXACT"] := by decide +kernel
omit [Boxes.Ambient] in
theorem reference_allows_quant :
    Profile.reference.table.allows "agg.quant" "quantile_interp" [] = ["BETWEEN"] := by decide +kernel
omit [Boxes.Ambient] in
theorem reference_allows_window_sum :
    Profile.reference.table.allows "win.agg" "window_sum_algo" [] = ["RECOMPUTE"] := by
  decide +kernel
omit [Boxes.Ambient] in
theorem reference_allows_clustered :
    Profile.reference.table.allows "rel.sort" "clustered" [] = ["ADJACENT"] := by decide +kernel

theorem AggExtra.not_reference (f : AggFn) (q : Option Nat) (vs : List Value) :
    ¬AggExtra Profile.reference.table f q vs :=
  fun ⟨_, ⟨_, _, _, _, _, _, _, hb, hn⟩, _⟩ => hn hb

theorem MeasureExtra.not_reference (m : Measure) (rows : Relation) (I : Impl) :
    ¬MeasureExtra Profile.reference.table m rows I :=
  fun ⟨_, _, _, _, _, ⟨_, hb, hn⟩, _⟩ => hn hb

theorem Measure.KeptP.not_reference (m : Measure) (rows : Relation) (I : Impl) (v : Value) :
    ¬m.KeptP Profile.reference.table rows I v := fun h => MeasureExtra.not_reference m rows I h.1

omit [Boxes.Ambient] in
theorem AggFn.TieOpen.not_reference (f : AggFn) : ¬f.TieOpen Profile.reference.table :=
  fun ⟨_, _, hb, hn⟩ => hn hb

theorem AggFn.allowedP_reference (f : AggFn) (q : Option Nat) (vs : List Value) (v : Value) :
    f.AllowedP Profile.reference.table q vs v ↔ f.Allowed vs v := by
  rw [AggFn.AllowedP, or_iff_left (AggExtra.not_reference f q vs)]
  cases f
  case quantile cont num scale =>
    cases cont <;> simp [AggFn.AllowedChoice, AggFn.Allowed, reference_allows_quant, QuantInterp]
  case fsum | avg =>
    cases vs with
    | nil => simp [AggFn.AllowedChoice, AggFn.Allowed, AggFn.apply, AggFn.Picks, AggFn.classPick]
    | cons w ws =>
      simp [AggFn.AllowedChoice, AggFn.Allowed, AggFn.apply, reference_allows_sum, SumOrder,
        AvgOrder, AggFn.Picks, AggFn.classPick]
  all_goals simp [AggFn.AllowedChoice, AggFn.Allowed, reference_allows_var,
    reference_allows_stat, StatAlgo, AggFn.Picks, AggFn.classPick]

omit [Boxes.Ambient] in
theorem NullOk.reference (k : SortKey) (nf : Bool) :
    NullOk Profile.reference.table k nf ↔ nf = k.firstNulls := by
  unfold NullOk SortKey.nullPrefs SortKey.firstNulls
  cases k.nullsOpen <;> cases k.nullsFirst <;> cases nf <;> decide

omit [Boxes.Ambient] in
theorem zip_map_self {α β : Type} (f : α → β) : ∀ l : List α, l.zip (l.map f) = l.map fun a => (a, f a)
  | [] => rfl
  | a :: l => by simp only [List.map_cons, List.zip_cons_cons, zip_map_self f l]

omit [Boxes.Ambient] in
theorem SortedP.reference (keys : List SortKey) (out : Relation) :
    SortedP Profile.reference.table keys out ↔ SortAllowed keys out := by
  constructor
  · rintro ⟨cmp, hc, nfs, hn, _, hs⟩
    have : nfs = keys.map (·.firstNulls) :=
      eq_map_of_forall₂ (Forall2.imp (fun k nf h => (NullOk.reference k nf).mp h) hn)
    subst this
    rw [zip_map_self] at hs
    exact ⟨cmp, hc, hs⟩
  · rintro ⟨cmp, hc, hs⟩
    refine ⟨cmp, hc, keys.map (·.firstNulls),
      forall₂_map_self keys fun k _ => (NullOk.reference k _).mpr rfl,
      fun _ _ _ => by rw [reference_allows_clustered]; exact List.mem_singleton_self _, ?_⟩
    rw [zip_map_self]; exact hs

omit [Boxes.Ambient] in
theorem NullsSortedP.reference (keys : List SortKey) (out : Relation) :
    NullsSortedP Profile.reference.table keys out ↔ out.Pairwise (sortLe keys · · = true) := by
  constructor
  · rintro ⟨nfs, hn, hs⟩
    have : nfs = keys.map (·.firstNulls) :=
      eq_map_of_forall₂ (Forall2.imp (fun k nf h => (NullOk.reference k nf).mp h) hn)
    subst this
    rwa [zip_map_self, sortLeWith_le] at hs
  · intro hs
    refine ⟨keys.map (·.firstNulls),
      forall₂_map_self keys fun k _ => (NullOk.reference k _).mpr rfl, ?_⟩
    rwa [zip_map_self, sortLeWith_le]

theorem Measure.allowedP_reference (m : Measure) (rows : Relation) (v : Value) :
    m.AllowedP Profile.reference.table Impl.lean rows v ↔ m.Allowed rows v := by
  refine Iff.trans ⟨Measure.AllowedP.pick (AggFn.TieOpen.not_reference _), Measure.PickP.allowed⟩ ?_
  simp only [Measure.PickP, Measure.Allowed, AggFn.allowedP_reference, NullsSortedP.reference,
    or_iff_left (Measure.KeptP.not_reference m _ _ _)]

omit [Boxes.Ambient] in
theorem forall₂_iff {α β : Type} {R S : α → β → Prop} (h : ∀ a b, R a b ↔ S a b) {l : List α}
    {l' : List β} : Forall2 R l l' ↔ Forall2 S l l' :=
  ⟨Forall2.imp fun a b => (h a b).mp, Forall2.imp fun a b => (h a b).mpr⟩

theorem aggAllowedP_reference (gs : List Expr) (ms : List Measure) (rows out : Relation) :
    aggAllowedP Profile.reference.table Impl.lean gs ms rows out ↔ aggAllowed gs ms rows out := by
  unfold aggAllowedP aggAllowed
  split
  · exact exists_congr fun vs => and_congr_right fun _ =>
      forall₂_iff fun m v => Measure.allowedP_reference m rows v
  · exact exists_congr fun ks => and_congr_right fun _ =>
      forall₂_iff fun k row => exists_congr fun vs => and_congr_right fun _ =>
        forall₂_iff fun m v => Measure.allowedP_reference m _ v

/-- An order-free measure allows only its value, when `MIN` and `MAX` keep
`Measure.eval`'s member of a class. -/
theorem Measure.allowed_iff {m : Measure} (hm : m.orderFree = true) (rows : Relation) (v : Value) :
    (m.Allowed rows v ∧ (m.fn = .min ∨ m.fn = .max → v = m.eval rows)) ↔ v = m.eval rows := by
  refine ⟨fun ⟨h, hmm⟩ => ?_, fun h => ⟨h ▸ ?_, fun _ => h⟩⟩
  · rcases Measure.allowed_picks hm h with hv | ⟨hf, -⟩
    · rw [hv, Measure.eval_eq (AggFn.ne_collect_of_orderFree hm)]
    · exact hmm (AggFn.minmax_of_classPick hm hf)
  -- As `Measure.eval_allowed`, through `AggFn.allowed_iff`: no measure's axioms.
  by_cases hs : m.fn.sorts = true
  · refine ⟨rows.mergeSort (sortLe m.sort), List.mergeSort_perm _ _, fun _ =>
      List.pairwise_mergeSort (sortLe_totalPre _).trans (sortLe_totalPre _).total rows, ?_⟩
    rw [Measure.eval_sorts hs]; exact (AggFn.allowed_iff hm _ _).mpr (AggFn.picks_apply _ _)
  · refine ⟨rows, .refl _, fun h => absurd h hs, ?_⟩
    rw [Measure.eval_eq (by simpa using hs)]
    exact (AggFn.allowed_iff hm _ _).mpr (AggFn.picks_apply _ _)

/-- **An order-free measure allows what its function picks** from the
measure's values. -/
theorem Measure.allowed_iff_picks {m : Measure} (hm : m.orderFree = true) (rows : Relation)
    (v : Value) : m.Allowed rows v ↔ m.fn.Picks (m.inputs rows) v := by
  refine ⟨Measure.allowed_picks hm, fun hp => ⟨rows, .refl _, fun h => ?_, (AggFn.allowed_iff hm _ _).mpr hp⟩⟩
  rw [AggFn.ne_collect_of_orderFree hm] at h; cases h

/-- At the reference, a window function allows what `WinFn.Allowed` does. -/
theorem WinFn.allowedP_reference (pb : List Row) (x : Row) (pa : List Row) (f : WinFn)
    (v : Value) : f.AllowedP Profile.reference.table pb x pa v ↔ f.Allowed pb x pa v := by
  have hs : ∀ m, ¬ SlidingSum Profile.reference.table m := fun _ ⟨_, h⟩ => by
    rw [reference_allows_window_sum] at h; simp at h
  cases f <;> simp only [WinFn.AllowedP, WinFn.Allowed] <;> try exact Iff.rfl
  split
  · next hm =>
    rw [or_iff_left (hs _), Measure.allowedP_reference, Measure.allowed_iff_picks hm]
    exact (Measure.picks_iff (AggFn.ne_collect_of_orderFree hm)).symm
  · rw [or_iff_left fun h => AggExtra.not_reference _ _ _ (Measure.EmptyExtra.aggExtra h)]
    exact ⟨fun ⟨w, hw, hv⟩ => (hv.resolve_right fun h => AggFn.TieOpen.not_reference _ h.1) ▸
      hw.resolve_right (Measure.KeptP.not_reference _ _ _ _), fun h => ⟨v, .inl h, .inl rfl⟩⟩

theorem windowRowsP_reference (part : List Nat) (fns : List WinFn) :
    ∀ (before s : List Row) (out : Relation),
      windowRowsP Profile.reference.table part fns before s out ↔ windowRowsA part fns before s out
  | _, [], _ => Iff.rfl
  | before, x :: after, out => by
    simp only [windowRowsP, windowRowsA, windowRowsWith]
    refine exists_congr fun vs => exists_congr fun rest => and_congr_right fun _ => and_congr
      (forall₂_iff fun f v => WinFn.allowedP_reference _ _ _ f v) ?_
    exact windowRowsP_reference part fns _ after rest

/-- Under the reference's table and Lean's functions, `AllowedI` is `Rel.Allowed`. -/
theorem Rel.allowedI_reference (cat : Catalog) :
    ∀ (r : Rel) (out : Relation), r.AllowedI Profile.reference.table Impl.lean cat out ↔ r.Allowed cat out
  | .read _, _ | .values _ _, _ => Iff.rfl
  | .filter r c, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r]
  | .project r es, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r]
  | .emit r _, out => by simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r]
  | .cross a b, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat a, Rel.allowedI_reference cat b]
  | .join a b .inner on, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat a,
      Rel.allowedI_reference cat b]
  | .join a b .left on, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat a,
      Rel.allowedI_reference cat b]
  | .fetch r _ _, _ => exists_congr fun i => and_congr_left' (Rel.allowedI_reference cat r i)
  | .unionAll a b, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat a, Rel.allowedI_reference cat b]
  | .window r part sort fns, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r,
      windowRowsP_reference part fns, NullsSortedP.reference sort]
  | .semi a b _ _, out => by
    simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat a,
      Rel.allowedI_reference cat b]
  | .orderBy r keys, out => by
    simp only [Rel.AllowedI, Rel.Allowed, SortedP.reference, Rel.allowedI_reference cat r]
  | .distinct r, out => by simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r]
  | .aggregate r gs ms, out => by
    simp only [Rel.AllowedI, Rel.Allowed, aggAllowedP_reference, Rel.allowedI_reference cat r]
  | .unnest r _, out => by simp only [Rel.AllowedI, Rel.Allowed, Rel.allowedI_reference cat r]

theorem CallExtra.not_reference (c : Functions.Ctor) (args : List Value) :
    ¬CallExtra Profile.reference.table c args :=
  fun ⟨_, ⟨_, _, _, _, _, _, _, hb, hn⟩, _⟩ => hn hb

theorem Impl.within_reference {I : Impl} : I.Within Profile.reference.table ↔ I = Impl.lean := by
  constructor
  · rintro ⟨hu, hb⟩
    have hu' : I.un = UnFn.apply := funext fun f => funext fun v =>
      (hu f v).resolve_right (CallExtra.not_reference _ _)
    have hb' : I.bin = BinFn.apply := funext fun f => funext fun v => funext fun w =>
      (hb f v w).resolve_right (CallExtra.not_reference _ _)
    cases I; simp only at hu' hb'; subst hu' hb'; rfl
  · rintro rfl; exact ⟨fun _ _ => .inl rfl, fun _ _ _ => .inl rfl⟩

/-- **The reference's table gives `Rel.Allowed`.** -/
theorem Rel.allowedP_reference {cat : Catalog} {r : Rel} {out : Relation} :
    r.AllowedP Profile.reference.table cat out ↔ r.Allowed cat out := by
  constructor
  · rintro ⟨I, hI, ho⟩
    rw [Impl.within_reference.mp hI] at ho
    exact (Rel.allowedI_reference cat r out).mp ho
  · intro h
    exact ⟨Impl.lean, Impl.within_reference.mpr rfl, (Rel.allowedI_reference cat r out).mpr h⟩

/-- **`Allowed_reference ⊆ Allowed_core`.** -/
theorem Rel.allowed_core {cat : Catalog} {r : Rel} {out : Relation} (h : r.Allowed cat out) :
    r.AllowedP Profile.core.table cat out :=
  Rel.AllowedP_mono Profile.reference_le_core (Rel.allowedP_reference.mpr h)

/-! ## Refinement between profiles -/

/-- **`(Q, q) ⊑ (P, r)` up to `o`**: every result `Q` allows for `q` is, up
to the observation `o`, one `P` allows for `r`. -/
def Rel.RefinesPUpTo (o : Obs) (ctx : ObsCtx) (cat : Catalog) (Q P : ProfileTable) (q r : Rel) :
    Prop :=
  ∀ out, q.AllowedP Q cat out → ∃ out', r.AllowedP P cat out' ∧ Relation.Equiv o ctx out out'

/-- **`(Q, q) ⊑ (P, r)`**: every result `Q` allows for `q`, `P` allows for `r`,
up to the order of rows. -/
abbrev Rel.RefinesP (cat : Catalog) (Q P : ProfileTable) (q r : Rel) : Prop :=
  Rel.RefinesPUpTo { rows := .multiset } {} cat Q P q r

theorem Rel.RefinesPUpTo.refl {o : Obs} {ctx : ObsCtx} (hc : ctx.WF) (cat : Catalog)
    (P : ProfileTable) (r : Rel) : r.RefinesPUpTo o ctx cat P P r :=
  fun out h => ⟨out, h, .refl hc out⟩

theorem Rel.RefinesPUpTo.trans {o : Obs} {c₁ c₂ c₃ : ObsCtx} (hc : ObsCtx.Comp c₁ c₂ c₃)
    {cat : Catalog} {P Q R : ProfileTable} {p q r : Rel} (h₁ : p.RefinesPUpTo o c₁ cat R Q q)
    (h₂ : q.RefinesPUpTo o c₂ cat Q P r) : p.RefinesPUpTo o c₃ cat R P r :=
  fun out h => by
    obtain ⟨o₁, h₁', e₁⟩ := h₁ out h
    obtain ⟨o₂, h₂', e₂⟩ := h₂ o₁ h₁'
    exact ⟨o₂, h₂', e₁.trans hc e₂⟩

theorem Rel.RefinesP.refl (cat : Catalog) (P : ProfileTable) (r : Rel) : r.RefinesP cat P P r :=
  Rel.RefinesPUpTo.refl .default cat P r

theorem Rel.RefinesP.trans {cat : Catalog} {P Q R : ProfileTable} {p q r : Rel}
    (h₁ : p.RefinesP cat R Q q) (h₂ : q.RefinesP cat Q P r) : p.RefinesP cat R P r :=
  Rel.RefinesPUpTo.trans (.self .default fun _ _ _ _ _ e₁ e₂ => e₁.trans e₂) h₁ h₂

/-! ## Rows' lengths (#2539) -/

omit [Boxes.Ambient] in
theorem windowRowsWith_mem {A : List Row → Row → List Row → WinFn → Value → Prop}
    {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {out : Relation}, windowRowsWith A part fns before s out →
      ∀ row ∈ out, ∃ x ∈ s, ∃ vs, row = x ++ vs ∧ vs.length = fns.length
  | _, [], _, h, row, hr => by simp only [windowRowsWith] at h; subst h; simp at hr
  | _, x :: _, _, ⟨vs, _, rfl, hv, hr⟩, row, hrow => by
    rcases List.mem_cons.mp hrow with rfl | hrow
    · exact ⟨x, List.mem_cons_self .., vs, rfl, hv.length_eq.symm⟩
    · obtain ⟨y, hy, ws, rfl, hl⟩ := windowRowsWith_mem hr row hrow
      exact ⟨y, List.mem_cons_of_mem _ hy, ws, rfl, hl⟩

theorem aggAllowedP_mem {t : ProfileTable} {I : Impl} {gs : List Expr} {ms : List Measure}
    {i o : Relation} (h : aggAllowedP t I gs ms i o) :
    ∀ row ∈ o, row.length = gs.length + ms.length := by
  intro row hrow
  by_cases hg : gs.isEmpty = true
  · simp only [aggAllowedP, hg, ↓reduceIte] at h
    obtain ⟨vs, rfl, hv⟩ := h
    simp only [List.mem_singleton] at hrow
    subst hrow
    simp [List.isEmpty_iff.mp hg, hv.length_eq]
  · simp only [aggAllowedP, hg, Bool.false_eq_true, ↓reduceIte] at h
    obtain ⟨ks, hks, h⟩ := h
    obtain ⟨k, hk, vs, rfl, hv⟩ := Forall2.mem_right h hrow
    obtain ⟨y, hy, -, he⟩ := hks.2.1 k hk
    obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy
    rcases he with rfl | rfl <;> simp [groupKey, Row.canon, hv.length_eq]

/-- **Every row `t` allows for a well-formed plan has its arity**, as
`Rel.eval_arity` for the reference's. -/
theorem Rel.AllowedI.arity {t : ProfileTable} {I : Impl} {cat : Catalog} (hcat : cat.WF) :
    ∀ {r : Rel}, r.WF cat → ∀ {out : Relation}, r.AllowedI t I cat out →
      ∀ row ∈ out, row.length = r.arity cat
  | .read tb, _, _, ho, row, h => hcat tb row (ho.mem_iff.mp h)
  | .values _ _, hwf, _, ho, row, h => hwf row (ho.mem_iff.mp h)
  | .filter r _, hwf, _, ⟨i, hi, ho⟩, row, h => by
    subst ho
    exact Rel.AllowedI.arity hcat (r := r) hwf.1 hi row (List.mem_filter.mp h).1
  | .project r _, hwf, _, ⟨i, hi, ho⟩, row, h => by
    subst ho
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp h
    simp [Rel.arity, Rel.AllowedI.arity hcat (r := r) hwf.1 hi x hx]
  | .emit _ _, _, _, ⟨_, _, ho⟩, row, h => by
    subst ho
    obtain ⟨x, _, rfl⟩ := List.mem_map.mp h
    simp [Rel.arity]
  | .cross a b, hwf, _, ⟨x, y, hx, hy, ho⟩, row, h => by
    obtain ⟨u, hu, v, hv, rfl⟩ := mem_crossRows.mp (ho.mem_iff.mp h)
    simp [Rel.arity, Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu,
      Rel.AllowedI.arity hcat (r := b) hwf.2 hy v hv]
  | .join a b .inner _, hwf, _, ⟨x, y, hx, hy, ho⟩, row, h => by
    have h' := ho.mem_iff.mp h
    simp only [List.mem_filter, mem_crossRows] at h'
    obtain ⟨⟨u, hu, v, hv, rfl⟩, -⟩ := h'
    simp [Rel.arity, Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu,
      Rel.AllowedI.arity hcat (r := b) hwf.2.1 hy v hv]
  | .join a b .left _, hwf, _, ⟨x, y, hx, hy, ho⟩, row, h => by
    have h' := ho.mem_iff.mp h
    simp only [List.mem_flatMap] at h'
    obtain ⟨u, hu, h'⟩ := h'
    have hul := Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu
    unfold leftJoinRow at h'
    simp only [] at h'
    split at h'
    · simp only [List.mem_singleton] at h'
      subst h'
      simp [Rel.arity, hul]
    · simp only [List.mem_filter, List.mem_map] at h'
      obtain ⟨⟨v, hv, rfl⟩, _⟩ := h'
      simp [Rel.arity, hul, Rel.AllowedI.arity hcat (r := b) hwf.2.1 hy v hv]
  | .fetch r _ cnt, hwf, _, ⟨i, hi, ho⟩, row, h => by
    subst ho
    have := Rel.AllowedI.arity hcat (r := r) hwf hi
    cases cnt with
    | none => exact this row (List.mem_of_mem_drop h)
    | some n => exact this row (List.mem_of_mem_drop (List.mem_of_mem_take h))
  | .unionAll a b, hwf, _, ⟨x, y, hx, hy, ho⟩, row, h => by
    rcases List.mem_append.mp (ho.mem_iff.mp h) with h | h
    · exact Rel.AllowedI.arity hcat (r := a) hwf.1 hx row h
    · simp only [Rel.arity, hwf.2.2]; exact Rel.AllowedI.arity hcat (r := b) hwf.2.1 hy row h
  | .window r _ _ fns, hwf, _, ⟨i, hi, s, hs, _, o, hp, ho⟩, row, h => by
    obtain ⟨x, hx, vs, rfl, hl⟩ := windowRowsWith_mem ho row (hp.mem_iff.mp h)
    simp [Rel.arity, hl, Rel.AllowedI.arity hcat (r := r) hwf.1 hi x (hs.mem_iff.mp hx)]
  | .semi a _ _ _, hwf, _, ⟨x, y, hx, _, ho⟩, row, h =>
    Rel.AllowedI.arity hcat (r := a) hwf.1 hx row (List.mem_filter.mp (ho.mem_iff.mp h)).1
  | .orderBy r _, hwf, _, ⟨i, hi, hp, _⟩, row, h =>
    Rel.AllowedI.arity hcat (r := r) hwf.1 hi row (hp.mem_iff.mp h)
  | .distinct r, hwf, _, ⟨i, hi, d, hd, hp⟩, row, h => by
    obtain ⟨y, hy, -, he⟩ := hd.2.1 row (hp.mem_iff.mp h)
    have := Rel.AllowedI.arity hcat (r := r) hwf hi y hy
    simp only [Rel.arity]
    rcases he with rfl | rfl
    · exact this
    · simpa [Row.canon] using this
  | .aggregate _ _ _, _, _, ⟨_, _, o, hp, ha⟩, row, h => by
    simpa [Rel.arity] using aggAllowedP_mem ha row (hp.mem_iff.mp h)
  | .unnest r _, hwf, _, ⟨i, hi, ho⟩, row, h => by
    obtain ⟨x, hx, h⟩ := List.mem_flatMap.mp (ho.mem_iff.mp h)
    obtain ⟨_, _, _, _, rfl⟩ := mem_unnestRow h
    simp [Rel.arity, Rel.AllowedI.arity hcat (r := r) hwf.1 hi x hx]

end Substrait
