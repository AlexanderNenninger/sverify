import Sverify.Core.Issue

/-!
# Engine profiles and proven shims (#185)

The reference semantics is `Expr.eval` together with `verify`'s errors
(`Expr.issues`, `analysis/Sverify/Analysis/Safety.lean`): on a row where an error issue
fires, the plan raises. An engine's semantics is a **profile**: what each
function gives, as an `Outcome`, a value or an error. The reference is one
profile (`Profile.reference`), and `Expr.evalP_reference` proves that
evaluating under it is `eval` and `issues`.

An engine's profile is a diff against the reference, from its
characterization (its facts). `docs/core-semantics.md`, "Terminology", says
what a profile is for.

Trusted, and tested rather than proved: that the profile matches the engine
(the fuzzer, #185), and that the SQL printer prints the plan faithfully,
`UnFn.isNum` as `IS NOT NULL` included.
-/

namespace Substrait
variable [Boxes.Ambient]

/-- What evaluating on an engine gives: a value, or an error it raises. -/
abbrev Outcome := Except Issue Value

/-- Two outcomes agree when they are the same value, or both errors. Which
error an engine reports first is not part of the semantics. -/
def Outcome.Agree : Outcome → Outcome → Prop
  | .ok v, .ok w => v = w
  | .error _, .error _ => True
  | _, _ => False

omit [Boxes.Ambient] in
theorem Outcome.agree_refl : ∀ o : Outcome, o.Agree o
  | .ok _ => rfl
  | .error _ => trivial

/-- An engine's own algorithm for a family of aggregates of doubles, with
properties stricter than the generic ones the reference allows (#85,
`StatProps`, `FloatSums`). Each names what the engine's characterization
records. -/
inductive AggAlgo where
  /-- Welford's update with Chan's merge (`duckdb-var-stddev`, `duckdb-covar`,
  `spark-var-stddev`, `spark-covar`). -/
  | welfordChan
  /-- Two-pass per block, blocks merged by Chan's formula (`polars-var-std-streaming`,
  ungrouped). -/
  | blockTwoPass
  /-- Pairwise summation (`polars-sum-float-streaming`). -/
  | pairwiseSum
  /-- Kahan's compensated summation (`duckdb-kahan-sum`, `fsum`). -/
  | kahanSum
  deriving Repr, DecidableEq

/-- An engine's semantics of each function. -/
structure Profile where
  un : UnFn → Value → Outcome
  bin : BinFn → Value → Value → Outcome
  /-- The algorithm of `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR`, if the
  engine pins one with stricter properties; `none`: the generic properties
  (`StatProps`). -/
  statAlgo : Option AggAlgo := none
  /-- The algorithm of `SUM` and `AVG` of doubles, likewise; `none`: any order
  and grouping of the additions (`FloatSums`), within #85's bound of the
  reference's correctly rounded sum (D25). -/
  sumAlgo : Option AggAlgo := none

/-- Raise an error issue; a warning (wrap-around) keeps the value. -/
def raiseIf (k : Option Issue) (v : Value) : Outcome :=
  match k with
  | some k => if k.isError then .error k else .ok v
  | none => .ok v

/-- The reference: the model's value, raising where `Safety.lean` reports an
error. -/
def Profile.reference : Profile where
  un f v := raiseIf (f.issue v) (f.apply v)
  bin f v w := raiseIf (f.issue v w) (f.apply v w)

/-- The error an outcome raises, if any. -/
def Outcome.err? : Outcome → Option Issue
  | .error k => some k
  | .ok _ => none

/-- An outcome's value (`NULL` for an error). -/
def Outcome.val : Outcome → Value
  | .ok w => w
  | .error _ => .null

omit [Boxes.Ambient] in
theorem Outcome.bind_error {o : Outcome} {g : Value → Outcome} (h : o.err?.isSome) :
    Outcome.err? (o >>= g) |>.isSome := by
  cases o <;> simp_all [Outcome.err?] <;> rfl

omit [Boxes.Ambient] in
theorem Outcome.ok_bind {x : Value} {g : Value → Outcome} : (Except.ok x >>= g : Outcome) = g x := rfl

/-- A higher-order function with a lambda that may raise: the lambda runs on
every element, and the first error raises. -/
def HoFn.applyP (f : HoFn) (v : Value) (p : Value → Outcome) : Outcome :=
  match v.elems.findSome? fun x => (p x).err? with
  | some k => .error k
  | none => .ok (f.apply v fun x => (p x).val)

/-- Evaluation under a profile: strict, left to right; a `CASE` evaluates the
branch it takes, and a lambda runs on every element. -/
def Expr.evalP (p : Profile) (row : Row) : Expr → Outcome
  | .lit v => .ok v
  | .field i => .ok (row.getD i .null)
  | .un f a => do p.un f (← a.evalP p row)
  | .bin f a b => do
    let x ← a.evalP p row
    let y ← b.evalP p row
    p.bin f x y
  | .ifThen c t e => do
    if (← c.evalP p row).isTrue then t.evalP p row else e.evalP p row
  | .hof f l b => do f.applyP (← l.evalP p row) fun x => b.evalP p (x :: row)

omit [Boxes.Ambient] in
theorem Expr.evalP_shift_insert {p : Profile} (w : Value) :
    ∀ (e : Expr) (xa rest : Row), (e.shift xa.length).evalP p (xa ++ w :: rest) = e.evalP p (xa ++ rest)
  | .lit _, _, _ => rfl
  | .field i, xa, rest => congrArg Except.ok (getD_shift_insert w i xa rest)
  | .un f a, xa, rest => by simp only [shift, evalP, Expr.evalP_shift_insert w a]
  | .bin f a b, xa, rest => by
    simp only [shift, evalP, Expr.evalP_shift_insert w a, Expr.evalP_shift_insert w b]
  | .ifThen c t e, xa, rest => by
    simp only [shift, evalP, Expr.evalP_shift_insert w c, Expr.evalP_shift_insert w t,
      Expr.evalP_shift_insert w e]
  | .hof f l b, xa, rest => by
    simp only [shift, evalP, Expr.evalP_shift_insert w l]
    congr 1; funext v; congr 1; funext x
    simpa using Expr.evalP_shift_insert w b (x :: xa) rest

omit [Boxes.Ambient] in
/-- An expression reading below the row's width has the same outcome on a longer row. -/
theorem Expr.evalP_append {p : Profile} {e : Expr} {n : Nat} {row : Row} (extra : Row)
    (he : e.refsLt n) (hlen : row.length = n) :
    e.evalP p (row ++ extra) = e.evalP p row := by
  induction e generalizing n row with
  | lit => rfl
  | field i =>
    simp only [refsLt] at he
    simp [evalP, List.getD, List.getElem?_append_left (hlen ▸ he)]
  | un f a ih => simp [evalP, ih he hlen]
  | bin f a b iha ihb => simp [evalP, iha he.1 hlen, ihb he.2 hlen]
  | ifThen c t e ihc iht ihe => simp [evalP, ihc he.1 hlen, iht he.2.1 hlen, ihe he.2.2 hlen]
  | hof f l b ihl ihb =>
    simp only [evalP, ihl he.1 hlen]
    congr 1; funext v; congr 1; funext x
    exact ihb (row := x :: row) he.2 (by simp [hlen])

omit [Boxes.Ambient] in
theorem Expr.evalP_shift_cons {p : Profile} (w : Value) (e : Expr) (row : Row) :
    (e.shift 0).evalP p (w :: row) = e.evalP p row :=
  Expr.evalP_shift_insert w e [] row

omit [Boxes.Ambient] in
/-- Substituting expressions that evaluate to `vs` is evaluating on `vs`. -/
theorem Expr.evalP_subst {p : Profile} {row : Row} {σ : List Expr} {vs : List Value}
    (hσ : ∀ i, (σ.getD i (.lit .null)).evalP p row = .ok (vs.getD i .null)) :
    ∀ t : Expr, (t.subst σ).evalP p row = t.evalP p vs
  | .lit _ => rfl
  | .field i => hσ i
  | .un f a => by simp only [subst, evalP, evalP_subst hσ a]
  | .bin f a b => by simp only [subst, evalP, evalP_subst hσ a, evalP_subst hσ b]
  | .ifThen c t e => by simp only [subst, evalP, evalP_subst hσ c, evalP_subst hσ t, evalP_subst hσ e]
  | .hof f l b => by
    simp only [subst, evalP, evalP_subst hσ l]
    congr 1; funext v; congr 1; funext x
    refine evalP_subst (row := x :: row) (vs := x :: vs) (fun i => ?_) b
    cases i with
    | zero => rfl
    | succ i => simp only [List.getD_cons_succ, getD_map_shift, Expr.evalP_shift_cons, hσ]

/-! ## The reference is a profile -/

/-- The first error among issues. -/
def firstError (is : List (Issue × Expr)) : Option Issue := (is.find? (·.1.isError)).map (·.1)

omit [Boxes.Ambient] in
theorem firstError_append (xs ys : List (Issue × Expr)) :
    firstError (xs ++ ys) = (firstError xs).or (firstError ys) := by
  simp only [firstError, List.find?_append]
  cases xs.find? (·.1.isError) <;> simp

/-- The reference's outcome, from `eval` and `issues`. -/
def Expr.refOutcome (row : Row) (e : Expr) : Outcome :=
  match firstError (e.issues row) with
  | some k => .error k
  | none => .ok (e.eval row)

theorem Expr.refOutcome_err (row : Row) (e : Expr) :
    (e.refOutcome row).err? = firstError (e.issues row) := by
  unfold refOutcome; cases firstError (e.issues row) <;> rfl

theorem Expr.refOutcome_val {row : Row} {e : Expr} (h : firstError (e.issues row) = none) :
    (e.refOutcome row).val = e.eval row := by
  unfold refOutcome; rw [h]; rfl

/-- The error an optional issue raises: none for a warning. -/
def errOf (o : Option Issue) : Option Issue := o.bind fun k => if k.isError then some k else none

omit [Boxes.Ambient] in
theorem raiseIf_eq (o : Option Issue) (v : Value) :
    raiseIf o v = match errOf o with | some k => .error k | none => .ok v := by
  cases o with
  | none => rfl
  | some k => by_cases h : k.isError <;> simp [raiseIf, errOf, h]

omit [Boxes.Ambient] in
theorem firstError_issue (o : Option Issue) (e : Expr) :
    firstError ((o.map (·, e)).toList) = errOf o := by
  cases o with
  | none => rfl
  | some k => by_cases h : k.isError <;> simp [firstError, errOf, h, List.find?]

omit [Boxes.Ambient] in
theorem firstError_flatMap (xs : List Value) (g : Value → List (Issue × Expr)) :
    firstError (xs.flatMap g) = xs.findSome? fun x => firstError (g x) := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    rw [List.flatMap_cons, firstError_append, ih, List.findSome?_cons]
    cases firstError (g x) <;> rfl

omit [Boxes.Ambient] in
/-- An overflow to `±∞` (#575) is not an error: a call's errors are its
`issue`'s. -/
theorem errOf_or_inf {o i : Option Issue} (hi : ∀ k, i = some k → k = .infinite) :
    errOf (o.or i) = errOf o := by
  cases o with
  | some k => rfl
  | none =>
    cases i with
    | none => rfl
    | some k => rw [hi k rfl]; rfl

theorem UnFn.errOf_issueAll (f : UnFn) (v : Value) : errOf (f.issueAll v) = errOf (f.issue v) :=
  errOf_or_inf fun _ h => UnFn.infIssue_eq h

theorem BinFn.errOf_issueAll (f : BinFn) (v w : Value) :
    errOf (f.issueAll v w) = errOf (f.issue v w) :=
  errOf_or_inf fun _ h => BinFn.infIssue_eq h

/-- **The reference is a profile:** evaluating under `Profile.reference` is
`eval`, raising the first error `Safety.lean` reports. -/
theorem Expr.evalP_reference : ∀ (e : Expr) (row : Row),
    e.evalP Profile.reference row = e.refOutcome row
  | .lit _, _ | .field _, _ => rfl
  | .un f a, row => by
    simp only [evalP, refOutcome, issues, firstError_append, firstError_issue,
      UnFn.errOf_issueAll, Expr.evalP_reference a row]
    cases firstError (a.issues row) with
    | some k => rfl
    | none =>
      simp only [Option.none_or, bind, Except.bind, Profile.reference, raiseIf_eq, eval]
      all_goals (cases errOf (f.issue (a.eval row)) <;> rfl)
  | .bin f a b, row => by
    simp only [evalP, refOutcome, issues, firstError_append, firstError_issue,
      BinFn.errOf_issueAll, Expr.evalP_reference a row, Expr.evalP_reference b row]
    cases firstError (a.issues row) with
    | some k => rfl
    | none =>
      cases firstError (b.issues row) with
      | some k => rfl
      | none =>
        simp only [Option.none_or, bind, Except.bind, Profile.reference, raiseIf_eq, eval]
        all_goals (cases errOf (f.issue (a.eval row) (b.eval row)) <;> rfl)
  | .ifThen c t e, row => by
    simp only [evalP, refOutcome, issues, firstError_append, Expr.evalP_reference c row]
    cases firstError (c.issues row) with
    | some k => rfl
    | none =>
      simp only [Option.none_or, bind, Except.bind, eval]
      split
      · rw [Expr.evalP_reference t row]; rfl
      · rw [Expr.evalP_reference e row]; rfl
  | .hof f l b, row => by
    simp only [evalP, refOutcome, issues, firstError_append, firstError_flatMap,
      Expr.evalP_reference l row]
    cases firstError (l.issues row) with
    | some k => rfl
    | none =>
      simp only [Option.none_or, bind, Except.bind, HoFn.applyP, eval]
      have hb : ∀ x, b.evalP Profile.reference (x :: row) = b.refOutcome (x :: row) :=
        fun x => Expr.evalP_reference b (x :: row)
      simp only [hb, Expr.refOutcome_err]
      cases h : (l.eval row).elems.findSome? fun x => firstError (b.issues (x :: row)) with
      | some k => rfl
      | none =>
        simp only [List.findSome?_eq_none_iff] at h
        exact congrArg Except.ok
          (HoFn.apply_congr f _ fun x hx => Expr.refOutcome_val (h x hx))

theorem UnFn.apply_isNum (k : NumKind) (v : Value) : UnFn.apply (.isNum k) v = .bool (v.isNum k) :=
  rfl

/-! The special codes' order, which the generated proofs compare with. -/

omit [Boxes.Ambient] in
theorem FloatCode.negInf_lt_zero : FloatCode.negInf < 0 := fp64.negInf_lt_zero

omit [Boxes.Ambient] in
theorem FloatCode.zero_lt_posInf : 0 < FloatCode.posInf := fp64.zero_lt_posInf

omit [Boxes.Ambient] in
theorem FloatCode.posInf_lt_nan : FloatCode.posInf < FloatCode.nan := fp64.posInf_lt_nan

omit [Boxes.Ambient] in
set_option exponentiation.threshold 3000 in
theorem FloatCode.one_lt_posInf : FloatCode.one < FloatCode.posInf := by
  rw [FloatCode.posInf_eq, FloatCode.maxMag_def]; unfold FloatCode.one; decide

omit [Boxes.Ambient] in
theorem FloatCode.zero_lt_one : (0 : Int) < FloatCode.one := by
  unfold FloatCode.one
  have h : (0 : Int) < 2 ^ 1074 := Int.pow_pos (by decide)
  omega

omit [Boxes.Ambient] in
theorem FloatCode.negInf_lt_negOne : FloatCode.negInf < FloatCode.negOne := by
  have := FloatCode.one_lt_posInf
  rw [FloatCode.negInf_eq]; rw [FloatCode.posInf_eq] at this
  unfold FloatCode.negOne; omega

omit [Boxes.Ambient] in
theorem FloatCode.negOne_lt_zero : FloatCode.negOne < 0 := by
  have := FloatCode.zero_lt_one; unfold FloatCode.negOne; omega

omit [Boxes.Ambient] in
theorem FloatCode.negInf_eq_neg_posInf : FloatCode.negInf = -FloatCode.posInf := by
  rw [FloatCode.negInf_eq, FloatCode.posInf_eq]

/-! The codes of `-0.0` and the negative NaN, below `-∞` (D31), and the
canonical values of the special codes, for the generated proofs. -/

omit [Boxes.Ambient] in
theorem FloatCode.negZero_lt_negNan : FloatCode.negZero < FloatCode.negNan := by
  rw [FloatCode.negZero_eq', FloatCode.negNan_eq']; omega

omit [Boxes.Ambient] in
theorem FloatCode.negNan_lt_negInf : FloatCode.negNan < FloatCode.negInf := by
  rw [FloatCode.negNan_eq', FloatCode.negInf_eq]; omega

omit [Boxes.Ambient] in
theorem FloatCode.canon_negZero' : FloatCode.canon FloatCode.negZero = 0 := fp64.canon_negZero

omit [Boxes.Ambient] in
theorem FloatCode.canon_negNan' : FloatCode.canon FloatCode.negNan = FloatCode.nan := fp64.canon_negNan

omit [Boxes.Ambient] in
theorem FloatCode.canon_one : FloatCode.canon FloatCode.one = FloatCode.one :=
  FloatCode.canon_of_bounds ⟨by
    have := FloatCode.negInf_lt_negOne
    have := FloatCode.negOne_lt_zero
    have := FloatCode.zero_lt_one
    omega, FloatCode.one_lt_posInf⟩

omit [Boxes.Ambient] in
theorem FloatCode.canon_negOne : FloatCode.canon FloatCode.negOne = FloatCode.negOne :=
  FloatCode.canon_of_bounds ⟨FloatCode.negInf_lt_negOne, by
    have := FloatCode.negOne_lt_zero; have := FloatCode.zero_lt_posInf; omega⟩

omit [Boxes.Ambient] in
/-- The finite codes next to `±∞` are canonical. -/
theorem FloatCode.canon_negInf_succ : FloatCode.canon (FloatCode.negInf + 1) = FloatCode.negInf + 1 :=
  FloatCode.canon_of_bounds ⟨by omega, by
    have := FloatCode.negInf_lt_zero; have := FloatCode.zero_lt_posInf; omega⟩

omit [Boxes.Ambient] in
theorem FloatCode.canon_posInf_pred : FloatCode.canon (FloatCode.posInf - 1) = FloatCode.posInf - 1 :=
  FloatCode.canon_of_bounds ⟨by
    have := FloatCode.negInf_lt_zero; have := FloatCode.zero_lt_posInf; omega, by omega⟩

omit [Boxes.Ambient] in
/-- `floor` keeps `-0.0` and the negative NaN: their magnitudes are beyond the
finite ones. -/
theorem FloatCode.floor_negZero : FloatCode.floor FloatCode.negZero = FloatCode.negZero := by
  have h := FloatCode.negZero_eq'
  unfold FloatCode.floor FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.floor_negNan : FloatCode.floor FloatCode.negNan = FloatCode.negNan := by
  have h := FloatCode.negNan_eq'
  unfold FloatCode.floor FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.round_negZero : FloatCode.round FloatCode.negZero = FloatCode.negZero := by
  have h := FloatCode.negZero_eq'
  unfold FloatCode.round FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.round_negNan : FloatCode.round FloatCode.negNan = FloatCode.negNan := by
  have h := FloatCode.negNan_eq'
  unfold FloatCode.round FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.roundEven_negZero : FloatCode.roundEven FloatCode.negZero = FloatCode.negZero := by
  have h := FloatCode.negZero_eq'
  unfold FloatCode.roundEven FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.roundEven_negNan : FloatCode.roundEven FloatCode.negNan = FloatCode.negNan := by
  have h := FloatCode.negNan_eq'
  unfold FloatCode.roundEven FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.ceil_negZero : FloatCode.ceil FloatCode.negZero = FloatCode.negZero := by
  have h := FloatCode.negZero_eq'
  unfold FloatCode.ceil FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

omit [Boxes.Ambient] in
theorem FloatCode.ceil_negNan : FloatCode.ceil FloatCode.negNan = FloatCode.negNan := by
  have h := FloatCode.negNan_eq'
  unfold FloatCode.ceil FloatCode.onMag
  split
  · rfl
  · rename_i hm; exact absurd (by rw [FloatCode.mag, h]; omega) hm

/-- Is the value a double? -/
def Value.isDouble : Value → Bool
  | .float _ => true
  | _ => false

omit [Boxes.Ambient] in
/-- A value is not a double, `-0.0`, the negative NaN, or a double equal to its
canonical code: the cases of a generated proof's argument, each double's with
its canonical code (a canonical one apart from the other two, with a canonical
`floor`, `round` and `ceil`). A function of doubles is the reference's on any
other value, which its proof keeps whole. -/
theorem Value.double_cases (x : Value) : x.isDouble = false ∨
    (x = .float FloatCode.negZero ∧ FloatCode.canon FloatCode.negZero = 0) ∨
    (x = .float FloatCode.negNan ∧ FloatCode.canon FloatCode.negNan = FloatCode.nan) ∨
    ∃ c, x = .float c ∧ FloatCode.canon c = c ∧ c ≠ FloatCode.negZero ∧ c ≠ FloatCode.negNan ∧
      (FloatCode.canon (FloatCode.floor c) = FloatCode.floor c ∧
        FloatCode.canon (FloatCode.round c) = FloatCode.round c ∧
        FloatCode.canon (FloatCode.ceil c) = FloatCode.ceil c) := by
  cases x with
  | float c =>
    by_cases h : c = FloatCode.negZero
    · exact .inr (.inl ⟨by rw [h], FloatCode.canon_negZero'⟩)
    · by_cases h' : c = FloatCode.negNan
      · exact .inr (.inr (.inl ⟨by rw [h'], FloatCode.canon_negNan'⟩))
      · have e0 : ¬ c = fp64.negZero := h
        have e1 : ¬ c = fp64.negNan := h'
        have hc : FloatCode.canon c = c := by simp [FloatCode.canon, FloatFormat.canon, e0, e1]
        exact .inr (.inr (.inr ⟨c, rfl, hc, h, h',
          FloatCode.canon_floor hc, FloatCode.canon_round hc, FloatCode.canon_ceil hc⟩))
  | _ => exact .inl rfl

/-! A value that is not a double compares with a double as NULL, and is no
double: the generated proofs' lemmas for an argument they do not split. -/

theorem BinFn.apply_eq_nondouble_l {x : Value} (hx : x.isDouble = false) (c : Int) :
    BinFn.apply .eq x (.float c) = .null := by
  cases x <;> first | rfl | simp [Value.isDouble] at hx

theorem BinFn.apply_eq_nondouble_r {x : Value} (hx : x.isDouble = false) (c : Int) :
    BinFn.apply .eq (.float c) x = .null := by
  cases x <;> first | rfl | simp [Value.isDouble] at hx

theorem BinFn.apply_lt_nondouble_l {x : Value} (hx : x.isDouble = false) (c : Int) :
    BinFn.apply .lt x (.float c) = .null := by
  cases x <;> first | rfl | simp [Value.isDouble] at hx

theorem BinFn.apply_lt_nondouble_r {x : Value} (hx : x.isDouble = false) (c : Int) :
    BinFn.apply .lt (.float c) x = .null := by
  cases x <;> first | rfl | simp [Value.isDouble] at hx

omit [Boxes.Ambient] in
theorem Value.isNum_float_nondouble {x : Value} (hx : x.isDouble = false) :
    x.isNum .float = false := by
  cases x <;> first | rfl | simp [Value.isDouble] at hx

/-! ## Agreeing outcomes -/

omit [Boxes.Ambient] in
theorem Outcome.agree_bind {o o' : Outcome} {g h : Value → Outcome} (ho : Outcome.Agree o o')
    (hg : ∀ v, Outcome.Agree (g v) (h v)) : Outcome.Agree (o >>= g) (o' >>= h) :=
  match o, o', ho with
  | .error _, .error _, _ => trivial
  | .ok v, .ok w, ho => by
    simp only [Outcome.Agree] at ho; subst ho; exact hg v

omit [Boxes.Ambient] in
theorem Outcome.agree_err {o o' : Outcome} (h : o.Agree o') : o.err?.isSome = o'.err?.isSome := by
  cases o <;> cases o' <;> simp_all [Outcome.Agree, Outcome.err?]

omit [Boxes.Ambient] in
theorem Outcome.agree_val {o o' : Outcome} (h : o.Agree o') : o.val = o'.val := by
  cases o <;> cases o' <;> simp_all [Outcome.Agree, Outcome.val]

omit [Boxes.Ambient] in
theorem findSome?_isSome_congr {xs : List Value} {f g : Value → Option Issue}
    (h : ∀ x ∈ xs, (f x).isSome = (g x).isSome) :
    (xs.findSome? f).isSome = (xs.findSome? g).isSome := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    simp only [List.findSome?_cons]
    have := h x (List.mem_cons_self ..)
    have ih := ih fun y hy => h y (List.mem_cons_of_mem x hy)
    cases hf : f x <;> cases hg : g x <;> simp_all

omit [Boxes.Ambient] in
/-- Lambdas that agree on the list's elements give agreeing outcomes. -/
theorem HoFn.applyP_agree (f : HoFn) (v : Value) {p q : Value → Outcome}
    (h : ∀ x ∈ v.elems, Outcome.Agree (p x) (q x)) : Outcome.Agree (f.applyP v p) (f.applyP v q) := by
  have hs := findSome?_isSome_congr (xs := v.elems) (fun x hx => Outcome.agree_err (h x hx))
  unfold HoFn.applyP
  cases hp : v.elems.findSome? (fun x => (p x).err?) <;>
    cases hq : v.elems.findSome? (fun x => (q x).err?) <;> simp_all [Outcome.Agree]
  exact HoFn.apply_congr f v fun x hx => Outcome.agree_val (h x hx)

/-! ## A profile's values -/

/-- A profile's values, where it does not raise: what an engine computes. -/
def Profile.impl (p : Profile) : Impl :=
  ⟨fun f v => (p.un f v).val, fun f v w => (p.bin f v w).val⟩

/-! ## Plans that may raise

A plan `verify` cannot prove error-free still runs, and raises where an
operation goes wrong under the profile. What holds for it is **partial
correctness**: the run gives `Rel.eval`'s rows, or raises.

* `Expr.Exact p t e`: `t`, run with `p`'s functions, computes `e`'s value on
  every row where it does not raise.
* `Rel.Raises p cat t`: some expression of `t` raises on a row `Rel.eval cat p.impl`
  evaluates it on.
* `Rel.evalI_mapExprs`: a plan whose expressions are each `Exact` computes
  `Rel.eval`'s rows unless it raises.

No guard elimination is involved, so this needs neither a contract nor
`looseSub`. An engine may evaluate an expression on fewer rows than
`Rel.eval cat p.impl` (a hash join tries its condition only on pairs whose keys match,
a pushed-down filter drops rows first); that skips evaluations without
changing a value, which is the engine's own correctness, trusted as before. -/

/-- **Evaluating without errors under a profile is evaluating with any
functions that give its values**: `I`, agreeing with `p` on every call that does
not raise, whatever it gives on one that does (`Profile.impl`'s `NULL`, an
engine's own value). -/
theorem Expr.eval_of_evalP {p : Profile} {I : Impl}
    (hu : ∀ f v w, p.un f v = .ok w → I.un f v = w)
    (hb : ∀ f v w x, p.bin f v w = .ok x → I.bin f v w = x) :
    ∀ {e : Expr} {row : Row} {v : Value}, e.evalP p row = .ok v → e.eval row I = v
  | .lit _, _, _, h | .field _, _, _, h => by
    simp only [Expr.evalP, Except.ok.injEq] at h; subst h; rfl
  | .un f a, row, v, h => by
    cases ha : a.evalP p row with
    | error k => simp [Expr.evalP, ha, bind, Except.bind] at h
    | ok x =>
      simp only [Expr.evalP, ha, bind, Except.bind] at h
      simp only [Expr.eval]; rw [eval_of_evalP hu hb ha]; exact hu f x v h
  | .bin f a b, row, v, h => by
    cases ha : a.evalP p row with
    | error k => simp [Expr.evalP, ha, bind, Except.bind] at h
    | ok x =>
      cases hb' : b.evalP p row with
      | error k => simp [Expr.evalP, ha, hb', bind, Except.bind] at h
      | ok y =>
        simp only [Expr.evalP, ha, hb', bind, Except.bind] at h
        simp only [Expr.eval]; rw [eval_of_evalP hu hb ha, eval_of_evalP hu hb hb']
        exact hb f x y v h
  | .ifThen c t e, row, v, h => by
    cases hc : c.evalP p row with
    | error k => simp [Expr.evalP, hc, bind, Except.bind] at h
    | ok x =>
      simp only [Expr.evalP, hc, bind, Except.bind] at h
      simp only [Expr.eval, eval_of_evalP hu hb hc]
      split
      · rename_i hx; simp only [hx, ↓reduceIte] at h; exact eval_of_evalP hu hb h
      · rename_i hx
        simp only [hx, Bool.false_eq_true, ↓reduceIte] at h; exact eval_of_evalP hu hb h
  | .hof f l b, row, v, h => by
    cases hl : l.evalP p row with
    | error k => simp [Expr.evalP, hl, bind, Except.bind] at h
    | ok w =>
      simp only [Expr.evalP, hl, bind, Except.bind, HoFn.applyP] at h
      split at h
      · cases h
      · rename_i hn
        simp only [Except.ok.injEq] at h; subst h
        simp only [Expr.eval, eval_of_evalP hu hb hl]
        refine HoFn.apply_congr f _ fun x hx => ?_
        have := (List.findSome?_eq_none_iff.mp hn) x hx
        cases hbx : b.evalP p (x :: row) with
        | error k => simp [hbx, Outcome.err?] at this
        | ok y => rw [eval_of_evalP hu hb hbx]; rfl

/-- Evaluating without errors under a profile is evaluating with its
functions. -/
theorem Expr.evalI_of_evalP {p : Profile} {e : Expr} {row : Row} {v : Value}
    (h : e.evalP p row = .ok v) : e.eval row p.impl = v :=
  Expr.eval_of_evalP (fun _ _ _ hu => by simp only [Profile.impl, hu, Outcome.val])
    (fun _ _ _ _ hb => by simp only [Profile.impl, hb, Outcome.val]) h

/-- Where the reference does not raise, its value is `eval`'s. -/
theorem Expr.evalP_reference_ok {e : Expr} {row : Row} {v : Value}
    (h : e.evalP Profile.reference row = .ok v) : v = e.eval row := by
  rw [Expr.evalP_reference] at h
  unfold Expr.refOutcome at h
  split at h
  · cases h
  · simp only [Except.ok.injEq] at h; exact h.symm

/-- `t`, run with `p`'s functions, computes `e` on every row where it does
not raise. -/
def Expr.Exact (p : Profile) (t e : Expr) : Prop :=
  ∀ row v, t.evalP p row = .ok v → t.eval row p.impl = e.eval row

theorem Expr.reference_exact (e : Expr) : Expr.Exact Profile.reference e e :=
  fun _ _ h => (evalI_of_evalP h).trans (evalP_reference_ok h)

/-! ### Relations -/

/-- `f` applied to a measure's argument and filter. -/
def Measure.mapExpr (f : Expr → Expr) (m : Measure) : Measure :=
  { m with arg := f m.arg, filter := m.filter.map f }

/-- `f` applied to every expression of a plan (window functions, whose
arguments are columns, are left as they are). -/
def Rel.mapExprs (f : Expr → Expr) : Rel → Rel
  | .read t => .read t
  | .values n rows => .values n rows
  | .filter r c => .filter (r.mapExprs f) (f c)
  | .project r es => .project (r.mapExprs f) (es.map f)
  | .emit r m => .emit (r.mapExprs f) m
  | .cross a b => .cross (a.mapExprs f) (b.mapExprs f)
  | .join a b ty on => .join (a.mapExprs f) (b.mapExprs f) ty (f on)
  | .fetch r o c => .fetch (r.mapExprs f) o c
  | .unionAll a b => .unionAll (a.mapExprs f) (b.mapExprs f)
  | .window r part sort fns => .window (r.mapExprs f) part sort fns
  | .semi a b anti on => .semi (a.mapExprs f) (b.mapExprs f) anti (f on)
  | .orderBy r keys => .orderBy (r.mapExprs f) keys
  | .distinct r => .distinct (r.mapExprs f)
  | .aggregate r gs ms => .aggregate (r.mapExprs f) (gs.map f) (ms.map (Measure.mapExpr f))
  | .unnest r c => .unnest (r.mapExprs f) c

/-- The expressions `Rel.mapExprs` maps: conditions, projections, grouping
keys and the measures' expressions (`Measure.exprs`). -/
def Rel.mappedExprs : Rel → List Expr
  | .read _ | .values _ _ => []
  | .filter r c => c :: r.mappedExprs
  | .project r es => es ++ r.mappedExprs
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ =>
    r.mappedExprs
  | .cross a b | .unionAll a b => a.mappedExprs ++ b.mappedExprs
  | .join a b _ on | .semi a b _ on => on :: (a.mappedExprs ++ b.mappedExprs)
  | .aggregate r gs ms => gs ++ ms.flatMap Measure.exprs ++ r.mappedExprs

omit [Boxes.Ambient] in
theorem Rel.arity_mapExprs (f : Expr → Expr) (cat : Catalog) :
    ∀ r : Rel, (r.mapExprs f).arity cat = r.arity cat
  | .read _ | .values _ _ => rfl
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => by
    simp [mapExprs, arity, arity_mapExprs f cat r]
  | .project r es | .window r _ _ es => by simp [mapExprs, arity, arity_mapExprs f cat r]
  | .emit _ _ | .aggregate _ _ _ => by simp [mapExprs, arity]
  | .cross a b | .join a b _ _ => by simp [mapExprs, arity, arity_mapExprs f cat a, arity_mapExprs f cat b]
  | .unionAll a _ | .semi a _ _ _ => by simp [mapExprs, arity, arity_mapExprs f cat a]

/-- An expression that raises under `p` on `row`. -/
def Expr.RaisesOn (p : Profile) (row : Row) (e : Expr) : Prop := (e.evalP p row).err?.isSome

omit [Boxes.Ambient] in
theorem Expr.ok_of_not_raises {p : Profile} {row : Row} {e : Expr} (h : ¬e.RaisesOn p row) :
    ∃ v, e.evalP p row = .ok v := by
  cases he : e.evalP p row with
  | error k => simp [Expr.RaisesOn, he, Outcome.err?] at h
  | ok v => exact ⟨v, rfl⟩

/-- An exact expression that does not raise computes the reference's value. -/
theorem Expr.Exact.eq {p : Profile} {t e : Expr} (hx : Expr.Exact p t e) {row : Row}
    (h : ¬t.RaisesOn p row) : t.eval row p.impl = e.eval row := by
  obtain ⟨v, hv⟩ := Expr.ok_of_not_raises h
  exact hx row v hv

/-- `t` computes `e`'s value on `row` wherever it does not raise there. -/
def Expr.ExactAt (p : Profile) (t e : Expr) (row : Row) : Prop :=
  ∀ v, t.evalP p row = .ok v → t.eval row p.impl = e.eval row

theorem Expr.ExactAt.eq {p : Profile} {t e : Expr} {row : Row} (hx : Expr.ExactAt p t e row)
    (h : ¬t.RaisesOn p row) : t.eval row p.impl = e.eval row := by
  obtain ⟨v, hv⟩ := Expr.ok_of_not_raises h
  exact hx v hv

/-- **Some expression raises** on a row `Rel.eval cat p.impl` evaluates it on. -/
def Rel.Raises (p : Profile) (cat : Catalog) : Rel → Prop
  | .read _ | .values _ _ => False
  | .filter r c => r.Raises p cat ∨ ∃ row ∈ r.eval cat p.impl, c.RaisesOn p row
  | .project r es => r.Raises p cat ∨ ∃ row ∈ r.eval cat p.impl, ∃ e ∈ es, e.RaisesOn p row
  | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _ | .distinct r | .unnest r _ =>
    r.Raises p cat
  | .cross a b | .unionAll a b => a.Raises p cat ∨ b.Raises p cat
  | .join a b _ on | .semi a b _ on => a.Raises p cat ∨ b.Raises p cat ∨
      ∃ x ∈ a.eval cat p.impl, ∃ y ∈ b.eval cat p.impl, on.RaisesOn p (x ++ y)
  | .aggregate r gs ms => r.Raises p cat ∨
      ∃ row ∈ r.eval cat p.impl, ∃ e ∈ gs ++ ms.flatMap Measure.exprs, e.RaisesOn p row

/-- `R` holds of every row the reference evaluates an expression of the plan
on: the input rows of a filter, a projection and an aggregate, and the pairs
of a join. `Rel.exprRows_true` gives it for `R := True`, and
`Rel.exprRows_dbl` for rows of doubles (ruling 250). -/
def Rel.ExprRows (R : Row → Prop) (cat : Catalog) : Rel → Prop
  | .read _ | .values _ _ => True
  | .filter r _ | .project r _ | .aggregate r _ _ => r.ExprRows R cat ∧ ∀ row ∈ r.eval cat, R row
  | .emit r _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ | .fetch r _ _ =>
    r.ExprRows R cat
  | .cross a b | .unionAll a b => a.ExprRows R cat ∧ b.ExprRows R cat
  | .join a b _ _ | .semi a b _ _ =>
    a.ExprRows R cat ∧ b.ExprRows R cat ∧ ∀ x ∈ a.eval cat, ∀ y ∈ b.eval cat, R (x ++ y)

theorem Rel.exprRows_true (cat : Catalog) : ∀ r : Rel, r.ExprRows (fun _ => True) cat
  | .read _ | .values _ _ => trivial
  | .filter r _ | .project r _ | .aggregate r _ _ => ⟨exprRows_true cat r, fun _ _ => trivial⟩
  | .emit r _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ | .fetch r _ _ =>
    exprRows_true cat r
  | .cross a b | .unionAll a b => ⟨exprRows_true cat a, exprRows_true cat b⟩
  | .join a b _ _ | .semi a b _ _ => ⟨exprRows_true cat a, exprRows_true cat b, fun _ _ _ _ => trivial⟩

/-- `P` holds of each expression of the plan at every row the reference evaluates it on: a
filter's condition, a projection's expressions and an aggregate's keys and measures at their
input's rows, a join's condition at its pairs. `Rel.ExprRows` with the expression in the
predicate (`Rel.exprRowsAt_of`), as a per-node description of the input gives (ruling 296). -/
def Rel.ExprRowsAt (P : Expr → Row → Prop) (cat : Catalog) : Rel → Prop
  | .read _ | .values _ _ => True
  | .filter r c => r.ExprRowsAt P cat ∧ ∀ row ∈ r.eval cat, P c row
  | .project r es => r.ExprRowsAt P cat ∧ ∀ row ∈ r.eval cat, ∀ e ∈ es, P e row
  | .aggregate r gs ms =>
    r.ExprRowsAt P cat ∧ ∀ row ∈ r.eval cat, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, P e row
  | .emit r _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ | .fetch r _ _ =>
    r.ExprRowsAt P cat
  | .cross a b | .unionAll a b => a.ExprRowsAt P cat ∧ b.ExprRowsAt P cat
  | .join a b _ on | .semi a b _ on =>
    a.ExprRowsAt P cat ∧ b.ExprRowsAt P cat ∧ ∀ x ∈ a.eval cat, ∀ y ∈ b.eval cat, P on (x ++ y)

theorem Rel.exprRowsAt_of {Q : Expr → Prop} {R : Row → Prop} {cat : Catalog} :
    ∀ {r : Rel}, r.ExprRows R cat → (∀ e ∈ r.mappedExprs, Q e) →
      r.ExprRowsAt (fun e row => Q e ∧ R row) cat
  | .read _, _, _ | .values _ _, _, _ => trivial
  | .filter _ c, hR, hQ => ⟨exprRowsAt_of hR.1 fun e he => hQ e (List.mem_cons_of_mem _ he),
      fun row hr => ⟨hQ c (List.mem_cons_self ..), hR.2 row hr⟩⟩
  | .project _ _, hR, hQ => ⟨exprRowsAt_of hR.1 fun e he => hQ e (List.mem_append_right _ he),
      fun row hr e he => ⟨hQ e (List.mem_append_left _ he), hR.2 row hr⟩⟩
  | .aggregate _ _ _, hR, hQ => ⟨exprRowsAt_of hR.1 fun e he => hQ e (List.mem_append_right _ he),
      fun row hr e he => ⟨hQ e (List.mem_append_left _ he), hR.2 row hr⟩⟩
  | .emit r _, hR, hQ | .orderBy r _, hR, hQ | .distinct r, hR, hQ | .unnest r _, hR, hQ
  | .window r _ _ _, hR, hQ | .fetch r _ _, hR, hQ => exprRowsAt_of (r := r) hR hQ
  | .cross _ _, hR, hQ | .unionAll _ _, hR, hQ =>
    ⟨exprRowsAt_of hR.1 fun e he => hQ e (List.mem_append_left _ he),
      exprRowsAt_of hR.2 fun e he => hQ e (List.mem_append_right _ he)⟩
  | .join _ _ _ on, hR, hQ | .semi _ _ _ on, hR, hQ =>
    ⟨exprRowsAt_of hR.1 fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_left _ he)),
      exprRowsAt_of hR.2.1 fun e he => hQ e (List.mem_cons_of_mem _ (List.mem_append_right _ he)),
      fun x hx y hy => ⟨hQ on (List.mem_cons_self ..), hR.2.2 x hx y hy⟩⟩

/-- `Rel.ExprRowsAt` of a weaker predicate, given a fact `Q` of each expression of the plan. -/
theorem Rel.ExprRowsAt.imp_mapped {P P' : Expr → Row → Prop} {Q : Expr → Prop} {cat : Catalog}
    (himp : ∀ e row, Q e → P e row → P' e row) :
    ∀ {r : Rel}, r.ExprRowsAt P cat → (∀ e ∈ r.mappedExprs, Q e) → r.ExprRowsAt P' cat
  | .read _, _, _ | .values _ _, _, _ => trivial
  | .filter _ c, hP, hQ =>
    ⟨Rel.ExprRowsAt.imp_mapped himp hP.1 fun e he => hQ e (List.mem_cons_of_mem _ he),
      fun row hr => himp c row (hQ c (List.mem_cons_self ..)) (hP.2 row hr)⟩
  | .project _ _, hP, hQ =>
    ⟨Rel.ExprRowsAt.imp_mapped himp hP.1 fun e he => hQ e (List.mem_append_right _ he),
      fun row hr e he => himp e row (hQ e (List.mem_append_left _ he)) (hP.2 row hr e he)⟩
  | .aggregate _ _ _, hP, hQ =>
    ⟨Rel.ExprRowsAt.imp_mapped himp hP.1 fun e he => hQ e (List.mem_append_right _ he),
      fun row hr e he => himp e row (hQ e (List.mem_append_left _ he)) (hP.2 row hr e he)⟩
  | .emit r _, hP, hQ | .orderBy r _, hP, hQ | .distinct r, hP, hQ | .unnest r _, hP, hQ
  | .window r _ _ _, hP, hQ | .fetch r _ _, hP, hQ => Rel.ExprRowsAt.imp_mapped himp (r := r) hP hQ
  | .cross _ _, hP, hQ | .unionAll _ _, hP, hQ =>
    ⟨Rel.ExprRowsAt.imp_mapped himp hP.1 fun e he => hQ e (List.mem_append_left _ he),
      Rel.ExprRowsAt.imp_mapped himp hP.2 fun e he => hQ e (List.mem_append_right _ he)⟩
  | .join _ _ _ on, hP, hQ | .semi _ _ _ on, hP, hQ =>
    ⟨Rel.ExprRowsAt.imp_mapped himp hP.1 fun e he =>
        hQ e (List.mem_cons_of_mem _ (List.mem_append_left _ he)),
      Rel.ExprRowsAt.imp_mapped himp hP.2.1 fun e he =>
        hQ e (List.mem_cons_of_mem _ (List.mem_append_right _ he)),
      fun x hx y hy => himp on _ (hQ on (List.mem_cons_self ..)) (hP.2.2 x hx y hy)⟩

theorem leftJoinRowI_map {I : Impl} {on on' : Expr} {n : Nat} {ys : Relation} {x : Row}
    (h : ∀ y ∈ ys, on'.eval (x ++ y) I = on.eval (x ++ y)) :
    leftJoinRow on' n ys x I = leftJoinRow on n ys x := by
  have : ((ys.map (x ++ ·)).filter fun row => (on'.eval row I).isTrue) =
      (ys.map (x ++ ·)).filter fun row => (on.eval row).isTrue :=
    List.filter_congr fun row hr => by
      obtain ⟨y, hy, rfl⟩ := List.mem_map.mp hr
      rw [h y hy]
  simp only [leftJoinRow, this]

theorem hasMatchI_map {I : Impl} {on on' : Expr} {x : Row} :
    ∀ {ys : Relation}, (∀ y ∈ ys, on'.eval (x ++ y) I = on.eval (x ++ y)) →
      hasMatch on' ys x I = hasMatch on ys x
  | [], _ => rfl
  | y :: ys, h => by
    have ih := hasMatchI_map (ys := ys) fun z hz => h z (by simp [hz])
    simp only [hasMatch, List.any_cons] at ih ⊢
    rw [h y (by simp), ih]

omit [Boxes.Ambient] in
theorem Measure.mapExpr_exprs (f : Expr → Expr) (m : Measure) :
    (m.mapExpr f).exprs = f m.arg :: m.filter.toList.map f ++ m.sort.map (.field ·.col) := by
  cases h : m.filter <;> simp [Measure.mapExpr, Measure.exprs, h]

theorem aggregateEvalI_map {I : Impl} {f : Expr → Expr} {gs : List Expr} {ms : List Measure}
    {rows : Relation}
    (h : ∀ row ∈ rows, ∀ e ∈ gs ++ ms.flatMap Measure.exprs, (f e).eval row I = e.eval row) :
    aggregateEval (gs.map f) (ms.map (Measure.mapExpr f)) rows I = aggregateEval gs ms rows := by
  have hk : ∀ row ∈ rows, groupKey (gs.map f) row I = groupKey gs row := fun row hr => by
    simp only [groupKey, List.map_map]
    exact List.map_congr_left fun g hg => h row hr g (List.mem_append_left _ hg)
  have hin : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      (m.mapExpr f).inputs sub I = m.inputs sub := by
    intro m hm sub hsub
    have he : ∀ row ∈ sub, ∀ e ∈ m.exprs, (f e).eval row I = e.eval row := fun row hr e he =>
      h row (hsub row hr) e (List.mem_append_right _ (List.mem_flatMap.mpr ⟨m, hm, he⟩))
    have hkept : (m.mapExpr f).kept sub I = m.kept sub := by
      cases hc : m.filter with
      | none => simp only [Measure.kept, Measure.mapExpr, hc, Option.map_none]
      | some c =>
        simp only [Measure.kept, Measure.mapExpr, hc, Option.map_some]
        exact List.filter_congr fun row hr => by
          rw [he row hr c (by simp [Measure.exprs, hc])]
    have hsub' : ∀ row ∈ m.kept sub, row ∈ sub := fun row hr => by
      unfold Measure.kept at hr; split at hr
      · exact hr
      · exact (List.mem_filter.mp hr).1
    simp only [Measure.inputs, hkept]
    have : (m.mapExpr f).distinct = m.distinct := rfl
    rw [this, List.map_congr_left fun row hr =>
      (show (m.mapExpr f).arg.eval row I = m.arg.eval row from
        he row (hsub' row hr) m.arg (by simp [Measure.exprs]))]
  have hm : ∀ m ∈ ms, ∀ sub : Relation, (∀ row ∈ sub, row ∈ rows) →
      (m.mapExpr f).eval sub I = m.eval sub := by
    intro m hm sub hsub
    have hfn : (m.mapExpr f).fn = m.fn := rfl
    have hsort : (m.mapExpr f).sort = m.sort := rfl
    cases hf : m.fn
    all_goals simp only [Measure.eval, hfn, hsort, hf]
    case collect => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case pick => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case concat => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    case mode => rw [hin m hm _ fun row hr => hsub row (List.mem_mergeSort.mp hr)]
    all_goals rw [hin m hm sub hsub]
  unfold aggregateEval
  simp only [List.isEmpty_map]
  split
  · simp only [List.map_map]
    exact congrArg (fun x => [x]) (List.map_congr_left fun m hmm => hm m hmm rows fun _ h => h)
  · rw [List.map_congr_left hk]
    refine List.map_congr_left fun k _ => ?_
    have hf : groupRows (gs.map f) rows k I = groupRows gs rows k :=
      List.filter_congr fun row hr => by rw [hk row hr]
    rw [hf, List.map_map]
    exact congrArg (k ++ ·) (List.map_congr_left fun m hmm =>
      hm m hmm _ fun _ hr => (List.mem_filter.mp hr).1)

/-- **A plan whose expressions are exact on the rows they are evaluated on computes
`Rel.eval`'s rows unless it raises**: `f` exact on each expression of the plan at each row
`P` holds of, and `P` holds of every row the plan evaluates each expression on
(`Rel.ExprRowsAt`), as a per-node description of its input gives (ruling 296). `f` must keep
columns as they are (a measure's sort keys). -/
theorem Rel.evalI_mapExprs_at {p : Profile} {f : Expr → Expr} {P : Expr → Row → Prop}
    (hx : ∀ e row, P e row → Expr.ExactAt p (f e) e row)
    (hf : ∀ i, f (.field i) = .field i) {cat : Catalog} :
    ∀ {r : Rel}, r.ExprRowsAt P cat → ¬(r.mapExprs f).Raises p cat →
      (r.mapExprs f).eval cat p.impl = r.eval cat
  | .read _, _, _ | .values _ _, _, _ => rfl
  | .filter r c, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_at hx hf (r := r) hR.1 h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih]
    exact List.filter_congr fun row hr => by rw [(hx c row (hR.2 row hr)).eq (h2 row hr)]
  | .project r es, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_at hx hf (r := r) hR.1 h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih, List.map_map]
    exact List.map_congr_left fun row hr => congrArg (row ++ ·) (List.map_congr_left fun e he =>
      (hx e row (hR.2 row hr e he)).eq (h2 row hr (f e) (List.mem_map_of_mem he)))
  | .emit r _, hR, h | .orderBy r _, hR, h | .distinct r, hR, h
  | .unnest r _, hR, h | .window r _ _ _, hR, h => by
    simp only [mapExprs, Raises] at h
    simp only [mapExprs, eval, evalI_mapExprs_at hx hf (r := r) hR h]
  | .fetch r _ cnt, hR, h => by
    simp only [mapExprs, Raises] at h
    have ih := evalI_mapExprs_at hx hf (r := r) hR h
    cases cnt <;> simp only [mapExprs, eval, ih]
  | .cross a b, hR, h | .unionAll a b, hR, h => by
    simp only [mapExprs, Raises, not_or] at h
    simp only [mapExprs, eval,
      evalI_mapExprs_at hx hf (r := a) hR.1 h.1,
      evalI_mapExprs_at hx hf (r := b) hR.2 h.2]
  | .join a b .inner on, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_at hx hf (r := a) hR.1 h.1
    have ihb := evalI_mapExprs_at hx hf (r := b) hR.2.1 h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb]
    exact List.filter_congr fun row hr => by
      obtain ⟨x, hx', y, hy, rfl⟩ := mem_crossRows.mp hr
      rw [(hx on _ (hR.2.2 x hx' y hy)).eq (h2 x hx' y hy)]
  | .join a b .left on, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_at hx hf (r := a) hR.1 h.1
    have ihb := evalI_mapExprs_at hx hf (r := b) hR.2.1 h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb, arity_mapExprs]
    exact flatMap_congr fun x hx' => leftJoinRowI_map fun y hy =>
      (hx on _ (hR.2.2 x hx' y hy)).eq (h2 x hx' y hy)
  | .semi a b _ on, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have iha := evalI_mapExprs_at hx hf (r := a) hR.1 h.1
    have ihb := evalI_mapExprs_at hx hf (r := b) hR.2.1 h.2.1
    have h2 := h.2.2; rw [iha, ihb] at h2
    simp only [mapExprs, eval, iha, ihb]
    exact List.filter_congr fun x hx' => by
      rw [hasMatchI_map fun y hy => (hx on _ (hR.2.2 x hx' y hy)).eq (h2 x hx' y hy)]
  | .aggregate r gs ms, hR, h => by
    simp only [mapExprs, Raises, not_or, not_exists, not_and] at h
    have ih := evalI_mapExprs_at hx hf (r := r) hR.1 h.1
    have h2 := h.2; rw [ih] at h2
    simp only [mapExprs, eval, ih]
    refine aggregateEvalI_map fun row hr e he => ?_
    have hPe := hR.2 row hr e he
    have hmem : ∀ e' ∈ gs.map f ++ (ms.map (Measure.mapExpr f)).flatMap Measure.exprs,
        ¬e'.RaisesOn p row := h2 row hr
    simp only [List.mem_append, List.mem_flatMap] at he
    rcases he with he | ⟨m, hm, he⟩
    · exact (hx e row hPe).eq (hmem _ (List.mem_append_left _ (List.mem_map_of_mem he)))
    · have hin : ∀ e' ∈ (m.mapExpr f).exprs, ¬e'.RaisesOn p row := fun e' he' =>
        hmem e' (List.mem_append_right _ (List.mem_flatMap.mpr ⟨_, List.mem_map_of_mem hm, he'⟩))
      rw [Measure.mapExpr_exprs] at hin
      simp only [Measure.exprs, List.mem_cons, List.mem_append, List.mem_map] at he
      rcases he with (rfl | he) | ⟨k, _, rfl⟩
      · exact (hx _ row hPe).eq (hin _ (List.mem_cons_self ..))
      · exact (hx e row hPe).eq
          (hin _ (List.mem_cons_of_mem _ (List.mem_append_left _ (List.mem_map_of_mem he))))
      · rw [hf]; rfl


/-- **A plan whose expressions are exact computes `Rel.eval`'s rows unless it
raises.** `f` need only be exact on the expressions `Q` holds of, and `Q`
holds of every expression the plan maps (`Rel.mappedExprs`): a partial
lowering is exact on the expressions it has templates for. `f` need only be
exact on rows `R` holds of, and `R` holds of every row the plan evaluates an
expression on (`Rel.ExprRows`): a lowering stated on rows of doubles. `f` must keep
columns as they are (a measure's sort keys). -/
theorem Rel.evalI_mapExprs_rows {p : Profile} {f : Expr → Expr} {Q : Expr → Prop}
    {R : Row → Prop} (hx : ∀ e, Q e → ∀ row, R row → Expr.ExactAt p (f e) e row)
    (hf : ∀ i, f (.field i) = .field i) {cat : Catalog} {r : Rel} (hR : r.ExprRows R cat)
    (hQ : ∀ e ∈ r.mappedExprs, Q e) (h : ¬(r.mapExprs f).Raises p cat) :
    (r.mapExprs f).eval cat p.impl = r.eval cat :=
  evalI_mapExprs_at (P := fun e row => Q e ∧ R row) (fun e row h => hx e h.1 row h.2) hf
    (exprRowsAt_of hR hQ) h

/-- **A plan of exact expressions computes `Rel.eval`'s rows unless it
raises.** `f` must keep columns as they are (a measure's sort keys). -/
theorem Rel.evalI_mapExprs_on {p : Profile} {f : Expr → Expr} {Q : Expr → Prop}
    (hx : ∀ e, Q e → Expr.Exact p (f e) e) (hf : ∀ i, f (.field i) = .field i) {cat : Catalog}
    {r : Rel} (hQ : ∀ e ∈ r.mappedExprs, Q e) (h : ¬(r.mapExprs f).Raises p cat) :
    (r.mapExprs f).eval cat p.impl = r.eval cat :=
  evalI_mapExprs_rows (R := fun _ => True) (fun e he row _ v hv => hx e he row v hv) hf
    (exprRows_true cat r) hQ h

theorem Rel.evalI_mapExprs {p : Profile} {f : Expr → Expr} (hx : ∀ e, Expr.Exact p (f e) e)
    (hf : ∀ i, f (.field i) = .field i) {cat : Catalog} {r : Rel}
    (h : ¬(r.mapExprs f).Raises p cat) : (r.mapExprs f).eval cat p.impl = r.eval cat :=
  evalI_mapExprs_on (Q := fun _ => True) (fun e _ => hx e) hf (fun _ _ => trivial) h

end Substrait
