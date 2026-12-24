import SubstraitLean.Statements

/-!
# Two checked requests, one reading the other's output (#4641, T2)

A request `F` reads, as its table `x`, the output of a request `G` that
`sverify` checked. `F`'s theorems take `DataMeets F` as their hypothesis on
the data, so the output of `G` must meet what `F` asks of `x`. `linkB` is a
check on the two requests and `G`'s report that decides this for every
result the reference allows for `G`'s transformation:

* each precondition `F` places on `x` is an expression a proved
  postcondition of `G` selects (`verified_selected_allowed`, T1);
* each key `F` places on `x` covers a key `G`'s report proves
  (`check_keys_sound_allowed`);
* `G`'s analysis of its output lies within `F`'s schema for `x`
  (`Rel.aeval_sound_allowedKeyed`), so the link does not rest on
  `Report.output`, which is tested and not proved;
* nothing else lies on `x`: this first version refuses a range, a row cap, a
  minimum row count or a foreign key on a derived input.

`bind_link` turns a link into `DataMeets F` on the catalog with `x` bound to
an allowed result of `G`, and `verified_after_allowed` composes it with T1:
a postcondition `F` verified holds after `G`. The producer need not be
determined, since every result it allows is a fitting input.
-/

namespace Substrait.ContractCheck

open Lean (Json)
open Parse

variable [Boxes.Ambient]

/-- The obligations `DataMeets` places on one table: `tb` meets what `R`
asks of its table `t`. -/
structure Request.MeetsAt (R : Request) (t : String) (tb : Table) : Prop where
  arity : tb.arity = (R.cat t).arity
  schemas : ∀ row ∈ tb.rows, EnvMem (R.schemas t) row
  pre : ∀ row ∈ tb.rows, ∀ e ∈ R.preOf t, (e.eval row).isTrue = true
  keys : ∀ k ∈ R.keysOf t, KeyOn k tb.rows
  ranges : ∀ c ∈ R.rangesOf t, RangeOn c tb.rows
  caps : ∀ n, R.caps t = some n → tb.rows.length ≤ n
  minRows : R.minRowsOf t ≤ tb.rows.length

/-- **The data meets a request table by table**, and its foreign keys across
tables. -/
theorem dataMeets_iff {R : Request} {data : Catalog} :
    DataMeets R data ↔
      data.WF ∧ (∀ t, R.MeetsAt t (data t)) ∧ R.foreignKeysOf.Hold data :=
  ⟨fun h => ⟨h.wf, fun t => ⟨h.arity t, h.schemas t, h.pre t, h.keys t, h.ranges t, h.caps t,
      h.minRows t⟩, h.fks⟩,
    fun ⟨hw, hm, hf⟩ => ⟨hw, fun t => (hm t).arity, fun t => (hm t).schemas, fun t => (hm t).pre,
      fun t => (hm t).keys, fun t => (hm t).ranges, fun t => (hm t).caps, fun t => (hm t).minRows,
      hf⟩⟩

/-- The abstract values `G`'s analysis gives the rows of its transformation
`U`'s results, from `G`'s description of its inputs. -/
def Request.outEnv (G : Request) (U : Plan) : List AVal :=
  let K := Request.memoKnowledge G.knowsTable G.know
  U.root.aeval G.cat K.cols K.facts (K.windows G.cat)

/-- `a` lies within `b`: `b` leaves a list's elements and a struct's fields
open, and joining `a` to it changes none of its other fields. -/
def _root_.Substrait.AVal.coversB (a b : AVal) : Bool :=
  let j := a.join b
  b.elems.isNone && b.fields.isNone && j.null == b.null && decide (j.int = b.int) &&
    j.tt == b.tt && j.ff == b.ff && j.str == b.str && decide (j.strs = b.strs) &&
    decide (j.nk = b.nk) && j.list == b.list && decide (j.card = b.card) && j.struct == b.struct &&
    j.ascii == b.ascii && j.plain == b.plain && j.upperAgreed == b.upperAgreed &&
    j.lowerAgreed == b.lowerAgreed

omit [Boxes.Ambient] in
theorem _root_.Substrait.AVal.join_eq_of_coversB {a b : AVal} (h : a.coversB b = true) : a.join b = b := by
  obtain ⟨n, i, t, f, s, ss, k, l, e, c, st, fs, as, pl, up, lo⟩ := a
  obtain ⟨n', i', t', f', s', ss', k', l', e', c', st', fs', as', pl', up', lo'⟩ := b
  simp only [AVal.coversB, Bool.and_eq_true, beq_iff_eq, Option.isNone_iff_eq_none,
    decide_eq_true_eq] at h
  obtain ⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨⟨he, hf⟩, h1⟩, h2⟩, h3⟩, h4⟩, h5⟩, h6⟩, h7⟩, h8⟩, h9⟩, h10⟩, h11⟩, h12⟩,
    h13⟩, h14⟩ := h
  subst he hf
  revert h1 h2 h3 h4 h5 h6 h7 h8 h9 h10 h11 h12 h13 h14
  cases l <;> cases l' <;> cases st <;> cases st' <;>
    simp (config := { contextual := true }) [AVal.join, AVal.joinE, AVal.joinF]

/-- Every column `a` describes lies within `b`'s description of it, and past
both lists each is `top`. -/
def envCovers (a b : List AVal) : Bool :=
  (List.range (max a.length b.length)).all fun i => (a.getD i AVal.top).coversB (b.getD i AVal.top)

omit [Boxes.Ambient] in
theorem envCovers_sound {a b : List AVal} (h : envCovers a b = true) {row : Row}
    (hm : EnvMem a row) : EnvMem b row := by
  intro i
  by_cases hi : i < max a.length b.length
  · rw [← AVal.join_eq_of_coversB (List.all_eq_true.mp h i (List.mem_range.mpr hi))]
    exact AVal.mem_join_left (hm i)
  · rw [List.getD_eq_getElem?_getD, List.getElem?_eq_none (by omega)]
    exact AVal.mem_top _

/-- A proved postcondition of `G` selects `e`: every column of its `k`-th
postcondition is proved, and `e` is one of its expressions that it keeps. -/
def Request.provesSelected (G : Request) (b : Report) (U : Plan) (e : Expr) : Bool :=
  (List.range G.posts.length).any fun k => match G.posts[k]? with
    | some p => (b.ensures.getD k []).all (·.2.1) &&
        (List.range p.exprs.length).any fun i =>
          decide (p.exprs[i]? = some e) && p.mapping.contains (U.root.arity G.cat + i)
    | none => false

/-- **The link of an edge**: `F` reading the output of `G`'s transformation
`U` as its table `x` can take it as data that meets `F` there, by `G`'s
report `b`. Its width is `x`'s; `G`'s analysis of it lies within `F`'s
schema for `x`; each precondition on `x` is selected by a proved
postcondition of `G`, the same expression; each key on `x` covers a proved
key of `U`; and no range, row cap, minimum row count or foreign key lies on
`x`, from or to it. -/
def linkB (G : Request) (b : Report) (U : Plan) (F : Request) (x : String) : Bool :=
  U.root.arity G.cat == (F.cat x).arity &&
  envCovers (G.outEnv U) (F.schemas x) &&
  (F.preOf x).all (G.provesSelected b U) &&
  (F.keysOf x).all (fun k => b.keys.any fun kp => kp.2 && kp.1.all k.contains) &&
  (F.rangesOf x).isEmpty && (F.caps x).isNone && F.minRowsOf x == 0 &&
  (F.foreignKeysOf x).isEmpty &&
  F.tables.all fun e => (F.foreignKeysOf e.1).all fun fk => fk.2.1 != x

/-- The data of `F`'s other inputs: well-formed, meeting `F` at every table
but `x`, and its foreign keys held. `linkB` leaves no foreign key on `x`, so
what `df` holds at `x` does not matter. -/
structure OtherInputs (F : Request) (x : String) (df : Catalog) : Prop where
  wf : df.WF
  meets : ∀ t, t ≠ x → F.MeetsAt t (df t)
  fks : F.foreignKeysOf.Hold df

/-- **A linked output meets the consumer at its input**: every result the
reference allows for `G`'s transformation, on data that meets `G`, meets
what `F` asks of `x`. -/
theorem linkB_sound {jg : Json} {G : Request} {b : Report} {U : Plan}
    (hg : Checked jg G b U) {dg : Catalog} (hd : DataMeets G dg) {F : Request} {x : String}
    (hl : linkB G b U F x = true) {u : Relation} (hu : U.root.Allowed dg u) :
    F.MeetsAt x ⟨U.root.arity G.cat, u⟩ := by
  simp only [linkB, Bool.and_eq_true, beq_iff_eq, List.all_eq_true, List.isEmpty_iff,
    Option.isNone_iff_eq_none] at hl
  obtain ⟨⟨⟨⟨⟨⟨⟨⟨har, hcov⟩, hpre⟩, hkeys⟩, hranges⟩, hcaps⟩, hmin⟩, -⟩, -⟩ := hl
  have hwf := check_transform_wf hg.parsed hg.checked hd hg.transform
  have hcat : U.root.arity dg = U.root.arity G.cat := Rel.arity_congr hd.arity U.root
  refine ⟨har, fun row hrow => ?_, fun row hrow e he => ?_, fun k hk => ?_, ?_, ?_, ?_⟩
  · have hK : G.kenv.Sound dg :=
      G.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hd.schemas hd.pre hd.keys hd.ranges hd.minRows
    have hm := Rel.aeval_sound_allowedKeyed hd.wf hK.cols hK.facts hK.keys hwf hu row hrow
    rw [Rel.keyedWindows_congr hd.arity, (Rel.aeval_congrL hd.arity _ _ _ false _ U.root).1] at hm
    exact envCovers_sound hcov hm
  · have hs := hpre e he
    simp only [Request.provesSelected, List.any_eq_true, List.mem_range] at hs
    obtain ⟨k, -, hk⟩ := hs
    split at hk
    · rename_i p hp
      simp only [Bool.and_eq_true, List.all_eq_true, List.any_eq_true, List.mem_range,
        decide_eq_true_eq, List.contains_iff_mem] at hk
      obtain ⟨hproved, i, -, hi, hsel⟩ := hk
      have hv : Verified jg G b U k p := ⟨hg, hp, hproved⟩
      have := verified_selected_allowed hv hd hi (hcat ▸ hsel) u hu row hrow
      simp [this, Value.isTrue]
    · simp at hk
  · obtain ⟨kp, hkp, hk'⟩ := List.any_eq_true.mp (hkeys k hk)
    simp only [Bool.and_eq_true, List.all_eq_true, List.contains_iff_mem] at hk'
    obtain ⟨k', p⟩ := kp
    obtain ⟨rfl, hsub⟩ := hk'
    exact (check_keys_sound_allowed hg.parsed hg.checked hd hg.transform hkp hu).superset hsub
  · intro c hc; simp [hranges] at hc
  · intro n hn; simp [hcaps] at hn
  · simp [hmin]

omit [Boxes.Ambient] in
private theorem lookup_eq_none {β : Type} {l : List (String × β)} {t : String}
    (h : ∀ e ∈ l, e.1 ≠ t) : l.lookup t = none := by
  induction l with
  | nil => rfl
  | cons e es ih =>
    obtain ⟨k, v⟩ := e
    have hk : (t == k) = false := beq_false_of_ne (Ne.symm (h _ List.mem_cons_self))
    simp only [List.lookup, hk]
    exact ih fun e' h' => h e' (List.mem_cons_of_mem _ h')

omit [Boxes.Ambient] in
/-- A table `R` does not declare has width 0. -/
private theorem Request.cat_arity_of_undeclared {R : Request} {t : String}
    (h : ∀ e ∈ R.tables, e.1 ≠ t) : (R.cat t).arity = 0 := by
  simp [Request.cat, tablesCatalog, lookup_eq_none h]

/-- **A linked output, bound as the consumer's input, makes data that meets
the consumer**, with its other inputs as they are. -/
theorem bind_link {jg : Json} {G : Request} {b : Report} {U : Plan}
    (hg : Checked jg G b U) {dg : Catalog} (hd : DataMeets G dg) {F : Request} {x : String}
    (hl : linkB G b U F x = true) {df : Catalog} (ho : OtherInputs F x df) {u : Relation}
    (hu : U.root.Allowed dg u) : DataMeets F (df.bind x ⟨U.root.arity G.cat, u⟩) := by
  have hm := linkB_sound hg hd hl hu
  simp only [linkB, Bool.and_eq_true, List.all_eq_true, List.isEmpty_iff, bne_iff_ne] at hl
  obtain ⟨⟨-, hfx⟩, hfin⟩ := hl
  have hwf := check_transform_wf hg.parsed hg.checked hd hg.transform
  have hcat : U.root.arity dg = U.root.arity G.cat := Rel.arity_congr hd.arity U.root
  refine dataMeets_iff.mpr ⟨Catalog.bind_wf ho.wf fun row hrow => ?_, fun t => ?_, ?_⟩
  · exact hcat ▸ Rel.allowed_arity hd.wf hwf hu row hrow
  · by_cases ht : t = x
    · subst ht; simpa [Catalog.bind] using hm
    · simpa [Catalog.bind, ht] using ho.meets t ht
  · intro t fk hfk row hrow hnn
    have ht : t ≠ x := by rintro rfl; simp [hfx] at hfk
    simp only [Catalog.bind, ht, ↓reduceIte] at hrow
    by_cases hdecl : ∃ e ∈ F.tables, e.1 = t
    · obtain ⟨e, he, rfl⟩ := hdecl
      have hne : fk.2.1 ≠ x := hfin e he fk hfk
      obtain ⟨y, hy, heq⟩ := ho.fks e.1 fk hfk row hrow hnn
      exact ⟨y, by simpa [Catalog.bind, hne] using hy, heq⟩
    · exfalso
      have hlen : row.length = 0 := by
        rw [ho.wf t row hrow, (ho.meets t ht).arity,
          Request.cat_arity_of_undeclared fun e he h => hdecl ⟨e, he, h⟩]
      apply hnn
      simp [List.eq_nil_of_length_eq_zero hlen]

/-- **A postcondition verified for `F` holds after `G`** (#4641, T2): on
every result the reference allows for `F`'s transformation over its other
inputs and an allowed result of `G`'s, where the link holds and `G`'s data
meets `G`. `G` need not be determined: every result it allows is one `F`
may read. -/
theorem verified_after_allowed {jg : Json} {G : Request} {bg : Report} {U : Plan}
    (hg : Checked jg G bg U) {jf : Json} {F : Request} {bf : Report} {T : Plan} {k : Nat}
    {p : Post} (hf : Verified jf F bf T k p) {dg : Catalog} (hd : DataMeets G dg) {x : String}
    (hl : linkB G bg U F x = true) {df : Catalog} (ho : OtherInputs F x df) {u : Relation}
    (hu : U.root.Allowed dg u) {y : Relation}
    (hy : T.root.Allowed (df.bind x ⟨U.root.arity G.cat, u⟩) y) : p.HoldsOn y :=
  verified_holds_allowed hf (bind_link hg hd hl ho hu) y hy

/-! ## A recorded edge

`tests/compose/` holds a producer and a consumer request as `sverify.verify`
writes them (ruling 482, amendment C, M4). `linkB` links them, and it
refuses the same consumer with its input's columns in another order: the
first version takes no field map. -/

namespace Worked

def composeProducer : String := include_str "../tests/compose/producer.json"
def composeConsumer : String := include_str "../tests/compose/consumer.json"
def composeConsumerReordered : String := include_str "../tests/compose/consumer_reordered.json"

/-- `linkB` from the producer's transformation to the consumer's table `x`,
with the producer's report by the compiled checker. -/
def composeLink (consumer : String) : Except String Bool :=
  letI : Boxes.Ambient := Boxes.Ambient.none
  match Json.parse composeProducer, Json.parse consumer with
  | .ok jg, .ok jf => do
    let G ← parse jg
    let b ← check jg
    let F ← parse jf
    let some U := G.transform | .error "the producer has no transformation"
    return linkB G b U F "x"
  | _, _ => .error "not JSON"

#guard match composeLink composeConsumer with | .ok true => true | _ => false
#guard match composeLink composeConsumerReordered with | .ok false => true | _ => false

end Worked

end Substrait.ContractCheck
