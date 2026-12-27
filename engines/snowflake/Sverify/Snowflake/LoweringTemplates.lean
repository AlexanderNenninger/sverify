import Sverify.Spark.LoweringLemmas
import Sverify.Snowflake.Profile

/-!
# Snowflake's integer templates, proved by hand

Snowflake's integers are `NUMBER(38,0)`: `+`, `-`, `*` and negation are
exact past 64 bits, where the reference raises. The
writer checks the 64-bit range (`int_range_check`); as a template it is a
guard entry (ruling 342 B1):

    CASE WHEN op(#0, #1) < -2⁶³ OR 2⁶³ - 1 < op(#0, #1) THEN error ELSE op(#0, #1) END

It asks nothing of the arguments: a result that is no integer (a moved date, a NULL) compares with
neither bound, so the `CASE` gives it as it is. It agrees with the reference on every value
(`add_agree`, `sub_agree`, `mul_agree`, `neg_agree`), the names the generator reads
(`Schemas.proofs := Substrait.Snowflake`).

That is the model's comparison. In Snowflake's SQL a `DATE` or a timestamp beside a number is no
NULL, so the writer may write this template only where the result is an integer by its type.
-/

namespace Substrait.Snowflake

variable [Boxes.Ambient]

/-! ## Snowflake's functions that are the reference's -/

theorem sf_bin_ref {f : BinFn} {x y : Value} (h : snowflakeBin f x y = none) :
    Profile.snowflake.bin f x y = Profile.reference.bin f x y := by
  show (snowflakeBin f x y).getD _ = _; rw [h]; rfl

theorem sf_un_ref {f : UnFn} {x : Value} (h : snowflakeUn f x = none) :
    Profile.snowflake.un f x = Profile.reference.un f x := by
  show (snowflakeUn f x).getD _ = _; rw [h]; rfl

theorem sf_lt (x y : Value) : Profile.snowflake.bin .lt x y = .ok (BinFn.apply .lt x y) := by
  rw [sf_bin_ref rfl, Lowering.ref_lt]
theorem sf_or (x y : Value) : Profile.snowflake.bin .or x y = .ok (or3 x y) := by
  rw [sf_bin_ref rfl, Lowering.ref_or]
theorem sf_raise (m : String) (x : Value) : Profile.snowflake.un (.raise m) x = .error .raised := by
  rw [sf_un_ref rfl, Lowering.ref_raise]

/-! ## The guard -/

/-- `e < -2⁶³ OR 2⁶³ - 1 < e`. -/
def outside64 (e : Expr) : Expr :=
  .bin .or (.bin .lt e (.lit (.int (-(2 ^ 63))))) (.bin .lt (.lit (.int (2 ^ 63 - 1))) e)

/-- `e` with the 64-bit check, which raises with the field `k`. -/
def within64 (e : Expr) (k : Nat) : Expr :=
  .ifThen (outside64 e) (.un (.raise "overflow") (.field k)) e

/-- The binary template. -/
def int64Template (f : BinFn) : Expr := within64 (.bin f (.field 0) (.field 1)) 1

/-- The unary one, for negation. -/
def negTemplate : Expr := within64 (.un .neg (.field 0)) 0

def addTemplate : Expr := int64Template .add
def subTemplate : Expr := int64Template .sub
def mulTemplate : Expr := int64Template .mul

omit [Boxes.Ambient] in
theorem addTemplate_must : 0 ∈ addTemplate.must ∧ 1 ∈ addTemplate.must := by
  simp [Expr.must, addTemplate, int64Template, within64, outside64]
omit [Boxes.Ambient] in
theorem subTemplate_must : 0 ∈ subTemplate.must ∧ 1 ∈ subTemplate.must := by
  simp [Expr.must, subTemplate, int64Template, within64, outside64]
omit [Boxes.Ambient] in
theorem mulTemplate_must : 0 ∈ mulTemplate.must ∧ 1 ∈ mulTemplate.must := by
  simp [Expr.must, mulTemplate, int64Template, within64, outside64]
omit [Boxes.Ambient] in
theorem negTemplate_must : 0 ∈ negTemplate.must := by
  simp [Expr.must, negTemplate, within64, outside64]

/-! ## Agreement -/

omit [Boxes.Ambient] in
theorem inI64_iff (x : Int) : inI64 x = true ↔ -2 ^ 63 ≤ x ∧ x ≤ 2 ^ 63 - 1 := by
  unfold inI64 between
  rw [Bool.and_eq_true]
  exact ⟨fun ⟨h1, h2⟩ => ⟨of_decide_eq_true h1, of_decide_eq_true h2⟩,
    fun ⟨h1, h2⟩ => ⟨decide_eq_true h1, decide_eq_true h2⟩⟩

omit [Boxes.Ambient] in
theorem outside64_bool (s : Int) :
    (decide (s < -(2 ^ 63)) || decide (2 ^ 63 - 1 < s)) = !inI64 s := by
  by_cases h : inI64 s = true
  · have := (inI64_iff s).mp h
    simp only [h, Bool.not_true, Bool.or_eq_false_iff, decide_eq_false_iff_not]
    omega
  · have : ¬(-2 ^ 63 ≤ s ∧ s ≤ 2 ^ 63 - 1) := fun h' => h ((inI64_iff s).mpr h')
    simp only [h, Bool.not_false, Bool.or_eq_true, decide_eq_true_eq]
    omega

omit [Boxes.Ambient] in
theorem or3_bool (p q : Bool) : or3 (.bool p) (.bool q) = .bool (p || q) := by
  cases p <;> cases q <;> rfl
omit [Boxes.Ambient] in
theorem isTrue_bool (b : Bool) : (Value.bool b).isTrue = b := by cases b <;> rfl

theorem apply_lt_int (a b : Int) : BinFn.apply .lt (.int a) (.int b) = .bool (decide (a < b)) := rfl

/-- `o` is `r` within 64 bits: the same outcome, but where `o` is an integer past them `r` raises. -/
def Within64 (o r : Outcome) : Prop :=
  match o with
  | .ok (.int s) => if inI64 s then r = .ok (.int s) else ∃ i, r = .error i
  | .ok v => r = .ok v
  | .error _ => ∃ i, r = .error i

/-- **The core of each proof**: under the 64-bit check an expression agrees with an outcome it is
within 64 bits. -/
theorem within64_agree (e : Expr) (row : Row) (k : Nat) {r : Outcome}
    (h : Within64 (e.evalP Profile.snowflake row) r) :
    ((within64 e k).evalP Profile.snowflake row).Agree r := by
  generalize he : e.evalP Profile.snowflake row = o at h
  match o, h with
  | .error _, ⟨_, h⟩ =>
    subst h
    simp only [within64, outside64, Expr.evalP, he, bind, Except.bind]
    trivial
  | .ok v, h =>
    by_cases hv : ∃ s, v = .int s
    · obtain ⟨s, rfl⟩ := hv
      simp only [Within64] at h
      by_cases hi : inI64 s = true
      · simp only [hi, ↓reduceIte] at h
        subst h
        simp only [within64, outside64, Expr.evalP, he, bind, Except.bind, sf_lt, apply_lt_int, sf_or,
          or3_bool, isTrue_bool, outside64_bool, hi, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
        exact Outcome.agree_refl _
      · simp only [hi, Bool.false_eq_true, ↓reduceIte] at h
        obtain ⟨_, rfl⟩ := h
        simp only [within64, outside64, Expr.evalP, he, bind, Except.bind, sf_lt, apply_lt_int, sf_or,
          or3_bool, isTrue_bool, outside64_bool, hi, Bool.not_false, ↓reduceIte, sf_raise]
        trivial
    · have hr : r = .ok v := by
        cases v <;> first | exact h | exact absurd ⟨_, rfl⟩ hv
      have hl (c : Int) : BinFn.apply .lt v (.int c) = .null := by
        cases v <;> first | rfl | exact absurd ⟨_, rfl⟩ hv
      have hg (c : Int) : BinFn.apply .lt (.int c) v = .null := by
        cases v <;> first | rfl | exact absurd ⟨_, rfl⟩ hv
      subst hr
      simp only [within64, outside64, Expr.evalP, he, bind, Except.bind, sf_lt, hl, hg, sf_or]
      exact Outcome.agree_refl _

omit [Boxes.Ambient] in
/-- Snowflake's exact integer is the reference's within 64 bits. -/
theorem within64_number38 (s : Int) :
    Within64 ((Snowflake.number38 s).getD (raiseIf (wrapIf s) (.int s))) (raiseIf (wrapIf s) (.int s)) := by
  by_cases hi : inI64 s = true
  · simp [Snowflake.number38, Within64, raiseIf, wrapIf, hi]
  · by_cases hb : s.natAbs < 10 ^ 38 <;>
      simp [Snowflake.number38, Within64, raiseIf, wrapIf, hi, hb, Issue.isError]

omit [Boxes.Ambient] in
/-- An outcome that is the reference's too, and no integer past 64 bits. -/
theorem within64_refl {o : Outcome} (h : ∀ s, o = .ok (.int s) → inI64 s = true) : Within64 o o := by
  match o with
  | .error _ => exact ⟨_, rfl⟩
  | .ok v => cases v <;> first | rfl | (simp only [Within64, h _ rfl, ↓reduceIte])

omit [Boxes.Ambient] in
/-- A value that raises where it leaves 64 bits is no integer past them. -/
theorem inI64_of_wrapNum {v : Value} {s : Int} (h : raiseIf (wrapNum v) v = .ok (.int s)) :
    inI64 s = true := by
  have hv := raiseIf_ok h
  subst hv
  by_cases hi : inI64 s = true
  · exact hi
  · simp [raiseIf, wrapNum, Value.numOf?, wrapIf, hi, Issue.isError] at h

omit [Boxes.Ambient] in
/-- A value that does not raise passed each of two checks. -/
theorem raiseIf_else {c : Prop} [Decidable c] {k : Option Issue} {v w : Value}
    (h : raiseIf (if c then some .wraps else k) v = .ok w) : raiseIf k v = .ok w := by
  by_cases hc : c
  · simp [raiseIf, hc, Issue.isError] at h
  · rwa [ite_eq_right hc] at h

/-- The integer function `f` under its template, given that Snowflake's integers are exact (`hsf`) and
that the reference gives no integer past 64 bits (`hin`). -/
theorem int64Template_agree (f : BinFn) (x y : Value)
    (hsf : snowflakeBin f x y = none ∨ ∃ s, snowflakeBin f x y = Snowflake.number38 s ∧
      Profile.reference.bin f x y = raiseIf (wrapIf s) (.int s))
    (hin : ∀ s, Profile.reference.bin f x y = .ok (.int s) → inI64 s = true) :
    ((int64Template f).evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin f x y) := by
  refine within64_agree _ _ 1 ?_
  simp only [Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, bind, Except.bind]
  rcases hsf with hn | ⟨s, hs, hr⟩
  · rw [sf_bin_ref hn]; exact within64_refl hin
  · show Within64 ((snowflakeBin f x y).getD _) _
    rw [hs, hr]; exact within64_number38 s

theorem add_agree (x y : Value) :
    (addTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .add x y) :=
  int64Template_agree .add x y
    (by cases x <;> cases y <;> first | exact .inl rfl | exact .inr ⟨_, rfl, rfl⟩)
    fun _ h => inI64_of_wrapNum h

theorem sub_agree (x y : Value) :
    (subTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .sub x y) :=
  int64Template_agree .sub x y
    (by cases x <;> cases y <;> first | exact .inl rfl | exact .inr ⟨_, rfl, rfl⟩)
    fun s h => by
      have h' : raiseIf (BinFn.issue .sub x y) (BinFn.apply .sub x y) = .ok (.int s) := h
      simp only [BinFn.issue] at h'
      exact inI64_of_wrapNum (raiseIf_else h')

theorem mul_agree (x y : Value) :
    (mulTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .mul x y) :=
  int64Template_agree .mul x y
    (by cases x <;> cases y <;> first | exact .inl rfl | exact .inr ⟨_, rfl, rfl⟩)
    fun _ h => inI64_of_wrapNum h

theorem neg_agree (x : Value) :
    (negTemplate.evalP Profile.snowflake [x]).Agree (Profile.reference.un .neg x) := by
  refine within64_agree _ _ 0 ?_
  simp only [Expr.evalP, List.getD_cons_zero, bind, Except.bind]
  cases x with
  | int a => exact within64_number38 (-a)
  | _ => exact rfl

end Substrait.Snowflake
