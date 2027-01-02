import Sverify.Core.Kinds

/-!
# The columns that are NULL by their form (#5630, ruling 556)

`Rel.nullCols` finds the columns that hold nothing but NULLs, by the form of
the plan: a bare `NULL`, a `CASE` whose branches are such, and what filters,
joins, unions, groupings, aggregates and windows make of such a column. The
parser and the writer ask it for the kinds that an expression reads (`Columns`), and
`NullColumns` proves it sound and fills such columns in before a plan is written.
-/

namespace Substrait

/-- Is column `i` marked in `ns`? -/
def nullIn (ns : List Bool) (i : Nat) : Bool := ns.getD i false

/-- The marks of the first `n` columns, unmarked where `ns` says nothing. -/
def marksTo (n : Nat) (ns : List Bool) : List Bool := (List.range n).map (nullIn ns)

/-- `e` is NULL on every row whose columns `ns` are NULL, by its form. -/
def Expr.nullForm (ns : List Bool) : Expr → Bool
  | .lit v => v == .null
  | .field i => nullIn ns i
  | .ifThen _ t e => t.nullForm ns && e.nullForm ns
  | _ => false

/-- A measure over such an expression: every aggregate but a count, and those of a
black box, gives NULL for no values (`AggFn.apply`). -/
def Measure.nullForm (ns : List Bool) (m : Measure) : Bool :=
  match m.fn with
  | .count | .bbox _ => false
  | _ => m.arg.nullForm ns

/-- A window function that reads such a column. -/
def WinFn.nullForm (ns : List Bool) : WinFn → Bool
  | .lag c _ d | .lead c _ d => nullIn ns c && d == .null
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => nullIn ns c
  | .agg m _ _ => m.nullForm ns
  | _ => false

/-- NULL on such rows also through the integer arithmetic that passes a NULL on. `nullForm` leaves
it out, since a run may read the functions otherwise (`Impl`). -/
def Expr.allNull (ns : List Bool) : Expr → Bool
  | .un .neg a | .un (.wrap _) a => a.allNull ns
  | .bin .add a b | .bin .sub a b | .bin .mul a b => a.allNull ns || b.allNull ns
  | e => e.nullForm ns

/-- The columns of `r` that hold nothing but NULLs, by the form of its top node: `na` and `nb`
mark those of its inputs, and the first has `n ()` columns. -/
def Rel.nullsOver (n : Unit → Nat) (na nb : List Bool) : Rel → List Bool
  | .read _ | .values _ _ => []
  | .filter _ _ | .fetch _ _ _ | .orderBy _ _ | .distinct _ | .semi _ _ _ _ => na
  | .project _ es => marksTo (n ()) na ++ es.map (·.nullForm na)
  | .emit _ m => m.map (nullIn na)
  | .cross _ _ | .join _ _ _ _ => marksTo (n ()) na ++ nb
  | .unionAll _ _ => (List.range na.length).map fun i => nullIn na i && nullIn nb i
  | .window _ _ _ fns => marksTo (n ()) na ++ fns.map (·.nullForm na)
  | .aggregate _ gs ms => gs.map (·.nullForm na) ++ ms.map (·.nullForm na)
  | .unnest _ c => (List.range na.length).map fun i => i != c && nullIn na i

/-- **The columns of a plan that hold nothing but NULLs**, by its form. -/
def Rel.nullCols (cat : Catalog) : Rel → List Bool
  | .read _ | .values _ _ => []
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ => r.nullCols cat
  | .project r es => (Rel.project r es).nullsOver (fun _ => r.arity cat) (r.nullCols cat) []
  | .emit r m => (Rel.emit r m).nullsOver (fun _ => 0) (r.nullCols cat) []
  | .cross a b => (Rel.cross a b).nullsOver (fun _ => a.arity cat) (a.nullCols cat) (b.nullCols cat)
  | .join a b ty on =>
    (Rel.join a b ty on).nullsOver (fun _ => a.arity cat) (a.nullCols cat) (b.nullCols cat)
  | .unionAll a b => (Rel.unionAll a b).nullsOver (fun _ => 0) (a.nullCols cat) (b.nullCols cat)
  | .window r part sort fns =>
    (Rel.window r part sort fns).nullsOver (fun _ => r.arity cat) (r.nullCols cat) []
  | .aggregate r gs ms => (Rel.aggregate r gs ms).nullsOver (fun _ => 0) (r.nullCols cat) []
  | .unnest r c => (Rel.unnest r c).nullsOver (fun _ => 0) (r.nullCols cat) []

/-! ## What kind a step's expression has over such columns (#7112, ruling 695)

The front ends state a `NULL` without a type as an integer. Beside another value that says nothing:
`coalesce(u, f)` of such a column `u` and a double `f` is a double, for every step above it. So an
expression's kind is read over the columns without the kinds of those (`Columns.reads`). The stated
kind is used only where the expression itself is NULL on every row, and so can decide no value
(`Columns.kindOf`). The parser and the writer, which tells an interval from a time, both read
kinds here (`Rel.columnsOver`). -/

/-- A type of column kinds: the parser's `Kind`, or the writer's. -/
class ColumnKind (K : Type) where
  /-- No kind known. -/
  other : K
  /-- An integer's, the kind a `NULL` without a type is stated as. -/
  isInt : K → Bool
  /-- Does the kind say no type, at any depth? -/
  isOpen : K → Bool

/-- The kinds `ks` of columns, without those the marks `ns` show to be nothing but NULLs. A column
of another kind than an integer's keeps it. -/
def dropNullKinds {K : Type} [ColumnKind K] (ks : List K) (ns : List Bool) : List K :=
  if !ns.any id then ks else
  ks.zipIdx.map fun (k, i) => if ColumnKind.isInt k && nullIn ns i then ColumnKind.other else k

/-- The columns of a relation, as the expressions of the step above read them. -/
structure Columns (K : Type) where
  /-- The kind of each column, a NULL one's as it is stated. -/
  kinds : List K
  /-- The columns that hold nothing but NULLs (`Rel.nullCols`). -/
  nulls : List Bool
  /-- The kinds an expression reads: none for such a column. -/
  reads : List K

def Columns.of {K : Type} [ColumnKind K] (kinds : List K) (nulls : List Bool) : Columns K :=
  ⟨kinds, nulls, dropNullKinds kinds nulls⟩

/-- `c` with further columns after its own. -/
def Columns.append {K : Type} [ColumnKind K] (c d : Columns K) : Columns K :=
  .of (c.kinds ++ d.kinds) (marksTo c.kinds.length c.nulls ++ d.nulls)

/-- **The kind of an expression, measure or window function over the columns `c`**, which `kind`
gives over a list of kinds and which is NULL on every row if `null`. -/
def Columns.kindOf {K : Type} [ColumnKind K] (c : Columns K) (null : Bool) (kind : List K → K) : K :=
  let k := kind c.reads
  if null && ColumnKind.isOpen k then kind c.kinds else k

/-- How the parser or the writer reads the kinds of what stands in a step. -/
structure KindReader (K : Type) where
  expr : List K → Expr → K
  measure : List K → Measure → K
  window : List K → WinFn → K
  /-- The kind of a value that is one of two. -/
  wider : K → K → K
  /-- The kind of a list's elements. -/
  elem : K → K

/-- **The columns of `r`**, given those of its inputs, `a` and `b`. `stated` has the kinds a schema
gives a read, or the source plan a projection's expressions (`other` or none where it gives none). -/
def Rel.columnsOver {K : Type} [ColumnKind K] [BEq K] (f : KindReader K) (stated : List K)
    (a b : Columns K) (r : Rel) : Columns K :=
  let expr (e : Expr) : K := a.kindOf (e.allNull a.nulls) (f.expr · e)
  .of (match r with
    | .read _ | .values _ _ => stated
    | .filter _ _ | .fetch _ _ _ | .orderBy _ _ | .distinct _ | .semi _ _ _ _ => a.kinds
    | .project _ es =>
      a.kinds ++ es.zipIdx.map fun (e, i) => match stated[i]? with
        | some k => if k == ColumnKind.other then expr e else k
        | none => expr e
    | .emit _ m => m.map (a.kinds.getD · ColumnKind.other)
    | .cross _ _ | .join _ _ _ _ => a.kinds ++ b.kinds
    -- A column of NULLs in one input says nothing of the other's kind.
    | .unionAll _ _ =>
      a.kinds.zipIdx.map fun (k, i) =>
        let k' := b.kinds.getD i ColumnKind.other
        let (n, n') := (nullIn a.nulls i, nullIn b.nulls i)
        if ColumnKind.isInt k && n && !(n' && k' == ColumnKind.other) then k'
        else if ColumnKind.isInt k' && n' && !(n && k == ColumnKind.other) then k
        else f.wider k k'
    | .window _ _ _ fns => a.kinds ++ fns.map fun g => a.kindOf (g.nullForm a.nulls) (f.window · g)
    | .aggregate _ gs ms =>
      gs.map expr ++ ms.map fun m => a.kindOf (m.nullForm a.nulls) (f.measure · m)
    | .unnest _ c => a.kinds.set c (f.elem (a.kinds.getD c ColumnKind.other)))
  (r.nullsOver (fun _ => a.kinds.length) a.nulls b.nulls)

end Substrait
