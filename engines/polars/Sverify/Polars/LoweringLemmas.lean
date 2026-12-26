import Sverify.Polars.Profile
import Sverify.Polars.Shims

/-!
# Polars's lowering: the hand-written templates (#271)

The entries of Polars's generated lowering (`Sverify.Polars.LoweringOn`) that
the search does not reach: integer `//` and `%`, which floor on Polars
(`Profile.polars`, `division_type` = `FLOOR`) where the reference truncates.
Each template calls Polars's `//` or `%` only on operands of one sign, where
floored and truncated agree, and handles operands of opposite signs with
exact arithmetic (`dadd`, `dsub`, the 128-bit integers of decimals), so no
step raises where the reference gives a value, on integers of any width.
`round` and `ceil` are Polars's own, IEEE's zero included (D75). A decimal cast to a smaller
scale, which rounds half to even on Polars, is `Polars.droundAwayT`, the
reference's half away from zero from Polars's truncation (`Polars.droundEntry`,
ruling 278's addendum). `>>` and `<<`, which Polars lacks, are `Polars.shrTemplate`, the floor
division by `2ᵏ` (`Polars.bit_shr_agree`), and `Polars.shlTemplate`, the
low bits times `2ᵏ` with the next bit as the sign (`Polars.bit_shl_agree`).
A product of decimals is `Polars.dmulTemplate`, Polars's Int128 `*` under a
guard that keeps it below `2¹²⁶` (`Polars.dmul_bound`), and an overflow
elsewhere: one-sided (`Polars.dmulEntry`, ruling 282).
-/

namespace Substrait

variable [Boxes.Ambient]

namespace Polars

/-! ## Polars's functions that are the reference's -/

theorem polars_lt_int (x y : Int) :
    Profile.polars.bin .lt (.int x) (.int y) = .ok (.bool (decide (x < y))) := ref_lt_int x y
theorem polars_and_bool (p q : Bool) :
    Profile.polars.bin .and (.bool p) (.bool q) = .ok (.bool (p && q)) := by
  show Profile.reference.bin .and _ _ = _
  rw [Lowering.ref_and]; cases p <;> cases q <;> rfl
theorem polars_or_bool (p q : Bool) :
    Profile.polars.bin .or (.bool p) (.bool q) = .ok (.bool (p || q)) := by
  show Profile.reference.bin .or _ _ = _
  rw [Lowering.ref_or]; cases p <;> cases q <;> rfl
theorem polars_dadd_int (x y : Int) :
    Profile.polars.bin .dadd (.int x) (.int y) = .ok (.int (x + y)) := Lowering.ref_dadd _ _
theorem polars_dsub_int (x y : Int) :
    Profile.polars.bin .dsub (.int x) (.int y) = .ok (.int (x - y)) := Lowering.ref_dsub _ _

/-- Polars's `//` of two integers of one sign (or a zero) is the reference's:
the floored and the truncated quotient agree. -/
theorem polars_idiv_same {x y : Int} (h1 : ¬(x < 0 ∧ 0 < y)) (h2 : ¬(y < 0 ∧ 0 < x)) :
    Profile.polars.bin .idiv (.int x) (.int y) = Profile.reference.bin .idiv (.int x) (.int y) := by
  simp only [Profile.polars, BinFn.polarsTmpl, floorDivT, Expr.floorDivOf, Expr.evalP, List.getD,
    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, ref_lt_int, bind,
    Except.bind, isTrue_bool, decide_eq_true_eq]
  by_cases hx : x < 0
  · simp only [hx, ↓reduceIte, show ¬(0 < y) by omega]
  · by_cases hy : y < 0
    · simp only [hx, hy, ↓reduceIte, show ¬(0 < x) by omega]
    · simp only [hx, hy, ↓reduceIte]

/-- Polars's `%` of two integers of one sign (or a zero) is the reference's. -/
theorem polars_imod_same {x y : Int} (h1 : ¬(x < 0 ∧ 0 < y)) (h2 : ¬(y < 0 ∧ 0 < x)) :
    Profile.polars.bin .imod (.int x) (.int y) = Profile.reference.bin .imod (.int x) (.int y) := by
  simp only [Profile.polars, BinFn.polarsTmpl, floorModT, Expr.floorModOf, Expr.evalP, List.getD,
    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, ref_lt_int, bind,
    Except.bind, isTrue_bool, decide_eq_true_eq]
  by_cases hx : x < 0
  · simp only [hx, ↓reduceIte, show ¬(0 < y) by omega]
  · by_cases hy : y < 0
    · simp only [hx, hy, ↓reduceIte, show ¬(0 < x) by omega]
    · simp only [hx, hy, ↓reduceIte]

/-! ## The truncated quotient from a quotient of one sign -/

omit [Boxes.Ambient] in
/-- `a // b` for `a < 0 < b` and `|a| ≥ b`, from `(-a - b) // b`, both
operands not negative. -/
theorem tdiv_apart_neg {a b : Int} (ha : a < 0) (hb : 0 < b) (hab : a + b ≤ 0) :
    (-a - b).tdiv b = -(a.tdiv b) - 1 := by
  have h1 : (-a - b).tdiv b = (-a - b) / b := Int.tdiv_eq_ediv_of_nonneg (by omega)
  have h2 : a.tdiv b = -((-a) / b) := by
    rw [← Int.tdiv_eq_ediv_of_nonneg (by omega : 0 ≤ -a), Int.neg_tdiv, Int.neg_neg]
  have h3 : (-a - b) / b = (-a) / b + -1 := by
    rw [show -a - b = -a + -1 * b by omega]
    exact Int.add_mul_ediv_right (-a) (-1) (by omega)
  rw [h1, h2, h3]; omega

omit [Boxes.Ambient] in
/-- `a // b` for `b < 0 < a` and `a ≥ |b|`, from `-(a + b) // b`, both
operands not positive. -/
theorem tdiv_apart_pos {a b : Int} (ha : 0 < a) (hb : b < 0) (hab : 0 ≤ a + b) :
    (-(a + b)).tdiv b = -(a.tdiv b) - 1 := by
  obtain ⟨c, rfl⟩ : ∃ c, b = -c := ⟨-b, by omega⟩
  have e1 : (-(a + -c)).tdiv (-c) = -((a + -c).tdiv (-c)) := Int.neg_tdiv _ _
  have e2 : (a + -c).tdiv (-c) = -((a + -c).tdiv c) := Int.tdiv_neg _ _
  have e3 : a.tdiv (-c) = -(a.tdiv c) := Int.tdiv_neg _ _
  have e4 : (a + -c).tdiv c = (a + -c) / c := Int.tdiv_eq_ediv_of_nonneg hab
  have e5 : a.tdiv c = a / c := Int.tdiv_eq_ediv_of_nonneg (by omega)
  have e6 : (a + -c) / c = a / c + -1 := by
    rw [show a + -c = a + -1 * c by omega]
    exact Int.add_mul_ediv_right a (-1) (by omega)
  omega

omit [Boxes.Ambient] in
theorem tdiv_small_neg {a b : Int} (ha : a < 0) (hab : 0 < a + b) : a.tdiv b = 0 := by
  rw [show a = -(-a) by omega, Int.neg_tdiv, Int.tdiv_eq_ediv_of_nonneg (by omega),
    Int.ediv_eq_zero_of_lt (by omega) (by omega)]; rfl

omit [Boxes.Ambient] in
theorem tdiv_small_pos {a b : Int} (ha : 0 < a) (_hb : b < 0) (hab : a + b < 0) : a.tdiv b = 0 := by
  rw [show b = -(-b) by omega, Int.tdiv_neg, Int.tdiv_eq_ediv_of_nonneg (by omega),
    Int.ediv_eq_zero_of_lt (by omega) (by omega)]; rfl

/-! ## The templates -/

/-- `a // b` truncated, on Polars: for `a < 0 < b`, `0` where `a + b > 0`,
else `-((-a - b) // b) - 1`; for `b < 0 < a`, `0` where `a + b < 0`, else
`-(-(a + b) // b) - 1`; otherwise Polars's `//`, whose operands have one sign.
The quotient of one sign is at most `2⁶³ - 1` exactly where the result is at
least `-2⁶³`, so it raises where the reference does. -/
def idivTemplate : Expr :=
  let a := Expr.field 0
  let b := Expr.field 1
  let z := Expr.lit (.int 0)
  let neg (e : Expr) := Expr.bin .dsub z e
  .ifThen (.bin .and (.bin .lt a z) (.bin .lt z b))
    (.ifThen (.bin .lt z (.bin .dadd a b)) z
      (.bin .dsub (neg (.bin .idiv (.bin .dsub (neg a) b) b)) (.lit (.int 1))))
    (.ifThen (.bin .and (.bin .lt b z) (.bin .lt z a))
      (.ifThen (.bin .lt (.bin .dadd a b) z) z
        (.bin .dsub (neg (.bin .idiv (neg (.bin .dadd a b)) b)) (.lit (.int 1))))
      (.bin .idiv a b))

/-- `a % b` truncated, on Polars: the remainder by `-b` where the signs
differ (`a % -b = a % b` truncated, and the operands then have one sign),
else Polars's `%`. -/
def imodTemplate : Expr :=
  let a := Expr.field 0
  let b := Expr.field 1
  let z := Expr.lit (.int 0)
  .ifThen (.bin .or (.bin .and (.bin .lt a z) (.bin .lt z b)) (.bin .and (.bin .lt b z) (.bin .lt z a)))
    (.bin .imod a (.bin .dsub z b)) (.bin .imod a b)

omit [Boxes.Ambient] in
theorem idivTemplate_must : 0 ∈ idivTemplate.must ∧ 1 ∈ idivTemplate.must := by
  simp [Expr.must, idivTemplate]

omit [Boxes.Ambient] in
theorem imodTemplate_must : 0 ∈ imodTemplate.must ∧ 1 ∈ imodTemplate.must := by
  simp [Expr.must, imodTemplate]

/-! ## They agree with the reference -/

theorem ref_idiv_eq (x y : Int) (h0 : y ≠ 0) :
    Profile.reference.bin .idiv (.int x) (.int y) =
      if inI64 (x.tdiv y) then .ok (.int (x.tdiv y)) else .error .overflow := by
  have ha : BinFn.apply .idiv (.int x) (.int y) = .int (x.tdiv y) := by
    simp only [BinFn.apply.eq_def]; simp [h0]
  show raiseIf (BinFn.issue .idiv (.int x) (.int y)) (BinFn.apply .idiv (.int x) (.int y)) = _
  by_cases h : inI64 (x.tdiv y) <;> simp [raiseIf, BinFn.issue, h0, h, ha, Issue.isError]

omit [Boxes.Ambient] in
/-- `-t - 1` is in 64 bits exactly where `t ≤ -1` is. -/
theorem inI64_neg_sub_one {t : Int} (ht : t ≤ -1) : inI64 (-t - 1) = inI64 t := by
  apply Bool.eq_iff_iff.mpr; rw [inI64_iff, inI64_iff]; omega

/-- On two integers. -/
theorem idivTemplate_int (a b : Int) :
    (idivTemplate.evalP Profile.polars [.int a, .int b]).Agree
      (Profile.reference.bin .idiv (.int a) (.int b)) := by
  simp only [idivTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_lt_int, polars_and_bool, polars_dadd_int, polars_dsub_int, bind,
    Except.bind, isTrue_bool, Bool.and_eq_true, decide_eq_true_eq]
  by_cases c1 : a < 0 ∧ 0 < b
  · have hb0 : b ≠ 0 := by omega
    simp only [eq_true c1, ↓reduceIte]
    by_cases c2 : 0 < a + b
    · simp only [eq_true c2, ↓reduceIte]
      rw [ref_idiv_eq a b hb0, tdiv_small_neg c1.1 c2]
      simp [Outcome.Agree, show inI64 0 = true from rfl]
    · simp only [eq_false c2, ↓reduceIte]
      rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ hb0, ref_idiv_eq _ _ hb0]
      have hq := tdiv_apart_neg c1.1 c1.2 (by omega)
      have : 0 ≤ (-a - b).tdiv b := Int.tdiv_nonneg (by omega) (by omega)
      rw [show (0 : Int) - a - b = -a - b by omega, hq, inI64_neg_sub_one (by omega)]
      by_cases h : inI64 (a.tdiv b) = true
      · simp only [h, ↓reduceIte, polars_dsub_int, Outcome.Agree, Value.int.injEq]; omega
      · simp only [h, Bool.false_eq_true, ↓reduceIte, Outcome.Agree]
  · simp only [eq_false c1, ↓reduceIte]
    by_cases c3 : b < 0 ∧ 0 < a
    · have hb0 : b ≠ 0 := by omega
      simp only [eq_true c3, ↓reduceIte]
      by_cases c4 : a + b < 0
      · simp only [eq_true c4, ↓reduceIte]
        rw [ref_idiv_eq a b hb0, tdiv_small_pos c3.2 c3.1 c4]
        simp [Outcome.Agree, show inI64 0 = true from rfl]
      · simp only [eq_false c4, ↓reduceIte]
        rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ hb0, ref_idiv_eq _ _ hb0]
        have hq := tdiv_apart_pos c3.2 c3.1 (by omega)
        have : 0 ≤ (-(a + b)).tdiv b := by
          have e1 : (-(a + b)).tdiv b = -((-(a + b)).tdiv (-b)) := by
            rw [Int.tdiv_neg, Int.neg_neg]
          have e2 : (-(a + b)).tdiv (-b) = -((a + b).tdiv (-b)) := Int.neg_tdiv _ _
          have e3 : 0 ≤ (a + b).tdiv (-b) := Int.tdiv_nonneg (by omega) (by omega)
          omega
        rw [show (0 : Int) - (a + b) = -(a + b) by omega, hq, inI64_neg_sub_one (by omega)]
        by_cases h : inI64 (a.tdiv b) = true
        · simp only [h, ↓reduceIte, polars_dsub_int, Outcome.Agree, Value.int.injEq]; omega
        · simp only [h, Bool.false_eq_true, ↓reduceIte, Outcome.Agree]
    · simp only [eq_false c3, ↓reduceIte]
      rw [polars_idiv_same c1 c3]
      exact Outcome.agree_refl _

/-- On two integers. -/
theorem imodTemplate_int (a b : Int) :
    (imodTemplate.evalP Profile.polars [.int a, .int b]).Agree
      (Profile.reference.bin .imod (.int a) (.int b)) := by
  simp only [imodTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_lt_int, polars_and_bool, polars_or_bool, polars_dsub_int, bind,
    Except.bind, isTrue_bool, Bool.or_eq_true, Bool.and_eq_true, decide_eq_true_eq]
  by_cases c : (a < 0 ∧ 0 < b) ∨ (b < 0 ∧ 0 < a)
  · have hb0 : b ≠ 0 := by omega
    simp only [eq_true c, ↓reduceIte]
    rw [show (0 : Int) - b = -b by omega, polars_imod_same (by omega) (by omega),
      Lowering.ref_imod_int _ _ (by omega), Lowering.ref_imod_int _ _ hb0, Int.tmod_neg]
    exact Outcome.agree_refl _
  · simp only [eq_false c, ↓reduceIte]
    rw [polars_imod_same (fun h => c (.inl h)) (fun h => c (.inr h))]
    exact Outcome.agree_refl _

/-! ## A value that is not an integer

The comparisons of a template's guards with `0` are `NULL` there, so no guard
holds, and every function of the template gives `NULL`, as the reference's
`//` and `%` do. -/

/-- `v` is not an integer. -/
def NotInt (v : Value) : Prop := ∀ a, v ≠ .int a

theorem apply_lt_notInt_l {x : Value} (hx : NotInt x) (c : Int) : BinFn.apply .lt x (.int c) = .null := by
  cases x <;> first | rfl | exact absurd rfl (hx _)

theorem apply_lt_notInt_r {y : Value} (hy : NotInt y) (c : Int) : BinFn.apply .lt (.int c) y = .null := by
  cases y <;> first | rfl | exact absurd rfl (hy _)

omit [Boxes.Ambient] in
theorem isTrue_and3_null_l (v : Value) : (and3 .null v).isTrue = false := by
  cases v <;> first | rfl | (rename_i b; cases b <;> rfl)

omit [Boxes.Ambient] in
theorem isTrue_and3_null_r (v : Value) : (and3 v .null).isTrue = false := by
  cases v <;> first | rfl | (rename_i b; cases b <;> rfl)

omit [Boxes.Ambient] in
theorem isTrue_null : Value.null.isTrue = false := rfl

theorem ref_idiv_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    Profile.reference.bin .idiv x y = .ok .null := by
  rcases h with h | h <;> cases x <;> cases y <;>
    first | rfl | exact absurd rfl (h _)

/-- Polars's `//` of a value that is not an integer is `NULL`. -/
theorem polars_idiv_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    Profile.polars.bin .idiv x y = .ok .null := by
  simp only [Profile.polars, BinFn.polarsTmpl, floorDivT, Expr.floorDivOf, Expr.evalP, List.getD,
    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, Lowering.ref_lt, bind,
    Except.bind]
  rcases h with h | h
  · simp only [apply_lt_notInt_l h, apply_lt_notInt_r h, isTrue_null, Bool.false_eq_true, ↓reduceIte,
      ref_idiv_notInt (.inl h), ite_self]
  · simp only [apply_lt_notInt_l h, apply_lt_notInt_r h, isTrue_null, Bool.false_eq_true, ↓reduceIte,
      ref_idiv_notInt (.inr h), ite_self]

theorem polars_lt : Profile.polars.bin .lt = Profile.reference.bin .lt := rfl
theorem polars_and : Profile.polars.bin .and = Profile.reference.bin .and := rfl
theorem polars_or : Profile.polars.bin .or = Profile.reference.bin .or := rfl

theorem idivTemplate_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    (idivTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .idiv x y) := by
  simp only [idivTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_lt, polars_and, Lowering.ref_lt, Lowering.ref_and, bind, Except.bind]
  rcases id h with h' | h' <;>
    simp only [apply_lt_notInt_l h', apply_lt_notInt_r h', isTrue_and3_null_l, isTrue_and3_null_r,
      Bool.false_eq_true, ↓reduceIte, polars_idiv_notInt h, ref_idiv_notInt h] <;>
    exact Outcome.agree_refl _

/-- **Polars's lowering of `//`** (`idivTemplate`) agrees with the reference's
on every value. -/
theorem idiv_agree (x y : Value) :
    (idivTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .idiv x y) := by
  cases x
  case int a =>
    cases y
    case int b => exact idivTemplate_int a b
    all_goals exact idivTemplate_notInt (.inr fun _ h => by cases h)
  all_goals exact idivTemplate_notInt (.inl fun _ h => by cases h)


/-- Polars's `%` where an argument is not an integer is the reference's (`%`
of a time of day by an integer included). -/
theorem polars_imod_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    Profile.polars.bin .imod x y = Profile.reference.bin .imod x y := by
  simp only [Profile.polars, BinFn.polarsTmpl, floorModT, Expr.floorModOf, Expr.evalP, List.getD,
    List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, Lowering.ref_lt, bind,
    Except.bind]
  rcases h with h | h <;>
    simp only [apply_lt_notInt_l h, apply_lt_notInt_r h, isTrue_null, Bool.false_eq_true, ↓reduceIte,
      ite_self]

omit [Boxes.Ambient] in
theorem and3_null_l (v : Value) : and3 .null v = .null ∨ and3 .null v = .bool false := by
  cases v <;> first | exact .inl rfl | (rename_i b; cases b <;> first | exact .inl rfl | exact .inr rfl)

omit [Boxes.Ambient] in
theorem and3_null_r (v : Value) : and3 v .null = .null ∨ and3 v .null = .bool false := by
  cases v <;> first | exact .inl rfl | (rename_i b; cases b <;> first | exact .inl rfl | exact .inr rfl)

omit [Boxes.Ambient] in
theorem isTrue_or3_not {v w : Value} (hv : v = .null ∨ v = .bool false)
    (hw : w = .null ∨ w = .bool false) : (or3 v w).isTrue = false := by
  rcases hv with rfl | rfl <;> rcases hw with rfl | rfl <;> rfl

theorem imodTemplate_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    (imodTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .imod x y) := by
  simp only [imodTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_lt, polars_and, polars_or, Lowering.ref_lt, Lowering.ref_and,
    Lowering.ref_or, bind, Except.bind]
  rcases id h with h' | h'
  · simp only [apply_lt_notInt_l h', apply_lt_notInt_r h',
      isTrue_or3_not (and3_null_l _) (and3_null_r _), Bool.false_eq_true, ↓reduceIte,
      polars_imod_notInt h]
    exact Outcome.agree_refl _
  · simp only [apply_lt_notInt_l h', apply_lt_notInt_r h',
      isTrue_or3_not (and3_null_r _) (and3_null_l _), Bool.false_eq_true, ↓reduceIte,
      polars_imod_notInt h]
    exact Outcome.agree_refl _

/-- **Polars's lowering of `%`** (`imodTemplate`) agrees with the reference's
on every value. -/
theorem imod_agree (x y : Value) :
    (imodTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .imod x y) := by
  cases x
  case int a =>
    cases y
    case int b => exact imodTemplate_int a b
    all_goals exact imodTemplate_notInt (.inr fun _ h => by cases h)
  all_goals exact imodTemplate_notInt (.inl fun _ h => by cases h)

/-! ## Decimal `%` (D62)

Polars's decimal `%` floors (`Profile.polars_dmod`). The template takes the
remainder by the negated divisor where the operands' signs differ, so that
Polars's `%` sees operands of one sign, where floored and truncated agree: the
`int_mod_trunc` shim on the unscaled integers. The signs are read on the
unscaled integers (`a + 0`), since a decimal and the integer `0` do not
compare. -/

/-- `a % b` of decimals truncated, on Polars: Polars's `%` by `-b` where the
signs differ, else Polars's `%`. -/
def dmodTemplate : Expr :=
  let a := Expr.field 0
  let b := Expr.field 1
  let z := Expr.lit (.int 0)
  let x := Expr.bin .dadd a z
  let y := Expr.bin .dadd b z
  .ifThen (.bin .or (.bin .and (.bin .lt x z) (.bin .lt z y)) (.bin .and (.bin .lt y z) (.bin .lt z x)))
    (.bin .dmod a (.bin .dsub z y)) (.bin .dmod a b)

omit [Boxes.Ambient] in
theorem dmodTemplate_must : 0 ∈ dmodTemplate.must ∧ 1 ∈ dmodTemplate.must := by
  simp [Expr.must, dmodTemplate]

theorem polars_dadd_zero_some {x : Value} {a : Int} (hx : x.unscaled? = some a) :
    Profile.polars.bin .dadd x (.int 0) = .ok (.int a) := by
  show Profile.reference.bin .dadd _ _ = _
  rw [Lowering.ref_dadd]; simp only [BinFn.apply, hx]; simp

/-- On two numbers. -/
theorem dmodTemplate_num {x y : Value} {a b : Int} (hx : x.unscaled? = some a)
    (hy : y.unscaled? = some b) :
    (dmodTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .dmod x y) := by
  simp only [dmodTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_dadd_zero_some hx, polars_dadd_zero_some hy, polars_lt_int,
    polars_and_bool, polars_or_bool, polars_dsub_int, bind, Except.bind, isTrue_bool,
    Bool.or_eq_true, Bool.and_eq_true, decide_eq_true_eq]
  by_cases c : (a < 0 ∧ 0 < b) ∨ (b < 0 ∧ 0 < a)
  · have hb0 : b ≠ 0 := by omega
    simp only [eq_true c, ↓reduceIte]
    rw [Profile.polars_dmod hx (show (Value.int (0 - b)).unscaled? = some (0 - b) from rfl) (by omega),
      Lowering.ref_dmod hx hy hb0, Polars.floorMod,
      (Polars.fdiv_fmod_same (a := a) (b := 0 - b) (by omega) (by omega)).2,
      show (0 : Int) - b = -b by omega, Int.tmod_neg]
    exact Outcome.agree_refl _
  · simp only [eq_false c, ↓reduceIte]
    by_cases hb0 : b = 0
    · subst hb0
      rw [Profile.polars_dmod_zero hx hy, Lowering.ref_dmod_zero hx hy]
      exact Outcome.agree_refl _
    · rw [Profile.polars_dmod hx hy hb0, Lowering.ref_dmod hx hy hb0, Polars.floorMod,
        (Polars.fdiv_fmod_same (a := a) (b := b) (by omega) (by omega)).2]
      exact Outcome.agree_refl _

/-- A guard of `dmodTemplate` with a `NULL` operand never holds. -/
theorem isTrue_signs_null {u v : Value} (h : u = .null ∨ v = .null) :
    (or3 (and3 (BinFn.apply .lt u (.int 0)) (BinFn.apply .lt (.int 0) v))
      (and3 (BinFn.apply .lt v (.int 0)) (BinFn.apply .lt (.int 0) u))).isTrue = false := by
  rcases h with rfl | rfl
  · exact isTrue_or3_not (and3_null_l _) (and3_null_r _)
  · exact isTrue_or3_not (and3_null_r _) (and3_null_l _)

theorem polars_dadd : Profile.polars.bin .dadd = Profile.reference.bin .dadd := rfl

/-- With an operand that is not a number (`NULL`). -/
theorem dmodTemplate_null {x y : Value} (h : x.unscaled? = none ∨ y.unscaled? = none) :
    (dmodTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .dmod x y) := by
  rw [Lowering.ref_dmod_null h]
  have hn : BinFn.apply .dadd x (.int 0) = .null ∨ BinFn.apply .dadd y (.int 0) = .null := by
    rcases h with h | h
    · left; simp only [BinFn.apply, h]
    · right; simp only [BinFn.apply, h]
  simp only [dmodTemplate, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, polars_dadd, Lowering.ref_dadd, polars_lt, polars_and, polars_or,
    Lowering.ref_lt, Lowering.ref_and, Lowering.ref_or, bind, Except.bind, isTrue_signs_null hn,
    Bool.false_eq_true, ↓reduceIte, Profile.polars_dmod_null h]
  exact Outcome.agree_refl _

/-- **Polars's lowering of decimal `%`** (`dmodTemplate`) agrees with the
reference's on every value. -/
theorem dmod_agree (x y : Value) :
    (dmodTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .dmod x y) := by
  cases hx : x.unscaled? with
  | none => exact dmodTemplate_null (.inl hx)
  | some a =>
    cases hy : y.unscaled? with
    | none => exact dmodTemplate_null (.inr hy)
    | some b => exact dmodTemplate_num hx hy

/-! ## A decimal cast to a smaller scale: half away from zero (ruling 278's addendum) -/

/-- The reference's decimal cast to a scale `k` digits smaller, from Polars's
functions, as `shims.decimal_round_half_away` writes it: `x ± 10ᵏ/2` in 128-bit
integers (`dadd`, `dsub`), by `x`'s sign, truncated toward zero (`dtrunc`).
Polars's own cast rounds half to even (`Profile.polars`, polars-decimal-casts).
The sign is that of `x + 0`, `x`'s unscaled value as an integer. -/
def droundAwayT (k : Nat) : Expr :=
  let h : Expr := .lit (.int ((10 ^ k / 2 : Nat) : Int))
  .ifThen (.bin .lt (.bin .dadd (.field 0) (.lit (.int 0))) (.lit (.int 0)))
    (.un (.dtrunc k) (.bin .dsub (.field 0) h)) (.un (.dtrunc k) (.bin .dadd (.field 0) h))

omit [Boxes.Ambient] in
/-- `roundDiv10` through truncation: `i ± 10ᵏ/2`, by `i`'s sign, truncated
toward zero. -/
theorem roundDiv10_tdiv (k : Nat) (i : Int) :
    roundDiv10 k i = if i < 0 then (i - ((10 ^ k / 2 : Nat) : Int)).tdiv (10 ^ k)
      else (i + ((10 ^ k / 2 : Nat) : Int)).tdiv (10 ^ k) := by
  have hp : ((10 ^ k : Nat) : Int) = 10 ^ k := by norm_cast
  unfold roundDiv10
  generalize 10 ^ k / 2 = H
  by_cases hi : i < 0
  · have hn : (i.natAbs : Int) = -i := Int.ofNat_natAbs_of_nonpos (by omega)
    have e : i - (H : Int) = -((i.natAbs + H : Nat) : Int) := by push_cast; omega
    simp only [hi, ↓reduceIte, e, Int.neg_tdiv, ← hp, Int.neg_inj]
    exact Int.ofNat_tdiv _ _
  · have hn : (i.natAbs : Int) = i := Int.natAbs_of_nonneg (by omega)
    have e : i + (H : Int) = ((i.natAbs + H : Nat) : Int) := by push_cast; omega
    simp only [hi, ↓reduceIte, e, ← hp]
    exact Int.ofNat_tdiv _ _

theorem apply_dadd_of {x : Value} {i : Int} (hx : x.unscaled? = some i) (j : Int) :
    BinFn.apply .dadd x (.int j) = .int (i + j) := by
  cases x <;> simp only [Value.unscaled?, Option.some.injEq, reduceCtorEq] at hx <;> subst hx <;> rfl

theorem apply_dsub_of {x : Value} {i : Int} (hx : x.unscaled? = some i) (j : Int) :
    BinFn.apply .dsub x (.int j) = .int (i - j) := by
  cases x <;> simp only [Value.unscaled?, Option.some.injEq, reduceCtorEq] at hx <;> subst hx <;> rfl

/-- `droundAwayT` of a decimal or an integer is the reference's rescale of its
unscaled value. -/
theorem droundAwayT_eval (k : Nat) {x : Value} {i : Int} (hx : x.unscaled? = some i) :
    (droundAwayT k).evalP Profile.polars [x] = .ok (.int (roundDiv10 k i)) := by
  have hdt : ∀ j : Int, Profile.polars.un (.dtrunc k) (.int j) = .ok (.int (j.tdiv (10 ^ k))) :=
    fun _ => rfl
  have hadd : ∀ j : Int, Profile.polars.bin .dadd x (.int j) = .ok (.int (i + j)) := fun j => by
    show Profile.reference.bin .dadd x (.int j) = _
    rw [Lowering.ref_dadd, apply_dadd_of hx]
  have hsub : ∀ j : Int, Profile.polars.bin .dsub x (.int j) = .ok (.int (i - j)) := fun j => by
    show Profile.reference.bin .dsub x (.int j) = _
    rw [Lowering.ref_dsub, apply_dsub_of hx]
  simp only [droundAwayT, Expr.evalP, List.getD_cons_zero, Outcome.ok_bind, hadd, hsub,
    polars_lt_int, hdt, isTrue_bool, Int.add_zero, roundDiv10_tdiv]
  by_cases hi : i < 0 <;> simp [hi]

/-- **Polars's lowering of a decimal cast to a smaller scale** (`droundAwayT`)
agrees with the reference's on every value: the shim
`decimal_round_half_away`, which `Polars.decimal_round_half_away` proves of the
written expression. -/
theorem dround_agree (k : Nat) (x : Value) :
    ((droundAwayT k).evalP Profile.polars [x]).Agree (Profile.reference.un (.dround k) x) := by
  cases x
  case int i => rw [droundAwayT_eval k (i := i) rfl]; rfl
  case dec s i => rw [droundAwayT_eval k (i := i) rfl]; rfl
  all_goals rfl

/-- **Polars's entry for a decimal cast to a smaller scale**, hand-built: the
generator's search does not reach `droundAwayT`, whose literals depend on the
scale (`LoweringSearch.polarsSchemas`). Exact on every value. -/
def droundEntry (k : Nat) : UnEntry Profile.polars (.dround k) :=
  .ofAgree (droundAwayT k) (by simp [droundAwayT, Expr.must]) (dround_agree k)

/-- The digits `round(x, d)` is generated for on Polars: from 0 to 22
(polars-round, polars-round-digits). Polars rounds to no negative digits. Up to 22,
`10^d` is an exact double, so Polars's `powi` and the reference's `pow` agree; from
`d = 23` they can differ, depending on the platform, which moves the rounding. -/
def roundDigitsMax : Int := 22

/-- Polars's own `round(x, d)` is the reference's, IEEE's zero included (polars-round's
probes, M1, D75). -/
theorem froundTo_native (d : Int) (x : Value) :
    (Profile.polars.un (.froundTo d) x).Agree (Profile.reference.un (.froundTo d) x) := by
  simp only [Profile.polars, UnFn.polarsTmpl]; exact Outcome.agree_refl _

/-- **Polars's entry for `round(x, d)`**, hand-built and partial (ruling 282,
#2586): for `0 ≤ d ≤ 22`, Polars's own `round(d, mode=…)`, rendered with the
mode `Polars.asks` states (`Polars.froundTo_native`); for any other `d`, none, so the
lowering refuses the plan before it runs. -/
def froundToEntry (d : Int) : Option (UnEntry Profile.polars (.froundTo d)) :=
  if 0 ≤ d ∧ d ≤ roundDigitsMax then some (.native (.froundTo d) (froundTo_native d)) else none

-- The range, at its ends and just past them.
#guard letI := Boxes.Ambient.none; (froundToEntry 0).isSome && (froundToEntry 22).isSome
#guard letI := Boxes.Ambient.none; (froundToEntry 23).isNone && (froundToEntry (-1)).isNone

/-! ## `&`, `|` and `^`

Polars has them (`&`, `|`, `^` of Int64), but not `<<` and `>>`, so the
regeneration names `BinFn.bit` among the functions Polars lacks
(`python/scripts/lean/RegenLoweringPolars.lean`) and these three take the native call as
a hand-written schema. -/

/-- `#0 & #1`. -/
def bitAndT : Expr := .bin (.bit .and) (.field 0) (.field 1)
/-- `#0 | #1`. -/
def bitOrT : Expr := .bin (.bit .or) (.field 0) (.field 1)
/-- `#0 ^ #1`. -/
def bitXorT : Expr := .bin (.bit .xor) (.field 0) (.field 1)

omit [Boxes.Ambient] in
theorem bitAndT_must : 0 ∈ bitAndT.must ∧ 1 ∈ bitAndT.must := by simp [bitAndT, Expr.must]
omit [Boxes.Ambient] in
theorem bitOrT_must : 0 ∈ bitOrT.must ∧ 1 ∈ bitOrT.must := by simp [bitOrT, Expr.must]
omit [Boxes.Ambient] in
theorem bitXorT_must : 0 ∈ bitXorT.must ∧ 1 ∈ bitXorT.must := by simp [bitXorT, Expr.must]

/-- Polars's bitwise functions are the reference's. -/
theorem bit_native_agree (op : BitOp) (x y : Value) :
    ((Expr.bin (.bit op) (.field 0) (.field 1)).evalP Profile.polars [x, y]).Agree
      (Profile.reference.bin (.bit op) x y) := by
  simp only [Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind]
  exact Outcome.agree_refl _

theorem bit_and_agree (x y : Value) : (bitAndT.evalP Profile.polars [x, y]).Agree
    (Profile.reference.bin (.bit .and) x y) := bit_native_agree .and x y
theorem bit_or_agree (x y : Value) : (bitOrT.evalP Profile.polars [x, y]).Agree
    (Profile.reference.bin (.bit .or) x y) := bit_native_agree .or x y
theorem bit_xor_agree (x y : Value) : (bitXorT.evalP Profile.polars [x, y]).Agree
    (Profile.reference.bin (.bit .xor) x y) := bit_native_agree .xor x y

/-! ## `>>` -/

/-- `#1 < 0 OR NOT #1 < n`. -/
def shrOutside (n : Int) : Expr :=
  .bin .or (.bin .lt (.field 1) (.lit (.int 0))) (.un .not (.bin .lt (.field 1) (.lit (.int n))))

/-- `2 ^ #1` for `#1` in `0`–`62`, else `2 ^ 0`. -/
def shrPow : Expr := .bin .ipow (.lit (.int 2)) (.ifThen (shrOutside 63) (.lit (.int 0)) (.field 1))

/-- `CASE WHEN #0 IS INT AND (#1 < 0 OR NOT #1 < 64) THEN error ELSE (CASE WHEN
#1 = 63 THEN (w // 2⁶²) // 2 ELSE w // 2 ^ #1 END) END` with `w = #0 & -1`:
the reference's `>>`, which raises outside `0`–`63`, from Polars's floored `//`,
since Polars has no shift (polars-int-shift). `w` is `#0` read at 64 bits, as
`BitOp.apply` reads it, and `2⁶³` does not fit, so a shift by 63 divides
twice. Polars computes every branch on every row, so the exponent is `0`
outside `0`–`62` (`shrPow`): `**` fails the whole query on a negative one
(polars-int-pow-exponent). -/
def shrTemplate : Expr :=
  let w := Expr.bin (.bit .and) (.field 0) (.lit (.int (-1)))
  .ifThen (.bin .and (.un (.isNum .int) (.field 0)) (shrOutside 64))
    (.un (.raise "domain error") (.field 1))
    (.ifThen (.bin .eq (.field 1) (.lit (.int 63)))
      (.bin .idiv (.bin .idiv w (.lit (.int (2 ^ 62)))) (.lit (.int 2)))
      (.bin .idiv w shrPow))

omit [Boxes.Ambient] in
theorem shrTemplate_must : 0 ∈ shrTemplate.must ∧ 1 ∈ shrTemplate.must := by
  simp [Expr.must, shrTemplate, shrOutside, shrPow]

/-! ### Its steps -/

omit [Boxes.Ambient] in
theorem ofInt_neg_one : BitVec.ofInt 64 (-1) = BitVec.allOnes 64 := by decide

/-- `x & -1` is `x` read at 64 bits. -/
theorem polars_bitAnd_neg_one (a : Int) :
    Profile.polars.bin (.bit .and) (.int a) (.int (-1)) = .ok (.int (BitVec.ofInt 64 a).toInt) := by
  have h : BitOp.apply .and a (-1) = some (BitVec.ofInt 64 a).toInt := by
    simp only [BitOp.apply, ofInt_neg_one, BitVec.and_allOnes]
  show Profile.reference.bin (.bit .and) (.int a) (.int (-1)) = _
  simp [Profile.reference, raiseIf, BinFn.issue, domainIssue, BinFn.apply, h]

omit [Boxes.Ambient] in
theorem inI64_toInt (a : Int) : inI64 (BitVec.ofInt 64 a).toInt = true := by
  have h1 := BitVec.toInt_lt (x := BitVec.ofInt 64 a)
  have h2 := BitVec.le_toInt (x := BitVec.ofInt 64 a)
  rw [inI64_iff]; simp at h1 h2 ⊢; omega

theorem polars_ipow_two {b : Int} (h0 : 0 ≤ b) (h : b < 63) :
    Profile.polars.bin .ipow (.int 2) (.int b) = .ok (.int (2 ^ b.toNat)) := by
  show Profile.reference.bin .ipow (.int 2) (.int b) = _
  have hn : 2 ^ b.toNat ≤ 2 ^ 62 := Nat.pow_le_pow_right (by decide) (by omega)
  have hp : (2 : Int) ^ b.toNat ≤ 2 ^ 62 := by exact_mod_cast hn
  have hp0 : 0 < (2 : Int) ^ b.toNat := by exact_mod_cast Nat.two_pow_pos b.toNat
  have hi : inI64 ((2 : Int) ^ b.toNat) = true := by rw [inI64_iff]; omega
  simp only [Profile.reference]
  simp [raiseIf, BinFn.issue, BinFn.apply, hi, show ¬ b < 0 by omega, show ¬ 64 < b by omega]

/-- Polars's `//` by a positive 64-bit divisor is the floor, `Int`'s `/`. -/
theorem polars_idiv_pos {w p : Int} (hw : inI64 w = true) (hp : inI64 p = true) (h0 : 0 < p) :
    Profile.polars.bin .idiv (.int w) (.int p) = .ok (.int (w / p)) := by
  rw [Profile.polars_idiv hw hp (by omega) (by omega), floorDiv, Int.fdiv_eq_ediv_of_nonneg _ (by omega)]

/-- The reference's `>>` inside `0`–`63`: the floor of `x` at 64 bits by `2ᵇ`. -/
theorem ref_shr_int (a b : Int) (h0 : 0 ≤ b) (h : b < 64) :
    Profile.reference.bin (.bit .shr) (.int a) (.int b) =
      .ok (.int ((BitVec.ofInt 64 a).toInt / 2 ^ b.toNat)) := by
  simp only [Profile.reference]
  simp [raiseIf, BinFn.issue, domainIssue, BitOp.apply, BinFn.apply, h0, h,
    BitVec.toInt_sshiftRight, Int.shiftRight_eq_div_pow]

omit [Boxes.Ambient] in
theorem inI64_two_pow {n : Nat} (h : n ≤ 62) : inI64 ((2 : Int) ^ n) = true := by
  have hn : 2 ^ n ≤ 2 ^ 62 := Nat.pow_le_pow_right (by decide) h
  have hp : (2 : Int) ^ n ≤ 2 ^ 62 := by exact_mod_cast hn
  have hp0 : 0 < (2 : Int) ^ n := by exact_mod_cast Nat.two_pow_pos n
  rw [inI64_iff]; omega

theorem polars_isNum_ok (k : NumKind) (x : Value) :
    Profile.polars.un (.isNum k) x = .ok (.bool (x.isNum k)) := Lowering.ref_isNum k x
theorem polars_not_ok (x : Value) :
    Profile.polars.un .not x = .ok (match x with | .bool b => .bool !b | _ => .null) :=
  Lowering.ref_not x
theorem polars_raise_ok (m : String) (x : Value) : Profile.polars.un (.raise m) x = .error .raised :=
  Lowering.ref_raise m x
theorem polars_lt_ok (x y : Value) : Profile.polars.bin .lt x y = .ok (BinFn.apply .lt x y) :=
  Lowering.ref_lt x y
theorem polars_eq_ok (x y : Value) : Profile.polars.bin .eq x y = .ok (BinFn.apply .eq x y) :=
  Lowering.ref_eq x y
theorem polars_and_ok (x y : Value) : Profile.polars.bin .and x y = .ok (and3 x y) := Lowering.ref_and x y
theorem polars_or_ok (x y : Value) : Profile.polars.bin .or x y = .ok (or3 x y) := Lowering.ref_or x y

theorem apply_lt_int (a b : Int) : BinFn.apply .lt (.int a) (.int b) = .bool (decide (a < b)) := rfl
theorem apply_eq_int (a b : Int) : BinFn.apply .eq (.int a) (.int b) = .bool (a == b) := by
  simp [BinFn.apply]

omit [Boxes.Ambient] in
theorem and3_bool (p q : Bool) : and3 (.bool p) (.bool q) = .bool (p && q) := by
  cases p <;> cases q <;> rfl
omit [Boxes.Ambient] in
theorem or3_bool (p q : Bool) : or3 (.bool p) (.bool q) = .bool (p || q) := by
  cases p <;> cases q <;> rfl

omit [Boxes.Ambient] in
theorem inI64_ediv_two_pow_62 {w : Int} (hw : inI64 w = true) : inI64 (w / 2 ^ 62) = true := by
  rw [inI64_iff] at hw ⊢
  rw [show (2 : Int) ^ 62 = 4611686018427387904 from rfl]; omega

/-- On two integers. -/
theorem shr_int (a b : Int) :
    (shrTemplate.evalP Profile.polars [.int a, .int b]).Agree
      (Profile.reference.bin (.bit .shr) (.int a) (.int b)) := by
  simp only [shrTemplate, shrOutside, shrPow, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
    polars_isNum_ok, polars_lt_ok, polars_or_ok, polars_not_ok, polars_and_ok, polars_raise_ok, polars_eq_ok,
    apply_lt_int, apply_eq_int, Value.isNum, polars_bitAnd_neg_one, and3_bool, or3_bool, isTrue_bool,
    Bool.true_and]
  have hw := inI64_toInt a
  by_cases hr : 0 ≤ b ∧ b < 64
  · rw [ref_shr_int a b hr.1 hr.2]
    have h1 : ¬ b < 0 := by omega
    by_cases h63 : b = 63
    · have e63 : (b == 63) = true := by simp [h63]
      simp only [h1, hr.2, e63, decide_false, decide_true, Bool.not_true, Bool.or_false,
        Bool.false_eq_true, ↓reduceIte]
      rw [polars_idiv_pos (p := 2 ^ 62) hw rfl (by decide), Outcome.ok_bind,
        polars_idiv_pos (p := 2) (inI64_ediv_two_pow_62 hw) rfl (by decide),
        Int.ediv_ediv_of_nonneg (by decide), h63]
      rfl
    · have h2 : b < 63 := by omega
      have e63 : (b == 63) = false := by simp [h63]
      simp only [h1, h2, e63, hr.2, decide_false, decide_true, Bool.not_true, Bool.or_false,
        Bool.false_eq_true, ↓reduceIte, Outcome.ok_bind]
      rw [polars_ipow_two hr.1 h2, Outcome.ok_bind, polars_idiv_pos hw (inI64_two_pow (by omega))
        (by exact_mod_cast Nat.two_pow_pos _)]
      exact Outcome.agree_refl _
  · have hc : (decide (b < 0) || !decide (b < 64)) = true := by
      simp only [Bool.or_eq_true, decide_eq_true_eq, Bool.not_eq_true', decide_eq_false_iff_not]
      omega
    have hr' : Profile.reference.bin (.bit .shr) (.int a) (.int b) = .error .domain := by
      simp [Profile.reference, raiseIf, BinFn.issue, domainIssue, BitOp.apply, hr, Issue.isError]
    simp [hc, hr', Outcome.Agree]

theorem polars_bitAnd_notInt {x : Value} (h : NotInt x) :
    Profile.polars.bin (.bit .and) x (.int (-1)) = .ok .null := by
  cases x <;> first | rfl | exact absurd rfl (h _)

/-- `shrPow` never raises. -/
theorem shrPow_ok (x y : Value) : ∃ v, shrPow.evalP Profile.polars [x, y] = .ok v := by
  simp only [shrPow, shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
    Outcome.ok_bind, polars_lt_ok, polars_or_ok, polars_not_ok]
  cases y
  case int b =>
    simp only [apply_lt_int, or3_bool, isTrue_bool]
    by_cases h : b < 0 ∨ ¬ b < 63
    · have hc : (decide (b < 0) || !decide (b < 63)) = true := by
        simp only [Bool.or_eq_true, decide_eq_true_eq, Bool.not_eq_true', decide_eq_false_iff_not]
        exact h
      simp only [hc, ↓reduceIte, Outcome.ok_bind]
      exact ⟨_, polars_ipow_two (b := 0) (by decide) (by decide)⟩
    · have hc : (decide (b < 0) || !decide (b < 63)) = false := by
        simp only [Bool.or_eq_false_iff, decide_eq_false_iff_not, Bool.not_eq_false',
          decide_eq_true_eq]
        omega
      simp only [hc, Bool.false_eq_true, ↓reduceIte, Outcome.ok_bind]
      exact ⟨_, polars_ipow_two (by omega) (by omega)⟩
  all_goals exact ⟨_, rfl⟩

theorem shrOutside_ok (n : Int) (x y : Value) : ∃ g, (shrOutside n).evalP Profile.polars [x, y] = .ok g := by
  simp only [shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
    polars_lt_ok, polars_or_ok, polars_not_ok]
  exact ⟨_, rfl⟩

theorem shrOutside_notInt (n : Int) (x : Value) {y : Value} (hy : NotInt y) :
    (shrOutside n).evalP Profile.polars [x, y] = .ok .null := by
  simp only [shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
    polars_lt_ok, polars_or_ok, polars_not_ok, apply_lt_notInt_l hy]
  rfl

omit [Boxes.Ambient] in
theorem isTrue_and3_false (v : Value) : (and3 (.bool false) v).isTrue = false := by
  cases v <;> first | rfl | (rename_i b; cases b <;> rfl)

omit [Boxes.Ambient] in
theorem isNum_notInt {x : Value} (h : NotInt x) : x.isNum .int = false := by
  cases x <;> first | rfl | exact absurd rfl (h _)

theorem apply_eq_notInt {y : Value} (hy : NotInt y) (c : Int) : BinFn.apply .eq y (.int c) = .null := by
  cases y <;> first | rfl | exact absurd rfl (hy _)

/-- Where an argument is not an integer, every step gives `NULL`, as the
reference's `>>` does. -/
theorem shr_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    (shrTemplate.evalP Profile.polars [x, y]).Agree
      (Profile.reference.bin (.bit .shr) x y) := by
  have hr : Profile.reference.bin (.bit .shr) x y = .ok .null := by
    rcases h with h | h <;> cases x <;> cases y <;> first | rfl | exact absurd rfl (h _)
  rw [hr]
  have hnull : NotInt Value.null := fun _ h => by cases h
  simp only [shrTemplate, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
    polars_isNum_ok, polars_and_ok, polars_eq_ok, polars_raise_ok]
  rcases h with hx | hy
  · obtain ⟨g, hg⟩ := shrOutside_ok 64 x y
    obtain ⟨v, hv⟩ := shrPow_ok x y
    simp only [hg, Outcome.ok_bind, isNum_notInt hx, isTrue_and3_false, Bool.false_eq_true,
      ↓reduceIte, polars_bitAnd_notInt hx, polars_idiv_notInt (.inl hnull), hv]
    split <;> exact Outcome.agree_refl _
  · have hv : shrPow.evalP Profile.polars [x, y] = .ok .null := by
      simp only [shrPow, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
        shrOutside_notInt 63 x hy, isTrue_null, Bool.false_eq_true, ↓reduceIte]
      cases y <;> first | rfl | exact absurd rfl (hy _)
    obtain ⟨w, hw⟩ : ∃ w, Profile.polars.bin (.bit .and) x (.int (-1)) = .ok w := by
      cases x <;> first | exact ⟨_, rfl⟩ | exact ⟨_, polars_bitAnd_neg_one _⟩
    simp only [shrOutside_notInt 64 x hy, Outcome.ok_bind, isTrue_and3_null_r, Bool.false_eq_true,
      ↓reduceIte, apply_eq_notInt hy, isTrue_null, hw, hv, polars_idiv_notInt (.inr hnull)]
    exact Outcome.agree_refl _

/-- **Polars's lowering of `>>`** (`shrTemplate`) agrees with the reference on
every value. -/
theorem bit_shr_agree (x y : Value) :
    (shrTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin (.bit .shr) x y) := by
  cases x
  case int a =>
    cases y
    case int b => exact shr_int a b
    all_goals exact shr_notInt (.inr fun _ h => by cases h)
  all_goals exact shr_notInt (.inl fun _ h => by cases h)

/-! ## `<<` -/

/-- `#1` where it is in `0`–`63`, else `0`. -/
def shlK : Expr := .ifThen (shrOutside 64) (.lit (.int 0)) (.field 1)

/-- `2 ^ (63 - k)` for `k = shlK` in `1`–`63`, else `2 ^ 0`. -/
def shlLow : Expr :=
  let j := Expr.bin .sub (.lit (.int 63)) shlK
  .bin .ipow (.lit (.int 2)) (.ifThen (.un .not (.bin .lt j (.lit (.int 63)))) (.lit (.int 0)) j)

/-- `CASE WHEN #0 IS INT AND (#1 < 0 OR NOT #1 < 64) THEN error WHEN #1 = 0 THEN w
WHEN (w // 2ʲ) % 2 = 1 THEN (w % 2ʲ) · 2ᵏ + MIN ELSE (w % 2ʲ) · 2ᵏ END`, with
`k = #1`, `j = 63 - k` and `w = #0 & -1`: the reference's `<<`, which drops
the bits shifted out and raises outside `0`–`63`, in Polars's 64-bit
functions, since Polars has no shift (polars-int-shift). The low `j` bits of
`w`, shifted, fit in 63 bits, and bit `j` becomes the sign (`shl_pieces`), so
no step wraps (Polars's `*` would, polars-int-arith, where the profile
raises). As in `shrTemplate`, every exponent is in `0`–`62`. -/
def shlTemplate : Expr :=
  let w := Expr.bin (.bit .and) (.field 0) (.lit (.int (-1)))
  let t := Expr.bin .imod w shlLow
  let c := Expr.bin .imod (.bin .idiv w shlLow) (.lit (.int 2))
  let lo := Expr.bin .mul t shrPow
  .ifThen (.bin .and (.un (.isNum .int) (.field 0)) (shrOutside 64))
    (.un (.raise "domain error") (.field 1))
    (.ifThen (.bin .eq (.field 1) (.lit (.int 0))) w
      (.ifThen (.bin .eq c (.lit (.int 1))) (.bin .add lo (.lit (.int (-2 ^ 63)))) lo))

omit [Boxes.Ambient] in
theorem shlTemplate_must : 0 ∈ shlTemplate.must ∧ 1 ∈ shlTemplate.must := by
  simp [Expr.must, shlTemplate, shrOutside, shrPow, shlLow, shlK]

omit [Boxes.Ambient] in
/-- `x` at 64 bits differs from `x` by a multiple of `2⁶⁴`. -/
theorem toInt_ofInt_eq (a : Int) : ∃ z, (BitVec.ofInt 64 a).toInt = a + 2 ^ 64 * z := by
  rw [BitVec.toInt_ofInt, Int.bmod_def, Int.emod_def]
  simp only [Int.natCast_pow, Int.cast_ofNat_Int]
  split
  · exact ⟨-(a / 2 ^ 64), by grind⟩
  · exact ⟨-(a / 2 ^ 64) - 1, by grind⟩

omit [Boxes.Ambient] in
/-- **The left shift in 64-bit pieces**: `a · 2ᵏ` wrapped at 64 bits, for
`k` in `1`–`63` and `j = 63 - k`, is `(w mod 2ʲ) · 2ᵏ`, less `2⁶³` where bit
`j` of `w` is set, for `w` congruent to `a` modulo `2⁶⁴`. -/
theorem shl_pieces {a w z : Int} (hz : w = a + 2 ^ 64 * z) {k j : Nat} (hk : j + k = 63) :
    (a * 2 ^ k + 2 ^ 63) % 2 ^ 64 - 2 ^ 63 =
      if (w / 2 ^ j) % 2 = 1 then (w % 2 ^ j) * 2 ^ k - 2 ^ 63 else (w % 2 ^ j) * 2 ^ k := by
  have hP : (0 : Int) < 2 ^ j := by exact_mod_cast Nat.two_pow_pos j
  have hPX : (2 : Int) ^ j * 2 ^ k = 2 ^ 63 := by rw [← Int.pow_add, hk]
  have ht0 : 0 ≤ w % 2 ^ j := Int.emod_nonneg _ (by omega)
  have ht1 : w % 2 ^ j < 2 ^ j := Int.emod_lt_of_pos _ hP
  have hX : (0 : Int) < 2 ^ k := by exact_mod_cast Nat.two_pow_pos k
  have hu1 : (w % 2 ^ j) * 2 ^ k < 2 ^ 63 := by
    rw [← hPX]; exact Int.mul_lt_mul_of_pos_right ht1 hX
  have hu0 : 0 ≤ (w % 2 ^ j) * 2 ^ k := Int.mul_nonneg ht0 (by omega)
  have hc0 : 0 ≤ (w / 2 ^ j) % 2 := Int.emod_nonneg _ (by decide)
  have hc1 : (w / 2 ^ j) % 2 < 2 := Int.emod_lt_of_pos _ (by decide)
  have hq := Int.emod_add_mul_ediv (w / 2 ^ j) 2
  have hw := Int.emod_add_mul_ediv w (2 ^ j)
  have e : a * 2 ^ k + 2 ^ 63 =
      ((2 ^ 63 * ((w / 2 ^ j) % 2) + (w % 2 ^ j) * 2 ^ k + 2 ^ 63)
        + 2 ^ 64 * ((w / 2 ^ j) / 2 - z * 2 ^ k)) := by
    generalize w / 2 ^ j = q at hq hw
    generalize w % 2 ^ j = t at hw
    generalize q / 2 = r at hq
    generalize q % 2 = c at hq
    generalize (2 : Int) ^ j = P at hPX hw
    generalize (2 : Int) ^ k = X at hPX
    have ha : a = w - 2 ^ 64 * z := by omega
    subst ha
    subst hw
    subst hq
    grind
  rw [e, Int.add_mul_emod_self_left]
  generalize (w / 2 ^ j) % 2 = c at hc0 hc1 ⊢
  generalize (w % 2 ^ j) * 2 ^ k = u at hu0 hu1 ⊢
  split <;> omega

/-! ### Its steps -/

theorem polars_imod_pos {x m : Int} (hx : inI64 x = true) (hm : inI64 m = true) (h0 : 0 < m) :
    Profile.polars.bin .imod (.int x) (.int m) = .ok (.int (x % m)) := by
  rw [Profile.polars_imod hx hm (by omega), floorMod, Int.fmod_eq_emod_of_nonneg _ (by omega)]

theorem polars_mul_i64 {x y : Int} (h : inI64 (x * y) = true) :
    Profile.polars.bin .mul (.int x) (.int y) = .ok (.int (x * y)) := by
  have ha : BinFn.apply .mul (.int x) (.int y) = .int (x * y) := rfl
  show raiseIf (BinFn.issue .mul (.int x) (.int y)) (BinFn.apply .mul (.int x) (.int y)) = _
  simp [raiseIf, BinFn.issue, wrapNum, Value.numOf?, wrapIf, h, ha]

theorem polars_add_i64 {x y : Int} (h : inI64 (x + y) = true) :
    Profile.polars.bin .add (.int x) (.int y) = .ok (.int (x + y)) := by
  have := (inI64_iff _).mp h; exact ref_add_int x y this.1 this.2

theorem polars_sub_i64 {x y : Int} (h : inI64 (x - y) = true) :
    Profile.polars.bin .sub (.int x) (.int y) = .ok (.int (x - y)) := by
  have := (inI64_iff _).mp h; exact ref_sub_int x y this.1 this.2

theorem ref_shl_int (a b : Int) (h0 : 0 ≤ b) (h : b < 64) :
    Profile.reference.bin (.bit .shl) (.int a) (.int b) =
      .ok (.int ((a * 2 ^ b.toNat + 2 ^ 63) % 2 ^ 64 - 2 ^ 63)) := by
  have hs := Lowering.shl_apply a b
  simp only [show ¬ b < 0 by omega, h, ite_false, ite_true] at hs
  simp [Profile.reference, raiseIf, BinFn.issue, domainIssue, BinFn.apply, hs]

omit [Boxes.Ambient] in
theorem inI64_ediv {w P : Int} (hw : inI64 w = true) (hP : 1 ≤ P) : inI64 (w / P) = true := by
  have hw' := (inI64_iff _).mp hw
  have h1 := Int.mul_ediv_add_emod w P
  have h2 := Int.emod_nonneg w (show P ≠ 0 by omega)
  have h3 := Int.emod_lt_of_pos w (show 0 < P by omega)
  rw [inI64_iff]
  generalize w / P = q at h1 ⊢
  generalize w % P = t at h1 h2 h3
  have e : (P - 1) * q = P * q - q := by rw [Int.sub_mul, Int.one_mul]
  by_cases hq : 0 ≤ q
  · have : 0 ≤ (P - 1) * q := Int.mul_nonneg (by omega) hq
    omega
  · have : (P - 1) * q ≤ 0 := Int.mul_nonpos_of_nonneg_of_nonpos (by omega) (by omega)
    have : P * q + t < P * q + P := by omega
    have e2 : P * (q + 1) = P * q + P := by rw [Int.mul_add, Int.mul_one]
    have : P * (q + 1) ≤ q + 1 := by
      have : (P - 1) * (q + 1) ≤ 0 := Int.mul_nonpos_of_nonneg_of_nonpos (by omega) (by omega)
      have e3 : (P - 1) * (q + 1) = P * (q + 1) - (q + 1) := by rw [Int.sub_mul, Int.one_mul]
      omega
    omega

theorem shrPow_eval (x : Value) {b : Int} (h0 : 0 ≤ b) (h : b < 63) :
    shrPow.evalP Profile.polars [x, .int b] = .ok (.int (2 ^ b.toNat)) := by
  simp only [shrPow, shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
    Outcome.ok_bind, polars_lt_ok, polars_or_ok, polars_not_ok, apply_lt_int, or3_bool, isTrue_bool,
    show ¬ b < 0 by omega, h, decide_false, decide_true, Bool.not_true, Bool.or_false,
    Bool.false_eq_true, ↓reduceIte]
  exact polars_ipow_two h0 h

theorem shrPow_eval_63 (x : Value) : shrPow.evalP Profile.polars [x, .int 63] = .ok (.int 1) := by
  simp only [shrPow, shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
    Outcome.ok_bind, polars_lt_ok, polars_or_ok, polars_not_ok, apply_lt_int, or3_bool, isTrue_bool]
  exact polars_ipow_two (b := 0) (by decide) (by decide)

theorem shlLow_eval (x : Value) {b : Int} (h1 : 1 ≤ b) (h2 : b < 64) :
    shlLow.evalP Profile.polars [x, .int b] = .ok (.int (2 ^ (63 - b).toNat)) := by
  have hj : inI64 (63 - b) = true := by rw [inI64_iff]; omega
  simp only [shlLow, shlK, shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
    Outcome.ok_bind, polars_lt_ok, polars_or_ok, polars_not_ok, apply_lt_int, or3_bool, isTrue_bool,
    show ¬ b < 0 by omega, h2, decide_false, decide_true, Bool.not_true, Bool.or_false,
    Bool.false_eq_true, ↓reduceIte, polars_sub_i64 hj, show 63 - b < 63 by omega]
  exact polars_ipow_two (by omega) (by omega)

/-- On two integers. -/
theorem shl_int (a b : Int) :
    (shlTemplate.evalP Profile.polars [.int a, .int b]).Agree
      (Profile.reference.bin (.bit .shl) (.int a) (.int b)) := by
  simp only [shlTemplate, shrOutside, Expr.evalP, List.getD_cons_zero,
    List.getD_cons_succ, Outcome.ok_bind, polars_isNum_ok, polars_lt_ok, polars_or_ok, polars_not_ok,
    polars_and_ok, polars_raise_ok, polars_eq_ok, apply_lt_int, apply_eq_int, Value.isNum,
    polars_bitAnd_neg_one, and3_bool, or3_bool, isTrue_bool, Bool.true_and]
  have hw := inI64_toInt a
  obtain ⟨z, hz⟩ := toInt_ofInt_eq a
  by_cases hr : 0 ≤ b ∧ b < 64
  · rw [ref_shl_int a b hr.1 hr.2]
    have h1 : ¬ b < 0 := by omega
    simp only [h1, hr.2, decide_false, decide_true, Bool.not_true, Bool.or_false,
      Bool.false_eq_true, ↓reduceIte]
    by_cases hb0 : b = 0
    · subst hb0
      simp only [show ((0 : Int) == 0) = true from rfl, ↓reduceIte, Outcome.Agree, Value.int.injEq]
      rw [BitVec.toInt_ofInt, Lowering.bmod_fit]; simp
    · have e0 : (b == 0) = false := by simp [hb0]
      obtain ⟨n, rfl⟩ : ∃ n : Nat, b = n := ⟨b.toNat, by omega⟩
      have hn : 1 ≤ n ∧ n < 64 := by omega
      have hP0 : (0 : Int) < 2 ^ (63 - n) := by exact_mod_cast Nat.two_pow_pos _
      have hPi : inI64 ((2 : Int) ^ (63 - n)) = true := inI64_two_pow (by omega)
      have hq : inI64 ((BitVec.ofInt 64 a).toInt / 2 ^ (63 - n)) = true := inI64_ediv hw hP0
      have hn' : ((n : Int) - 0).toNat = n := by omega
      simp only [e0, Bool.false_eq_true, ↓reduceIte, shlLow_eval _ (b := (n : Int)) (by omega) (by omega),
        Outcome.ok_bind, show ((63 : Int) - n).toNat = 63 - n by omega,
        polars_imod_pos hw hPi hP0, polars_idiv_pos hw hPi hP0, polars_imod_pos (m := 2) hq rfl (by decide),
        apply_eq_int]
      have hpc := shl_pieces (a := a) (z := z) hz (k := n) (j := 63 - n) (by omega)
      rw [show ((n : Int)).toNat = n by omega, hpc]
      have hX : (0 : Int) < 2 ^ n := by exact_mod_cast Nat.two_pow_pos n
      have hPX : (2 : Int) ^ (63 - n) * 2 ^ n = 2 ^ 63 := by
        rw [← Int.pow_add, show 63 - n + n = 63 by omega]
      generalize (BitVec.ofInt 64 a).toInt = w at hw hq ⊢
      have ht0 : 0 ≤ w % 2 ^ (63 - n) := Int.emod_nonneg _ (by omega)
      have ht1 : w % 2 ^ (63 - n) < 2 ^ (63 - n) := Int.emod_lt_of_pos _ hP0
      have hu1 : (w % 2 ^ (63 - n)) * 2 ^ n < 2 ^ 63 := by
        rw [← hPX]; exact Int.mul_lt_mul_of_pos_right ht1 hX
      have hu0 : 0 ≤ (w % 2 ^ (63 - n)) * 2 ^ n := Int.mul_nonneg ht0 (by omega)
      obtain ⟨F, hF, hTF⟩ : ∃ F, shrPow.evalP Profile.polars [.int a, .int (n : Int)] = .ok (.int F) ∧
          (w % 2 ^ (63 - n)) * F = (w % 2 ^ (63 - n)) * 2 ^ n := by
        by_cases h63 : n = 63
        · subst h63
          refine ⟨1, shrPow_eval_63 _, ?_⟩
          simp [Int.emod_one]
        · exact ⟨_, shrPow_eval _ (b := (n : Int)) (by omega) (by omega),
            by rw [show ((n : Int)).toNat = n by omega]⟩
      have hm : inI64 ((w % 2 ^ (63 - n)) * F) = true := by rw [hTF, inI64_iff]; omega
      rw [hF, Outcome.ok_bind, polars_mul_i64 hm, hTF]
      generalize (w % 2 ^ (63 - n)) * 2 ^ n = u at hu0 hu1 ⊢
      by_cases hc : w / 2 ^ (63 - n) % 2 = 1
      · have ha : inI64 (u + -2 ^ 63) = true := by rw [inI64_iff]; omega
        simp only [hc, beq_self_eq_true, isTrue_bool, ↓reduceIte, Outcome.ok_bind,
          polars_add_i64 ha, Outcome.Agree, Value.int.injEq]
        omega
      · have hc' : (w / 2 ^ (63 - n) % 2 == 1) = false := by simp [hc]
        simp only [hc, hc', isTrue_bool, Bool.false_eq_true, ↓reduceIte]
        exact Outcome.agree_refl _
  · have hc : (decide (b < 0) || !decide (b < 64)) = true := by
      simp only [Bool.or_eq_true, decide_eq_true_eq, Bool.not_eq_true', decide_eq_false_iff_not]
      omega
    have hr' : Profile.reference.bin (.bit .shl) (.int a) (.int b) = .error .domain := by
      simp [Profile.reference, raiseIf, BinFn.issue, domainIssue, BitOp.apply, hr, Issue.isError]
    simp [hc, hr', Outcome.Agree]

theorem polars_imod_null_l (v : Value) : Profile.polars.bin .imod .null v = .ok .null := by
  rw [polars_imod_notInt (.inl fun _ h => by cases h)]; cases v <;> rfl
theorem polars_imod_null_r (x : Value) : Profile.polars.bin .imod x .null = .ok .null := by
  rw [polars_imod_notInt (.inr fun _ h => by cases h)]; cases x <;> rfl
theorem polars_mul_null_l (v : Value) : Profile.polars.bin .mul .null v = .ok .null := by
  cases v <;> rfl
theorem apply_eq_null_l (v : Value) : BinFn.apply .eq .null v = .null := by
  cases v <;> rfl

/-- `shlLow` never raises. -/
theorem shlLow_ok (x y : Value) : ∃ v, shlLow.evalP Profile.polars [x, y] = .ok v := by
  cases y
  case int b =>
    by_cases hr : 1 ≤ b ∧ b < 64
    · exact ⟨_, shlLow_eval x hr.1 hr.2⟩
    · simp only [shlLow, shlK, shrOutside, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
        Outcome.ok_bind, polars_lt_ok, polars_or_ok, polars_not_ok, apply_lt_int, or3_bool,
        isTrue_bool]
      by_cases ho : b < 0 ∨ ¬ b < 64
      · have hc : (decide (b < 0) || !decide (b < 64)) = true := by
          simp only [Bool.or_eq_true, decide_eq_true_eq, Bool.not_eq_true', decide_eq_false_iff_not]
          exact ho
        simp only [hc, ↓reduceIte, Outcome.ok_bind, polars_sub_i64 (x := 63) (y := 0) rfl,
          apply_lt_int]
        exact ⟨_, polars_ipow_two (b := 0) (by decide) (by decide)⟩
      · have hb : b = 0 := by omega
        subst hb
        simp only [show (decide ((0 : Int) < 0) || !decide ((0 : Int) < 64)) = false from rfl,
          Bool.false_eq_true, ↓reduceIte, Outcome.ok_bind, polars_sub_i64 (x := 63) (y := 0) rfl,
          apply_lt_int]
        exact ⟨_, polars_ipow_two (b := 0) (by decide) (by decide)⟩
  all_goals exact ⟨_, rfl⟩

/-- Where an argument is not an integer, every step gives `NULL`, as the
reference's `<<` does. -/
theorem shl_notInt {x y : Value} (h : NotInt x ∨ NotInt y) :
    (shlTemplate.evalP Profile.polars [x, y]).Agree
      (Profile.reference.bin (.bit .shl) x y) := by
  have hr : Profile.reference.bin (.bit .shl) x y = .ok .null := by
    rcases h with h | h <;> cases x <;> cases y <;> first | rfl | exact absurd rfl (h _)
  rw [hr]
  have hnull : NotInt Value.null := fun _ h => by cases h
  obtain ⟨P, hP⟩ := shlLow_ok x y
  obtain ⟨F, hF⟩ := shrPow_ok x y
  simp only [shlTemplate, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ, Outcome.ok_bind,
    polars_isNum_ok, polars_and_ok, polars_eq_ok, polars_raise_ok, hP, hF]
  rcases h with hx | hy
  · obtain ⟨g, hg⟩ := shrOutside_ok 64 x y
    simp only [hg, Outcome.ok_bind, isNum_notInt hx, isTrue_and3_false, Bool.false_eq_true,
      ↓reduceIte, polars_bitAnd_notInt hx, polars_imod_null_l, polars_idiv_notInt (.inl hnull),
      apply_eq_null_l, isTrue_null, polars_mul_null_l]
    split <;> exact Outcome.agree_refl _
  · obtain ⟨w, hw⟩ : ∃ w, Profile.polars.bin (.bit .and) x (.int (-1)) = .ok w := by
      cases x <;> first | exact ⟨_, rfl⟩ | exact ⟨_, polars_bitAnd_neg_one _⟩
    have hP' : P = .null := by
      have : shlLow.evalP Profile.polars [x, y] = .ok .null := by
        simp only [shlLow, shlK, Expr.evalP, List.getD_cons_zero, List.getD_cons_succ,
          Outcome.ok_bind, shrOutside_notInt 64 x hy, isTrue_null, Bool.false_eq_true, ↓reduceIte,
          polars_lt_ok, polars_not_ok]
        cases y <;> first | rfl | exact absurd rfl (hy _)
      rw [hP] at this; cases this; rfl
    subst hP'
    simp only [shrOutside_notInt 64 x hy, Outcome.ok_bind, isTrue_and3_null_r, Bool.false_eq_true,
      ↓reduceIte, apply_eq_notInt hy, isTrue_null, hw, polars_imod_null_r,
      polars_idiv_notInt (.inr hnull), polars_imod_null_l, apply_eq_null_l, polars_mul_null_l]
    exact Outcome.agree_refl _

/-- **Polars's lowering of `<<`** (`shlTemplate`) agrees with the reference on
every value. -/
theorem bit_shl_agree (x y : Value) :
    (shlTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin (.bit .shl) x y) := by
  cases x
  case int a =>
    cases y
    case int b => exact shl_int a b
    all_goals exact shl_notInt (.inr fun _ h => by cases h)
  all_goals exact shl_notInt (.inl fun _ h => by cases h)

/-! ## `dmul` -/

/-- `#i` as its unscaled integer (`dadd` with `0`): the comparisons of the
guard read integers. -/
def dmulArg (i : Nat) : Expr := .bin .dadd (.field i) (.lit (.int 0))

/-- `-2⁶³ < e < 2⁶³`. -/
def dmulSmall (e : Expr) : Expr :=
  .bin .and (.bin .lt (.lit (.int (-2 ^ 63))) e) (.bin .lt e (.lit (.int (2 ^ 63))))

/-- `(2¹²⁶ - 1) // e`, by the operand of `e`'s sign: Polars's `//` of operands
of one sign, whose quotient is within 64 bits for `|e| ≥ 2⁶³`. -/
def dmulQuot (e : Expr) : Expr :=
  .ifThen (.bin .lt (.lit (.int 0)) e) (.bin .idiv (.lit (.int (2 ^ 126 - 1))) e)
    (.bin .idiv (.lit (.int (-(2 ^ 126 - 1)))) e)

/-- `|b| ≥ 2⁶³ ∧ -q ≤ a ≤ q` for `q = dmulQuot b`; the quotient only where
`|b| ≥ 2⁶³`. -/
def dmulWide (a b : Expr) : Expr :=
  .ifThen (.un .not (dmulSmall b))
    (.bin .and (.un .not (.bin .lt (dmulQuot b) a))
      (.un .not (.bin .lt a (.bin .dsub (.lit (.int 0)) (dmulQuot b)))))
    (.lit (.bool false))

/-- The guard: `|x · y| ≤ 2¹²⁶ - 1` by three cases (Fable's G-a, G-b, G-c). -/
def dmulFits : Expr :=
  .bin .or (.bin .and (dmulSmall (dmulArg 0)) (dmulSmall (dmulArg 1)))
    (.bin .or (dmulWide (dmulArg 0) (dmulArg 1)) (dmulWide (dmulArg 1) (dmulArg 0)))

/-- `CASE WHEN NOT fits THEN error ELSE #0 * #1 END` for decimals' unscaled
integers (`dmul`), with `fits` Fable's three cases (ruling 282): both within
64 bits, or one at least `2⁶³` in size and the other within `(2¹²⁶ - 1) // it`,
a quotient within 64 bits. Where it holds, `|x · y| ≤ 2¹²⁶ - 1`
(`dmul_bound`), so Polars's Int128 `*` is exact; elsewhere it raises an
overflow, also on products below `2¹²⁷` the reference computes: the entry is
one-sided (`dmulEntry`). -/
def dmulTemplate : Expr :=
  .ifThen (.un .not dmulFits) (.un (.raise "overflow") (.field 1)) (.bin .dmul (.field 0) (.field 1))

omit [Boxes.Ambient] in
theorem dmulTemplate_must : 0 ∈ dmulTemplate.must ∧ 1 ∈ dmulTemplate.must := by
  simp [Expr.must, dmulTemplate, dmulFits, dmulSmall, dmulArg, dmulWide, dmulQuot]

/-! ### It agrees with the reference where it gives a value -/

theorem polars_dmul : Profile.polars.bin .dmul = Profile.reference.bin .dmul := rfl

/-- Where the template gives a value, it is the reference's: it raises, or
multiplies as the reference does. -/
theorem dmul_agreeOrRaises (x y : Value) :
    (dmulTemplate.evalP Profile.polars [x, y]).AgreeOrRaises (Profile.reference.bin .dmul x y) := by
  simp only [dmulTemplate, Expr.evalP]
  cases dmulFits.evalP Profile.polars [x, y] with
  | error _ => trivial
  | ok g =>
    simp only [Outcome.ok_bind, polars_not_ok, polars_raise_ok, List.getD_cons_zero,
      List.getD_cons_succ, polars_dmul]
    generalize Profile.reference.bin .dmul x y = o
    split <;> cases o <;> (try split) <;> simp [Outcome.AgreeOrRaises]

omit [Boxes.Ambient] in
/-- **G-b's bound**: for `0 < j` and `|i| ≤ N / j`, `|i · j| ≤ N`. -/
theorem wide_bound {i j N : Int} (hj : 0 < j) (h1 : -(N / j) ≤ i) (h2 : i ≤ N / j) :
    -N ≤ i * j ∧ i * j ≤ N := by
  have hq : N / j * j ≤ N := Int.ediv_mul_le N (by omega)
  have u : i * j ≤ N / j * j := Int.mul_le_mul_of_nonneg_right h2 (by omega)
  have l : -(N / j) * j ≤ i * j := Int.mul_le_mul_of_nonneg_right h1 (by omega)
  rw [Int.neg_mul] at l
  omega

omit [Boxes.Ambient] in
/-- G-a's bound. -/
theorem small_bound {i j : Int} (hi : -2 ^ 63 < i ∧ i < 2 ^ 63) (hj : -2 ^ 63 < j ∧ j < 2 ^ 63) :
    -(2 ^ 126 - 1) ≤ i * j ∧ i * j ≤ 2 ^ 126 - 1 := by
  have ha : i.natAbs < 2 ^ 63 := by omega
  have hb : j.natAbs < 2 ^ 63 := by omega
  have hab : i.natAbs * j.natAbs < 2 ^ 63 * 2 ^ 63 :=
    Nat.mul_lt_mul_of_lt_of_le ha (Nat.le_of_lt hb) (by omega)
  have e : (i * j).natAbs = i.natAbs * j.natAbs := Int.natAbs_mul i j
  have : (i * j).natAbs < 2 ^ 126 := by rw [e]; exact Nat.lt_of_lt_of_eq hab (by decide)
  generalize i * j = m at this
  omega

theorem polars_dadd_ok (x y : Value) : Profile.polars.bin .dadd x y = .ok (BinFn.apply .dadd x y) :=
  Lowering.ref_dadd x y
theorem polars_dsub_ok (x y : Value) : Profile.polars.bin .dsub x y = .ok (BinFn.apply .dsub x y) :=
  Lowering.ref_dsub x y

theorem apply_dsub_int (a b : Int) : BinFn.apply .dsub (.int a) (.int b) = .int (a - b) := rfl

theorem dmulArg_eval {row : Row} {i : Nat} {c : Int} (h : (row.getD i .null).unscaled? = some c) :
    (dmulArg i).evalP Profile.polars row = .ok (.int c) := by
  simp only [dmulArg, Expr.evalP, Outcome.ok_bind, polars_dadd_ok, apply_dadd_of h, Int.add_zero]

theorem dmulSmall_eval {e : Expr} {row : Row} {a : Int} (he : e.evalP Profile.polars row = .ok (.int a)) :
    (dmulSmall e).evalP Profile.polars row =
      .ok (.bool (decide (-2 ^ 63 < a) && decide (a < 2 ^ 63))) := by
  simp only [dmulSmall, Expr.evalP, he, Outcome.ok_bind, polars_lt_ok, apply_lt_int, polars_and_ok,
    and3_bool]

/-- `dmulWide` is a truth value or raises, and where it is true, `|a · b| ≤ N`. -/
theorem dmulWide_eval {ea eb : Expr} {row : Row} {a b : Int}
    (ha : ea.evalP Profile.polars row = .ok (.int a)) (hb : eb.evalP Profile.polars row = .ok (.int b)) :
    (∃ k, (dmulWide ea eb).evalP Profile.polars row = .error k) ∨
      ∃ w : Bool, (dmulWide ea eb).evalP Profile.polars row = .ok (.bool w) ∧
        (w = true → -(2 ^ 126 - 1) ≤ a * b ∧ a * b ≤ 2 ^ 126 - 1) := by
  simp only [dmulWide, Expr.evalP, dmulSmall_eval hb, Outcome.ok_bind, polars_not_ok, isTrue_bool]
  by_cases hs : (decide (-2 ^ 63 < b) && decide (b < 2 ^ 63)) = true
  · simp only [hs, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
    exact .inr ⟨false, rfl, by simp⟩
  · have hs' : (!(decide (-2 ^ 63 < b) && decide (b < 2 ^ 63))) = true := by
      revert hs; cases (decide (-2 ^ 63 < b) && decide (b < 2 ^ 63)) <;> simp
    simp only [hs', ↓reduceIte, dmulQuot, Expr.evalP, hb, ha, Outcome.ok_bind, polars_lt_ok,
      apply_lt_int, isTrue_bool]
    have hb' : b ≤ -2 ^ 63 ∨ 2 ^ 63 ≤ b := by
      by_cases h1 : -2 ^ 63 < b
      · by_cases h2 : b < 2 ^ 63
        · simp only [h1, h2, decide_true, Bool.and_self, not_true_eq_false] at hs
        · omega
      · omega
    by_cases hp : 0 < b
    · simp only [decide_eq_true hp, ↓reduceIte]
      rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ (by omega)]
      split
      · simp only [Outcome.ok_bind, apply_lt_int, polars_dsub_ok, apply_dsub_int, polars_and_ok,
          and3_bool]
        refine .inr ⟨_, rfl, fun h => ?_⟩
        simp only [Int.zero_sub, Bool.and_eq_true, Bool.not_eq_true', decide_eq_false_iff_not,
          Int.not_lt] at h
        rw [Int.tdiv_eq_ediv_of_nonneg (by omega)] at h
        exact wide_bound hp h.2 h.1
      · exact .inl ⟨_, rfl⟩
    · simp only [decide_eq_false hp, Bool.false_eq_true, ↓reduceIte]
      rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ (by omega)]
      split
      · simp only [Outcome.ok_bind, apply_lt_int, polars_dsub_ok, apply_dsub_int, polars_and_ok,
          and3_bool]
        refine .inr ⟨_, rfl, fun h => ?_⟩
        simp only [Int.zero_sub, Bool.and_eq_true, Bool.not_eq_true', decide_eq_false_iff_not,
          Int.not_lt] at h
        rw [Int.neg_tdiv, ← Int.tdiv_neg, Int.tdiv_eq_ediv_of_nonneg (by omega)] at h
        have := wide_bound (i := -a) (j := -b) (N := 2 ^ 126 - 1) (by omega) (by omega) (by omega)
        rw [Int.neg_mul_neg] at this
        exact this
      · exact .inl ⟨_, rfl⟩

/-- **The product the template computes is within `±(2¹²⁶ - 1)`** (ruling
282's T1): wherever it gives a value for two numbers, the guard held, so
Polars's Int128 product, exact below `2¹²⁷` (polars-int-arith), is the
exact one. -/
theorem dmul_bound {x y v : Value} {i j : Int} (hx : x.unscaled? = some i)
    (hy : y.unscaled? = some j) (h : dmulTemplate.evalP Profile.polars [x, y] = .ok v) :
    -(2 ^ 126 - 1) ≤ i * j ∧ i * j ≤ 2 ^ 126 - 1 := by
  have h0 : (dmulArg 0).evalP Profile.polars [x, y] = .ok (.int i) := dmulArg_eval (by simpa using hx)
  have h1 : (dmulArg 1).evalP Profile.polars [x, y] = .ok (.int j) := dmulArg_eval (by simpa using hy)
  simp only [dmulTemplate, dmulFits, Expr.evalP, dmulSmall_eval h0, dmulSmall_eval h1,
    Outcome.ok_bind, polars_and_ok, and3_bool] at h
  rcases dmulWide_eval h0 h1 with ⟨k, e1⟩ | ⟨w1, e1, b1⟩
  · simp [e1, bind, Except.bind] at h
  rcases dmulWide_eval h1 h0 with ⟨k, e2⟩ | ⟨w2, e2, b2⟩
  · simp [e1, e2, bind, Except.bind] at h
  simp only [e1, e2, Outcome.ok_bind, polars_or_ok, or3_bool, polars_not_ok, isTrue_bool] at h
  by_cases hg : ((decide (-2 ^ 63 < i) && decide (i < 2 ^ 63)) &&
      (decide (-2 ^ 63 < j) && decide (j < 2 ^ 63)) || (w1 || w2)) = true
  · simp only [Bool.or_eq_true, Bool.and_eq_true, decide_eq_true_eq] at hg
    rcases hg with ⟨hi, hj⟩ | hw | hw
    · exact small_bound hi hj
    · exact b1 hw
    · rw [Int.mul_comm]; exact b2 hw
  · simp only [Bool.not_eq_true] at hg
    simp only [hg, Bool.not_false, ↓reduceIte, polars_raise_ok] at h
    cases h

/-! ### Where the guard holds (ruling 296)

The converse of `dmul_bound`: the guard is exactly `|i · j| ≤ 2¹²⁶ - 1`, so the template
gives the reference's product wherever the product is within it (`dmul_agree_of_bound`). -/

/-- `dmulWide` of a `b` within 64 bits is false. -/
theorem dmulWide_small {ea eb : Expr} {row : Row} {b : Int}
    (hb : eb.evalP Profile.polars row = .ok (.int b)) (hs : -2 ^ 63 < b ∧ b < 2 ^ 63) :
    (dmulWide ea eb).evalP Profile.polars row = .ok (.bool false) := by
  simp only [dmulWide, Expr.evalP, dmulSmall_eval hb, Outcome.ok_bind, polars_not_ok, isTrue_bool,
    decide_eq_true hs.1, decide_eq_true hs.2, Bool.and_self, Bool.not_true, Bool.false_eq_true,
    ↓reduceIte]

omit [Boxes.Ambient] in
/-- `N / b`, for `2⁶³ ≤ b` and `0 ≤ N < 2¹²⁶`, is within 64 bits. -/
theorem wide_quot_inI64 {N b : Int} (hN : 0 ≤ N ∧ N < 2 ^ 126) (hb : 2 ^ 63 ≤ b) :
    inI64 (N / b) = true := by
  have hq0 : 0 ≤ N / b := Int.ediv_nonneg hN.1 (by omega)
  have hqb : N / b * b ≤ N := Int.ediv_mul_le N (by omega)
  have hm : N / b * 2 ^ 63 ≤ N / b * b := Int.mul_le_mul_of_nonneg_left hb hq0
  rw [inI64_iff]; omega

/-- **`dmulWide a b` holds of a wide `b`** where `|a · b| ≤ 2¹²⁶ - 1`: the quotient
`(2¹²⁶ - 1) // |b|` is within 64 bits, and `a` within it. -/
theorem dmulWide_wide {ea eb : Expr} {row : Row} {a b : Int}
    (ha : ea.evalP Profile.polars row = .ok (.int a)) (hb : eb.evalP Profile.polars row = .ok (.int b))
    (hw : b ≤ -2 ^ 63 ∨ 2 ^ 63 ≤ b) (hab : -(2 ^ 126 - 1) ≤ a * b ∧ a * b ≤ 2 ^ 126 - 1) :
    (dmulWide ea eb).evalP Profile.polars row = .ok (.bool true) := by
  have hs : (decide (-2 ^ 63 < b) && decide (b < 2 ^ 63)) = false := by
    rcases hw with h | h <;> simp <;> omega
  simp only [dmulWide, Expr.evalP, dmulSmall_eval hb, hs, Outcome.ok_bind, polars_not_ok,
    isTrue_bool, Bool.not_false, ↓reduceIte, dmulQuot, ha, hb, polars_lt_ok, apply_lt_int]
  by_cases hp : 0 < b
  · have hq := wide_quot_inI64 (N := 2 ^ 126 - 1) (by omega) (by omega : 2 ^ 63 ≤ b)
    rw [← Int.tdiv_eq_ediv_of_nonneg (by omega)] at hq
    simp only [decide_eq_true hp, ↓reduceIte]
    rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ (by omega), ite_eq_left_iff.mpr (absurd hq)]
    simp only [Outcome.ok_bind, apply_lt_int, polars_dsub_ok, apply_dsub_int, polars_and_ok,
      and3_bool, Int.zero_sub, Int.tdiv_eq_ediv_of_nonneg (by omega : (0 : Int) ≤ 2 ^ 126 - 1)]
    have h1 : a ≤ 85070591730234615865843651857942052863 / b := Int.le_ediv_of_mul_le hp (by omega)
    have h2 : -a ≤ 85070591730234615865843651857942052863 / b :=
      Int.le_ediv_of_mul_le hp (by rw [Int.neg_mul]; omega)
    simp only [Except.ok.injEq, Value.bool.injEq]
    simp
    omega
  · have hn : 0 < -b := by omega
    have hq := wide_quot_inI64 (N := 2 ^ 126 - 1) (by omega) (by omega : 2 ^ 63 ≤ -b)
    rw [← Int.tdiv_eq_ediv_of_nonneg (by omega), Int.tdiv_neg, ← Int.neg_tdiv] at hq
    simp only [decide_eq_false hp, Bool.false_eq_true, ↓reduceIte]
    rw [polars_idiv_same (by omega) (by omega), ref_idiv_eq _ _ (by omega), ite_eq_left_iff.mpr (absurd hq)]
    simp only [Outcome.ok_bind, apply_lt_int, polars_dsub_ok, apply_dsub_int, polars_and_ok,
      and3_bool, Int.zero_sub]
    rw [Int.neg_tdiv, ← Int.tdiv_neg, Int.tdiv_eq_ediv_of_nonneg (by omega)]
    have h1 : -a ≤ 85070591730234615865843651857942052863 / -b :=
      Int.le_ediv_of_mul_le hn (by rw [Int.neg_mul_neg]; omega)
    have h2 : a ≤ 85070591730234615865843651857942052863 / -b :=
      Int.le_ediv_of_mul_le hn (by rw [Int.mul_neg]; omega)
    have hd : (85070591730234615865843651857942052863 : Int) / b =
        -(85070591730234615865843651857942052863 / -b) := by rw [Int.ediv_neg, Int.neg_neg]
    simp only [Except.ok.injEq, Value.bool.injEq]
    simp
    omega


/-- **The template is the reference's product where `|i · j| ≤ 2¹²⁶ - 1`**: the guard holds
there (`dmulWide_wide`, `small_bound`'s cases), so the template does not raise. -/
theorem dmul_agree_of_bound {x y : Value} {i j : Int} (hx : x.unscaled? = some i)
    (hy : y.unscaled? = some j) (hb : -(2 ^ 126 - 1) ≤ i * j ∧ i * j ≤ 2 ^ 126 - 1) :
    (dmulTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .dmul x y) := by
  have h0 : (dmulArg 0).evalP Profile.polars [x, y] = .ok (.int i) := dmulArg_eval (by simpa using hx)
  have h1 : (dmulArg 1).evalP Profile.polars [x, y] = .ok (.int j) := dmulArg_eval (by simpa using hy)
  have hfit : dmulFits.evalP Profile.polars [x, y] = .ok (.bool true) := by
    simp only [dmulFits, Expr.evalP, dmulSmall_eval h0, dmulSmall_eval h1, Outcome.ok_bind,
      polars_and_ok, and3_bool]
    by_cases hj : -2 ^ 63 < j ∧ j < 2 ^ 63
    · rw [dmulWide_small h1 hj]
      by_cases hi : -2 ^ 63 < i ∧ i < 2 ^ 63
      · rw [dmulWide_small h0 hi]
        simp [bind, Except.bind, polars_or_ok, or3_bool]
        omega
      · rw [dmulWide_wide h1 h0 (by omega) (by rw [Int.mul_comm]; exact hb)]
        simp [bind, Except.bind, polars_or_ok, or3_bool]
    · rw [dmulWide_wide h0 h1 (by omega) hb]
      rcases dmulWide_eval h1 h0 with ⟨k, e2⟩ | ⟨w2, e2, -⟩
      · by_cases hi : -2 ^ 63 < i ∧ i < 2 ^ 63
        · rw [dmulWide_small h0 hi] at e2; cases e2
        · rw [dmulWide_wide h1 h0 (by omega) (by rw [Int.mul_comm]; exact hb)] at e2; cases e2
      · simp [e2, bind, Except.bind, polars_or_ok, or3_bool]
  simp only [dmulTemplate, Expr.evalP, hfit, Outcome.ok_bind, polars_not_ok, isTrue_bool,
    Bool.not_true, Bool.false_eq_true, ↓reduceIte, List.getD_cons_zero, List.getD_cons_succ,
    polars_dmul]
  exact Outcome.agree_refl _

/-- A `NULL` times `10⁴` is `NULL`, the guard not raising. -/
theorem dmul_agree_null :
    (dmulTemplate.evalP Profile.polars [.null, .int 10000]).Agree
      (Profile.reference.bin .dmul .null (.int 10000)) := by
  have h : dmulTemplate.evalP Profile.polars [.null, .int 10000] = .ok .null := rfl
  rw [h]; exact Outcome.agree_refl _

/-- **P2 (ruling 290)**: the decimals whose unscaled product Polars's `Int128` `*`
does not give exactly: past `2¹²⁷`, where it wraps (`wrap128`, polars-int-arith). The
profile takes the exact product (`BinFn.dmul`), which is Polars's off this set. -/
def dmulExcepted (x y : Value) : Bool :=
  match x.unscaled?, y.unscaled? with
  | some i, some j => decide (2 ^ 127 ≤ i * j) || decide (i * j < -2 ^ 127)
  | _, _ => false

omit [Boxes.Ambient] in
/-- **P5 (ruling 290)**: off `dmulExcepted`, Polars's wrapping product is the exact one,
so the exception covers only the inputs where the two differ. -/
theorem wrap128_of_not_dmulExcepted {x y : Value} {i j : Int} (hx : x.unscaled? = some i)
    (hy : y.unscaled? = some j) (h : dmulExcepted x y = false) : wrap128 (i * j) = i * j := by
  simp only [dmulExcepted, hx, hy, Bool.or_eq_false_iff, decide_eq_false_iff_not, Int.not_le,
    Int.not_lt] at h
  exact wrap128_of_lt h.2 h.1

/-- **P1 (ruling 290)**: wherever `dmul`'s template gives a value, its operands are off
`dmulExcepted` (`dmul_bound`: the product is within `±(2¹²⁶ - 1)`), so no lowered plan
reaches Polars's wrap. -/
theorem dmul_native_not_excepted {x y v : Value}
    (h : dmulTemplate.evalP Profile.polars [x, y] = .ok v) : dmulExcepted x y = false := by
  cases hx : x.unscaled? with
  | none => simp only [dmulExcepted, hx]
  | some i =>
    cases hy : y.unscaled? with
    | none => simp only [dmulExcepted, hx, hy]
    | some j =>
      obtain ⟨h1, h2⟩ := dmul_bound hx hy h
      simp only [dmulExcepted, hx, hy, Bool.or_eq_false_iff, decide_eq_false_iff_not, Int.not_le,
        Int.not_lt]
      generalize i * j = k at *
      constructor <;> omega

/-- **Polars's entry for `dmul`**, hand-built and one-sided (`exact = false`,
ruling 282): the product where the guard holds, the reference's, and an
overflow raised elsewhere, where the reference has a value. -/
def dmulEntry : BinEntry Profile.polars .dmul :=
  ⟨dmulTemplate, dmulTemplate_must, false, false, fun x y _ => dmul_agreeOrRaises x y,
    fun h => absurd h (by decide)⟩

/-! ## `sverify_split_first` and `strpos` (ruling 286)

Polars's split (polars-split-first) is the reference's `sverify_split_first` but
for a string and an empty pattern (`Lowering.splitExcepted`), which `Profile.polars`
keeps as the reference's (ruling 290): every template passes that case through
before the split (`Lowering.splitGuard`), so the split is reached only elsewhere
(`Lowering.split_native_not_excepted`). `strpos` is one more than the
characters before the first `t` (`Polars.strpos_chars`), which the split gives
without Polars's `str.find`: for a non-empty `t`, `t` occurs exactly when the
prefix before it is not `s` itself (`splitFirstChars_eq_self`). -/

omit [Boxes.Ambient] in
theorem splitFirstChars_length (t : List Char) :
    ∀ cs, (Text.splitFirstChars t cs).length = splitFirstLen t cs
  | [] => rfl
  | c :: cs => by
    unfold Text.splitFirstChars splitFirstLen
    split <;> simp [splitFirstChars_length t cs]

omit [Boxes.Ambient] in
/-- The prefix before a non-empty `t` is `cs` itself exactly when `t` does not occur. -/
theorem splitFirstChars_eq_self {t : List Char} (ht : t ≠ []) :
    ∀ cs, Text.splitFirstChars t cs = cs ↔ occurs t cs = false
  | [] => by
    cases t with
    | nil => exact absurd rfl ht
    | cons _ _ => simp [Text.splitFirstChars, occurs, List.isPrefixOf]
  | c :: cs => by
    unfold Text.splitFirstChars occurs
    by_cases hp : t.isPrefixOf (c :: cs)
    · simp [hp]
    · simp only [hp, ite_false, Bool.false_or, List.cons.injEq, true_and, Bool.false_eq_true]
      exact splitFirstChars_eq_self ht cs

omit [Boxes.Ambient] in
theorem splitFirst_eq_self {s t : String} (ht : t ≠ "") :
    Text.splitFirst s t = s ↔ occurs t.toList s.toList = false := by
  have ht' : t.toList ≠ [] := fun h => ht (String.toList_eq_nil_iff.mp h)
  unfold Text.splitFirst
  simp only [String.isEmpty_iff, ht, ite_false]
  rw [← splitFirstChars_eq_self ht' s.toList]
  constructor
  · intro h; simpa using congrArg String.toList h
  · intro h; rw [h]; simp

omit [Boxes.Ambient] in
theorem splitFirst_length {s t : String} (ht : t ≠ "") :
    (Text.splitFirst s t).length = splitFirstLen t.toList s.toList := by
  unfold Text.splitFirst
  simp only [String.isEmpty_iff, ht, ite_false, String.length_ofList, splitFirstChars_length]

theorem polars_length (v : Value) : Profile.polars.un .length v = .ok (Lowering.lenV v) :=
  Lowering.ref_length v

theorem polars_eq (x y : Value) : Profile.polars.bin .eq x y = .ok (BinFn.apply .eq x y) :=
  Lowering.ref_eq x y

theorem polars_isNum (k : NumKind) (x : Value) :
    Profile.polars.un (.isNum k) x = .ok (.bool (x.isNum k)) := Lowering.ref_isNum k x

theorem polars_and3 (x y : Value) : Profile.polars.bin .and x y = .ok (and3 x y) :=
  Lowering.ref_and x y

theorem polars_ltV (x y : Value) : Profile.polars.bin .lt x y = .ok (BinFn.apply .lt x y) :=
  Lowering.ref_lt x y

/-- **Polars's split**, as `Profile.polars` states it: the reference's (ruling 290). -/
theorem polars_splitFirst (x y : Value) :
    Profile.polars.bin .splitFirst x y = .ok (match x, y with
      | .str s, .str t => .str (Text.splitFirst s t)
      | _, _ => .null) := by
  show Profile.reference.bin .splitFirst x y = _
  cases x <;> cases y <;> rfl

/-- **`strpos` from the split** (ruling 286, amended): `1` for an empty `t` (of a
string `s`), `0` where the prefix before `t` is `s` itself, else one more than its
characters, capped as the reference caps positions. Polars's `str.find` is not
called. -/
def strposTemplate : Expr :=
  let sf := Expr.bin .splitFirst (.field 0) (.field 1)
  let lsf := Expr.un .length sf
  .ifThen Lowering.splitGuard (.lit (.int 1))
    (.ifThen (.bin .eq sf (.field 0)) (.lit (.int 0))
      (.ifThen (.bin .lt lsf (.lit (.int Text.sizeCap))) (.bin .add lsf (.lit (.int 1))) lsf))

omit [Boxes.Ambient] in
theorem strposTemplate_must : 0 ∈ strposTemplate.must ∧ 1 ∈ strposTemplate.must := by
  simp [Expr.must, strposTemplate, Lowering.splitGuard]

/-- Polars's `length`, `isNum`, `=`, `AND` and split are the reference's. -/
theorem splitOps : Lowering.SplitOps Profile.polars :=
  ⟨polars_length, fun v => Lowering.ref_isNum .int v, fun v => Lowering.ref_eq v _,
    Lowering.ref_and, fun _ _ => rfl⟩

/-- **P1 (ruling 290) on Polars**: the native split is reached only where it is the
reference's (`Lowering.split_native_not_excepted`). -/
theorem split_native_not_excepted {x y : Value}
    (h : ∀ v, Lowering.splitGuard.evalP Profile.polars [x, y] = .ok v → v.isTrue = false) :
    Lowering.splitExcepted x y = false := Lowering.split_native_not_excepted splitOps h

theorem splitFirst_agree (x y : Value) :
    (Lowering.splitFirstSchemaT.evalP Profile.polars [x, y]).Agree
      (Profile.reference.bin .splitFirst x y) := Lowering.splitFirst_agree_of splitOps x y

theorem ref_strpos (x y : Value) :
    Profile.reference.bin .strpos x y = .ok (BinFn.apply .strpos x y) := by
  cases x <;> cases y <;> rfl

theorem polars_add_int (a b : Int) (h1 : -2 ^ 63 ≤ a + b) (h2 : a + b ≤ 2 ^ 63 - 1) :
    Profile.polars.bin .add (.int a) (.int b) = .ok (.int (a + b)) := ref_add_int a b h1 h2

omit [Boxes.Ambient] in
theorem strpos_empty (s : String) : Text.strpos s "" = 1 := by
  rw [strpos_chars]; rfl

omit [Boxes.Ambient] in
theorem strpos_absent {s t : String} (ht : t ≠ "") (h : occurs t.toList s.toList = false) :
    Text.strpos s t = 0 := by
  have ht' : t.toList ≠ [] := fun e => ht (String.toList_eq_nil_iff.mp e)
  rw [strpos_chars]; simp [strposChars, ht', h, Text.capped, Text.sizeCap]; decide

omit [Boxes.Ambient] in
theorem strpos_found {s t : String} (ht : t ≠ "") (h : occurs t.toList s.toList = true) :
    Text.strpos s t = Text.capped ((Text.splitFirst s t).length + 1) := by
  have ht' : t.toList ≠ [] := fun e => ht (String.toList_eq_nil_iff.mp e)
  rw [strpos_chars, splitFirst_length ht]; simp [strposChars, ht', h]

theorem apply_eq_str (a b : String) : BinFn.apply .eq (.str a) (.str b) = .bool (a == b) := rfl

theorem strpos_agree (x y : Value) :
    (strposTemplate.evalP Profile.polars [x, y]).Agree (Profile.reference.bin .strpos x y) := by
  simp only [strposTemplate, Lowering.splitGuard, Expr.evalP, List.getD, List.getElem?_cons_zero,
    List.getElem?_cons_succ, Option.getD_some, bind, Except.bind, polars_length, polars_isNum,
    polars_eq, polars_and3, polars_ltV, Lowering.eq_lenV_zero, polars_splitFirst, ref_strpos]
  cases x <;> cases y
  case str.str s t =>
    simp only [Lowering.lenV, Value.isNum]
    by_cases ht : t = ""
    · subst ht
      simp [and3, Value.isTrue, Outcome.Agree, BinFn.apply, strpos_empty]
    · simp only [ht, decide_false, show and3 (.bool true) (.bool false) = .bool false from rfl,
        Polars.isTrue_bool, Bool.false_eq_true, ite_false, apply_eq_str]
      cases ho : occurs t.toList s.toList
      · have he : Text.splitFirst s t = s := (splitFirst_eq_self ht).mpr ho
        simp [he, Outcome.Agree, BinFn.apply, strpos_absent ht ho]
      · have he : Text.splitFirst s t ≠ s := fun e => by
          rw [(splitFirst_eq_self ht).mp e] at ho; cases ho
        simp only [beq_iff_eq, he, ite_false, apply_lt_int, Polars.isTrue_bool, decide_eq_true_eq]
        have hp : BinFn.apply .strpos (.str s) (.str t) = .int (Text.strpos s t) := rfl
        rw [hp, strpos_found ht ho]
        have h0 : (0 : Int) ≤ ((Text.splitFirst s t).length : Int) := Int.natCast_nonneg _
        generalize ((Text.splitFirst s t).length : Int) = n at h0 ⊢
        unfold Text.capped Text.sizeCap
        by_cases hn : n < 2 ^ 32
        · have hm : min n (2 ^ 32) = n := Int.min_eq_left (Int.le_of_lt hn)
          simp only [hm, hn, ↓reduceIte]
          rw [polars_add_int n 1 (by omega) (by omega)]
          simp only [Outcome.Agree, Value.int.injEq]
          omega
        · have hm : min n (2 ^ 32) = 2 ^ 32 := Int.min_eq_right (by omega)
          simp only [hm, Int.lt_irrefl, ↓reduceIte]
          simp only [Outcome.Agree, Value.int.injEq]
          omega
  all_goals simp [Lowering.lenV, Value.isNum, and3, Value.isTrue, BinFn.apply, Outcome.Agree]

/-- **Polars's entry for `strpos`**, hand-built: `strposTemplate`, exact. -/
def strposEntry : BinEntry Profile.polars .strpos :=
  .ofAgree strposTemplate strposTemplate_must strpos_agree

/-! ## `substring` (ruling 286 B)

Polars's `str.slice(o, n)` is `Polars.sliceT`: code points from 0, a negative offset from the
end, both ends clamped. The templates write the reference's one-based `substring` over it,
with the one-based conversion in core constructs. A start outside `Text.substrInRange`
raises first, as the reference does, where Polars would clip (`sliceExcepted`, ruling 290):
the native slice is reached only in range. -/

/-- Polars's own slice: the native call, whatever its flag (`Polars.sliceT`). -/
def sliceE (n : Option Nat) (s o : Expr) : Expr := .bin (.substr n true) s o

/-- The error of a string with a start outside `Text.substrInRange`. -/
def substrOut : Expr :=
  .bin .and (.un .not (.un .isNull (.un .length (.field 0))))
    (.bin .or (.bin .lt (.field 1) (.lit (.int (-Text.substrMax))))
      (.un .not (.bin .lt (.field 1) (.lit (.int Text.substrMax)))))

def substrRaise : Expr := .un (.raise "substring offset or length out of range") (.field 1)

/-- **`substring` with `negative_start` = `WRAP_FROM_END`** over Polars's slice: a negative
start is Polars's own offset from the end, a start of 0 keeps one character fewer, and a
positive start is one more than Polars's offset. A start that is not an integer gives NULL,
as the reference's does. -/
def substrWrapT (n : Option Nat) : Expr :=
  .ifThen substrOut substrRaise
    (.ifThen (.bin .lt (.field 1) (.lit (.int 0))) (sliceE n (.field 0) (.field 1))
      (.ifThen (.bin .eq (.field 1) (.lit (.int 0))) (sliceE (n.map (· - 1)) (.field 0) (.lit (.int 0)))
        (.ifThen (.un (.isNum .int) (.field 1)) (sliceE n (.field 0) (.bin .dsub (.field 1) (.lit (.int 1))))
          (.lit .null))))

omit [Boxes.Ambient] in
theorem substrWrapT_must (n : Option Nat) : 0 ∈ (substrWrapT n).must ∧ 1 ∈ (substrWrapT n).must := by
  simp [Expr.must, substrWrapT, substrOut, substrRaise, sliceE]

/-- **Polars's slice** as `Profile.polars` states it (`Polars.sliceT`). -/
theorem polars_slice (n : Option Nat) (w : Bool) (x y : Value) :
    Profile.polars.bin (.substr n w) x y = (Polars.sliceT n).evalP Profile.reference [x, y] := rfl

omit [Boxes.Ambient] in
theorem substr_zero (s : String) (n : Option Nat) :
    Text.substr s 0 n = Text.substr s 1 (n.map (· - 1)) := by
  cases n with
  | none => rfl
  | some k =>
    simp only [Text.substr, Option.map_some]
    have h1 : ((0 : Int) - 1 + (k : Int)).toNat = ((1 : Int) - 1 + ((k - 1 : Nat) : Int)).toNat := by omega
    rw [h1]; rfl

theorem ref_substr (n : Option Nat) (w : Bool) (x y : Value) :
    Profile.reference.bin (.substr n w) x y = raiseIf (BinFn.issue (.substr n w) x y)
      (BinFn.apply (.substr n w) x y) := rfl

theorem polars_isNull (x : Value) :
    Profile.polars.un .isNull x = .ok (.bool (match x with | .null => true | _ => false)) :=
  Lowering.ref_isNull x
theorem polars_not (x : Value) :
    Profile.polars.un .not x = .ok (match x with | .bool b => .bool !b | _ => .null) := Lowering.ref_not x
theorem polars_raise (m : String) (x : Value) : Profile.polars.un (.raise m) x = .error .raised :=
  Lowering.ref_raise m x

theorem ref_substr_str (n : Option Nat) (w : Bool) (s : String) (b : Int) :
    Profile.reference.bin (.substr n w) (.str s) (.int b) =
      if Text.substrInRange b n then .ok (.str (if w then Text.substrWrap s b n else Text.substr s b n))
      else .error .domain := by
  rw [ref_substr]; by_cases h : Text.substrInRange b n <;> simp [BinFn.issue, BinFn.apply, raiseIf, h, Issue.isError]

/-- Polars's slice at a string and an integer offset: the reference's wrapped substring at
the offset shifted to one-based where it is not negative. -/
theorem sliceT_eval (n : Option Nat) (s : String) (o : Int) :
    (Polars.sliceT n).evalP Profile.reference [.str s, .int o] =
      Profile.reference.bin (.substr n true) (.str s) (.int (if o < 0 then o else o + 1)) := by
  by_cases h : o < 0 <;>
    simp [Polars.sliceT, Expr.evalP, Lowering.ref_lt, Lowering.ref_dadd, BinFn.apply, Value.unscaled?,
      Value.isTrue, h, bind, Except.bind]

/-- The constant length is within `Text.substrInRange` (the entry refuses any other). The
check is kept as the Boolean `substrInRange` gives, not as an inequality: the kernel would
evaluate `2³²`. -/
def LenOk (n : Option Nat) : Prop := Text.substrInRange 0 n = true

omit [Boxes.Ambient] in
theorem inRange_of {a : Int} {n : Option Nat} (hn : LenOk n) (h1 : -Text.substrMax ≤ a)
    (h2 : a < Text.substrMax) : Text.substrInRange a n = true := by
  simp only [LenOk, Text.substrInRange, Bool.and_eq_true, decide_eq_true_eq] at hn ⊢
  exact ⟨⟨h1, h2⟩, hn.2⟩

omit [Boxes.Ambient] in
theorem not_inRange_of {a : Int} {n : Option Nat} (h : ¬ (-Text.substrMax ≤ a ∧ a < Text.substrMax)) :
    Text.substrInRange a n = false := by
  unfold Text.substrInRange
  by_cases h1 : -Text.substrMax ≤ a
  · have h2 : ¬ a < Text.substrMax := fun h2 => h ⟨h1, h2⟩
    simp [h1, h2]
  · simp [h1]

theorem polars_dsub (x y : Value) : Profile.polars.bin .dsub x y = .ok (BinFn.apply .dsub x y) := by
  show Profile.reference.bin .dsub x y = _
  cases x <;> cases y <;> rfl

omit [Boxes.Ambient] in
theorem and3_false_l (v : Value) : and3 (.bool false) v = .bool false := by cases v <;> rfl

/-- `substring` of anything but a string is NULL, with no error. -/
theorem ref_substr_nonstr (n : Option Nat) (w : Bool) {x : Value} (hx : ∀ s, x ≠ .str s) (y : Value) :
    Profile.reference.bin (.substr n w) x y = .ok .null := by
  rw [ref_substr]
  cases x <;> first | exact absurd rfl (hx _) | rfl

/-- `substring` of a string from anything but an integer is NULL, with no error. -/
theorem ref_substr_nonint (n : Option Nat) (w : Bool) (s : String) {y : Value} (hy : ∀ a, y ≠ .int a) :
    Profile.reference.bin (.substr n w) (.str s) y = .ok .null := by
  rw [ref_substr]
  cases y <;> first | exact absurd rfl (hy _) | rfl

/-- Polars's slice never raises of its own: it is the reference's substring at the shifted
offset, which `<` and the 128-bit `+` compute without an error. -/
theorem sliceT_eval_gen (n : Option Nat) (x y : Value) :
    (Polars.sliceT n).evalP Profile.reference [x, y] = Profile.reference.bin (.substr n true) x
      (if (BinFn.apply .lt y (.int 0)).isTrue then y else BinFn.apply .dadd y (.int 1)) := by
  simp only [Polars.sliceT, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, Lowering.ref_lt, Lowering.ref_dadd, bind, Except.bind]
  by_cases h : (BinFn.apply .lt y (.int 0)).isTrue = true <;> simp [h]

theorem substrWrap_agree {n : Option Nat} (hn : LenOk n) (hn' : LenOk (n.map (· - 1))) (x y : Value) :
    ((substrWrapT n).evalP Profile.polars [x, y]).Agree (Profile.reference.bin (.substr n true) x y) := by
  simp only [substrWrapT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD, List.getElem?_cons_zero,
    List.getElem?_cons_succ, Option.getD_some, bind, Except.bind, polars_length, polars_ltV, polars_eq,
    polars_and3, polars_slice, polars_isNull, polars_not, polars_or, Lowering.ref_or, polars_raise,
    polars_isNum]
  by_cases hxs : ∃ s, x = .str s
  · obtain ⟨s, rfl⟩ := hxs
    by_cases hyi : ∃ a, y = .int a
    · obtain ⟨a, rfl⟩ := hyi
      have hM : Text.substrMax = 2 ^ 32 := rfl
      simp only [Lowering.lenV, apply_lt_int, or3_bool, and3_bool, Polars.isTrue_bool, ref_substr_str,
        apply_eq_int]
      by_cases hin : -Text.substrMax ≤ a ∧ a < Text.substrMax
      · have h1 : ¬ a < -Text.substrMax := by omega
        simp only [h1, hin.2, decide_false, decide_true, Bool.not_true, Bool.false_or,
          ]
        by_cases hneg : a < 0
        · simp [hneg, sliceT_eval, ref_substr_str, inRange_of hn hin.1 hin.2, Outcome.Agree]
        · by_cases h0 : a = 0
          · subst h0
            have h01 : -Text.substrMax ≤ (0 : Int) := by rw [hM]; decide
            have h02 : (0 : Int) < Text.substrMax := by rw [hM]; decide
            have h11 : -Text.substrMax ≤ (1 : Int) := by rw [hM]; decide
            have h12 : (1 : Int) < Text.substrMax := by rw [hM]; decide
            simp [sliceT_eval, ref_substr_str, inRange_of hn h01 h02, inRange_of hn' h11 h12,
              Text.substrWrap, substr_zero, Outcome.Agree]
          · have hpos : 1 ≤ a := by omega
            have hs : Profile.polars.bin .dsub (.int a) (.int 1) = .ok (.int (a - 1)) := by
              rw [polars_dsub]; rfl
            have hnn : ¬ a - 1 < 0 := by omega
            have hi : Value.isNum .int (.int a) = true := rfl
            simp [hneg, h0, hs, hnn, hi, sliceT_eval, ref_substr_str, inRange_of hn hin.1 hin.2,
              Outcome.Agree]
      · have hr := not_inRange_of (n := n) hin
        have hor : (decide (a < -Text.substrMax) || !decide (a < Text.substrMax)) = true := by
          by_cases h1 : a < -Text.substrMax
          · simp [h1]
          · have : ¬ a < Text.substrMax := fun h2 => hin ⟨by omega, h2⟩
            simp [h1, this]
        simp [hor, hr, Outcome.Agree]
    · have hy : ∀ a, y ≠ .int a := fun a h => hyi ⟨a, h⟩
      rw [ref_substr_nonint _ _ s hy]
      cases y <;> first | exact absurd rfl (hy _) |
        simp [Lowering.lenV, BinFn.apply, Value.isTrue, and3, or3, Value.isNum, Outcome.Agree,
          Value.numPair]
  · have hx : ∀ s, x ≠ .str s := fun s h => hxs ⟨s, h⟩
    have hl : Lowering.lenV x = .null := by cases x <;> first | exact absurd rfl (hx _) | rfl
    rw [ref_substr_nonstr _ _ hx]
    simp only [hl, sliceT_eval_gen, ref_substr_nonstr _ _ hx, polars_dsub, Bool.not_true, and3_false_l,
      Polars.isTrue_bool, Bool.false_eq_true, ite_false]
    simp only [ite_self]; rfl



/-- The padding count of `substrLeftT` (ruling 286's L1): `1 − a` where the window starts left
of the string and is not empty, `0` on every other row, so `repeat` never gets more than
`k − 1` (Polars computes every branch of a `when` on every row). -/
def padCount (k : Nat) : Expr :=
  .ifThen (.un .not (.bin .lt (.field 1) (.lit (.int 1)))) (.lit (.int 0))
    (.ifThen (.un .not (.bin .lt (.lit (.int (1 - k))) (.field 1))) (.lit (.int 0))
      (.bin .dsub (.lit (.int 1)) (.field 1)))

/-- **`substring` with `negative_start` = `LEFT_OF_BEGINNING`** over Polars's slice (ruling 286's
G3): a positive start is one more than Polars's offset; a window that ends before the string is
empty (L2); a window that starts left of the string pads it with `1 − a` characters and drops
them again, so both slices have a constant length or none. With no length, a start left of the
string keeps all of it. A start that is not an integer gives NULL. -/
def substrLeftT : Option Nat → Expr
  | none =>
    .ifThen substrOut substrRaise
      (.ifThen (.un .not (.bin .lt (.field 1) (.lit (.int 1))))
        (sliceE none (.field 0) (.bin .dsub (.field 1) (.lit (.int 1))))
        (.ifThen (.un (.isNum .int) (.field 1)) (sliceE none (.field 0) (.lit (.int 0))) (.lit .null)))
  | some k =>
    .ifThen substrOut substrRaise
      (.ifThen (.un .not (.bin .lt (.field 1) (.lit (.int 1))))
        (sliceE (some k) (.field 0) (.bin .dsub (.field 1) (.lit (.int 1))))
        (.ifThen (.un .not (.bin .lt (.lit (.int (1 - k))) (.field 1))) (sliceE (some 0) (.field 0) (.field 1))
          (.ifThen (.un (.isNum .int) (.field 1))
            (sliceE none
              (sliceE (some k) (.bin .concat (.bin .strRepeat (.lit (.str "x")) (padCount k)) (.field 0))
                (.lit (.int 0)))
              (padCount k))
            (.lit .null))))

omit [Boxes.Ambient] in
theorem substrLeftT_must (n : Option Nat) : 0 ∈ (substrLeftT n).must ∧ 1 ∈ (substrLeftT n).must := by
  cases n <;> simp [Expr.must, substrLeftT, substrOut, substrRaise, sliceE, padCount]

omit [Boxes.Ambient] in
theorem drop_take_pad {α : Type} (x : α) (l : List α) {c k : Nat} (h : c ≤ k) :
    ((List.replicate c x ++ l).take k).drop c = l.take (k - c) := by
  rw [List.take_append, List.take_of_length_le (by simp; omega)]
  simp

omit [Boxes.Ambient] in
theorem repeat_x (c : Nat) : (Text.repeatStr "x" c).toList = List.replicate c 'x' := by
  rw [Text.repeatStr_eq]
  simp only [Int.toNat_natCast]
  induction c with
  | zero => rfl
  | succ c ih => simp [List.replicate_succ, String.join_cons, ih]

omit [Boxes.Ambient] in
/-- The pad branch's value: dropping the `c` padding characters from the first `k` of the
padded string keeps the first `k − c` characters of `s`. -/
theorem pad_substr (s r : String) {k c : Nat} (hc : c ≤ k) (hr : r.toList = List.replicate c 'x') :
    Text.substr (Text.substr (r ++ s) 1 (some k)) ((c : Int) + 1) none =
      String.ofList (s.toList.take (k - c)) := by
  simp only [Text.substr, String.toList_append, hr]
  have h0 : ((1 : Int) - 1).toNat = 0 := rfl
  have h1 : ((1 : Int) - 1 + (k : Int)).toNat = k := by omega
  have h2 : ((c : Int) + 1 - 1).toNat = c := by omega
  rw [h0, h1, h2]
  simp only [List.drop_zero, Nat.sub_zero, String.toList_ofList]
  rw [drop_take_pad _ _ hc, List.take_of_length_le (by simp; omega)]

omit [Boxes.Ambient] in
/-- The reference's window for a start left of the string: its first `k − c` characters, `c`
being how far the start is left of the first. -/
theorem substr_left (s : String) {k c : Nat} :
    Text.substr s (1 - (c : Int)) (some k) = String.ofList (s.toList.take (k - c)) := by
  simp only [Text.substr]
  have h0 : ((1 : Int) - c - 1).toNat = 0 := by omega
  have h1 : ((1 : Int) - c - 1 + k).toNat = k - c := by omega
  rw [h0, h1]; simp

omit [Boxes.Ambient] in
theorem substr_empty_len (s : String) (b : Int) : Text.substr s b (some 0) = "" := by
  simp [Text.substr]

omit [Boxes.Ambient] in
theorem substr_short (s : String) {a : Int} {k : Nat} (h : a - 1 + k ≤ 0) : Text.substr s a (some k) = "" := by
  simp only [Text.substr]
  have : (a - 1 + (k : Int)).toNat = 0 := by omega
  rw [this]; simp

omit [Boxes.Ambient] in
theorem substr_nonpos_none (s : String) {a : Int} (h : a ≤ 0) : Text.substr s a none = Text.substr s 1 none := by
  simp only [Text.substr]
  have h1 : (a - 1).toNat = 0 := by omega
  have h2 : ((1 : Int) - 1).toNat = 0 := rfl
  rw [h1, h2]

omit [Boxes.Ambient] in
theorem substrWrap_nonneg (s : String) {a : Int} (h : 0 ≤ a) (n : Option Nat) :
    Text.substrWrap s a n = Text.substr s a n := by
  simp [Text.substrWrap, show ¬ a < 0 by omega]

/-- In the pad branch the padding count is `1 − a`. -/
theorem padCount_eval {k : Nat} {a : Int} (h1 : a < 1) (h2 : 1 - (k : Int) < a) (x : Value) :
    (padCount k).evalP Profile.polars [x, .int a] = .ok (.int (1 - a)) := by
  simp only [padCount, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
    Option.getD_some, bind, Except.bind, polars_ltV, polars_not, polars_dsub, apply_lt_int,
    Polars.isTrue_bool, h1, h2, decide_true, Bool.not_true, Bool.false_eq_true, ite_false]
  rfl

theorem substrLeft_agree {n : Option Nat} (hn : LenOk n) (hk : n.all (· ≤ 2 ^ 31) = true) (x y : Value) :
    ((substrLeftT n).evalP Profile.polars [x, y]).Agree (Profile.reference.bin (.substr n false) x y) := by
  have hM : Text.substrMax = 2 ^ 32 := rfl
  have h01 : -Text.substrMax ≤ (0 : Int) := by rw [hM]; decide
  have h02 : (0 : Int) < Text.substrMax := by rw [hM]; decide
  have h11 : -Text.substrMax ≤ (1 : Int) := by rw [hM]; decide
  have h12 : (1 : Int) < Text.substrMax := by rw [hM]; decide
  have hnone : LenOk none := by simp only [LenOk, Text.substrInRange]; rw [hM]; decide
  have hzero : LenOk (some 0) := by simp only [LenOk, Text.substrInRange]; rw [hM]; decide
  by_cases hxs : ∃ s, x = .str s
  · obtain ⟨s, rfl⟩ := hxs
    by_cases hyi : ∃ a, y = .int a
    · obtain ⟨a, rfl⟩ := hyi
      by_cases hin : -Text.substrMax ≤ a ∧ a < Text.substrMax
      · have h1 : ¬ a < -Text.substrMax := by omega
        have hr := inRange_of hn hin.1 hin.2
        cases n with
        | none =>
          simp only [substrLeftT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD,
            List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, bind, Except.bind,
            polars_length, polars_ltV, polars_and3, polars_slice, polars_isNull, polars_not, polars_or,
            Lowering.ref_or, polars_raise, polars_isNum, polars_dsub, Lowering.lenV, apply_lt_int,
            or3_bool, and3_bool, Polars.isTrue_bool, ref_substr_str, h1, hin.2, decide_false,
            decide_true, Bool.not_true, Bool.false_or, Bool.false_eq_true, ite_false]
          by_cases hp : 1 ≤ a
          · have hn1 : ¬ a < 1 := by omega
            have hd : BinFn.apply .dsub (.int a) (.int 1) = .int (a - 1) := rfl
            simp [hn1, hd, sliceT_eval, ref_substr_str, show ¬ a - 1 < 0 by omega, hr,
              substrWrap_nonneg s (show (0 : Int) ≤ a by omega), Outcome.Agree]
          · have hn1 : a < 1 := by omega
            have hi : Value.isNum .int (.int a) = true := rfl
            simp [hn1, hi, sliceT_eval, ref_substr_str, inRange_of hnone h11 h12, hr,
              substrWrap_nonneg s (show (0 : Int) ≤ 1 by omega), substr_nonpos_none s (show a ≤ 0 by omega),
              Outcome.Agree]
        | some k =>
          have hk2 : k ≤ 2 ^ 31 := by simpa using hk
          simp only [substrLeftT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD,
            List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, bind, Except.bind,
            polars_length, polars_ltV, polars_and3, polars_slice, polars_isNull, polars_not, polars_or,
            Lowering.ref_or, polars_raise, polars_isNum, polars_dsub, Lowering.lenV, apply_lt_int,
            or3_bool, and3_bool, Polars.isTrue_bool, ref_substr_str, h1, hin.2, decide_false,
            decide_true, Bool.not_true, Bool.false_or, Bool.false_eq_true, ite_false]
          by_cases hp : 1 ≤ a
          · have hn1 : ¬ a < 1 := by omega
            have hd : BinFn.apply .dsub (.int a) (.int 1) = .int (a - 1) := rfl
            simp [hn1, hd, sliceT_eval, ref_substr_str, show ¬ a - 1 < 0 by omega, hr,
              substrWrap_nonneg s (show (0 : Int) ≤ a by omega), Outcome.Agree]
          · have hn1 : a < 1 := by omega
            by_cases hs : a ≤ 1 - (k : Int)
            · have hlt : ¬ (1 - (k : Int)) < a := by omega
              have hz := inRange_of hzero hin.1 hin.2
              by_cases hneg : a < 0
              · simp [hn1, hlt, hneg, sliceT_eval, ref_substr_str, hz, hr, Text.substrWrap,
                  substr_empty_len, substr_short s (show a - 1 + (k : Int) ≤ 0 by omega), Outcome.Agree]
              · have ha0 : a = 0 := by omega
                subst ha0
                simp [hn1, hlt, sliceT_eval, ref_substr_str, inRange_of hzero h11 h12, hr,
                  Text.substrWrap, substr_empty_len, substr_short s (show (0 : Int) - 1 + (k : Int) ≤ 0 by omega),
                  Outcome.Agree]
            · -- The pad branch: `1 − k < a ≤ 0`, `c = 1 − a` padding characters.
              have hlt : (1 - (k : Int)) < a := by omega
              obtain ⟨c, hc⟩ : ∃ c : Nat, (c : Int) = 1 - a := ⟨(1 - a).toNat, by omega⟩
              have hck : c ≤ k := by omega
              have hi : Value.isNum .int (.int a) = true := rfl
              have hd : BinFn.apply .dsub (.int 1) (.int a) = .int (1 - a) := rfl
              have hfits : Text.repeatFits "x" (1 - a) = true := by
                have hu : "x".utf8ByteSize = 1 := by decide
                simp only [Text.repeatFits, Text.repeatMax, hu, Nat.one_mul]
                rw [← hc, Int.toNat_natCast]
                exact decide_eq_true (by omega)
              have hrep : Profile.polars.bin .strRepeat (.str "x") (.int (1 - a)) =
                  .ok (.str (Text.repeatStr "x" (1 - a))) := by
                show raiseIf (BinFn.issue .strRepeat (.str "x") (.int (1 - a)))
                  (BinFn.apply .strRepeat (.str "x") (.int (1 - a))) = _
                simp [BinFn.issue, BinFn.apply, raiseIf, hfits]
              have hcat (u v : String) : Profile.polars.bin .concat (.str u) (.str v) = .ok (.str (u ++ v)) := rfl
              have hx : (Text.repeatStr "x" (1 - a)).toList = List.replicate c 'x' := by
                rw [← hc]; exact repeat_x c
              have h21 : -Text.substrMax ≤ (c : Int) + 1 := by omega
              have h22 : (c : Int) + 1 < Text.substrMax := by rw [hM]; omega
              have ha : a = 1 - (c : Int) := by omega
              simp [hn1, show ¬ (¬ (1 - (k : Int)) < a) by omega, hi, hrep,
                padCount_eval hn1 hlt,
                hcat, sliceT_eval, ref_substr_str, inRange_of hn h11 h12, hr,
                show ¬ (1 - a < 0) by omega, show 1 - a + 1 = (c : Int) + 1 by omega,
                inRange_of hnone h21 h22, Text.substrWrap, Outcome.Agree]
              simp only [show ¬ ((c : Int) + 1 < 0) by omega, ite_false]
              rw [pad_substr s _ hck hx, ha, substr_left]
      · have hr := not_inRange_of (n := n) hin
        have hor : (decide (a < -Text.substrMax) || !decide (a < Text.substrMax)) = true := by
          by_cases h1 : a < -Text.substrMax
          · simp [h1]
          · have : ¬ a < Text.substrMax := fun h2 => hin ⟨by omega, h2⟩
            simp [h1, this]
        cases n <;>
          simp only [substrLeftT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD,
            List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, bind, Except.bind,
            polars_length, polars_ltV, polars_and3, polars_slice, polars_isNull, polars_not, polars_or,
            Lowering.ref_or, polars_raise, Lowering.lenV, apply_lt_int, or3_bool, and3_bool,
            Polars.isTrue_bool, ref_substr_str] <;>
          simp [hor, hr, Outcome.Agree]
    · have hy : ∀ a, y ≠ .int a := fun a h => hyi ⟨a, h⟩
      rw [ref_substr_nonint _ _ s hy]
      cases n <;>
        simp only [substrLeftT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD,
          List.getElem?_cons_zero, List.getElem?_cons_succ, Option.getD_some, bind, Except.bind,
          polars_length, polars_ltV, polars_and3, polars_slice, polars_isNull, polars_not, polars_or,
          Lowering.ref_or, polars_raise, polars_isNum, Lowering.lenV] <;>
        cases y <;> first | exact absurd rfl (hy _) |
          simp [BinFn.apply, Value.isTrue, and3, or3, Value.isNum, Outcome.Agree, Value.numPair]
  · have hx : ∀ s, x ≠ .str s := fun s h => hxs ⟨s, h⟩
    have hl : Lowering.lenV x = .null := by cases x <;> first | exact absurd rfl (hx _) | rfl
    rw [ref_substr_nonstr _ _ hx]
    cases n <;>
    simp only [substrLeftT, substrOut, substrRaise, sliceE, Expr.evalP, List.getD, List.getElem?_cons_zero,
      List.getElem?_cons_succ, Option.getD_some, bind, Except.bind, polars_length, polars_ltV, polars_and3,
      polars_slice, polars_isNull, polars_not, polars_or, Lowering.ref_or, polars_raise, polars_isNum, hl,
      sliceT_eval_gen, ref_substr_nonstr _ _ hx, polars_dsub, Bool.not_true, and3_false_l,
      Polars.isTrue_bool, Bool.false_eq_true, ite_false]
    · simp only [ite_self]; rfl
    · rename_i k
      have hk2 : k ≤ 2 ^ 31 := by simpa using hk
      by_cases hyi : ∃ a, y = .int a
      · obtain ⟨a, rfl⟩ := hyi
        simp only [apply_lt_int, Polars.isTrue_bool]
        by_cases h1 : a < 1
        · by_cases h2 : 1 - (k : Int) < a
          · obtain ⟨c, hc⟩ : ∃ c : Nat, (c : Int) = 1 - a := ⟨(1 - a).toNat, by omega⟩
            have hfits : Text.repeatFits "x" (1 - a) = true := by
              have hu : "x".utf8ByteSize = 1 := by decide
              simp only [Text.repeatFits, Text.repeatMax, hu, Nat.one_mul]
              rw [← hc, Int.toNat_natCast]
              exact decide_eq_true (by omega)
            have hrep : Profile.polars.bin .strRepeat (.str "x") (.int (1 - a)) =
                .ok (.str (Text.repeatStr "x" (1 - a))) := by
              show raiseIf (BinFn.issue .strRepeat (.str "x") (.int (1 - a)))
                (BinFn.apply .strRepeat (.str "x") (.int (1 - a))) = _
              simp [BinFn.issue, BinFn.apply, raiseIf, hfits]
            have hcat : ∀ u, Profile.polars.bin .concat (.str u) x = .ok .null := fun u => by
              show raiseIf (BinFn.issue .concat (.str u) x) (BinFn.apply .concat (.str u) x) = _
              cases x <;> first | exact absurd rfl (hx _) | rfl
            have hi : Value.isNum .int (.int a) = true := rfl
            simp [h1, h2, hi, padCount_eval h1 h2, hrep, hcat, ref_substr_nonstr,
              Outcome.Agree]
          · simp [h1, h2, Outcome.Agree]
        · simp [h1, Outcome.Agree]
      · have hy : ∀ a, y ≠ .int a := fun a h => hyi ⟨a, h⟩
        cases y <;> first | exact absurd rfl (hy _) |
          simp [BinFn.apply, Value.isTrue, Value.isNum, Value.numPair, Outcome.Agree]


/-- **P1 (ruling 290)**: the templates reach Polars's slice only where the range guard does
not hold, and there the offset is in range, so not `Polars.sliceExcepted`. -/
theorem substr_native_not_excepted {x y : Value}
    (h : ∀ v, substrOut.evalP Profile.polars [x, y] = .ok v → v.isTrue = false) :
    Polars.sliceExcepted x y = false := by
  cases x <;> cases y <;> try rfl
  rename_i s a
  by_cases hin : -Text.substrMax ≤ a ∧ a < Text.substrMax
  · simp [Polars.sliceExcepted, hin.1, hin.2]
  · have hor : (decide (a < -Text.substrMax) || !decide (a < Text.substrMax)) = true := by
      by_cases h1 : a < -Text.substrMax
      · simp [h1]
      · have : ¬ a < Text.substrMax := fun h2 => hin ⟨by omega, h2⟩
        simp [h1, this]
    have hv := h (.bool true) (by
      simp only [substrOut, Expr.evalP, List.getD, List.getElem?_cons_zero, List.getElem?_cons_succ,
        Option.getD_some, bind, Except.bind, polars_length, polars_ltV, polars_and3, polars_isNull,
        polars_not, polars_or, Lowering.ref_or, Lowering.lenV, apply_lt_int, or3_bool, and3_bool, hor]
      rfl)
    simp [] at hv

/-- **Polars's entry for `substring`**, hand-built and partial (ruling 286 B): for
`negative_start` = `WRAP_FROM_END`, `substrWrapT`, and for `LEFT_OF_BEGINNING`,
`substrLeftT`, the pad and slice, each exact. A constant length outside `Text.substrInRange`
(or whose one shorter is, for the wrap's start of 0), or a `LEFT_OF_BEGINNING` length past
`2³¹`, which the padding's `repeat` could not hold (L2), has none, so the lowering refuses the
plan before it runs. -/
def substrEntry (n : Option Nat) : (w : Bool) → Option (BinEntry Profile.polars (.substr n w))
  | true =>
    if h : Text.substrInRange 0 n = true ∧ Text.substrInRange 0 (n.map (· - 1)) = true then
      some (.ofAgree (substrWrapT n) (substrWrapT_must n) (substrWrap_agree h.1 h.2))
    else none
  | false =>
    if h : Text.substrInRange 0 n = true ∧ n.all (· ≤ 2 ^ 31) = true then
      some (.ofAgree (substrLeftT n) (substrLeftT_must n) (substrLeft_agree h.1 h.2))
    else none

-- The entries exist for the lengths a plan writes, and not past the bounds.
#guard letI := Boxes.Ambient.none
  [none, some 0, some 1, some 5, some (2 ^ 31)].all (fun n => (substrEntry n true).isSome && (substrEntry n false).isSome) &&
    (substrEntry (some (2 ^ 31 + 1)) false).isNone && (substrEntry (some (2 ^ 32)) true).isNone

end Polars

end Substrait
