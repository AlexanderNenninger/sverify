import SubstraitLean.Epsilon
import Sverify.Analysis.Taint

/-!
# What an engine's own values may raise (#5309, ruling 527)

Under an engine's own verdict (`semantics="duckdb"`) the plan runs natively, on the engine's
values. The report's issues are the reference's: `sqrt(0.1 - AVG(x))` with every `x` at most
`0.1` raises nowhere there, and on DuckDB, whose mean of three `0.1`s is above `0.1`, it does.
`ownIssues` lists what a function with a domain, or a division, may raise on such values beside
the report's issues, at every position where a plan evaluates an expression (`raiseSites`). Not
yet asked: a cast of a rounded double and the arithmetic on its result, a remainder by one, and a
`SUM` or `AVG` of rounded values that leaves its type (ruling 527, R6).

An operand none of the options without a basis can move (`Rel.taint`, ruling 384) is the
reference's, and the report's issues cover it. Any other is judged by `engineIssues` on the
engine's own description (`engineEnv`). That description speaks of the rounding of doubles and
of the order of rows (`describedOptions`): where another option moves the operand there is none,
and a function with a domain is listed.
-/

namespace Substrait.Epsilon

open Lean (Json toJson)

variable [Boxes.Ambient]

/-- A position of a plan where expressions are evaluated: the relation whose rows they read, the
expressions, and what the position is. -/
structure RaiseSite where
  input : Rel
  exprs : List Expr
  what : String

/-- **Every position where a plan evaluates an expression**, with the rows `Rel.mayIssues` reads
there: a filter's and a join's condition over the loose input, and a projection, grouping key or
measure below one (`u`) as well, since an engine may evaluate it before the condition. No case is
left out, so a new operator doesn't compile until it is placed. Sort keys, partition keys and
`FETCH` counts are columns and constants. -/
def raiseSites : Bool → Rel → List RaiseSite
  | _, .read _ | _, .values _ _ => []
  | _, .filter r c => raiseSites true r ++ [⟨r.loose, [c], "a filter's condition"⟩]
  | u, .project r es =>
    raiseSites u r ++ [⟨if u then r.loose else r, es, "a computed column"⟩]
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r | u, .unnest r _ =>
    raiseSites u r
  | u, .window r _ _ fns =>
    raiseSites u r ++
      [⟨r, (WinFn.aggs fns).flatMap Measure.exprs, "a window's aggregate"⟩]
  | u, .cross a b | u, .unionAll a b => raiseSites u a ++ raiseSites u b
  | _, .join a b _ on | _, .semi a b _ on =>
    raiseSites true a ++ raiseSites true b ++
      [⟨.cross a.loose b.loose, [on], "a join's condition"⟩]
  | u, .aggregate r gs ms =>
    raiseSites u r ++
      [⟨if u then r.loose else r, gs, "a grouping key"⟩,
        ⟨if u then r.loose else r, ms.flatMap Measure.exprs, "an aggregate's argument"⟩]

/-- The options whose other choices `engineEnv` describes: how doubles are added, what an
operation gives where the reference raises (the report lists that issue), and which rows come
first. -/
def describedOptions : List String :=
  ["sum_order", "window_sum_algo", "stat_algo", "nan_creation", "float_overflow",
    "on_domain_error", "on_log_zero", "on_division_by_zero", "date_range", "overflow",
    "zero_sign", "round_zero_sign", "null_order", "clustered", "tie_order", "tie_pick"]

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

/-- Any number of `a`'s kind, for a column the engine makes in a way `engineEnv` doesn't describe. -/
def anyOfKind (a : AVal) : AVal :=
  if a.nk.isSome then { null := true, int := some Bound.top, nk := a.nk } else AVal.top

/-- The operand that decides whether a function with a domain raises: its argument, a quotient's
divisor, and both of a power or a logarithm. `EXP` takes every double. -/
def domainArgs : Expr → List Expr
  | .un (.fmath .exp) _ => []
  | .un f a => if UnFn.onDouble f == .partialIn then [a] else []
  | .bin .fdiv _ b | .bin .fdivIeee _ b => [b]
  | .bin f a b => if BinFn.onDouble f == .partialIn then [a, b] else []
  | _ => []

/-- What one position gives `ownIssues`: its issues, its overflows to `±∞`, whether a function
with a domain reads a value there that the engine moves, and whether one was cleared by a step
without a theorem. -/
structure SiteIssues where
  issues : List (Issue × Expr × String) := []
  overflows : List (Issue × Expr × String) := []
  reads : Bool := false
  byRule : Bool := false

/-- What `ownIssues` finds: the issues, each with its position, and whether a function with
a domain was cleared by a step of `engineAbs` that no theorem of a measure covers (`ownCols`;
ruling 527, R7). -/
structure OwnIssues where
  issues : List (Issue × Expr × String)
  byRule : Bool

/-- **What the plan may raise on the engine `E`'s own values** where the options `X` move them, beside
the issues of its exact ones. An operation that overflows to `±∞` raises nothing itself: that is
the engine's value there (ruling 200 A4 (2)). It is listed where a function with a domain may read
what comes of it, in the same expression or at a later position. -/
def ownIssues (es : List EngineProfile) (E : EngineProfile) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (X : List String) (root : Rel) : OwnIssues :=
  if X.isEmpty then ⟨[], false⟩ else
  let S := TaintSources.ofReset E.table X
  let S' := TaintSources.ofReset E.table (X.filter fun o => !describedOptions.contains o)
  let recip := divRecip es E.name
  let found : List SiteIssues := (raiseSites false root).map fun s =>
    let t := s.input.taint S cat
    let t' := s.input.taint S' cat
    -- Other rows give a value that reads a column of theirs other values, a constant none.
    let exact (y : Expr) : Bool := (!t.rows || y.cols.isEmpty) && !y.tainted S t
    if s.exprs.all exact then {} else
      let known (y : Expr) : Bool := !y.ctors.any S'.call
      -- A call `engineAbs` doesn't follow is the reference's function, unless a source moves it.
      let plain (y : Expr) : Bool := (subExprs y).all fun
        | .un f a => !(Expr.un f a).opaqueCall recip || !S.call (.un f)
        | .bin f a b => !(Expr.bin f a b).opaqueCall recip || !S.call (.bin f)
        | .hof _ _ _ => false
        | _ => true
      let env := s.input.aeval cat A F T
      let eenv := (engineEnv es E.name cat A F T (describedRows S' cat s.input)).zipIdx.map fun
        | (a, k) => if t'.col k then anyOfKind (env.getD k AVal.top) else a
      let own := ownCols es E.name cat A F T s.input
      let byRule (y : Expr) : Bool :=
        !exact y && !(match y with | .field k => own.getD k false | _ => false)
      let moved : List (Expr × List Expr) :=
        s.exprs.map fun x => (x, ((subExprs x).flatMap domainArgs).filter fun d => !exact d)
      let all : List (Issue × Expr × Bool) := moved.flatMap fun (x, ds) =>
        (engineIssues recip exact eenv env true known plain [] x).map fun (i, e) =>
          (i, e, i != Issue.infinite || ds.any fun d => (subExprs d).contains e)
      { issues := (all.filter fun f => f.2.2).map fun (i, e, _) => (i, e, s.what)
        overflows := (all.filter fun f => !f.2.2).map fun (i, e, _) => (i, e, s.what)
        reads := moved.any fun m => !m.2.isEmpty
        byRule := moved.any fun m => m.2.any byRule }
  -- Inner positions come first: an overflow counts where a later one reads.
  let rec kept : List SiteIssues → List (Issue × Expr × String)
    | [] => []
    | s :: rest => s.issues ++ (if rest.any fun r => r.reads then s.overflows else []) ++ kept rest
  ⟨(kept found).eraseDups, found.any (·.byRule)⟩

/-- `ownIssues` of a parsed request, as the report's `"raises"`: each issue the report doesn't
list, by its kind, expression, function and position, and `"raises_tested"`. -/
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
    [("raises", Json.arr rows.toArray), ("raises_tested", toJson found.byRule)]

/-! ## The plans of #5309

`f(AVG(x))` over `x` in `[0, 0.1]`, at most 1,000 rows, on DuckDB, whose sums have an order of
their own. -/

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
-- Nothing moves the values: the report's issues are the plan's.
#guard raisesOn (.project means [.un (.fmath .sqrt) overMean]) [] == []
-- A cast rounds on DuckDB, which the engine's description doesn't say: its value may be anything,
-- and a clamp still bounds it.
private def cast : Expr := .un .itof (.un .ftoi (.field 1))
#guard raisesOn (.project means [.un (.fmath .sqrt) (.bin .fadd cast (dbl 1))])
  ["sum_order", "float_to_int"] == [.domain]
#guard raisesOn (.project means [.un (.fmath .sqrt) (.bin .greatest cast (dbl 0))])
  ["sum_order", "float_to_int"] == []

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
private def below : Rel :=
  .filter (.project (.read "t") [.un .ftoi (.field 1)]) (.bin .lt (.field 0) (.field 2))
#guard raisesOn (.project below [.un (.fmath .sqrt) (.un .itof (.bin .sub (.lit (.int 1)) (.field 0)))])
  ["float_to_int"] (most := 2.6) == [.domain]

end Substrait.Epsilon
