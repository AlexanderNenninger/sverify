import Sverify.Core.AllowedP

/-!
# Which columns an option can move (ruling 384, #3175)

A profile's verdict on a plan (`profileMeaning`) proves the reference's
postconditions and keys under the engine's table where every option the plan
reads that the table moves off the reference has a basis. An option without
one used to unprove every condition. `Rel.taint` says which output columns
such an option can move, and whether it can move the rows themselves, so that
a condition reading none of those columns keeps its proof.

The taint is parameterised by its sources (`TaintSources`, ruling 384 C5): the
calls, measures and sorts whose values may differ. `TaintSources.ofReset`
makes them from the options without a basis; ruling 377 (C) can reuse the
analysis with open measures as sources.

A column is tainted where a source computes it or it reads a tainted column.
Two flags go beside the columns (ruling 384 S2, S3):

* `rows`: the result's rows may differ beyond their tainted columns: a filter,
  join or semi condition, or a group key, reads a tainted column or call; a
  `DISTINCT` compares a tainted column; an `UNNEST` expands one; a fetch
  reads a tainted order.
* `order`: the order of the rows may differ: an `ORDER BY` whose keys read a
  tainted column or whose sort is a source. Only a fetch reads it; every node
  that allows any permutation clears it.

A window keeps its rows, so a tainted partition or sort key taints only the
window's own columns (ruling 384 S3). Its functions' columns are tainted
whenever any column of its input is: more than S3 needs, since a function
reading only clean columns would stay clean, but its proof then compares
equal inputs only.
-/

namespace Substrait

open Functions (Ctor)

/-- The calls of an expression, by constructor. -/
def Expr.ctors : Expr → List Ctor
  | .lit _ | .field _ => []
  | .un f a => .un f :: a.ctors
  | .bin f a b => .bin f :: (a.ctors ++ b.ctors)
  | .ifThen c t e => c.ctors ++ t.ctors ++ e.ctors
  | .hof _ l b => l.ctors ++ b.ctors

/-- `e.ctors ++ acc` (`Expr.ctorsAppend_eq`), which copies no list: `ctors`
appends each left operand's list, so on a chain of `OR`s nested on the left
(`x IN (...)`) it copied the chain's again at every level (#1902). -/
def Expr.ctorsAppend : Expr → List Ctor → List Ctor
  | .lit _, acc | .field _, acc => acc
  | .un f a, acc => .un f :: a.ctorsAppend acc
  | .bin f a b, acc => .bin f :: a.ctorsAppend (b.ctorsAppend acc)
  | .ifThen c t e, acc => c.ctorsAppend (t.ctorsAppend (e.ctorsAppend acc))
  | .hof _ l b, acc => l.ctorsAppend (b.ctorsAppend acc)

theorem Expr.ctorsAppend_eq : ∀ (e : Expr) (acc : List Ctor), e.ctorsAppend acc = e.ctors ++ acc
  | .lit _, _ | .field _, _ => rfl
  | .un _ a, acc => by simp [ctorsAppend, ctors, Expr.ctorsAppend_eq a]
  | .bin _ a b, acc => by simp [ctorsAppend, ctors, Expr.ctorsAppend_eq a, Expr.ctorsAppend_eq b]
  | .ifThen c t e, acc => by
    simp [ctorsAppend, ctors, Expr.ctorsAppend_eq c, Expr.ctorsAppend_eq t, Expr.ctorsAppend_eq e]
  | .hof _ l b, acc => by simp [ctorsAppend, ctors, Expr.ctorsAppend_eq l, Expr.ctorsAppend_eq b]

/-- `Expr.ctors`, as compiled code runs it (`Expr.ctors_csimp`). -/
def Expr.ctorsFast (e : Expr) : List Ctor := e.ctorsAppend []

@[csimp] theorem Expr.ctors_csimp : @Expr.ctors = @Expr.ctorsFast := by
  funext e; simp [Expr.ctorsFast, Expr.ctorsAppend_eq]

/-- Where values may differ: a call, a measure, a sort, a window's sliding
sum. -/
structure TaintSources where
  /-- A call of this constructor may give another value. -/
  call : Ctor → Bool
  /-- This measure may give another value over the same rows. -/
  measure : Measure → Bool
  /-- A sort on these keys may order the rows otherwise (NULL placement,
  clustering). -/
  sort : List SortKey → Bool
  /-- A window's double `SUM` or `AVG` may be kept as a sliding sum. -/
  winSum : Bool

/-- The taint of a plan's result: per output column, and of its rows and
their order. -/
structure Taint where
  cols : List Bool
  rows : Bool := false
  order : Bool := false
  deriving Repr, DecidableEq

namespace Taint

/-- Is column `i` tainted? A column past the end is NULL everywhere: clean. -/
def col (t : Taint) (i : Nat) : Bool := t.cols.getD i false

/-- A clean result of `n` columns. -/
def clean (n : Nat) : Taint := ⟨List.replicate n false, false, false⟩

end Taint

variable (S : TaintSources)

/-- Does `e` read a tainted column of `t`, or make a call the sources name? -/
def Expr.tainted (t : Taint) (e : Expr) : Bool :=
  e.ctors.any S.call || e.cols.any t.col

/-- Does a sort on `keys` read a tainted column of `t`, or is it a source? -/
def sortTainted (t : Taint) (keys : List SortKey) : Bool :=
  S.sort keys || keys.any (t.col ·.col)

/-- Does a measure over the rows of `t` give a tainted value: is it a source,
or does its argument, filter or sort (where its function sorts) read a tainted
column or call? -/
def Measure.tainted (t : Taint) (m : Measure) : Bool :=
  S.measure m || m.arg.tainted S t || (m.filter.map (·.tainted S t)).getD false ||
    (m.fn.sorts && sortTainted S t m.sort)

/-- Is a window function's value tainted by a source of its own: its
measure, its measure's sort, or a sliding sum? Every other window function
gives what the reference allows, whatever the table. -/
def WinFn.tainted : WinFn → Bool
  | .agg m _ _ => S.measure m || (m.fn.sorts && S.sort m.sort) ||
      (S.winSum && (decide (m.fn = .fsum) || decide (m.fn = .avg)))
  | _ => false

/-- Column-wise or of two sides of a union. -/
def orCols : List Bool → List Bool → List Bool
  | a :: as, b :: bs => (a || b) :: orCols as bs
  | as, [] => as
  | [], bs => bs

/-- **Which columns and rows of `r`'s result the sources can move.** -/
def Rel.taint (cat : Catalog) : Rel → Taint
  | .read tb => Taint.clean (cat tb).arity
  | .values n _ => Taint.clean n
  | .filter r c => let t := r.taint cat; { t with rows := t.rows || c.tainted S t }
  | .project r es => let t := r.taint cat; { t with cols := t.cols ++ es.map (·.tainted S t) }
  | .emit r m => let t := r.taint cat; { t with cols := m.map t.col }
  | .cross a b => let x := a.taint cat; let y := b.taint cat
      ⟨x.cols ++ y.cols, x.rows || y.rows, false⟩
  | .join a b _ on => let x := a.taint cat; let y := b.taint cat
      let t : Taint := ⟨x.cols ++ y.cols, x.rows || y.rows, false⟩
      { t with rows := t.rows || on.tainted S t }
  | .fetch r _ _ => let t := r.taint cat; { t with rows := t.rows || t.order }
  | .unionAll a b => let x := a.taint cat; let y := b.taint cat
      ⟨orCols x.cols y.cols, x.rows || y.rows, false⟩
  | .window r _ sort fns => let t := r.taint cat
      let own := t.cols.any id || S.sort sort
      ⟨t.cols ++ fns.map fun f => own || f.tainted S, t.rows, false⟩
  | .semi a b _ on => let x := a.taint cat; let y := b.taint cat
      ⟨x.cols, x.rows || y.rows || on.tainted S ⟨x.cols ++ y.cols, false, false⟩, false⟩
  | .orderBy r keys => let t := r.taint cat; { t with order := sortTainted S t keys }
  | .distinct r => let t := r.taint cat; ⟨t.cols, t.rows || t.cols.any id, false⟩
  | .aggregate r gs ms => let t := r.taint cat
      ⟨gs.map (·.tainted S t) ++ ms.map (·.tainted S t),
        t.rows || gs.any (·.tainted S t), false⟩
  | .unnest r c => let t := r.taint cat; ⟨t.cols, t.rows || t.col c, false⟩

/-- The measures whose values the simulation must find afresh: a grouped
measure with a tainted column, and a window aggregate with one. -/
def Rel.taintedMeasures (cat : Catalog) : Rel → List Measure
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ => r.taintedMeasures cat
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
      a.taintedMeasures cat ++ b.taintedMeasures cat
  | .window r _ sort fns => let t := r.taint S cat
      let own := t.cols.any id || S.sort sort
      r.taintedMeasures cat ++ fns.filterMap fun f => match f with
        | .agg m _ _ => if own || f.tainted S then some m else none
        | _ => none
  | .aggregate r _ ms => r.taintedMeasures cat ++ ms.filter (·.tainted S (r.taint S cat))

/-! ## The sources of a reset

`u.refAt X` puts the reference's choices at the options `X`, at every
group (`ProfileTable.refAt`). Its sources are the sites where that moves a value: a call or
measure that `u` gives an extra behaviour at an option of `X` (`ExtraAt`), whatever the scope
(ruling 384 S4; ruling 517 I), or a measure whose function interprets one,
or whose result's member of a class `tie_pick` leaves open (`AggFn.TieOpen`); a sort whose
`null_order` or `clustered` is one; a window's sliding sum. -/

/-- The options `AggFn.AllowedChoice` interprets for `f` (`aggInterpreted`). -/
def AggFn.interp : AggFn → List String
  | .fsum | .avg => ["sum_order"]
  | .var _ _ | .cov _ | .corr => ["stat_algo"]
  | .quantile true _ _ => ["quantile_interp"]
  | _ => []

/-- The sites whose value the reset of `u` at `X` may move. A table that refuses a call at an
option gives it nothing extra there, so the call is no source: that the refusal raises is the
engine's to check (`EngineProfile.refusalsRaise`). -/
def TaintSources.ofReset (u : ProfileTable) (X : List String) : TaintSources where
  call c := X.any (extraAtB u c)
  measure m := X.any (extraAtB u (.agg m.fn)) || m.fn.interp.any X.contains ||
    (X.contains "tie_pick" && m.fn.tieOpenB u)
  sort keys := (!keys.isEmpty && X.contains "null_order") ||
    (keys.any (·.clustered) && X.contains "clustered")
  winSum := X.contains "window_sum_algo"

/-- `S` with every `SUM` a source too, where `wraps`: a `SUM` past its type is wider in an engine
than its table says (ruling 631). It is the measure at each site where the issue analysis can
list a `sumWraps` (`Rel.HasIssue.sumWraps_source`). -/
def TaintSources.orSums (S : TaintSources) (wraps : Bool) : TaintSources :=
  { S with measure := fun m => S.measure m || (wraps && decide (m.fn = .sum)) }

/-- `S'` has every source of `S`. -/
structure TaintSources.Le (S S' : TaintSources) : Prop where
  call : ∀ c, S'.call c = false → S.call c = false
  measure : ∀ m, S'.measure m = false → S.measure m = false
  sort : ∀ keys, S'.sort keys = false → S.sort keys = false
  winSum : S'.winSum = false → S.winSum = false

theorem TaintSources.Le.refl (S : TaintSources) : S.Le S :=
  ⟨fun _ h => h, fun _ h => h, fun _ h => h, fun h => h⟩

theorem TaintSources.le_orSums (S : TaintSources) (wraps : Bool) : S.Le (S.orSums wraps) :=
  ⟨fun _ h => h, fun _ h => (Bool.or_eq_false_iff.mp h).1, fun _ h => h, fun h => h⟩

/-- Is a condition reading `cols` of a result with taint `t` clean: none of
its columns tainted, and the rows not? -/
def Taint.cleanFor (t : Taint) (cols : List Nat) : Bool :=
  !t.rows && !cols.any t.col

/-! ## #3175's shapes

A measure as the only source (`array_agg(x)` under `agg_nulls = KEEP`): its
column alone is tainted; a filter on it taints the rows; a top-N over a sort on
it taints the rows, and the same sort without the fetch only the order. -/

section Examples
private def S₁ : TaintSources := ⟨fun _ => false, fun _ => true, fun _ => false, false⟩
private def agg₁ : Rel := .aggregate (.values 2 []) [.field 0] [{ fn := .mode, arg := .field 1 }]

example (cat : Catalog) : agg₁.taint S₁ cat = ⟨[false, true], false, false⟩ := rfl
example (cat : Catalog) : (Rel.filter agg₁ (.field 1)).taint S₁ cat = ⟨[false, true], true, false⟩ :=
  rfl
example (cat : Catalog) : (Rel.unnest agg₁ 1).taint S₁ cat = ⟨[false, true], true, false⟩ := rfl
example (cat : Catalog) :
    (Rel.fetch (.orderBy agg₁ [{ col := 1 }]) 0 (some 3)).taint S₁ cat = ⟨[false, true], true, true⟩ :=
  rfl
example (cat : Catalog) :
    (Rel.orderBy agg₁ [{ col := 1 }]).taint S₁ cat = ⟨[false, true], false, true⟩ := rfl
end Examples

end Substrait
