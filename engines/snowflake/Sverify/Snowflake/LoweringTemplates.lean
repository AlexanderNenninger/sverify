import Sverify.Spark.LoweringLemmas
import Sverify.Snowflake.Profile

/-!
# Snowflake's integer templates, proved by hand

Snowflake's integers are `NUMBER(38,0)`: `+`, `-`, `*` and negation are
exact past 64 bits, where the reference raises. The
writer checks the 64-bit range (`int_range_check`); as a template it is a
guard entry (ruling 342 B1):

    CASE WHEN #0 IS INT AND #1 IS INT
      THEN (CASE WHEN op(#0, #1) < -2⁶³ OR 2⁶³ - 1 < op(#0, #1) THEN error ELSE op(#0, #1) END)
      ELSE op(#0, #1) END

which agrees with the reference on every value (`add_agree`, `sub_agree`,
`mul_agree`, `neg_agree`), the names the generator reads
(`Schemas.proofs := Substrait.Snowflake`).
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
theorem sf_and (x y : Value) : Profile.snowflake.bin .and x y = .ok (and3 x y) := by
  rw [sf_bin_ref rfl, Lowering.ref_and]
theorem sf_or (x y : Value) : Profile.snowflake.bin .or x y = .ok (or3 x y) := by
  rw [sf_bin_ref rfl, Lowering.ref_or]
theorem sf_isNum (k : NumKind) (x : Value) :
    Profile.snowflake.un (.isNum k) x = .ok (.bool (x.isNum k)) := by
  rw [sf_un_ref rfl, Lowering.ref_isNum]
theorem sf_raise (m : String) (x : Value) : Profile.snowflake.un (.raise m) x = .error .raised := by
  rw [sf_un_ref rfl, Lowering.ref_raise]

/-! ## The guard -/

/-- `e < -2⁶³ OR 2⁶³ - 1 < e`. -/
def outside64 (e : Expr) : Expr :=
  .bin .or (.bin .lt e (.lit (.int (-(2 ^ 63))))) (.bin .lt (.lit (.int (2 ^ 63 - 1))) e)

/-- The binary template: the 64-bit check on two integers, the native call
elsewhere. -/
def int64Template (f : BinFn) : Expr :=
  let e := Expr.bin f (.field 0) (.field 1)
  .ifThen (.bin .and (.un (.isNum .int) (.field 0)) (.un (.isNum .int) (.field 1)))
    (.ifThen (outside64 e) (.un (.raise "overflow") (.field 1)) e) e

/-- The unary one, for negation. -/
def negTemplate : Expr :=
  let e := Expr.un .neg (.field 0)
  .ifThen (.un (.isNum .int) (.field 0)) (.ifThen (outside64 e) (.un (.raise "overflow") (.field 0)) e) e

def addTemplate : Expr := int64Template .add
def subTemplate : Expr := int64Template .sub
def mulTemplate : Expr := int64Template .mul

omit [Boxes.Ambient] in
theorem addTemplate_must : 0 ∈ addTemplate.must ∧ 1 ∈ addTemplate.must := by
  simp [Expr.must, addTemplate, int64Template, outside64]
omit [Boxes.Ambient] in
theorem subTemplate_must : 0 ∈ subTemplate.must ∧ 1 ∈ subTemplate.must := by
  simp [Expr.must, subTemplate, int64Template, outside64]
omit [Boxes.Ambient] in
theorem mulTemplate_must : 0 ∈ mulTemplate.must ∧ 1 ∈ mulTemplate.must := by
  simp [Expr.must, mulTemplate, int64Template, outside64]
omit [Boxes.Ambient] in
theorem negTemplate_must : 0 ∈ negTemplate.must := by
  simp [Expr.must, negTemplate, outside64]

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
theorem and3_bool (p q : Bool) : and3 (.bool p) (.bool q) = .bool (p && q) := by
  cases p <;> cases q <;> rfl
omit [Boxes.Ambient] in
theorem or3_bool (p q : Bool) : or3 (.bool p) (.bool q) = .bool (p || q) := by
  cases p <;> cases q <;> rfl
omit [Boxes.Ambient] in
theorem isTrue_bool (b : Bool) : (Value.bool b).isTrue = b := by cases b <;> rfl

theorem apply_lt_int (a b : Int) : BinFn.apply .lt (.int a) (.int b) = .bool (decide (a < b)) := rfl

/-- The core of each proof: an expression `e` whose value is Snowflake's
`NUMBER(38,0)` result `s` where the reference's is `r`, the reference raising
past 64 bits. Under the 64-bit check it agrees with `r`. -/
theorem guard_agree (e : Expr) (row : Row) (k : Nat) {s : Int} {r : Outcome}
    (he : e.evalP Profile.snowflake row = (Snowflake.number38 s).getD r)
    (hR : r = if inI64 s then .ok (.int s) else .error .wraps) :
    ((Expr.ifThen (outside64 e) (.un (.raise "overflow") (.field k)) e).evalP
      Profile.snowflake row).Agree r := by
  unfold Snowflake.number38 at he
  by_cases hi : inI64 s = true
  · simp only [hi, ↓reduceIte, Option.getD_none] at he hR
    subst hR
    simp only [outside64, Expr.evalP, he, bind, Except.bind, sf_lt, apply_lt_int, sf_or, or3_bool,
      isTrue_bool, outside64_bool, hi, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
    exact Outcome.agree_refl _
  · simp only [hi, Bool.false_eq_true, ↓reduceIte] at he hR
    subst hR
    by_cases hb : s.natAbs < 10 ^ 38
    · simp only [hb, ↓reduceIte, Option.getD_some] at he
      simp only [outside64, Expr.evalP, he, bind, Except.bind, sf_lt, apply_lt_int, sf_or, or3_bool,
        isTrue_bool, outside64_bool, hi, Bool.not_false, ↓reduceIte, sf_raise]
      trivial
    · simp only [hb, ↓reduceIte, Option.getD_none] at he
      simp only [outside64, Expr.evalP, he, bind, Except.bind]
      trivial

/-- An integer function `f` that Snowflake computes as `NUMBER(38,0)` (`g`),
where the reference raises past 64 bits. -/
theorem int64Template_agree (f : BinFn) (g : Int → Int → Int)
    (hsf : ∀ a b, snowflakeBin f (.int a) (.int b) = Snowflake.number38 (g a b))
    (hnone : ∀ x y, (∀ a b, x = .int a → y = .int b → False) → snowflakeBin f x y = none)
    (hR : ∀ a b, Profile.reference.bin f (.int a) (.int b) =
      if inI64 (g a b) then .ok (.int (g a b)) else .error .wraps)
    (x y : Value) :
    ((int64Template f).evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin f x y) := by
  by_cases hxy : ∃ a b, x = .int a ∧ y = .int b
  · obtain ⟨a, b, rfl, rfl⟩ := hxy
    simp only [int64Template, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, bind,
      Except.bind, sf_isNum, Value.isNum, sf_and, and3_bool, isTrue_bool, Bool.and_self, ↓reduceIte]
    refine guard_agree (.bin f (.field 0) (.field 1)) [.int a, .int b] 1 ?_ (hR a b)
    simp only [Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, bind, Except.bind]
    show (snowflakeBin f _ _).getD _ = _
    rw [hsf]
  · have hn := hnone x y fun a b ha hb => hxy ⟨a, b, ha, hb⟩
    have hg : (and3 (.bool (x.isNum .int)) (.bool (y.isNum .int))).isTrue = false := by
      rw [and3_bool, isTrue_bool]
      cases x <;> cases y <;> simp_all [Value.isNum]
    simp only [int64Template, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, bind,
      Except.bind, sf_isNum, sf_and, hg, Bool.false_eq_true, ↓reduceIte, sf_bin_ref hn]
    exact Outcome.agree_refl _

omit [Boxes.Ambient] in
theorem not_int_int {x y : Value} (h : ∀ a b, x = .int a → y = .int b → False) :
    (∀ a, x ≠ .int a) ∨ (∀ b, y ≠ .int b) := by
  cases x <;> cases y <;> simp_all

theorem ref_int64 (f : BinFn) (g : Int → Int → Int)
    (happly : ∀ a b, BinFn.apply f (.int a) (.int b) = .int (g a b))
    (hissue : ∀ a b, f.issue (.int a) (.int b) = wrapIf (g a b)) (a b : Int) :
    Profile.reference.bin f (.int a) (.int b) =
      if inI64 (g a b) then .ok (.int (g a b)) else .error .wraps := by
  show raiseIf _ _ = _
  rw [hissue, happly]
  by_cases h : inI64 (g a b) = true <;> simp [raiseIf, wrapIf, h, Issue.isError]

theorem add_agree (x y : Value) :
    (addTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .add x y) :=
  int64Template_agree .add (· + ·) (fun _ _ => rfl)
    (fun x y h => by cases x <;> cases y <;> first | rfl | exact (h _ _ rfl rfl).elim)
    (ref_int64 .add _ (fun _ _ => rfl) (fun _ _ => rfl)) x y

theorem sub_agree (x y : Value) :
    (subTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .sub x y) :=
  int64Template_agree .sub (· - ·) (fun _ _ => rfl)
    (fun x y h => by cases x <;> cases y <;> first | rfl | exact (h _ _ rfl rfl).elim)
    (ref_int64 .sub _ (fun _ _ => rfl) (fun _ _ => rfl)) x y

theorem mul_agree (x y : Value) :
    (mulTemplate.evalP Profile.snowflake [x, y]).Agree (Profile.reference.bin .mul x y) :=
  int64Template_agree .mul (· * ·) (fun _ _ => rfl)
    (fun x y h => by cases x <;> cases y <;> first | rfl | exact (h _ _ rfl rfl).elim)
    (ref_int64 .mul _ (fun _ _ => rfl) (fun _ _ => rfl)) x y

theorem sf_neg_notInt {x : Value} (h : ∀ a, x ≠ .int a) :
    Profile.snowflake.un .neg x = Profile.reference.un .neg x :=
  sf_un_ref (by cases x <;> first | rfl | exact absurd rfl (h _))

theorem neg_agree (x : Value) :
    (negTemplate.evalP Profile.snowflake [x]).Agree (Profile.reference.un .neg x) := by
  by_cases hx : ∃ a, x = .int a
  · obtain ⟨a, rfl⟩ := hx
    simp only [negTemplate, Expr.evalP, List.getD_cons_zero, bind, Except.bind, sf_isNum,
      Value.isNum, isTrue_bool, ↓reduceIte]
    refine guard_agree (.un .neg (.field 0)) [.int a] 0 (s := -a) ?_ ?_
    · simp only [Expr.evalP, List.getD_cons_zero, bind, Except.bind]
      rfl
    · show raiseIf _ _ = _
      by_cases h : inI64 (-a) = true <;>
        simp [raiseIf, UnFn.issue, wrapIf, h, Issue.isError] <;> rfl
  · have hn : ∀ a, x ≠ .int a := fun a h => hx ⟨a, h⟩
    have hg : x.isNum .int = false := by cases x <;> simp_all [Value.isNum]
    simp only [negTemplate, Expr.evalP, List.getD_cons_zero, bind, Except.bind, sf_isNum, hg,
      isTrue_bool, Bool.false_eq_true, ↓reduceIte, sf_neg_notInt hn]
    exact Outcome.agree_refl _

end Substrait.Snowflake
