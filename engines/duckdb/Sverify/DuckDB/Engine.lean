import Sverify.DuckDB.Lowering
import Sverify.DuckDB.Tables
import Sverify.DuckDB.Profile
import Sverify.Engines.Sound

/-!
# DuckDB's Engine value (#900)

`Engine.duckdb` (IEEE operations, `ieee_floating_point_ops` on, the default)
runs the plan through its lowering (`Lowering.duckdb`), with its profile's
functions where they do not raise (`impl := profile.okImpl`).
`Profile.duckdb_withinOk` proves those within DuckDB's table, and
`Engine.duckdb_sound` that the run is sound: where the lowered plan does not
raise (`Engine.NoRaiseSide`), `okImpl` computes DuckDB's run (`Rel.eval_okImpl`), which the reference
allows (`Rel.duckdb_shim_allowed`).
-/

namespace Substrait

/-- The options at which `Profile.duckdb_withinOk` uses DuckDB's table. -/
def Profile.duckdbExtras : List (Functions.Ctor × String) :=
  FMath.all.map (fun g => (.un (.fmath g), "on_domain_error")) ++
    [(.un .ftoi, "float_to_int"), (.un .ftoiOrNull, "float_to_int"),
     (.bin .fadd, "nan_creation"), (.bin .fsub, "nan_creation"), (.bin .fmul, "nan_creation"),
     (.bin .fdiv, "on_division_by_zero"), (.bin .fdiv, "nan_creation"),
     (.bin .fmod, "nan_creation"), (.bin .fpow, "on_domain_error"),
     (.bin .fatan2, "on_domain_error"), (.bin (.bit .shl), "shift_range"),
     (.bin (.bit .shr), "shift_range")]

theorem Profile.duckdb_extras (e : Bool) :
    (Profile.duckdbExtras.all fun p => extraAtB (Profile.duckdb.table ⟨e, true⟩) p.1 p.2) = true := by
  cases e <;> decide

variable [Boxes.Ambient]

/-- **DuckDB's functions are within its table**, with IEEE operations on:
each value `duckBin` and `duckUn` change is in the scope of an option the
table allows another behaviour (D34): a domain error's NaN, a zero divisor's
`±∞` or NaN or NULL, a created NaN, a shift out of range, a cast's
rounding. With `ieee_floating_point_ops` off, `(-∞) ^ y` has no row (#900). -/
theorem Profile.duckdb_withinOk {s : DuckDBSettings} (hs : s.ieeeOps = true) :
    (Profile.duckdb s).WithinOk (Profile.duckdb.table s) := by
  obtain ⟨e, i⟩ := s
  simp only at hs; subst hs
  refine ⟨fun f v w h => ?_, fun f v w x h => ?_⟩
  · simp only [Profile.duckdb] at h
    cases v with
    | float a =>
      simp only at h
      cases hd : duckUn ⟨e, true⟩ f a with
      | none => rw [hd] at h; exact .inl (raiseIf_ok h)
      | some o =>
        right
        cases f <;> simp only [duckUn, reduceCtorEq] at hd
        case fmath g =>
          split at hd
          · rename_i hc
            refine callExtra_of_at (o := "on_domain_error") (by cases g <;> exact extraAt_of_all (Profile.duckdb_extras _) (by decide)) ?_
            simp [optionScope, Functions.Ctor.issue, UnFn.issueAll, UnFn.issue, domainIssue, hc.2]
          · cases hd
        -- The cast rounds half to even (`float_to_int`, duckdb-R9).
        case ftoi | ftoiOrNull =>
          exact callExtra_of_at (o := "float_to_int") (extraAt_of_all (Profile.duckdb_extras _) (by decide))
            (by simp [optionScope])
    | _ => exact .inl (raiseIf_ok h)
  · -- Each deviation, with the option whose scope it is in.
    have hfl : ∀ {a b : Int}, f.onFloats = true →
        (duckBin ⟨e, true⟩ f a b).getD (Profile.reference.bin f (.float a) (.float b)) = .ok x →
        x = f.apply (.float a) (.float b) ∨
          CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f) [.float a, .float b] := by
      intro a b hf h
      cases hd : duckBin ⟨e, true⟩ f a b with
      | none => rw [hd] at h; exact .inl (raiseIf_ok h)
      | some o =>
        -- IEEE division's NaN and `±∞` are its own values (D39).
        by_cases hi : f = .fdivIeee
        · subst hi; left
          simp only [duckBin] at h hd
          split at h
          · cases h; rfl
          · split at h
            · rename_i _ hn
              have : nanCase .fdivIeee a b = true := by
                simpa only [nanCase] using hn
              cases h; simp only [BinFn.apply, fdiv_of_nanCase_ieee this]
            · rename_i hz hn; simp [hn, hz] at hd
        right
        have nanC : nanCase f a b = true → extraAtB (Profile.duckdb.table ⟨e, true⟩) (.bin f)
            "nan_creation" = true → CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f)
              [.float a, .float b] := fun hn hx => callExtra_of_at hx (by simp [optionScope, hn])
        have dom : (f.issue (.float a) (.float b)) = some .domain → extraAtB
            (Profile.duckdb.table ⟨e, true⟩) (.bin f) "on_domain_error" = true →
            CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f) [.float a, .float b] :=
          fun hi hx => callExtra_of_at hx (by
            simp [optionScope, Functions.Ctor.issue, BinFn.issueAll, hi])
        have zero : FloatCode.canon b = 0 → extraAtB (Profile.duckdb.table ⟨e, true⟩) (.bin f)
            "on_division_by_zero" = true → CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f)
              [.float a, .float b] := fun hb hx => callExtra_of_at hx (by
            simp [optionScope, divisorZero, hb])
        cases f <;> simp only [BinFn.onFloats, Bool.false_eq_true] at hf <;>
          simp only [duckBin] at hd
        case fdivIeee => exact absurd rfl hi
        case fadd | fsub | fmul =>
          split at hd
          · exact nanC (by assumption) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
          · cases hd
        case fdiv =>
          split at hd
          · exact zero (by assumption) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
          · split at hd
            · exact nanC (by assumption) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
            · cases hd
        case fmod =>
          split at hd
          · rename_i hb
            exact callExtra_of_at (o := "nan_creation") (extraAt_of_all (Profile.duckdb_extras _) (by decide))
              (by simp [optionScope, hb])
          · split at hd
            · exact nanC (by assumption) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
            · cases hd
        case fpow =>
          split at hd
          · exact dom (by simp_all [BinFn.issue]) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
          · split at hd
            · rename_i hn hn'
              exact dom (by simp [BinFn.issue, nanIssue, hn', Bool.not_eq_true _ |>.mp hn])
                (extraAt_of_all (Profile.duckdb_extras _) (by decide))
            · cases hd
        case fatan2 =>
          split at hd
          · rename_i hz
            obtain ⟨rfl, rfl⟩ := hz
            exact dom (by simp [BinFn.issue, domainIssue, atan2?, FloatCode.canon_zero])
              (extraAt_of_all (Profile.duckdb_extras _) (by decide))
          · split at hd
            · rename_i _ hz
              exact dom (by simp [BinFn.issue, domainIssue, atan2?, hz.1, hz.2]) (extraAt_of_all (Profile.duckdb_extras _) (by decide))
            · cases hd
    have hint : ∀ {a b : Int}, f.onFloats = false →
        (duckBin ⟨e, true⟩ f a b).getD (Profile.reference.bin f (.int a) (.int b)) = .ok x →
        x = f.apply (.int a) (.int b) ∨
          CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f) [.int a, .int b] := by
      intro a b hnf h
      cases hd : duckBin ⟨e, true⟩ f a b with
      | none => rw [hd] at h; exact .inl (raiseIf_ok h)
      | some o =>
        rw [hd] at h
        simp only [Option.getD] at h
        have zero : b = 0 → extraAtB (Profile.duckdb.table ⟨e, true⟩) (.bin f)
            "on_division_by_zero" = true → CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin f)
              [.int a, .int b] := fun hb hx => callExtra_of_at hx (by
            subst hb; simp [optionScope, divisorZero])
        cases f
        case idiv =>
          simp only [duckBin] at hd
          split at hd
          · rename_i hb
            cases hd; cases e <;> simp only [duckZero, reduceCtorEq, Bool.false_eq_true,
              ↓reduceIte, Except.ok.injEq] at h
            -- NULL for a zero divisor only with `error_on_division_by_zero` off.
            exact .inr (zero hb (by decide))
          · cases hd
        case imod =>
          simp only [duckBin] at hd
          split at hd
          · rename_i hb
            cases hd; cases e <;> simp only [duckZero, reduceCtorEq, Bool.false_eq_true,
              ↓reduceIte, Except.ok.injEq] at h
            -- NULL for a zero divisor only with `error_on_division_by_zero` off.
            exact .inr (zero hb (by decide))
          · split at hd
            · cases hd; simp at h
            · cases hd
        case bit g =>
          have sh : CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin (.bit g)) [.int a, .int b] →
              x = (BinFn.bit g).apply (.int a) (.int b) ∨
                CallExtra (Profile.duckdb.table ⟨e, true⟩) (.bin (.bit g)) [.int a, .int b] := .inr
          cases g with
          | shl => exact sh (callExtra_of_at (o := "shift_range") (extraAt_of_all (Profile.duckdb_extras _) (by decide))
              (by simp [optionScope]))
          | shr => exact sh (callExtra_of_at (o := "shift_range") (extraAt_of_all (Profile.duckdb_extras _) (by decide))
              (by simp [optionScope]))
          | _ => simp [duckBin] at hd
        all_goals first
          | (simp [BinFn.onFloats] at *; done)
          | simp [duckBin] at hd
    simp only [Profile.duckdb] at h
    cases v <;> cases w <;> simp only at h <;> try exact .inl (raiseIf_ok h)
    case float.float a b =>
      split at h
      · exact hfl (by assumption) h
      · exact .inl (raiseIf_ok h)
    case int.int a b =>
      split at h
      · exact .inl (raiseIf_ok h)
      · exact hint (by simp_all) h

/-- DuckDB with IEEE operations (`ieee_floating_point_ops`, the default),
through its lowering (`Lowering.duckdb`, written for the default settings). -/
def Engine.duckdb (s : DuckDBSettings) (hs : s.ieeeOps = true) : Engine where
  name := "duckdb"
  profile := Profile.duckdb s
  table := Profile.duckdb.table s
  obs := Profile.duckdb.obs
  lower r := some (Lowering.duckdb.lowerRel r)
  impl := (Profile.duckdb s).okImpl
  within := Profile.okImpl_within (Profile.duckdb_withinOk hs)

/-- DuckDB at its default settings: where the lowered plan does not raise,
`okImpl` computes DuckDB's run (`Rel.eval_okImpl`), which the reference
allows (`Rel.duckdb_shim_allowed`). -/
theorem Engine.duckdb_sound : (Engine.duckdb {} rfl).Sound (Engine.duckdb {} rfl).NoRaiseSide := by
  intro cat r r' hl hside
  have hr := hside r' hl
  cases hl
  show r.Allowed cat ((Lowering.duckdb.lowerRel r).eval cat (Profile.duckdb {}).okImpl)
  rw [Rel.eval_okImpl (p := Profile.duckdb {}) hr]; exact Rel.duckdb_shim_allowed hr

end Substrait

namespace Substrait
section Example
attribute [local instance] Engine.exampleBoxes

/-- DuckDB on the example of `Sound.lean`: the lowered plan does not raise on it
(`Engine.NoRaiseSide`), so `Engine.contract_sound`'s hypotheses hold
(`Engine.example_contract`) and the postcondition holds on the rows DuckDB's
functions compute. -/
theorem Engine.duckdb_contract_example :
    ∀ row ∈ postRows Engine.examplePost [2]
        ((Lowering.duckdb.lowerRel Engine.examplePlan).eval Engine.exampleCat
          (Engine.duckdb {} rfl).impl),
      ∀ v ∈ row, v = .bool true := by
  refine Engine.example_contract Engine.duckdb_sound (E := Engine.duckdb {} rfl)
    (T' := Lowering.duckdb.lowerRel Engine.examplePlan) rfl ?_
  rintro r' ⟨⟩
  show ¬(Lowering.duckdb.lowerRel Engine.examplePlan).Raises (Profile.duckdb {}) Engine.exampleCat
  simp [Rel.Raises, Engine.examplePlan, Lowering.lowerRel, Rel.mapExprs]
  intro x hx
  have : x = [.int 1] ∨ x = [.int 2] := by simpa [Rel.eval, Engine.exampleCat] using hx
  rcases this with rfl | rfl <;>
    (unfold Expr.RaisesOn; decide +kernel)

end Example

-- Every function the generated lowering writes natively reads the reference's
-- behaviour from the table at each of its options (`nativeOffReference`, ruling
-- 278's addendum), but at the pending functions and options listed. Ruling 282 (F282)
-- accepts the list: it only shrinks (the guard fails on a new entry and on a fixed
-- one), and a pending function stays on the hand-written translation path until
-- its entry is resolved. The check reads options per function (C1) and skips those
-- the observation row absorbs (C2, C3); what is left is ruling 284's C6, a
-- compensation in the writer's rendering, outside the proof.
#guard letI := Boxes.Ambient.none
  nativeOffIs (Profile.duckdb.table {}) Profile.duckdb.obs Lowering.duckdb.nativeUn Lowering.duckdb.nativeBin
    -- `ftoi` and `ftoiOrNull` truncate first in the lowering (`Lowering.ftoi_agree`), and a
    -- decimal cast to an integer casts a multiple of `10ᵏ` (`Lowering.dtruncEntry`, ruling 290).
    []

/-- The functions with an infinite parameter the P4 guard below also walks, which
`LoweringExport.unFns` leaves out: every decimal scale and integer width, and digits
around zero. -/
def DuckDB.paramUnFns : List UnFn :=
  (List.range 39).flatMap (fun k => [.dtrunc k, .dround k, .ftod 38 k, .dtof k,
    .decimal 38 k, .dkind 38 k]) ++
  ([8, 16, 32, 64].flatMap fun b => [.narrow b, .narrowOrNull b, .wrap b]) ++
  ((List.range 9).map fun d => .froundTo (d - 4 : Int))

-- Ruling 290's P4: only `Lowering.dtruncEntry`'s template calls DuckDB's decimal cast to
-- an integer, at each scale, and no other entry, of one argument or two, calls it.
#guard letI := Boxes.Ambient.none
  let isDtrunc : Functions.Ctor → Bool := fun | .un (.dtrunc _) => true | _ => false
  ((LoweringExport.unFns ++ DuckDB.paramUnFns).all fun f => (Lowering.duckdb.un f).all fun e =>
    (match f with | .dtrunc k => e.tmpl == Lowering.dtruncTemplate k | _ => false) ||
      !e.tmpl.ctors.any isDtrunc) &&
  LoweringExport.binFns.all fun f => (Lowering.duckdb.bin f).all fun e =>
    !e.tmpl.ctors.any isDtrunc

-- Ruling 290's P4: DuckDB's `split_part` is called only by the split's entry, behind
-- `Lowering.splitGuard` (`Lowering.split_native_not_excepted`, duckdb-split-part).
#guard letI := Boxes.Ambient.none
  (Lowering.duckdb.bin .splitFirst).any (·.tmpl == Lowering.splitFirstSchemaT) &&
    (LoweringExport.unFns.all fun f => (Lowering.duckdb.un f).all fun e =>
      !e.tmpl.ctors.contains (Functions.Ctor.bin .splitFirst)) &&
    LoweringExport.binFns.all fun f => (Lowering.duckdb.bin f).all fun e =>
      f == .splitFirst || !e.tmpl.ctors.contains (Functions.Ctor.bin .splitFirst)

end Substrait
