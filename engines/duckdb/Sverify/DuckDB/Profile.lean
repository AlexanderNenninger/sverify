import Sverify.DuckDB.Functions
import Sverify.Analysis.ProfileImpl
import Sverify.Analysis.Knowledge
import Sverify.Frontend.Bind

/-!
# DuckDB's profile (#185)

The soundness of running a verified plan on DuckDB (`Rel.duckdb_sound`):
DuckDB's functions, as the SQL printer writes them, agree with the reference
wherever it does not raise (`Profile.duckdbWritten_faithful`). The profile
itself, `Profile.duckdb` and `Profile.duckdbWritten`, is in
`DuckDB/Functions.lean`, on the core alone. Polars's
and Spark's profiles have their own modules (`Polars/Profile.lean`,
`Spark/Profile.lean`); the core (`Profile.lean`, `Allowed`, `AllowedNear`)
does not import this one.
-/

namespace Substrait

variable [Boxes.Ambient]
/-- **DuckDB, as the SQL printer writes it, agrees with the reference
wherever the reference does not raise**, with IEEE operations on (DuckDB's
default). Elsewhere it differs only where the reference raises: `∞ - ∞` is
NaN, `x / 0.0` is `±∞`, `sqrt(-1)` NaN. (Without IEEE operations, `0 ^ -1`
raises in DuckDB and is `∞` in the reference.) -/
theorem Profile.duckdbWritten_faithful (s : DuckDBSettings) (hs : s.ieeeOps = true) :
    (Profile.duckdbWritten s).impl.Faithful := by
  refine ⟨fun f v h => ?_, fun f v w h => ?_⟩
  · have hr := Profile.reference_faithful.1 f v h
    simp only [Profile.impl, Profile.duckdbWritten, Profile.duckdb] at hr ⊢
    split
    · exact hr
    · rename_i hw
      simp only []
      split
      · rename_i x
        cases f <;> simp only [duckUn, UnFn.duckdbWritten] at hw ⊢ <;> (try split) <;>
          simp_all [UnFn.issue, domainIssue]
      · exact hr
  · have hr := Profile.reference_faithful.2 f v w h
    simp only [Profile.impl, Profile.duckdbWritten] at hr ⊢
    split
    · exact hr
    · rename_i hw
      simp only [Profile.duckdb]
      split
      case h_3 => exact hr
      all_goals
        cases f <;> simp only [duckBin, BinFn.duckdbWritten, BinFn.onFloats, Bool.false_eq_true,
          ite_true, ite_false] at hw ⊢ <;>
          (try split) <;> (try split) <;> (try split) <;>
          simp_all [BinFn.issue, nanIssue, domainIssue, BitOp.apply, atan2?, FloatCode.canon_zero] <;>
          first | omega | (split at h <;> simp at h)

/-- **A verified plan runs correctly on DuckDB.** When `Rel.mayIssues` reports
nothing but integer `SUM`s that may wrap (which keep their check), on every
catalog that satisfies the preconditions `A`, `F`, evaluating the plan with
DuckDB's functions gives `Rel.eval`'s rows, under DuckDB's IEEE operations
(the default), provided the plan's windows read fewer than `2⁶²` rows (the
size hypothesis, `Rel.Small`). Trusted: that `Profile.duckdb` is DuckDB's
(probed: `engines/duckdb/replay/probes.json`), that the SQL printer is
faithful, writing out `MIN % -1` and `<<` (`Profile.duckdbWritten`) and
decimals as `Profile.duckdb` states them (the printer's SQL), and that
DuckDB's aggregates are Lean's (`AggFn.apply`): a profile gives only the
scalar functions. For a double `SUM` or `AVG` that last part does not hold in
general: DuckDB merges partial sums in finishing order and adds a constant
vector as one `fl(k · x)` (#633), so on those the conclusion holds of the
model, and what DuckDB gives is within #85's bound of it (`Profile.duckdb.table`'s
`sum_order` row, `approx`, proved in `float-bounds` as `StdModel.epsilon_sum_cr`
against the reference's correctly rounded sum, D25). -/
theorem Rel.duckdb_sound (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat A F T false).all (·.1.assumed) = true) :
    r.eval cat (Profile.duckdbWritten s).impl = r.eval cat :=
  Rel.guardFree_sound hcat hA hF hT hwf hsmall hs hm (Profile.duckdbWritten_faithful s hieee)

/-- **DuckDB runs the marked expressions without their checks** (ruling 223,
M3): on every catalog that satisfies the preconditions, the plan with the
expressions `Rel.marks` lists written without their checks gives `Rel.eval`'s
rows under DuckDB's IEEE operations; `Expr.issues_nil_of_safe` gives that their
checks, the one against `±∞` included, would not have fired. `Report.run`
writes them so on a checked run (`marksTheorems`). -/
theorem Rel.duckdb_marks (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {caps : String → Option Nat} {u : Bool} {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat)
    (hs : r.looseSub = true) :
    r.evalG (Profile.duckdbWritten s).impl cat (r.marks cat A F T caps u) = r.eval cat :=
  Rel.evalG_marks hcat hA hF hT (Profile.duckdbWritten_faithful s hieee) hwf hsmall hs

/-- **DuckDB runs the plan the checker writes with its marks unchecked**
(ruling 228, B4): the checker writes `r` with the arguments of its nested calls
bound as columns (`Parse.Plan.writtenRoot`, `Rel.bindArgs`), and marks that
root. With the root's own marks unchecked, under DuckDB's IEEE operations, it
gives the rows of the plan the report is about (`Rel.duckdb_marks`,
`Rel.eval_bindArgs`); binding keeps the plan well formed (`Rel.WF_bindArgs`).
The size hypothesis is stated on the root as written. -/
theorem Rel.duckdb_marks_written (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {caps : String → Option Nat} {u : Bool} {r : Rel} (hr : r.WF cat)
    (hsmall : (r.bindArgs cat).Small cat) (hs : (r.bindArgs cat).looseSub = true) :
    (r.bindArgs cat).evalG (Profile.duckdbWritten s).impl cat
      ((r.bindArgs cat).marks cat A F T caps u) = r.eval cat := by
  rw [Rel.duckdb_marks s hieee hcat hA hF hT (Rel.WF_bindArgs hr) hsmall hs, Rel.eval_bindArgs hcat hr]

/-- `Rel.duckdb_sound` on one hypothesis. -/
theorem Knowledge.duckdb_sound (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {K : KnowledgeEnv} (hK : K.Sound cat) {r : Rel} (hwf : r.WF cat)
    (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat K.cols K.facts (K.windows cat) false).all (·.1.assumed) = true) :
    r.eval cat (Profile.duckdbWritten s).impl = r.eval cat :=
  Rel.duckdb_sound s hieee hcat hK.cols hK.facts (hK.windows hcat) hwf hsmall hs hm

end Substrait
