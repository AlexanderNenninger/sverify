import Sverify.Core.AllowedP
import Sverify.Core.Kinds

/-!
# Where a double may occur (ruling 154)

One family of tests for doubles: `Value.hasDouble` of a value, exact and
nested through lists and structs, and `mayDouble` of everything static
(`Kind`, `UnFn`, `BinFn`, `AggFn`, `WinFn`, `Expr`, `Measure`, `Rel`), a
syntactic test that holds wherever a double may arise: a double literal, a
function or cast that takes or gives one, a black box, a list or struct
access, or an input column whose kind may hold a double.

The lemmas here are about values: a function that is not `mayDouble` gives no
double on arguments without one, and a value of a kind that is not
`mayDouble` holds none. On such values the options that read only doubles
(`floatOnlyOptions`) are out of scope. `Rel.transfer_of_noDouble` builds on
them.
-/

namespace Substrait

/-! ## Values -/


theorem Value.anyDouble_eq_false {vs : List Value} :
    Value.anyDouble vs = false ↔ ∀ v ∈ vs, v.hasDouble = false := by
  induction vs with
  | nil => simp [Value.anyDouble]
  | cons v vs ih => simp [Value.anyDouble, ih]

@[simp] theorem Value.hasDouble_list (vs : List Value) :
    (Value.list vs).hasDouble = Value.anyDouble vs := by simp [Value.hasDouble]

@[simp] theorem Value.hasDouble_struct (vs : List Value) :
    (Value.struct vs).hasDouble = Value.anyDouble vs := by simp [Value.hasDouble]

mutual
theorem Value.hasNaN_of_hasDouble : ∀ {v : Value}, v.hasDouble = false → v.hasNaN = false
  | .float _, h => by simp [Value.hasDouble] at h
  | .list _, h | .struct _, h => by
    simp only [Value.hasNaN]; exact Value.anyNaN_of_anyDouble (by simpa using h)
  | .null, _ | .bool _, _ | .int _, _ | .date _, _ | .ts _, _ | .tod _, _ | .dec _ _, _
  | .str _, _ => rfl

theorem Value.anyNaN_of_anyDouble : ∀ {vs : List Value}, Value.anyDouble vs = false →
    Value.anyNaN vs = false
  | [], _ => rfl
  | _ :: _, h => by
    simp only [Value.anyDouble, Bool.or_eq_false_iff] at h
    simp [Value.anyNaN, Value.hasNaN_of_hasDouble h.1, Value.anyNaN_of_anyDouble h.2]
end

mutual
theorem Value.hasZero_of_hasDouble : ∀ {v : Value}, v.hasDouble = false → v.hasZero = false
  | .float _, h => by simp [Value.hasDouble] at h
  | .list _, h | .struct _, h => by
    simp only [Value.hasZero]; exact Value.anyZero_of_anyDouble (by simpa using h)
  | .null, _ | .bool _, _ | .int _, _ | .date _, _ | .ts _, _ | .tod _, _ | .dec _ _, _
  | .str _, _ => rfl

theorem Value.anyZero_of_anyDouble : ∀ {vs : List Value}, Value.anyDouble vs = false →
    Value.anyZero vs = false
  | [], _ => rfl
  | _ :: _, h => by
    simp only [Value.anyDouble, Bool.or_eq_false_iff] at h
    simp [Value.anyZero, Value.hasZero_of_hasDouble h.1, Value.anyZero_of_anyDouble h.2]
end

mutual
/-- Without a double, `canonV` changes nothing. -/
theorem Value.canonV_of_hasDouble : ∀ {v : Value}, v.hasDouble = false → v.canonV = v
  | .float _, h => by simp [Value.hasDouble] at h
  | .list vs, h => by
    rw [Value.canonV_list, Value.map_canonV_of_anyDouble (by simpa using h)]
  | .struct vs, h => by
    rw [Value.canonV_struct, Value.map_canonV_of_anyDouble (by simpa using h)]
  | .null, _ | .bool _, _ | .int _, _ | .date _, _ | .ts _, _ | .tod _, _ | .dec _ _, _
  | .str _, _ => by simp [Value.canonV]

theorem Value.map_canonV_of_anyDouble : ∀ {vs : List Value}, Value.anyDouble vs = false →
    vs.map Value.canonV = vs
  | [], _ => rfl
  | _ :: _, h => by
    simp only [Value.anyDouble, Bool.or_eq_false_iff] at h
    simp [Value.canonV_of_hasDouble h.1, Value.map_canonV_of_anyDouble h.2]
end

mutual
/-- `canonV` keeps whether a value holds a double. -/
theorem Value.hasDouble_canonV : ∀ v : Value, v.canonV.hasDouble = v.hasDouble
  | .float _ => by rw [Value.canonV_float]; rfl
  | .list vs => by rw [Value.canonV_list]; simpa using Value.anyDouble_map_canonV vs
  | .struct vs => by rw [Value.canonV_struct]; simpa using Value.anyDouble_map_canonV vs
  | .null | .bool _ | .int _ | .date _ | .ts _ | .tod _ | .dec _ _ | .str _ => by simp [Value.canonV]

theorem Value.anyDouble_map_canonV : ∀ vs : List Value,
    Value.anyDouble (vs.map Value.canonV) = Value.anyDouble vs
  | [] => rfl
  | v :: vs => by simp [Value.anyDouble, Value.hasDouble_canonV v, Value.anyDouble_map_canonV vs]
end

/-- A value without doubles is alone in its class. -/
theorem Value.eq_of_canonV {v w : Value} (h : v.canonV = w.canonV) (hw : w.hasDouble = false) :
    v = w := by
  have hv : v.hasDouble = false := by rw [← hasDouble_canonV, h, hasDouble_canonV, hw]
  rwa [canonV_of_hasDouble hv, canonV_of_hasDouble hw] at h

/-! ## Kinds -/

mutual
/-- A kind whose values may hold a double: a double, a kind the parser does
not know, an opaque column (any image), or a list or struct of such kinds. -/
def Kind.mayDouble : Kind → Bool
  | .float | .other | .opaque => true
  | .list k => k.mayDouble
  | .struct ks => Kind.anyMayDouble ks
  | _ => false

def Kind.anyMayDouble : List Kind → Bool
  | [] => false
  | k :: ks => k.mayDouble || Kind.anyMayDouble ks
end

mutual
/-- **A value of a kind without doubles holds none.** -/
theorem Value.hasDouble_of_hasKind : ∀ {k : Kind} {v : Value}, v.hasKind k = true →
    k.mayDouble = false → v.hasDouble = false
  | _, .null, _, _ | _, .bool _, _, _ | _, .int _, _, _ | _, .date _, _, _ | _, .ts _, _, _
  | _, .tod _, _, _ | _, .dec _ _, _, _ | _, .str _, _, _ => rfl
  | k, .float _, h, hk => by cases k <;> simp_all [Value.hasKind, Kind.mayDouble]
  | k, .list vs, h, hk => by
    cases k with
    | list k =>
      simp only [Value.hasDouble_list]
      exact Value.anyDouble_of_allHaveKind (by simpa [Value.hasKind] using h)
        (by simpa [Kind.mayDouble] using hk)
    | _ => simp_all [Value.hasKind, Kind.mayDouble]
  | k, .struct vs, h, hk => by
    cases k with
    | struct ks =>
      simp only [Value.hasDouble_struct]
      exact Value.anyDouble_of_fieldsHaveKinds (by simpa [Value.hasKind] using h)
        (by simpa [Kind.mayDouble] using hk)
    | _ => simp_all [Value.hasKind, Kind.mayDouble]

theorem Value.anyDouble_of_allHaveKind : ∀ {k : Kind} {vs : List Value},
    Value.allHaveKind k vs = true → k.mayDouble = false → Value.anyDouble vs = false
  | _, [], _, _ => rfl
  | _, _ :: _, h, hk => by
    simp only [Value.allHaveKind, Bool.and_eq_true] at h
    simp [Value.anyDouble, Value.hasDouble_of_hasKind h.1 hk, Value.anyDouble_of_allHaveKind h.2 hk]

theorem Value.anyDouble_of_fieldsHaveKinds : ∀ {ks : List Kind} {vs : List Value},
    Value.fieldsHaveKinds ks vs = true → Kind.anyMayDouble ks = false → Value.anyDouble vs = false
  | [], [], _, _ => rfl
  | _ :: _, _ :: _, h, hk => by
    simp only [Value.fieldsHaveKinds, Bool.and_eq_true] at h
    simp only [Kind.anyMayDouble, Bool.or_eq_false_iff] at hk
    simp [Value.anyDouble, Value.hasDouble_of_hasKind h.1 hk.1,
      Value.anyDouble_of_fieldsHaveKinds h.2 hk.2]
  | [], _ :: _, h, _ | _ :: _, [], h, _ => by simp [Value.fieldsHaveKinds] at h
end

/-! ## Functions -/

variable [Boxes.Ambient]

/-- Fail closed: the constructors that neither take nor give a double are
listed, and any other, a new one included, may. -/
def UnFn.mayDouble : UnFn → Bool
  | .not | .isNull | .neg | .narrow _ | .narrowOrNull _ | .wrap _ | .itos | .dtext | .dtextFull | .dwiden | .atUtc _
  | .upper | .lower | .length | .reverse | .ascii | .replace _ _ | .regexMatch _
  | .regexExtract _ _ | .regexReplace _ _ _ | .md5 | .sha256 | .datePart _ | .dateTrunc _
  | .toDate | .dayPart _ | .dayTrunc _ | .addMonths _ _ | .timeOfDay | .asTime | .dateTime
  | .epochUs | .strftime _ | .bucket _ _ | .decimal _ _ | .dkind _ _ | .dround _ | .dtrunc _
  | .cardinality | .raise _ | .fit _ _ | .isNum _ => false
  | _ => true

/-- Fail closed, as `UnFn.mayDouble`. -/
def BinFn.mayDouble : BinFn → Bool
  | .add | .sub | .mul | .eq | .lt | .and | .or | .idiv | .imod | .ipow | .concat | .strpos
  | .splitFirst | .startsWith | .endsWith | .like | .substr _ _ | .trim _ _ | .strRepeat | .ilike
  | .levenshtein | .dateAdd | .dateDiff | .bit _ | .dadd | .dsub | .dmul | .ddiv | .dmod
  | .greatest | .least => false
  | _ => true

/-- Fail closed, as `UnFn.mayDouble`. `MIN`, `MAX`, `QUANTILE_DISC` and the
picks pass their argument through. -/
def AggFn.mayDouble : AggFn → Bool
  | .count | .sum | .min | .max | .iavg | .bit _ | .pick _ | .concat _ | .mode
  | .quantile false _ _ => false
  | _ => true

def Expr.mayDouble : Expr → Bool
  | .lit v => v.hasDouble
  | .field _ => false
  | .un f a => f.mayDouble || a.mayDouble
  | .bin f a b => f.mayDouble || a.mayDouble || b.mayDouble
  | .ifThen c t e => c.mayDouble || t.mayDouble || e.mayDouble
  -- A lambda reads list elements, which may be doubles.
  | .hof _ _ _ => true

def Measure.mayDouble (m : Measure) : Bool :=
  m.fn.mayDouble || m.arg.mayDouble || (m.filter.map Expr.mayDouble).getD false

/-- Fail closed, as `UnFn.mayDouble`. The value functions pass their column
through. -/
def WinFn.mayDouble : WinFn → Bool
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ | .firstValue _ _ _ | .lastValue _ _ _
  | .nthValue _ _ _ _ => false
  | .lag _ _ v | .lead _ _ v => v.hasDouble
  | .agg m _ _ => m.mayDouble
  | _ => true

/-- **May a double occur in `r`?** The tables' kinds are `tk`, as for
`Rel.inferKinds`; a column past a table's kinds may hold anything. -/
def Rel.mayDouble (cat : Catalog) (tk : String → List Kind) : Rel → Bool
  | .read t => (fitKinds (cat t).arity (tk t)).any Kind.mayDouble
  | .values _ rows => rows.any (·.any Value.hasDouble)
  | .filter r c => r.mayDouble cat tk || c.mayDouble
  | .project r es => r.mayDouble cat tk || es.any Expr.mayDouble
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.mayDouble cat tk
  | .window r _ _ fns => r.mayDouble cat tk || fns.any WinFn.mayDouble
  | .aggregate r gs ms => r.mayDouble cat tk || gs.any Expr.mayDouble || ms.any Measure.mayDouble
  | .cross a b | .unionAll a b => a.mayDouble cat tk || b.mayDouble cat tk
  | .join a b _ on | .semi a b _ on => a.mayDouble cat tk || b.mayDouble cat tk || on.mayDouble

theorem UnFn.apply_hasDouble {f : UnFn} (hf : f.mayDouble = false) {v : Value}
    (hv : v.hasDouble = false) : (f.apply v).hasDouble = false := by
  unfold UnFn.apply
  split <;> (try split) <;> simp_all [Value.hasDouble, UnFn.mayDouble]

theorem BinFn.apply_hasDouble {f : BinFn} (hf : f.mayDouble = false) {v w : Value}
    (hv : v.hasDouble = false) (hw : w.hasDouble = false) : (f.apply v w).hasDouble = false := by
  unfold BinFn.apply
  split
  case _ => simp [BinFn.mayDouble] at hf
  case _ => rcases Value.pick_mem (better := Value.ltB) v w with h | h <;> rw [h] <;> assumption
  case _ => rcases Value.pick_mem (better := fun a b => Value.ltB b a) v w with h | h <;> rw [h] <;>
    assumption
  all_goals (try split) <;> (try split) <;> simp_all [Value.hasDouble, BinFn.mayDouble, and3, or3,
    Value.ofLt3] <;> (try split) <;> simp_all [Value.hasDouble]

omit [Boxes.Ambient] in
theorem Value.hasDouble_null : Value.null.hasDouble = false := by simp [Value.hasDouble]

omit [Boxes.Ambient] in
theorem hasDouble_getD {row : Row} (hr : ∀ v ∈ row, v.hasDouble = false) (i : Nat) :
    (row.getD i .null).hasDouble = false := by
  rw [List.getD_eq_getElem?_getD]
  cases h : row[i]? with
  | none => exact Value.hasDouble_null
  | some v => exact hr v (List.mem_of_getElem? h)

/-- **An expression without doubles gives none** on a row without one. -/
theorem Expr.eval_hasDouble : ∀ {e : Expr}, e.mayDouble = false → ∀ {row : Row},
    (∀ v ∈ row, v.hasDouble = false) → (e.eval row).hasDouble = false
  | .lit _, he, _, _ => by simp only [Expr.eval]; simpa [Expr.mayDouble] using he
  | .field i, _, _, hr => hasDouble_getD hr i
  | .un _ _, he, _, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    exact UnFn.apply_hasDouble he.1 (Expr.eval_hasDouble he.2 hr)
  | .bin _ _ _, he, _, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    exact BinFn.apply_hasDouble he.1.1 (Expr.eval_hasDouble he.1.2 hr) (Expr.eval_hasDouble he.2 hr)
  | .ifThen _ _ _, he, _, hr => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at he
    simp only [Expr.eval]
    split
    · exact Expr.eval_hasDouble he.1.2 hr
    · exact Expr.eval_hasDouble he.2 hr
  | .hof _ _ _, he, _, _ => by simp [Expr.mayDouble] at he

/-- The values a measure aggregates are its argument's, on the rows it is given. -/
theorem Measure.inputs_forall {P : Value → Prop} {m : Measure} {rows : Relation}
    (h : ∀ row ∈ rows, P (m.arg.eval row)) : ∀ v ∈ m.inputs rows, P v := by
  have hv : ∀ v ∈ ((m.kept rows).map fun row => m.arg.eval row).filter (· != .null), P v :=
    fun v hv => by
      obtain ⟨row, hrow, rfl⟩ := List.mem_map.mp (List.mem_filter.mp hv).1
      exact h row (Measure.mem_kept.mp hrow).1
  unfold Measure.inputs
  split
  · exact fun v h => hv v (canonReps_sub h)
  · exact hv

/-- The values a measure without doubles aggregates hold none. -/
theorem Measure.inputs_hasDouble {m : Measure} (hm : m.arg.mayDouble = false) {rows : Relation}
    (hr : ∀ row ∈ rows, ∀ v ∈ row, v.hasDouble = false) : ∀ v ∈ m.inputs rows, v.hasDouble = false :=
  Measure.inputs_forall fun row hrow => Expr.eval_hasDouble hm (hr row hrow)

theorem AggFn.apply_hasDouble {f : AggFn} (hf : f.mayDouble = false) {vs : List Value}
    (hvs : ∀ v ∈ vs, v.hasDouble = false) : (f.apply vs).hasDouble = false := by
  by_cases hc : f.selects = true
  · rcases AggFn.apply_mem_of_selects hc vs with h | h
    · exact hvs _ h
    · rw [h]; exact Value.hasDouble_null
  · cases vs with
    | nil => cases f <;> simp_all [AggFn.apply, AggFn.mayDouble, Value.hasDouble]
    | cons w ws =>
      cases f with
      | sum =>
        simp only [AggFn.apply, sumOf]; split <;> (try split) <;> simp [Value.hasDouble]
      | quantile cont _ _ => cases cont <;> simp_all [AggFn.mayDouble, AggFn.selects]
      | _ => simp_all [AggFn.apply, AggFn.mayDouble, AggFn.selects, Value.hasDouble]

/-- What the reference allows an aggregate without doubles holds no double. -/
theorem AggFn.Picks.hasDouble {f : AggFn} (hf : f.mayDouble = false) {vs : List Value}
    (hvs : ∀ v ∈ vs, v.hasDouble = false) {v : Value} (h : f.Picks vs v) : v.hasDouble = false := by
  have ha := AggFn.apply_hasDouble hf hvs
  rcases h with rfl | ⟨-, -, hv | rfl⟩
  · exact ha
  · exact hvs v hv
  · rwa [Value.canonV_of_hasDouble ha]

/-- An aggregate without doubles reads no choice of the table. -/
theorem AggFn.allowedChoice_of_mayDouble {f : AggFn} (hf : f.mayDouble = false) (t : ProfileTable)
    (vs : List Value) (v : Value) : f.AllowedChoice t vs v ↔ f.Picks vs v := by
  cases f <;> simp_all [AggFn.mayDouble, AggFn.AllowedChoice]
  case quantile cont _ _ => cases cont <;> simp_all

/-- The value of a window function without doubles, from rows without
doubles, holds none. -/
theorem WinFn.valueIn_hasDouble {f : WinFn} (hf : f.mayDouble = false) {pb pa : List Row} {x : Row}
    (hr : ∀ row ∈ pb ++ x :: pa, ∀ v ∈ row, v.hasDouble = false) :
    (f.valueIn pb x pa).hasDouble = false := by
  have hcol : ∀ (o : Option Row) (d : Value) (c : Nat), d.hasDouble = false →
      (∀ y ∈ o, y ∈ pb ++ x :: pa) → (o.elim d (·.getD c .null)).hasDouble = false := by
    intro o d c hd ho
    cases o with
    | none => exact hd
    | some y => exact hasDouble_getD (hr y (ho y rfl)) c
  have hfr : ∀ (fr : Frame) sort, ∀ row ∈ fr.rows sort pb x pa, ∀ v ∈ row, v.hasDouble = false :=
    fun _ _ row h => hr row (Frame.mem_rows h)
  cases f with
  | lag c k d | lead c k d =>
    simp only [WinFn.mayDouble] at hf
    refine hcol _ _ _ hf fun y hy => ?_
    have := List.mem_of_getElem? hy
    simp only [List.mem_cons, List.mem_reverse] at this
    rcases this with h | h <;> simp [h]
  | agg m sort fr =>
    simp only [WinFn.mayDouble, Measure.mayDouble, Bool.or_eq_false_iff] at hf
    have hrows : ∀ rows : Relation, (∀ row ∈ rows, row ∈ fr.rows sort pb x pa) →
        (m.fn.apply (m.inputs rows)).hasDouble = false := fun rows hs =>
      AggFn.apply_hasDouble hf.1.1 (Measure.inputs_hasDouble hf.1.2 fun row h => hfr fr sort row (hs row h))
    simp only [WinFn.valueIn, Measure.eval]
    split <;> rename_i heq <;> first
      | (rw [← heq]; exact hrows _ fun row h => List.mem_mergeSort.mp h)
      | exact hrows _ fun row h => h
  | firstValue c sort fr =>
    exact hcol _ _ _ Value.hasDouble_null fun y hy => Frame.mem_rows (List.mem_of_mem_head? hy)
  | lastValue c sort fr =>
    exact hcol _ _ _ Value.hasDouble_null fun y hy => Frame.mem_rows (List.mem_of_getLast? hy)
  | nthValue c n sort fr =>
    exact hcol _ _ _ Value.hasDouble_null fun y hy => Frame.mem_rows (List.mem_of_getElem? hy)
  | _ => simp_all [WinFn.mayDouble, WinFn.valueIn, Value.hasDouble]

/-! ## Which columns may hold a double (ruling 636)

`Rel.mayDouble` asks of a whole plan. `Rel.doubleCols` asks of each column of its result, with
the tables' kinds at the leaves and each function's result kind (`UnFn.out`, `BinFn.out`,
`HoFn.out`, `AggFn.out`) at its call. An unknown kind, a column past the kinds, a black box, a
lambda's element and a new function count as a double. -/

/-- What a higher-order function gives, by the function alone (`HoFn.apply_out`). -/
def HoFn.out : HoFn → Kind
  | .anyMatch | .allMatch => .bool
  | .transform | .filter => .other

omit [Boxes.Ambient] in
theorem HoFn.apply_out (f : HoFn) (v : Value) (p : Value → Value) :
    (f.apply v p).hasKind f.out = true := by
  cases f
  · exact HoFn.match_hasKind _ (.inl rfl) _ _
  · exact HoFn.match_hasKind _ (.inr rfl) _ _
  · exact Value.hasKind_other _
  · exact Value.hasKind_other _

/-- What an aggregate gives, by the function alone. One that gives a value of its argument has the
argument's kind (`Measure.kindOut`), so it says nothing here, and `SUM` is an integer or a
decimal. -/
def AggFn.out : AggFn → Kind
  | .count | .iavg | .bit _ => .int
  | .fsum | .avg => .float
  | .concat _ => .str
  | _ => .other

/-- May the value of `e` hold a double, over columns of which `env` says it? -/
def Expr.holdsDouble (env : List Bool) : Expr → Bool
  | .lit v => v.hasDouble
  | .field i => env.getD i true
  | .un f a => f.out.mayDouble && (f.mayDouble || a.holdsDouble env)
  | .bin f a b => f.out.mayDouble && (f.mayDouble || a.holdsDouble env || b.holdsDouble env)
  | .ifThen _ t e => t.holdsDouble env || e.holdsDouble env
  | .hof f _ _ => f.out.mayDouble

/-- May a measure's result? -/
def Measure.holdsDouble (env : List Bool) (m : Measure) : Bool :=
  m.fn.out.mayDouble && (m.fn.mayDouble || m.arg.holdsDouble env)

/-- May a window function's? The value functions pass their column, and `LAG` and `LEAD` their
default, through. -/
def WinFn.holdsDouble (env : List Bool) : WinFn → Bool
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ => false
  | .percentRank _ | .cumeDist _ => true
  | .lag c _ d | .lead c _ d => d.hasDouble || env.getD c true
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => env.getD c true
  | .agg m _ _ => m.holdsDouble env

/-- **Which columns of `r`'s result may hold a double.** The tables' kinds are `tk`, as for
`Rel.mayDouble`. -/
def Rel.doubleCols (cat : Catalog) (tk : String → List Kind) : Rel → List Bool
  | .read t => (fitKinds (cat t).arity (tk t)).map Kind.mayDouble
  | .values n rows => (List.range n).map fun i => rows.any fun row => (row.getD i .null).hasDouble
  | .filter r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .semi r _ _ _ | .unnest r _ =>
    r.doubleCols cat tk
  | .project r es =>
    let env := r.doubleCols cat tk
    env ++ es.map (·.holdsDouble env)
  | .emit r m =>
    let env := r.doubleCols cat tk
    m.map (env.getD · true)
  | .cross a b | .join a b _ _ => a.doubleCols cat tk ++ b.doubleCols cat tk
  | .unionAll a b => List.zipWith (· || ·) (a.doubleCols cat tk) (b.doubleCols cat tk)
  | .window r _ _ fns =>
    let env := r.doubleCols cat tk
    env ++ fns.map (·.holdsDouble env)
  | .aggregate r gs ms =>
    let env := r.doubleCols cat tk
    gs.map (·.holdsDouble env) ++ ms.map (·.holdsDouble env)

omit [Boxes.Ambient] in
theorem Rel.doubleCols_length {cat : Catalog} {tk : String → List Kind} :
    ∀ {r : Rel}, r.WF cat → (r.doubleCols cat tk).length = r.arity cat
  | .read _, _ => by simp [doubleCols, fitKinds, arity]
  | .values _ _, _ => by simp [doubleCols, arity]
  | .filter r _, h | .project r _, h | .semi r _ _ _, h | .orderBy r _, h | .unnest r _, h
  | .window r _ _ _, h => by simp [doubleCols, arity, doubleCols_length (r := r) h.1]
  | .fetch r _ _, h | .distinct r, h => by simp [doubleCols, arity, doubleCols_length (r := r) h]
  | .emit _ _, _ | .aggregate _ _ _, _ => by simp [doubleCols, arity]
  | .cross a b, h => by
    simp [doubleCols, arity, doubleCols_length (r := a) h.1, doubleCols_length (r := b) h.2]
  | .join a b _ _, h => by
    simp [doubleCols, arity, doubleCols_length (r := a) h.1, doubleCols_length (r := b) h.2.1]
  | .unionAll a b, h => by
    simp [doubleCols, arity, doubleCols_length (r := a) h.1, doubleCols_length (r := b) h.2.1, h.2.2]

/-! ### Rows -/

/-- `row` holds no double in the columns where `env` says that none may be. -/
def Row.DoublesIn (env : List Bool) (row : Row) : Prop :=
  ∀ i, env.getD i true = false → (row.getD i .null).hasDouble = false

omit [Boxes.Ambient] in
theorem Row.DoublesIn.append {ea eb : List Bool} {x y : Row} (hx : Row.DoublesIn ea x)
    (hy : Row.DoublesIn eb y) (hl : ea.length = x.length) : Row.DoublesIn (ea ++ eb) (x ++ y) := by
  intro i
  simp only [List.getD_eq_getElem?_getD]
  by_cases hi : i < x.length
  · rw [List.getElem?_append_left hi, List.getElem?_append_left (hl ▸ hi)]
    simpa [List.getD_eq_getElem?_getD] using hx i
  · rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega), hl]
    simpa [List.getD_eq_getElem?_getD] using hy (i - x.length)

omit [Boxes.Ambient] in
theorem Row.DoublesIn.nulls (env : List Bool) (n : Nat) :
    Row.DoublesIn env (List.replicate n .null) := by
  intro i _
  simp only [List.getD_eq_getElem?_getD, List.getElem?_replicate]
  split <;> simp [Value.hasDouble]

omit [Boxes.Ambient] in
/-- Any values, where `env` says nothing of them. -/
theorem Row.DoublesIn.unknown (row : Row) : Row.DoublesIn (List.replicate row.length true) row := by
  intro i h
  simp only [List.getD_eq_getElem?_getD, List.getElem?_replicate] at h
  split at h <;> simp at h

omit [Boxes.Ambient] in
/-- A row of values related one by one to what says of each whether it may hold a double. -/
theorem Row.DoublesIn.of_forall2 {α : Type} {R : α → Value → Prop} {f : α → Bool} {xs : List α}
    {vs : List Value} (h : Forall2 R xs vs)
    (hf : ∀ x ∈ xs, ∀ v, R x v → f x = false → v.hasDouble = false) :
    Row.DoublesIn (xs.map f) vs := by
  intro i hi
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map] at hi ⊢
  rcases Forall2.getElem? h i with ⟨x, v, hx, hv, hr⟩ | ⟨hx, -⟩
  · rw [hx] at hi; rw [hv]
    exact hf x (List.mem_of_getElem? hx) v hr (by simpa using hi)
  · rw [hx] at hi; simp at hi

omit [Boxes.Ambient] in
theorem Row.DoublesIn.map {α : Type} {f : α → Bool} {g : α → Value} {xs : List α}
    (hf : ∀ x ∈ xs, f x = false → (g x).hasDouble = false) :
    Row.DoublesIn (xs.map f) (xs.map g) := by
  intro i hi
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map] at hi ⊢
  cases hx : xs[i]? with
  | none => rw [hx] at hi; simp at hi
  | some x =>
    rw [hx] at hi
    exact hf x (List.mem_of_getElem? hx) (by simpa using hi)

omit [Boxes.Ambient] in
theorem Row.DoublesIn.canon {env : List Bool} {row : Row} (h : Row.DoublesIn env row) :
    Row.DoublesIn env row.canon := by
  intro i hi
  have hv := h i hi
  simp only [Row.canon, List.getD_eq_getElem?_getD, List.getElem?_map] at hv ⊢
  cases hg : row[i]? with
  | none => exact Value.hasDouble_null
  | some v =>
    rw [hg] at hv
    simp only [Option.map_some, Option.getD_some] at hv ⊢
    rwa [Value.canonV_of_hasDouble hv]

omit [Boxes.Ambient] in
theorem Row.DoublesIn.zipOr {ea eb : List Bool} {row : Row}
    (h : Row.DoublesIn ea row ∨ Row.DoublesIn eb row) :
    Row.DoublesIn (List.zipWith (· || ·) ea eb) row := by
  intro i hi
  rw [List.getD_eq_getElem?_getD, List.getElem?_zipWith] at hi
  cases ha : ea[i]? <;> cases hb : eb[i]? <;> rw [ha, hb] at hi <;> simp at hi
  rcases h with h | h
  · exact h i (by simp [List.getD_eq_getElem?_getD, ha, hi.1])
  · exact h i (by simp [List.getD_eq_getElem?_getD, hb, hi.2])

omit [Boxes.Ambient] in
/-- The rows of a table hold doubles only where its kinds may. -/
theorem Catalog.doublesIn_read {cat : Catalog} {tk : String → List Kind} (hk : cat.HasKinds tk)
    {t : String} {row : Row} (hrow : row ∈ (cat t).rows) :
    Row.DoublesIn ((fitKinds (cat t).arity (tk t)).map Kind.mayDouble) row := by
  intro i hi
  have h := (hk t row hrow).fit (cat t).arity i
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map] at hi h ⊢
  cases hg : (fitKinds (cat t).arity (tk t))[i]? with
  | none => rw [hg] at hi; simp at hi
  | some k =>
    rw [hg] at hi h
    exact Value.hasDouble_of_hasKind h (by simpa using hi)

omit [Boxes.Ambient] in
/-- A representative of rows is one of them, up to `canonV`. -/
theorem IsReps.doublesIn {env : List Bool} {l reps : List Row} (h : IsReps Row.canon l reps)
    (hl : ∀ row ∈ l, Row.DoublesIn env row) : ∀ row ∈ reps, Row.DoublesIn env row := fun x hx => by
  obtain ⟨y, hy, -, hxy | hxy⟩ := h.2.1 x hx
  · exact hxy ▸ hl y hy
  · exact hxy ▸ (hl y hy).canon

/-! ### Values -/

/-- **An expression that may hold no double gives none.** -/
theorem Expr.eval_holdsDouble {env : List Bool} {row : Row} (hr : Row.DoublesIn env row) :
    ∀ {e : Expr}, e.holdsDouble env = false → (e.eval row).hasDouble = false
  | .lit _, h => by simpa only [Expr.eval, Expr.holdsDouble] using h
  | .field i, h => hr i h
  | .un f a, h => by
    simp only [Expr.holdsDouble, Bool.and_eq_false_iff, Bool.or_eq_false_iff] at h
    rcases h with h | h
    · exact Value.hasDouble_of_hasKind (f.apply_out _) h
    · exact UnFn.apply_hasDouble h.1 (Expr.eval_holdsDouble hr h.2)
  | .bin f a b, h => by
    simp only [Expr.holdsDouble, Bool.and_eq_false_iff, Bool.or_eq_false_iff] at h
    rcases h with h | h
    · exact Value.hasDouble_of_hasKind (f.apply_out _ _) h
    · exact BinFn.apply_hasDouble h.1.1 (Expr.eval_holdsDouble hr h.1.2)
        (Expr.eval_holdsDouble hr h.2)
  | .ifThen _ _ _, h => by
    simp only [Expr.holdsDouble, Bool.or_eq_false_iff] at h
    simp only [Expr.eval]
    split
    · exact Expr.eval_holdsDouble hr h.1
    · exact Expr.eval_holdsDouble hr h.2
  | .hof f _ _, h => Value.hasDouble_of_hasKind (f.apply_out _ _) h

omit [Boxes.Ambient] in
/-- A measure whose result may hold no double has a function that makes none. -/
theorem Measure.fn_mayDouble_of_holds {env : List Bool} {m : Measure}
    (h : m.holdsDouble env = false) : m.fn.mayDouble = false := by
  rcases m with ⟨fn, arg, distinct, filter, sort⟩
  cases fn <;> simp_all [Measure.holdsDouble, AggFn.out, Kind.mayDouble, AggFn.mayDouble]

/-- What a measure picks holds no double, where its result may hold none. -/
theorem Measure.picks_holdsDouble {env : List Bool} {m : Measure} (h : m.holdsDouble env = false)
    {rows : Relation} (hr : ∀ row ∈ rows, Row.DoublesIn env row) {v : Value}
    (hp : m.fn.Picks (m.inputs rows) v) : v.hasDouble = false := by
  by_cases ha : m.arg.holdsDouble env = false
  · exact hp.hasDouble (Measure.fn_mayDouble_of_holds h)
      (Measure.inputs_forall fun row hrow => Expr.eval_holdsDouble (hr row hrow) ha)
  · have hk : m.fn.out.mayDouble = false := by
      simp only [Measure.holdsDouble, Bool.and_eq_false_iff, Bool.or_eq_false_iff] at h
      exact h.resolve_right fun h => ha h.2
    generalize m.inputs rows = vs at hp
    rcases m with ⟨fn, arg, distinct, filter, sort⟩
    cases fn <;> simp only [AggFn.out, Kind.mayDouble, Bool.true_eq_false] at hk
    all_goals
      rcases hp with rfl | ⟨hc, -⟩
      · cases vs <;> simp [AggFn.apply, Value.hasDouble]
      · simp [AggFn.classPick] at hc

/-- What the reference allows an aggregate without doubles is a pick. -/
theorem AggFn.allowed_of_mayDouble {f : AggFn} (hf : f.mayDouble = false) (vs : List Value)
    (v : Value) : f.Allowed vs v ↔ f.Picks vs v := by
  cases f <;> simp_all [AggFn.mayDouble, AggFn.Allowed]
  case quantile cont _ _ => cases cont <;> simp_all

section Allowed
variable {t : ProfileTable} (h1 : ∀ f q vs, ¬AggExtra t f q vs)
  (h2 : ∀ m rows I, ¬MeasureExtra t m rows I)
include h1 h2

theorem Measure.AllowedP.holdsDouble {env : List Bool} {m : Measure}
    (hm : m.holdsDouble env = false) {rows : Relation} (hr : ∀ row ∈ rows, Row.DoublesIn env row)
    {v : Value} (h : m.AllowedP t Impl.lean rows v) : v.hasDouble = false := by
  obtain ⟨w, ⟨s, hs, -, ha⟩, hw⟩ := h.canon
  rw [← Value.hasDouble_canonV, hw, Value.hasDouble_canonV]
  have hc := (ha.resolve_right fun hk => h2 _ _ _ hk.1).resolve_right (h1 _ _ _)
  exact Measure.picks_holdsDouble hm (fun row hrow => hr row (hs.mem_iff.mp hrow))
    ((AggFn.allowedChoice_of_mayDouble (Measure.fn_mayDouble_of_holds hm) t _ _).mp hc)

theorem WinFn.AllowedP.holdsDouble {env : List Bool} {f : WinFn} (hf : f.holdsDouble env = false)
    {pb pa : List Row} {x : Row} (hr : ∀ row ∈ pb ++ x :: pa, Row.DoublesIn env row) {v : Value}
    (h : WinFn.AllowedP t pb x pa f v) : v.hasDouble = false := by
  have hcol : ∀ (o : Option Row) (d : Value) (c : Nat), d.hasDouble = false →
      env.getD c true = false → (∀ y ∈ o, y ∈ pb ++ x :: pa) →
      (o.elim d (·.getD c .null)).hasDouble = false := by
    intro o d c hd hc ho
    cases o with
    | none => exact hd
    | some y => exact hr y (ho y rfl) c hc
  cases f with
  | agg m sort fr =>
    simp only [WinFn.holdsDouble] at hf
    have hfn := Measure.fn_mayDouble_of_holds hf
    have hrows : ∀ row ∈ fr.rows sort pb x pa, Row.DoublesIn env row :=
      fun row h => hr row (Frame.mem_rows h)
    simp only [WinFn.AllowedP] at h
    split at h
    · rcases h with h | ⟨hs | hs, -⟩
      · exact h.holdsDouble h1 h2 hf hrows
      · rw [hs] at hfn; simp [AggFn.mayDouble] at hfn
      · rw [hs] at hfn; simp [AggFn.mayDouble] at hfn
    · obtain ⟨w, hw, hv⟩ := h.resolve_right fun h => h1 _ _ _ h.aggExtra
      have hw := hw.resolve_right fun hk => h2 _ _ _ hk.1
      simp only [WinFn.Allowed] at hw
      obtain ⟨s, hs, -, ha⟩ := Measure.eval_allowed m (fr.rows sort pb x pa)
      rw [← Value.hasDouble_canonV, show v.canonV = w.canonV from hv.elim (· ▸ rfl) (·.2.1),
        Measure.Picks.canon hw, Value.hasDouble_canonV]
      exact Measure.picks_holdsDouble hf (fun row hrow => hrows row (hs.mem_iff.mp hrow))
        ((AggFn.allowed_of_mayDouble hfn _ _).mp ha)
  | lag c k d | lead c k d =>
    simp only [WinFn.holdsDouble, Bool.or_eq_false_iff] at hf
    simp only [WinFn.AllowedP] at h; rw [h]
    refine hcol _ _ _ hf.1 hf.2 fun y hy => ?_
    have := List.mem_of_getElem? hy
    simp only [List.mem_cons, List.mem_reverse] at this
    rcases this with h | h <;> simp [h]
  | firstValue c sort fr =>
    simp only [WinFn.AllowedP] at h; rw [h]
    exact hcol _ _ _ Value.hasDouble_null hf fun y hy => Frame.mem_rows (List.mem_of_mem_head? hy)
  | lastValue c sort fr =>
    simp only [WinFn.AllowedP] at h; rw [h]
    exact hcol _ _ _ Value.hasDouble_null hf fun y hy => Frame.mem_rows (List.mem_of_getLast? hy)
  | nthValue c n sort fr =>
    simp only [WinFn.AllowedP] at h; rw [h]
    exact hcol _ _ _ Value.hasDouble_null hf fun y hy => Frame.mem_rows (List.mem_of_getElem? hy)
  | percentRank | cumeDist => simp [WinFn.holdsDouble] at hf
  | rowNumber | rank | denseRank | ntile =>
    simp only [WinFn.AllowedP] at h; rw [h]
    simp [WinFn.valueIn, Value.hasDouble]

/-- **The columns `Rel.doubleCols` leaves out hold no double**, on every result that `t` allows
with Lean's functions, where `t` opens no extra at an aggregate (ruling 636). The choices that may
give any value, a statistic, a continuous quantile and a sliding sum, are all in columns that
count as a double. -/
theorem Rel.doubleCols_sound {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) : ∀ {r : Rel}, r.WF cat → ∀ {out : Relation},
      r.AllowedI t Impl.lean cat out → ∀ row ∈ out, Row.DoublesIn (r.doubleCols cat tk) row
  | .read _, _, _, h, _, hrow => Catalog.doublesIn_read hk (h.mem_iff.mp hrow)
  | .values n rows, _, _, h, row, hrow => by
    intro i hi
    simp only [Rel.doubleCols, List.getD_eq_getElem?_getD, List.getElem?_map] at hi
    by_cases hn : i < n
    · rw [List.getElem?_range hn] at hi
      simp only [Option.map_some, Option.getD_some, List.any_eq_false, Bool.not_eq_true] at hi
      exact hi row (h.mem_iff.mp hrow)
    · rw [List.getElem?_eq_none (by simpa using hn)] at hi; simp at hi
  | .filter r _, hwf, _, ⟨i, hi, ho⟩, row, hrow => by
    subst ho
    exact Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi row (List.mem_filter.mp hrow).1
  | .project r es, hwf, _, ⟨i, hi, ho⟩, row, hrow => by
    subst ho
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hrow
    have hd := Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi x hx
    exact hd.append (.map fun e _ he => Expr.eval_holdsDouble hd he)
      ((Rel.doubleCols_length hwf.1).trans (Rel.AllowedI.arity hcat (r := r) hwf.1 hi x hx).symm)
  | .emit r m, hwf, _, ⟨i, hi, ho⟩, row, hrow => by
    subst ho
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hrow
    exact .map fun j _ hj => Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi x hx j hj
  | .cross a b, hwf, _, ⟨x, y, hx, hy, ho⟩, row, hrow => by
    obtain ⟨u, hu, w, hw, rfl⟩ := mem_crossRows.mp (ho.mem_iff.mp hrow)
    exact (Rel.doubleCols_sound hcat hk (r := a) hwf.1 hx u hu).append
      (Rel.doubleCols_sound hcat hk (r := b) hwf.2 hy w hw)
      ((Rel.doubleCols_length hwf.1).trans (Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu).symm)
  | .join a b .inner _, hwf, _, ⟨x, y, hx, hy, ho⟩, row, hrow => by
    obtain ⟨u, hu, w, hw, rfl⟩ := mem_crossRows.mp (List.mem_filter.mp (ho.mem_iff.mp hrow)).1
    exact (Rel.doubleCols_sound hcat hk (r := a) hwf.1 hx u hu).append
      (Rel.doubleCols_sound hcat hk (r := b) hwf.2.1 hy w hw)
      ((Rel.doubleCols_length hwf.1).trans (Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu).symm)
  | .join a b .left _, hwf, _, ⟨x, y, hx, hy, ho⟩, row, hrow => by
    obtain ⟨u, hu, hrow⟩ := List.mem_flatMap.mp (ho.mem_iff.mp hrow)
    have hdu := Rel.doubleCols_sound hcat hk (r := a) hwf.1 hx u hu
    have hl := (Rel.doubleCols_length (tk := tk) hwf.1).trans
      (Rel.AllowedI.arity hcat (r := a) hwf.1 hx u hu).symm
    unfold leftJoinRow at hrow
    dsimp only at hrow
    split at hrow
    · rw [List.mem_singleton.mp hrow]
      exact hdu.append (.nulls _ _) hl
    · obtain ⟨w, hw, rfl⟩ := List.mem_map.mp (List.mem_filter.mp hrow).1
      exact hdu.append (Rel.doubleCols_sound hcat hk (r := b) hwf.2.1 hy w hw) hl
  | .fetch r _ cnt, hwf, _, ⟨i, hi, ho⟩, row, hrow => by
    subst ho
    have hd := Rel.doubleCols_sound hcat hk (r := r) hwf hi
    cases cnt with
    | none => exact hd row (List.mem_of_mem_drop hrow)
    | some n => exact hd row (List.mem_of_mem_drop (List.mem_of_mem_take hrow))
  | .unionAll a b, hwf, _, ⟨x, y, hx, hy, ho⟩, row, hrow => by
    refine .zipOr ?_
    rcases List.mem_append.mp (ho.mem_iff.mp hrow) with h | h
    · exact .inl (Rel.doubleCols_sound hcat hk (r := a) hwf.1 hx row h)
    · exact .inr (Rel.doubleCols_sound hcat hk (r := b) hwf.2.1 hy row h)
  | .window r _ _ fns, hwf, _, ⟨i, hi, s, hs, _, o, hp, hw⟩, row, hrow => by
    have hd : ∀ y ∈ s, Row.DoublesIn (r.doubleCols cat tk) y := fun y hy =>
      Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi y (hs.mem_iff.mp hy)
    obtain ⟨b, x, a, vs, he, rfl, hv⟩ := mem_windowRowsWith hw (hp.mem_iff.mp hrow)
    rw [List.nil_append] at he
    have hxs : x ∈ s := by rw [he]; simp
    refine (hd x hxs).append (.of_forall2 hv fun f _ v hfv hf =>
      WinFn.AllowedP.holdsDouble h1 h2 hf (fun y hy => hd y ?_) hfv)
      ((Rel.doubleCols_length hwf.1).trans
        (Rel.AllowedI.arity hcat (r := r) hwf.1 hi x (hs.mem_iff.mp hxs)).symm)
    rw [he]
    simp only [List.mem_append, List.mem_cons, List.mem_filter] at hy ⊢
    rcases hy with h | h | h
    · exact .inl h.1
    · exact .inr (.inl h)
    · exact .inr (.inr h.1)
  | .semi a _ _ _, hwf, _, ⟨x, y, hx, _, ho⟩, row, hrow =>
    Rel.doubleCols_sound hcat hk (r := a) hwf.1 hx row (List.mem_filter.mp (ho.mem_iff.mp hrow)).1
  | .orderBy r _, hwf, _, ⟨i, hi, hp, _⟩, row, hrow =>
    Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi row (hp.mem_iff.mp hrow)
  | .distinct r, hwf, _, ⟨i, hi, d, hrep, hp⟩, row, hrow =>
    hrep.doublesIn (Rel.doubleCols_sound hcat hk (r := r) hwf hi) row (hp.mem_iff.mp hrow)
  | .aggregate r gs ms, hwf, _, ⟨i, hi, o, hp, ha⟩, row, hrow => by
    have hd := Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi
    have hrow := hp.mem_iff.mp hrow
    have hms : ∀ {rows : Relation} {vs : List Value}, (∀ y ∈ rows, y ∈ i) →
        Forall2 (fun m v => m.AllowedP t Impl.lean rows v) ms vs →
        Row.DoublesIn (ms.map (·.holdsDouble (r.doubleCols cat tk))) vs := fun hsub hv =>
      .of_forall2 hv fun m _ v hmv hm =>
        Measure.AllowedP.holdsDouble h1 h2 hm (fun y hy => hd y (hsub y hy)) hmv
    unfold aggAllowedP at ha
    split at ha
    · rename_i hg
      obtain ⟨vs, rfl, hv⟩ := ha
      rw [List.mem_singleton.mp hrow]
      simpa [Rel.doubleCols, List.isEmpty_iff.mp hg] using hms (fun _ h => h) hv
    · obtain ⟨ks, hreps, hv⟩ := ha
      obtain ⟨k, hk', vs, rfl, hv⟩ := Forall2.mem_right hv hrow
      have hkd : ∀ k ∈ ks, Row.DoublesIn (gs.map (·.holdsDouble (r.doubleCols cat tk))) k :=
        hreps.doublesIn fun y hy => by
          obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hy
          exact .map fun e _ he => Expr.eval_holdsDouble (hd x hx) he
      refine (hkd k hk').append (hms (fun _ h => (List.mem_filter.mp h).1) hv) ?_
      obtain ⟨y, hy, -, hky⟩ := hreps.2.1 k hk'
      obtain ⟨x, -, rfl⟩ := List.mem_map.mp hy
      rcases hky with rfl | rfl <;> simp [groupKey, Row.canon]
  | .unnest r c, hwf, _, ⟨i, hi, ho⟩, row, hrow => by
    obtain ⟨x, hx, hrow⟩ := List.mem_flatMap.mp (ho.mem_iff.mp hrow)
    have hd := Rel.doubleCols_sound hcat hk (r := r) hwf.1 hi x hx
    obtain ⟨vs, w, hget, hw, rfl⟩ := mem_unnestRow hrow
    intro j hj
    have hj' := hd j hj
    by_cases hcj : c = j
    · subst hcj
      rw [hget, Value.hasDouble_list] at hj'
      have hw' := Value.anyDouble_eq_false.mp hj' w hw
      simp only [List.getD_eq_getElem?_getD, List.getElem?_set]
      split
      · split
        · exact hw'
        · exact Value.hasDouble_null
      · rename_i h; exact absurd trivial h
    · simpa [List.getD_eq_getElem?_getD, List.getElem?_set, hcj] using hj'
end Allowed

/-! ### Against the whole plan's test

Where `Rel.mayDouble` finds no double in a plan, no column of its result counts as one. -/

omit [Boxes.Ambient] in
theorem getD_of_all_false {env : List Bool} (h : ∀ b ∈ env, b = false) {i : Nat}
    (hi : i < env.length) : env.getD i true = false := by
  rw [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hi]
  exact h _ (List.getElem_mem hi)

omit [Boxes.Ambient] in
theorem Expr.holdsDouble_of_mayDouble {env : List Bool} (henv : ∀ b ∈ env, b = false) :
    ∀ {e : Expr}, e.mayDouble = false → e.refsLt env.length → e.holdsDouble env = false
  | .lit _, h, _ => h
  | .field _, _, hl => getD_of_all_false henv hl
  | .un _ a, h, hl => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp [Expr.holdsDouble, h.1, holdsDouble_of_mayDouble henv (e := a) h.2 hl]
  | .bin _ a b, h, hl => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp [Expr.holdsDouble, h.1.1, holdsDouble_of_mayDouble henv (e := a) h.1.2 hl.1,
      holdsDouble_of_mayDouble henv (e := b) h.2 hl.2]
  | .ifThen _ t e, h, hl => by
    simp only [Expr.mayDouble, Bool.or_eq_false_iff] at h
    simp [Expr.holdsDouble, holdsDouble_of_mayDouble henv (e := t) h.1.2 hl.2.1,
      holdsDouble_of_mayDouble henv (e := e) h.2 hl.2.2]
  | .hof _ _ _, h, _ => by simp [Expr.mayDouble] at h

omit [Boxes.Ambient] in
theorem Measure.holdsDouble_of_mayDouble {env : List Bool} (henv : ∀ b ∈ env, b = false)
    {m : Measure} (h : m.mayDouble = false) (hl : m.refsLt env.length) :
    m.holdsDouble env = false := by
  simp only [Measure.mayDouble, Bool.or_eq_false_iff] at h
  simp [Measure.holdsDouble, h.1.1, Expr.holdsDouble_of_mayDouble henv h.1.2 hl.1]

omit [Boxes.Ambient] in
/-- A window's measure refers to columns as a grouped one does. -/
theorem WinFn.measure_refsLt {n : Nat} {m : Measure} {sort : List SortKey} {fr : Frame}
    (h : (WinFn.agg m sort fr).refsLt n = true) : m.refsLt n := by
  simp only [WinFn.refsLt, Bool.and_eq_true] at h
  refine ⟨Expr.refsLtB_iff.mp h.1, fun c hc => Expr.refsLtB_iff.mp ?_⟩
  have h2 := h.2
  rw [Option.mem_def.mp hc] at h2
  simpa using h2

omit [Boxes.Ambient] in
theorem WinFn.holdsDouble_of_mayDouble {env : List Bool} (henv : ∀ b ∈ env, b = false)
    {f : WinFn} (h : f.mayDouble = false) (hl : f.refsLt env.length = true) :
    f.holdsDouble env = false := by
  cases f with
  | agg m sort fr => exact Measure.holdsDouble_of_mayDouble henv h (WinFn.measure_refsLt hl)
  | lag c _ d | lead c _ d =>
    simp only [WinFn.mayDouble] at h
    simp only [WinFn.refsLt, decide_eq_true_eq] at hl
    simp only [WinFn.holdsDouble, h, getD_of_all_false henv hl, Bool.or_self]
  | firstValue c _ _ | lastValue c _ _ | nthValue c _ _ _ =>
    simp only [WinFn.refsLt, decide_eq_true_eq] at hl
    exact getD_of_all_false henv hl
  | _ => simp_all [WinFn.mayDouble, WinFn.holdsDouble]

omit [Boxes.Ambient] in
theorem Rel.doubleCols_of_mayDouble {cat : Catalog} {tk : String → List Kind} :
    ∀ {r : Rel}, r.WF cat → r.mayDouble cat tk = false → ∀ b ∈ r.doubleCols cat tk, b = false
  | .read _, _, h, b, hb => by
    obtain ⟨k, hk, rfl⟩ := List.mem_map.mp hb
    simpa using List.any_eq_false.mp h k hk
  | .values _ rows, _, h, b, hb => by
    obtain ⟨i, -, rfl⟩ := List.mem_map.mp hb
    simp only [Rel.mayDouble, List.any_eq_false, Bool.not_eq_true] at h
    simp only [List.any_eq_false, Bool.not_eq_true]
    exact fun row hrow => hasDouble_getD (fun v hv => h row hrow v hv) i
  | .filter r _, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    exact doubleCols_of_mayDouble (r := r) hwf.1 h.1 b hb
  | .orderBy r _, hwf, h, b, hb | .unnest r _, hwf, h, b, hb =>
    doubleCols_of_mayDouble (r := r) hwf.1 h b hb
  | .fetch r _ _, hwf, h, b, hb | .distinct r, hwf, h, b, hb =>
    doubleCols_of_mayDouble (r := r) hwf h b hb
  | .semi a _ _ _, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    exact doubleCols_of_mayDouble (r := a) hwf.1 h.1.1 b hb
  | .project r es, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have ih := doubleCols_of_mayDouble (r := r) hwf.1 h.1
    rcases List.mem_append.mp hb with hb | hb
    · exact ih b hb
    · obtain ⟨e, he, rfl⟩ := List.mem_map.mp hb
      exact Expr.holdsDouble_of_mayDouble ih (h.2 e he)
        ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2 e he)
  | .emit r _, hwf, h, b, hb => by
    obtain ⟨i, hi, rfl⟩ := List.mem_map.mp hb
    exact getD_of_all_false (doubleCols_of_mayDouble (r := r) hwf.1 h)
      ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2 i hi)
  | .cross a c, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    rcases List.mem_append.mp hb with hb | hb
    · exact doubleCols_of_mayDouble (r := a) hwf.1 h.1 b hb
    · exact doubleCols_of_mayDouble (r := c) hwf.2 h.2 b hb
  | .join a c _ _, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    rcases List.mem_append.mp hb with hb | hb
    · exact doubleCols_of_mayDouble (r := a) hwf.1 h.1.1 b hb
    · exact doubleCols_of_mayDouble (r := c) hwf.2.1 h.1.2 b hb
  | .unionAll a c, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff] at h
    obtain ⟨i, hi⟩ := List.mem_iff_getElem?.mp hb
    simp only [Rel.doubleCols, List.getElem?_zipWith] at hi
    cases ha : (a.doubleCols cat tk)[i]? <;> cases hc : (c.doubleCols cat tk)[i]? <;>
      rw [ha, hc] at hi <;> simp at hi
    rw [← hi, doubleCols_of_mayDouble (r := a) hwf.1 h.1 _ (List.mem_of_getElem? ha),
      doubleCols_of_mayDouble (r := c) hwf.2.1 h.2 _ (List.mem_of_getElem? hc)]
    rfl
  | .window r _ _ fns, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have ih := doubleCols_of_mayDouble (r := r) hwf.1 h.1
    rcases List.mem_append.mp hb with hb | hb
    · exact ih b hb
    · obtain ⟨f, hf, rfl⟩ := List.mem_map.mp hb
      exact WinFn.holdsDouble_of_mayDouble ih (h.2 f hf)
        ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2.2.2 f hf)
  | .aggregate r gs ms, hwf, h, b, hb => by
    simp only [Rel.mayDouble, Bool.or_eq_false_iff, List.any_eq_false, Bool.not_eq_true] at h
    have ih := doubleCols_of_mayDouble (r := r) hwf.1 h.1.1
    rcases List.mem_append.mp hb with hb | hb
    · obtain ⟨e, he, rfl⟩ := List.mem_map.mp hb
      exact Expr.holdsDouble_of_mayDouble ih (h.1.2 e he)
        ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2.1 e he)
    · obtain ⟨m, hm, rfl⟩ := List.mem_map.mp hb
      exact Measure.holdsDouble_of_mayDouble ih (h.2 m hm)
        ((Rel.doubleCols_length (tk := tk) hwf.1).symm ▸ hwf.2.2 m hm)

omit [Boxes.Ambient] in
/-- The columns that may hold a double depend on the catalog through its arities only. -/
theorem Rel.doubleCols_congr {c cat : Catalog} (h : ∀ t, (c t).arity = (cat t).arity)
    (tk : String → List Kind) : ∀ r : Rel, r.doubleCols c tk = r.doubleCols cat tk
  | .read t => by simp only [doubleCols, h t]
  | .values _ _ => rfl
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .window r _ _ _ | .aggregate r _ _ | .semi r _ _ _ => by
      simp only [doubleCols, doubleCols_congr h tk r]
  | .cross a b | .unionAll a b | .join a b _ _ => by
      simp only [doubleCols, doubleCols_congr h tk a, doubleCols_congr h tk b]

/-! ## The options that read only doubles -/

/-- **The options a plan without doubles never meets** (ruling 154, K1): those
`AggFn.AllowedP` interprets, which only aggregates of doubles read, and those
whose scope needs a double (`optionScope_floatOnly`). -/
def floatOnlyOptions : List String := aggInterpreted ++ ["zero_sign", "nan_order", "nan_equality"]

/-- Off `aggInterpreted`, the options of `floatOnlyOptions` are out of scope at
a call whose arguments and result hold no double. An option joins
`floatOnlyOptions` only with its case here. -/
theorem optionScope_floatOnly {o : String} (ho : o ∈ floatOnlyOptions) (hi : o ∉ aggInterpreted)
    {c : Functions.Ctor} {args : List Value} {q : Option Nat} (ha : ∀ v ∈ args, v.hasDouble = false)
    (hr : (c.result args).hasDouble = false) : optionScope o c args q = false := by
  have ha' := Value.anyDouble_eq_false.mpr ha
  simp only [floatOnlyOptions, List.mem_append] at ho
  rcases ho with ho | ho
  · exact absurd ho hi
  simp only [List.mem_cons, List.not_mem_nil, or_false] at ho
  rcases ho with rfl | rfl | rfl <;> simp [optionScope, Value.anyZero_of_anyDouble ha',
    Value.hasZero_of_hasDouble hr, Value.anyNaN_of_anyDouble ha']

/-! ## A table with the reference's choices at some options -/

/-- `t` with the reference's rows at the options `os`, at every group, and its
own rows elsewhere (ruling 154, D3). -/
def ProfileTable.refAt (t : ProfileTable) (os : List String) : ProfileTable :=
  { t with choices := Profile.reference.table.choices.filter (fun x => x.2.1 ∈ os) ++
      t.choices.filter (fun x => x.2.1 ∉ os) }

omit [Boxes.Ambient] in
theorem find?_filter_of_imp {α : Type} {l : List α} {p q : α → Bool} (h : ∀ x, p x = true → q x = true) :
    (l.filter q).find? p = l.find? p := by
  induction l with
  | nil => rfl
  | cons x l ih =>
    by_cases hp : p x = true
    · simp [h x hp, hp]
    · by_cases hq : q x = true <;> simp [hq, hp, ih]

omit [Boxes.Ambient] in
theorem find?_filter_none {α : Type} {l : List α} {p q : α → Bool} (h : ∀ x, p x = true → q x = false) :
    (l.filter q).find? p = none :=
  List.find?_eq_none.mpr fun x hx hp => by simp [h x hp] at hx

omit [Boxes.Ambient] in
theorem ProfileTable.refAt_choice?_of_not_mem {t : ProfileTable} {os : List String} {o : String}
    (ho : o ∉ os) (g : String) : (t.refAt os).choice? g o = t.choice? g o := by
  have hn : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∈ os) = false :=
    fun x hx => by simp [hx, ho]
  have hy : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∉ os) = true :=
    fun x hx => by simp [hx, ho]
  simp only [choice?, refAt, List.find?_append]
  rw [find?_filter_none (fun x hp => hn x (by simp_all)), find?_filter_none (fun x hp => hn x (by simp_all)),
    find?_filter_of_imp (fun x hp => hy x (by simp_all)), find?_filter_of_imp (fun x hp => hy x (by simp_all))]
  simp

omit [Boxes.Ambient] in
theorem ProfileTable.refAt_choice?_of_mem {t : ProfileTable} {os : List String} {o : String}
    (ho : o ∈ os) (g : String) : (t.refAt os).choice? g o = Profile.reference.table.choice? g o := by
  have hy : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∈ os) = true :=
    fun x hx => by simp [hx, ho]
  have hn : ∀ x : Option String × String × Choice, x.2.1 = o → decide (x.2.1 ∉ os) = false :=
    fun x hx => by simp [hx, ho]
  simp only [choice?, refAt, List.find?_append]
  rw [find?_filter_none (fun x hp => hn x (by simp_all)), find?_filter_none (fun x hp => hn x (by simp_all)),
    find?_filter_of_imp (fun x hp => hy x (by simp_all)), find?_filter_of_imp (fun x hp => hy x (by simp_all))]
  simp

omit [Boxes.Ambient] in
/-- Off `os`, `refAt` allows what `t` does. -/
theorem ProfileTable.refAt_allows_of_not_mem {t : ProfileTable} {os : List String} {o : String}
    (ho : o ∉ os) (g : String) (ps : List Behaviour) : (t.refAt os).allows g o ps = t.allows g o ps := by
  simp only [allows, refAt_choice?_of_not_mem ho]

omit [Boxes.Ambient] in
/-- An extra behaviour at an option off `os` stays one of `t.refAt os`. -/
theorem ExtraAt.refAt {t : ProfileTable} {os : List String} {c : Functions.Ctor} {o : String}
    (ho : o ∉ os) : ExtraAt t c o → ExtraAt (t.refAt os) c o :=
  fun ⟨r, hr, gos, hgos, hm, hi, b, hb, hn⟩ =>
    ⟨r, hr, gos, hgos, hm, hi, b, by rwa [ProfileTable.refAt_allows_of_not_mem ho], hn⟩

omit [Boxes.Ambient] in
/-- At `os`, `refAt` allows what the reference does. -/
theorem ProfileTable.refAt_allows_of_mem {t : ProfileTable} {os : List String} {o : String}
    (ho : o ∈ os) (g : String) (ps : List Behaviour) :
    (t.refAt os).allows g o ps = Profile.reference.table.allows g o ps := by
  simp only [allows, refAt_choice?_of_mem ho]

/-- An aggregate's choice reads only `aggInterpreted`, which `refAt os` keeps. -/
theorem AggFn.allowedChoice_refAt {t : ProfileTable} {os : List String}
    (hos : ∀ o ∈ os, o ∉ aggInterpreted) (f : AggFn) (vs : List Value) (v : Value) :
    f.AllowedChoice (t.refAt os) vs v ↔ f.AllowedChoice t vs v := by
  have h : ∀ o ∈ aggInterpreted, ∀ g ps, (t.refAt os).allows g o ps = t.allows g o ps :=
    fun o ho g ps => ProfileTable.refAt_allows_of_not_mem (fun hm => hos o hm ho) g ps
  have hs := h "sum_order" (by simp [aggInterpreted])
  have hv := h "stat_algo" (by simp [aggInterpreted])
  have hq := h "quantile_interp" (by simp [aggInterpreted])
  cases f with
  | quantile c n sc => cases c <;> simp only [AggFn.AllowedChoice, hq]
  | _ => simp only [AggFn.AllowedChoice, hs, hv]

end Substrait
