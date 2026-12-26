import SubstraitLean.Epsilon

/-!
# Postconditions that hold on every engine's doubles (#1045)

A postcondition is proved of the reference's values (`ContractCheck`). Where
an output double column is an engine's own sum or statistic, the engine's
value differs from the reference's by up to the column's bound `ε`
(`Report.epsilon`). A postcondition that reads such a column holds on the
engine too when it holds of every value the engine may give: the column's
abstract value widened by `ε` on both sides (`Bound.widen`), in the sign the
engine's own value keeps (`Epsilon.engineEnv`, `EngineSign.lean`). That is
**engine-robust**: `robust` reports it per postcondition, and the routes
refuse only a postcondition that is not (`routes._plan_bound`).

Soundness: an engine value `v` within `ε` of the reference's `r`
(`epsilon_sum_cr`, `epsilon_var_cr`, …) is in the widened bound
(`Bound.widen_mem`). A sum of values of one sign keeps that sign in
every order but Kahan's (`FloatBounds.StdModel.TreeSum.sign`); a variance
is clamped at `0` (`Stat.clamp_near`). A double computed from one keeps a sign
only where the engine's own operands give it one (`Expr.engineAbs_mem`, #5205):
`0.1 - AVG(x)` does not. So `engineVal_mem` gives the
engine's row the environment the postcondition is checked in, and
`Expr.absD_sound` its value there.
-/

namespace Substrait.EngineRobust

open Lean (Json toJson)
open ContractCheck ShardCheck Parse

/-- The values an engine may give for an output column whose reference value
`a` describes: within `t` of it (`none`: no bound on the distance), and in `s`. -/
def engineVal (t : Option Nat) (s : Bound) (a : AVal) : AVal :=
  { a with int := a.int.map fun b => (t.elim Bound.top b.widen).meet s }

/-- **The engine's value is in `engineVal`**: NULL where the reference's is, else within `t`
of it, and in `s`, what `Epsilon.engineEnv` keeps of its sign, by canonical codes (D31). -/
theorem engineVal_mem {a : AVal} {t : Option Nat} {s : Bound} {r v : Int} (hr : a.Mem (.float r))
    (hv : ∀ n, t = some n →
      (FloatCode.scaled (FloatCode.canon v) - FloatCode.scaled (FloatCode.canon r)).natAbs ≤ n)
    (hs : s.Mem (FloatCode.canon v)) : (engineVal t s a).Mem (.float v) := by
  obtain ⟨b, hb, hm, hk⟩ := hr
  refine ⟨(t.elim Bound.top b.widen).meet s, by simp [engineVal, hb], Bound.mem_meet ?_ hs, hk⟩
  cases t with
  | none => exact Bound.mem_top _
  | some n => exact Bound.widen_mem hm (hv n rfl)

/-- `t` units of `2⁻¹⁰⁷⁴` at least the reported `ε ≥ 0`, read exactly from
its JSON number: `⌈ε · 2¹⁰⁷⁴⌉`. -/
def scaledOf (n : Lean.JsonNumber) : Nat :=
  Epsilon.unitsUp (ExactBound.ofJsonNumber n)

/-- The engines whose sums keep the sign by the theorem (`Epsilon.treeSums`): an engine-robust
postcondition is proved there, and tested on the others. -/
def signKeptOn (es : List EngineProfile) : List String :=
  (es.filter Epsilon.treeSums).map (·.name)

-- Every built-in engine's sums are trees (Polars's streaming sums,
-- polars-sum-float-streaming; Kahan's is the in-memory engine's, #2411).
#guard signKeptOn builtinEngines == ["duckdb", "polars", "spark"]

variable [Boxes.Ambient]
/-- `"robust"` of a `--contract` request: per postcondition, in the order of
`"ensures"`, `{"robust": …, "proved_on": […]}`: whether it is certainly TRUE
over the values every engine may give (`engineVal`), and the engines where
that is a theorem (`signKeptOn`; tested on the others), and its own evaluation
raises on no row (`Request.postRaisesIn`, #4469): each double column `Report.epsilon` bounds widened by
its `"abs"`, in the sign that every engine's own value keeps, and away from `0` where it
is (`Epsilon.engineEnv`). `"proved_on"` is empty where a column that is not a measure's own
(`Epsilon.ownCols`) needs its sign: those steps count as tested (ruling 521, amendment J). It is
asked engine by engine: it leaves out one whose bound the postcondition needs and no theorem gives
(the column's `"proved_on"`, else its `"proved"`, #5233), and one where a function with a domain
keeps its argument inside by such a step (`domainsByRuleOn`).
A column with no bound on its distance (`"abs": null`) has that sign alone: a
postcondition that reads more of it (`avg <= 100`) is not robust. A column
with no entry is exact and keeps its abstract value. -/
def robust (es : List EngineProfile) (P : Epsilon.Parsed) : Except String Json := do
  let R := P.R
  let some plan := R.transform | return Json.arr #[]
  let cat := R.cat
  let A := fun t => tableEnv (R.schemas t) (R.preOf t)
  let F := fun t => (R.preOf t).flatMap Expr.factsOf
  let T := Rel.keyedWindows cat A F { keys := fun _ => [] }
  let env := (plan.root.capReads R.caps).aeval cat A F T
  let names := if plan.names.length == env.length then plan.names
    else (List.range env.length).map (s!"#{·}")
  let eps ← Epsilon.epsilon es P
  let some I := P.I? | return Json.arr #[]
  -- What each engine's own values keep, asked of the columns `eps` names only.
  let kept := Thunk.mk fun _ => es.map fun e =>
    Epsilon.engineEnv es e.name I.cat I.A I.F I.T I.root
  -- What both the reference's bound and every engine's own values keep (`AVal.zeroPart`).
  let keptOf (i : Nat) (a : AVal) : Bound :=
    kept.get.foldl (fun s E => s.join (E.getD i AVal.top).zeroPart) a.zeroPart
  -- Is a column's bound a theorem on `e`? A statistic lists its engines.
  let backed (entry : Json) (e : String) : Bool :=
    match (entry.getObjValAs? (List String) "proved_on").toOption with
    | some on => on.contains e
    | none => ((entry.getObjVal? "proved").bind (·.getObjValAs? Bool "abs")).toOption.getD false
  -- The columns as every engine may give them, or as a theorem says one engine does (`prover`).
  let cols (prover : Option String) (signOf : Nat → AVal → Bound) :=
      (names.zip env).zipIdx.map fun ((n, a), i) =>
    let entry := (eps.getObjVal? n).toOption
    let known := prover.all fun e => entry.any (backed · e)
    match entry.bind (·.getObjVal? "abs" |>.toOption) with
    | none => a
    -- No error, proved or as the engine's facts have it (a black box): the reference's bound
    -- and its sign. A `0` that is not proved gives nothing to a claim by proof.
    | some (.num ⟨0, _⟩) =>
      if known then engineVal (some 0) a.sign a else engineVal none Bound.top a
    -- A bound that is not proved gives a claim by proof the sign alone (#5233).
    | some (.num f) => if f.mantissa < 0 then engineVal none Bound.top a
      else engineVal (if known then some (scaledOf f) else none) (signOf i a) a
    -- No bound on the distance (`"abs": null`): the sign alone.
    | some .null => engineVal none (signOf i a) a
    -- Not a number: nothing is known.
    | some _ => engineVal none Bound.top a
  -- Each postcondition's columns as expressions over the transformation's
  -- output (`Post.plan`).
  let K := ContractCheck.Request.memoKnowledge R.knowsTable R.know
  let safe := (R.postRaises K).flatten.map (·.isEmpty)
  let holds (E : List AVal) := (R.posts.flatMap fun p =>
    let cs := (List.range env.length).map Expr.field ++ p.exprs
    p.mapping.map fun j => ((cs.getD j (.lit .null)).absD E []).certainlyTrue).zipIdx.map
      fun (b, i) => b && safe.getD i false
  let out := holds (cols none keptOf)
  -- Per engine whose sums keep the sign, with what the measures' own theorems give of its
  -- columns. Not by proof where a function with a domain keeps its argument inside by a rule:
  -- that the engine's value is a number rests on it (#5204, ruling 521, J7).
  let byProof : Thunk (List (String × List Bool)) := Thunk.mk fun _ =>
    ((signKeptOn es).filter fun e => !Epsilon.domainsByRuleOn es P e).map fun e =>
      let own := Epsilon.ownCols es e I.cat I.A I.F I.T I.root
      (e, holds (cols (some e) fun i a => if own.getD i false then keptOf i a else Bound.top))
  let provedOn (i : Nat) : List String :=
    (byProof.get.filter (·.2.getD i false)).map (·.1)
  return toJson (out.zipIdx.map fun (b, i) => Json.mkObj [("robust", toJson b),
    ("proved_on", toJson (if b then provedOn i else []))])

/-- `"source_threshold"` issues of a `--contract` request (D52, ruling 104):
where the plan carries a source mark, every row decision that reads a marked
value has one outcome over the band (C-rows), every output column that reads
one has a bound (C-out), every postcondition that reads one holds over it
(C-contract), and every reported key holds through a key inside it that reads
none (C-key, ruling 108). Each failure is an error issue: the source may keep other rows,
or give other values, than the plan Sverify verified. Checked for the engine
the request's `"profile"` names, or for every engine, and for `also` in any case: the loaded engine
whose pass this is. -/
def sourceIssues (es : List EngineProfile) (P : Epsilon.Parsed) (also : Option String := none) :
    Except String (List Json) := do
  let some ⟨_, plan, cat, A, F, _, root, T⟩ := P.I? | return []
  -- No mark, no tainted value: nothing to check (every request comes here).
  unless Epsilon.Rel.hasMark root do return []
  let deps := Epsilon.Rel.markDeps cat root
  let prof := (P.R.input.getObjValAs? String "profile").toOption
  let engines := match prof with
    | some e => if es.any (fun (E : EngineProfile) => E.name == e) then [e]
      else es.map (fun (E : EngineProfile) => E.name)
    | none => es.map (fun (E : EngineProfile) => E.name)
  let engines := (engines ++ also.toList).eraseDups
  let issue (what : String) : Json := Json.mkObj [("kind", toJson "source_threshold"),
    ("error", toJson true), ("assumed", toJson false), ("expr", toJson what),
    ("constant", toJson false), ("under_and_or", toJson false), ("bound", .null),
    ("rests_on", .null)]
  -- C-rows: a decision that may differ over the band.
  let rows := (engines.flatMap fun e => (Epsilon.rowSites es e cat A F T root).filterMap
    fun (ok, dep, what) => if !ok && dep then some what else none).eraseDups
  -- C-out: an output column that reads a marked value and has no bound.
  let names := if plan.names.length == deps.length then plan.names
    else (List.range deps.length).map (s!"#{·}")
  -- Each engine's column bounds, computed once: one pass over the plan per engine.
  let bounds := engines.map fun e => Epsilon.colEps es e cat A F T root
  let cols := ((names.zip deps).zipIdx.filterMap fun ((n, d), i) =>
    if d && bounds.any (fun b => (b.bind (·.getD i none)).isNone)
    then some s!"the column {n}" else none)
  -- C-contract: a postcondition that reads a marked column and does not hold over the band.
  let rob ← robust es P
  let R := P.R
  let robs := (rob.getArr?.toOption.getD #[]).toList.map fun j =>
    (j.getObjValAs? Bool "robust").toOption.getD false
  let posts := (R.posts.flatMap fun p =>
      let cs := (List.range deps.length).map Expr.field ++ p.exprs
      p.mapping.map fun j => cs.getD j (.lit .null)).zip robs
  let contract := posts.filterMap fun (e, r) =>
    if !r && Epsilon.Expr.markDep deps e then some s!"the postcondition {e.render}" else none
  -- C-key (ruling 108): a reported key holds on the engine's result only through
  -- a derived key inside it that reads no marked column.
  let keys := match R.transform with
    | some p =>
      let K := ContractCheck.Request.memoKnowledge R.knowsTable R.know
      let derived := R.derivedKeys K p
      let pdeps := Epsilon.Rel.markDeps R.cat p.root
      (R.keysIn K).filterMap fun (k, ok) =>
        if !ok || derived.any (fun k' => k'.all (k.contains ·) && k'.all fun c => !pdeps.getD c true)
        then none
        else some s!"the key [{", ".intercalate (k.map fun c => names.getD c s!"#{c}")}]"
    | none => []
  return (rows ++ cols ++ contract ++ keys).map issue

end Substrait.EngineRobust
