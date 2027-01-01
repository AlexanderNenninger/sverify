import Lean.Data.Json
import Sverify.Engines.Tables
import Sverify.Analysis.Taint

/-!
# The options a plan meets, and the option-wise transfer check (#444, step 3c)

`Rel.AllowedP t` reads `t` only at the options the plan meets
(`Rel.reads`), each with the preferences it reads it for: its calls' groups'
options and its aggregates' (with the one its constructor states, `Ctor.asks`,
and otherwise none: the parser has resolved the plan's own), and an `ORDER BY`'s `null_order` (with the key's placement) and
`clustered` (where a key is). So a result one profile allows
for a plan, another allows too when, at each of those options, its choices
are within the first's (`Rel.AllowedP_transfer`). Whatever is proved of every
result one profile allows then holds of every result the other allows: the
option-wise transfer check of `docs/core-semantics.md` ("Which plans run on
an engine"), decided by `transferB` for the plan at hand.

`Rel.reads` is the options a plan meets. The proof of a plan under the
reference uses at most these: an upper bound on step 3c's option dependency
report, which `verify` can narrow by checking the plan again with each of
them left open. -/

namespace Substrait

open Functions (Ctor rowOf groups)

/-! ## What a plan meets -/

/-- A read of a profile's table: a group, an option and the plan's preferences. -/
abbrev Read := String × String × List Behaviour

/-- The options of a call's group that apply to it (`optionApplies`), with
the group and what the call itself asks for (`Ctor.asks`): a `SUM` does not read
`avg_int_result`, and IEEE division reads `on_division_by_zero` as `IEEE`. -/
def ctorReads (c : Ctor) : List Read :=
  match rowOf c with
  | some r => (((groups.lookup r.group).getD []).filter (optionApplies · c)).map fun o => (r.group, o, c.asks o)
  | none => []

-- A `SUM` of integers reads its group's `overflow` and
-- `empty_group_aggregates`, and only an integer `AVG` reads `avg_int_result`.
#guard (ctorReads (.agg .sum)).map (·.2.1) == ["overflow", "empty_group_aggregates"]
#guard (ctorReads (.agg .iavg)).any (·.2.1 == "avg_int_result")
-- `first` and `last` read `agg_nulls` (D78); `mode`, in `agg.pick`, does not.
#guard [AggFn.pick false, .pick true].all fun f => (ctorReads (.agg f)).any (·.2.1 == "agg_nulls")
#guard !(ctorReads (.agg .mode)).any (·.2.1 == "agg_nulls")

-- IEEE division reads `/`'s options, `on_division_by_zero` as the plan states it (ruling 517).
#guard (ctorReads (.bin .fdivIeee)).map (fun p => (p.1, p.2.1)) ==
  (ctorReads (.bin .fdiv)).map fun p => (p.1, p.2.1)
#guard (ctorReads (.bin .fdivIeee)).contains ("fp.div", "on_division_by_zero", ["IEEE"])
-- No other function asks for a behaviour, and unasked the reference answers `/`'s rows as it
-- answers the options elsewhere: with the raise (ruling 517 G).
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  (ctorReads c).all (·.2.2.isEmpty)
#guard ["on_domain_error", "nan_creation", "float_overflow"].all fun o =>
  Profile.reference.table.allows "fp.div" o [] == ["ERROR"] &&
    Profile.reference.table.allows "fp.arith" o [] == ["ERROR"]
-- What IEEE division asks for is what its evaluator gives: NaN for `∞ / ∞`, `±∞` where the
-- quotient overflows, and `±∞` or NaN by a zero.
#guard letI := Boxes.Ambient.none
  let q (a b : Float) := BinFn.apply .fdivIeee (.float (FloatCode.ofFloat a)) (.float (FloatCode.ofFloat b))
  let inf : Float := 1.0 / 0.0
  q inf inf == .float FloatCode.nan && q 1e300 1e-300 == .float FloatCode.posInf &&
    q (-1e300) 1e-300 == .float FloatCode.negInf && q 1.0 0.0 == .float FloatCode.posInf &&
    q (-1.0) 0.0 == .float FloatCode.negInf && q 0.0 0.0 == .float FloatCode.nan
-- No operation of doubles is without options.
#guard [BinFn.fadd, .fsub, .fmul, .fdiv, .fdivIeee, .fmod, .fpow, .fatan2].all fun f =>
  !(ctorReads (.bin f)).isEmpty

def Expr.reads (e : Expr) : List Read := e.ctors.flatMap ctorReads

/-- The options an aggregate meets: its group's, and those `AggFn.AllowedChoice` reads. -/
def AggFn.reads (f : AggFn) : List Read :=
  ctorReads (.agg f) ++ match f with
    | .fsum | .avg => [("agg.fsum", "sum_order", [])]
    | .var _ _ => [("agg.var", "stat_algo", [])]
    | .cov _ | .corr => [("agg.stat", "stat_algo", [])]
    | .quantile true _ _ => [("agg.quant", "quantile_interp", [])]
    | _ => []

def Measure.ctors (m : Measure) : List Ctor := m.arg.ctors ++ (m.filter.map Expr.ctors).getD []

/-- An `ORDER BY`'s options: each key's NULL placement, and clustering where a key asks for it.
A window's sort and a measure's read the same (`NullsSortedP`). -/
def sortReads (keys : List SortKey) : List Read :=
  keys.map (fun k => ("rel.sort", "null_order", k.nullPrefs)) ++
    if keys.any (·.clustered) then [("rel.sort", "clustered", [])] else []

/-- How an engine orders the values of a sort key: where NaN goes, whether the two zeros tie, and
where a NULL element of a list goes. No statement reads them, since the core sorts by `Value.le`
under every table and a read knows no kind: it would stand at an integer key too. The checker
adds them by the kinds of a plan's keys (`Epsilon.sortKeyReads`, ruling 561). -/
def sortKeyOptions : List Read :=
  [("rel.sort", "nan_order", []), ("rel.sort", "zero_sign", []), ("rel.sort", "list_null_order", [])]

/-- How an engine orders two lists where a NULL element decides it, in `<`, `GREATEST` and `LEAST`.
Their group (`cmp`) doesn't have the option, since a read knows no kind and every `<` would meet
it. The checker adds it where the arguments may be lists (`Epsilon.kindReads`, #5628). -/
def listOrderOptions : List Read := [("list.order", "list_null_order", [])]

/-- Which member of its class the value of an ungrouped or grouped `first` or `last` is, where the
pick holds a list or a struct with a double, or a `FLOAT` in an order: DuckDB gives the canonical
one, so `[-0.0]` comes back as `[0.0]` (duckdb-first-last-ties). The statements read `tie_pick`
there (`AggFn.TieOpen`), which every `first` meets; the checker adds this one by the value's kind
(`Epsilon.pickReads`, ruling 655, F1). -/
def pickMemberOptions : List Read := [("agg.first", "zero_sign", [])]

/-- The options the checker adds by the kinds of what a plan orders or picks: no statement reads
them. -/
def kindOptions : List Read := sortKeyOptions ++ listOrderOptions ++ pickMemberOptions

/-- A measure's sort's options, where its function sorts its rows (`STRING_AGG`, `FIRST`, …). -/
def Measure.sortReads (m : Measure) : List Read := if m.fn.sorts then _root_.Substrait.sortReads m.sort else []

/-- Values compared as keys: grouping, `DISTINCT`, a join's equality, a window's partition, and the
values a measure compares (`Measure.comparesKeys`). An engine's answer there is its statement for
each of them (ruling 550). -/
def keyReads : List Read := [("rel.keys", "nan_equality", []), ("rel.keys", "zero_sign", [])]

/-- How a constructor compares the values it is given, if it does. Each function below has a line
for every constructor, so a new one doesn't compile until it is placed (#5621). -/
inductive Compared where
  /-- As a grouping does: equal values are one. -/
  | keys
  /-- By order: `<`, `MIN`, a sort. -/
  | order
  /-- By order, of numbers only. -/
  | numbers
  /-- By `=`. -/
  | equality
  | no
  deriving BEq

def UnFn.compared : UnFn → Compared
  | .not | .isNull | .neg | .itof | .fneg | .ffloor | .fceil | .fround | .froundEven | .froundTo _
  | .ftoi | .narrow _ | .ftoiOrNull | .narrowOrNull _ | .wrap _ | .itos | .dtext | .dtextFull
  | .dwiden | .widen | .atUtc _ | .upper | .lower | .length | .reverse | .ascii | .replace _ _
  | .regexMatch _ | .regexExtract _ _ | .regexReplace _ _ _ | .md5 | .sha256 | .datePart _
  | .dateTrunc _ | .toDate | .dayPart _ | .dayTrunc _ | .addMonths _ _ | .timeOfDay | .asTime
  | .dateTime | .epochUs | .strftime _ | .bucket _ _ | .fmath _ | .decimal _ _ | .dkind _ _
  | .dround _ | .dtrunc _ | .ftod _ _ | .dtof _ | .structField _ | .listElement _ | .cardinality
  | .raise _ | .fit _ _ | .isNum _ | .bbox _ | .flatten | .approx _ => .no

def BinFn.compared : BinFn → Compared
  | .eq | .listFn .contains | .listFn .position => .equality
  | .lt | .greatest | .least => .order
  | .add | .sub | .mul | .and | .or | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fmod | .idiv
  | .imod | .ipow | .fpow | .concat | .strpos | .startsWith | .endsWith | .like | .substr _ _
  | .trim _ _ | .strRepeat | .ilike | .levenshtein | .dateAdd | .dateDiff | .fatan2 | .flogb
  | .bit _ | .dadd | .dsub | .dmul | .ddiv | .dmod | .splitFirst | .pair | .bbox2 _
  | .listFn .prepend | .listFn .concat => .no

/-- A lambda's body holds the comparison, not the function that runs it. -/
def HoFn.compared : HoFn → Compared
  | .anyMatch | .allMatch | .transform | .filter => .no

/-- `MODE` counts equal values, up to the canonical one. -/
def AggFn.compared : AggFn → Compared
  | .mode => .keys
  | .min | .max | .quantile false _ _ => .order
  | .quantile true _ _ => .numbers
  | .count | .sum | .fsum | .avg | .collect | .iavg | .bit _ | .var _ _ | .pick _ | .cov _ | .corr
  | .concat _ | .bbox _ => .no

def Functions.Ctor.compared : Ctor → Compared
  | .un f => f.compared
  | .bin f => f.compared
  | .hof f => f.compared
  | .agg f => f.compared

/-- Does a measure compare its values as keys: with `DISTINCT`, or as `MODE`? -/
def Measure.comparesKeys (m : Measure) : Bool := m.distinct || m.fn.compared == .keys

/-- A window function by itself; its sort is the window's. An aggregate's is its measure's. -/
def WinFn.compared : WinFn → Compared
  | .rank _ | .denseRank _ | .percentRank _ | .cumeDist _ => .order
  | .agg m _ _ => if m.comparesKeys then .keys else m.fn.compared
  | .rowNumber | .lag _ _ _ | .lead _ _ _ | .ntile _ | .firstValue _ _ _ | .lastValue _ _ _
  | .nthValue _ _ _ _ => .no

/-- A relation by itself, without its expressions. -/
def Rel.compared : Rel → Compared
  | .join _ _ _ _ | .semi _ _ _ _ | .distinct _ => .keys
  | .window _ part _ _ => if part.isEmpty then .no else .keys
  | .aggregate _ gs _ => if gs.isEmpty then .no else .keys
  | .orderBy _ _ => .order
  | .read _ | .values _ _ | .filter _ _ | .project _ _ | .emit _ _ | .cross _ _ | .fetch _ _ _
  | .unionAll _ _ | .unnest _ _ => .no

/-- The options a comparison of values that may hold a double meets. -/
def Compared.options : Compared → List String
  | .keys | .equality => ["nan_equality"]
  | .order => ["nan_order", "list_null_order"]
  | .numbers => ["nan_order"]
  | .no => []

/-- Comparisons whose option no read names yet, each with its issue. -/
def unreadComparisons : List (Ctor × String × Nat) :=
  -- The parser refuses a search that may compare doubles (ruling 561).
  [(.bin (.listFn .contains), "nan_equality", 348), (.bin (.listFn .position), "nan_equality", 348)]

/-- Does a scalar call order its arguments (`<`, `GREATEST`, `LEAST`)? Of two lists, it meets
`listOrderOptions`. -/
def Functions.Ctor.ordersScalars : Ctor → Bool
  | .un f => f.compared == .order
  | .bin f => f.compared == .order
  | .hof _ | .agg _ => false

-- **Every scalar or aggregate function that compares reads its options, or is named above with an
-- issue**, and nothing is named that reads them. A measure's keys are `Measure.reads`' own.
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  c.compared == .keys || c.compared.options.all fun o =>
    ((ctorReads c).any (·.2.1 == o) || c.ordersScalars && listOrderOptions.any (·.2.1 == o)) !=
      unreadComparisons.any fun u => u.1 == c && u.2.1 == o
-- **The group `cmp` holds what compares and the calls that read no value, exactly**: the report
-- drops a call of the group where `Ctor.valueBlind` holds, which is where the theorems on such calls
-- (`CallExtra.false_of_valueBlind`) do.
#guard ((Functions.all ++ Functions.casts).filterMap (·.ctor)).all fun c =>
  (rowOf c).any (·.group == "cmp") == false || c.valueBlind == (c.compared == .no)
-- **A sort's comparison meets its options** beside `sortReads`, by the key's kind.
#guard Compared.options .order |>.all fun o => sortKeyOptions.any (·.2.1 == o)

/-- A measure's options for the values it compares as keys. No proof uses them: the core's measure
compares the same way under every table (`Measure.inputs`), and the read keeps the statements to
tables where that is right (ruling 550). -/
def Measure.valueReads (m : Measure) : List Read := if m.comparesKeys then keyReads else []

/-- A measure's options: its calls', its function's, its sort's and its values'. -/
def Measure.reads (m : Measure) : List Read :=
  m.arg.reads ++ (m.filter.map Expr.reads).getD [] ++ (m.fn.reads ++ (m.sortReads ++ m.valueReads))

/-- A join's: its keys'. A NULL key matches nothing, SQL's `=` (D26), which no
engine is recorded to differ from (ruling 414). -/
def joinReads : List Read := keyReads

/-- A window function's options: its aggregate's, as a grouped aggregate meets them. -/
def WinFn.reads : WinFn → List Read
  | .agg m _ _ => m.reads ++
    if m.fn = .fsum ∨ m.fn = .avg then [("win.agg", "window_sum_algo", [])] else []
  | _ => []

/-- A window's own options: its functions', its sort keys' and, where it
partitions, the keys' comparison. -/
def windowReads (part : List Nat) (sort : List SortKey) (fns : List WinFn) : List Read :=
  fns.flatMap WinFn.reads ++ sortReads sort ++ if part.isEmpty then [] else keyReads

/-- The calls of a plan's expressions. -/
def Rel.ctors : Rel → List Ctor
  | .read _ | .values _ _ => []
  | .filter r c => r.ctors ++ c.ctors
  | .project r es => r.ctors ++ es.flatMap Expr.ctors
  | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.ctors
  | .cross a b | .unionAll a b => a.ctors ++ b.ctors
  | .join a b _ on | .semi a b _ on => a.ctors ++ b.ctors ++ on.ctors
  | .aggregate r gs ms => r.ctors ++ gs.flatMap Expr.ctors ++ ms.flatMap Measure.ctors

/-- **The options a plan meets**, by group. -/
def Rel.reads : Rel → List Read
  | .read _ | .values _ _ => []
  | .filter r c => r.reads ++ c.reads
  | .project r es => r.reads ++ es.flatMap Expr.reads
  | .emit r _ | .fetch r _ _ | .unnest r _ => r.reads
  | .window r part sort fns => r.reads ++ windowReads part sort fns
  | .distinct r => r.reads ++ keyReads
  | .orderBy r keys => r.reads ++ sortReads keys
  | .cross a b | .unionAll a b => a.reads ++ b.reads
  | .join a b _ on | .semi a b _ on => a.reads ++ b.reads ++ on.reads ++ joinReads
  | .aggregate r gs ms => r.reads ++ gs.flatMap Expr.reads ++ ms.flatMap Measure.reads ++
      if gs.isEmpty then [] else keyReads

theorem Expr.ctorReads_sub {e : Expr} {c : Ctor} (hc : c ∈ e.ctors) : ∀ p ∈ ctorReads c, p ∈ e.reads :=
  fun _ hp => List.mem_flatMap.mpr ⟨c, hc, hp⟩

theorem Rel.ctorReads_sub : ∀ {r : Rel} {c : Ctor}, c ∈ r.ctors → ∀ p ∈ ctorReads c, p ∈ r.reads
  | .read _, _, h, _, _ | .values _ _, _, h, _, _ => by simp [Rel.ctors] at h
  | .filter r e, c, h, p, hp => by
    simp only [Rel.ctors, List.mem_append] at h
    simp only [Rel.reads, List.mem_append]
    rcases h with h | h
    · exact .inl (Rel.ctorReads_sub h p hp)
    · exact .inr (Expr.ctorReads_sub h p hp)
  | .project r es, c, h, p, hp => by
    simp only [Rel.ctors, List.mem_append, List.mem_flatMap] at h
    simp only [Rel.reads, List.mem_append, List.mem_flatMap]
    rcases h with h | ⟨e, he, h⟩
    · exact .inl (Rel.ctorReads_sub h p hp)
    · exact .inr ⟨e, he, Expr.ctorReads_sub h p hp⟩
  | .emit r _, c, h, p, hp | .fetch r _ _, c, h, p, hp
  | .unnest r _, c, h, p, hp => by
    simp only [Rel.ctors] at h; simp only [Rel.reads]; exact Rel.ctorReads_sub h p hp
  | .window r _ _ _, c, h, p, hp => by
    simp only [Rel.ctors] at h; simp only [Rel.reads, List.mem_append]
    exact .inl (Rel.ctorReads_sub h p hp)
  | .distinct r, c, h, p, hp => by
    simp only [Rel.ctors] at h; simp only [Rel.reads, List.mem_append]
    exact .inl (Rel.ctorReads_sub h p hp)
  | .orderBy r _, c, h, p, hp => by
    simp only [Rel.ctors] at h; simp only [Rel.reads, List.mem_append]
    exact .inl (Rel.ctorReads_sub h p hp)
  | .cross a b, c, h, p, hp | .unionAll a b, c, h, p, hp => by
    simp only [Rel.ctors, List.mem_append] at h
    simp only [Rel.reads, List.mem_append]
    rcases h with h | h
    · exact .inl (Rel.ctorReads_sub h p hp)
    · exact .inr (Rel.ctorReads_sub h p hp)
  | .join a b _ on, c, h, p, hp | .semi a b _ on, c, h, p, hp => by
    simp only [Rel.ctors, List.mem_append] at h
    simp only [Rel.reads, List.mem_append]
    rcases h with (h | h) | h
    · exact .inl (.inl (.inl (Rel.ctorReads_sub h p hp)))
    · exact .inl (.inl (.inr (Rel.ctorReads_sub h p hp)))
    · exact .inl (.inr (Expr.ctorReads_sub h p hp))
  | .aggregate r gs ms, c, h, p, hp => by
    simp only [Rel.ctors, List.mem_append, List.mem_flatMap] at h
    simp only [Rel.reads, List.mem_append, List.mem_flatMap]
    rcases h with (h | ⟨e, he, h⟩) | ⟨m, hm, h⟩
    · exact .inl (.inl (.inl (Rel.ctorReads_sub h p hp)))
    · exact .inl (.inl (.inr ⟨e, he, Expr.ctorReads_sub h p hp⟩))
    · refine .inl (.inr ⟨m, hm, ?_⟩)
      simp only [Measure.ctors, List.mem_append] at h
      simp only [Measure.reads, List.mem_append]
      rcases h with h | h
      · exact .inl (.inl (Expr.ctorReads_sub h p hp))
      · refine .inl (.inr ?_)
        cases hf : m.filter with
        | none => simp [hf] at h
        | some e => simp only [hf, Option.map_some, Option.getD_some] at h ⊢
                    exact Expr.ctorReads_sub h p hp

/-! ## Functions that agree on a plan's calls -/

/-- `I` and `J` agree on the calls `cs`. -/
def Impl.AgreeOn (cs : List Ctor) (I J : Impl) : Prop :=
  (∀ f, .un f ∈ cs → ∀ v, I.un f v = J.un f v) ∧
    ∀ f, .bin f ∈ cs → ∀ v w, I.bin f v w = J.bin f v w

theorem Impl.AgreeOn.sub {cs ds : List Ctor} {I J : Impl} (h : Impl.AgreeOn ds I J)
    (hs : ∀ c ∈ cs, c ∈ ds) : Impl.AgreeOn cs I J :=
  ⟨fun f hf => h.1 f (hs _ hf), fun f hf => h.2 f (hs _ hf)⟩

variable [Boxes.Ambient]
theorem Expr.evalI_congr {I J : Impl} : ∀ {e : Expr}, Impl.AgreeOn e.ctors I J →
    ∀ row, e.eval row I = e.eval row J
  | .lit _, _, _ | .field _, _, _ => rfl
  | .un f a, h, row => by
    simp only [Expr.eval]
    rw [Expr.evalI_congr (h.sub fun c hc => List.mem_cons_of_mem _ hc) row]
    exact h.1 f (List.mem_cons_self ..) _
  | .bin f a b, h, row => by
    simp only [Expr.eval]
    rw [Expr.evalI_congr (h.sub fun c hc => List.mem_cons_of_mem _ (List.mem_append_left _ hc)) row,
      Expr.evalI_congr (h.sub fun c hc => List.mem_cons_of_mem _ (List.mem_append_right _ hc)) row]
    exact h.2 f (List.mem_cons_self ..) _ _
  | .ifThen c t e, h, row => by
    simp only [Expr.eval]
    rw [Expr.evalI_congr (h.sub fun _ hc => by simp [Expr.ctors, hc]) row,
      Expr.evalI_congr (h.sub fun _ hc => by simp [Expr.ctors, hc]) row,
      Expr.evalI_congr (h.sub fun _ hc => by simp [Expr.ctors, hc]) row]
  | .hof f l b, h, row => by
    simp only [Expr.eval]
    rw [Expr.evalI_congr (h.sub fun _ hc => by simp [Expr.ctors, hc]) row]
    congr 1; funext x
    exact Expr.evalI_congr (h.sub fun _ hc => by simp [Expr.ctors, hc]) (x :: row)

theorem evalI_congr_list {I J : Impl} {es : List Expr}
    (h : Impl.AgreeOn (es.flatMap Expr.ctors) I J) (row : Row) :
    es.map (·.eval row I) = es.map (·.eval row J) :=
  List.map_congr_left fun e he =>
    Expr.evalI_congr (h.sub fun _ hc => List.mem_flatMap.mpr ⟨e, he, hc⟩) row

theorem Measure.keptValsI_congr {I J : Impl} {m : Measure} (h : Impl.AgreeOn m.ctors I J)
    (rows : Relation) : m.keptVals rows I = m.keptVals rows J := by
  have ha := Expr.evalI_congr (h.sub fun _ hc => List.mem_append_left _ hc)
  have hk : m.kept rows I = m.kept rows J := by
    unfold Measure.kept
    cases hf : m.filter with
    | none => rfl
    | some c =>
      have hc := Expr.evalI_congr (e := c) (h.sub fun _ hc =>
        List.mem_append_right _ (by simp [hf, hc]))
      simp only [hc]
  unfold Measure.keptVals
  simp only [hk, ha]

theorem Measure.inputsI_congr {I J : Impl} {m : Measure} (h : Impl.AgreeOn m.ctors I J)
    (rows : Relation) : m.inputs rows I = m.inputs rows J := by
  have hv := Measure.keptValsI_congr h rows
  unfold Measure.keptVals at hv
  unfold Measure.inputs
  simp only [hv]

theorem Measure.allowedP_congr {t : ProfileTable} {I J : Impl} {m : Measure}
    (h : Impl.AgreeOn m.ctors I J) : m.AllowedP t I = m.AllowedP t J := by
  funext rows v
  simp only [Measure.AllowedP, Measure.PickP, Measure.SameClass, Measure.inputsI_congr h, Measure.KeptP, Measure.keptInputs, MeasureExtra,
    Measure.keptValsI_congr h]

omit [Boxes.Ambient] in
theorem forall₂_congr_mem {α β : Type} {R S : α → β → Prop} {l : List α} {l' : List β}
    (h : ∀ a ∈ l, ∀ b, R a b ↔ S a b) : Forall2 R l l' ↔ Forall2 S l l' :=
  ⟨Forall2.imp_mem fun a ha b => (h a ha b).mp, Forall2.imp_mem fun a ha b => (h a ha b).mpr⟩

theorem aggAllowedP_congr {t : ProfileTable} {I J : Impl} {gs : List Expr} {ms : List Measure}
    (hg : Impl.AgreeOn (gs.flatMap Expr.ctors) I J) (hm : Impl.AgreeOn (ms.flatMap Measure.ctors) I J)
    (rows out : Relation) : aggAllowedP t I gs ms rows out ↔ aggAllowedP t J gs ms rows out := by
  have hk : ∀ row, groupKey gs row I = groupKey gs row J := fun row => evalI_congr_list hg row
  have hr : ∀ rows k, groupRows gs rows k I = groupRows gs rows k J := by
    intro rows k; simp only [groupRows, hk]
  have hms : ∀ m ∈ ms, m.AllowedP t I = m.AllowedP t J := fun m hmem =>
    Measure.allowedP_congr (hm.sub fun _ hc => List.mem_flatMap.mpr ⟨m, hmem, hc⟩)
  unfold aggAllowedP
  simp only [hk, hr]
  split
  · exact exists_congr fun vs => and_congr_right fun _ =>
      forall₂_congr_mem fun m hmem v => by rw [hms m hmem]
  · exact exists_congr fun _ => and_congr_right fun _ =>
      forall₂_congr_mem fun k _ row => exists_congr fun vs => and_congr_right fun _ =>
        forall₂_congr_mem fun m hmem v => by rw [hms m hmem]

/-- **`AllowedI` reads the functions only at the plan's calls.** -/
theorem Rel.allowedI_congr {t : ProfileTable} {I J : Impl} {cat : Catalog} :
    ∀ {r : Rel}, Impl.AgreeOn r.ctors I J → ∀ out, r.AllowedI t I cat out ↔ r.AllowedI t J cat out
  | .read _, _, _ | .values _ _, _, _ => Iff.rfl
  | .filter r c, h, _ => by
    have ih := Rel.allowedI_congr (t := t) (cat := cat) (r := r) (h.sub fun _ hc => List.mem_append_left _ hc)
    have hc := Expr.evalI_congr (e := c) (h.sub fun _ hc => List.mem_append_right _ hc)
    simp only [Rel.AllowedI, ih, hc]
  | .project r es, h, _ => by
    have ih := Rel.allowedI_congr (t := t) (cat := cat) (r := r) (h.sub fun _ hc => List.mem_append_left _ hc)
    have he := evalI_congr_list (es := es) (h.sub fun _ hc => List.mem_append_right _ hc)
    simp only [Rel.AllowedI, ih, he]
  | .emit r _, h, _ | .distinct r, h, _ | .unnest r _, h, _ | .window r _ _ _, h, _ => by
    simp only [Rel.AllowedI, Rel.allowedI_congr (t := t) (cat := cat) (r := r) h]
  | .fetch r _ _, h, _ => exists_congr fun i => and_congr_left' (Rel.allowedI_congr (t := t) (cat := cat) (r := r) h i)
  | .orderBy r _, h, _ => by simp only [Rel.AllowedI, Rel.allowedI_congr (t := t) (cat := cat) (r := r) h]
  | .cross a b, h, _ | .unionAll a b, h, _ => by
    simp only [Rel.AllowedI,
      Rel.allowedI_congr (t := t) (cat := cat) (r := a) (h.sub fun _ hc => List.mem_append_left _ hc),
      Rel.allowedI_congr (t := t) (cat := cat) (r := b) (h.sub fun _ hc => List.mem_append_right _ hc)]
  | .join a b .inner on, h, _ => by
    have ho := Expr.evalI_congr (e := on) (h.sub fun _ hc => List.mem_append_right _ hc)
    simp only [Rel.AllowedI, ho,
      Rel.allowedI_congr (t := t) (cat := cat) (r := a) (h.sub fun _ hc => by simp [Rel.ctors, hc]),
      Rel.allowedI_congr (t := t) (cat := cat) (r := b) (h.sub fun _ hc => by simp [Rel.ctors, hc])]
  | .join a b .left on, h, _ => by
    have ho := Expr.evalI_congr (e := on) (h.sub fun _ hc => List.mem_append_right _ hc)
    have hl : ∀ n ys x, leftJoinRow on n ys x I = leftJoinRow on n ys x J := by
      intro n ys x; simp only [leftJoinRow, ho]
    simp only [Rel.AllowedI, hl,
      Rel.allowedI_congr (t := t) (cat := cat) (r := a) (h.sub fun _ hc => by simp [Rel.ctors, hc]),
      Rel.allowedI_congr (t := t) (cat := cat) (r := b) (h.sub fun _ hc => by simp [Rel.ctors, hc])]
  | .semi a b _ on, h, _ => by
    have ho := Expr.evalI_congr (e := on) (h.sub fun _ hc => List.mem_append_right _ hc)
    have hm : ∀ ys x, hasMatch on ys x I = hasMatch on ys x J := by
      intro ys x; simp only [hasMatch, ho]
    simp only [Rel.AllowedI, hm,
      Rel.allowedI_congr (t := t) (cat := cat) (r := a) (h.sub fun _ hc => by simp [Rel.ctors, hc]),
      Rel.allowedI_congr (t := t) (cat := cat) (r := b) (h.sub fun _ hc => by simp [Rel.ctors, hc])]
  | .aggregate r gs ms, h, _ => by
    simp only [Rel.AllowedI,
      Rel.allowedI_congr (t := t) (cat := cat) (r := r)
        (h.sub fun _ hc => List.mem_append_left _ (List.mem_append_left _ hc)),
      aggAllowedP_congr (t := t) (gs := gs) (ms := ms)
        (h.sub fun _ hc => List.mem_append_left _ (List.mem_append_right _ hc))
        (h.sub fun _ hc => List.mem_append_right _ hc)]

/-! ## Choices that agree on a plan's options -/

/-! ### An order on behaviours

At the options `AggFn.AllowedP` interprets, one behaviour may allow fewer
results than another: a sequential sum is a tree of additions in some order
(`SEQUENTIAL ⊑ ANY`), and Welford's update meets the generic properties
(`WELFORD_CHAN ⊑ GENERIC`). A profile that allows the smaller one transfers
to one that allows the larger. `COMPENSATED` and `SCALED_CONSTANT` are not
below `ANY` (#633), and at every other option the order is equality. -/

/-- The pairs `b ⊑ b'` at an option, each with its lemma below. -/
def orderPairs : List (String × Behaviour × Behaviour) :=
  [("sum_order", "SEQUENTIAL", "ANY"), ("sum_order", "PAIRWISE", "ANY"),
   ("stat_algo", "WELFORD_CHAN", "GENERIC")]

/-- `b ⊑ b'` at the option `o`. -/
def behaviourLe (o b b' : String) : Bool := b == b' || orderPairs.contains (o, b, b')

omit [Boxes.Ambient] in
theorem behaviourLe_eq {o b b' : String} (ho : o ∉ aggInterpreted) (h : behaviourLe o b b' = true) :
    b = b' := by
  simp only [behaviourLe, Bool.or_eq_true, beq_iff_eq, List.contains_iff_mem] at h
  rcases h with h | h
  · exact h
  · exfalso; apply ho
    simp only [orderPairs, List.mem_cons, Prod.mk.injEq, List.not_mem_nil, or_false] at h
    simp only [aggInterpreted, List.mem_cons, List.not_mem_nil, or_false]
    rcases h with ⟨rfl, _⟩ | ⟨rfl, _⟩ | ⟨rfl, _⟩ <;> simp

omit [Boxes.Ambient] in
theorem SumOrder.mono {b b' : Behaviour} (h : behaviourLe "sum_order" b b' = true) {vs : List Value}
    {c : Int} (hs : SumOrder b vs c) : SumOrder b' vs c := by
  simp only [behaviourLe, Bool.or_eq_true, beq_iff_eq, List.contains_iff_mem, orderPairs,
    List.mem_cons, Prod.mk.injEq, List.not_mem_nil, or_false] at h
  rcases h with rfl | ⟨-, rfl, rfl⟩ | ⟨-, rfl, rfl⟩ | ⟨h, -⟩
  · exact hs
  · simp only [SumOrder] at hs ⊢
    obtain ⟨hb, ws, hp, rfl⟩ := hs
    exact ⟨hb, .seq hp⟩
  · simpa [SumOrder] using hs
  all_goals simp at h

omit [Boxes.Ambient] in
theorem AvgOrder.mono {b b' : Behaviour} (h : behaviourLe "sum_order" b b' = true) {vs : List Value}
    {c : Int} (hs : AvgOrder b vs c) : AvgOrder b' vs c := by
  by_cases e : b = b'
  · exact e ▸ hs
  · have hne : b ≠ "EXACT" ∧ b' ≠ "EXACT" := by
      simp only [behaviourLe, Bool.or_eq_true, beq_iff_eq, List.contains_iff_mem, orderPairs,
        List.mem_cons, Prod.mk.injEq, List.not_mem_nil, or_false] at h
      rcases h with h | ⟨-, rfl, rfl⟩ | ⟨-, rfl, rfl⟩ | ⟨h, -⟩
      · exact absurd h e
      all_goals simp_all
    simp only [AvgOrder, hne.1, hne.2, ↓reduceIte] at hs ⊢
    obtain ⟨s, hs, rfl⟩ := hs
    exact ⟨s, SumOrder.mono h hs, rfl⟩

theorem StatAlgo.mono {b b' : Behaviour} (h : behaviourLe "stat_algo" b b' = true) {f : AggFn}
    {vs : List Value} {v : Value} (hs : StatAlgo b f vs v) : StatAlgo b' f vs v := by
  simp only [behaviourLe, Bool.or_eq_true, beq_iff_eq, List.contains_iff_mem, orderPairs,
    List.mem_cons, Prod.mk.injEq, List.not_mem_nil, or_false] at h
  rcases h with rfl | ⟨h, -⟩ | ⟨h, -⟩ | ⟨-, rfl, rfl⟩
  · exact hs
  all_goals first | simp at h | simpa [StatAlgo] using hs

omit [Boxes.Ambient] in
theorem QuantInterp.mono {b b' : Behaviour} (h : behaviourLe "quantile_interp" b b' = true)
    {num scale : Nat} {vs : List Value} {v : Value} (hs : QuantInterp b num scale vs v) :
    QuantInterp b' num scale vs v := by
  simp only [behaviourLe, Bool.or_eq_true, beq_iff_eq, List.contains_iff_mem, orderPairs,
    List.mem_cons, Prod.mk.injEq, List.not_mem_nil, or_false] at h
  rcases h with rfl | ⟨h, -⟩ | ⟨h, -⟩ | ⟨h, -⟩
  · exact hs
  all_goals first | simp at h | simpa [QuantInterp] using hs

example : behaviourLe "sum_order" "SEQUENTIAL" "ANY" = true := by decide
example : behaviourLe "sum_order" "COMPENSATED" "ANY" = false := by decide
example : behaviourLe "sum_order" "SCALED_CONSTANT" "ANY" = false := by decide
example : behaviourLe "null_order" "NULLS_FIRST" "NULLS_LAST" = false := by decide

/-- `t` allows no more than `u` at the read `p`, up to the order: each
behaviour `t` allows is below one `u` allows. -/
def ProfileTable.LeAt (t u : ProfileTable) (p : Read) : Prop :=
  ∀ b, b ∈ t.allows p.1 p.2.1 p.2.2 → ∃ b' ∈ u.allows p.1 p.2.1 p.2.2, behaviourLe p.2.1 b b' = true

omit [Boxes.Ambient] in
/-- At an option `AllowedP` does not interpret, `LeAt` is inclusion. -/
theorem ProfileTable.LeAt.mem {t u : ProfileTable} {p : Read} (h : t.LeAt u p)
    (ho : p.2.1 ∉ aggInterpreted) {b : Behaviour} (hb : b ∈ t.allows p.1 p.2.1 p.2.2) :
    b ∈ u.allows p.1 p.2.1 p.2.2 := by
  obtain ⟨b', hb', hle⟩ := h b hb
  rwa [behaviourLe_eq ho hle]

section MonoOn
variable {t u : ProfileTable}

theorem AggFn.AllowedP.monoOn {f : AggFn} (h : ∀ p ∈ f.reads, t.LeAt u p) {q : Option Nat}
    {vs : List Value} {v : Value} : f.AllowedP t q vs v → f.AllowedP u q vs v := by
  have hlit : ∀ {g o : String} {P : Behaviour → Prop}, (g, o, []) ∈ f.reads →
      (∀ b b', behaviourLe o b b' = true → P b → P b') →
      (∃ b ∈ t.allows g o [], P b) → ∃ b ∈ u.allows g o [], P b :=
    fun hp hP ⟨b, hb, rest⟩ =>
      let ⟨b', hb', hle⟩ := h _ hp b hb
      ⟨b', hb', hP b b' hle rest⟩
  rintro (hc | ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, hb, hn⟩⟩, hsc⟩)
  · left
    cases f
    case quantile cont num scale =>
      cases cont
      · exact hc
      · simp only [AggFn.AllowedChoice] at hc ⊢
        split at hc
        · rw [ite_eq_left_of_eq_true _ _ (eq_true (by assumption))]; exact hc
        · rw [ite_eq_right_of_eq_false _ _ (eq_false (by assumption))]
          exact hlit (by simp [AggFn.reads]) (fun _ _ hle => QuantInterp.mono hle) hc
    case fsum =>
      simp only [AggFn.AllowedChoice] at hc ⊢
      split at hc
      · rw [ite_eq_left_of_eq_true _ _ (eq_true (by assumption))]; exact hc
      · rw [ite_eq_right_of_eq_false _ _ (eq_false (by assumption))]
        exact hlit (by simp [AggFn.reads])
          (fun _ _ hle ⟨c, hs, hv⟩ => ⟨c, SumOrder.mono hle hs, hv⟩) hc
    case avg =>
      simp only [AggFn.AllowedChoice] at hc ⊢
      split at hc
      · rw [ite_eq_left_of_eq_true _ _ (eq_true (by assumption))]; exact hc
      · rw [ite_eq_right_of_eq_false _ _ (eq_false (by assumption))]
        exact hlit (by simp [AggFn.reads])
          (fun _ _ hle ⟨c, hs, hv⟩ => ⟨c, AvgOrder.mono hle hs, hv⟩) hc
    case var | cov | corr =>
      exact hlit (by simp [AggFn.reads]) (fun _ _ hle => StatAlgo.mono hle) hc
    all_goals exact hc
  · right
    have hp : (r.group, o, []) ∈ f.reads := by
      simp only [AggFn.reads, ctorReads, hr, hos, Option.getD_some, List.mem_append, List.mem_map,
        List.mem_filter]
      exact .inl ⟨o, ⟨ho, optionApplies_of_scope hsc⟩, rfl⟩
    exact ⟨o, ⟨r, hr, os, hos, ho, hi, ⟨b, ProfileTable.LeAt.mem (h _ hp)
      (not_mem_aggInterpreted hi) hb, hn⟩⟩, hsc⟩

omit [Boxes.Ambient] in
theorem NullsSortedP.monoOn {keys : List SortKey} (h : ∀ p ∈ sortReads keys, t.LeAt u p)
    {out : Relation} : NullsSortedP t keys out → NullsSortedP u keys out := fun ⟨nfs, hn, hs⟩ =>
  ⟨nfs, Forall2.imp_mem (fun k hk _ hn => ProfileTable.LeAt.mem (h ("rel.sort", "null_order", k.nullPrefs)
      (List.mem_append_left _ (List.mem_map.mpr ⟨k, hk, rfl⟩))) (by simp [aggInterpreted]) hn) hn, hs⟩

omit [Boxes.Ambient] in
/-- The read `MeasureExtra` makes: its function's group at `agg_nulls` (D78). -/
theorem MeasureExtra.mem_ctorReads {f : AggFn} {r : Functions.FnRow} (hr : rowOf (.agg f) = some r)
    {os : List String} (hos : groups.lookup r.group = some os) (ho : "agg_nulls" ∈ os) :
    (r.group, "agg_nulls", ([] : List String)) ∈ ctorReads (.agg f) := by
  unfold ctorReads
  rw [hr]
  simp only [hos, Option.getD_some, List.mem_map, List.mem_filter]
  exact ⟨"agg_nulls", ⟨ho, rfl⟩, rfl⟩

/-- Only a function that reads `agg_nulls` has a `MeasureExtra`. -/
theorem MeasureExtra.reads {m : Measure} {rows : Relation} {I : Impl}
    (h : MeasureExtra t m rows I) : (ctorReads (.agg m.fn)).any (·.2.1 == "agg_nulls") = true :=
  let ⟨_, hr, _, hos, ho, _⟩ := h
  List.any_eq_true.mpr ⟨_, MeasureExtra.mem_ctorReads hr hos ho, by simp⟩

/-- `MeasureExtra` reads its function's group at `agg_nulls` (D78). -/
theorem MeasureExtra.monoOn {m : Measure} (h : ∀ p ∈ ctorReads (.agg m.fn), t.LeAt u p)
    {rows : Relation} {I : Impl} : MeasureExtra t m rows I → MeasureExtra u m rows I :=
  fun ⟨r, hr, os, hos, ho, ⟨b, hb, hn⟩, hs⟩ =>
    ⟨r, hr, os, hos, ho, ⟨b, (h _ (MeasureExtra.mem_ctorReads hr hos ho)).mem
      (by simp [aggInterpreted]) hb, hn⟩, hs⟩

omit [Boxes.Ambient] in
/-- `AggFn.TieOpen` reads `FIRST`'s and `LAST`'s group at `tie_pick`. -/
theorem AggFn.TieOpen.mem_ctorReads {f : AggFn} (h : f.TieOpen t) :
    ("agg.first", "tie_pick", ([] : List String)) ∈ ctorReads (.agg f) := by
  obtain ⟨⟨last, rfl⟩, -⟩ := h
  cases last <;> decide +kernel

omit [Boxes.Ambient] in
theorem AggFn.TieOpen.of_leAt {f : AggFn}
    (h : t.LeAt u ("agg.first", "tie_pick", [])) (ho : f.TieOpen t) : f.TieOpen u :=
  let ⟨hf, b, hb, hn⟩ := ho
  ⟨hf, b, ProfileTable.LeAt.mem h (by simp [aggInterpreted]) hb, hn⟩

theorem Measure.AllowedP.monoOn {I : Impl} {m : Measure} (h : ∀ p ∈ m.reads, t.LeAt u p)
    {rows : Relation} {v : Value} : m.AllowedP t I rows v → m.AllowedP u I rows v :=
  fun ⟨w, ⟨s, hs, hsort, hf⟩, hw⟩ => ⟨w, ⟨s, hs,
    fun hm => NullsSortedP.monoOn (fun p hp => h p (List.mem_append_right _ (List.mem_append_right _
      (List.mem_append_left _ (by simp only [Measure.sortReads, hm, ↓reduceIte]; exact hp)))))
      (hsort hm),
    hf.imp
      (AggFn.AllowedP.monoOn fun p hp => h p (List.mem_append_right _ (List.mem_append_left _ hp)))
      (And.imp_left (MeasureExtra.monoOn fun p hp => h p (List.mem_append_right _
        (List.mem_append_left _ (List.mem_append_left _ hp)))))⟩,
    hw.imp_right (And.imp_left fun ht => ht.of_leAt (h _ (List.mem_append_right _
      (List.mem_append_left _ (List.mem_append_left _ ht.mem_ctorReads)))))⟩

theorem aggAllowedP.monoOn {I : Impl} {gs : List Expr} {ms : List Measure}
    (h : ∀ p ∈ ms.flatMap Measure.reads, t.LeAt u p) {rows out : Relation} :
    aggAllowedP t I gs ms rows out → aggAllowedP u I gs ms rows out := by
  have hm : ∀ m ∈ ms, ∀ (rows : Relation) (v : Value), m.AllowedP t I rows v → m.AllowedP u I rows v :=
    fun m hmem _ _ => Measure.AllowedP.monoOn fun p hp => h p (List.mem_flatMap.mpr ⟨m, hmem, hp⟩)
  unfold aggAllowedP
  split
  · rintro ⟨vs, rfl, hv⟩
    exact ⟨vs, rfl, Forall2.imp_mem (fun m hmem v => hm m hmem rows v) hv⟩
  · exact fun ⟨ks, hks, h'⟩ => ⟨ks, hks, h'.imp fun _ _ ⟨vs, hrow, hv⟩ =>
      ⟨vs, hrow, Forall2.imp_mem (fun m hmem v => hm m hmem _ v) hv⟩⟩

theorem WinFn.AllowedP.monoOn {f : WinFn} (h : ∀ p ∈ f.reads, t.LeAt u p) {pb : List Row} {x : Row}
    {pa : List Row} {v : Value} : f.AllowedP t pb x pa v → f.AllowedP u pb x pa v := by
  cases f with
  | agg m sort fr =>
    simp only [WinFn.AllowedP]
    split
    · refine Or.imp (Measure.AllowedP.monoOn fun p hp => h p (List.mem_append_left _ hp))
        fun ⟨hf, hb⟩ => ⟨hf, ?_⟩
      · have hp : ("win.agg", "window_sum_algo", ([] : List String)) ∈ (WinFn.agg m sort fr).reads := by
          simp only [WinFn.reads, List.mem_append]
          exact .inr (by simp only [hf, ↓reduceIte]; exact List.mem_singleton_self _)
        exact ProfileTable.LeAt.mem (h _ hp) (by simp [aggInterpreted]) hb
    · have hr : ∀ p ∈ ctorReads (.agg m.fn), t.LeAt u p := fun p hp => h p (List.mem_append_left _
        (List.mem_append_right _ (List.mem_append_left _ (List.mem_append_left _ hp))))
      exact fun ⟨w, hw, hv⟩ => ⟨w, hw.imp id (And.imp_left (MeasureExtra.monoOn hr)),
        hv.imp_right (And.imp_left fun ht => ht.of_leAt (hr _ ht.mem_ctorReads))⟩
  | _ => simp only [WinFn.AllowedP]; exact id

theorem windowRowsP.monoOn {part : List Nat} {fns : List WinFn}
    (h : ∀ p ∈ fns.flatMap WinFn.reads, t.LeAt u p) :
    ∀ {before s : List Row} {out : Relation},
      windowRowsP t part fns before s out → windowRowsP u part fns before s out
  | _, [], _, ho => ho
  | _, _ :: _, _, ⟨vs, rest, he, hv, hr⟩ =>
    ⟨vs, rest, he, Forall2.imp_mem (fun f hf _ => WinFn.AllowedP.monoOn fun p hp =>
      h p (List.mem_flatMap.mpr ⟨f, hf, hp⟩)) hv, windowRowsP.monoOn h hr⟩

omit [Boxes.Ambient] in
theorem SortedP.monoOn {keys : List SortKey} (h : ∀ p ∈ sortReads keys, t.LeAt u p)
    {out : Relation} : SortedP t keys out → SortedP u keys out := fun ⟨cmp, hc, nfs, hn, hcl, hs⟩ =>
  ⟨cmp, hc, nfs,
    Forall2.imp_mem (fun k hk _ hn => ProfileTable.LeAt.mem (h ("rel.sort", "null_order", k.nullPrefs)
      (List.mem_append_left _ (List.mem_map.mpr ⟨k, hk, rfl⟩))) (by simp [aggInterpreted]) hn) hn,
    fun k hk hck => ProfileTable.LeAt.mem (h ("rel.sort", "clustered", [])
      (List.mem_append_right _ (by
        rw [ite_eq_left_of_eq_true _ _ (eq_true (List.any_eq_true.mpr ⟨k, hk, hck⟩))]
        exact List.mem_singleton_self _))) (by simp [aggInterpreted]) (hcl k hk hck), hs⟩

/-- **`AllowedI` reads the choices only at the plan's options.** -/
theorem Rel.AllowedI.monoOn {I : Impl} {cat : Catalog} :
    ∀ {r : Rel}, (∀ p ∈ r.reads, t.LeAt u p) → ∀ {out : Relation},
      r.AllowedI t I cat out → r.AllowedI u I cat out
  | .read _, _, _, ho | .values _ _, _, _, ho => ho
  | .filter r _, h, _, ⟨i, hi, ho⟩ | .project r _, h, _, ⟨i, hi, ho⟩ =>
    ⟨i, Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_left _ hp)) hi, ho⟩
  | .distinct r, h, _, ⟨i, hi, ho⟩ =>
    ⟨i, Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_left _ hp)) hi, ho⟩
  | .emit r _, h, _, ⟨i, hi, ho⟩ | .fetch r _ _, h, _, ⟨i, hi, ho⟩
  | .unnest r _, h, _, ⟨i, hi, ho⟩ =>
    ⟨i, Rel.AllowedI.monoOn (r := r) (fun p hp => h p (by simp only [Rel.reads]; exact hp)) hi, ho⟩
  | .window r _ _ _, h, _, ⟨i, hi, s, hs, hsort, o, hp, ho⟩ =>
    ⟨i, Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_left _ hp)) hi, s, hs,
      NullsSortedP.monoOn (fun p hp => h p (List.mem_append_right _
        (List.mem_append_left _ (List.mem_append_right _ hp)))) hsort, o, hp,
      windowRowsP.monoOn (fun p hp => h p (List.mem_append_right _
        (List.mem_append_left _ (List.mem_append_left _ hp)))) ho⟩
  | .orderBy r _, h, _, ⟨i, hi, hp, hs⟩ =>
    ⟨i, Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_left _ hp)) hi, hp,
      SortedP.monoOn (fun p hp => h p (List.mem_append_right _ hp)) hs⟩
  | .cross a b, h, _, ⟨x, y, hx, hy, ho⟩ | .unionAll a b, h, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_left _ hp)) hx,
      Rel.AllowedI.monoOn (fun p hp => h p (List.mem_append_right _ hp)) hy, ho⟩
  | .join a b .inner _, h, _, ⟨x, y, hx, hy, ho⟩ | .join a b .left _, h, _, ⟨x, y, hx, hy, ho⟩
  | .semi a b _ _, h, _, ⟨x, y, hx, hy, ho⟩ =>
    ⟨x, y, Rel.AllowedI.monoOn (fun p hp => h p (by simp [Rel.reads, hp])) hx,
      Rel.AllowedI.monoOn (fun p hp => h p (by simp [Rel.reads, hp])) hy, ho⟩
  | .aggregate r _ _, h, _, ⟨i, hi, o, hp, ha⟩ =>
    ⟨i, Rel.AllowedI.monoOn (fun p hp => h p (by simp [Rel.reads, hp])) hi, o, hp,
      aggAllowedP.monoOn (fun p hp => h p (by simp [Rel.reads, hp])) ha⟩

end MonoOn

/-! ## The transfer -/

open Classical in
/-- `I` at the plan's calls, Lean's own functions elsewhere. -/
noncomputable def Impl.restrict (cs : List Ctor) (I : Impl) : Impl where
  un f v := if Ctor.un f ∈ cs then I.un f v else f.apply v
  bin f v w := if Ctor.bin f ∈ cs then I.bin f v w else f.apply v w

/-- **The option-wise transfer**: a result `t` allows for `r`, `u` allows
too, when `u`'s choices are within `t`'s at every option `r` meets. -/
theorem Rel.AllowedP_transfer {t u : ProfileTable} {cat : Catalog} {r : Rel}
    (h : ∀ p ∈ r.reads, t.LeAt u p) {out : Relation} :
    r.AllowedP t cat out → r.AllowedP u cat out := by
  rintro ⟨I, ⟨hun, hbin⟩, ho⟩
  classical
  let J := Impl.restrict r.ctors I
  have hag : Impl.AgreeOn r.ctors I J :=
    ⟨fun f hf v => by simp [J, Impl.restrict, hf], fun f hf v w => by simp [J, Impl.restrict, hf]⟩
  have hx : ∀ c ∈ r.ctors, ∀ args, CallExtra t c args → CallExtra u c args :=
    fun c hc _ ⟨o, ⟨row, hr, os, hos, ho, hi, ⟨b, hb, hn⟩⟩, hs⟩ =>
      ⟨o, ⟨row, hr, os, hos, ho, hi, ⟨b, ProfileTable.LeAt.mem (h _ (Rel.ctorReads_sub hc _ (by
        simp only [ctorReads, hr, hos, Option.getD_some, List.mem_map, List.mem_filter]
        exact ⟨o, ⟨ho, optionApplies_of_scope hs⟩, rfl⟩))) (not_mem_aggInterpreted hi) hb,
        hn⟩⟩, hs⟩
  refine ⟨J, ⟨fun f v => ?_, fun f v w => ?_⟩, ?_⟩
  · by_cases hf : Ctor.un f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hun f v).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]
  · by_cases hf : Ctor.bin f ∈ r.ctors
    · simp only [J, Impl.restrict, hf, ite_true]; exact (hbin f v w).imp_right (hx _ hf _)
    · left; simp [J, Impl.restrict, hf]
  · exact Rel.AllowedI.monoOn h ((Rel.allowedI_congr hag out).mp ho)

/-! ## Deciding it -/

/-- A decidable test of `LeAt`. Every reader takes `ProfileTable.withinB` instead: an empty
answer is within every table. -/
private def ProfileTable.leAtB (t u : ProfileTable) (p : Read) : Bool :=
  (t.allows p.1 p.2.1 p.2.2).all fun b => (u.allows p.1 p.2.1 p.2.2).any (behaviourLe p.2.1 b ·)

/-- **Does `t` refuse a read**: does it allow nothing there? It supports none of the behaviours
the read asks for (`Choice.pick`: the plan is refused), or has no row for the option. -/
def ProfileTable.refuses (t : ProfileTable) (p : Read) : Bool :=
  (t.allows p.1 p.2.1 p.2.2).isEmpty

/-- **Is `t` within `u` at a read**: does `t` answer it, with nothing `u` does not allow? The
one test the transfer check, the unreached options and the reports share (ruling 517 F). -/
def ProfileTable.withinB (t u : ProfileTable) (p : Read) : Bool := !t.refuses p && t.leAtB u p

omit [Boxes.Ambient] in
theorem ProfileTable.leAt_of_withinB {t u : ProfileTable} {p : Read}
    (h : t.withinB u p = true) : t.LeAt u p := fun b hb => by
  simp only [withinB, leAtB, Bool.and_eq_true, List.all_eq_true, List.any_eq_true] at h
  exact h.2 b hb

omit [Boxes.Ambient] in
/-- A table is within itself wherever it answers. -/
theorem ProfileTable.withinB_self {t : ProfileTable} {p : Read} (h : t.refuses p = false) :
    t.withinB t p = true := by
  simp only [withinB, h, Bool.not_false, Bool.true_and, leAtB, List.all_eq_true, List.any_eq_true]
  exact fun b hb => ⟨b, hb, by simp [behaviourLe]⟩

omit [Boxes.Ambient] in
/-- `withinB` reads only what the two tables allow. -/
theorem ProfileTable.withinB_congr {t t' u : ProfileTable} {p : Read}
    (h : t.allows p.1 p.2.1 p.2.2 = t'.allows p.1 p.2.1 p.2.2) :
    t.withinB u p = t'.withinB u p := by
  simp only [withinB, refuses, leAtB, h]

/-! ## Where a table says more than `AllowedI` reads (ruling 289 N2) -/

/-- The relational options a plan can read, by group: a sort's, a join's
(its keys' among them) and a window sum's. A sort key's order is not among them
(`sortKeyOptions`): `AllowedI` has no read of it to be judged by. -/
def relationalReads : List (String × String) :=
  (sortReads [{ col := 0, clustered := true }] ++ joinReads).map (fun p => (p.1, p.2.1)) ++
    [("win.agg", "window_sum_algo")]

/-- Does `t`'s `window_sum_algo` say more than `AllowedI` reads? A frame's sum
takes `sum_order`'s choice (`WinFn.AllowedP`), and `SLIDING` any value
(`SlidingSum`); `TREE` and `RUNNING_ADD` are sums in some order, which
`sum_order` covers only where it allows `ANY` (`FloatSums`). -/
def ProfileTable.windowSumsOpen (t : ProfileTable) : Bool :=
  !((t.allows "win.agg" "window_sum_algo" []).all (fun b => b == "RECOMPUTE" || b == "SLIDING") ||
    (t.allows "agg.fsum" "sum_order" []).contains "ANY")

/-- **The relational options at which `t` allows a behaviour `Rel.AllowedI`
does not model**: those off `relInterpreted` where `t` is not within the
reference, and `window_sum_algo` where `windowSumsOpen`. Where this is empty,
`AllowedI t` reads every relational choice of `t` it meets. Each engine entry
states its list (`EngineEntry.modelled`). -/
def ProfileTable.unmodelled (t : ProfileTable) : List (String × String) :=
  (relationalReads.filter fun (g, o) =>
    !relInterpreted.contains (g, o) && !t.withinB Profile.reference.table (g, o, [])) ++
  if t.windowSumsOpen then [("win.agg", "window_sum_algo")] else []

/-- The transfer check for `r`, from the profile `t` to `u`: at each option `r` reads, `u`
answers, with nothing `t` does not allow (`ProfileTable.withinB`). -/
def transferB (r : Rel) (t u : ProfileTable) : Bool := r.reads.all (u.withinB t ·)

omit [Boxes.Ambient] in
theorem leAt_of_transferB {r : Rel} {t u : ProfileTable} (h : transferB r t u = true) :
    ∀ p ∈ r.reads, u.LeAt t p := fun p hp =>
  ProfileTable.leAt_of_withinB (List.all_eq_true.mp h p hp)

/-- **What `transferB` says**: whatever holds of every result `t` allows for
`r` holds of every result `u` allows. -/
theorem Rel.transfer_of_transferB {r : Rel} {t u : ProfileTable} (h : transferB r t u = true)
    {cat : Catalog} {out : Relation} (ho : r.AllowedP u cat out) : r.AllowedP t cat out :=
  Rel.AllowedP_transfer (leAt_of_transferB h) ho

/-! ## Functions an engine lacks -/

/-- The aggregates of a plan. -/
def Rel.aggFns : Rel → List AggFn
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _
  | .distinct r | .unnest r _ => r.aggFns
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.aggFns ++ b.aggFns
  | .aggregate r _ ms => r.aggFns ++ ms.map (·.fn)

/-- The calls of a plan's window measures, which `Rel.ctors` and `Rel.aggFns` leave out. -/
def Rel.windowCtors : Rel → List Ctor
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .aggregate r _ _ => r.windowCtors
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ => a.windowCtors ++ b.windowCtors
  | .window r _ _ fns => r.windowCtors ++ (WinFn.aggs fns).flatMap fun m => .agg m.fn :: m.ctors

/-- Every function a plan calls, those of grouped and window measures included: the calls whose
options `Rel.reads` gives. -/
def Rel.calls (r : Rel) : List Ctor := r.ctors ++ r.aggFns.map Ctor.agg ++ r.windowCtors

/-- The Substrait names of the functions a plan calls, a window's aggregates among them. A
window function that is no aggregate (`ROW_NUMBER`, `LAG`) has no row of its own. -/
def Rel.functions (r : Rel) : List String :=
  (r.calls.filterMap rowOf |>.map (·.name)).eraseDups

/-- The functions of `fns` that `e` has no expression for, with the facts. -/
def EngineProfile.missingIn (e : EngineProfile) (fns : List String) : List (String × List String) :=
  fns.filterMap fun f => (e.missing.lookup f).map (f, ·)

/-! ## The report, for Python

The reports over the profiles (`Rel.dependenciesJson`, `transferJson`) are
with the engines' tables, in `SubstraitLean/EngineTables.lean`. -/

/-- What `t` allows at `group` (`none`: the row without a group) and `option`. -/
def ProfileTable.allowsAt (t : ProfileTable) (group : Option String) (option : String)
    (ps : List Behaviour) : List Behaviour :=
  match group with
  | some g => t.allows g option ps
  | none => match t.dflt? option, OptionSpec.find? option with
    | some c, some o => c.allows o.core ps
    | _, _ => []

def ObsTable.factsAt (obs : ObsTable) (group : Option String) (option : String) : List String :=
  let row := match group with
    | some g => obs.row? g option
    | none => (obs.find? fun (x : Option String × String × ObsRow) =>
        x.1.isNone && x.2.1 == option).map fun (x : Option String × String × ObsRow) => x.2.2
  match row with
  | some { evidence := .tested ids _, .. } | some { evidence := .proved _ ids, .. } => ids
  | some { evidence := .probed ids _, .. } => ids
  | _ => []

/-- One group and option a contract's transformation meets: the reference's
behaviours its reads there use, and whether every read states its preference
(a key's `NULLS FIRST`): an engine that gives a stated preference as stated
needs no shim there. -/
structure Dep where
  group : String
  option : String
  behaviours : List Behaviour
  stated : Bool

/-- The dependencies of `reads`, one per group and option. -/
def deps (reads : List Read) : List Dep :=
  (reads.map fun (g, o, _) => (g, o)).eraseDups.map fun (g, o) =>
    let here := reads.filter fun (g', o', _) => g' == g && o' == o
    { group := g, option := o, stated := here.all fun (_, _, ps) => !ps.isEmpty
      behaviours := (here.flatMap fun (_, _, ps) => Profile.reference.table.allows g o ps).eraseDups }

open Lean (Json toJson) in
def Dep.json (d : Dep) : Json :=
  Json.mkObj [("group", toJson d.group), ("option", toJson d.option),
    ("behaviours", toJson d.behaviours), ("stated", toJson d.stated)]

open Lean (Json toJson) in
/-- The dependency report of a contract's transformation: one row per group
and option it meets, with the reference's behaviours there (`deps`). -/
def readsJson (reads : List Read) : Json := Json.arr ((deps reads).map Dep.json).toArray

end Substrait
