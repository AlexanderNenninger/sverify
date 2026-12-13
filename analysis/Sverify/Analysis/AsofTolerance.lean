import Sverify.Analysis.AsofExact
import Sverify.Core.Kinds

/-!
# An as-of join with a tolerance, as the native join and the conjunct (#3833)

An engine runs an as-of join with a tolerance as its own as-of join of the
plain site, then the tolerance's conjunct on the matched pair (ruling 424 Q1,
amendment D). This module states that form as a plan of the core, so the
writers emit it and hold no second definition of it:

* `AsofSite.ranked`: the site ranks each left row's matches by the right `on`
  column, latest first, and keeps the first: the builder's layers
  (`asof.py`, a `ROW_NUMBER` partitioned by the left row's number) or the
  lift's (partitioned by every left column). `AsofLayer.isLatestFirst` alone
  asks only that the one sort key is descending.
* `AsofSite.toleranceKinded`: the right `on` column and the bound have one
  numeric kind (`Kind.numKind?`: integers, doubles, dates, timestamps, times
  of day and decimals of one scale). The order argument (ruling 424 L2) holds
  within one kind; across kinds the reference's `<` and the ranking's order
  can disagree. Strings are left out: a builder writes a tolerance by
  subtraction.
* `AsofSite.tolerated`: the plain site, with the conjunct directly above the
  ranking, where the row is still the join's. An inner join filters on it. A
  left join keeps the row and sets the right columns to NULL where it is not
  TRUE, and tests the match first (`ron IS NOT NULL`): an unmatched row's bound
  is never computed (amendment D).
* `Rel.tolerateSites`: every ranked, kinded tolerance site of a plan in that
  form. `Rel.asofSites` still reads each as a plain site at its join.

Errors are outside the refinement this form rests on: `Rel.Allowed` is about
results, and issues are decided apart from them (#2006). A bound that
overflows on a left row with no candidate raises in the reference's join and
not here (D16, ruling 164). The checker runs the form only where the bound's
conjunct carries no issue under the plan's ranges (ruling 424, amendments E
and F), as it decides issues on the plan an engine runs in place of a
rewritten one (`check_run_plan_sound`, #1787).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- The numeric kind of a column's values, for the kinds the order argument
covers; none for any other. -/
def Kind.numKind? : Kind → Option NumKind
  | .int => some .int
  | .float => some .float
  | .date => some .date
  | .time | .timeTz | .timeNs | .timeTzNs => some .ts
  | .tod => some .tod
  | .dec _ s => some (.dec s)
  | _ => none

/-- `e₀ AND … AND eₖ`, with no `TRUE` appended: the conjuncts of a condition
put back together (`Expr.conjuncts`). -/
def Expr.andList : List Expr → Expr
  | [] => .lit (.bool true)
  | [e] => e
  | e :: es => .bin .and e (Expr.andList es)

/-- **How many layers a ranked site has below its ranking** (`AsofSite.ranked`):
0 for the builder's (`ROW_NUMBER` partitioned by the left row's number `c`,
sorted by the right `on` column, its number from 0 in an emit over a
projection, a filter that keeps 0), 1 for the lift's (the right `on` column
projected, `ROW_NUMBER` partitioned by every left column and sorted by it, a
filter that keeps 1); none for any other site. -/
def AsofSite.rankDepth (cat : Catalog) (s : AsofSite) : Option Nat :=
  let n := s.numbered.arity cat
  let m := s.right.arity cat
  match s.layers.reverse with
  | .window [c] [k] [.rowNumber] :: .project ps :: .emit em ::
      .filter (.bin .eq (.field j) (.lit (.int 0))) :: _ =>
    if decide (c < n) && s.numbered.numberedAt cat c && k.col == n + s.ron && k.desc &&
      emitsRowNum0 (n + m) j em ps then some 0 else none
  | .project [.field t] :: .window part [k] [.rowNumber] ::
      .filter (.bin .eq (.field j) (.lit (.int 1))) :: _ =>
    if t == n + s.ron && part == List.range n && k.col == n + m && k.desc &&
      j == n + m + 1 then some 1 else none
  | _ => none

/-- **The site ranks each left row's matches by the right `on` column,
latest first, and keeps the first** (`AsofSite.rankDepth`). -/
def AsofSite.ranked (cat : Catalog) (s : AsofSite) : Bool := (s.rankDepth cat).isSome

/-- **The right `on` column and the tolerance's bound have one numeric kind**
(ruling 424 G7), the tables' kinds being `tk`. -/
def AsofSite.toleranceKinded (cat : Catalog) (tk : String → List Kind) (s : AsofSite) : Bool :=
  match s.tolerance cat, s.numbered.inferKinds cat tk, s.right.inferKinds cat tk with
  | some e, some kl, some kr =>
    let k := kr.getD s.ron .other
    k.numKind?.isSome && (e.kindT (kl ++ kr)).map KT.toKind == some k
  | _, _, _ => false

/-- The tolerance's conjunct, `NOT (right.on < e)`, over the join's row. -/
def AsofSite.boundConj (cat : Catalog) (s : AsofSite) (e : Expr) : Expr :=
  .un .not (.bin .lt (.field (s.numbered.arity cat + s.ron)) e)

/-- The layers that apply the conjunct `b` to a row of `w` columns whose
first `n + m` are the join's, innermost first: an inner join's filter; a left
join's right columns set to NULL where the row has a match (`ron` not NULL)
and `b` is not TRUE, the columns kept in place. -/
def AsofSite.toleranceLayers (s : AsofSite) (n m w : Nat) (b : Expr) : List AsofLayer :=
  match s.type with
  | .inner => [.filter b]
  | .left =>
    let test : Expr := .ifThen (.un .not (.un .isNull (.field (n + s.ron)))) b (.lit (.bool false))
    [.project ((List.range m).map fun j => .ifThen test (.field (n + j)) (.lit .null)),
      .emit (List.range n ++ (List.range m).map (w + ·) ++ (List.range (w - n - m)).map (n + m + ·))]

/-- **The native form of a tolerance site** (ruling 424 Q1, amendment D): the
plain site, its condition without the tolerance, and the conjunct directly
above the ranking. `s` itself where the site is not ranked. -/
def AsofSite.tolerated (cat : Catalog) (s : AsofSite) (e : Expr) : Rel :=
  match s.rankDepth cat with
  | none => s.toRel
  | some d =>
    let n := s.numbered.arity cat
    let m := s.right.arity cat
    let rev := s.layers.reverse
    let step := s.toleranceLayers n m (n + m + d + 1) (s.boundConj cat e)
    AsofLayer.apply (rev.take (d + 1) ++ step ++ rev.drop (d + 1)).reverse
      (.join s.numbered s.right s.type (Expr.andList (s.on.conjuncts.filter (!s.rest.contains ·))))

/-- `r` itself, or its native form where it is a ranked tolerance site whose
`on` column and bound have one numeric kind. -/
def Rel.tolerateAt (cat : Catalog) (tk : String → List Kind) (r : Rel) : Rel :=
  match r.asofSite cat with
  | some s =>
    match s.tolerance cat with
    | some e => if s.ranked cat && s.toleranceKinded cat tk then s.tolerated cat e else r
    | none => r
  | none => r

/-- **Every ranked, kinded tolerance site of a plan in its native form**,
inputs first: a site's innermost node that reads as one is replaced, and the
nodes above it read the result as a plain site. -/
def Rel.tolerateSites (cat : Catalog) (tk : String → List Kind) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => Rel.tolerateAt cat tk (.filter (r.tolerateSites cat tk) c)
  | .project r es => Rel.tolerateAt cat tk (.project (r.tolerateSites cat tk) es)
  | .emit r m => Rel.tolerateAt cat tk (.emit (r.tolerateSites cat tk) m)
  | .window r p s f => Rel.tolerateAt cat tk (.window (r.tolerateSites cat tk) p s f)
  | .fetch r o c => .fetch (r.tolerateSites cat tk) o c
  | .orderBy r k => .orderBy (r.tolerateSites cat tk) k
  | .distinct r => .distinct (r.tolerateSites cat tk)
  | .aggregate r g m => .aggregate (r.tolerateSites cat tk) g m
  | .unnest r c => .unnest (r.tolerateSites cat tk) c
  | .cross a b => .cross (a.tolerateSites cat tk) (b.tolerateSites cat tk)
  | .join a b t c => .join (a.tolerateSites cat tk) (b.tolerateSites cat tk) t c
  | .unionAll a b => .unionAll (a.tolerateSites cat tk) (b.tolerateSites cat tk)
  | .semi a b x c => .semi (a.tolerateSites cat tk) (b.tolerateSites cat tk) x c

end Substrait
