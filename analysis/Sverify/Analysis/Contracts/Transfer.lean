import Sverify.Analysis.Contracts.Lattice

/-!
# Contracts: Transfer

The transfer functions of abstract expression evaluation: rounding, division and
casts, domains, black boxes, double arithmetic and signs, ending in `UnFn.abs`,
`BinFn.abs` and `Expr.abs`. Their soundness is in `Contracts/TransferSound`.

Part of `Sverify.Analysis.Contracts`, which re-exports it. -/

namespace Substrait
variable [Boxes.Ambient]

/-! ## Abstract expression evaluation -/

/-! ### Rounding, division and casts -/

/-- The image of an interval under a monotone map. -/
def Bound.mapMono (g : Int → Int) (b : Bound) : Bound := ⟨b.lo.map g, b.hi.map g⟩

omit [Boxes.Ambient] in
theorem Bound.mem_mapMono {g : Int → Int} (hg : ∀ {x y}, x ≤ y → g x ≤ g y) {b : Bound} {i : Int}
    (h : b.Mem i) : (b.mapMono g).Mem (g i) := by
  obtain ⟨bl, bh⟩ := b
  simp only [Bound.Mem, Bound.mapMono] at *
  constructor
  · intro l hl
    cases bl with
    | none => simp at hl
    | some l' => simp only [Option.map_some, Option.some.injEq] at hl; subst hl; exact hg (h.1 l' rfl)
  · intro u hu
    cases bh with
    | none => simp at hu
    | some u' => simp only [Option.map_some, Option.some.injEq] at hu; subst hu; exact hg (h.2 u' rfl)

/-- Takes numbers of kind `k` only. -/
def NumKind.is (k : NumKind) (k' : NumKind) : Bool := k' == k

/-- A number of kind `kin` by a monotone map to kind `kout` (`FLOOR`, a
date's truncation, ...). -/
def monoAbs (kin kout : NumKind) (g : Int → Int) (a : AVal) : AVal :=
  mapAbs kin.is (fun _ => kout) (·.mapMono g) (fun _ => false) a

/-- `-x` of doubles: the negated interval, or any double where NaN may be in it,
since `-NaN` is the NaN (D31). -/
def fnegBound (b : Bound) : Bound := if b.hi.any (· < FloatCode.nan) then b.neg else Bound.top

/-- A conversion's interval to finite doubles: between the conversions of the
ends, or of `-∞` and `+∞`'s neighbours. -/
def convBound (c : FloatCode.FiniteMonoConv) (b : Bound) : Bound :=
  ⟨some (b.lo.elim (FloatCode.negInf + 1) c.conv), some (b.hi.elim (FloatCode.posInf - 1) c.conv)⟩

/-- A conversion of numbers that `ok` takes to finite doubles, monotone
(`FloatCode.FiniteMonoConv`). -/
def convAbs (ok : NumKind → Bool) (c : FloatCode.FiniteMonoConv) (a : AVal) : AVal :=
  mapAbs ok (fun _ => .float) (convBound c) (fun _ => false) a

/-- `CAST(x AS BIGINT)`'s interval: between the casts of the ends, if both are
finite. -/
def ftoiBound (b : Bound) : Bound :=
  match b with
  | ⟨some lo, some hi⟩ =>
    match FloatCode.toInt? lo, FloatCode.toInt? hi with
    | some x, some y => ⟨some x, some y⟩
    | _, _ => Bound.top
  | _ => Bound.top

/-- May `CAST(x AS BIGINT)` fail on the interval? Unless both ends cast. -/
def ftoiFails : Option Bound → Bool
  | some ⟨some lo, some hi⟩ => (FloatCode.toInt? lo).isNone || (FloatCode.toInt? hi).isNone
  | some _ => true
  | none => false

/-- `CAST(x AS BIGINT)` of a double: between the casts of the ends, if both
are finite; otherwise it may also fail (NULL here). -/
def ftoiAbs (a : AVal) : AVal :=
  mapAbs NumKind.float.is (fun _ => .int) ftoiBound ftoiFails a

/-- `a`, or NULL. -/
def AVal.nullable (a : AVal) : AVal := { a with null := true }

omit [Boxes.Ambient] in
theorem AVal.mem_nullable {a : AVal} : ∀ {v}, a.Mem v → a.nullable.Mem v
  | .null, _ => rfl
  | .int _, h | .float _, h | .date _, h | .ts _, h | .tod _, h | .dec _ _, h
  | .bool true, h | .bool false, h | .str _, h | .list _, h | .struct _, h => h

/-- `CAST(x AS INT)`: the integer itself, or NULL where it may not fit. -/
def narrowAbs (n : Nat) (a : AVal) : AVal :=
  mapAbs NumKind.int.is (fun _ => .int) id
    (fun ob => !ob.all (·.within (-2 ^ (n - 1)) (2 ^ (n - 1) - 1))) a

/-- Can the interval contain 0? -/
def Bound.has0 (b : Bound) : Bool := b.lo.all (· ≤ 0) && b.hi.all (0 ≤ ·)

omit [Boxes.Ambient] in
theorem Bound.ne_zero {b : Bound} {i : Int} (h : b.Mem i) (h0 : b.has0 = false) : i ≠ 0 := by
  obtain ⟨bl, bh⟩ := b
  simp only [Bound.Mem, Bound.has0] at *
  rintro rfl
  cases bl <;> cases bh <;> simp_all <;> omega

/-- May an integer drawn from `a` be 0? -/
def AVal.mayZero (a : AVal) : Bool := a.int.all Bound.has0

/-- `[-A, A]` for `A` the largest absolute value in a finite interval. -/
def Bound.absHull (b : Bound) : Bound :=
  match b.lo, b.hi with
  | some l, some h => let A : Int := max l.natAbs h.natAbs; ⟨some (-A), some A⟩
  | _, _ => Bound.top

omit [Boxes.Ambient] in
theorem Bound.mem_absHull {b : Bound} {i j : Int} (h : b.Mem i) (hj : j.natAbs ≤ i.natAbs) :
    b.absHull.Mem j := by
  obtain ⟨bl, bh⟩ := b
  simp only [Bound.Mem, Bound.absHull] at *
  cases bl <;> cases bh <;> simp_all [Bound.top]
  rename_i l u
  have := h.1; have := h.2
  constructor <;> omega

/-- Between `min(lo, 0)` and `max(hi, 0)`. -/
def Bound.signHull (b : Bound) : Bound := ⟨b.lo.map (min · 0), b.hi.map (max · 0)⟩

/-- Truncating division: monotone for a positive constant divisor (and
antitone for a negative one), between 0 and the dividend for any positive
divisor, and never larger in absolute value than the dividend. -/
def divBound (x y : Bound) : Bound :=
  match y.point with
  | some k =>
    if 0 < k then x.mapMono (·.tdiv k)
    else if k < 0 then (x.mapMono (·.tdiv (-k))).neg
    else x.absHull
  | none => if y.lo.any (1 ≤ ·) then x.signHull else x.absHull

omit [Boxes.Ambient] in
/-- For a positive divisor, `a / b` lies between 0 and `a`. -/
theorem tdiv_between {a b : Int} (hb : 0 < b) : min a 0 ≤ a.tdiv b ∧ a.tdiv b ≤ max a 0 := by
  rcases Int.le_total 0 a with ha | ha
  · have h₁ := Int.tdiv_nonneg ha (Int.le_of_lt hb)
    have h₂ := Int.tdiv_le_self b ha
    omega
  · have h₁ := Int.tdiv_nonneg (a := -a) (by omega) (Int.le_of_lt hb)
    have h₂ := Int.tdiv_le_self b (a := -a) (by omega)
    rw [Int.neg_tdiv] at h₁ h₂
    omega

/-- `roundDivInt?` for a non-zero divisor: a decimal `AVG`'s quotient (#27). -/
def roundDiv (a b : Int) : Int := (roundDivInt? a b).getD 0

omit [Boxes.Ambient] in
theorem nat_roundDiv_le (A B : Nat) (hB : 0 < B) : (2 * A + B) / (2 * B) ≤ A := by
  apply Nat.le_of_lt_succ
  rw [Nat.div_lt_iff_lt_mul (by omega)]
  have h1 : A ≤ A * B := Nat.le_mul_of_pos_right A hB
  have h2 : (A + 1) * (2 * B) = 2 * (A * B) + 2 * B := by
    rw [Nat.add_mul, Nat.one_mul, Nat.mul_left_comm]
  rw [Nat.succ_eq_add_one, h2]; omega

omit [Boxes.Ambient] in
/-- The rounded quotient is no larger than the dividend in absolute value. -/
theorem roundDiv_natAbs_le {a b : Int} (hb : b ≠ 0) : (roundDiv a b).natAbs ≤ a.natAbs := by
  have hq := nat_roundDiv_le a.natAbs b.natAbs (Int.natAbs_pos.mpr hb)
  unfold roundDiv roundDivInt?
  simp only [hb, ↓reduceIte]
  generalize (2 * a.natAbs + b.natAbs) / (2 * b.natAbs) = q at hq ⊢
  dsimp only [Option.getD_some]
  split <;> simp only [Int.natAbs_neg, Int.natAbs_natCast] <;> exact hq

omit [Boxes.Ambient] in
/-- For a positive divisor, the rounded quotient lies between 0 and the
dividend, as `tdiv_between` says of truncation. -/
theorem roundDiv_between {a b : Int} (hb : 0 < b) :
    min a 0 ≤ roundDiv a b ∧ roundDiv a b ≤ max a 0 := by
  have hq := nat_roundDiv_le a.natAbs b.natAbs (Int.natAbs_pos.mpr (by omega))
  have hb0 : b ≠ 0 := by omega
  unfold roundDiv roundDivInt?
  simp only [hb0, ↓reduceIte]
  generalize (2 * a.natAbs + b.natAbs) / (2 * b.natAbs) = q at hq ⊢
  dsimp only [Option.getD_some]
  have hbn : ¬b < 0 := by omega
  have hq' : (q : Int) ≤ a.natAbs := Int.ofNat_le.mpr hq
  split
  · rename_i hs
    have ha : 0 ≤ a := by
      rcases Int.lt_or_le a 0 with h | h
      · exact absurd (hs ▸ h) hbn
      · exact h
    have h1 : (a.natAbs : Int) = a := Int.natAbs_of_nonneg ha
    omega
  · rename_i hs
    have ha : a < 0 := by
      rcases Int.lt_or_le a 0 with h | h
      · exact h
      · exact absurd (propext ⟨fun h' => absurd h' (by omega), fun h' => absurd h' hbn⟩) hs
    have h1 : (a.natAbs : Int) = -a := Int.ofNat_natAbs_of_nonpos (by omega)
    omega

omit [Boxes.Ambient] in
theorem nat_roundDiv_le_of {A N M : Nat} (hN : 0 < N) (h : A ≤ N * M) :
    (2 * A + N) / (2 * N) ≤ M := by
  apply Nat.le_of_lt_succ
  rw [Nat.div_lt_iff_lt_mul (by omega)]
  have e1 : M * (2 * N) = 2 * (N * M) := by rw [Nat.mul_left_comm, Nat.mul_comm M N]
  have e2 : (M + 1) * (2 * N) = M * (2 * N) + 2 * N := Nat.succ_mul M (2 * N)
  show 2 * A + N < (M + 1) * (2 * N)
  omega

omit [Boxes.Ambient] in
theorem nat_le_roundDiv_of {A N M : Nat} (hN : 0 < N) (h : N * M ≤ A) :
    M ≤ (2 * A + N) / (2 * N) := by
  rw [Nat.le_div_iff_mul_le (by omega)]
  have e : M * (2 * N) = 2 * (N * M) := by rw [Nat.mul_left_comm, Nat.mul_comm M N]
  omega

omit [Boxes.Ambient] in
/-- A rounded quotient by a positive divisor stays within integer bounds of
the exact one (a decimal `AVG` within its values, #237). -/
theorem roundDiv_bounds {a n : Int} (hn : 0 < n) :
    (∀ L, n * L ≤ a → L ≤ roundDiv a n) ∧ (∀ H, a ≤ n * H → roundDiv a n ≤ H) := by
  have hn0 : n ≠ 0 := by omega
  have hN : 0 < n.natAbs := Int.natAbs_pos.mpr hn0
  have hnN : (n.natAbs : Int) = n := Int.natAbs_of_nonneg (by omega)
  unfold roundDiv roundDivInt?
  simp only [hn0, ↓reduceIte, Option.getD_some]
  have hbn : ¬n < 0 := by omega
  by_cases ha : a < 0
  · have hs : ¬((a < 0) = (n < 0)) := by simp [ha, hbn]
    simp only [hs, ↓reduceIte]
    have haN : (a.natAbs : Int) = -a := Int.ofNat_natAbs_of_nonpos (by omega)
    constructor
    · intro L hL
      -- `|a| ≤ n · (-L)`
      have hL' : 0 ≤ -L := by
        rcases Int.lt_or_le L 0 with h | h
        · omega
        · have : 0 ≤ n * L := Int.mul_nonneg (by omega) h; omega
      have hm : a.natAbs ≤ n.natAbs * (-L).toNat := by
        have : (a.natAbs : Int) ≤ (n.natAbs : Int) * ((-L).toNat : Int) := by
          rw [Int.toNat_of_nonneg hL', hnN, haN, Int.mul_neg]; omega
        exact_mod_cast this
      have := nat_roundDiv_le_of hN hm
      have : (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) ≤ (-L).toNat :=
        by exact_mod_cast this
      rw [Int.toNat_of_nonneg hL'] at this; omega
    · intro H hH
      have hq : (0 : Int) ≤ (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) :=
        Int.natCast_nonneg _
      rcases Int.lt_or_le H 0 with hH0 | hH0
      · have hm : n.natAbs * (-H).toNat ≤ a.natAbs := by
          have : (n.natAbs : Int) * ((-H).toNat : Int) ≤ (a.natAbs : Int) := by
            rw [Int.toNat_of_nonneg (by omega), hnN, haN, Int.mul_neg]; omega
          exact_mod_cast this
        have := nat_le_roundDiv_of hN hm
        have : ((-H).toNat : Int) ≤ (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) :=
          by exact_mod_cast this
        rw [Int.toNat_of_nonneg (by omega)] at this; omega
      · omega
  · have hs : (a < 0) = (n < 0) := by simp [ha, hbn]
    simp only [hs, ↓reduceIte]
    have haN : (a.natAbs : Int) = a := Int.natAbs_of_nonneg (by omega)
    constructor
    · intro L hL
      rcases Int.lt_or_le L 0 with hL0 | hL0
      · have : (0 : Int) ≤ (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) :=
          Int.natCast_nonneg _
        omega
      · have hm : n.natAbs * L.toNat ≤ a.natAbs := by
          have : (n.natAbs : Int) * (L.toNat : Int) ≤ (a.natAbs : Int) := by
            rw [Int.toNat_of_nonneg hL0, hnN, haN]; exact hL
          exact_mod_cast this
        have := nat_le_roundDiv_of hN hm
        have : (L.toNat : Int) ≤ (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) :=
          by exact_mod_cast this
        rw [Int.toNat_of_nonneg hL0] at this; exact this
    · intro H hH
      have hH0 : 0 ≤ H := by
        rcases Int.lt_or_le H 0 with h | h
        · have : n * H < 0 := Int.mul_neg_of_pos_of_neg hn h; omega
        · exact h
      have hm : a.natAbs ≤ n.natAbs * H.toNat := by
        have : (a.natAbs : Int) ≤ (n.natAbs : Int) * (H.toNat : Int) := by
          rw [Int.toNat_of_nonneg hH0, hnN, haN]; exact hH
        exact_mod_cast this
      have := nat_roundDiv_le_of hN hm
      have : (((2 * a.natAbs + n.natAbs) / (2 * n.natAbs) : Nat) : Int) ≤ (H.toNat : Int) :=
        by exact_mod_cast this
      rw [Int.toNat_of_nonneg hH0] at this; exact this

/-- Decimal division (`AVG`): between 0 and the dividend for a divisor that is
not negative (a zero divisor gives NULL), no larger than it in absolute value
otherwise. -/
def ddivBound (x y : Bound) : Bound :=
  if y.lo.any (0 ≤ ·) then x.signHull else x.absHull

/-- The remainder is smaller in absolute value than the divisor, and not
negative for a non-negative dividend. -/
def modBound (x y : Bound) : Bound :=
  let nonneg := x.lo.any (0 ≤ ·)
  match y.lo, y.hi with
  | some l, some h =>
    let M : Int := max l.natAbs h.natAbs - 1
    ⟨some (if nonneg then 0 else -M), some M⟩
  | _, _ => if nonneg then ⟨some 0, none⟩ else Bound.top

/-- May an integer drawn from the interval be 0? -/
def mayZero (ob : Option Bound) : Bool := ob.all Bound.has0

/-- Division and remainder of numbers of kinds `tbl` takes: NULL for a NULL
operand, and (here) for a zero divisor, where DataFusion fails. -/
def divAbs (tbl : NumKind → NumKind → Option NumKind) (bound : Bound → Bound → Bound)
    (a b : AVal) : AVal :=
  mapAbs₂ tbl bound (fun _ y => mayZero y) a b

/-- Integer powers: `x²` is not negative; the exponent must be in `[0, 64]`
for a result. -/
def powBound (_ y : Bound) : Bound := if y.point == some 2 then ⟨some 0, none⟩ else Bound.top

/-- May the exponent be outside `[0, 64]`? -/
def powFails : Option Bound → Bool
  | some ⟨some l, some h⟩ => !(decide (0 ≤ l) && decide (h ≤ 64))
  | _ => true

def powAbs (a b : AVal) : AVal :=
  mapAbs₂ intsOnly powBound (fun _ y => powFails y) a b

/-- May be something other than a (non-NULL) string. -/
def AVal.nonStr (a : AVal) : Bool := a.null || a.int.isSome || a.tt || a.ff || a.nested

/-- The interval `[lo, ∞)`. -/
def Bound.ge (lo : Int) : Bound := ⟨some lo, none⟩

/-- `b` cut down to `[lo, hi]`. -/
def Bound.clamp (lo hi : Int) (b : Bound) : Bound :=
  ⟨some (max lo (b.lo.getD lo)), some (min hi (b.hi.getD hi))⟩

omit [Boxes.Ambient] in
theorem Bound.mem_clamp {lo hi i : Int} {b : Bound} (h : b.Mem i) (hl : lo ≤ i) (hh : i ≤ hi) :
    (b.clamp lo hi).Mem i := by
  obtain ⟨bl, bh⟩ := b
  simp only [Bound.Mem, Bound.clamp] at *
  constructor
  · intro l hl'; simp only [Option.some.injEq] at hl'; subst hl'
    cases bl with
    | none => simpa using hl
    | some x => have := h.1 x rfl; simp only [Option.getD_some]; omega
  · intro u hu; simp only [Option.some.injEq] at hu; subst hu
    cases bh with
    | none => simpa using hh
    | some x => have := h.2 x rfl; simp only [Option.getD_some]; omega

/-- `date_part`: a fixed range, or for the year, the years of the ends of the
reference's timestamps (D32). -/
def partBound (p : Time.DatePart) (b : Bound) : Bound :=
  match p.range with
  | some (lo, hi) => ⟨some lo, some hi⟩
  | none => (b.clamp Time.tsMin Time.tsMax).mapMono (Time.partOf .year)

/-- `date_part` of a timestamp or a time of day: NULL outside the reference's
timestamps (D32), where it raises. -/
def datePartAbs (p : Time.DatePart) (a : AVal) : AVal :=
  mapAbs tsOrTod (fun _ => .int) (partBound p)
    (fun ob => !ob.all (·.within Time.tsMin Time.tsMax)) a

/-! ## Domains

The elementary functions, `atan2`, `logb` and the shifts are `NULL` (an
error, `Issue.domain`) outside their domains (`core/Sverify/Core/Numeric.lean`).
Their results are "some double" or "some integer", or `NULL` where an
argument may be outside the domain. -/

/-- Is every double `a` describes in `f`'s domain? -/
def FMath.safe (f : FMath) (a : AVal) : Bool :=
  a.int.all fun b => f.lo?.all b.allGe && f.hi?.all b.allLe

/-- Is every pair of arguments the intervals describe in the function's
domain? -/
def BinFn.domainSafe : BinFn → Option Bound → Option Bound → Bool
  -- `atan2(y, x)` raises where `y` is a zero and `x ≤ 0` (D76).
  | .fatan2, x, y => x.all (!·.has0) || y.all (·.lo.any (0 < ·))
  -- `logb(x, b)` raises unless `x` and `b` are positive, `b` is not 1 and
  -- not both are `+∞` (`logb?`, #4441 W3).
  | .flogb, x, y => x.all (·.allGe 1) && y.all (fun y =>
      y.allGe 1 && (y.allGe (FloatCode.one + 1) || y.allLe (FloatCode.one - 1))) &&
      (x.all (·.allLe (FloatCode.posInf - 1)) || y.all (·.allLe (FloatCode.posInf - 1)))
  | .bit op, _, y => !op.isShift || y.all fun y => y.allGe 0 && y.allLe 63
  | _, _, _ => true

/-- Some number of the table's kind, or `NULL` unless the arguments are in
`f`'s domain. -/
def partialAbs₂ (tbl : NumKind → NumKind → Option NumKind) (f : BinFn) (a b : AVal) : AVal :=
  mapAbs₂ tbl (fun _ _ => Bound.top) (fun x y => !BinFn.domainSafe f x y) a b

/-- The unscaled integers of `p` digits. -/
def Bound.digits (p : Nat) : Bound := ⟨some (1 - 10 ^ p), some (10 ^ p - 1)⟩

omit [Boxes.Ambient] in
theorem Bound.mem_digits {p : Nat} {i : Int} (h : i.natAbs < 10 ^ p) : (Bound.digits p).Mem i := by
  have h' : (i.natAbs : Int) < (10 : Int) ^ p := by exact_mod_cast h
  exact ⟨fun z hz => by cases hz; omega, fun z hz => by cases hz; omega⟩

/-- `CAST(x AS DECIMAL(p, s))`'s interval: between the casts of the double's
bounds, where both have a decimal (`FloatCode.toDecimal?_between`, #223), else any of `p` digits
(`FloatCode.toDecimal?_lt`). -/
def ftodBound (p s : Nat) (b : Bound) : Bound :=
  match b with
  | ⟨some l, some h⟩ =>
    match FloatCode.toDecimal? l p s, FloatCode.toDecimal? h p s with
    | some x, some y => ⟨some x, some y⟩
    | _, _ => Bound.digits p
  | _ => Bound.digits p

/-- May `CAST(x AS DECIMAL(p, s))` fail on the interval? Unless both ends cast. -/
def ftodFails (p s : Nat) : Option Bound → Bool
  | some ⟨some l, some h⟩ =>
    (FloatCode.toDecimal? l p s).isNone || (FloatCode.toDecimal? h p s).isNone
  | some _ => true
  | none => false

def ftodAbs (p s : Nat) (a : AVal) : AVal :=
  mapAbs NumKind.float.is (fun _ => .int) (ftodBound p s) (ftodFails p s) a

/-! ## Black boxes (#325)

What a black box's row declares of its result (`core/Sverify/Core/BlackBox.lean`):
its type, and its laws, which hold of the model by construction
(`BlackBox.Scalar.call_ok`). -/

def BlackBox.Law.bound : BlackBox.Law → Bound
  | .atLeast k => ⟨some k, none⟩
  | .atMost k => ⟨none, some k⟩
  | .nonNull => Bound.top

/-- The numbers' kind of a black box's result type, where it has one. -/
def BlackBox.Ty.numKind : BlackBox.Ty → Option NumKind
  | .int => some .int
  | .double => some .float
  | .date => some .date
  | .timestamp => some .ts
  | _ => none

/-- The elements of a black box's list result type, where it is one. -/
def BlackBox.Ty.elemAbs : BlackBox.Ty → Option AVal
  | .doubles => some (.num true Bound.top .float)
  | .ints => some (.num true Bound.top .int)
  | .strs => some { null := true, str := true }
  | _ => none

/-- The results of type `result` that keep `laws`, where no argument is NULL
(`set`) or some may be. -/
def BlackBox.lawsAbs (result : BlackBox.Ty) (laws : List BlackBox.Law) (set : Bool) : AVal :=
  let any := result == .any
  { null := !(set && laws.contains .nonNull),
    int := if result == .int || result == .double || result == .date || result == .timestamp ||
        result == .atom || any then
      some (laws.foldr (fun l b => l.bound.meet b) Bound.top)
    else none,
    tt := result == .bool || result == .atom || any, ff := result == .bool || result == .atom || any,
    str := result == .str || result == .atom || any, nk := result.numKind,
    list := result.elemAbs.isSome || any, elems := result.elemAbs, struct := any }

omit [Boxes.Ambient] in
theorem BlackBox.lawsBound_mem {set : Bool} {k : NumKind} {i : Int} :
    ∀ {laws : List BlackBox.Law}, (laws.all fun l => l.holds set (k.val i)) = true →
      (laws.foldr (fun l b => l.bound.meet b) Bound.top).Mem (k.norm i)
  | [], _ => Bound.mem_top _
  | l :: ls, h => by
    simp only [List.all_cons, Bool.and_eq_true] at h
    refine Bound.mem_meet ?_ (lawsBound_mem h.2)
    cases l <;> cases k <;> simp_all [BlackBox.Law.holds, BlackBox.Law.bound, Bound.Mem, Bound.top,
      NumKind.val, NumKind.norm]

omit [Boxes.Ambient] in
theorem BlackBox.lawsAbs_mem {result : BlackBox.Ty} {laws : List BlackBox.Law} {set : Bool}
    {v : Value} (h : BlackBox.ok result laws set v = true) :
    (BlackBox.lawsAbs result laws set).Mem v := by
  simp only [BlackBox.ok, Bool.and_eq_true] at h
  obtain ⟨ht, hl⟩ := h
  match v with
  | .null =>
    simp only [AVal.Mem, AVal.MemR, BlackBox.lawsAbs, Bool.not_eq_true', Bool.and_eq_false_iff]
    cases set
    · simp
    · right
      simp only [List.all_eq_true] at hl
      cases hc : laws.contains .nonNull
      · rfl
      · have := hl .nonNull (by simpa using hc)
        simp [BlackBox.Law.holds] at this
  | .int i | .float i | .date i | .ts i | .tod i | .dec _ i =>
    first
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .int) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .float) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .date) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .ts) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .tod) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
      | exact ⟨_, by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has],
          lawsBound_mem (k := .dec _) hl,
          by cases result <;> simp_all [BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.numKind]⟩
  | .bool true | .bool false | .str _ =>
    cases result <;> simp_all [AVal.Mem, BlackBox.lawsAbs, BlackBox.Ty.has]
  | .struct _ =>
    cases result <;> simp_all [AVal.Mem, BlackBox.lawsAbs, BlackBox.Ty.has]
  | .list vs =>
    cases result <;> simp_all [AVal.Mem, BlackBox.lawsAbs, BlackBox.Ty.has, BlackBox.Ty.elemAbs,
      AVal.memAll_iff, Bound.mem_top]
    all_goals
      intro v hv
      have := (by first | exact ht v hv | exact ht.1 v hv : _)
      cases v <;> simp_all [BlackBox.intOrNull, BlackBox.floatOrNull, BlackBox.strOrNull, AVal.num,
        AVal.MemNum, Bound.mem_top]

/-- A scalar black box's result, where no argument is NULL (`set`) or some may be. -/
def BlackBox.scalarAbs (name : String) (set : Bool) : AVal :=
  match Boxes.Ambient.boxes.scalar? name with
  | some f => BlackBox.lawsAbs f.result f.laws set
  | none => { null := true }

theorem BlackBox.scalarAbs_mem {name : String} {vs : List Value} {set : Bool}
    (hs : set = true → vs.contains .null = false) :
    (BlackBox.scalarAbs name set).Mem (BlackBox.callScalar Boxes.Ambient.boxes name vs) := by
  unfold BlackBox.scalarAbs BlackBox.callScalar
  cases h : Boxes.Ambient.boxes.scalar? name with
  | none => rfl
  | some f =>
    apply BlackBox.lawsAbs_mem
    have hok := BlackBox.Scalar.call_ok_of_wf Boxes.Ambient.wf (BlackBox.scalar?_mem h) vs
    cases set
    · cases hc : vs.contains .null
      · rw [hc] at hok; exact BlackBox.ok_of_set hok false
      · rw [hc] at hok; exact hok
    · rw [hs rfl] at hok; exact hok

/-- An aggregate black box's result: over values (`valued`), or maybe over none. -/
def BlackBox.aggAbs (name : String) (valued : Bool) : AVal :=
  match Boxes.Ambient.boxes.aggregate? name with
  | some f => (BlackBox.lawsAbs f.result f.laws true).join
      (if valued then AVal.bot else AVal.ofValue f.empty)
  | none => { null := true }

theorem BlackBox.aggAbs_mem {name : String} {vs : List Value} {valued : Bool}
    (hv : valued = true → vs ≠ []) :
    (BlackBox.aggAbs name valued).Mem (BlackBox.callAgg Boxes.Ambient.boxes name vs) := by
  unfold BlackBox.aggAbs BlackBox.callAgg
  cases h : Boxes.Ambient.boxes.aggregate? name with
  | none => rfl
  | some f =>
    cases vs with
    | nil =>
      apply AVal.mem_join_right
      cases valued
      · exact AVal.mem_ofValue _
      · exact absurd rfl (hv rfl)
    | cons v vs =>
      exact AVal.mem_join_left (BlackBox.lawsAbs_mem
        (BlackBox.Aggregate.call_ok_of_wf Boxes.Ambient.wf (BlackBox.aggregate?_mem h)
          (List.cons_ne_nil _ _)))

/-- The interval of a double function's result where `safe` says the
argument is in its domain: some double. -/
def FMath.safeB (f : FMath) (ob : Option Bound) : Bool :=
  ob.all fun b => f.lo?.all b.allGe && f.hi?.all b.allLe

/-! ### Lists and structs (#925) -/

/-- Field `i` of a struct in `a`: in its description, `NULL` where the
struct may be `NULL` or another value, or lack the field. -/
def AVal.fieldAbs (i : Nat) (a : AVal) : AVal :=
  let f := match a.fields with
    | some fs => fs.getD i { null := true }
    | none => AVal.top
  if a.nonStruct then f.nullable else f

/-- Is element `off` of every list of a length in `card` in range? -/
def Bound.hasElem (off : Int) (card : Bound) : Bool :=
  card.allGe (if off < 0 then -off else off + 1)

/-- Element `off` of a list in `a`: one of its elements, `NULL` where the
list may be `NULL` or another value, or too short. -/
def AVal.elementAbs (off : Int) (a : AVal) : AVal :=
  if a.nonList || !a.card.hasElem off then a.elemsOf.nullable else a.elemsOf

/-- What the elements of a list in `a` may be; nothing where `a` has no list. -/
def AVal.items (a : AVal) : AVal := if a.list then a.elemsOf else AVal.bot

/-- `list_prepend(x, l)`: `x` or an element of `l`, and at least one; `NULL` where `l` is
neither a list nor `NULL`, which counts as an empty one (#812). -/
def AVal.prependAbs (x l : AVal) : AVal :=
  { null := { l with null := false }.nonList, list := true, elems := some (x.join l.items),
    card := .ge 1 }

/-- `list_concat(l, m)`: elements of either, by `prependAbs`'s rule for `NULL`. -/
def AVal.concatAbs (l m : AVal) : AVal :=
  { null := { l with null := false }.nonList || { m with null := false }.nonList, list := true,
    elems := some (l.items.join m.items) }

/-- A list's length or a position in it, capped as the core caps it (`Text.listCapped`), where the
uncapped number is in `b`. -/
def Bound.capLen (b : Bound) : Bound :=
  (b.mapMono Text.listCapped).meet ⟨none, some Text.listCap⟩

/-- `cardinality` of a list in `a`: its length, `NULL` where it may be `NULL`
or another value. -/
def AVal.cardAbs (a : AVal) : AVal :=
  { null := a.nonList, int := some (a.card.meet (.ge 0)).capLen, nk := some .int }

/-- `list_position` in a list in `a`: from 1 to the list's length, or `NULL` where nothing is
found (#5484). -/
def AVal.positionAbs (a : AVal) : AVal :=
  { null := true, int := if a.list then some (Bound.capLen ⟨some 1, a.card.hi⟩) else none, nk := some .int }

/-- `flatten` of a list of lists in `a`: a list of the inner lists' elements. -/
def AVal.flattenAbs (a : AVal) : AVal := { null := a.nonList, list := a.list,
                                           elems := a.elemsOf.elems }

def UnFn.abs : UnFn → AVal → AVal
  | .not, a => { null := a.nonBool, tt := a.ff, ff := a.tt }
  | .isNull, a => { tt := a.null, ff := a.int.isSome || a.tt || a.ff || a.str || a.nested }
  | .neg, a => mapAbs NumKind.int.is (fun _ => .int) Bound.neg (fun _ => false) a
  -- Double negation is code negation too (zero is `0`).
  | .fneg, a => mapAbs NumKind.float.is (fun _ => .float) fnegBound (fun _ => false) a
  -- Float results: some double (any code), or NULL.
  | .itof, a => convAbs NumKind.int.is FloatCode.intConv a
  | .froundTo _, a => mapAbs NumKind.float.is (fun _ => .float) (fun _ => Bound.top) (fun _ => false) a
  | .ffloor, a => monoAbs .float .float FloatCode.floor a
  | .fceil, a => monoAbs .float .float FloatCode.ceil a
  | .fround, a => monoAbs .float .float FloatCode.round a
  | .froundEven, a => monoAbs .float .float FloatCode.roundEven a
  | .ftoi, a => ftoiAbs a
  | .narrow n, a => narrowAbs n a
  -- `ftoi`'s value, or NULL where the cast fails (#58).
  | .ftoiOrNull, a => mapAbs NumKind.float.is (fun _ => .int) ftoiBound (fun _ => true) a
  | .narrowOrNull n, a => narrowAbs n a
  | .wrap _, a => a
  | .decimal _ s, a | .dkind _ s, a => mapAbs intOrDec (fun _ => .dec s) id (fun _ => false) a
  -- Truncation and rounding are monotone, so the interval maps through them
  -- (#1876): a decimal cast back to an integer keeps its operand's bound.
  | .dround k, a => mapAbs intOrDec (fun _ => .int) (·.mapMono (roundDiv10 k)) (fun _ => false) a
  | .dtrunc k, a =>
      mapAbs intOrDec (fun _ => .int) (·.mapMono (·.tdiv (10 ^ k))) (fun _ => false) a
  | .dtof s, a => convAbs intOrDec (FloatCode.decConv s) a
  | .ftod p s, a => ftodAbs p s a
  | .itos, a => { null := a.nonNum .int, str := a.int.isSome }
  | .dtext, a | .dtextFull, a => { null := a.nonNumP isDec, str := a.int.isSome }
  | .dwiden, a => a
  | .widen, a => a
  | .atUtc _, a => a
  | .upper, a | .lower, a | .reverse, a | .replace _ _, a | .regexExtract _ _, a
  | .regexReplace _ _ _, a | .md5, a | .sha256, a =>
    { null := a.nonStr, str := a.str }
  -- Below `Text.sizeCap`, by the size hypothesis for strings.
  | .length, a | .ascii, a =>
    { null := a.nonStr, int := if a.str then some ⟨some 0, some Text.sizeCap⟩ else none,
      nk := some .int }
  -- `NULL` when the pattern does not match.
  | .regexMatch _, a =>
    { null := true, int := if a.str then some (.ge 1) else none, nk := some .int }
  | .datePart p, a => datePartAbs p a
  | .dateTrunc u, a => mapAbs tsOrTod id (·.mapMono (Time.trunc u)) (fun _ => false) a
  | .toDate, a => monoAbs .ts .date Time.days a
  | .dayPart p, a => mapAbs NumKind.date.is (fun _ => .int)
      (fun b => partBound p (b.mapMono (· * Time.usPerDay)))
      (fun ob => !ob.all fun b => (b.mapMono (· * Time.usPerDay)).within Time.tsMin Time.tsMax) a
  | .dayTrunc u, a => monoAbs .date .date (Time.truncDay u) a
  | .addMonths m false, a => monoAbs .date .date (Time.addMonths m) a
  | .addMonths _ true, a => mapAbs NumKind.ts.is (fun _ => .ts) (fun _ => Bound.top) (fun _ => false) a
  | .timeOfDay, a =>
      mapAbs tsOrTod (fun _ => .tod) (fun _ => ⟨some 0, some (Time.usPerDay - 1)⟩) (fun _ => false) a
  | .asTime, a => monoAbs .int .ts id a
  | .dateTime, a => monoAbs .date .ts (· * Time.usPerDay) a
  | .epochUs, a => monoAbs .ts .int id a
  | .strftime _, a => { null := a.nonNum .ts, str := a.int.isSome }
  | .bucket k o, a => monoAbs .ts .ts (Time.bucket k o) a
  | .fmath f, a => mapAbs NumKind.float.is (fun _ => .float) (fun _ => Bound.top)
      (fun ob => !f.safeB ob) a
  | .structField i, a => a.fieldAbs i
  | .listElement off, a => a.elementAbs off
  | .flatten, a => a.flattenAbs
  -- D52: a source mark is the identity.
  | .approx _, a => a
  | .cardinality, a => a.cardAbs
  | .raise _, _ => { null := true }
  | .isNum _, _ => { tt := true, ff := true }
  | .fit _ _, _ => AVal.top
  | .bbox n, a => BlackBox.scalarAbs n !a.null

-- A decimal of scale 2 in [-123.45, 123.45] truncates to [-123, 123] and rounds
-- to [-123, 123] (half away from zero), where the integer was unbounded (#1876).
#guard letI := Boxes.Ambient.none
  (UnFn.abs (.dtrunc 2) { int := some ⟨some (-12345), some 12345⟩, nk := some (.dec 2) }).int ==
    some ⟨some (-123), some 123⟩
#guard letI := Boxes.Ambient.none
  (UnFn.abs (.dround 2) { int := some ⟨some (-12350), some 12349⟩, nk := some (.dec 2) }).int ==
    some ⟨some (-124), some 123⟩

/-- Arithmetic of numbers of kinds `tbl` takes, by `op` on the intervals. -/
def arith (tbl : NumKind → NumKind → Option NumKind) (op : Bound → Bound → Bound) (a b : AVal) :
    AVal :=
  mapAbs₂ tbl op (fun _ _ => false) a b

/-- `+`'s kinds: an interval (an integer) moves a timestamp, a date or a time
of day. -/
def addNK : NumKind → NumKind → Option NumKind
  | .int, .int => some .int
  | .ts, .int | .int, .ts => some .ts
  | .tod, .int | .int, .tod => some .tod
  | .date, .int | .int, .date => some .date
  | _, _ => none

/-- `-`'s kinds: as `+`'s, and two timestamps, dates or times of day differ by
an integer. -/
def subNK : NumKind → NumKind → Option NumKind
  | .int, .int => some .int
  | .ts, .int => some .ts
  | .tod, .int => some .tod
  | .date, .int => some .date
  | .ts, .ts | .tod, .tod | .date, .date => some .int
  | _, _ => none

/-- The decimal operations' kinds: integers or decimals, to an unscaled integer. -/
def decNK : NumKind → NumKind → Option NumKind
  | .int, .int | .int, .dec _ | .dec _, .int | .dec _, .dec _ => some .int
  | _, _ => none

def dateAddNK : NumKind → NumKind → Option NumKind
  | .date, .int => some .date
  | _, _ => none

def dateDiffNK : NumKind → NumKind → Option NumKind
  | .date, .date => some .int
  | _, _ => none

/-- `%`'s kinds: integers, and a time of day modulo a day. -/
def modNK : NumKind → NumKind → Option NumKind
  | .int, .int => some .int
  | .tod, .int => some .tod
  | _, _ => none

/-- Are the numbers of `a` and `b` of one known kind, so that they compare? -/
def sameNk (a b : AVal) : Bool :=
  match a.nk, b.nk with
  | some x, some y => x == y
  | _, _ => false

/-- Can some `i ∈ x` be below some `j ∈ y`? -/
def canLt (x y : Bound) : Bool :=
  match x.lo, y.hi with | some l, some h => decide (l < h) | _, _ => true

/-- Can some `i ∈ x` be at least some `j ∈ y`? -/
def canGe (x y : Bound) : Bool :=
  match x.hi, y.lo with | some h, some l => decide (l ≤ h) | _, _ => true

/-- Can some `i ∈ x` equal some `j ∈ y`? (Do the intervals overlap?) -/
def canEq (x y : Bound) : Bool := canGe x y && canGe y x

/-- Can some `i ∈ x` differ from some `j ∈ y`? Not when both are the same point. -/
def canNe (x y : Bound) : Bool :=
  match x.point, y.point with | some k, some k' => decide (k ≠ k') | _, _ => true

/-- Can two integers drawn from `a` and `b` be equal? -/
def intEq (a b : AVal) : Bool :=
  match a.int, b.int with | some x, some y => canEq x y | _, _ => false

/-- Can two integers drawn from `a` and `b` differ? -/
def intNe (a b : AVal) : Bool :=
  match a.int, b.int with | some x, some y => canNe x y | _, _ => false

/-- `GREATEST`/`LEAST` (`Value.pick`) of values in `a` and `b`: `NULL` only if
both are; an integer in `both` of two integers, else one side's integer where
the other is `NULL` or not an integer (the comparison is then FALSE and the
first value stays, or the `NULL` is skipped); a boolean or string from either. -/
def pickAbs (both : Bound → Bound → Bound) (a b : AVal) : AVal :=
  -- Numbers of different kinds do not compare, so the first stays.
  let pair : Option Bound := match a.int, b.int with
    | some x, some y => some (if sameNk a b then both x y else x.join y)
    | _, _ => none
  let ints := joinInt (if b.nonInt then a.int else none) (joinInt (if a.null then b.int else none) pair)
  { a.join b with null := a.null && b.null, int := ints, nk := joinNk a b }

/-! ### Double arithmetic (#582)

A double `+`, `-`, `*` of finite doubles is bounded from its inputs' bounds by
the exact result's ends, rounded as the operation rounds (`FloatCode.fadd_fin`,
`fmul_fin`, `ofExact_mono`, D31, `FloatArith.lean`); a `/` by one divisor the
same, and otherwise by `div_scaled`: the exact quotient's interval widened by
its rounding, then back to codes. Where an input may be infinite or NaN, or
has only one end, the bound is `top`. -/

/-- The scaled ends of a bound of finite doubles' codes. -/
def finEnds (x : Bound) : Option (Int × Int) :=
  match x.lo, x.hi with
  | some l, some h =>
    if FloatCode.negInf < l ∧ h < FloatCode.posInf then some (FloatCode.scaled l, FloatCode.scaled h)
    else none
  | _, _ => none

/-- The lower end of a bound, where it is a finite double. -/
def Bound.loFin (x : Bound) : Option Int :=
  match x.lo with
  | some l => if FloatCode.negInf < l ∧ l < FloatCode.posInf then some l else none
  | none => none

/-- The lower end of a bound, where it is a finite double at least `0`. -/
def Bound.loNonneg (x : Bound) : Option Int :=
  match x.lo with
  | some l => if 0 ≤ l ∧ l < FloatCode.posInf then some l else none
  | none => none

/-- The codes whose scaled value is in `[l, h]`. -/
def codeBound (l h : Int) : Bound := ⟨some (FloatCode.codeLo l), some (FloatCode.codeHi h)⟩

/-- The largest magnitude in `[l, h]`. -/
def endsMag (l h : Int) : Nat := max l.natAbs h.natAbs

/-- `x + y` (`sub`: `x - y`) of doubles: the exact result's ends, rounded as the
sum is (`FloatCode.ofExact`). Rounding is monotone (`ofExact_mono`), so the
rounded ends bound the rounded result, with no widening. -/
def faddBound (sub : Bool) (x y : Bound) : Bound :=
  match finEnds x, finEnds y with
  | some (la, ha), some (lb, hb) =>
    if sub then ⟨some (FloatCode.ofExact (la - hb)), some (FloatCode.ofExact (ha - lb))⟩
    else ⟨some (FloatCode.ofExact (la + lb)), some (FloatCode.ofExact (ha + hb))⟩
  -- Finite lower ends only: a sum is at least the rounded sum of them, whatever the
  -- operands are above (`+∞` and NaN included, `FloatCode.fadd_lower`).
  | _, _ =>
    match sub, x.loFin, y.loFin with
    | false, some la, some lb => ⟨some (FloatCode.ofExact (FloatCode.scaled la + FloatCode.scaled lb)), none⟩
    -- `x - y` with a finite lower end of `x` and a finite `y` (`FloatCode.fsub_lower`).
    | true, some la, _ =>
      match finEnds y with
      | some (_, hb) => ⟨some (FloatCode.ofExact (FloatCode.scaled la - hb)), none⟩
      | none => Bound.top
    | _, _, _ => Bound.top

/-- `x * y` of doubles: the exact products' ends, rounded as the product is. -/
def fmulBound (x y : Bound) : Bound :=
  match finEnds x, finEnds y with
  | some (la, ha), some (lb, hb) =>
    match (Bound.mul ⟨some la, some ha⟩ ⟨some lb, some hb⟩) with
    | ⟨some l, some h⟩ =>
      ⟨some (FloatCode.ofExactDiv l FloatCode.unitK), some (FloatCode.ofExactDiv h FloatCode.unitK)⟩
    | _ => Bound.top
  -- Non-negative finite lower ends only (`FloatCode.fmul_lower`).
  | _, _ =>
    match x.loNonneg, y.loNonneg with
    | some la, some lb =>
      ⟨some (FloatCode.ofExactDiv (FloatCode.scaled la * FloatCode.scaled lb) FloatCode.unitK), none⟩
    | _, _ => Bound.top

/-- The least magnitude in `[l, h]`, where `0` is outside. -/
def endsMin (l h : Int) : Nat := if 0 < l then l.natAbs else if h < 0 then h.natAbs else 0

set_option exponentiation.threshold 3200 in
/-- `x / y` of doubles, by magnitude. -/
def fdivBound (x y : Bound) : Bound :=
  match finEnds x, finEnds y with
  | some (la, ha), some (lb, hb) =>
    -- By one divisor `d ≠ 0`: the quotient is monotone in the dividend, as `a / 8`.
    if lb = hb ∧ lb ≠ 0 then
      if 0 < lb then ⟨some (FloatCode.ofExactDiv (la * FloatCode.unitK) lb.natAbs),
          some (FloatCode.ofExactDiv (ha * FloatCode.unitK) lb.natAbs)⟩
      else ⟨some (FloatCode.ofExactDiv (-(ha * FloatCode.unitK)) lb.natAbs),
          some (FloatCode.ofExactDiv (-(la * FloatCode.unitK)) lb.natAbs)⟩
    else
    let Ma := endsMag la ha
    let mb := endsMin lb hb
    if 0 < mb ∧ Ma * 2 ^ 1074 ≤ 2 ^ 2097 * mb then
      let K : Int := ((Ma * (2 ^ 1074 + 2 ^ 1024) / mb + 1 : Nat) : Int)
      codeBound (-K) K
    else Bound.top
  | _, _ => Bound.top

/-- `a = b` may be TRUE on two strings: both may be strings, and their sets
(#708) share one. -/
def strMayEq (a b : AVal) : Bool :=
  a.str && b.str && (match a.strs, b.strs with | some l, some m => l.any m.contains | _, _ => true)

/-- `a = b` may be FALSE on two strings: unless both are the same one string. -/
def strMayNe (a b : AVal) : Bool :=
  a.str && b.str && (match a.strs, b.strs with | some [x], some [y] => x != y | _, _ => true)

/-! #### Signs (#441)

Rounding keeps a result's sign (`FloatCode.fdiv_nonneg_open`), so a quotient of a
non-negative double by a positive one stays at least `0`; the absolute error
of the general `fdivBound` alone would let its bound dip below. A sum, a
product and a quotient by one divisor are rounded at their ends and need no
such lift. -/

/-- Does every value of the bound sit at or above code `0` (`+0.0`)? -/
def Bound.nonneg (b : Bound) : Bool := b.lo.any (0 ≤ ·)

/-- `b`, raised to start at code `0`. -/
def Bound.atLeast0 (b : Bound) : Bound := ⟨some (b.lo.elim 0 (max 0)), b.hi⟩

omit [Boxes.Ambient] in
theorem Bound.mem_atLeast0 {b : Bound} {r : Int} (h : b.Mem r) (h0 : 0 ≤ r) :
    b.atLeast0.Mem r := by
  obtain ⟨hl, hh⟩ := h
  refine ⟨fun l hl' => ?_, hh⟩
  simp only [Bound.atLeast0, Option.some.injEq] at hl'
  subst hl'
  cases hlo : b.lo with
  | none => simpa using h0
  | some l => have := hl l hlo; simp only [Option.elim]; omega

omit [Boxes.Ambient] in
theorem Bound.nonneg_mem {b : Bound} {r : Int} (h : b.Mem r) (hn : b.nonneg = true) : 0 ≤ r := by
  unfold Bound.nonneg at hn
  cases hlo : b.lo with
  | none => simp [hlo] at hn
  | some l => simp only [hlo, Option.any_some, decide_eq_true_eq] at hn; have := h.1 l hlo; omega

set_option exponentiation.threshold 3200 in
/-- Is every value of the bound above code `0` (positive, `+∞` and NaN included)? -/
def Bound.posLo (b : Bound) : Bool := b.lo.any (0 < ·)

omit [Boxes.Ambient] in
theorem Bound.posLo_mem {b : Bound} {r : Int} (h : b.Mem r) (hn : b.posLo = true) : 0 < r := by
  unfold Bound.posLo at hn
  cases hlo : b.lo with
  | none => simp [hlo] at hn
  | some l => simp only [hlo, Option.any_some, decide_eq_true_eq] at hn; have := h.1 l hlo; omega

set_option exponentiation.threshold 3200 in
/-- Do `fdivBound`'s guards hold? -/
def fdivOk (x y : Bound) : Bool :=
  match finEnds x, finEnds y with
  | some (la, ha), some (lb, hb) =>
    decide (0 < endsMin lb hb ∧ endsMag la ha * 2 ^ 1074 ≤ 2 ^ 2097 * endsMin lb hb)
  | _, _ => false

/-- `fdivBound`, at least `0` for a non-negative dividend and a positive divisor,
also where either has one end only (`FloatCode.fdiv_nonneg_open`). -/
def fdivBoundS (x y : Bound) : Bound :=
  if x.nonneg && y.posLo then (fdivBound x y).atLeast0 else fdivBound x y

/-- Do `fdivBound`'s guards hold of two values' intervals? Then the divisor is
neither zero nor NaN, and IEEE division (`BinFn.fdivIeee`, D39) is `fdiv`. -/
def fdivIeeeOk (a b : AVal) : Bool :=
  match a.int, b.int with
  | some x, some y => fdivOk x y
  | _, _ => false

def BinFn.abs : BinFn → AVal → AVal → AVal
  | .bbox2 n, a, b => BlackBox.scalarAbs n (!a.null && !b.null)
  | .greatest, a, b => pickAbs Bound.greatest a b
  | .least, a, b => pickAbs Bound.least a b
  | .and, a, b =>
      { null := (a.nonBool && (b.tt || b.nonBool)) || (a.tt && b.nonBool), tt := a.tt && b.tt,
        ff := a.ff || b.ff }
  | .or, a, b =>
      { null := (a.nonBool && (b.ff || b.nonBool)) || (a.ff && b.nonBool), tt := a.tt || b.tt,
        ff := a.ff && b.ff }
  | .add, a, b => arith addNK Bound.add a b
  | .sub, a, b => arith subNK Bound.sub a b
  | .dateDiff, a, b => arith dateDiffNK Bound.sub a b
  | .mul, a, b => arith intsOnly Bound.mul a b
  | .dadd, a, b => arith decNK Bound.add a b
  | .dsub, a, b => arith decNK Bound.sub a b
  | .dmul, a, b => arith decNK Bound.mul a b
  | .ddiv, a, b => divAbs decNK ddivBound a b
  | .dmod, a, b => divAbs decNK modBound a b
  | .dateAdd, a, b => arith dateAddNK Bound.add a b
  | .fadd, a, b => arith floatsOnly (faddBound false) a b
  | .fsub, a, b => arith floatsOnly (faddBound true) a b
  | .fmul, a, b => arith floatsOnly fmulBound a b
  | .fdiv, a, b => arith floatsOnly fdivBoundS a b
  -- By a divisor that may be `±0.0`, `±∞` of either sign.
  | .fdivIeee, a, b =>
    if fdivIeeeOk a b then arith floatsOnly fdivBoundS a b
    else arith floatsOnly (fun _ _ => Bound.top) a b
  | .fmod, a, b | .fpow, a, b => arith floatsOnly (fun _ _ => Bound.top) a b
  | .idiv, a, b => divAbs intsOnly divBound a b
  | .imod, a, b => divAbs modNK modBound a b
  | .ipow, a, b => powAbs a b
  | .fatan2, a, b => partialAbs₂ floatsOnly .fatan2 a b
  | .flogb, a, b => partialAbs₂ floatsOnly .flogb a b
  | .bit op, a, b => partialAbs₂ intsOnly (.bit op) a b
  | .concat, a, b | .trim _ _, a, b | .splitFirst, a, b =>
      { null := a.nonStr || b.nonStr, str := a.str && b.str }
  | .strpos, a, b | .levenshtein, a, b =>
      { null := a.nonStr || b.nonStr,
        int := if a.str && b.str then some ⟨some 0, some Text.sizeCap⟩ else none, nk := some .int }
  | .startsWith, a, b | .endsWith, a, b | .like, a, b | .ilike, a, b =>
      { null := a.nonStr || b.nonStr, tt := a.str && b.str, ff := a.str && b.str }
  | .substr _ _, a, b | .strRepeat, a, b =>
      { null := a.nonStr || b.nonNum .int, str := a.str && b.int.isSome }
  | .eq, a, b =>
      -- Numbers of different kinds do not compare (`Value.numPair`).
      let scalar (a : AVal) := a.int.isSome || a.tt || a.ff || a.str
      let mismatch := a.null || b.null || (a.int.isSome && (b.tt || b.ff || b.str)) ||
        ((a.tt || a.ff) && (b.int.isSome || b.str)) || (a.str && (b.int.isSome || b.tt || b.ff)) ||
        (a.int.isSome && b.int.isSome && !sameNk a b) || (a.nested && scalar b) ||
        (scalar a && b.nested) || (a.list && b.struct) || (a.struct && b.list)
      -- Lists (structs) are equal element by element.
      let same := (a.list && b.list) || (a.struct && b.struct)
      { null := mismatch, tt := intEq a b || (a.tt && b.tt) || (a.ff && b.ff) || strMayEq a b || same,
        ff := intNe a b || (a.tt && b.ff) || (a.ff && b.tt) || strMayNe a b || same }
  -- A list, which the abstraction does not look into, or `NULL`.
  | .pair, _, _ => AVal.top
  | .listFn .position, a, _ => a.positionAbs
  | .listFn .prepend, x, l => x.prependAbs l
  | .listFn .concat, l, m => l.concatAbs m
  | .listFn .contains, _, _ => { null := true, tt := true, ff := true }
  | .lt, a, b =>
      -- Two strings, lists or structs may compare either way; FALSE < TRUE.
      let s := (a.str && b.str) || (a.nested && b.nested)
      let t := s || (a.ff && b.tt)
      let f := s || (a.tt && (b.tt || b.ff)) || (a.ff && b.ff)
      match a.int, b.int with
      | some x, some y =>
        { null := a.nonInt || b.nonInt || !sameNk a b, tt := canLt x y || t, ff := canGe x y || f }
      | _, _ => { null := true, tt := t, ff := f }

-- `[x][1]` is `x`, and `(l || [x])[1]` of an `l` with elements in [1, 9] and an `x` in [20, 30] is
-- in [1, 30] or `NULL`: how `first(x)` is read (#6545).
#guard letI := Boxes.Ambient.none
  let x (lo hi : Int) := AVal.num false ⟨some lo, some hi⟩ .int
  let one := BinFn.abs (.listFn .prepend) (x 20 30) (AVal.ofValue (.list []))
  let l : AVal := { list := true, elems := some (x 1 9) }
  UnFn.abs (.listElement 0) one == x 20 30 &&
    UnFn.abs (.listElement 0) (BinFn.abs (.listFn .concat) l one) == (x 1 30).nullable &&
    -- The constant `[]` adds no element, and `[5, NULL]` those it has.
    (l.join (AVal.ofValue (.list []))).elemsOf == x 1 9 &&
    (l.join (AVal.ofValue (.list [.int 5, .null]))).elemsOf == (x 1 9).nullable

-- A position in a list of at most 9 elements is in [1, 9], and in a list of any length in [1, 2⁶²].
#guard letI := Boxes.Ambient.none
  let position (hi : Option Int) :=
    (BinFn.abs (.listFn .position) { list := true, card := ⟨some 0, hi⟩ } AVal.top).int
  position (some 9) == some ⟨some 1, some 9⟩ && position none == some ⟨some 1, some (2 ^ 62)⟩

omit [Boxes.Ambient] in
theorem strMayEq_of {a b : AVal} {s : String}
    (ha : a.str = true ∧ a.strs.all (·.contains s) = true)
    (hb : b.str = true ∧ b.strs.all (·.contains s) = true) : strMayEq a b = true := by
  unfold strMayEq
  cases hA : a.strs <;> cases hB : b.strs <;> simp_all
  exact ⟨s, ha.2, hb.2⟩

omit [Boxes.Ambient] in
theorem strMayNe_of {a b : AVal} {s s' : String}
    (ha : a.str = true ∧ a.strs.all (·.contains s) = true)
    (hb : b.str = true ∧ b.strs.all (·.contains s') = true) (hne : s ≠ s') :
    strMayNe a b = true := by
  unfold strMayNe
  simp only [ha.1, hb.1, Bool.true_and]
  split
  · rename_i x y hx hy
    simp only [hx, hy, Option.all_some, List.contains_cons, List.contains_nil, Bool.or_false,
      beq_iff_eq] at ha hb
    simp only [bne_iff_ne, ne_eq]
    rw [← ha.2, ← hb.2]; exact hne
  · rfl

/-- A higher-order function of a list in `l`, whose lambda's body is in `b`
on every element (#925). `any_match` is TRUE only where the body may be,
`all_match` FALSE only where it may be, and either is `NULL` only where the
list may be something else or the body something other than a boolean;
`transform` gives a list of the body's values and `filter` a list of `l`'s
elements, no longer than `l`'s. -/
def HoFn.abs : HoFn → AVal → AVal → AVal
  | .anyMatch, l, b => { null := l.nonList || b.nonBool, tt := b.tt, ff := true }
  | .allMatch, l, b => { null := l.nonList || b.nonBool, tt := true, ff := b.ff }
  | .transform, l, b => { null := l.nonList, list := l.list, elems := some b, card := l.card }
  | .filter, l, _ =>
    { null := l.nonList, list := l.list, elems := l.elems, card := ⟨some 0, l.card.hi⟩ }

omit [Boxes.Ambient] in
theorem or3_bool_or_null (a b : Value) : or3 a b = .null ∨ ∃ x, or3 a b = .bool x := by
  unfold or3; split <;> simp

omit [Boxes.Ambient] in
theorem and3_bool_or_null (a b : Value) : and3 a b = .null ∨ ∃ x, and3 a b = .bool x := by
  unfold and3; split <;> simp

omit [Boxes.Ambient] in
/-- A value in `a` other than a list makes `a.nonList` true. -/
theorem AVal.nonList_of_mem {a : AVal} {v : Value} (h : a.Mem v) (hv : ∀ vs, v ≠ .list vs) :
    a.nonList = true := by
  mem_cases h with i b hb hi
  all_goals simp_all [AVal.nonList, AVal.nested, AVal.Mem]

omit [Boxes.Ambient] in
/-- A value in `b` other than a boolean makes `b.nonBool` true. -/
theorem AVal.nonBool_of_mem {b : AVal} {v : Value} (h : b.Mem v) (hv : ∀ x, v ≠ .bool x) :
    b.nonBool = true := by
  mem_cases h with i x hx hi
  all_goals simp_all [AVal.nonBool]

/-- One step of `any_match`: the body's value ORed into what the rest gives. -/
theorem or3_mem {n t : Bool} {b : AVal} {y acc : Value} (htt : b.tt = true → t = true)
    (hn : b.nonBool = true → n = true) (hy : b.Mem y)
    (hacc : ({ null := n, tt := t, ff := true } : AVal).Mem acc) :
    ({ null := n, tt := t, ff := true } : AVal).Mem (or3 y acc) := by
  have ha : (acc = .null ∧ n = true) ∨ (acc = .bool true ∧ t = true) ∨ acc = .bool false := by
    cases acc <;> (try rename_i x; cases x) <;> simp_all [AVal.Mem, AVal.MemNum]
  have hb : y = .bool true ∧ b.tt = true ∨ y = .bool false ∨ b.nonBool = true := by
    cases y
    case bool x => cases x <;> simp_all [AVal.Mem]
    all_goals exact .inr (.inr (AVal.nonBool_of_mem hy (by simp)))
  rcases hb with ⟨rfl, hbt⟩ | rfl | hnb
  · simp [or3, AVal.Mem, htt hbt]
  · rcases ha with ⟨rfl, h⟩ | ⟨rfl, h⟩ | rfl <;> simp_all [or3, AVal.Mem]
  · have := hn hnb
    rcases ha with ⟨rfl, h⟩ | ⟨rfl, h⟩ | rfl <;> cases y <;> (try rename_i x; cases x) <;>
      simp_all [or3, AVal.Mem]

/-- One step of `all_match`: the body's value ANDed into what the rest gives. -/
theorem and3_mem {n f : Bool} {b : AVal} {y acc : Value} (hff : b.ff = true → f = true)
    (hn : b.nonBool = true → n = true) (hy : b.Mem y)
    (hacc : ({ null := n, tt := true, ff := f } : AVal).Mem acc) :
    ({ null := n, tt := true, ff := f } : AVal).Mem (and3 y acc) := by
  have ha : (acc = .null ∧ n = true) ∨ (acc = .bool false ∧ f = true) ∨ acc = .bool true := by
    cases acc <;> (try rename_i x; cases x) <;> simp_all [AVal.Mem, AVal.MemNum]
  have hb : y = .bool false ∧ b.ff = true ∨ y = .bool true ∨ b.nonBool = true := by
    cases y
    case bool x => cases x <;> simp_all [AVal.Mem]
    all_goals exact .inr (.inr (AVal.nonBool_of_mem hy (by simp)))
  rcases hb with ⟨rfl, hbf⟩ | rfl | hnb
  · simp [and3, AVal.Mem, hff hbf]
  · rcases ha with ⟨rfl, h⟩ | ⟨rfl, h⟩ | rfl <;> simp_all [and3, AVal.Mem]
  · have := hn hnb
    rcases ha with ⟨rfl, h⟩ | ⟨rfl, h⟩ | rfl <;> cases y <;> (try rename_i x; cases x) <;>
      simp_all [and3, AVal.Mem]

/-- `HoFn.abs` is sound where the body's description holds of its value on
every element of the list's description (#925). -/
theorem HoFn.abs_sound (f : HoFn) {l b : AVal} {v : Value} {p : Value → Value} (hl : l.Mem v)
    (hp : ∀ x, l.elemsOf.Mem x → b.Mem (p x)) : (f.abs l b).Mem (f.apply v p) := by
  cases v
  case list vs =>
    obtain ⟨hlist, hc, he⟩ := AVal.mem_list.mp hl
    have hb : ∀ x ∈ vs, b.Mem (p x) := fun x hx => hp x (he x hx)
    cases f
    case anyMatch =>
      simp only [HoFn.apply, HoFn.abs]
      clear hl hc he
      induction vs with
      | nil => rfl
      | cons x xs ih =>
        exact or3_mem id (fun h => by simp [h]) (hb x (by simp))
          (ih fun y hy => hb y (by simp [hy]))
    case allMatch =>
      simp only [HoFn.apply, HoFn.abs]
      clear hl hc he
      induction vs with
      | nil => rfl
      | cons x xs ih =>
        exact and3_mem id (fun h => by simp [h]) (hb x (by simp))
          (ih fun y hy => hb y (by simp [hy]))
    case transform =>
      simp only [HoFn.apply, HoFn.abs, AVal.Mem, AVal.MemR, List.length_map, AVal.memAll_iff, List.mem_map]
      exact ⟨hlist, hc, by rintro _ ⟨x, hx, rfl⟩; exact hb x hx⟩
    case filter =>
      simp only [HoFn.apply, HoFn.abs, AVal.Mem, AVal.MemR]
      have hlen := List.length_filter_le (fun x => (p x).isTrue) vs
      refine ⟨hlist, ⟨fun l hl => by simp at hl; omega, fun u hu => by have := hc.2 u hu; omega⟩, ?_⟩
      simp only [AVal.Mem, AVal.MemR] at hl
      cases he' : l.elems with
      | none => trivial
      | some e =>
        simp only [he', AVal.memAll_iff] at hl ⊢
        exact fun x hx => hl.2.2 x (List.mem_filter.mp hx).1
  all_goals
    have := AVal.nonList_of_mem hl (by simp)
    cases f <;> simp [HoFn.apply, HoFn.abs, AVal.Mem, this]

def Expr.abs (env : List AVal) : Expr → AVal
  | .lit v => AVal.ofValue v
  | .field i => env.getD i AVal.top
  | .un f a => f.abs (a.abs env)
  | .bin f a b => f.abs (a.abs env) (b.abs env)
  | .ifThen c t e =>
      let ac := c.abs env
      (if ac.tt then t.abs env else AVal.bot).join
        (if ac.nonBool || ac.ff then e.abs env else AVal.bot)
  | .hof f l b =>
      let al := l.abs env
      f.abs al (b.abs (al.elemsOf :: env))

/-- The congruences of `canon` that the functions of doubles satisfy (D31). -/
macro "canon_tac" : tactic => `(tactic| first
  | exact (FloatCode.canon_floor_canon _).symm
  | exact (FloatCode.canon_ceil_canon _).symm
  | exact (FloatCode.canon_round_canon _).symm
  | exact (FloatCode.canon_roundEven_canon _).symm
  -- IEEE's zero under rounding changes only a zero's sign (D75).
  | exact (FloatCode.canon_ieeeZero _ _).trans (FloatCode.canon_ceil_canon _).symm
  | exact (FloatCode.canon_ieeeZero _ _).trans (FloatCode.canon_round_canon _).symm
  | exact (FloatCode.canon_ieeeZero _ _).trans (FloatCode.canon_roundEven_canon _).symm
  | exact (FloatCode.canon_negI_canon _).symm
  | exact (FloatCode.fadd_canon _ _).symm
  | exact (FloatCode.fsub_canon _ _).symm
  | exact (FloatCode.fmul_canon _ _).symm
  | exact (FloatCode.fdiv_canon_left _ _).symm)

/-- `f.apply v` is `mapP`'s value up to `canon` (`Value.CanonEq`). -/
macro "hf_tac" : tactic => `(tactic| first
  | exact .inl rfl
  | (refine .inr ⟨_, _, rfl, rfl, ?_⟩
     repeat rw [NumKind.norm_float]
     try rw [FloatCode.canon_idem]
     canon_tac)
  | (refine .inl ?_
     simp only [UnFn.apply, BinFn.apply, Value.mapP, Value.mapP₂, Value.numOf?, NumKind.is,
      NumKind.val, Value.unscaled?, intsOnly, floatsOnly, addNK, subNK, decNK, dateAddNK,
      dateDiffNK, modNK, intOrDec, tsOrTod, beq_self_eq_true, ite_true, Function.comp,
      NumKind.norm_int, NumKind.norm_date, NumKind.norm_ts, NumKind.norm_tod, NumKind.norm_dec]
     try (repeat' split) <;> first | rfl | simp_all))

/-- `f.apply v` is `mapP`'s value in shape (`Value.ShapeEq`). -/
macro "hf_top_tac" : tactic => `(tactic| first
  | exact .inl rfl
  | exact .inr ⟨.float, _, _, rfl, rfl⟩
  | exact .inr ⟨.int, _, _, rfl, rfl⟩
  | exact .inr ⟨_, _, _, rfl, rfl⟩
  | (refine .inl ?_
     simp only [UnFn.apply, BinFn.apply, Value.mapP, Value.mapP₂, Value.numOf?, NumKind.is,
      NumKind.val, Value.unscaled?, intsOnly, floatsOnly, Function.comp,
      NumKind.norm_int, NumKind.norm_date, NumKind.norm_ts, NumKind.norm_tod, NumKind.norm_dec]
     try (repeat' split) <;> first | rfl | simp_all))

end Substrait
