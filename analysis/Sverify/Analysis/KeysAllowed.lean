import Sverify.Analysis.Keys

/-!
# Derived keys over every result the reference allows (M3, ruling 382)

`Rel.keys_sound_allowed` takes the key part of `Rel.keysFds_sound_allowed`
from `Keys.lean`. Those keys justify the checker's window keys on every result
the reference allows (`Rel.keyedWindows_soundAllI`), so the analysis can use
them (`Rel.aeval_sound_allowedKeyed`).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **Derived keys hold on every allowed result.** -/
theorem Rel.keys_sound_allowed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) :
    ∀ {r : Rel}, r.WF cat → ∀ k ∈ r.keys cat A F K, ∀ {out : Relation}, r.Allowed cat out →
      KeyOn k out :=
  fun hwf k hk _ ho => (Rel.keysFds_sound_allowed hcat hA hF hK hwf ho).1 k hk

/-- The window-key oracle of `ContractCheck` holds on every result the reference
allows. -/
theorem Rel.keyedWindows_soundAllI {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) : (Rel.keyedWindows cat A F K).SoundAllI Profile.reference.table cat := by
  intro r part sort h hwf i hi
  obtain ⟨k, hk, hsub⟩ := List.any_eq_true.mp h
  simp only [List.all_eq_true, decide_eq_true_eq] at hsub
  exact (keys_sound_allowed hcat hA hF hK hwf k hk ((Rel.allowedI_reference cat r i).mp hi)).superset hsub

/-- **The analysis with window keys describes every row of every allowed
result.** -/
theorem Rel.aeval_sound_allowedKeyed {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {K : TableCond}
    (hK : K.Hold cat) {r : Rel} (hwf : r.WF cat) {out : Relation} (h : r.Allowed cat out) :
    ∀ row ∈ out, EnvMem (r.aeval cat A F (Rel.keyedWindows cat A F K)) row :=
  Rel.aeval_sound_allowedSz hcat hA hF (Rel.keyedWindows_soundAllI hcat hA hF hK) (sz := false)
    hwf nofun h

end Substrait
