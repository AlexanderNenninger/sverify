import Sverify.Core.Kinds

/-!
# The columns that are NULL by their form (#5630, ruling 556)

`Rel.nullCols` finds the columns that hold nothing but NULLs, by the form of
the plan: a bare `NULL`, a `CASE` whose branches are such, and what filters,
joins, unions, groupings, aggregates and windows make of such a column. The
parser asks it for the type of a column (`Rel.readKinds`), and `NullColumns`
proves it sound and fills such columns in before a plan is written.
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

/-- **The columns of a plan that hold nothing but NULLs**, by its form. -/
def Rel.nullCols (cat : Catalog) : Rel → List Bool
  | .read _ | .values _ _ => []
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ => r.nullCols cat
  | .project r es =>
    let ns := r.nullCols cat
    marksTo (r.arity cat) ns ++ es.map (·.nullForm ns)
  | .emit r m => let ns := r.nullCols cat; m.map (nullIn ns)
  | .cross a b | .join a b _ _ => marksTo (a.arity cat) (a.nullCols cat) ++ b.nullCols cat
  | .unionAll a b =>
    let nb := b.nullCols cat
    let na := a.nullCols cat
    (List.range na.length).map fun i => nullIn na i && nullIn nb i
  | .window r _ _ fns =>
    let ns := r.nullCols cat
    marksTo (r.arity cat) ns ++ fns.map (·.nullForm ns)
  | .aggregate r gs ms =>
    let ns := r.nullCols cat
    gs.map (·.nullForm ns) ++ ms.map (·.nullForm ns)
  | .unnest r c =>
    let ns := r.nullCols cat
    (List.range ns.length).map fun i => i != c && nullIn ns i

/-- The kinds `ks` of columns, without those the marks `ns` show to be nothing but NULLs: the
front ends state a `NULL` without a type as an integer. A column of another kind keeps it. -/
def dropNullKinds (ks : List Kind) (ns : List Bool) : List Kind :=
  ks.zipIdx.map fun (k, i) => if k == .int && nullIn ns i then .other else k

end Substrait
