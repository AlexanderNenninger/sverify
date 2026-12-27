import Lean.Elab.Term
import Sverify.Engines.DivideFirst
import Sverify.Engines.LoweringBounds
import Sverify.Engines.LoweringExport

/-!
# Exactness decisions as named kinds (#5015)

A plan whose expressions are all lowered by exact entries (`Rel.ExactOnB`) runs without its guards. An
`ExactKind` accepts more plans: it may rewrite the plan before the lowering, and decides on the plan
as written, given its inputs' descriptions, whether the rewritten one is lowered exactly. An engine's
entry selects at most one kind (`Lowering.ExactChoice`), until a theorem composes two.

What a kind asks of the engine is in two parts. `needs` is decided on the entries' `exact` flags. The
`Claim` is what no flag shows: an entry that isn't exact promises only that a value it gives is the
reference's (`BinEntry.agree`), and an engine that always raised would keep that promise. So the
entry proves the claim, and a manifest names the theorem.

There is one kind, `ExactKind.decimalAvg`: a decimal `AVG` divided first, and products of decimals
within 128 bits. Polars selects it.
-/

namespace Substrait

variable [Boxes.Ambient]

/-- **A kind of exactness decision**, for any engine whose lowering meets its `needs` and `Claim`. It reads
the lowering by its view, so a compiled entry and a manifest that is loaded are decided by one function. -/
structure ExactKind where
  /-- The name an entry's manifest selects it by. -/
  name : String
  /-- The plan the engine lowers, of the plan as written. -/
  rewrite : Rel → Rel
  /-- What the rewrite adds to a plan's written form that no front end writes: a function of the written
  form with its arity, and what it computes of its arguments, for the engine's writer to render through
  its own entries. -/
  calls : List (String × Nat × Expr)
  /-- The rewrite gives the same rows on every catalog. -/
  same : ∀ (cat : Catalog) (r : Rel), (rewrite r).eval cat = r.eval cat
  /-- It raises nowhere the plan does not. -/
  not_raises : ∀ {cat : Catalog} {r : Rel}, ¬r.Raises Profile.reference cat →
    ¬(rewrite r).Raises Profile.reference cat
  /-- What it asks of the entries, by their `exact` flags. -/
  needs : LoweringView → Bool
  /-- What it asks of the engine that no flag shows. -/
  Claim : ∀ {p : Profile}, Lowering p → Prop
  /-- The decision, on the plan as written. -/
  decide : LoweringView → Catalog → (String → List AVal) → (String → List Fact) → WindowKeys → Rel → Bool
  /-- A view that states no more gives no more: its yes is a yes of the fuller one. -/
  mono : ∀ {V W : LoweringView}, V.Within W → ∀ {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {T : WindowKeys} {r : Rel}, decide V cat A F T r = true →
      decide W cat A F T r = true
  /-- A plan it accepts, rewritten, is lowered exactly on the rows each expression is evaluated on. -/
  sound : ∀ {p : Profile} {L : Lowering p}, needs L.view = true → Claim L →
    ∀ {cat : Catalog}, cat.WF → ∀ {A : String → List AVal} {F : String → List Fact},
    (∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row) →
    (∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) → ∀ {T : WindowKeys}, T.SoundAll cat →
    ∀ {r : Rel}, r.WF cat → r.Small cat → decide L.view cat A F T r = true →
      (rewrite r).ExprRowsAt (fun e row => L.ExactRow e row) cat
  /-- The rewrite leaves alone a plan lowered by exact entries, so the two decisions speak of one
  lowered plan. -/
  fixed : ∀ {p : Profile} {L : Lowering p}, needs L.view = true → ∀ {r : Rel},
    r.ExactOnB L = true → rewrite r = r
  /-- The plan written for an engine is its own rewrite, so the engine renders it as it is. -/
  written : ∀ (t : ProfileTable) (cat : Catalog) (r : Rel),
    rewrite ((rewrite r).enginePlan t cat) = (rewrite r).enginePlan t cat
  /-- The checks a run of the plan as written may stop on because the engine's entries are only what
  `Claim` says, where the reference has a value (ruling 578), each by its kind and operation as
  `sverify._stops` names them. It is a report about the engine, and no theorem reads it. -/
  stops : Catalog → (String → List AVal) → (String → List Fact) → WindowKeys → Rel → List (String × String)

/-- **The plan written for an engine is the one its claim names**, for a plan that exact entries alone
accept: the checker rewrites and then writes the shims, `Engine.RunsWritten` the other way round (ruling
585, A4). -/
theorem ExactKind.enginePlan_eq (k : ExactKind) {p : Profile} {L : Lowering p} (hn : k.needs L.view = true)
    {r : Rel} (h : r.ExactOnB L = true) (t : ProfileTable) (cat : Catalog) :
    (k.rewrite r).enginePlan t cat = k.rewrite (r.enginePlan t cat) := by
  have hw := k.written t cat r
  rw [k.fixed hn h] at hw ⊢
  exact hw.symm

/-- The kind's rows in an engine's lowering table, beside the engine's templates: `calls`, each `written`. -/
def ExactKind.rows (k : ExactKind) : List Lean.Json :=
  k.calls.map fun (fn, arity, e) => Lean.Json.mkObj [("fn", Lean.Json.str fn), ("arity", arity),
    ("written", true), ("template", LoweringExport.exprJson e)]

/-- The kind an engine's lowering selects, with the proof of its claim. -/
structure Lowering.ExactChoice {p : Profile} (L : Lowering p) where
  kind : ExactKind
  needs : kind.needs L.view = true
  claim : kind.Claim L
  /-- The theorem `claim` is, by name: `exact_choice%` writes both from one identifier, and
  `#check_engine_profiles` compares the name's statement with the claim. -/
  claimName : Lean.Name

open Lean Elab Term Meta in
/-- `exact_choice% kind thm`: the choice of `kind` whose claim is the constant `thm`. -/
elab "exact_choice% " kind:term:max thm:ident : term <= ty => do
  let n ← realizeGlobalConstNoOverloadWithInfo thm
  elabTermEnsuringType (← `(Lowering.ExactChoice.mk $kind rfl $(mkCIdent n) $(quote n))) ty

/-- **What a lowering's decimal product is claimed to be** where it can't be exact for every operand:
the reference's product where that is within `2¹²⁶ - 1`, and `NULL` for a `NULL` times `10⁴`. The
second doesn't follow from `BinEntry.strict`, which is about an argument that raises. -/
structure Lowering.ProductWithin {p : Profile} (L : Lowering p) : Prop where
  agrees : ∀ en, L.bin .dmul = some en → ∀ {x y : Value} {i j : Int}, x.unscaled? = some i →
    y.unscaled? = some j → -(2 ^ 126 - 1) ≤ i * j ∧ i * j ≤ 2 ^ 126 - 1 →
    (en.tmpl.evalP p [x, y]).Agree (Profile.reference.bin .dmul x y)
  null : ∀ en, L.bin .dmul = some en →
    (en.tmpl.evalP p [.null, .int 10000]).Agree (Profile.reference.bin .dmul .null (.int 10000))

/-! ## Products within 128 bits (ruling 296) -/

/-- The bounds of an abstract value of integers and decimals only (an integer's own, a
decimal's unscaled one), where both are finite. A value that may be NULL is left out: the
contracts ruling 296 serves read columns declared NOT NULL, and the template's NULL case
stays on the guarded branch. -/
def Decimal128.bounds? (a : AVal) : Option (Int × Int) :=
  if a.null || a.str || a.tt || a.ff || a.list || a.struct then none
  else match a.nk, a.int with
    | some .int, some ⟨some l, some h⟩ | some (.dec _), some ⟨some l, some h⟩ => some (l, h)
    | _, _ => none

/-- **Where a 128-bit product of decimals is exact** (ruling 296): the operands' descriptions bound
`|i · j|` by `2¹²⁶ - 1`. -/
def Decimal128.productSafe : BinFn → AVal → AVal → Bool
  | .dmul, a, b => match bounds? a, bounds? b with
    | some (l₁, h₁), some (l₂, h₂) =>
      decide (max l₁.natAbs h₁.natAbs * max l₂.natAbs h₂.natAbs ≤ 2 ^ 126 - 1)
    | _, _ => false
  | _, _, _ => false

omit [Boxes.Ambient] in
/-- A value `bounds?` describes is an integer or a decimal whose unscaled integer lies within
the bounds. -/
theorem Decimal128.bounds_mem {a : AVal} {l h : Int} (hb : Decimal128.bounds? a = some (l, h))
    {x : Value} (hx : a.Mem x) : ∃ i, x.unscaled? = some i ∧ l ≤ i ∧ i ≤ h := by
  unfold Decimal128.bounds? at hb
  split at hb
  · cases hb
  rename_i hf
  simp only [Bool.or_eq_true, not_or, Bool.not_eq_true] at hf
  obtain ⟨⟨⟨⟨⟨hn, hs⟩, ht⟩, hff⟩, hl⟩, hst⟩ := hf
  split at hb <;> (try cases hb) <;> rename_i hnk hint <;>
    cases x <;> simp_all [AVal.Mem, AVal.MemNum, Bound.Mem, NumKind.norm]

/-- **`Decimal128.productSafe` is sound** (ruling 296), by the engine's claim of its product: where
it accepts the operands' descriptions, the product of their unscaled integers is within
`2¹²⁶ - 1`. -/
theorem Decimal128.productSafe_agrees {p : Profile} {L : Lowering p} (hL : L.ProductWithin) :
    L.SafeAgrees Decimal128.productSafe := by
  intro f en ea eb x y hen hs hx hy _
  cases f <;> simp only [Decimal128.productSafe, Bool.false_eq_true] at hs
  split at hs
  · rename_i l₁ h₁ l₂ h₂ hb₁ hb₂
    obtain ⟨i, hi, hli, hih⟩ := Decimal128.bounds_mem hb₁ hx
    obtain ⟨j, hj, hlj, hjh⟩ := Decimal128.bounds_mem hb₂ hy
    have hM := of_decide_eq_true hs
    have hai : i.natAbs ≤ max l₁.natAbs h₁.natAbs := by omega
    have haj : j.natAbs ≤ max l₂.natAbs h₂.natAbs := by omega
    have hp : (i * j).natAbs ≤ 2 ^ 126 - 1 := by
      rw [Int.natAbs_mul]; exact Nat.le_trans (Nat.mul_le_mul hai haj) hM
    refine hL.agrees en hen hi hj ?_
    generalize i * j = m at hp
    omega
  · cases hs

/-! ## A decimal `AVG` divided first (rulings 321 and 355) -/

/-- Where the products of the divide-first quotient on columns `s` and `c` fit: a `ratio` fact
of the aggregate (its `SUM` is of as many integers as its `COUNT`, each within `[l, h]`,
ruling 321) with `max |l| |h| · 10⁴ ≤ 2¹²⁶ - 1`. -/
def DecimalAvg.quotientBounded (fs : List Fact) (s c : Nat) : Bool :=
  fs.any fun
    | .ratio s' c' ⟨some l, some h⟩ =>
      s' == s && c' == c && decide (max l.natAbs h.natAbs * 10000 ≤ 2 ^ 126 - 1)
    | _ => false

/-- **Where a lowering lowers the divided plan exactly** (ruling 355, S4), decided on the plan as
written: `Rel.ExactOnAB` with `Decimal128.productSafe`, except that a decimal `AVG` divided first
(`DecimalAvg.avg?`) asks only that its argument be bounded (`DecimalAvg.quotientBounded`) and that
the conversion applied to it be exact. -/
def DecimalAvg.exactOn (V : LoweringView) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  r.ExactOnABWith V Decimal128.productSafe cat A F T fun r env e =>
    match DecimalAvg.avg? r e with
    | some (k, s, c) => V.exact (.un k) && DecimalAvg.quotientBounded (r.ratioPart cat A F T) s c
    | none => e.exactOnA V Decimal128.productSafe env

/-- The kind of the check on a product of decimals that `Lowering.ProductWithin` doesn't cover. -/
def Decimal128.wideProduct : String := "decimal product past 126 bits"

/-- The products of `e` that may pass `2¹²⁶ - 1` and still fit their type, by the operands'
descriptions, NULL aside. A type of 37 digits or fewer ends below that: a larger product is an
overflow of the reference's own. A side of a comparison that the parser brings to the common scale is a
product under `UnFn.dkind`, which no engine multiplies. A cast to 38 digits at a larger scale reads as a
product by a power of ten, as `x * 10` does, and is listed although the engine casts: only the operand's
scale tells the two apart. -/
def Decimal128.productStops (fs : List Fact) (env : List AVal) : Expr → List (String × String)
  | .lit _ | .field _ => []
  | .un f a =>
    let wide : Bool := match f, a with
      | .decimal p _, .bin .dmul x y =>
        38 ≤ p && match (x.absD env fs).int, (y.absD env fs).int with
          | some ⟨some l₁, some h₁⟩, some ⟨some l₂, some h₂⟩ =>
            decide (2 ^ 126 - 1 < max l₁.natAbs h₁.natAbs * max l₂.natAbs h₂.natAbs)
          | _, _ => true
      | _, _ => false
    (if wide then [(wideProduct, "multiply")] else []) ++ productStops fs env a
  | .bin _ a b => productStops fs env a ++ productStops fs env b
  | .ifThen c t e => productStops fs env c ++ productStops fs env t ++ productStops fs env e
  | .hof _ l b => productStops fs env l ++ productStops [] (AVal.top :: env) b

/-- **Where a run may stop on a product that `Lowering.ProductWithin` doesn't cover** (ruling 578): a
decimal `AVG` divided first whose argument isn't bounded (`DecimalAvg.quotientBounded`), and any
other product of decimals by `Decimal128.productStops`. -/
def DecimalAvg.stops (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (T : WindowKeys) : Rel → List (String × String)
  | .read _ | .values _ _ => []
  | .filter r c => products r [c] ++ stops cat A F T r
  | .project r es =>
    (es.flatMap fun e => match DecimalAvg.avg? r e with
      | some (_, s, c) =>
        if DecimalAvg.quotientBounded (r.ratioPart cat A F T) s c then [] else
          [(Decimal128.wideProduct, "avg")]
      | none => products r [e]) ++ stops cat A F T r
  | .aggregate r gs ms => products r (gs ++ ms.flatMap Measure.exprs) ++ stops cat A F T r
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ =>
    stops cat A F T r
  | .cross a b | .unionAll a b => stops cat A F T a ++ stops cat A F T b
  | .join a b _ on | .semi a b _ on =>
    products (.cross a b) [on] ++ stops cat A F T a ++ stops cat A F T b
where
  /-- The stops of the expressions `es` over the rows of `r`. Most hold no product of decimals, and
  their rows need no description. -/
  products (r : Rel) (es : List Expr) : List (String × String) :=
    if es.all fun e => !e.ctors.contains (.bin .dmul) then [] else
      es.flatMap (Decimal128.productStops (r.facts cat F T) (r.aeval cat A F T))

theorem DecimalAvg.exactOn_mono {V W : LoweringView} (h : V.Within W) {cat : Catalog}
    {A : String → List AVal} {F : String → List Fact} {T : WindowKeys} {r : Rel}
    (hx : DecimalAvg.exactOn V cat A F T r = true) : DecimalAvg.exactOn W cat A F T r = true := by
  refine Rel.ExactOnABWith_mono h (fun r env e he => ?_) hx
  cases ha : DecimalAvg.avg? r e with
  | none =>
    simp only [ha] at he ⊢
    exact Expr.exactOnA_mono h he
  | some q =>
    simp only [ha, Bool.and_eq_true] at he ⊢
    exact ⟨h.exact _ he.1, he.2⟩

/-- What the divided quotient and the bound ask of a lowering's entries: `%`, `÷`, `-` and `+` of
decimals exact, and a product that is one-sided. An engine whose product is exact lowers a decimal
`AVG` as written. -/
def DecimalAvg.needs (V : LoweringView) : Bool :=
  [BinFn.dmod, .ddiv, .dsub, .dadd].all (V.exact? · == some true) && V.exact? .dmul == some false

theorem DecimalAvg.exact_of_needs {p : Profile} {L : Lowering p}
    (h : DecimalAvg.needs L.view = true) :
    ((L.bin .dmod).all (·.exact) = true ∧ (L.bin .ddiv).all (·.exact) = true ∧
      (L.bin .dsub).all (·.exact) = true ∧ (L.bin .dadd).all (·.exact) = true) ∧
      (L.bin .dmul).all (·.exact) = false := by
  have all_of {o : Option Bool} {b : Bool} (h : o = some b) : o.all id = b := by simp [h]
  have key (f : BinFn) : (L.bin f).all (·.exact) = (L.view.exact? f).all id := by
    simp only [LoweringView.exact?, Lowering.view]; cases L.bin f <;> rfl
  simp only [DecimalAvg.needs, List.all_cons, List.all_nil, Bool.and_true, Bool.and_eq_true,
    beq_iff_eq] at h
  obtain ⟨⟨h1, h2, h3, h4⟩, h5⟩ := h
  simp only [key]
  exact ⟨⟨all_of h1, all_of h2, all_of h3, all_of h4⟩, all_of h5⟩

/-- A binary call whose entry is exact is exact where its operands are. -/
theorem DecimalAvg.exactRow_bin {p : Profile} {L : Lowering p} {f : BinFn} {a b : Expr} {row : Row}
    (hf : (L.bin f).all (·.exact) = true)
    (ha : L.ExactRow a row) (hb : L.ExactRow b row) :
    L.ExactRow (.bin f a b) row :=
  ⟨fun en hen hd => en.agree_exact (by simpa [hen] using hf) _ _ hd, ha, hb⟩

/-- A decimal product is exact on a row where its operands are `NULL` and `10⁴`, or numbers
within the bound. -/
theorem DecimalAvg.exactRow_dmul {p : Profile} {L : Lowering p} (hL : L.ProductWithin) {a : Expr}
    {row : Row} (ha : L.ExactRow a row)
    (h : a.eval row = .null ∨ ∃ i : Int, a.eval row = .int i ∧ i.natAbs * 10000 ≤ 2 ^ 126 - 1) :
    L.ExactRow (.bin .dmul a (.lit (.int 10000))) row := by
  refine ⟨fun en hen _ => ?_, ha, trivial⟩
  show (en.tmpl.evalP p [a.eval row, .int 10000]).Agree
    (Profile.reference.bin .dmul (a.eval row) (.int 10000))
  rcases h with h | ⟨i, h, hi⟩
  · rw [h]; exact hL.null en hen
  · rw [h]
    refine hL.agrees en hen (i := i) (j := 10000) rfl rfl ?_
    omega

/-- **The divide-first quotient is exact on the aggregate's rows** whose `SUM` and `COUNT`
carry a bounded `ratio` fact, over fewer than `2⁶³` rows (ruling 320, B2). -/
theorem DecimalAvg.exactRow_quotient {p : Profile} {L : Lowering p}
    (hN : DecimalAvg.needs L.view = true) (hL : L.ProductWithin) {s c : Nat} {row : Row} {l h : Int}
    (hM : max l.natAbs h.natAbs * 10000 ≤ 2 ^ 126 - 1) (hfact : (Fact.ratio s c ⟨some l, some h⟩).Holds row)
    (hn : ∀ x, (row.getD s .null).unscaled? = some x →
      ∃ n : Nat, 0 < n ∧ n < 2 ^ 63 ∧ row.getD c .null = .int n) :
    L.ExactRow (DecimalAvg.quotient s c) row := by
  obtain ⟨⟨hmod, hdiv, hsub', hadd⟩, -⟩ := DecimalAvg.exact_of_needs hN
  have hfield : ∀ i, L.ExactRow (.field i) row := fun _ => trivial
  have hr : L.ExactRow (.bin .dmod (.field s) (.field c)) row :=
    DecimalAvg.exactRow_bin hmod (hfield _) (hfield _)
  have hq : L.ExactRow
      (.bin .ddiv (.bin .dsub (.field s) (.bin .dmod (.field s) (.field c))) (.field c)) row :=
    DecimalAvg.exactRow_bin hdiv (DecimalAvg.exactRow_bin hsub' (hfield _) hr) (hfield _)
  have hval : ((Expr.bin .dmod (.field s) (.field c)).eval row = .null ∧
        (Expr.bin .ddiv (.bin .dsub (.field s) (.bin .dmod (.field s) (.field c))) (.field c)).eval
          row = .null) ∨
      ∃ q m : Int, (Expr.bin .dmod (.field s) (.field c)).eval row = .int m ∧
        (Expr.bin .ddiv (.bin .dsub (.field s) (.bin .dmod (.field s) (.field c))) (.field c)).eval
          row = .int q ∧ q.natAbs * 10000 ≤ 2 ^ 126 - 1 ∧ m.natAbs * 10000 ≤ 2 ^ 126 - 1 := by
    cases hx : (row.getD s .null).unscaled? with
    | none =>
      left
      generalize hv : row.getD s .null = v at hx
      generalize hw : row.getD c .null = w
      cases v <;> simp [Value.unscaled?] at hx <;>
        simp only [Expr.eval, hv, hw] <;> cases w <;> exact ⟨rfl, rfl⟩
    | some x =>
      right
      obtain ⟨n, hn0, hlt, hc⟩ := hn x hx
      have hne : (n : Int) ≠ 0 := by omega
      have hnn : n ≠ 0 := by omega
      obtain ⟨-, hlo, hhi⟩ := hfact x n hx (by rw [hc]; rfl)
      have hlo := hlo l rfl
      have hhi := hhi h rfl
      have hsub : x - x.tmod n = x.tdiv n * n := by
        have := Int.tmod_add_tdiv_mul x n; omega
      have hex := DecimalAvg.roundDivInt?_exact (x.tdiv n) hne
      have hxM : x.natAbs ≤ n * max l.natAbs h.natAbs := by
        have h1 : (n : Int) * h ≤ n * (max l.natAbs h.natAbs : Nat) :=
          Int.mul_le_mul_of_nonneg_left (by omega) (by omega)
        have h2 : (n : Int) * (-(max l.natAbs h.natAbs : Nat)) ≤ n * l :=
          Int.mul_le_mul_of_nonneg_left (by omega) (by omega)
        rw [Int.mul_neg] at h2
        rw [← Int.natCast_mul] at h1 h2
        omega
      have hqM : (x.tdiv n).natAbs ≤ max l.natAbs h.natAbs := by
        rw [Int.natAbs_tdiv, Int.natAbs_natCast]
        exact Nat.div_le_of_le_mul hxM
      have hrn : (x.tmod n).natAbs < n := by
        rw [Int.natAbs_tmod, Int.natAbs_natCast]
        exact Nat.mod_lt _ hn0
      have hrM : (x.tmod n).natAbs * 10000 ≤ 2 ^ 126 - 1 :=
        Nat.le_trans (Nat.mul_le_mul_right _ (Nat.le_of_lt (Nat.lt_trans hrn hlt))) (by decide)
      refine ⟨x.tdiv n, x.tmod n, ?_, ?_, ?_, hrM⟩
      · generalize hv : row.getD s .null = v at hx
        rw [List.getD_eq_getElem?_getD] at hv hc
        cases v <;> simp [Value.unscaled?] at hx <;> subst hx <;>
          simp [Expr.eval, hv, hc, BinFn.apply, hnn]
      · generalize hv : row.getD s .null = v at hx
        rw [List.getD_eq_getElem?_getD] at hv hc
        cases v <;> simp [Value.unscaled?] at hx <;> subst hx <;>
          simp [Expr.eval, hv, hc, BinFn.apply, hnn, hsub, hex]
      · exact Nat.le_trans (Nat.mul_le_mul_right _ hqM) hM
  refine DecimalAvg.exactRow_bin hadd (DecimalAvg.exactRow_dmul hL hq ?_)
    (DecimalAvg.exactRow_bin hdiv (DecimalAvg.exactRow_dmul hL hr ?_) (hfield _))
  · rcases hval with ⟨-, h⟩ | ⟨q, m, -, h, hb, -⟩
    · exact .inl h
    · exact .inr ⟨q, h, hb⟩
  · rcases hval with ⟨h, -⟩ | ⟨q, m, h, -, -, hb⟩
    · exact .inl h
    · exact .inr ⟨m, h, hb⟩

/-- **A plan `DecimalAvg.exactOn` accepts, divided first, is exact** on the rows it evaluates each
expression on, where the inputs are described by `A` and `F` and the windows by `T`. -/
theorem Rel.exprRowsAt_divideFirst {p : Profile} {L : Lowering p}
    (hN : DecimalAvg.needs L.view = true) (hL : L.ProductWithin) {cat : Catalog} (hcat : cat.WF) {A : String → List AVal}
    {F : String → List Fact}
    (hA : ∀ t, ∀ row ∈ (cat t).rows, EnvMem (A t) row)
    (hF : ∀ t, ∀ row ∈ (cat t).rows, FactsHold (F t) row) {T : WindowKeys} (hT : T.SoundAll cat) :
    ∀ {r : Rel}, r.WF cat → r.Small cat → DecimalAvg.exactOn L.view cat A F T r = true →
      (DecimalAvg.divideFirst r).ExprRowsAt (fun e row => L.ExactRow e row) cat := by
  have ok : ∀ {r : Rel}, r.WF cat → ∀ {e : Expr},
      e.exactOnA L.view Decimal128.productSafe (r.aeval cat A F T) = true →
      ∀ row ∈ r.eval cat, L.ExactRow e row := fun hw _ he row hr =>
    L.exactRow_of_exactOnA (Decimal128.productSafe_agrees hL)
      (Rel.aeval_sound (sz := false) hcat hA hF hT hw (by simp) row hr) he
  intro r
  induction r with
  | read _ | values _ _ => exact fun _ _ _ => trivial
  | filter r c ih =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true] at h
    refine ⟨ih hw.1 hs h.2, fun row hr => ?_⟩
    rw [Rel.eval_divideFirst] at hr
    exact ok hw.1 h.1 row hr
  | project r es ih =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true, List.all_eq_true] at h
    refine ⟨ih hw.1 hs h.2, fun row hr e' he' => ?_⟩
    rw [Rel.eval_divideFirst] at hr
    obtain ⟨e, he, rfl⟩ := List.mem_map.mp he'
    have hx := h.1 e he
    unfold DecimalAvg.divided
    cases ha : DecimalAvg.avg? r e with
    | none =>
      simp only [ha] at hx
      exact ok hw.1 hx row hr
    | some p =>
    obtain ⟨k, s, c⟩ := p
    simp only [ha, Bool.and_eq_true] at hx
    obtain ⟨hk, hx⟩ := hx
    obtain ⟨⟨inp, gs, ms, rfl, hav⟩, -⟩ := DecimalAvg.avg?_some ha
    obtain ⟨f, hf, hfb⟩ := List.any_eq_true.mp hx
    obtain ⟨s', c', l, h', rfl⟩ : ∃ s' c' l h', f = Fact.ratio s' c' ⟨some l, some h'⟩ := by
      split at hfb
      · exact ⟨_, _, _, _, rfl⟩
      · cases hfb
    simp only [Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at hfb
    obtain ⟨⟨rfl, rfl⟩, hM⟩ := hfb
    have hfact := Rel.ratioPart_sound (sz := false) hcat hA hF hT hw.1 (by simp) row hr _ hf
    have hsize : (inp.eval cat).length < 2 ^ 63 := by
      cases inp <;> exact hs.1
    exact ⟨L.exact_un_of_view hk, DecimalAvg.exactRow_quotient hN hL hM hfact (DecimalAvg.counted_of_mem hav hsize hr)⟩
  | aggregate r gs ms ih =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true, List.all_eq_true] at h
    refine ⟨ih hw.1 hs.2 h.2, fun row hr e he => ?_⟩
    rw [Rel.eval_divideFirst] at hr
    exact ok hw.1 (h.1 e he) row hr
  | emit r _ ih | orderBy r _ ih | unnest r _ ih => exact fun hw hs h => ih hw.1 hs h
  | window r _ _ _ ih => exact fun hw hs h => ih hw.1 hs.2 h
  | distinct r ih | fetch r _ _ ih => exact fun hw hs h => ih hw hs h
  | cross a b iha ihb =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨iha hw.1 hs.1 h.1, ihb hw.2 hs.2 h.2⟩
  | unionAll a b iha ihb =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨iha hw.1 hs.1 h.1, ihb hw.2.1 hs.2 h.2⟩
  | join a b _ _ iha ihb | semi a b _ _ iha ihb =>
    intro hw hs h
    simp only [DecimalAvg.exactOn, Rel.ExactOnABWith, Bool.and_eq_true] at h
    exact ⟨iha hw.1 hs.1 h.1.2, ihb hw.2.1 hs.2 h.2,
      fun _ _ _ _ => L.exactRow_of_exactOn ((Expr.allCalls_exact L _).mp h.1.1).1 _⟩

/-- A plan lowered by exact entries has no decimal product where the product's entry is one-sided, so
dividing first leaves it alone. -/
theorem Rel.divideFirst_of_exactOnB {p : Profile} {L : Lowering p}
    (hN : DecimalAvg.needs L.view = true) {r : Rel} (h : r.ExactOnB L = true) :
    DecimalAvg.divideFirst r = r :=
  Rel.divideFirst_eq_self fun e he r0 => by
    unfold DecimalAvg.divided
    cases ha : DecimalAvg.avg? r0 e with
    | none => rfl
    | some q =>
    obtain ⟨k, s, c⟩ := q
    obtain ⟨-, rfl⟩ := DecimalAvg.avg?_some ha
    have := Rel.exactOn_of_exactOnB h _ he
    simp [Lowering.exactOn, (DecimalAvg.exact_of_needs hN).2] at this

/-- **A decimal `AVG` divided first**, and decimal products whose operands' descriptions bound them
within 128 bits (rulings 296, 321 and 355). -/
def ExactKind.decimalAvg : ExactKind where
  name := "decimal_avg_divided_first"
  rewrite := DecimalAvg.divideFirst
  calls := [("sverify_decimal_avg", 2, DecimalAvg.quotient 0 1)]
  same := Rel.eval_divideFirst
  not_raises := Rel.not_raises_divideFirst
  needs := DecimalAvg.needs
  Claim L := L.ProductWithin
  decide := DecimalAvg.exactOn
  mono h _ _ _ _ _ := DecimalAvg.exactOn_mono h
  sound hN hL _ hcat _ _ hA hF _ hT _ hw hs h := Rel.exprRowsAt_divideFirst hN hL hcat hA hF hT hw hs h
  fixed hN _ h := Rel.divideFirst_of_exactOnB hN h
  written := DecimalAvg.divideFirst_written
  stops := DecimalAvg.stops

/-- The kinds a manifest may select, by name. -/
def ExactKind.all : List ExactKind := [.decimalAvg]

end Substrait
