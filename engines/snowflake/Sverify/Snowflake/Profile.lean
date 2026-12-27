import Sverify.Engines.Engine
import Sverify.Spark.Profile
import Sverify.Snowflake.Tables

/-!
# Snowflake's profile

`Profile.snowflake` states what Snowflake computes: a diff against the
reference, `snowflakeBin` and `snowflakeUn`, as Spark's profile is
(`Sverify.Spark.Profile`). It is a sibling of the reference (ruling 346 Q1).

Snowflake differs from the reference where `snowflakeBin` and `snowflakeUn`
return a value; every other function is the reference's.

**True where reached** (ruling 290 P2): at the functions
`Snowflake.trueWhereReached` lists, `Profile.snowflake` keeps the reference's
value, and the lowering never calls Snowflake's own function there
(`Lowering.snowflake_refuses` and its templates).

Every value Snowflake gives where the reference's differs is in the scope of
an option Snowflake's table allows (`Profile.snowflake_withinOk`).
-/

namespace Substrait

/-- The elementary functions `snowflakeUn` gives NaN where the reference
raises. Snowflake differs here. -/
def FMath.snowflakeNan : FMath → Bool
  | .sin | .cos | .tan => true
  | _ => false

/-- An integer result as `NUMBER(38,0)` holds it: the exact value outside 64
bits and within 38 digits, else as the reference. -/
def Snowflake.number38 (x : Int) : Option Outcome :=
  if inI64 x then none else if x.natAbs < 10 ^ 38 then some (.ok (.int x)) else none

/-- **Snowflake's binary functions** on non-NULL arguments where Snowflake
differs from the reference (`none`: as the reference). -/
def snowflakeBin : BinFn → Value → Value → Option Outcome
  | .add, .int a, .int b => Snowflake.number38 (a + b)
  | .sub, .int a, .int b => Snowflake.number38 (a - b)
  | .mul, .int a, .int b => Snowflake.number38 (a * b)
  | .fadd, .float a, .float b => if nanCase .fadd a b then some (.ok (.float FloatCode.nan)) else none
  | .fsub, .float a, .float b => if nanCase .fsub a b then some (.ok (.float FloatCode.nan)) else none
  | .fmul, .float a, .float b => if nanCase .fmul a b then some (.ok (.float FloatCode.nan)) else none
  | .fdiv, .float a, .float b => if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  | .fdivIeee, .float a, .float b => if nanCase .fdiv a b then some (.ok (.float FloatCode.nan)) else none
  | .fatan2, .float a, .float b =>
    if FloatCode.canon a = 0 ∧ FloatCode.canon b ≤ 0 then
      some (.ok (.float (FloatCode.lift₂ Float.atan2 a b)))
    else none
  | .dateAdd, .date a, .int b =>
    if -2 ^ 31 ≤ b ∧ b < 2 ^ 31 then some (.ok (.date (Spark.wrap32 (a + b)))) else none
  | _, _, _ => none

/-- **Snowflake's unary functions** on non-NULL arguments where Snowflake
differs from the reference (`none`: as the reference). -/
def snowflakeUn : UnFn → Value → Option Outcome
  | .neg, .int i => Snowflake.number38 (-i)
  | .fmath f, .float x =>
    if f.apply x = none ∧ f.snowflakeNan = true then some (.ok (.float FloatCode.nan)) else none
  | _, _ => none

/-- **Where `Profile.snowflake` keeps the reference's value though Snowflake
computes another** (ruling 290 P2), each with its id: the lowering never
calls Snowflake's own function there. -/
def Snowflake.trueWhereReached : List (Functions.Ctor × String) :=
  [(.bin .fmod, "sf-ev-014"),
   (.bin (.bit .shl), "sf-ev-023"), (.bin (.bit .shr), "sf-ev-023"),
   (.un .ftoi, "sf-ev-004"), (.un .ftoiOrNull, "sf-ev-004"),
   (.un (.ftod 1 0), "sf-ev-004"), (.un (.dtrunc 1), "sf-ev-057"),
   (.bin .idiv, "sf-ev-020"), (.bin .ipow, "sf-ev-022")]

variable [Boxes.Ambient]

/-- **Snowflake's profile**: what Snowflake computes, as a diff against the
reference (`snowflakeBin`, `snowflakeUn`). -/
def Profile.snowflake : Profile where
  un f v := (snowflakeUn f v).getD (Profile.reference.un f v)
  bin f v w := (snowflakeBin f v w).getD (Profile.reference.bin f v w)

/-! ## Within its table -/

/-- The options at which `Profile.snowflake_withinOk` uses Snowflake's table. -/
def Profile.snowflakeExtras : List (Functions.Ctor × String) :=
  [(.un (.fmath .sin), "on_domain_error"), (.un (.fmath .cos), "on_domain_error"),
   (.un (.fmath .tan), "on_domain_error"),
   (.bin .fadd, "nan_creation"), (.bin .fsub, "nan_creation"), (.bin .fmul, "nan_creation"),
   (.bin .fdiv, "nan_creation"), (.bin .fatan2, "on_domain_error"), (.bin .dateAdd, "date_range")]

omit [Boxes.Ambient] in
theorem Profile.snowflake_extras :
    (Profile.snowflakeExtras.all fun p => extraAtB Profile.snowflake.table p.1 p.2) = true := by
  decide +kernel

/-- **Snowflake's functions are within its table**: each value `snowflakeBin`
and `snowflakeUn` change is the reference's, or in the scope of an option
Snowflake's table allows another behaviour at: a created NaN
(`nan_creation`), a domain error's NaN or IEEE value (`on_domain_error`), or a
date past the reference's range (`date_range`, which the table leaves
uncharacterized). -/
theorem Profile.snowflake_withinOk : Profile.snowflake.WithinOk Profile.snowflake.table := by
  refine ⟨fun f v w h => ?_, fun f v w x h => ?_⟩
  · simp only [Profile.snowflake] at h
    cases hs : snowflakeUn f v with
    | none => rw [hs] at h; exact .inl (raiseIf_ok h)
    | some o =>
      rw [hs] at h
      unfold snowflakeUn at hs
      split at hs
      -- An integer's negation within 38 digits: the reference's exact value.
      case h_1 i =>
        unfold Snowflake.number38 at hs
        split at hs
        · cases hs
        · split at hs
          · cases hs; cases h; exact .inl rfl
          · cases hs
      case h_2 g c =>
        right
        split at hs
        · rename_i hc
          obtain ⟨hn, hg⟩ := hc
          refine callExtra_of_at (o := "on_domain_error") ?_ ?_
          · cases g <;> first
              | exact extraAt_of_all Profile.snowflake_extras (by decide)
              | simp [FMath.snowflakeNan] at hg
          · simp [optionScope, Functions.Ctor.issue, UnFn.issueAll, UnFn.issue, domainIssue, hn]
        · cases hs
      all_goals cases hs
  · simp only [Profile.snowflake] at h
    cases hs : snowflakeBin f v w with
    | none => rw [hs] at h; exact .inl (raiseIf_ok h)
    | some o =>
      rw [hs] at h
      have nanC : ∀ {g : BinFn} {a b : Int}, nanCase g a b = true →
          extraAtB Profile.snowflake.table (.bin g) "nan_creation" = true →
          CallExtra Profile.snowflake.table (.bin g) [.float a, .float b] :=
        fun hn hx => callExtra_of_at hx (by simp [optionScope, hn])
      have dom : ∀ {g : BinFn} {v w : Value}, g.issue v w = some .domain →
          extraAtB Profile.snowflake.table (.bin g) "on_domain_error" = true →
          CallExtra Profile.snowflake.table (.bin g) [v, w] :=
        fun hi hx => callExtra_of_at hx (by
          simp [optionScope, Functions.Ctor.issue, BinFn.issueAll, hi])
      -- `snowflakeBin`'s arms, in order: integer `+ - *`, `+ - * /` of doubles,
      -- IEEE `/`, `atan2`, `dateadd`, the rest.
      unfold snowflakeBin at hs
      split at hs
      -- Integer `+ - *` within 38 digits: the reference's exact value.
      case h_1 | h_2 | h_3 =>
        unfold Snowflake.number38 at hs
        split at hs
        · cases hs
        · split at hs
          · cases hs; cases h; exact .inl rfl
          · cases hs
      case h_4 | h_5 | h_6 | h_7 =>
        split at hs
        · exact .inr (nanC (by assumption) (extraAt_of_all Profile.snowflake_extras (by decide)))
        · cases hs
      case h_8 a b =>
        split at hs
        · rename_i hn
          -- `∞ / ∞`: IEEE division's own NaN.
          have : nanCase .fdivIeee a b = true := by
            simpa only [nanCase] using hn
          cases hs; cases h
          exact .inl (by simp only [BinFn.apply, fdiv_of_nanCase_ieee this])
        · cases hs
      case h_9 a b =>
        split at hs
        · rename_i hz
          exact .inr (dom (by simp [BinFn.issue, domainIssue, atan2?, hz.1, hz.2])
            (extraAt_of_all Profile.snowflake_extras (by decide)))
        · cases hs
      -- `dateadd` differs from the reference here (`snowflakeBin`): the
      -- reference's value inside its date range, `date_range`'s scope past it.
      case h_10 a b =>
        split at hs
        · cases hs; cases h
          by_cases hr : rangeIssue Time.dayMin Time.dayMax a (a + b) = none
          · left
            simp only [rangeIssue] at hr
            split at hr
            · rename_i hbt
              simp only [between, Bool.and_eq_true, decide_eq_true_eq] at hbt
              have h1 : Time.dayMin = -719162 := rfl
              have h2 : Time.dayMax = 2932896 := rfl
              simp only [BinFn.apply]
              rw [Spark.wrap32_of_small (by omega) (by omega)]
            · cases hr
          · right
            refine callExtra_of_at (o := "date_range")
              (extraAt_of_all Profile.snowflake_extras (by decide)) ?_
            simp [optionScope, Functions.Ctor.issue, BinFn.issueAll, BinFn.issue]
            left
            simp only [rangeIssue] at hr ⊢
            split at hr <;> simp_all
        · cases hs
      case h_11 => cases hs

/-- Snowflake's functions: its profile's values where they do not raise.
Where the profile raises, Snowflake's run stops. -/
def Snowflake.impl : Impl := Profile.snowflake.okImpl

theorem Snowflake.impl_within : Snowflake.impl.Within Profile.snowflake.table :=
  Profile.okImpl_within Profile.snowflake_withinOk

end Substrait
