import Sverify.Engines.LoweringRaises
import Sverify.Engines.Sound
import Sverify.Engines.Entry
import Sverify.Snowflake.Lowering

/-!
# Snowflake's Engine value

`Engine.snowflake` runs the plan Snowflake's generated lowering writes
(`Lowering.snowflake`) with its profile's functions where they do not raise
(`Snowflake.impl`, within Snowflake's table by `Profile.snowflake_withinOk`).
Its soundness has two branches, as Spark's (ruling 277), on a catalog of
doubles for a plan whose constants are doubles:

* `Rel.snowflake_sound`: a plan every expression of which the table lowers
  exactly, under guard elimination's side condition (ruling 256 A).
* `Rel.snowflake_sound_or_raises`: any plan the table lowers, every guard
  kept, where Snowflake does not raise (ruling 256 B).

`Engine.snowflake_sound` joins them under `Engine.SnowflakeSide`, and the
checker's entry is `snowflake` (`engine_entry%`). This is branch (ii) of
ruling 346 Q4; branch (i), `SoundRuns`, waits on #2980.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **A verified plan runs on Snowflake, guards dropped** (ruling 256 A). -/
theorem Rel.snowflake_sound {cat : Catalog} (hcat : cat.WF) (hdbl : cat.Dbl) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat)
    {r : Rel} (hwf : r.WF cat) (hsmall : r.Small cat) (hs : r.looseSub = true)
    (hm : (r.mayIssues cat A F T false).all (·.1.assumed) = true) (hc : r.ConstsDbl)
    (hx : r.ExactOnB Lowering.snowflake = true) {r' : Rel}
    (hr : Lowering.snowflake.lowerRel? r = .ok r') :
    r'.eval cat Snowflake.impl = r.eval cat := by
  have h0 := Rel.not_raises_of_assumed hcat hA hF hT hwf hsmall hs hm
  have h1 : ¬r'.Raises Profile.snowflake cat := fun h =>
    h0 (Lowering.lowerRel?_raises_dbl hdbl hc (Rel.exactOn_of_exactOnB hx) hr h)
  rw [Snowflake.impl, Rel.eval_okImpl h1]
  exact Lowering.lowerRel?_sound_dbl hdbl hc hr h1

/-- **A plan Snowflake's table lowers runs correctly on Snowflake, or raises**
(ruling 256 B): every guard kept, the lowered plan gives `Rel.eval`'s rows
where Snowflake does not raise. -/
theorem Rel.snowflake_sound_or_raises {cat : Catalog} (hdbl : cat.Dbl) {r r' : Rel}
    (hc : r.ConstsDbl) (hr : Lowering.snowflake.lowerRel? r = .ok r')
    (h : ¬r'.Raises Profile.snowflake cat) : r'.eval cat Snowflake.impl = r.eval cat := by
  rw [Snowflake.impl, Rel.eval_okImpl h]
  exact Rel.snowflake_lowered_sound hdbl hc hr h

/-- Snowflake, as its generated lowering writes the plan: its profile's
functions where they do not raise. -/
def Engine.snowflake : Engine where
  name := "snowflake"
  profile := Profile.snowflake
  table := Profile.snowflake.table
  obs := Profile.snowflake.obs
  lower r := (Lowering.snowflake.lowerRel? r).toOption
  impl := Snowflake.impl
  within := Snowflake.impl_within

theorem Engine.snowflake_lower {r r' : Rel} (h : Engine.snowflake.lower r = some r') :
    Lowering.snowflake.lowerRel? r = .ok r' := by
  simp only [Engine.snowflake] at h
  cases hr : Lowering.snowflake.lowerRel? r <;> simp_all [Except.toOption]

/-- **Snowflake's side condition**: a catalog of doubles and a plan whose
constants are doubles, and either the first branch's or the second's. -/
def Engine.SnowflakeSide (cat : Catalog) (r : Rel) : Prop :=
  cat.Dbl ∧ r.ConstsDbl ∧ Engine.snowflake.ExactOrNoRaiseSide Lowering.snowflake cat r

/-- **Snowflake's run is sound** under `Engine.SnowflakeSide`. -/
theorem Engine.snowflake_sound : Engine.snowflake.Sound Engine.SnowflakeSide := by
  intro cat r r' hl ⟨hdbl, hc, hb⟩
  have hr := Engine.snowflake_lower hl
  show r.Allowed cat (r'.eval cat Snowflake.impl)
  rcases hb with ⟨hx, _, _, _, ⟨hcat, hA, hF, hT, hsmall⟩, hwf, hs, hm⟩ | hn
  · rw [Rel.snowflake_sound hcat hdbl hA hF hT hwf hsmall hs hm hc hx hr]; exact r.eval_allowed cat
  · rw [Rel.snowflake_sound_or_raises hdbl hc hr (hn r' hl)]; exact r.eval_allowed cat

-- Every function the generated lowering writes natively reads the reference's behaviour from
-- Snowflake's table at each of its options (`nativeOffReference`, ruling 278's addendum), as on
-- the other engines. A native entry for a function that Snowflake computes otherwise fails here,
-- as `dtrunc`'s did: Snowflake's cast of a decimal to an integer rounds.
#guard letI := Boxes.Ambient.none
  nativeOffIs Profile.snowflake.table Profile.snowflake.obs Lowering.snowflake.nativeUn
    Lowering.snowflake.nativeBin
    []
    -- C7: the writer calls `SUBSTR` with starts of at least 1 (`Shim.substr_from_one`).
    [(.bin (.substr none true), "zero_start", "sf-ev-040")]

end Substrait
