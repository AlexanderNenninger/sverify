import Sverify.Analysis.Taint
import Sverify.Analysis.Terms
import Sverify.Analysis.AllowedAnalysis
import Sverify.Analysis.Lipschitz.Basic

/-!
# The taint's simulation (ruling 384, #3175)

`Rel.taint_sim`: where the sources (`TaintSources`) are the only sites at
which two profiles' tables `u`, `u'` and functions `I`, `I'` differ
(`TaintSources.Sim`), every result `u` allows for a plan with clean rows has a
result `u'` allows that agrees with it on each clean column, row for row, up to
the order of the rows (ruling 384 S1, S2). While the order is clean the rows
are aligned in order, so a fetch takes the same rows; `Rel.taint` taints the
rows where it is not.

The first side may be looser still (`Rel.AllowedOpen`, ruling 631): a value the
sources taint may be any value, whatever `u` says of it. The simulation reads
none of them (`Rel.taint_simOpen`).

The statement names no engine and no option: `TaintSources.ofReset` and the
reset table `u.refAt X` instantiate it (`TaintReset.lean`, ruling 384 C4, C5).
-/

namespace Substrait

open Functions (Ctor)

variable {α β : Type}

/-! ## Lists -/

theorem getD_app (l l' : List α) (d : α) (j : Nat) :
    (l ++ l').getD j d = if j < l.length then l.getD j d else l'.getD (j - l.length) d := by
  simp only [List.getD_eq_getElem?_getD]
  split
  · rw [List.getElem?_append_left ‹_›]
  · rw [List.getElem?_append_right (by omega)]

theorem Forall2.drop {R : α → β → Prop} :
    ∀ (n : Nat) {l : List α} {l' : List β}, Forall2 R l l' → Forall2 R (l.drop n) (l'.drop n)
  | 0, _, _, h => h
  | _ + 1, _, _, .nil => .nil
  | n + 1, _, _, .cons _ t => Forall2.drop n t

theorem Forall2.take {R : α → β → Prop} :
    ∀ (n : Nat) {l : List α} {l' : List β}, Forall2 R l l' → Forall2 R (l.take n) (l'.take n)
  | 0, _, _, _ => .nil
  | _ + 1, _, _, .nil => .nil
  | n + 1, _, _, .cons r t => .cons r (Forall2.take n t)

theorem Forall2.pairwise {R : α → β → Prop} {P : α → α → Prop} {Q : β → β → Prop}
    (h : ∀ a b a' b', R a a' → R b b' → P a b → Q a' b') :
    ∀ {l : List α} {l' : List β}, Forall2 R l l' → l.Pairwise P → l'.Pairwise Q
  | _, _, .nil, _ => .nil
  | _, _, .cons r t, hp => by
    rw [List.pairwise_cons] at hp ⊢
    refine ⟨fun b' hb' => ?_, Forall2.pairwise h t hp.2⟩
    obtain ⟨b, hb, hbb⟩ := Forall2.mem_right t hb'
    exact h _ _ _ _ r hbb (hp.1 b hb)

theorem Forall2.withLeft {R : α → β → Prop} {P : α → Prop} {l : List α} {l' : List β}
    (h : Forall2 R l l') (hp : ∀ a ∈ l, P a) : Forall2 (fun a b => R a b ∧ P a) l l' :=
  Forall2.imp_mem (fun a ha _ hr => ⟨hr, hp a ha⟩) h

theorem perm_any_eq {p : α → Bool} {l l' : List α} (h : l.Perm l') : l.any p = l'.any p := by
  apply Bool.eq_iff_iff.mpr
  simp only [List.any_eq_true]
  exact ⟨fun ⟨a, ha, hp⟩ => ⟨a, h.mem_iff.mp ha, hp⟩, fun ⟨a, ha, hp⟩ => ⟨a, h.mem_iff.mpr ha, hp⟩⟩

theorem forall2_of_exists {P : α → β → Prop} :
    ∀ (l : List α), (∀ a ∈ l, ∃ b, P a b) → ∃ l', Forall2 P l l'
  | [], _ => ⟨[], .nil⟩
  | a :: l, h => by
    obtain ⟨b, hb⟩ := h a (List.mem_cons_self ..)
    obtain ⟨l', hl⟩ := forall2_of_exists l fun x hx => h x (List.mem_cons_of_mem _ hx)
    exact ⟨b :: l', .cons hb hl⟩

/-- A permutation of a list related to another carries the relation to a
permutation of the other. -/
theorem perm_align {R : α → β → Prop} {a out : List α} {b : List β} (hp : out.Perm a)
    (h : Forall2 R a b) : ∃ out', out'.Perm b ∧ Forall2 R out out' := by
  obtain ⟨b', hb, hf⟩ := Forall2.perm hp.symm h
  exact ⟨b', hb.symm, hf⟩

/-! ## Rows that agree on the clean columns -/

/-- Rows of one length that agree on every column `c` leaves clean (`false`,
past its end too). -/
def ColsAgree (c : List Bool) (x y : Row) : Prop :=
  x.length = y.length ∧ ∀ j, c.getD j false = false → x.getD j .null = y.getD j .null

theorem ColsAgree.refl (c : List Bool) (x : Row) : ColsAgree c x x := ⟨rfl, fun _ _ => rfl⟩

theorem ColsAgree.mono {c c' : List Bool} {x y : Row} (h : ColsAgree c x y)
    (hc : ∀ j, c'.getD j false = false → c.getD j false = false) : ColsAgree c' x y :=
  ⟨h.1, fun j hj => h.2 j (hc j hj)⟩

theorem ColsAgree.append {c d : List Bool} {x x' y y' : Row} (hl : c.length = x.length)
    (hx : ColsAgree c x x') (hy : ColsAgree d y y') : ColsAgree (c ++ d) (x ++ y) (x' ++ y') := by
  refine ⟨by simp [hx.1, hy.1], fun j hj => ?_⟩
  rw [getD_app, getD_app, ← hx.1]
  rw [getD_app, hl] at hj
  split
  · next h => simp only [h, ↓reduceIte] at hj; exact hx.2 j hj
  · next h => simp only [h, ↓reduceIte] at hj; exact hy.2 _ hj

theorem ColsAgree.cons {b : Bool} {c : List Bool} {v v' : Value} {x y : Row}
    (hv : b = false → v = v') (h : ColsAgree c x y) : ColsAgree (b :: c) (v :: x) (v' :: y) := by
  refine ⟨by simp [h.1], fun j hj => ?_⟩
  cases j with
  | zero => simp only [List.getD_cons_zero] at hj ⊢; exact hv hj
  | succ j => simp only [List.getD_cons_succ] at hj ⊢; exact h.2 j hj

theorem ColsAgree.nil (c : List Bool) : ColsAgree c [] [] := ⟨rfl, fun _ _ => rfl⟩

theorem clean_getD {c : List Bool} (hc : c.any id = false) (j : Nat) : c.getD j false = false := by
  rw [List.getD_eq_getElem?_getD]
  cases hj : c[j]? with
  | none => rfl
  | some b =>
    cases b
    · rfl
    · have h : c.any id = true := List.any_eq_true.mpr ⟨true, List.mem_of_getElem? hj, rfl⟩
      rw [hc] at h
      exact absurd h Bool.false_ne_true

/-- Rows that agree on every column are equal. -/
theorem ColsAgree.eq_of_clean {c : List Bool} {x y : Row} (hc : c.any id = false)
    (h : ColsAgree c x y) : x = y := by
  refine List.ext_getElem h.1 fun j h1 h2 => ?_
  have := h.2 j (clean_getD hc j)
  rw [List.getD_eq_getElem?_getD, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem h1,
    List.getElem?_eq_getElem h2] at this
  simpa using this

/-- Rows whose every column of `c` is tainted agree on `c` where their lengths
are `c`'s. -/
theorem ColsAgree.of_tainted {c : List Bool} {x y : Row} (hc : c.all id = true)
    (hx : x.length = c.length) (hy : y.length = c.length) : ColsAgree c x y := by
  refine ⟨hx.trans hy.symm, fun j hj => ?_⟩
  rw [List.getD_eq_getElem?_getD] at hj
  cases hcj : c[j]? with
  | some b =>
    rw [hcj] at hj
    have := List.all_eq_true.mp hc b (List.mem_of_getElem? hcj)
    simp_all
  | none =>
    have hn : c.length ≤ j := List.getElem?_eq_none_iff.mp hcj
    simp only [List.getD_eq_getElem?_getD, List.getElem?_eq_none (by omega : x.length ≤ j),
      List.getElem?_eq_none (by omega : y.length ≤ j), Option.getD_none]

theorem orCols_getD : ∀ (a b : List Bool) (j : Nat),
    (orCols a b).getD j false = (a.getD j false || b.getD j false)
  | a :: as, b :: bs, 0 => by simp [orCols]
  | a :: as, b :: bs, j + 1 => by
    simp only [orCols, List.getD_cons_succ]; exact orCols_getD as bs j
  | as, [], j => by cases as <;> simp [orCols]
  | [], b :: bs, j => by simp [orCols]

theorem orCols_length : ∀ (a b : List Bool), (orCols a b).length = max a.length b.length
  | _ :: as, _ :: bs => by simp only [orCols, List.length_cons, orCols_length as bs]; omega
  | as, [] => by cases as <;> simp [orCols]
  | [], _ :: _ => by simp [orCols]

/-- Two results related under the taint `c` with order flag `ord`: a
permutation of `out` agrees with `out'` row for row, the identity while the
order is clean. -/
def RowsSim (c : List Bool) (ord : Bool) (out out' : Relation) : Prop :=
  ∃ o, o.Perm out ∧ Forall2 (ColsAgree c) o out' ∧ (ord = false → o = out)

theorem RowsSim.aligned {c : List Bool} {out out' : Relation} (h : Forall2 (ColsAgree c) out out')
    (ord : Bool) : RowsSim c ord out out' :=
  ⟨out, .refl _, h, fun _ => rfl⟩

/-! ## Expressions -/

/-- `I` and `I'` agree at the call `c`. -/
def CallAgree (I I' : Impl) : Ctor → Prop
  | .un f => ∀ v, I.un f v = I'.un f v
  | .bin f => ∀ v w, I.bin f v w = I'.bin f v w
  | _ => True

variable [Boxes.Ambient]

/-- An expression gives one value on rows that agree on its columns, where
the functions agree on its calls. -/
theorem Expr.eval_agree {I I' : Impl} :
    ∀ (e : Expr) {x y : Row}, (∀ c ∈ e.ctors, CallAgree I I' c) →
      (∀ i ∈ e.cols, x.getD i .null = y.getD i .null) → e.eval x I = e.eval y I'
  | .lit _, _, _, _, _ => rfl
  | .field i, _, _, _, h => h i (List.mem_singleton_self i)
  | .un f a, _, _, hc, h => by
    simp only [Expr.eval]
    rw [Expr.eval_agree a (fun c hm => hc c (List.mem_cons_of_mem _ hm)) h]
    exact hc (.un f) (List.mem_cons_self ..) _
  | .bin f a b, _, _, hc, h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.eval]
    rw [Expr.eval_agree a (fun c hm => hc c (by simp [Expr.ctors, hm])) fun i hi => h i (.inl hi),
      Expr.eval_agree b (fun c hm => hc c (by simp [Expr.ctors, hm])) fun i hi => h i (.inr hi)]
    exact hc (.bin f) (List.mem_cons_self ..) _ _
  | .ifThen c t e, _, _, hc, h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.eval,
      Expr.eval_agree c (fun d hm => hc d (by simp [Expr.ctors, hm])) fun i hi => h i (.inl (.inl hi)),
      Expr.eval_agree t (fun d hm => hc d (by simp [Expr.ctors, hm])) fun i hi => h i (.inl (.inr hi)),
      Expr.eval_agree e (fun d hm => hc d (by simp [Expr.ctors, hm])) fun i hi => h i (.inr hi)]
  | .hof _ l b, _, _, hc, h => by
    simp only [Expr.cols, List.mem_append, List.mem_filterMap] at h
    simp only [Expr.eval,
      Expr.eval_agree l (fun d hm => hc d (by simp [Expr.ctors, hm])) fun i hi => h i (.inl hi)]
    congr 1; funext z
    refine Expr.eval_agree b (fun d hm => hc d (by simp [Expr.ctors, hm])) fun i hi => ?_
    cases i with
    | zero => rfl
    | succ i => exact h i (.inr ⟨i + 1, hi, by simp⟩)

/-! ## Where the two sides differ -/

/-- **The sources are the only sites where `u`, `I` and `u'`, `I'` differ**,
and `u'` allows an order wherever `u` does, and a value at each measure `P`
holds of. -/
structure TaintSources.Sim (S : TaintSources) (P : Measure → Prop) (u u' : ProfileTable)
    (I I' : Impl) : Prop where
  call : ∀ c, S.call c = false → CallAgree I I' c
  nullOk : ∀ keys, S.sort keys = false → ∀ k ∈ keys, ∀ nf, NullOk u k nf → NullOk u' k nf
  clustered : ∀ keys, S.sort keys = false → ∀ k ∈ keys, k.clustered = true →
    "ADJACENT" ∈ u.allows "rel.sort" "clustered" [] → "ADJACENT" ∈ u'.allows "rel.sort" "clustered" []
  agg : ∀ m, S.measure m = false → ∀ vs v, m.fn.AllowedP u m.sumDigits vs v →
    m.fn.AllowedP u' m.sumDigits vs v
  extra : ∀ m, S.measure m = false → ∀ rows J, MeasureExtra u m rows J → MeasureExtra u' m rows J
  tie : ∀ m, S.measure m = false → m.fn.TieOpen u → m.fn.TieOpen u'
  winSum : S.winSum = false → ∀ m, SlidingSum u m → SlidingSum u' m
  sorted : ∀ keys (rows out : Relation), SortedP u keys out → ∃ s, s.Perm rows ∧ SortedP u' keys s
  nullsSorted : ∀ keys (rows : Relation), ∃ s, s.Perm rows ∧ NullsSortedP u' keys s
  measure : ∀ m, P m → ∀ (J : Impl) (rows : Relation), ∃ v, m.AllowedP u' J rows v

variable {S : TaintSources} {P : Measure → Prop} {u u' : ProfileTable} {I I' : Impl}

theorem Expr.eval_taint (H : S.Sim P u u' I I') {t : Taint} {e : Expr} (he : e.tainted S t = false)
    {x y : Row} (hxy : ColsAgree t.cols x y) : e.eval x I = e.eval y I' := by
  simp only [Expr.tainted, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at he
  exact Expr.eval_agree e (fun c hc => H.call c (he.1 c hc)) fun i hi => hxy.2 i (he.2 i hi)

/-- Projected values that `I` gives where they are clean agree with `I'`'s on the clean ones. -/
theorem Expr.evals_open (H : S.Sim P u u' I I') {t : Taint} {x y : Row} (hxy : ColsAgree t.cols x y) :
    ∀ {es : List Expr} {vs : List Value},
      Forall2 (fun e v => e.tainted S t = false → v = e.eval x I) es vs →
      ColsAgree (es.map (·.tainted S t)) vs (es.map (·.eval y I'))
  | _, _, .nil => ColsAgree.nil _
  | _, _, .cons hv h =>
    ColsAgree.cons (fun he => (hv he).trans (Expr.eval_taint H he hxy)) (Expr.evals_open H hxy h)

/-! ## Sorts -/

omit [Boxes.Ambient] in
theorem sortLeWith_agree {cmp : Value → Value → Bool} :
    ∀ (ks : List (SortKey × Bool)) {x y x' y' : Row},
      (∀ p ∈ ks, x.getD p.1.col .null = x'.getD p.1.col .null) →
      (∀ p ∈ ks, y.getD p.1.col .null = y'.getD p.1.col .null) →
      sortLeWith cmp ks x y = sortLeWith cmp ks x' y'
  | [], _, _, _, _, _, _ => rfl
  | (k, nf) :: ks, _, _, _, _, hx, hy => by
    have h1 := hx _ (List.mem_cons_self ..)
    have h2 := hy _ (List.mem_cons_self ..)
    simp only at h1 h2
    simp only [sortLeWith, lexLe, SortKey.leWith, h1, h2,
      sortLeWith_agree ks (fun p hp => hx p (List.mem_cons_of_mem _ hp))
        (fun p hp => hy p (List.mem_cons_of_mem _ hp))]

omit [Boxes.Ambient] in
/-- Is a sort on `keys` clean under `t`: no source, and no tainted key? -/
theorem sortTainted_false {t : Taint} {keys : List SortKey} (h : sortTainted S t keys = false) :
    S.sort keys = false ∧ ∀ k ∈ keys, t.col k.col = false := by
  simp only [sortTainted, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
  exact ⟨h.1, h.2⟩

omit [Boxes.Ambient] in
theorem pairwise_sortLe_agree {c : List Bool} {cmp : Value → Value → Bool} {keys : List SortKey}
    {nfs : List Bool} (hk : ∀ k ∈ keys, c.getD k.col false = false) {s s' : Relation}
    (hf : Forall2 (ColsAgree c) s s')
    (h : s.Pairwise (sortLeWith cmp (keys.zip nfs) · · = true)) :
    s'.Pairwise (sortLeWith cmp (keys.zip nfs) · · = true) :=
  Forall2.pairwise (fun a b a' b' ha hb hab => by
    rwa [← sortLeWith_agree (keys.zip nfs)
      (fun p hp => ha.2 _ (hk _ (List.of_mem_zip hp).1))
      (fun p hp => hb.2 _ (hk _ (List.of_mem_zip hp).1))]) hf h

theorem NullsSortedP.sim (H : S.Sim P u u' I I') {c : List Bool} {keys : List SortKey}
    (hs : S.sort keys = false) (hk : ∀ k ∈ keys, c.getD k.col false = false) {s s' : Relation}
    (hf : Forall2 (ColsAgree c) s s') (h : NullsSortedP u keys s) : NullsSortedP u' keys s' := by
  obtain ⟨nfs, hn, hp⟩ := h
  exact ⟨nfs, Forall2.imp_mem (fun k hk' nf h => H.nullOk keys hs k hk' nf h) hn,
    pairwise_sortLe_agree hk hf hp⟩

theorem SortedP.sim (H : S.Sim P u u' I I') {c : List Bool} {keys : List SortKey}
    (hs : S.sort keys = false) (hk : ∀ k ∈ keys, c.getD k.col false = false) {s s' : Relation}
    (hf : Forall2 (ColsAgree c) s s') (h : SortedP u keys s) : SortedP u' keys s' := by
  obtain ⟨cmp, hcmp, nfs, hn, hcl, hp⟩ := h
  exact ⟨cmp, hcmp, nfs, Forall2.imp_mem (fun k hk' nf h => H.nullOk keys hs k hk' nf h) hn,
    fun k hk' hc => H.clustered keys hs k hk' hc (hcl k hk' hc), pairwise_sortLe_agree hk hf hp⟩

/-! ## Measures -/

/-- A measure without a source of its own allows over the same rows what it
allows under `u`. -/
theorem Measure.AllowedP.sim_same (H : S.Sim P u u' I I') {m : Measure} (hm : S.measure m = false)
    (hs : m.fn.sorts = true → S.sort m.sort = false) {J : Impl} {rows : Relation} {v : Value}
    (h : m.AllowedP u J rows v) : m.AllowedP u' J rows v := by
  obtain ⟨w, ⟨s, hp, hsort, hv⟩, hw⟩ := h
  refine ⟨w, ⟨s, hp, fun hf => ?_, hv.imp (H.agg m hm _ _) (And.imp_left (H.extra m hm _ _))⟩,
    hw.imp_right (And.imp_left (H.tie m hm))⟩
  obtain ⟨nfs, hn, hpw⟩ := hsort hf
  exact ⟨nfs, Forall2.imp_mem (fun k hk nf h => H.nullOk _ (hs hf) k hk nf h) hn, hpw⟩

omit [Boxes.Ambient] in
theorem Measure.tainted_false {t : Taint} {m : Measure} (h : m.tainted S t = false) :
    S.measure m = false ∧ m.arg.tainted S t = false ∧
      (∀ c ∈ m.filter, c.tainted S t = false) ∧
      (m.fn.sorts = true → sortTainted S t m.sort = false) := by
  simp only [Measure.tainted, Bool.or_eq_false_iff, Bool.and_eq_false_iff] at h
  obtain ⟨⟨⟨h1, h2⟩, h3⟩, h4⟩ := h
  refine ⟨h1, h2, fun c hc => ?_, fun hf => h4.resolve_left (by simp [hf])⟩
  simp only [Option.mem_def] at hc
  simpa [hc] using h3

/-- The values a clean measure keeps are the same over rows that agree on the clean columns. -/
theorem Measure.keptVals_sim (H : S.Sim P u u' I I') {t : Taint} {m : Measure}
    (harg : m.arg.tainted S t = false) (hfil : ∀ c ∈ m.filter, c.tainted S t = false)
    {s s' : Relation} (hfs : Forall2 (ColsAgree t.cols) s s') : m.keptVals s I = m.keptVals s' I' := by
  have hkept : Forall2 (ColsAgree t.cols) (m.kept s I) (m.kept s' I') := by
    unfold Measure.kept
    cases hc : m.filter with
    | none => exact hfs
    | some c =>
      exact Forall2.filter (fun a b hab => by
        rw [Expr.eval_taint H (hfil c (by simp [hc])) hab]) hfs
  exact Forall2.eq (Forall2.map_mem (f := fun row => m.arg.eval row I) (g := fun row => m.arg.eval row I')
    hkept fun _ _ _ hab => Expr.eval_taint H harg hab)

/-- A clean measure allows over rows that agree on the clean columns, up to
order, what it allows under `u`. -/
theorem Measure.AllowedP.sim (H : S.Sim P u u' I I') {t : Taint} {m : Measure}
    (hm : m.tainted S t = false) {rows rows' : Relation}
    (hr : ∃ o, o.Perm rows ∧ Forall2 (ColsAgree t.cols) o rows') {v : Value}
    (h : m.AllowedP u I rows v) : m.AllowedP u' I' rows' v := by
  obtain ⟨hsrc, harg, hfil, hsrt⟩ := Measure.tainted_false hm
  obtain ⟨o, ho, hf⟩ := hr
  obtain ⟨w, ⟨s, hp, hsort, hv⟩, hw⟩ := h
  obtain ⟨s', hs', hfs⟩ := Forall2.perm (hp.trans ho.symm).symm hf
  have hkv : m.keptVals s I = m.keptVals s' I' := Measure.keptVals_sim H harg hfil hfs
  have hvals : (m.kept s I).map (fun row => m.arg.eval row I) =
      (m.kept s' I').map (fun row => m.arg.eval row I') := hkv
  refine ⟨w, ⟨s', hs'.symm, fun hfn => ?_, ?_⟩, hw.imp_right fun ⟨ht, hc⟩ => ⟨H.tie m hsrc ht, ?_⟩⟩
  · obtain ⟨hss, hsk⟩ := sortTainted_false (hsrt hfn)
    exact NullsSortedP.sim H hss hsk hfs (hsort hfn)
  · have hin : m.inputs s I = m.inputs s' I' := by simp only [Measure.inputs, hvals]
    rw [← hin]
    refine hv.imp (H.agg m hsrc _ _) fun ⟨he, hk⟩ => ⟨?_, ?_⟩
    · have := H.extra m hsrc s I he
      unfold MeasureExtra at this ⊢
      rwa [← hkv]
    · unfold Measure.keptInputs at hk ⊢
      rwa [← hkv]
  · have hc := hc.perm ho.symm
    unfold Measure.SameClass at hc ⊢
    rwa [← Measure.keptVals_sim H harg hfil hf]

/-- Measures over related rows: the clean ones keep their values, the others
take one `u'` allows. -/
theorem measures_sim (H : S.Sim P u u' I I') {t : Taint} {rows rows' : Relation}
    (hr : ∃ o, o.Perm rows ∧ Forall2 (ColsAgree t.cols) o rows') :
    ∀ {ms : List Measure} {vs : List Value},
      Forall2 (fun m v => m.tainted S t = false → m.AllowedP u I rows v) ms vs →
      (∀ m ∈ ms, m.tainted S t = true → P m) →
      ∃ vs', Forall2 (fun m v => m.AllowedP u' I' rows' v) ms vs' ∧
        ColsAgree (ms.map (·.tainted S t)) vs vs'
  | _, _, .nil, _ => ⟨[], .nil, ColsAgree.nil _⟩
  | _, _, .cons (a := m) hv t', hP => by
    obtain ⟨vs', hf, ha⟩ := measures_sim H hr t' (fun m' hm' => hP m' (List.mem_cons_of_mem _ hm'))
    cases hm : m.tainted S t with
    | false =>
      exact ⟨_ :: vs', .cons (Measure.AllowedP.sim H hm hr (hv hm)) hf,
        ColsAgree.cons (fun _ => rfl) ha⟩
    | true =>
      obtain ⟨v', hv'⟩ := H.measure m (hP m (List.mem_cons_self ..) hm) I' rows'
      exact ⟨v' :: vs', .cons hv' hf, ColsAgree.cons (by simp [hm]) ha⟩

/-! ## Windows -/

theorem WinFn.AllowedP.sim_same (H : S.Sim P u u' I I') {f : WinFn} (hf : f.tainted S = false)
    {pb pa : List Row} {x : Row} {v : Value} (h : WinFn.AllowedP u pb x pa f v) :
    WinFn.AllowedP u' pb x pa f v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.tainted, Bool.or_eq_false_iff, Bool.and_eq_false_iff] at hf
    obtain ⟨⟨hm, hs⟩, hw⟩ := hf
    simp only [WinFn.AllowedP] at h ⊢
    split
    · next ho =>
      simp only [ho, ↓reduceIte] at h
      refine h.imp (Measure.AllowedP.sim_same H hm fun hfn => hs.resolve_left (by simp [hfn]))
        fun hsl => ?_
      rcases hw with hw | hw
      · exact H.winSum hw m hsl
      · exfalso
        rcases hsl.1 with he | he <;> simp [he] at hw
    · next ho =>
      simp only [ho, Bool.false_eq_true, ↓reduceIte] at h
      obtain ⟨w, hw, hv⟩ := h
      exact ⟨w, hw.imp id (And.imp_left (H.extra m hm _ _)),
        hv.imp_right (And.imp_left (H.tie m hm))⟩
  | _ => exact h

theorem WinFn.allowedP_exists (H : S.Sim P u u' I I') (pb : List Row) (x : Row) (pa : List Row)
    (f : WinFn) (hP : ∀ m so fr, f = .agg m so fr → P m) : ∃ v, WinFn.AllowedP u' pb x pa f v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.AllowedP]
    split
    · obtain ⟨v, hv⟩ := H.measure m (hP m sort fr rfl) Impl.lean (fr.rows sort pb x pa)
      exact ⟨v, .inl hv⟩
    · exact ⟨_, _, .inl (WinFn.allowed_valueIn pb x pa _), .inl rfl⟩
  | _ => exact ⟨_, rfl⟩

omit [Boxes.Ambient] in
theorem windowRowsWith_exists {A : List Row → Row → List Row → WinFn → Value → Prop}
    {part : List Nat} {fns : List WinFn} (hA : ∀ pb x pa, ∀ f ∈ fns, ∃ v, A pb x pa f v) :
    ∀ (s before : List Row), ∃ o, windowRowsWith A part fns before s o
  | [], _ => ⟨[], by simp [windowRowsWith]⟩
  | x :: s, before => by
    obtain ⟨vs, hvs⟩ := forall2_of_exists fns fun f hf => hA _ x _ f hf
    obtain ⟨rest, hr⟩ := windowRowsWith_exists hA s (before ++ [x])
    exact ⟨(x ++ vs) :: rest, by simp only [windowRowsWith]; exact ⟨vs, rest, rfl, hvs, hr⟩⟩

omit [Boxes.Ambient] in
theorem windowRowsWith_rows {A : List Row → Row → List Row → WinFn → Value → Prop}
    {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {o : Relation}, windowRowsWith A part fns before s o →
      Forall2 (fun x row => ∃ vs, row = x ++ vs ∧ vs.length = fns.length) s o
  | _, [], _, h => by simp only [windowRowsWith] at h; subst h; exact .nil
  | _, _ :: _, _, h => by
    simp only [windowRowsWith] at h
    obtain ⟨vs, rest, rfl, hv, hr⟩ := h
    exact .cons ⟨vs, rfl, hv.length_eq.symm⟩ (windowRowsWith_rows hr)

/-- A window over the same sorted rows: clean functions keep their values. -/
theorem windowRowsP_sim (H : S.Sim P u u' I I') {part : List Nat} {fns : List WinFn}
    {c : List Bool} (hP : ∀ f ∈ fns, f.tainted S = true → ∀ m so fr, f = .agg m so fr → P m) :
    ∀ {before s : List Row} {o : Relation}, (∀ x ∈ s, c.length = x.length) →
      windowRowsWith (fun pb x pa f v => f.tainted S = false → WinFn.AllowedP u pb x pa f v)
        part fns before s o →
      ∃ o', windowRowsP u' part fns before s o' ∧
        Forall2 (ColsAgree (c ++ fns.map (·.tainted S))) o o'
  | _, [], _, _, h => by
    simp only [windowRowsWith] at h; subst h
    exact ⟨[], by simp [windowRowsP, windowRowsWith], .nil⟩
  | before, x :: s, _, hl, h => by
    simp only [windowRowsWith] at h
    obtain ⟨vs, rest, rfl, hv, hr⟩ := h
    obtain ⟨rest', hr', hf⟩ := windowRowsP_sim H hP (fun y hy => hl y (List.mem_cons_of_mem _ hy)) hr
    have hvs : ∀ {gs : List WinFn} {ws : List Value}, (∀ f ∈ gs, f ∈ fns) →
        Forall2 (fun f v => f.tainted S = false → WinFn.AllowedP u (before.filter (samePart part x)) x
          (s.filter (samePart part x)) f v) gs ws →
        ∃ ws', Forall2 (fun f v => WinFn.AllowedP u' (before.filter (samePart part x)) x
          (s.filter (samePart part x)) f v) gs ws' ∧ ColsAgree (gs.map (·.tainted S)) ws ws' := by
      intro gs ws hsub hg
      induction hg with
      | nil => exact ⟨[], .nil, ColsAgree.nil _⟩
      | @cons f v _ _ hfv _ ih =>
        obtain ⟨ws', hf', ha⟩ := ih fun g hg => hsub g (List.mem_cons_of_mem _ hg)
        cases ht : f.tainted S with
        | false =>
          exact ⟨v :: ws', .cons (WinFn.AllowedP.sim_same H ht (hfv ht)) hf',
            ColsAgree.cons (fun _ => rfl) ha⟩
        | true =>
          obtain ⟨v', hv'⟩ := WinFn.allowedP_exists H (before.filter (samePart part x)) x
            (s.filter (samePart part x)) f (hP f (hsub f (List.mem_cons_self ..)) ht)
          exact ⟨v' :: ws', .cons hv' hf', ColsAgree.cons (by simp [ht]) ha⟩
    obtain ⟨vs', hv', ha⟩ := hvs (fun f hf => hf) hv
    exact ⟨(x ++ vs') :: rest', by simp only [windowRowsP, windowRowsWith]; exact ⟨vs', rest', rfl, hv', hr'⟩,
      .cons (ColsAgree.append (hl x (List.mem_cons_self ..)) (ColsAgree.refl _ _) ha) hf⟩

/-! ## Nodes -/

omit [Boxes.Ambient] in
theorem perm_isEmpty_eq {l l' : List α} (h : l.Perm l') : l.isEmpty = l'.isEmpty := by
  have := h.length_eq
  cases l <;> cases l' <;> simp_all

omit [Boxes.Ambient] in
theorem Forall2.isEmpty_eq {R : α → β → Prop} {l : List α} {l' : List β} (h : Forall2 R l l') :
    l.isEmpty = l'.isEmpty := by
  have := h.length_eq
  cases l <;> cases l' <;> simp_all

omit [Boxes.Ambient] in
theorem ColsAgree.set {c : List Bool} {x y : Row} (h : ColsAgree c x y) (i : Nat) (v : Value) :
    ColsAgree c (x.set i v) (y.set i v) := by
  refine ⟨by simp [h.1], fun j hj => ?_⟩
  have := h.2 j hj
  simp only [List.getD_eq_getElem?_getD] at this ⊢
  rw [List.getElem?_set, List.getElem?_set, h.1]
  split
  · rfl
  · exact this

omit [Boxes.Ambient] in
theorem crossRows_agree {c d : List Bool} {x x' y y' : Relation}
    (hl : ∀ a ∈ x, c.length = a.length) (hx : Forall2 (ColsAgree c) x x')
    (hy : Forall2 (ColsAgree d) y y') :
    Forall2 (ColsAgree (c ++ d)) (crossRows x y) (crossRows x' y') := by
  unfold crossRows
  exact Forall2.flatMap_mem hx fun a ha a' haa =>
    Forall2.map_mem hy fun _ _ _ hbb => ColsAgree.append (hl a ha) haa hbb

omit [Boxes.Ambient] in
theorem emit_agree {t : Taint} {x y : Row} (h : ColsAgree t.cols x y) :
    ∀ m : List Nat, ColsAgree (m.map t.col) (m.map (x.getD · .null)) (m.map (y.getD · .null))
  | [] => ColsAgree.nil _
  | i :: m => ColsAgree.cons (fun hi => h.2 i hi) (emit_agree h m)

omit [Boxes.Ambient] in
theorem unnestRow_agree {c : List Bool} {k : Nat} (hk : c.getD k false = false) {x y : Row}
    (h : ColsAgree c x y) : Forall2 (ColsAgree c) (unnestRow k x) (unnestRow k y) := by
  unfold unnestRow
  rw [h.2 k hk]
  split
  · next vs _ =>
    exact Forall2.map_mem (R := (· = ·)) (Forall2.refl fun _ _ => rfl)
      fun v _ v' (hv : v = v') => hv ▸ h.set k v
  · exact .nil

theorem leftJoinRow_permWith {on : Expr} {n : Nat} {y y' : Relation} (hy : y.Perm y') (x : Row) (J : Impl) :
    (leftJoinRow on n y x J).Perm (leftJoinRow on n y' x J) := by
  have hm := (hy.map (x ++ ·)).filter fun row => (on.eval row J).isTrue
  have he := perm_isEmpty_eq hm
  simp only [leftJoinRow]
  rw [he]
  split
  · exact .refl _
  · exact hm

theorem leftJoinRow_agree (H : S.Sim P u u' I I') {on : Expr} {n : Nat} {c d : List Bool}
    {r o : Bool} (hon : on.tainted S ⟨c ++ d, r, o⟩ = false) {x x' : Row} (hl : c.length = x.length)
    (hx : ColsAgree c x x') {y y' : Relation} (hy : Forall2 (ColsAgree d) y y') :
    Forall2 (ColsAgree (c ++ d)) (leftJoinRow on n y x I) (leftJoinRow on n y' x' I') := by
  have hm : Forall2 (ColsAgree (c ++ d)) ((y.map (x ++ ·)).filter fun row => (on.eval row I).isTrue)
      ((y'.map (x' ++ ·)).filter fun row => (on.eval row I').isTrue) :=
    Forall2.filter (fun a b hab => by rw [Expr.eval_taint H hon hab])
      (Forall2.map_mem hy fun _ _ _ hbb => ColsAgree.append hl hx hbb)
  have he := hm.isEmpty_eq
  simp only [leftJoinRow]
  rw [← he]
  split
  · exact .cons (ColsAgree.append hl hx (ColsAgree.refl _ _)) .nil
  · exact hm

theorem hasMatch_agree (H : S.Sim P u u' I I') {on : Expr} {c d : List Bool}
    (hon : on.tainted S ⟨c ++ d, false, false⟩ = false) {x x' : Row} (hl : c.length = x.length)
    (hx : ColsAgree c x x') {y oy y' : Relation} (hoy : oy.Perm y) (hy : Forall2 (ColsAgree d) oy y') :
    hasMatch on y x I = hasMatch on y' x' I' := by
  unfold hasMatch
  rw [← perm_any_eq hoy]
  exact Forall2.any_eq (fun a b hab => by
    rw [Expr.eval_taint H hon (t := ⟨c ++ d, false, false⟩) (ColsAgree.append hl hx hab)]) hy

omit [Boxes.Ambient] in
theorem Rel.taint_length {cat : Catalog} :
    ∀ {r : Rel}, r.WF cat → (r.taint S cat).cols.length = r.arity cat
  | .read _, _ => by simp [Rel.taint, Taint.clean, Rel.arity]
  | .values _ _, _ => by simp [Rel.taint, Taint.clean, Rel.arity]
  | .filter r _, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h.1
  | .project r es, h => by
    simp only [Rel.taint, Rel.arity, List.length_append, List.length_map, Rel.taint_length h.1]
  | .emit r m, _ => by simp [Rel.taint, Rel.arity]
  | .cross a b, h => by
    simp only [Rel.taint, Rel.arity, List.length_append, Rel.taint_length h.1, Rel.taint_length h.2]
  | .join a b _ _, h => by
    simp only [Rel.taint, Rel.arity, List.length_append, Rel.taint_length h.1,
      Rel.taint_length h.2.1]
  | .fetch r _ _, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h
  | .unionAll a b, h => by
    simp only [Rel.taint, Rel.arity, orCols_length, Rel.taint_length h.1, Rel.taint_length h.2.1,
      h.2.2, Nat.max_self]
  | .window r _ _ fns, h => by
    simp only [Rel.taint, Rel.arity, List.length_append, List.length_map, Rel.taint_length h.1]
  | .semi a _ _ _, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h.1
  | .orderBy r _, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h.1
  | .distinct r, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h
  | .aggregate _ gs ms, _ => by simp [Rel.taint, Rel.arity]
  | .unnest r _, h => by simp only [Rel.taint, Rel.arity]; exact Rel.taint_length h.1

/-- Rows that agree with a result's are as long as the taint is. -/
theorem taint_len {cat : Catalog} (hcat : cat.WF) {r : Rel} (hwf : r.WF cat) {oi i' : Relation}
    (hi : r.AllowedI u' I' cat i') (hf : Forall2 (ColsAgree (r.taint S cat).cols) oi i') :
    ∀ a ∈ oi, (r.taint S cat).cols.length = a.length := fun a ha => by
  obtain ⟨b, hb, hab⟩ := Forall2.mem_left hf ha
  rw [Rel.taint_length hwf, hab.1, Rel.AllowedI.arity hcat hwf hi b hb]

/-! ## Any value at a tainted site (ruling 631, amendment D) -/

/-- `aggAllowedP` of the clean measures alone: a measure the sources taint gives any value. -/
def aggAllowedOpen (S : TaintSources) (t : Taint) (u : ProfileTable) (I : Impl) (gs : List Expr)
    (ms : List Measure) (rows out : Relation) : Prop :=
  if gs.isEmpty then ∃ vs, out = [vs] ∧
    Forall2 (fun m v => m.tainted S t = false → m.AllowedP u I rows v) ms vs
  else ∃ ks, IsReps Row.canon (rows.map fun row => groupKey gs row I) ks ∧
    Forall2 (fun k row => ∃ vs, row = k ++ vs ∧
      Forall2 (fun m v => m.tainted S t = false →
        m.AllowedP u I (Substrait.groupRows gs rows k I) v) ms vs) ks out

/-- **The results `u` allows, but for the values the sources `S` taint**, which may be anything
(ruling 631, amendment D). `Rel.AllowedI u I`, where a projected expression, a measure or a
window's function that `S` taints gives any value, and a sort `S` taints any order. A filter, a
join, a group key and a `DISTINCT` stay as they are: where one reads a tainted column, the taint
says the rows may differ, and nothing is claimed of them (`Taint.rows`).

An engine's result is one of these where its table describes it at every other site: a `SUM` that
leaves its type and is a wider integer in the engine's own SQL is a source
(`TaintSources.orSums`), and so is whatever reads it. At an `ORDER BY` whose order is tainted, the result
is any permutation of the rows. The table must have an order for the keys at all
(`SortedP u keys []`), which says nothing of the result and is checked, not assumed
(`ProfileTable.sortedP_nil`). -/
def Rel.AllowedOpen (S : TaintSources) (u : ProfileTable) (I : Impl) (cat : Catalog) :
    Rel → Relation → Prop
  | .read tb, out => out.Perm (cat tb).rows
  | .values _ rows, out => out.Perm rows
  | .filter r c, out => ∃ i, r.AllowedOpen S u I cat i ∧ out = i.filter fun row => (c.eval row I).isTrue
  | .project r es, out => ∃ i, r.AllowedOpen S u I cat i ∧
      Forall2 (fun row o => ∃ vs, o = row ++ vs ∧
        Forall2 (fun e v => e.tainted S (r.taint S cat) = false → v = e.eval row I) es vs) i out
  | .emit r m, out => ∃ i, r.AllowedOpen S u I cat i ∧ out = i.map fun row => m.map (row.getD · .null)
  | .cross a b, out => ∃ x y, a.AllowedOpen S u I cat x ∧ b.AllowedOpen S u I cat y ∧
      out.Perm (crossRows x y)
  | .join a b .inner on, out => ∃ x y, a.AllowedOpen S u I cat x ∧ b.AllowedOpen S u I cat y ∧
      out.Perm ((crossRows x y).filter fun row => (on.eval row I).isTrue)
  | .join a b .left on, out => ∃ x y, a.AllowedOpen S u I cat x ∧ b.AllowedOpen S u I cat y ∧
      out.Perm (x.flatMap fun row => leftJoinRow on (b.arity cat) y row I)
  | .fetch r off cnt, out => ∃ i, r.AllowedOpen S u I cat i ∧ out = match cnt with
      | none => i.drop off
      | some n => (i.drop off).take n
  | .unionAll a b, out => ∃ x y, a.AllowedOpen S u I cat x ∧ b.AllowedOpen S u I cat y ∧
      out.Perm (x ++ y)
  | .window r part sort fns, out =>
      let own := (r.taint S cat).cols.any id || S.sort sort
      ∃ i, r.AllowedOpen S u I cat i ∧ ∃ s, s.Perm i ∧ (own = false → NullsSortedP u sort s) ∧
        ∃ o, out.Perm o ∧ windowRowsWith (fun pb x pa f v =>
          (own || f.tainted S) = false → WinFn.AllowedP u pb x pa f v) part fns [] s o
  | .semi a b anti on, out => ∃ x y, a.AllowedOpen S u I cat x ∧ b.AllowedOpen S u I cat y ∧
      out.Perm (x.filter fun row => hasMatch on y row I != anti)
  | .orderBy r keys, out => ∃ i, r.AllowedOpen S u I cat i ∧ out.Perm i ∧ SortedP u keys [] ∧
      (sortTainted S (r.taint S cat) keys = false → SortedP u keys out)
  | .distinct r, out => ∃ i, r.AllowedOpen S u I cat i ∧ ∃ d, IsReps Row.canon i d ∧ out.Perm d
  | .aggregate r gs ms, out => ∃ i, r.AllowedOpen S u I cat i ∧ ∃ o, out.Perm o ∧
      aggAllowedOpen S (r.taint S cat) u I gs ms i o
  | .unnest r c, out => ∃ i, r.AllowedOpen S u I cat i ∧ out.Perm (i.flatMap (unnestRow c))

omit [Boxes.Ambient] in
theorem windowRowsWith_imp {A B : List Row → Row → List Row → WinFn → Value → Prop}
    (h : ∀ pb x pa f v, A pb x pa f v → B pb x pa f v) {part : List Nat} {fns : List WinFn} :
    ∀ {before s : List Row} {o : Relation}, windowRowsWith A part fns before s o →
      windowRowsWith B part fns before s o
  | _, [], _, hw => by simpa only [windowRowsWith] using hw
  | _, _ :: _, _, hw => by
    simp only [windowRowsWith] at hw ⊢
    obtain ⟨vs, rest, ho, hv, hr⟩ := hw
    exact ⟨vs, rest, ho, hv.imp fun _ _ => h _ _ _ _ _, windowRowsWith_imp h hr⟩

omit [Boxes.Ambient] in
theorem SortedP.nil {keys : List SortKey} {out : Relation} (h : SortedP u keys out) :
    SortedP u keys [] :=
  let ⟨cmp, hc, nfs, hn, hcl, _⟩ := h
  ⟨cmp, hc, nfs, hn, hcl, .nil⟩

theorem aggAllowedP.toOpen {t : Taint} {gs : List Expr} {ms : List Measure} {rows out : Relation}
    (h : aggAllowedP u I gs ms rows out) : aggAllowedOpen S t u I gs ms rows out := by
  unfold aggAllowedP at h
  unfold aggAllowedOpen
  split
  · next hg =>
    simp only [hg, ↓reduceIte] at h
    obtain ⟨vs, ho, hv⟩ := h
    exact ⟨vs, ho, Forall2.imp
      (S := fun (m : Measure) (v : Value) => m.tainted S t = false → m.AllowedP u I rows v)
      (fun _ _ hv _ => hv) hv⟩
  · next hg =>
    simp only [hg, ↓reduceIte, Bool.false_eq_true] at h
    obtain ⟨ks, hks, hr⟩ := h
    exact ⟨ks, hks, Forall2.imp (fun k _ ⟨vs, ho, hv⟩ =>
      ⟨vs, ho, Forall2.imp
        (S := fun (m : Measure) (v : Value) =>
          m.tainted S t = false → m.AllowedP u I (Substrait.groupRows gs rows k I) v)
        (fun _ _ hv _ => hv) hv⟩) hr⟩

/-- **Each result `u` allows is one it allows but for the tainted values**, whatever the sources. -/
theorem Rel.AllowedI.toOpen {cat : Catalog} :
    ∀ {r : Rel} {out : Relation}, r.AllowedI u I cat out → r.AllowedOpen S u I cat out
  | .read _, _, h | .values _ _, _, h => h
  | .filter _ _, _, ⟨i, hi, h⟩ | .emit _ _, _, ⟨i, hi, h⟩ | .fetch _ _ _, _, ⟨i, hi, h⟩
  | .distinct _, _, ⟨i, hi, h⟩ | .unnest _ _, _, ⟨i, hi, h⟩ => ⟨i, Rel.AllowedI.toOpen hi, h⟩
  | .project _ es, _, ⟨i, hi, h⟩ => by
    subst h
    exact ⟨i, Rel.AllowedI.toOpen hi, forall₂_map_self i fun row _ =>
      ⟨_, rfl, forall₂_map_self es fun _ _ _ => rfl⟩⟩
  | .cross _ _, _, ⟨x, y, hx, hy, h⟩ | .join _ _ .inner _, _, ⟨x, y, hx, hy, h⟩
  | .join _ _ .left _, _, ⟨x, y, hx, hy, h⟩ | .unionAll _ _, _, ⟨x, y, hx, hy, h⟩
  | .semi _ _ _ _, _, ⟨x, y, hx, hy, h⟩ => ⟨x, y, Rel.AllowedI.toOpen hx, Rel.AllowedI.toOpen hy, h⟩
  | .window _ _ _ _, _, ⟨i, hi, s, hs, hn, o, ho, hw⟩ => by
    refine ⟨i, Rel.AllowedI.toOpen hi, s, hs, fun _ => hn, o, ho, windowRowsWith_imp ?_ hw⟩
    intro _ _ _ _ _ hv _
    exact hv
  | .orderBy _ _, _, ⟨i, hi, ho, hs⟩ => ⟨i, Rel.AllowedI.toOpen hi, ho, hs.nil, fun _ => hs⟩
  | .aggregate _ _ _, _, ⟨i, hi, o, ho, hg⟩ => ⟨i, Rel.AllowedI.toOpen hi, o, ho, aggAllowedP.toOpen hg⟩

/-! ## The simulation -/

/-- **The taint's simulation** (ruling 384 S1, S2; ruling 631, amendment D): where the sources are
the only sites at which `u`, `I` and `u'`, `I'` differ, every result `u` allows but for the
tainted values (`Rel.AllowedOpen`), for a plan with clean rows, has a result `u'` allows that
agrees with it on the clean columns, row for row up to order, in order while the order is clean. -/
theorem Rel.taint_simOpen {cat : Catalog} (hcat : cat.WF) (H : S.Sim P u u' I I') :
    ∀ {r : Rel}, r.WF cat → (r.taint S cat).rows = false →
      (∀ m ∈ r.taintedMeasures S cat, P m) → ∀ {out : Relation},
      r.AllowedOpen S u I cat out →
      ∃ out', r.AllowedI u' I' cat out' ∧ RowsSim (r.taint S cat).cols (r.taint S cat).order out out'
  | .read _, _, _, _, out, h => ⟨out, h, RowsSim.aligned (Forall2.refl fun x _ => ColsAgree.refl _ x) _⟩
  | .values _ _, _, _, _, out, h =>
    ⟨out, h, RowsSim.aligned (Forall2.refl fun x _ => ColsAgree.refl _ x) _⟩
  | .filter r c, hwf, hrows, hP, _, ⟨i, hi, hout⟩ => by
    subst hout
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨i', hi', o, ho, hf, hord⟩ := Rel.taint_simOpen hcat H hwf.1 hrows.1 hP hi
    simp only [Rel.taint]
    exact ⟨_, ⟨i', hi', rfl⟩, o.filter fun row => (c.eval row I).isTrue, ho.filter _,
      Forall2.filter (fun a b hab => by rw [Expr.eval_taint H hrows.2 hab]) hf,
      fun h => by rw [hord h]⟩
  | .project r es, hwf, hrows, hP, out, ⟨i, hi, hout⟩ => by
    simp only [Rel.taint] at hrows
    obtain ⟨i', hi', oi, hoi, hf, hord⟩ := Rel.taint_simOpen hcat H hwf.1 hrows hP hi
    have hl := taint_len (S := S) hcat hwf.1 hi' hf
    -- The projected rows in the input's aligned order: `out` itself while that is the input's.
    have ho : ∃ o, o.Perm out ∧ Forall2 (fun row o => ∃ vs, o = row ++ vs ∧
        Forall2 (fun e v => e.tainted S (r.taint S cat) = false → v = e.eval row I) es vs) oi o ∧
        ((r.taint S cat).order = false → o = out) := by
      cases h : (r.taint S cat).order with
      | false => exact ⟨out, .refl _, hord h ▸ hout, fun _ => rfl⟩
      | true =>
        obtain ⟨o, hp, ho⟩ := Forall2.perm hoi.symm hout
        exact ⟨o, hp.symm, ho, fun h => absurd h (by simp)⟩
    obtain ⟨o, hop, ho, hoo⟩ := ho
    simp only [Rel.taint]
    refine ⟨_, ⟨i', hi', rfl⟩, o, hop, ?_, hoo⟩
    have := Forall2.map_mem (f := id) (g := fun row => row ++ es.map (·.eval row I'))
      (S := ColsAgree ((r.taint S cat).cols ++ es.map (·.tainted S (r.taint S cat))))
      (Forall2.trans (T := fun row y => ∃ x, ((∃ vs, row = x ++ vs ∧
          Forall2 (fun e v => e.tainted S (r.taint S cat) = false → v = e.eval x I) es vs) ∧
          (r.taint S cat).cols.length = x.length) ∧ ColsAgree (r.taint S cat).cols x y)
        (fun _ x _ h hxy => ⟨x, h, hxy⟩) (ho.withLeft hl).flip hf)
      fun row _ y h => by
        obtain ⟨x, ⟨⟨vs, hrow, hvs⟩, hxl⟩, hxy⟩ := h
        subst hrow
        exact ColsAgree.append hxl hxy (Expr.evals_open H hxy hvs)
    simpa only [List.map_id] using this
  | .emit r m, hwf, hrows, hP, _, ⟨i, hi, hout⟩ => by
    subst hout
    simp only [Rel.taint] at hrows
    obtain ⟨i', hi', o, ho, hf, hord⟩ := Rel.taint_simOpen hcat H hwf.1 hrows hP hi
    simp only [Rel.taint]
    exact ⟨_, ⟨i', hi', rfl⟩, o.map fun row => m.map (row.getD · .null), ho.map _,
      Forall2.map_mem hf fun _ _ _ hab => emit_agree hab m, fun h => by rw [hord h]⟩
  | .fetch r off cnt, hwf, hrows, hP, _, ⟨i, hi, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨i', hi', o, _, hf, hord⟩ := Rel.taint_simOpen hcat H (r := r) hwf hrows.1 hP hi
    have hoi := hord hrows.2
    subst hoi
    simp only [Rel.taint]
    cases cnt with
    | none =>
      simp only at hout
      subst hout
      exact ⟨_, ⟨i', hi', rfl⟩, RowsSim.aligned (Forall2.drop off hf) _⟩
    | some n =>
      simp only at hout
      subst hout
      exact ⟨_, ⟨i', hi', rfl⟩, RowsSim.aligned (Forall2.take n (Forall2.drop off hf)) _⟩
  | .cross a b, hwf, hrows, hP, out, ⟨x, y, hx, hy, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨x', hx', ox, hox, hfx, -⟩ := Rel.taint_simOpen hcat H hwf.1 hrows.1 (fun m hm => hP m (List.mem_append_left _ hm)) hx
    obtain ⟨y', hy', oy, hoy, hfy, -⟩ := Rel.taint_simOpen hcat H hwf.2 hrows.2 (fun m hm => hP m (List.mem_append_right _ hm)) hy
    obtain ⟨out', hp, hf⟩ := perm_align (hout.trans (crossRows_perm hox.symm hoy.symm))
      (crossRows_agree (taint_len (S := S) hcat hwf.1 hx' hfx) hfx hfy)
    simp only [Rel.taint]
    exact ⟨out', ⟨x', y', hx', hy', hp⟩, RowsSim.aligned hf _⟩
  | .join a b .inner on, hwf, hrows, hP, out, ⟨x, y, hx, hy, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨⟨hra, hrb⟩, hon⟩ := hrows
    obtain ⟨x', hx', ox, hox, hfx, -⟩ := Rel.taint_simOpen hcat H hwf.1 hra (fun m hm => hP m (List.mem_append_left _ hm)) hx
    obtain ⟨y', hy', oy, hoy, hfy, -⟩ := Rel.taint_simOpen hcat H hwf.2.1 hrb (fun m hm => hP m (List.mem_append_right _ hm)) hy
    obtain ⟨out', hp, hf⟩ := perm_align
      (hout.trans ((crossRows_perm hox.symm hoy.symm).filter _))
      (Forall2.filter (fun a b hab => by rw [Expr.eval_taint H hon hab])
        (crossRows_agree (taint_len (S := S) hcat hwf.1 hx' hfx) hfx hfy))
    simp only [Rel.taint]
    exact ⟨out', ⟨x', y', hx', hy', hp⟩, RowsSim.aligned hf _⟩
  | .join a b .left on, hwf, hrows, hP, out, ⟨x, y, hx, hy, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨⟨hra, hrb⟩, hon⟩ := hrows
    obtain ⟨x', hx', ox, hox, hfx, -⟩ := Rel.taint_simOpen hcat H hwf.1 hra (fun m hm => hP m (List.mem_append_left _ hm)) hx
    obtain ⟨y', hy', oy, hoy, hfy, -⟩ := Rel.taint_simOpen hcat H hwf.2.1 hrb (fun m hm => hP m (List.mem_append_right _ hm)) hy
    have hl := taint_len (S := S) hcat hwf.1 hx' hfx
    obtain ⟨out', hp, hf⟩ := perm_align
      (hout.trans ((List.Perm.flatMap_right _ hox.symm).trans
        (perm_flatMap_congr fun row _ => leftJoinRow_permWith hoy.symm row I)))
      (Forall2.flatMap_mem hfx fun a ha _ haa => leftJoinRow_agree H hon (hl a ha) haa hfy)
    simp only [Rel.taint]
    exact ⟨out', ⟨x', y', hx', hy', hp⟩, RowsSim.aligned hf _⟩
  | .unionAll a b, hwf, hrows, hP, out, ⟨x, y, hx, hy, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨x', hx', ox, hox, hfx, -⟩ := Rel.taint_simOpen hcat H hwf.1 hrows.1 (fun m hm => hP m (List.mem_append_left _ hm)) hx
    obtain ⟨y', hy', oy, hoy, hfy, -⟩ := Rel.taint_simOpen hcat H hwf.2.1 hrows.2 (fun m hm => hP m (List.mem_append_right _ hm)) hy
    obtain ⟨out', hp, hf⟩ := perm_align (hout.trans (hox.symm.append hoy.symm))
      (Forall2.append
        (hfx.imp fun _ _ h => h.mono fun j hj => by
          rw [orCols_getD, Bool.or_eq_false_iff] at hj; exact hj.1)
        (hfy.imp fun _ _ h => h.mono fun j hj => by
          rw [orCols_getD, Bool.or_eq_false_iff] at hj; exact hj.2))
    simp only [Rel.taint]
    exact ⟨out', ⟨x', y', hx', hy', hp⟩, RowsSim.aligned hf _⟩
  | .window r part sort fns, hwf, hrows, hP, out, ⟨i, hi, s, hs, hns, o, hout, hw⟩ => by
    simp only [Rel.taint] at hrows
    obtain ⟨i', hi', oi, hoi, hfi, -⟩ := Rel.taint_simOpen hcat H hwf.1 hrows (fun m hm => hP m (List.mem_append_left _ hm)) hi
    have hl := taint_len (S := S) hcat hwf.1 hi' hfi
    have hls : ∀ x ∈ s, (r.taint S cat).cols.length = x.length := fun x hx =>
      hl x (hoi.mem_iff.mpr (hs.mem_iff.mp hx))
    simp only [Rel.taint]
    cases hown : ((r.taint S cat).cols.any id || S.sort sort) with
    | true =>
      obtain ⟨s', hs', hns'⟩ := H.nullsSorted sort i'
      obtain ⟨o', ho'⟩ := windowRowsWith_exists (part := part) (fns := fns)
        (fun pb x pa f hf => WinFn.allowedP_exists H pb x pa f fun m so fr hfe =>
          hP m (List.mem_append_right _ (List.mem_filterMap.mpr ⟨f, hf, by subst hfe; simp [hown]⟩)))
        s' []
      obtain ⟨i2, hi2, hf2⟩ := Forall2.perm (hoi.trans hs.symm) hfi
      obtain ⟨o2, ho2, hfo2⟩ := Forall2.perm (hs'.trans hi2) (windowRowsWith_rows ho')
      have hfo := (windowRowsWith_rows hw).withLeft hls
      have h1 : Forall2 (fun row x2 => ∃ x, ((∃ vs, row = x ++ vs ∧ vs.length = fns.length) ∧
          (r.taint S cat).cols.length = x.length) ∧ ColsAgree (r.taint S cat).cols x x2) o i2 :=
        Forall2.trans (fun _ x _ h hxx => ⟨x, h, hxx⟩) hfo.flip hf2
      have hc : Forall2 (ColsAgree ((r.taint S cat).cols ++
          fns.map fun f => ((r.taint S cat).cols.any id || S.sort sort) || f.tainted S)) o o2 :=
        Forall2.trans (fun row x2 row2 (h : ∃ x, ((∃ vs, row = x ++ vs ∧ vs.length = fns.length) ∧
            (r.taint S cat).cols.length = x.length) ∧ ColsAgree (r.taint S cat).cols x x2)
            (hb : ∃ vs, row2 = x2 ++ vs ∧ vs.length = fns.length) => by
            obtain ⟨x, ⟨⟨vs, rfl, hvl⟩, hxl⟩, hxx⟩ := h
            obtain ⟨vs2, rfl, hvl2⟩ := hb
            exact ColsAgree.append hxl hxx (ColsAgree.of_tainted (by simp [hown])
              (by simp [hvl]) (by simp [hvl2])))
          h1 hfo2
      obtain ⟨out', hp, hf⟩ := perm_align hout hc
      refine ⟨out', ⟨i', hi', s', hs', hns', o', hp.trans ho2.symm, ho'⟩, RowsSim.aligned ?_ _⟩
      simpa [hown] using hf
    | false =>
      have hns := hns hown
      simp only [hown, Bool.false_or] at hw
      simp only [Bool.or_eq_false_iff] at hown
      have hcl := clean_getD hown.1
      have heq : oi = i' := Forall2.eq (hfi.imp fun a b h => h.eq_of_clean hown.1)
      subst heq
      have hns' : NullsSortedP u' sort s :=
        NullsSortedP.sim H hown.2 (fun k _ => hcl k.col) (Forall2.refl fun x _ => ColsAgree.refl _ x)
          hns
      obtain ⟨o', hw', hfo⟩ := windowRowsP_sim H (fun f hf ht m so fr hfe =>
        hP m (List.mem_append_right _ (List.mem_filterMap.mpr ⟨f, hf, by subst hfe; simp [ht]⟩)))
        hls hw
      obtain ⟨out', hp, hf⟩ := perm_align hout hfo
      refine ⟨out', ⟨oi, hi', s, hs.trans hoi.symm, hns', o', hp, hw'⟩, RowsSim.aligned ?_ _⟩
      simpa [hown.1, hown.2] using hf
  | .semi a b anti on, hwf, hrows, hP, out, ⟨x, y, hx, hy, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨⟨hra, hrb⟩, hon⟩ := hrows
    obtain ⟨x', hx', ox, hox, hfx, -⟩ := Rel.taint_simOpen hcat H hwf.1 hra (fun m hm => hP m (List.mem_append_left _ hm)) hx
    obtain ⟨y', hy', oy, hoy, hfy, -⟩ := Rel.taint_simOpen hcat H hwf.2.1 hrb (fun m hm => hP m (List.mem_append_right _ hm)) hy
    have hfl := hfx.withLeft (taint_len (S := S) hcat hwf.1 hx' hfx)
    obtain ⟨out', hp, hf⟩ := perm_align (hout.trans (hox.symm.filter _))
      ((Forall2.filter (p := fun row => hasMatch on y row I != anti)
        (p' := fun row => hasMatch on y' row I' != anti) (fun a b hab => by
          rw [hasMatch_agree H hon hab.2 hab.1 hoy hfy]) hfl).imp fun _ _ h => h.1)
    simp only [Rel.taint]
    exact ⟨out', ⟨x', y', hx', hy', hp⟩, RowsSim.aligned hf _⟩
  | .orderBy r keys, hwf, hrows, hP, out, ⟨i, hi, hout, hnil, hsorted⟩ => by
    simp only [Rel.taint] at hrows
    obtain ⟨i', hi', oi, hoi, hfi, -⟩ := Rel.taint_simOpen hcat H hwf.1 hrows hP hi
    simp only [Rel.taint]
    cases hst : sortTainted S (r.taint S cat) keys with
    | false =>
      obtain ⟨hss, hsk⟩ := sortTainted_false hst
      obtain ⟨out', hp, hf⟩ := perm_align (hout.trans hoi.symm) hfi
      exact ⟨out', ⟨i', hi', hp, SortedP.sim H hss hsk hf (hsorted hst)⟩, RowsSim.aligned hf _⟩
    | true =>
      obtain ⟨s', hs', hsort'⟩ := H.sorted keys i' [] hnil
      obtain ⟨o2, ho2, hf2⟩ := Forall2.perm hs'.symm hfi.flip
      exact ⟨s', ⟨i', hi', hs', hsort'⟩, o2, ho2.symm.trans (hoi.trans hout.symm),
        hf2.flip, fun h => absurd h (by simp)⟩
  | .distinct r, hwf, hrows, hP, out, ⟨i, hi, d, hd, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨i', hi', oi, hoi, hfi, -⟩ := Rel.taint_simOpen hcat H (r := r) hwf hrows.1 hP hi
    have heq : oi = i' := Forall2.eq (hfi.imp fun a b h => h.eq_of_clean hrows.2)
    subst heq
    simp only [Rel.taint]
    exact ⟨out, ⟨oi, hi', d, hd.congr fun y => hoi.mem_iff.symm, hout⟩,
      RowsSim.aligned (Forall2.refl fun x _ => ColsAgree.refl _ x) _⟩
  | .aggregate r gs ms, hwf, hrows, hP, out, ⟨i, hi, o, hout, hagg⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨hr, hgs⟩ := hrows
    obtain ⟨i', hi', oi, hoi, hfi, -⟩ := Rel.taint_simOpen hcat H hwf.1 hr (fun m hm => hP m (List.mem_append_left _ hm)) hi
    have hg : ∀ g ∈ gs, g.tainted S (r.taint S cat) = false := by simpa using hgs
    have hkey : ∀ a b, ColsAgree (r.taint S cat).cols a b → groupKey gs a I = groupKey gs b I' :=
      fun a b h => List.map_congr_left fun g hgm => Expr.eval_taint H (hg g hgm) h
    have hgrp : ∀ k, ∃ o, o.Perm (Substrait.groupRows gs i k I) ∧
        Forall2 (ColsAgree (r.taint S cat).cols) o (Substrait.groupRows gs i' k I') := fun k =>
      ⟨oi.filter fun row => (groupKey gs row I).canon == k.canon, hoi.filter _,
        Forall2.filter (fun a b h => by rw [hkey a b h]) hfi⟩
    have hPm : ∀ m ∈ ms, m.tainted S (r.taint S cat) = true → P m := fun m hm ht =>
      hP m (List.mem_append_right _ (List.mem_filter.mpr ⟨hm, ht⟩))
    simp only [Rel.taint]
    cases hgE : gs.isEmpty with
    | true =>
      simp only [aggAllowedOpen, hgE, ↓reduceIte] at hagg
      obtain ⟨vs, rfl, hvs⟩ := hagg
      obtain ⟨vs', hvs', hva⟩ := measures_sim H ⟨oi, hoi, hfi⟩ hvs hPm
      have hg0 : gs = [] := List.isEmpty_iff.mp hgE
      obtain ⟨out', hp, hf⟩ := perm_align hout
        (.cons (by simpa [hg0] using hva) .nil : Forall2 (ColsAgree
          (gs.map (·.tainted S (r.taint S cat)) ++ ms.map (·.tainted S (r.taint S cat)))) [vs] [vs'])
      refine ⟨out', ⟨i', hi', [vs'], hp, ?_⟩, RowsSim.aligned hf _⟩
      simp only [aggAllowedP, hgE, ↓reduceIte]
      exact ⟨vs', rfl, hvs'⟩
    | false =>
      simp only [aggAllowedOpen, hgE, ↓reduceIte, Bool.false_eq_true] at hagg
      obtain ⟨ks, hks, hf⟩ := hagg
      have hkeys : oi.map (fun row => groupKey gs row I) = i'.map (fun row => groupKey gs row I') :=
        Forall2.eq (Forall2.map_mem (f := fun row => groupKey gs row I)
          (g := fun row => groupKey gs row I') hfi fun a _ b h => hkey a b h)
      have hks' : IsReps Row.canon (i'.map fun row => groupKey gs row I') ks :=
        hks.congr fun y => by rw [← hkeys]; exact ((hoi.map _).mem_iff).symm
      have hkl : ∀ k ∈ ks, k.length = gs.length := fun k hk => by
        obtain ⟨y, hy, hc, -⟩ := hks.2.1 k hk
        obtain ⟨row, -, rfl⟩ := List.mem_map.mp hy
        have := congrArg List.length hc
        simpa [Row.canon, groupKey] using this
      have hmk : ∀ {ks' : List Row} {o : Relation}, (∀ k ∈ ks', k.length = gs.length) →
          Forall2 (fun k row => ∃ vs, row = k ++ vs ∧
            Forall2 (fun m v => m.tainted S (r.taint S cat) = false →
              m.AllowedP u I (Substrait.groupRows gs i k I) v) ms vs) ks' o →
          ∃ o', Forall2 (fun k row => ∃ vs, row = k ++ vs ∧
            Forall2 (fun m v => m.AllowedP u' I' (Substrait.groupRows gs i' k I') v) ms vs) ks' o' ∧
            Forall2 (ColsAgree (gs.map (·.tainted S (r.taint S cat)) ++
              ms.map (·.tainted S (r.taint S cat)))) o o' := by
        intro ks' o hl h
        induction h with
        | nil => exact ⟨[], .nil, .nil⟩
        | @cons k row _ _ hkr _ ih =>
          obtain ⟨o', hf', ha⟩ := ih fun k' hk' => hl k' (List.mem_cons_of_mem _ hk')
          obtain ⟨vs, rfl, hvs⟩ := hkr
          obtain ⟨vs', hvs', hva⟩ := measures_sim H (hgrp k) hvs hPm
          exact ⟨(k ++ vs') :: o', .cons ⟨vs', rfl, hvs'⟩ hf',
            .cons (ColsAgree.append (by simp [hl k (List.mem_cons_self ..)]) (ColsAgree.refl _ _) hva)
              ha⟩
      obtain ⟨o', hf', ha⟩ := hmk hkl hf
      obtain ⟨out', hp, hfo⟩ := perm_align hout ha
      refine ⟨out', ⟨i', hi', o', hp, ?_⟩, RowsSim.aligned hfo _⟩
      simp only [aggAllowedP, hgE, ↓reduceIte, Bool.false_eq_true]
      exact ⟨ks, hks', hf'⟩
  | .unnest r c, hwf, hrows, hP, out, ⟨i, hi, hout⟩ => by
    simp only [Rel.taint, Bool.or_eq_false_iff] at hrows
    obtain ⟨i', hi', oi, hoi, hfi, -⟩ := Rel.taint_simOpen hcat H hwf.1 hrows.1 hP hi
    obtain ⟨out', hp, hf⟩ := perm_align (hout.trans (List.Perm.flatMap_right _ hoi.symm))
      (Forall2.flatMap_mem hfi fun _ _ _ hab => unnestRow_agree hrows.2 hab)
    simp only [Rel.taint]
    exact ⟨out', ⟨i', hi', hp⟩, RowsSim.aligned hf _⟩

/-- `Rel.taint_simOpen`, of a result that `u` allows at the tainted values too. -/
theorem Rel.taint_sim {cat : Catalog} (hcat : cat.WF) (H : S.Sim P u u' I I') {r : Rel}
    (hwf : r.WF cat) (hrows : (r.taint S cat).rows = false) (hP : ∀ m ∈ r.taintedMeasures S cat, P m)
    {out : Relation} (h : r.AllowedI u I cat out) :
    ∃ out', r.AllowedI u' I' cat out' ∧ RowsSim (r.taint S cat).cols (r.taint S cat).order out out' :=
  Rel.taint_simOpen hcat H hwf hrows hP h.toOpen

/-- More sources leave less to agree on. -/
theorem TaintSources.Sim.mono {S' : TaintSources} (H : S.Sim P u u' I I') (h : S.Le S') :
    S'.Sim P u u' I I' where
  call c hc := H.call c (h.call c hc)
  nullOk keys hs := H.nullOk keys (h.sort keys hs)
  clustered keys hs := H.clustered keys (h.sort keys hs)
  agg m hm := H.agg m (h.measure m hm)
  extra m hm := H.extra m (h.measure m hm)
  tie m hm := H.tie m (h.measure m hm)
  winSum hw := H.winSum (h.winSum hw)
  sorted := H.sorted
  nullsSorted := H.nullsSorted
  measure := H.measure

end Substrait
