import SubstraitLean.Epsilon
import Sverify.Analysis.Taint

/-!
# What an engine's own values may raise (#5309, ruling 527)

Under an engine's own verdict (`semantics="duckdb"`) the plan runs natively, on the engine's
values. The report's issues are the reference's: `sqrt(0.1 - AVG(x))` with every `x` at most
`0.1` raises nowhere there, and on DuckDB, whose mean of three `0.1`s is above `0.1`, it does.
`ownIssues` lists what an operation may raise on such values beside the report's issues, at every
position where a plan evaluates an expression (`raiseSites`): a function with a domain, a division,
a cast, the integer and decimal arithmetic on a cast's result, and an aggregate whose sum leaves
its type (ruling 527, R3 and R6).

An operand none of the options without a basis can move (`Rel.taint`, ruling 384) is the
reference's, and the report's issues cover it. Any other is judged by `engineIssues` on the
engine's own description (`engineEnv`). That description speaks of the rounding of doubles and
of the order of rows (`describedOptions`): where another option moves the operand there is none,
and an operation that may raise is listed.
-/

namespace Substrait.Epsilon

open Lean (Json toJson)

variable [Boxes.Ambient]

/-- A position of a plan where expressions are evaluated: the relation whose rows they read, the
expressions, what the position is, and the aggregates computed there. -/
structure RaiseSite where
  input : Rel
  exprs : List Expr
  what : String
  measures : List Measure

/-- **Every position where a plan evaluates an expression**, with the rows `Rel.mayIssues` reads
there: a filter's and a join's condition over the loose input, and a projection, grouping key or
measure below one (`u`) as well, since an engine may evaluate it before the condition. No case is
left out, so a new operator doesn't compile until it is placed. Sort keys, partition keys and
`FETCH` counts are columns and constants. -/
def raiseSites (cat : Catalog) : Bool → Rel → List RaiseSite
  | _, .read _ | _, .values _ _ => []
  | _, .filter r c => raiseSites cat true r ++ [⟨r.loose cat, [c], "a filter's condition", []⟩]
  | u, .project r es =>
    raiseSites cat u r ++ [⟨if u then r.loose cat else r, es, "a computed column", []⟩]
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r | u, .unnest r _ =>
    raiseSites cat u r
  | u, .window r _ _ fns =>
    raiseSites cat u r ++
      [⟨r, (WinFn.aggs fns).flatMap Measure.exprs, "a window's aggregate", WinFn.aggs fns⟩]
  | u, .cross a b | u, .unionAll a b => raiseSites cat u a ++ raiseSites cat u b
  | _, .join a b _ on | _, .semi a b _ on =>
    raiseSites cat true a ++ raiseSites cat true b ++
      [⟨.cross (a.loose cat) (b.loose cat), [on], "a join's condition", []⟩]
  | u, .aggregate r gs ms =>
    raiseSites cat u r ++
      [⟨if u then r.loose cat else r, gs, "a grouping key", []⟩,
        ⟨if u then r.loose cat else r, ms.flatMap Measure.exprs, "an aggregate's argument", []⟩,
        -- What the rows below the conditions give, as `Rel.mayIssues` asks it.
        ⟨r, [], "an aggregate", ms⟩]

/-- The options that move a value only where the reference raises, or raise where it gives the value
the engine gives otherwise. They move no operand: the report lists the reference's issue, a
call on the engine's own operands is asked here, and what only the engine raises is an error of its
option (ruling 378, R1). -/
def raiseOptions : List String :=
  ["nan_creation", "float_overflow", "on_domain_error", "on_log_zero", "on_division_by_zero",
    "date_range", "overflow", "min_mod_neg_one"]

/-- The options whose other choices `engineEnv` describes: how doubles are added, which rows come
first, and whether `FIRST`, `LAST` and `ARRAY_AGG` keep a NULL (`agg_nulls`, D78): the value is one
of the argument's or NULL either way, and the list's elements are (`engineMeasure`, #6545). -/
def describedOptions : List String :=
  ["sum_order", "window_sum_algo", "stat_algo", "zero_sign", "round_zero_sign", "null_order",
    "clustered", "tie_order", "tie_pick", "agg_nulls"]

/-- `r` without the conditions the sources `S` can move, a call or a column of theirs: `engineEnv`
narrows the rows by a condition as the reference computes it. More rows pass, so a range that
holds of each of these rows holds of each of the engine's. How many there are is another matter:
without a filter an empty input may look non-empty. The report's own analysis keeps the filter. -/
def describedRows (S : TaintSources) (cat : Catalog) : Rel → Rel
  | r@(.read _) | r@(.values _ _) => r
  | .filter r c =>
    if c.tainted S (r.taint S cat) then describedRows S cat r else .filter (describedRows S cat r) c
  | .project r es => .project (describedRows S cat r) es
  | .emit r m => .emit (describedRows S cat r) m
  | .fetch r off cnt => .fetch (describedRows S cat r) off cnt
  | .orderBy r keys => .orderBy (describedRows S cat r) keys
  | .distinct r => .distinct (describedRows S cat r)
  | .unnest r c => .unnest (describedRows S cat r) c
  | .window r part sort fns => .window (describedRows S cat r) part sort fns
  | .aggregate r gs ms => .aggregate (describedRows S cat r) gs ms
  | .cross a b => .cross (describedRows S cat a) (describedRows S cat b)
  | .unionAll a b => .unionAll (describedRows S cat a) (describedRows S cat b)
  | .join a b ty on => .join (describedRows S cat a) (describedRows S cat b) ty (cond a b on)
  | .semi a b anti on => .semi (describedRows S cat a) (describedRows S cat b) anti (cond a b on)
where
  cond (a b : Rel) (on : Expr) : Expr :=
    if on.tainted S ((Rel.cross a b).taint S cat) then .lit (.bool true) else on

/-- Do the engine and the reference cast this double alike: is it whole by its shape? They round a
fraction apart (`float_to_int`). -/
def wholeDouble : Expr → Bool
  | .un .itof _ | .un .ffloor _ | .un .fceil _ | .un .fround _ | .un .froundEven _ => true
  | .bin .greatest a b | .bin .least a b => wholeDouble a && wholeDouble b
  | .ifThen _ t e => wholeDouble t && wholeDouble e
  | .lit .null => true
  | _ => false

/-- Is every conversion to an integer in the plan one of a double that is whole by its shape
(`wholeDouble`), as the lift of a cast in DuckDB SQL writes it? Then `float_to_int` moves nothing. -/
def castsWhole (cat : Catalog) (root : Rel) : Bool :=
  (raiseSites cat false root).all fun s => s.exprs.all fun x => (subExprs x).all fun
    | .un .ftoi a | .un .ftoiOrNull a => wholeDouble a
    | .un (.dtrunc _) _ => false
    | .hof _ _ b => !b.ctors.any fun
      | .un .ftoi | .un .ftoiOrNull | .un (.dtrunc _) => true
      | _ => false
    | _ => true

/-- The operands that decide whether a call raises: its arguments, and of a quotient or remainder of
doubles and of an integer remainder the divisor. With `doubles`, of the calls that read a
double, which an overflow may reach. `EXP` takes every double. -/
def raisingArgs (doubles : Bool) : Expr → List Expr
  | .un f a =>
    let v := if UnFn.readsDouble f then AVal.top.finitePart else AVal.top
    if (!doubles || UnFn.readsDouble f) && (f.mayIssue v AVal.top).any Issue.stops then [a] else []
  | .bin f a b =>
    let v := if BinFn.readsDouble f then AVal.top.finitePart else AVal.top
    if (!doubles || BinFn.readsDouble f) && (f.mayIssue v v AVal.top false none).any Issue.stops then
      if f matches .fdiv | .fdivIeee | .fmod | .imod | .dmod then [b] else [a, b]
    else []
  | _ => []

/-- The expressions whose values the aggregate reads: both of a pair. -/
def _root_.Substrait.Measure.sides (m : Measure) : List Expr :=
  match m.arg with
  | .bin .pair x y => [x, y]
  | x => [x]

/-- What an aggregate may raise over the engine's own values of its argument, described by `value`:
an integer or decimal `SUM` past its type, on at most `rows` rows. -/
def sumIssues (value : Expr → AVal) (exact : Expr → Bool) (rows : Nat) (m : Measure) :
    List (Issue × Expr) :=
  if m.fn = .sum ∧ !exact m.arg ∧ m.sumFits value (some rows) = false then [(.sumWraps, m.arg)]
  else []

/-- An aggregate of doubles that may leave them, its argument within `value`. -/
def infIssues (value : Expr → AVal) (exact : Expr → Bool) (rows : Nat) (m : Measure) :
    List (Issue × Expr) :=
  if exact m.arg then [] else
    let (m', env) := match m.arg with
      | .bin .pair x y => ({ m with arg := .bin .pair (.field 0) (.field 1) }, [value x, value y])
      | x => ({ m with arg := .field 0 }, [value x])
    if m'.mayInf (m'.abs env [] false (some rows)) then [(.infinite, m.arg)] else []

/-- What one position gives `ownIssues`: its issues, its overflows to `±∞`, whether a function
that raises on some double reads a value there that the engine moves, and whether one that raises
was cleared by a step without a theorem. -/
structure SiteIssues where
  issues : List (Issue × Expr × String) := []
  overflows : List (Issue × Expr × String) := []
  reads : Bool := false
  byRule : Bool := false

/-- What `ownIssues` finds: the issues, each with its position, and whether an operation
that may raise was cleared by a step of `engineAbs` that no theorem of a measure covers (`ownCols`;
ruling 527, R7). -/
structure OwnIssues where
  issues : List (Issue × Expr × String)
  byRule : Bool

/-- The options of `X` that move an operand of the plan `root`. -/
def movingOptions (cat : Catalog) (X : List String) (root : Rel) : List String :=
  X.filter fun o => !raiseOptions.contains o && !(o == "float_to_int" && castsWhole cat root)

/-- Is the call the reference's function of the engine's own operands, where the options `X` move
values? -/
def sameCall (E : EngineProfile) (X : List String) : Expr → Bool :=
  let S := TaintSources.ofReset E.table (X.filter fun o => !describedOptions.contains o)
  fun
    | .un f _ => !S.call (.un f)
    | .bin f _ _ => !S.call (.bin f)
    | .hof _ _ _ => false
    | _ => true

/-- **What the engine `E`'s own values of the columns of `r` may be** where the options `X` move
them, `env` the reference's description. `sized` says what is read of its sums (`SumRead`): a sum
or mean keeps a size only where no addition can overflow (`smallSize`), so a value without `±∞` here
is finite on the engine. -/
def ownValues (es : List EngineProfile) (E : EngineProfile) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (X : List String) (r : Rel) (env : List AVal)
    (sized : SumRead) : List AVal :=
  let S' := TaintSources.ofReset E.table (X.filter fun o => !describedOptions.contains o)
  -- `Expr.ownAbs` describes a cast's value, but not which rows a condition on it keeps.
  let t' := r.taint (TaintSources.ofReset E.table
    (X.filter fun o => !describedOptions.contains o && o != "float_to_int")) cat
  (engineEnv es E.name cat A F T (describedRows S' cat r) sized (some (sameCall E X))).zipIdx.map
    fun (a, k) => if t'.col k then anyOfKind (env.getD k AVal.top) else a

/-- **What the plan may raise on the engine `E`'s own values** where the options `X` move them, beside
the issues of its exact ones. An operation that overflows to `±∞` raises nothing itself: that is
the engine's value there (ruling 200 A4 (2)), of a sum too: the size of a sum or mean is read only
where no addition of up to `2⁶⁴` values can overflow (`smallSize`; ruling 536, R4). It is listed where a function that raises on some
double, such as one with a domain or a cast, may read what comes of it, in the same expression or at a later position. -/
def ownIssues (es : List EngineProfile) (E : EngineProfile) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (X : List String) (root : Rel) : OwnIssues :=
  if X.isEmpty then ⟨[], false⟩ else
  let X := movingOptions cat X root
  let S := TaintSources.ofReset E.table X
  -- What `agg_nulls` moves is described by the engines' facts. The profile allows the same values
  -- (`Measure.KeptP`), but no theorem relates the two yet (ruling 655).
  let N := TaintSources.ofReset E.table (X.filter (· == "agg_nulls"))
  let same := sameCall E X
  let found : List SiteIssues := (raiseSites cat false root).map fun s =>
    let t := s.input.taint S cat
    let nulls := s.input.taint N cat
    -- Other rows give a value that reads a column of theirs other values, a constant none.
    let exact (y : Expr) : Bool := (!t.rows || y.cols.isEmpty) && !y.tainted S t
    if s.exprs.all exact && s.measures.all (exact ·.arg) then {} else
      let env := s.input.aeval cat A F T true
      let eenv := ownValues es E cat A F T X s.input env .sign
      let senv := ownValues es E cat A F T X s.input env .size
      let own := ownCols es E.name cat A F T s.input
      -- A condition on what `agg_nulls` moves may narrow a column that it doesn't name.
      let byRule (y : Expr) : Bool := !exact y &&
        !(match y with | .field k => own.getD k false && !nulls.rows && !nulls.col k | _ => false)
      let moved (doubles : Bool) (x : Expr) : List Expr :=
        ((subExprs x).flatMap (raisingArgs doubles)).filter fun d => !exact d
      let all : List (Issue × Expr × Bool) := s.exprs.flatMap fun x =>
        let ds := moved true x
        (engineIssues (divRecip es E.name) exact eenv senv env (some same) [] x).map fun (i, e) =>
          (i, e, i != Issue.infinite || ds.any fun d => (subExprs d).contains e)
      let n := s.input.sumRows
      { issues := (all.filter fun f => f.2.2).map (fun (i, e, _) => (i, e, s.what)) ++
          (s.measures.flatMap (sumIssues (·.ownAbs same senv []) exact n)).map fun (i, e) => (i, e, s.what)
        overflows := (all.filter fun f => !f.2.2).map (fun (i, e, _) => (i, e, s.what)) ++
          (s.measures.flatMap (infIssues (·.ownAbs same eenv []) exact n)).map fun (i, e) => (i, e, s.what)
        reads := s.exprs.any fun x => !(moved true x).isEmpty
        byRule := s.exprs.any (fun x => (moved false x).any byRule) ||
          s.measures.any fun m => (m.fn matches .sum | .var _ _ | .cov _) && m.sides.any byRule }
  -- Inner positions come first: an overflow counts where a later one reads.
  let rec kept : List SiteIssues → List (Issue × Expr × String)
    | [] => []
    | s :: rest => s.issues ++ (if rest.any fun r => r.reads then s.overflows else []) ++ kept rest
  ⟨(kept found).eraseDups, found.any (·.byRule)⟩

/-- The doubles that are no number, of those `a` may hold. -/
def _root_.Substrait.AVal.nonFinite (a : AVal) : List Int :=
  if a.nk.isNone || a.nk == some .float then
    [FloatCode.nan, FloatCode.posInf, FloatCode.negInf].filter a.has
  else []

/-- May the aggregate meet the one input of `stat_degenerate` where the reference has a value, not
NULL (`AggFn.degenerate`): a `VAR_POP` or `STDDEV_POP` of one NaN or infinity? `a` describes its
argument. -/
def _root_.Substrait.AggFn.mayMeetOneNonFinite : AggFn → AVal → Bool
  | .var sample sqrt, a => a.nonFinite.any fun c =>
      (AggFn.var sample sqrt).degenerate [.float c] && varOf sample sqrt [.float c] != Value.null
  | _, _ => false

/-- Does the engine's translation guard the group `g` at `stat_degenerate`? The user's own SQL has no
such guard, so the engine's value may differ there. -/
def guardsDegenerate (E : EngineProfile) (g : String) : Bool :=
  E.obs.any fun (g', o, r) => g' == some g && o == "stat_degenerate" && r.shim.isSome

/-- **The statistics whose value on the engine `E` may be none the reference allows**, each
argument with the reason and its position, by the engine's own description of the argument
(`ownValues`):
* `"degenerate variance"`: a population's variance of one NaN or infinity, 0 there and NaN here
  (DD-3, duckdb-var-pop-one-value; ruling 662, R2). It asks an engine whose row at `stat_degenerate`
  names a guard: its translation writes the guard, the user's own SQL has none. Remove this case with
  the guard, once DD-3 is fixed on every DuckDB version that sverify supports (#6362).
* `"statistic of an infinity"`: a variance or covariance whose argument is finite in the reference and
  may be a NaN or an infinity on the engine, such as a mean whose sum overflows there (ruling 665,
  C1). The engine's statistic is then NaN. A sum over a table of any size has the size that
  `ownRows` rows give it, where its values are within `ownSize` (`rowsOfAny`; ruling 665, H1). -/
def ownStatistics (es : List EngineProfile) (E : EngineProfile) (cat : Catalog)
    (A : String → List AVal) (F : String → List Fact) (T : WindowKeys) (X : List String)
    (root : Rel) : List (String × Expr × String) :=
  let guarded := guardsDegenerate E "agg.var"
  let X := movingOptions cat X root
  let S := TaintSources.ofReset E.table X
  (raiseSites cat false root).flatMap fun s =>
    let asked := s.measures.filter (·.fn matches .var _ _ | .cov _)
    if asked.isEmpty then [] else
      let t := s.input.taint S cat
      let env := s.input.aeval cat A F T true
      let senv := ownValues es E cat A F T X s.input env .anyTable
      asked.filterMap fun m =>
        let own (x : Expr) : AVal :=
          if (t.rows && !x.cols.isEmpty) || x.tainted S t then x.ownAbs (sameCall E X) senv []
          else x.absD env []
        if guarded && m.fn.mayMeetOneNonFinite (own m.arg) then
          some ("degenerate variance", m.arg, s.what)
        else if m.sides.any fun x => (own x).nonFinite.any fun c => !(x.absD env []).has c then
          some ("statistic of an infinity", m.arg, s.what)
        else none

/-- **The correlations of the plan, where the engine `E`'s own value may differ from the reference's**
(ruling 665, R3): DuckDB gives NaN for one pair, for a side whose values are all equal, where the
reference is NULL, and for a side whose squared deviations underflow to 0, where it is a number
(duckdb-corr, duckdb-covar-zero-sign). No declared fact excludes such pairs, so each is listed. -/
def ownCorrelations (E : EngineProfile) (cat : Catalog) (root : Rel) : List (Expr × String) :=
  if !guardsDegenerate E "agg.stat" then [] else
  (raiseSites cat false root).flatMap fun s =>
    (s.measures.filter (·.fn == .corr)).map fun m => (m.arg, s.what)

/-- `ownIssues` of a parsed request, as the report's `"raises"`: each issue the report doesn't
list, by its kind, expression, function and position, and `"raises_tested"`. `ownStatistics` are
listed there too, by their reason, and `ownCorrelations` as `"degenerate correlation"`. -/
def ownIssuesJson (es : List EngineProfile) (E : EngineProfile) (P : Parsed) (X : List String)
    (report : Json) : List (String × Json) :=
  match P.I? with
  | none => [("raises", Json.arr #[]), ("raises_tested", toJson false)]
  | some ⟨_, _, cat, A, F, _, root, T⟩ =>
    let found := ownIssues es E cat A F T X root
    let listed : List (String × String) :=
      ((report.getObjValAs? (Array Json) "issues").toOption.getD #[]).toList.map fun j =>
        ((j.getObjValAs? String "kind").toOption.getD "", (j.getObjValAs? String "expr").toOption.getD "")
    let call : Expr → Option Functions.Ctor
      | .un f _ => some (.un f)
      | .bin f _ _ => some (.bin f)
      | _ => none
    let rows := (found.issues.filter fun (i, e, _) => !listed.contains (i.name, e.render)).map
      fun (i, e, what) => Json.mkObj [("kind", toJson i.name), ("expr", toJson e.render),
        ("function", match (call e).bind Functions.rowOf with
          | some r => toJson r.name
          | none => Json.null),
        ("at", toJson what)]
    let statistics := ownStatistics es E cat A F T X root ++
      (ownCorrelations E cat root).map fun (e, what) => ("degenerate correlation", e, what)
    let statistics := statistics.eraseDups.map fun (kind, e, what) =>
      Json.mkObj [("kind", toJson kind), ("expr", toJson e.render), ("function", Json.null),
        ("at", toJson what)]
    [("raises", Json.arr (rows ++ statistics).toArray), ("raises_tested", toJson found.byRule)]

/-! ## The check of the assumed preconditions, over rows and values the engine chose (#5272, #5615)

A run with assumed preconditions is two statements: the check (`assumedCheck`) and the plan. Each
adds up doubles in an order of its own, so where a filter, key, top-n or join reads such a sum, the
two may keep different rows. A site below that choice reads the same rows in both. One above it is
checked on rows the run need not take (ruling 521, amendments W and Z), and a `SUM` over it may
add up other values, as `SUM(CASE WHEN a > 1 THEN n END)` over a mean `a` does (amendment AB). -/

/-- The options whose choice may differ between two statements of one engine, of those (`X`) its
profile leaves open. Left out:
* a scalar function's (`call`): its value is the engine's function of its operands, so two
  statements compute it alike. A zero's sign is one of these; that of a sum counts with the sum;
* a sort's (`null_order`, `clustered`): a setting of the engine, which both statements read;
* which of tied rows comes first (`tie_order`, `tie_pick`): the rows are numbered or the run is
  refused for them already (`Report._assumed_choices`);
* `raiseOptions`: they move a value only where the reference raises, and the plan is proved not
  to, or the operation is an assumed site itself. -/
def choiceSources (u : ProfileTable) (X : List String) : TaintSources :=
  let X := X.filter fun o => !raiseOptions.contains o && !["tie_order", "tie_pick"].contains o
  { TaintSources.ofReset u X with call := fun _ => false, sort := fun _ => false }

/-- **May the sources move which rows a site of the check reads, or with `values` what an aggregate
there adds up?** `Rel.assumedSites` gives its relation: the rows a condition or projection reads
(the loose ones below a condition, as `raiseSites` has them for the run), or an aggregate or window
over them, where the grouping keys, the measure's filter, the partition and the sort say which rows
each sum covers. -/
def siteMoved (S : TaintSources) (cat : Catalog) (values : Bool) : Rel → Bool
  | .aggregate r gs ms =>
    let t := r.taint S cat
    t.rows || gs.any (·.tainted S t) || ms.any (moved t)
  | .window r part sort fns =>
    let t := r.taint S cat
    t.rows || part.any t.col || sortTainted S t sort || (WinFn.aggs fns).any (moved t)
  | r => (r.taint S cat).rows
where
  moved (t : Taint) (m : Measure) : Bool :=
    (m.filter.map (·.tainted S t)).getD false || (values && m.arg.tainted S t)

/-- The assumed issues `ps` of `r` whose site reads rows, or adds up values, that an open option of
`X` may have chosen, each with those options: the ones that move it alone, or all of them where only
together. The values count for a `SUM` that leaves its type (`sumWraps`): it adds up integers or
decimals, which a rounded double reaches only through a decision or a cast. A sum, mean or
statistic of doubles near infinity reads any rounded double it takes, so there the operand is a
stated limit (`docs/trusted-base.md`). -/
def assumedMoved (u : ProfileTable) (cat : Catalog) (r : Rel) (ps : List (Issue × Expr))
    (X : List String) : List (Issue × Expr × List String) :=
  ps.filterMap fun p =>
    let sites := r.assumedSites cat p false
    let moved (X : List String) : Bool := sites.any fun s =>
      siteMoved (choiceSources u X) cat (p.1 matches .sumWraps) s.1
    if !p.1.assumed || !moved X then none else
      let alone := X.filter fun o => moved [o]
      some (p.1, p.2, if alone.isEmpty then X else alone)

/-- `assumedMoved` of a request, as the report's `"assumed_moved"`. -/
def assumedMovedJson (R : ContractCheck.Request) (K : KnowledgeEnv) (u : ProfileTable)
    (X : List String) : List (String × Json) :=
  let found := (R.transform.map fun p => assumedMoved u R.cat p.root (R.issuesIn K) X).getD []
  [("assumed_moved", Json.arr (found.map fun (i, e, os) => Json.mkObj
    [("kind", toJson i.name), ("expr", toJson e.render), ("options", toJson os)]).toArray)]

section AssumedMoved
-- `t(g, x, n)`: a `SUM(n)` beside a choice by `SUM(x)` of doubles.
private def sums : Rel :=
  .aggregate (.read "t") [.field 0] [{ fn := .fsum, arg := .field 1 }, { fn := .sum, arg := .field 2 }]
private def sumOf (r : Rel) (e : Expr) : Rel := .aggregate r [] [{ fn := .sum, arg := e }]
private def total (r : Rel) (i : Nat) : Rel := sumOf r (.field i)
private def small : Expr := .bin .lt (.field 1) (.lit (.float 0))
private def movedBy (r : Rel) (p : Issue × Expr) (X : List String := ["sum_order"]) :
    List (List String) :=
  letI := Boxes.Ambient.none
  (builtinEngines.filter (·.name == "duckdb")).flatMap fun E =>
    (assumedMoved E.table (fun _ => ⟨3, []⟩) r [p] X).map (·.2.2)
private def movedAt (r : Rel) (i : Nat) (X : List String := ["sum_order"]) : List (List String) :=
  movedBy r (.sumWraps, .field i) X

-- Below a `HAVING` on the rounded sum both statements read the same rows, above it not.
#guard movedAt (.filter sums small) 2 == []
#guard movedAt (total (.filter sums small) 2) 2 == [["sum_order"]]
-- #5272's own case: the rows of the group with the smallest sum.
#guard movedAt (total (.semi (.read "t") (.fetch (.orderBy sums [{ col := 1 }]) 0 (some 1)) false
  (.bin .eq (.field 0) (.field 3))) 2) 2 == [["sum_order"]]
-- Above a filter on a rank by the sum; the rank alone moves no row.
#guard movedAt (total (.filter (.window sums [] [{ col := 1 }] [.rowNumber])
  (.bin .lt (.field 3) (.lit (.int 2)))) 2) 2 == [["sum_order"]]
#guard movedAt (total (.window sums [] [{ col := 1 }] [.rowNumber]) 2) 2 == []
-- A choice that only ties decide is the numbering's.
#guard movedAt (total (.fetch (.orderBy (.read "t") [{ col := 0 }]) 0 (some 1)) 2) 2
  ["tie_order", "tie_pick"] == []
-- A filter on a scalar function of the row, whose value is the engine's but the same in both.
#guard movedAt (total (.filter (.read "t") (.bin .lt (.un (.fmath .ln) (.field 1))
  (.lit (.float 0)))) 2) 2 ["on_log_zero", "nan_creation", "float_overflow", "zero_sign"] == []

-- #5615: the rows are the same, and a rounded sum decides which values are added up.
private def picked (e : Expr) : Expr := .ifThen small e (.lit .null)
#guard movedBy (sumOf sums (picked (.field 2))) (.sumWraps, picked (.field 2)) == [["sum_order"]]
-- Its twin over decimals, and over a column that a step below decided.
private def cents : Expr := .un (.decimal 10 2) (.field 2)
#guard movedBy (sumOf sums (picked cents)) (.sumWraps, picked cents) == [["sum_order"]]
#guard movedAt (total (.project sums [picked (.field 2)]) 3) 3 == [["sum_order"]]
-- A cast of the rounded sum.
private def whole : Expr := .un .ftoi (.un .froundEven (.field 1))
#guard movedBy (sumOf sums whole) (.sumWraps, whole) == [["sum_order"]]
-- Per window. The rounded sum beside the operand moves nothing.
private def over (e : Expr) : Rel := .window sums [] [] [.agg { fn := .sum, arg := e } [] .all]
#guard movedBy (over (picked (.field 2))) (.sumWraps, picked (.field 2)) == [["sum_order"]]
#guard movedBy (over (.field 2)) (.sumWraps, .field 2) == []
-- The table's own columns: `SUM(n)`, and `SUM(CASE WHEN x < 0 THEN n END)`.
#guard movedAt (total (.read "t") 2) 2 == []
#guard movedBy (sumOf (.read "t") (picked (.field 2))) (.sumWraps, picked (.field 2)) == []
-- A sum of doubles near infinity: the rounded operand is the stated limit, its rows still count.
private def doubles (r : Rel) : Rel := .aggregate r [] [{ fn := .fsum, arg := .field 1 }]
#guard movedBy (doubles sums) (.infinite, .field 1) == []
#guard movedBy (doubles (.filter sums small)) (.infinite, .field 1) == [["sum_order"]]
end AssumedMoved

/-! ## The plans of #5309

`f(AVG(x))` over `x` in `[0, 0.1]`, at most 1,000 rows, on DuckDB, whose sums have an order of
their own. -/

private def int (i : Int) : Expr := .lit (.int i)
private def dbl (x : Float) : Expr := .lit (.float (FloatCode.ofFloat x))
private def means : Rel :=
  .aggregate (.fetch (.read "t") 0 (some 1000)) [.field 0] [{ fn := .avg, arg := .field 1 }]
private def overMean : Expr := .bin .fsub (dbl 0.1) (.field 1)
private def raisesOn (r : Rel) (X : List String := ["sum_order"]) (most : Float := 0.1) :
    List Issue :=
  let x : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat most)⟩, nk := some .float }
  let n : AVal := { int := some Bound.top, nk := some .int }
  letI := Boxes.Ambient.none
  (builtinEngines.filter (·.name == "duckdb")).flatMap fun E =>
    (ownIssues builtinEngines E (fun _ => ⟨2, []⟩) (fun _ => [n, x]) (fun _ => [])
      WindowKeys.none X r).issues.map (·.1)

#guard raisesOn (.project means [.un (.fmath .sqrt) overMean]) == [.domain]
#guard raisesOn (.project means [.un (.fmath .ln) overMean]) == [.domain]
#guard raisesOn (.project means [.bin .fdiv (dbl 1) overMean]) ==
  [.divByZero]
-- The clamp keeps the argument inside.
#guard raisesOn (.project means [.un (.fmath .sqrt) (.bin .greatest overMean (dbl 0))]) == []
-- So does a `CASE` that asks first, and a divisor that is NULL where it would be zero.
#guard raisesOn (.project means [.ifThen (.bin .lt overMean (dbl 0)) (.lit .null)
  (.un (.fmath .sqrt) overMean)]) == []
#guard raisesOn (.project means [.bin .fdiv (dbl 1)
  (.ifThen (.bin .eq overMean (dbl 0)) (.lit .null) overMean)]) == []
#guard raisesOn (.project means [.ifThen (.un .not (.bin .eq overMean (dbl 0)))
  (.bin .fdiv (dbl 1) overMean) (.lit .null)]) == []
-- That holds of a column the engine's description doesn't speak of as well.
#guard raisesOn (.project (.project means [.un .itof (.un .ftoi (.field 1))]) [.bin .fdiv (dbl 1)
  (.ifThen (.bin .eq (.field 2) (dbl 0)) (.lit .null) (.field 2))]) ["sum_order", "float_to_int"] == []
-- A condition it doesn't speak of leaves the others: `x > 0` here, beside a cast of `x`.
#guard raisesOn (.project (.filter (.filter means (.bin .lt (dbl 0) (.field 1)))
  (.bin .lt (.un .ftoi (.field 1)) (.lit (.int 5)))) [.bin .fdiv (dbl 1) (.field 1)])
  ["sum_order", "float_to_int"] == []
-- A filter's condition is asked too.
#guard raisesOn (.filter means (.bin .lt (.un (.fmath .sqrt) overMean) (dbl 0.1))) == [.domain]
-- DD-3 (ruling 662): `VAR_POP` and `STDDEV_POP` of one NaN or infinity are 0 on DuckDB. A bounded
-- column has none, and a sample's variance of one value is NULL on both.
private def variancesOn (r : Rel) (x : AVal) (X : List String := []) : List Expr :=
  letI := Boxes.Ambient.none
  (builtinEngines.filter (·.name == "duckdb")).flatMap fun E =>
    (ownStatistics builtinEngines E (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, x]) (fun _ => [])
      WindowKeys.none X r).map (·.2.1)
private def varOver (r : Rel) (sample sqrt : Bool) (e : Expr) : Rel :=
  .aggregate r [.field 0] [{ fn := .var sample sqrt, arg := e }]
private def upTo (hi : Int) (lo : Int := FloatCode.ofInt 0) : AVal :=
  { null := true, int := some ⟨some lo, some hi⟩, nk := some .float }
#guard [false, true].all fun sqrt =>
  variancesOn (varOver (.read "t") false sqrt (.field 1)) (upTo (FloatCode.ofInt 9)) == [] &&
    [upTo FloatCode.nan, upTo FloatCode.posInf, upTo (FloatCode.ofInt 9) FloatCode.negInf, AVal.top].all
      fun x => variancesOn (varOver (.read "t") false sqrt (.field 1)) x == [.field 1] &&
        variancesOn (varOver (.read "t") true sqrt (.field 1)) x == []
-- The same over a window.
#guard variancesOn (.window (.read "t") [0] [] [.agg { fn := .var false false, arg := .field 1 } [] .all])
  (upTo FloatCode.nan) == [.field 1]
-- An argument that DuckDB adds up in its own order is described by DuckDB's own values: finite where
-- no sum can overflow, and maybe infinite where one can, for a sample and a covariance too (ruling
-- 665, C1). The same with nothing moved is the reference's.
#guard [false, true].all fun sample =>
  let on (x : AVal) (X : List String) : List Expr :=
    variancesOn (varOver means sample false (.field 1)) x X
  let big := AVal.join (upTo (FloatCode.ofFloat 1.7e308)) (upTo 0 (FloatCode.ofFloat (-1.7e308)))
  let cov : Rel := .aggregate means [] [{ fn := .cov sample, arg := .bin .pair (.field 1) (dbl 1) }]
  on (upTo (FloatCode.ofInt 9)) ["sum_order"] == [] && on big ["sum_order"] == [.field 1] &&
    on big [] == [] && (variancesOn cov big ["sum_order"]).length == 1 && variancesOn cov big == [] &&
    variancesOn cov (upTo (FloatCode.ofInt 9)) ["sum_order"] == []
-- A correlation is always listed on DuckDB, over a window too, and a covariance never (ruling 665).
private def pairsOver (f : AggFn) (window : Bool) : Rel :=
  let pair : Expr := .bin .pair (.field 1) (.field 1)
  if window then .window (.read "t") [0] [] [.agg { fn := f, arg := pair } [] .all]
  else .aggregate (.read "t") [.field 0] [{ fn := f, arg := pair }]
#guard letI := Boxes.Ambient.none
  (builtinEngines.filter (·.name == "duckdb")).all fun E => [false, true].all fun w =>
    (ownCorrelations E (fun _ => ⟨2, []⟩) (pairsOver .corr w)).length == 1 &&
      [false, true].all fun sample =>
        ownCorrelations E (fun _ => ⟨2, []⟩) (pairsOver (.cov sample) w) == []
-- A sum over a table of any size has the size of `ownRows` rows where its values are small (ruling
-- 665, H), also of a whole table, in arithmetic and in a sum of such sums. Refused: large values, an
-- inner sum past `ownSize` and a window's sum. (A factor like `1e300` is the plan's own overflow.)
private def sumsOf (r : Rel) : Rel := .aggregate r [.field 0] [{ fn := .fsum, arg := .field 1 }]
private def finiteOver (r : Rel) (e : Expr := .field 1) (most : Float := 10) : Bool :=
  let x := upTo (FloatCode.ofFloat most) (FloatCode.ofFloat (-most))
  (variancesOn (varOver r true false e) x ["sum_order"]).isEmpty
private def tableSum : Rel :=
  .aggregate (.read "t") [] [{ fn := .count, arg := .lit .null }, { fn := .fsum, arg := .field 1 }]
private def windowSum : Rel :=
  .emit (.window (.read "t") [0] [] [.agg { fn := .fsum, arg := .field 1 } [] .all]) [0, 2]
#guard [sumsOf (.read "t"), tableSum, sumsOf (sumsOf (.read "t"))].all fun r => finiteOver r
#guard finiteOver (sumsOf (.read "t")) (.bin .fadd (.field 1) (.field 1))
#guard finiteOver (sumsOf (.read "t")) (most := 1e30)
#guard !finiteOver (sumsOf (.read "t")) (most := 1e150)
#guard !finiteOver (sumsOf (sumsOf (.read "t"))) (most := 1e30)
#guard !finiteOver windowSum
-- Only a statistic reads that size: without a row cap, a cast's check has none (H3).
#guard [(SumRead.size, false), (.anyTable, true)].all fun (read, sized) =>
  letI := Boxes.Ambient.none
  let x := upTo (FloatCode.ofInt 10) (FloatCode.ofInt (-10))
  ((engineEnv builtinEngines "duckdb" (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, x]) (fun _ => [])
    WindowKeys.none (sumsOf (.read "t")) read (some fun _ => true)).getLast?.bind (·.int)).any
      fun b => b.hi.isSome == sized
-- Nothing moves the values: the report's issues are the plan's.
#guard raisesOn (.project means [.un (.fmath .sqrt) overMean]) [] == []
-- `FIRST` keeps a NULL on DuckDB, and is one of the values or NULL (#6545). A list's elements are too.
private def kept (f : AggFn) : Rel := .aggregate (.read "t") [.field 0] [{ fn := f, arg := .field 1 }]
#guard raisesOn (.project (kept (.pick false)) [.un (.fmath .sqrt) (.field 1)]) ["agg_nulls"] == []
#guard raisesOn (.project (kept .collect) [.un (.fmath .sqrt) (.un (.listElement 0) (.field 1))])
  ["agg_nulls"] == []
#guard raisesOn (.project (kept (.pick false)) [.un (.fmath .sqrt) (.bin .fsub (dbl 0) (.field 1))])
  ["agg_nulls"] == [.domain]
-- No theorem covers that: the verdict counts as tested (ruling 655, R1).
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat 0.1)⟩, nk := some .float }
  (builtinEngines.filter (·.name == "duckdb")).all fun E =>
    [(AggFn.pick false, Expr.field 1), (.collect, .un (.listElement 0) (.field 1))].all fun (f, e) =>
      let o := ownIssues builtinEngines E (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, x]) (fun _ => [])
        WindowKeys.none ["agg_nulls"] (.project (kept f) [.un (.fmath .sqrt) e])
      o.issues.isEmpty && o.byRule
-- Neither does one cover a column that gets its range from `FIRST` through a second equality:
-- `sqrt(z)` where `v = z` and `v = first(x)`.
#guard letI := Boxes.Ambient.none
  let x : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat 0.1)⟩, nk := some .float }
  let w : AVal := { nk := some .float }
  let pairs : Rel := .filter (.read "w") (.bin .eq (.field 0) (.field 1))
  (builtinEngines.filter (·.name == "duckdb")).all fun E =>
    let o := ownIssues builtinEngines E (fun _ => ⟨2, []⟩)
      (fun t => if t == "w" then [w, w] else [AVal.top, x]) (fun _ => []) WindowKeys.none ["agg_nulls"]
      (.project (.filter (.cross pairs (kept (.pick false))) (.bin .eq (.field 0) (.field 3)))
        [.un (.fmath .sqrt) (.field 1)])
    o.issues.isEmpty && o.byRule
-- An operand that an option without a description moves as well stays an error.
private def medians : Rel :=
  .aggregate (.read "t") [.field 0] [{ fn := .quantile true 1 2, arg := .field 1 }]
#guard raisesOn (.project (.aggregate medians [] [{ fn := .pick false, arg := .field 1 }])
  [.un (.fmath .sqrt) (.field 0)]) ["agg_nulls", "quantile_interp"] == [.domain]
-- The functions that read `agg_nulls`: another one is described, or left open, before it joins.
#guard ((Functions.all.filter fun f =>
    ((Functions.groups.lookup f.group).getD []).contains "agg_nulls").map (·.ctor)) ==
  [some (.agg .collect), some (.agg (.pick false)), some (.agg (.pick true))]
-- Also with a `FILTER`, an order, or no key, where the group may be empty: NULL is always possible.
private def described (f : AggFn) (keys : List Expr) (filter : Option Expr) (sort : List SortKey) :
    List AVal :=
  let x : AVal := { int := some ⟨some 0, some (FloatCode.ofFloat 0.1)⟩, nk := some .float }
  letI := Boxes.Ambient.none
  engineEnv builtinEngines "duckdb" (fun _ => ⟨2, []⟩) (fun _ => [AVal.top, x]) (fun _ => [])
    WindowKeys.none (.aggregate (.read "t") keys
      [{ fn := f, arg := .field 1, filter := filter, sort := sort }]) (same := some fun _ => true)
#guard [[], [.field 0]].all fun keys => [none, some (.bin .lt (.field 0) (int 5))].all fun c =>
  [[], [{ col := 0 }]].all fun sort => [AggFn.pick false, .pick true, .collect].all fun f =>
    (described f keys c sort).getLast?.any fun v => v.null && (f != .collect || v.list)
-- A cast rounds on DuckDB: of a mean up to 0.6 it is 0 on the reference and may be 1 there.
private def cast : Expr := .un .itof (.un .ftoi (.field 1))
#guard raisesOn (.project means [.un (.fmath .sqrt) (.bin .fsub (dbl 0) cast)])
  ["sum_order", "float_to_int"] (most := 0.6) == [.domain]
#guard raisesOn (.project means [.un (.fmath .sqrt) (.bin .greatest (.bin .fsub (dbl 0) cast) (dbl 0))])
  ["sum_order", "float_to_int"] (most := 0.6) == []
-- In a later step as well.
#guard raisesOn (.project (.project (.read "t") [.un .ftoi (.field 1)])
  [.bin .idiv (int 1) (.bin .sub (int 1) (.field 2))]) ["float_to_int"] (most := 0.6) == [.divByZero]
#guard raisesOn (.project (.project (.read "t") [.un .ftoi (.field 1)])
  [.bin .idiv (int 1) (.bin .sub (int 2) (.field 2))]) ["float_to_int"] (most := 0.6) == []

-- A cast at the edge of its type, the arithmetic on its result, and a sum of it: `CEIL(10 · m)` is
-- `1` on the reference and `2` on DuckDB.
private def ceiled : Expr := .un .ftoi (.un .fceil (.bin .fmul (.field 1) (dbl 10)))
#guard raisesOn (.project means [ceiled]) == []
#guard raisesOn (.project means [.bin .add (int (2 ^ 63 - 2)) ceiled]) == [.wraps]
#guard raisesOn (.project means [.bin .add (int (2 ^ 63 - 3)) ceiled]) == []
#guard raisesOn (.project means [.bin .idiv (int 10) (.bin .sub (int 2) ceiled)]) == [.divByZero]
#guard raisesOn (.project (.project means [ceiled]) [.bin .add (int (2 ^ 63 - 2)) (.field 2)]) ==
  [.wraps]
-- Lifted DuckDB SQL rounds before it casts, so `float_to_int` moves nothing.
#guard raisesOn (.project means [.bin .add (int (2 ^ 63 - 3)) ceiled]) ["sum_order", "float_to_int"]
  == []
-- A value that a comparison of the rounded mean decides.
#guard raisesOn (.project means [.bin .idiv (int 10)
  (.ifThen (.bin .lt (dbl 0.1) (.field 1)) (int 0) (int 1))]) == [.divByZero]
#guard raisesOn (.aggregate (.fetch (.project means [ceiled]) 0 (some 1)) []
  [{ fn := .sum, arg := .bin .mul (.field 2) (int (2 ^ 62)) }]) == [.wraps, .sumWraps]

-- A mean without a row cap has a size, three times its values' bound, which answers whether a
-- value leaves its type and nothing else (ruling 536).
private def freeMeans : Rel := .aggregate (.read "t") [.field 0] [{ fn := .avg, arg := .field 1 }]
private def asInt (e : Expr) : Expr := .un .ftoi (.un .froundEven e)
#guard raisesOn (.project freeMeans [asInt (.field 1)]) (most := 100) == []
#guard raisesOn (.project freeMeans [.bin .add (int 1) (asInt (.field 1))]) (most := 100) == []
#guard raisesOn (.project freeMeans [asInt (.field 1)]) (most := 4e18) == [.badCast]
#guard raisesOn (.project means [asInt (.field 1)]) (most := 4e18) == []
#guard raisesOn (.project freeMeans [.un (.fmath .acos) (.field 1)]) (most := 0.3) == [.domain]
#guard raisesOn (.project freeMeans [.bin .idiv (int 100) (.bin .sub (int 500) (asInt (.field 1)))])
  (most := 100) == [.divByZero]
-- A window's mean has the size too, and a column that another option moves has none.
#guard raisesOn (.project (.window (.read "t") [0] [] [.agg { fn := .avg, arg := .field 1 } [] .all])
  [asInt (.field 2)]) (most := 100) == []
#guard raisesOn (.project (.aggregate (.read "t") [.field 0]
  [{ fn := .quantile true 1 1, arg := .field 1 }]) [asInt (.field 1)]) ["quantile_interp"]
  (most := 100) == [.badCast]
-- The mean is small enough, the sum that makes it isn't: no size.
#guard raisesOn (.project freeMeans [asInt (.bin .fmul (.field 1) (dbl 1e-300))]) (most := 1e305) ==
  [.badCast]

-- An overflow is DuckDB's infinity and raises nothing, until a function with a domain reads it,
-- in the same expression or in a later step.
private def big : Expr := .bin .fmul (.field 1) (dbl 1e10)
private def back (e : Expr) : Expr := .bin .fadd (.bin .fmul e (dbl 0)) (dbl 1)
private def huge : Float := 1.7976931348623157e298
#guard raisesOn (.project means [big]) (most := huge) == []
#guard (raisesOn (.project means [.un (.fmath .sqrt) (back big)]) (most := huge)).contains .infinite
#guard (raisesOn (.project (.project means [big]) [.un (.fmath .sqrt) (back (.field 2))])
  (most := huge)).contains .infinite
-- A condition on a column the engine casts otherwise bounds nothing: `CAST(2.6 AS BIGINT)` is `2`
-- on the reference and `3` on DuckDB, so `n < CAST(v AS BIGINT)` lets other rows through there.
-- A cast reads one too, and raises on infinity and NaN.
#guard (raisesOn (.project means [.un .ftoi (back big)]) (most := huge)).contains .infinite
private def below : Rel :=
  .filter (.project (.read "t") [.un .ftoi (.field 1)]) (.bin .lt (.field 0) (.field 2))
#guard (raisesOn (.project below [.un (.fmath .sqrt) (.un .itof (.bin .sub (int 1) (.field 0)))])
  ["float_to_int"] (most := 2.6)).contains .domain

end Substrait.Epsilon
