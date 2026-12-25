import Sverify.DuckDB.Functions
import Sverify.DuckDB.Lowering
import Sverify.Analysis.ProfileImpl
import Sverify.Analysis.Knowledge
import Sverify.Frontend.Bind

/-!
# DuckDB's profile (#185)

The soundness of running a verified plan on DuckDB (`Rel.duckdb_sound`):
DuckDB's functions, as the SQL printer writes them, agree with the reference
wherever it does not raise (`Profile.duckdbWritten_faithful`). The printer
writes `MIN % -1`, `<<` and the casts of a double to an integer through their
entries in DuckDB's lowering (`Profile.duckdbWritten`), which the generator
proves exact (`Lowering.duckdb_allExact`). `Profile.duckdb` is in
`DuckDB/Functions.lean`, on the core alone. Polars's
and Spark's profiles have their own modules (`Polars/Profile.lean`,
`Spark/Profile.lean`); the core (`Profile.lean`, `Allowed`, `AllowedNear`)
does not import this one.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- `f` as the SQL printer writes it through DuckDB's lowering: its entry's
template (`Lowering.duckdb`) on DuckDB's functions at its default settings,
or DuckDB's own `f` under `s` where the table has none (it has one for every
function, `Lowering.duckdb_total`). -/
def Lowering.duckdbUn (s : DuckDBSettings) (f : UnFn) (x : Value) : Outcome :=
  match Lowering.duckdb.un f with
  | some en => en.tmpl.evalP (Profile.duckdb {}) [x]
  | none => (Profile.duckdb s).un f x

/-- `Lowering.duckdbUn` of a binary function. -/
def Lowering.duckdbBin (s : DuckDBSettings) (f : BinFn) (x y : Value) : Outcome :=
  match Lowering.duckdb.bin f with
  | some en => en.tmpl.evalP (Profile.duckdb {}) [x, y]
  | none => (Profile.duckdb s).bin f x y

/-- **DuckDB's profile as the SQL printer writes it**: the functions of
`UnFn.duckdbWritten` and `BinFn.duckdbWritten` (`MIN % -1`, `<<`, a double cast to
an integer) through their entries in DuckDB's lowering, the rest DuckDB's own
under `s`. -/
def Profile.duckdbWritten (s : DuckDBSettings) : Profile where
  un f := if f.duckdbWritten then Lowering.duckdbUn s f else (Profile.duckdb s).un f
  bin f := if f.duckdbWritten then Lowering.duckdbBin s f else (Profile.duckdb s).bin f

/-- Where the reference does not raise, a function's entry in DuckDB's lowering gives
the reference's value: the entry is exact (`Lowering.duckdb_allExact`) and stated on
every value (`Lowering.duckdb_noneOnDbl`). -/
theorem Lowering.duckdbUn_val (s : DuckDBSettings) {f : UnFn} {v : Value}
    (h : f.issue v = none) : (Lowering.duckdbUn s f v).val = f.apply v := by
  unfold Lowering.duckdbUn
  cases hen : Lowering.duckdb.un f with
  | none =>
    have := Lowering.duckdb_total.1 f
    rw [hen] at this
    cases this
  | some en =>
    have hx : en.exact = true := by
      have := Lowering.duckdb_allExact.1 f
      rw [hen] at this
      simpa using this
    have hd : en.onDbl = false := by
      have := Lowering.duckdb_noneOnDbl.1 f
      rw [hen] at this
      simpa using this
    have ha := en.agree_exact hx v (by simp [hd])
    have hr : Profile.reference.un f v = .ok (f.apply v) := by
      simp [Profile.reference, raiseIf, h]
    rw [hr] at ha
    show (en.tmpl.evalP (Profile.duckdb {}) [v]).val = f.apply v
    revert ha
    cases en.tmpl.evalP (Profile.duckdb {}) [v] <;> simp [Outcome.Agree, Outcome.val]

/-- `Lowering.duckdbUn_val` of a binary function. -/
theorem Lowering.duckdbBin_val (s : DuckDBSettings) {f : BinFn} {v w : Value}
    (h : f.issue v w = none) : (Lowering.duckdbBin s f v w).val = f.apply v w := by
  unfold Lowering.duckdbBin
  cases hen : Lowering.duckdb.bin f with
  | none =>
    have := Lowering.duckdb_total.2 f
    rw [hen] at this
    cases this
  | some en =>
    have hx : en.exact = true := by
      have := Lowering.duckdb_allExact.2 f
      rw [hen] at this
      simpa using this
    have hd : en.onDbl = false := by
      have := Lowering.duckdb_noneOnDbl.2 f
      rw [hen] at this
      simpa using this
    have ha := en.agree_exact hx v w (by simp [hd])
    have hr : Profile.reference.bin f v w = .ok (f.apply v w) := by
      simp [Profile.reference, raiseIf, h]
    rw [hr] at ha
    show (en.tmpl.evalP (Profile.duckdb {}) [v, w]).val = f.apply v w
    revert ha
    cases en.tmpl.evalP (Profile.duckdb {}) [v, w] <;> simp [Outcome.Agree, Outcome.val]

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
    · exact Lowering.duckdbUn_val s h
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
    · exact Lowering.duckdbBin_val s h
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
faithful, writing `MIN % -1`, `<<` and a double cast to an integer through
their entries in DuckDB's lowering (`Profile.duckdbWritten`, as for
`Rel.duckdb_shim_sound`) and decimals as `Profile.duckdb` states them (the
printer's SQL), and that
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
expressions `Rel.marks` lists, or any `ok` takes out of them, written without their checks gives
`Rel.eval`'s rows under DuckDB's IEEE operations; `Expr.issues_nil_of_safe` gives that their
checks, the one against `±∞` included, would not have fired. `Report.run`
writes them so on a checked run (`LoweredEntry.marks`). -/
theorem Rel.duckdb_marks (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {A : String → List AVal} {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {caps : String → Option Nat} {ok : Rel → Expr → Bool} {u : Bool} {r : Rel} (hwf : r.WF cat)
    (hsmall : r.Small cat) (hs : r.looseSub = true) :
    r.evalG (Profile.duckdbWritten s).impl cat (r.marks cat A F T caps u ok) = r.eval cat :=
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
    {caps : String → Option Nat} {ok : Rel → Expr → Bool}
    {kinds : Rel → List Kind} {mask : List Kind → Expr → Bool} {u : Bool} {r : Rel} (hr : r.WF cat)
    (hsmall : (r.bindArgs cat kinds mask).Small cat)
    (hs : (r.bindArgs cat kinds mask).looseSub = true) :
    (r.bindArgs cat kinds mask).evalG (Profile.duckdbWritten s).impl cat
      ((r.bindArgs cat kinds mask).marks cat A F T caps u ok) = r.eval cat := by
  rw [Rel.duckdb_marks s hieee hcat hA hF hT (Rel.WF_bindArgs hr) hsmall hs, Rel.eval_bindArgs hcat hr]

/-- `Rel.duckdb_sound` on one hypothesis. -/
theorem Knowledge.duckdb_sound (s : DuckDBSettings) (hieee : s.ieeeOps = true) {cat : Catalog}
    (hcat : cat.WF) {K : KnowledgeEnv} (hK : K.Sound cat) {r : Rel} (hwf : r.WF cat)
    (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat K.cols K.facts (K.windows cat) false).all (·.1.assumed) = true) :
    r.eval cat (Profile.duckdbWritten s).impl = r.eval cat :=
  Rel.duckdb_sound s hieee hcat hK.cols hK.facts (hK.windows hcat) hwf hsmall hs hm

end Substrait
