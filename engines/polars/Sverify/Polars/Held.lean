import Sverify.Analysis.Contracts.Plan

/-!
# Where Polars divides exactly (#3909, ruling 441)

Polars divides two operands of one length with its exact kernel, and a dividend of two
or more rows by a length-1 divisor through the reciprocal, `fl(x · fl(1 / y))`
(polars-scalar-divisor). A literal is one value, and so is a column a projection makes
from literals only: the plan does not show which. `Rel.polarsHeld` says, for each column
of a relation, whether Polars holds it at the frame's height, true only where a rule
below says so (polars-materialized-divisor):

- M1: a `values` relation's column, which the translation builds from series. A
  table's column is not held: a caller's frame, a partition column and a missing
  column can each reach the plan as one value, and the context source's columns are
  literals (D80).
- M2: an expression that reads a held column through a field, `+`, `-`, `*`, `/`, a
  negation, `abs` or a cast of an integer to a double. Nothing else: Polars's simplifier
  drops the column from `CASE`, `coalesce` and `fill_null` of literals.
- M3: a grouped aggregate's keys, which it writes one per group whatever its input
  holds, and the measures of a held argument. `min`, `max`, `first` and `mean` of a
  column held as one value stay one value.
- M5: filter, sort, fetch, distinct, emit and semi join keep the flags; union where both
  sides hold the column. Windows' outputs and `unnest` are not held.
- M6: everything else is not held.

M4, a relation of at most one row, is `Rel.polarsHeldOver`: there every operand has one
row, so every division by a column divides exactly.

`Epsilon.exprEps` reads the flags for a division's divisor (`Polars.Expr.held`); with
none it reads every column as not held, which gives the reciprocal's bound.
-/

namespace Substrait
namespace Polars

/-- Does Polars hold `e` at the frame's height, given the columns' flags `held` (M2)? -/
def Expr.held (held : List Bool) : Expr → Bool
  | .field i => held.getD i false
  | .un .fneg a | .un .itof a => Expr.held held a
  -- `abs` as the parser writes it (`Expr.absOf`): Polars's `abs` of a held column.
  | .ifThen (.bin .lt a (.lit (.float 0))) (.un .fneg a₁) f =>
    a₁ == a && (f == a || f == .ifThen (.bin .eq a (.lit (.float 0))) (.lit (.float 0)) a) &&
      Expr.held held a
  | .bin .fadd a b | .bin .fsub a b | .bin .fmul a b | .bin .fdiv a b | .bin .fdivIeee a b =>
    Expr.held held a || Expr.held held b
  | _ => false

end Polars

open Polars in
/-- Whether Polars holds each column of the relation at the frame's height
(`Polars.Expr.held`'s rules, M1 to M6). -/
def Rel.polarsHeld (cat : Catalog) : Rel → List Bool
  | .read t => List.replicate (cat t).arity false
  | .values n _ => List.replicate n true
  | .filter r _ | .orderBy r _ | .fetch r _ _ | .distinct r => Rel.polarsHeld cat r
  | .semi a _ _ _ => Rel.polarsHeld cat a
  | .emit r m => let h := Rel.polarsHeld cat r; m.map (h.getD · false)
  | .project r xs => let h := Rel.polarsHeld cat r; h ++ xs.map (Expr.held h)
  | .aggregate r gs ms =>
    if gs.isEmpty then List.replicate ms.length false
    else
      let h := Rel.polarsHeld cat r
      gs.map (fun _ => true) ++ ms.map fun m => Expr.held h m.arg
  | r@(.cross ..) | r@(.join ..) => List.replicate (r.arity cat) false
  | .unionAll a b => List.zipWith (· && ·) (Rel.polarsHeld cat a) (Rel.polarsHeld cat b)
  | .window r _ _ fns => Rel.polarsHeld cat r ++ fns.map fun _ => false
  | r@(.unnest ..) => List.replicate (r.arity cat) false

/-- The flags an expression directly over `r` reads: every column where `r` has at most
one row (M4), since two length-1 operands are of one length; `Rel.polarsHeld` else. -/
def Rel.polarsHeldOver (cat : Catalog) (r : Rel) : List Bool :=
  match r.maxRows with
  | some n => if n ≤ 1 then List.replicate (r.arity cat) true else r.polarsHeld cat
  | none => r.polarsHeld cat

end Substrait
