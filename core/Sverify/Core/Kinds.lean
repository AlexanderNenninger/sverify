import Sverify.Core.Rel

/-!
# Kinds: a decidable kind checker and its soundness

`Rel.inferKinds` infers each column's `Kind` from the tables' declared
kinds and refuses a plan whose functions do not fit their arguments
(`ftoi` of a timestamp, `+` of a double). `checkPlan` runs it beside
`checkWF`, so the parser is no longer trusted for typing:
`Rel.kinds_sound` proves that a well-kinded plan evaluates to values of the
inferred kinds.

Each kind has its constructor (#923), so `Value.hasKind` reads a value's kind
from its constructor: NULL has every kind, and `Kind.other` (a column whose
kind the plan does not say) has every value. A timestamp with a time zone is
a `ts` as one without is.

Integer literals carry `KT.num`, accepted wherever a numeric kind is: the
function then gives NULL for a value of the wrong kind, which has every
kind, so the theorem does not need the arguments' kinds to be exact.
-/

namespace Substrait
variable [Boxes.Ambient]

mutual
/-- Does `v` have kind `k`? NULL has every kind; a decimal's scale is part
of its kind. -/
def Value.hasKind : Kind → Value → Bool
  | _, .null => true
  | .other, _ | .opaque, _ => true
  | .bool, .bool _ | .str, .str _ | .int, .int _ | .float, .float _ | .date, .date _
  | .time, .ts _ | .timeTz, .ts _ | .timeNs, .ts _ | .timeTzNs, .ts _ | .tod, .tod _ => true
  | .dec _ s, .dec t _ => decide (s = t)
  | .list k, .list vs => Value.allHaveKind k vs
  | .struct ks, .struct vs => Value.fieldsHaveKinds ks vs
  | _, _ => false

def Value.allHaveKind (k : Kind) : List Value → Bool
  | [] => true
  | v :: vs => Value.hasKind k v && Value.allHaveKind k vs

def Value.fieldsHaveKinds : List Kind → List Value → Bool
  | [], [] => true
  | k :: ks, v :: vs => Value.hasKind k v && Value.fieldsHaveKinds ks vs
  | _, _ => false
end

omit [Boxes.Ambient] in
@[simp] theorem Value.hasKind_null (k : Kind) : Value.null.hasKind k = true := by
  cases k <;> rfl

omit [Boxes.Ambient] in
@[simp] theorem Value.hasKind_other (v : Value) : v.hasKind .other = true := by
  cases v <;> rfl

omit [Boxes.Ambient] in
theorem Value.allHaveKind_iff {k : Kind} :
    ∀ {vs : List Value}, Value.allHaveKind k vs = true ↔ ∀ v ∈ vs, v.hasKind k = true
  | [] => by simp [Value.allHaveKind]
  | v :: vs => by simp [Value.allHaveKind, Value.allHaveKind_iff (vs := vs)]

omit [Boxes.Ambient] in
theorem Value.hasKind_list {k : Kind} {vs : List Value} :
    (Value.list vs).hasKind (.list k) = true ↔ ∀ v ∈ vs, v.hasKind k = true := by
  rw [← Value.allHaveKind_iff]; rfl

omit [Boxes.Ambient] in
theorem Value.fieldsHaveKinds_getD :
    ∀ {ks : List Kind} {vs : List Value}, Value.fieldsHaveKinds ks vs = true →
      ∀ i, (vs.getD i .null).hasKind (ks.getD i .other) = true
  | [], [], _, i => by simp
  | k :: ks, v :: vs, h, i => by
    simp only [Value.fieldsHaveKinds, Bool.and_eq_true] at h
    cases i with
    | zero => simpa using h.1
    | succ i => simpa using Value.fieldsHaveKinds_getD h.2 i
  | [], _ :: _, h, _ | _ :: _, [], h, _ => by simp [Value.fieldsHaveKinds] at h

/-! ## Kinds of expressions -/

/-- An expression's kind: a `Kind`, or `num`, an integer literal of no
stated kind. -/
inductive KT where
  | kind (k : Kind)
  | num
  deriving DecidableEq, Repr

/-- The kind a column of this expression gets. -/
def KT.toKind : KT → Kind
  | .kind k => k
  | .num => .int

/-- Does `v` have the kind? -/
def KT.has (t : KT) (v : Value) : Bool := v.hasKind t.toKind

/-- Two branches' kind: their own if equal, else unknown. -/
def KT.join (a b : KT) : KT := if a = b then a else .kind .other

/-- Is `t` accepted where `p` describes the numeric kinds taken? A literal
integer and an unknown kind are. -/
def KT.okI (p : Kind → Bool) : KT → Bool
  | .num | .kind .other => true
  | .kind k => p k

/-- Is `t` the kind `want` (a string, a boolean, a list), or unknown? -/
def KT.okK (want : Kind) : KT → Bool
  | .kind .other => true
  | .kind k => decide (k = want)
  | .num => false

/-- Is `t` a list's kind, or unknown? -/
def KT.okList : KT → Bool
  | .kind (.list _) | .kind .other => true
  | _ => false

def Kind.isInt : Kind → Bool
  | .int => true
  | _ => false

def Kind.isFloat : Kind → Bool
  | .float => true
  | _ => false

def Kind.isDate : Kind → Bool
  | .date => true
  | _ => false

def Kind.isTimeOrTod : Kind → Bool
  | .time | .timeTz | .tod => true
  | _ => false

def Kind.isIntOrDec : Kind → Bool
  | .int | .dec _ _ => true
  | _ => false

def Kind.isTime : Kind → Bool
  | .time | .timeTz => true
  | _ => false

/-- The integer arithmetic `wrap` and `fit` apply to: everything numeric but
doubles. -/
def Kind.isExactNum : Kind → Bool
  | .int | .time | .date | .tod | .timeTz | .dec _ _ => true
  | _ => false

/-- What `f` gives for an argument of kind `t`, if it takes it. -/
def UnFn.kindOf (f : UnFn) (t : KT) : Option KT :=
  let need (c : Bool) (out : KT) : Option KT := if c then some out else none
  match f with
  | .not => need (t.okK .bool) (.kind .bool)
  | .isNull | .isNum _ => some (.kind .bool)
  | .neg => need (t.okI Kind.isInt) (.kind .int)
  | .itof => need (t.okI Kind.isInt) (.kind .float)
  | .fneg | .ffloor | .fceil | .fround | .froundEven | .froundTo _ | .fmath _ =>
    need (t.okI Kind.isFloat) (.kind .float)
  | .ftoi | .ftoiOrNull => need (t.okI Kind.isFloat) (.kind .int)
  | .narrow _ | .narrowOrNull _ => need (t.okI Kind.isInt) (.kind .int)
  | .wrap _ | .fit _ _ => need (t.okI Kind.isExactNum) t
  | .widen => need (t.okI Kind.isFloat) t
  -- Exactly the kind it converts: an unknown kind stays unknown, since the value is returned as
  -- it is.
  | .atUtc true => match t with
    | .kind .time => some (.kind .timeTz)
    | .kind .other => some (.kind .other)
    | _ => none
  | .atUtc false => match t with
    | .kind .timeTz => some (.kind .time)
    | .kind .other => some (.kind .other)
    | _ => none
  | .itos => need (t.okI Kind.isInt) (.kind .str)
  | .dtext | .dtextFull => need (t.okI Kind.isIntOrDec) (.kind .str)
  | .dwiden => need (t.okI Kind.isIntOrDec) t
  | .upper | .lower | .reverse | .replace _ _ | .regexExtract _ _ | .regexReplace _ _ _
  | .md5 | .sha256 => need (t.okK .str) (.kind .str)
  | .length | .ascii | .regexMatch _ => need (t.okK .str) (.kind .int)
  | .datePart _ => need (t.okI Kind.isTimeOrTod) (.kind .int)
  | .dateTrunc _ => need (t.okI Kind.isTimeOrTod) t
  | .toDate => need (t.okI Kind.isTime) (.kind .date)
  | .dayPart _ => need (t.okI Kind.isDate) (.kind .int)
  | .dayTrunc _ | .addMonths _ false => need (t.okI Kind.isDate) (.kind .date)
  | .addMonths _ true | .bucket _ _ => need (t.okI Kind.isTime) (.kind .time)
  -- A time of day plus an interval wraps around midnight through `timeOfDay`.
  | .timeOfDay => need (t.okI Kind.isTimeOrTod) (.kind .tod)
  | .asTime => need (t.okI Kind.isInt) (.kind .time)
  | .dateTime => need (t.okI Kind.isDate) (.kind .time)
  | .epochUs => need (t.okI Kind.isTime) (.kind .int)
  | .strftime _ => need (t.okI Kind.isTime) (.kind .str)
  | .decimal p s | .dkind p s => need (t.okI Kind.isIntOrDec) (.kind (.dec p s))
  | .dround _ | .dtrunc _ => need (t.okI Kind.isIntOrDec) (.kind .int)
  | .ftod _ _ => need (t.okI Kind.isFloat) (.kind .int)
  | .dtof _ => need (t.okI Kind.isIntOrDec) (.kind .float)
  | .structField i => match t with
    | .kind (.struct ks) => some (.kind (ks.getD i .other))
    | .kind .other => some (.kind .other)
    | _ => none
  | .listElement _ => match t with
    | .kind (.list k) => some (.kind k)
    | .kind .other => some (.kind .other)
    | _ => none
  | .cardinality => match t with
    | .kind (.list _) | .kind .other => some (.kind .int)
    | _ => none
  | .raise _ | .bbox _ => some (.kind .other)
  -- D52: a source mark is the identity.
  | .approx _ => some t
  | .flatten => match t with
    | .kind (.list (.list k)) => some (.kind (.list k))
    | .kind (.list .other) | .kind .other => some (.kind (.list .other))
    | _ => none

/-- `+`'s result kind: an interval (an integer) moves a timestamp, a date or
a time of day. -/
def Kind.addK : Kind → Kind → Option Kind
  | .other, _ | _, .other => some .other
  | .int, .int => some .int
  | .time, .int | .int, .time => some .time
  | .timeTz, .int | .int, .timeTz => some .timeTz
  | .tod, .int | .int, .tod => some .tod
  | .date, .int | .int, .date => some .date
  | _, _ => none

/-- `-`'s result kind: as `+`, and two timestamps, dates or times of day
differ by an integer. -/
def Kind.subK : Kind → Kind → Option Kind
  | .other, _ | _, .other => some .other
  | .int, .int => some .int
  | .time, .int => some .time
  | .timeTz, .int => some .timeTz
  | .tod, .int => some .tod
  | .date, .int => some .date
  | .time, .time | .timeTz, .timeTz
  | .tod, .tod | .date, .date => some .int
  | _, _ => none

/-- `×`'s and `%`'s result kinds: integers, and a time of day modulo a day. -/
def Kind.mulK : Kind → Kind → Option Kind
  | .other, _ | _, .other => some .other
  | .int, .int => some .int
  | _, _ => none

def Kind.modK : Kind → Kind → Option Kind
  | .other, _ | _, .other => some .other
  | .int, .int => some .int
  | .tod, .int => some .tod
  | _, _ => none

/-- Can values of kinds `a` and `b` be compared (`Value.numPair`)? One kind,
decimals of one scale; an unknown kind may be anything (#923). The parser
brings decimal comparisons to one scale (`UnFn.dkind`), so a plan that
compares two scales without it is refused here, not NULL at run time. -/
def Kind.comparable : Kind → Kind → Bool
  | .other, _ | _, .other => true
  | .dec _ s, .dec _ t => s == t
  | .list a, .list b => Kind.comparable a b
  | .struct as, .struct bs => as.length == bs.length && compList as bs
  | a, b => a == b
where
  compList : List Kind → List Kind → Bool
    | a :: as, b :: bs => Kind.comparable a b && compList as bs
    | _, _ => true

/-- What `f` gives for arguments of kinds `a` and `b`, if it takes them. -/
def BinFn.kindOf (f : BinFn) (a b : KT) : Option KT :=
  let need (c : Bool) (out : KT) : Option KT := if c then some out else none
  let num (p : Kind → Bool) := a.okI p && b.okI p
  match f with
  | .add => (Kind.addK a.toKind b.toKind).map .kind
  | .sub => (Kind.subK a.toKind b.toKind).map .kind
  | .mul => (Kind.mulK a.toKind b.toKind).map .kind
  | .imod => (Kind.modK a.toKind b.toKind).map .kind
  | .eq | .lt => need (Kind.comparable a.toKind b.toKind) (.kind .bool)
  | .and | .or => need (a.okK .bool && b.okK .bool) (.kind .bool)
  | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fmod | .fpow | .fatan2 | .flogb =>
    need (num Kind.isFloat) (.kind .float)
  | .idiv | .ipow | .bit _ => need (num Kind.isInt) (.kind .int)
  | .concat | .trim _ _ => need (a.okK .str && b.okK .str) (.kind .str)
  | .strpos | .levenshtein => need (a.okK .str && b.okK .str) (.kind .int)
  | .startsWith | .endsWith | .like | .ilike => need (a.okK .str && b.okK .str) (.kind .bool)
  | .splitFirst => need (a.okK .str && b.okK .str) (.kind .str)
  | .substr _ _ | .strRepeat => need (a.okK .str && b.okI Kind.isInt) (.kind .str)
  | .dateAdd => need (a.okI Kind.isDate && b.okI Kind.isInt) (.kind .date)
  | .dateDiff => need (num Kind.isDate) (.kind .int)
  | .dadd | .dsub | .dmul | .ddiv | .dmod => need (num Kind.isIntOrDec) (.kind .int)
  | .pair => some (.kind (.list .other))
  | .greatest | .least => some (a.join b)
  | .bbox2 _ => some (.kind .other)
  | .listFn .contains => need a.okList (.kind .bool)
  | .listFn .position => need a.okList (.kind .int)
  | .listFn .prepend | .listFn .concat => some (.kind (.list .other))

/-- The kind of a literal: an integer has none of its own (`KT.num`). -/
def Value.kt : Value → KT
  | .int _ => .num
  | .float _ => .kind .float
  | .date _ => .kind .date
  | .ts _ => .kind .time
  | .tod _ => .kind .tod
  | .dec s _ => .kind (.dec 38 s)
  | .bool _ => .kind .bool
  | .str _ => .kind .str
  | .null | .list _ | .struct _ => .kind .other

/-- The element kind of a list's kind. -/
def KT.elem? : KT → Option Kind
  | .kind (.list k) => some k
  | .kind .other => some .other
  | _ => none

/-- What a higher-order function gives for a list of kind `tl` and a body
of kind `tb`. -/
def HoFn.kindOf (f : HoFn) (tl tb : KT) : Option KT :=
  match f with
  | .anyMatch | .allMatch => if tb.okK .bool then some (.kind .bool) else none
  | .transform => some (.kind (.list tb.toKind))
  | .filter => some tl

/-- The kind of `e` over columns of kinds `env`, if it is well-kinded. A
lambda's body is typed under its element's kind in front of `env` (D28). -/
def Expr.kindT (env : List Kind) : Expr → Option KT
  | .lit v => some v.kt
  | .field i => env[i]?.map .kind
  | .un f a => (a.kindT env).bind f.kindOf
  | .bin f a b => (a.kindT env).bind fun ta => (b.kindT env).bind fun tb => f.kindOf ta tb
  | .ifThen c t e =>
    (c.kindT env).bind fun _ => (t.kindT env).bind fun tt => (e.kindT env).map tt.join
  | .hof f l b =>
    (l.kindT env).bind fun tl => tl.elem?.bind fun elem =>
      (b.kindT (elem :: env)).bind fun tb => f.kindOf tl tb

/-- A row has the kinds `ks`: every column's value has its kind (columns
past `ks` have any kind). -/
def Row.HasKinds (ks : List Kind) (row : Row) : Prop :=
  ∀ i, (row.getD i .null).hasKind (ks.getD i .other) = true

/-! ### Soundness of the function table -/

omit [Boxes.Ambient] in
theorem KT.has_join_left {a b : KT} {v : Value} (h : a.has v = true) : (a.join b).has v = true := by
  unfold KT.join; split
  · exact h
  · simp [KT.has, KT.toKind]

omit [Boxes.Ambient] in
theorem KT.has_join_right {a b : KT} {v : Value} (h : b.has v = true) : (a.join b).has v = true := by
  unfold KT.join; split
  · rename_i hab; subst hab; exact h
  · simp [KT.has, KT.toKind]

/-- What `UnFn.apply` gives, by the function alone, for those whose result
has one kind; `other` for the rest. -/
def UnFn.out : UnFn → Kind
  | .not | .isNull | .isNum _ => .bool
  | .itos | .dtext | .dtextFull | .upper | .lower | .reverse | .replace _ _ | .regexExtract _ _ | .regexReplace _ _ _
  | .md5 | .sha256 | .strftime _ => .str
  | .neg | .ftoi | .ftoiOrNull | .narrow _ | .narrowOrNull _ | .length | .ascii | .regexMatch _
  | .datePart _ | .dayPart _ | .epochUs | .dround _ | .dtrunc _ | .ftod _ _ | .cardinality => .int
  | .itof | .fneg | .ffloor | .fceil | .fround | .froundEven | .froundTo _ | .fmath _ | .dtof _ => .float
  | .toDate | .dayTrunc _ | .addMonths _ false => .date
  | .addMonths _ true | .bucket _ _ | .asTime | .dateTime => .time
  | .timeOfDay => .tod
  | .decimal p s | .dkind p s => .dec p s
  | .wrap _ | .widen | .dwiden | .atUtc _ | .fit _ _ | .dateTrunc _ | .structField _ | .listElement _
  | .flatten | .raise _ | .bbox _ | .approx _ => .other

theorem UnFn.apply_out (f : UnFn) (v : Value) : (f.apply v).hasKind f.out = true := by
  cases f
  case addMonths m t => cases t <;> cases v <;> simp [UnFn.apply, UnFn.out, Value.hasKind]
  all_goals cases v <;> simp only [UnFn.apply, UnFn.out, Value.unscaled?] <;>
    (try split) <;> (try split) <;> (try simp [Value.hasKind])

omit [Boxes.Ambient] in
/-- A kind that has one value of a constructor has all its values. -/
theorem KT.has_int {t : KT} {i : Int} (h : t.has (.int i) = true) (j : Int) : t.has (.int j) = true := by
  match t with
  | .num => rfl
  | .kind k => cases k <;> simp_all [KT.has, KT.toKind, Value.hasKind]

omit [Boxes.Ambient] in
theorem KT.has_ts {t : KT} {i : Int} (h : t.has (.ts i) = true) (j : Int) : t.has (.ts j) = true := by
  match t with
  | .num => simp [KT.has, KT.toKind, Value.hasKind] at h
  | .kind k => cases k <;> simp_all [KT.has, KT.toKind, Value.hasKind]

omit [Boxes.Ambient] in
theorem KT.has_tod {t : KT} {i : Int} (h : t.has (.tod i) = true) (j : Int) : t.has (.tod j) = true := by
  match t with
  | .num => simp [KT.has, KT.toKind, Value.hasKind] at h
  | .kind k => cases k <;> simp_all [KT.has, KT.toKind, Value.hasKind]

omit [Boxes.Ambient] in
theorem Value.getD_hasKind {k : Kind} {vs : List Value} (h : ∀ v ∈ vs, v.hasKind k = true)
    (n : Nat) : (vs.getD n .null).hasKind k = true := by
  rw [List.getD_eq_getElem?_getD]
  cases hg : vs[n]? with
  | none => simp
  | some w => exact h w (List.mem_of_getElem? hg)

omit [Boxes.Ambient] in
theorem Value.listElement_hasKind {k : Kind} {vs : List Value} (h : ∀ v ∈ vs, v.hasKind k = true)
    (off : Int) : (Value.listElement off vs).hasKind k = true := by
  unfold Value.listElement
  dsimp only
  split <;> split <;> first | exact Value.getD_hasKind h _ | simp

theorem UnFn.kindOf_sound {f : UnFn} {t t' : KT} {v : Value} (h : f.kindOf t = some t')
    (hv : t.has v = true) : t'.has (f.apply v) = true := by
  have hout := f.apply_out v
  cases f
  case addMonths m b =>
    cases b <;> simp only [UnFn.kindOf, UnFn.out, Option.ite_none_right_eq_some,
      Option.some.injEq] at h hout <;> (obtain ⟨_, rfl⟩ := h; exact hout)
  case atUtc b =>
    cases t with
    | num => cases b <;> simp [UnFn.kindOf] at h
    | kind k =>
      cases b <;> cases k <;> simp only [UnFn.kindOf] at h <;>
        first
          | (exfalso; simp at h; done)
          | (cases h; cases v <;> simp_all [UnFn.apply, KT.has, KT.toKind, Value.hasKind])
  case approx k =>
    simp only [UnFn.kindOf, Option.some.injEq] at h; subst h; simpa [UnFn.apply] using hv
  all_goals simp only [UnFn.kindOf, UnFn.out, Option.ite_none_right_eq_some, Option.some.injEq] at h hout
  all_goals first
    | (obtain ⟨_, rfl⟩ := h; exact hout)
    | (subst h; first | exact hout | (simp [KT.has, KT.toKind]; done))
    | skip
  case wrap | widen | dwiden => obtain ⟨_, rfl⟩ := h; exact hv
  case fit =>
    obtain ⟨_, rfl⟩ := h
    cases v <;> simp only [UnFn.apply] <;> first | exact hv | exact KT.has_int hv _
  case dateTrunc =>
    obtain ⟨_, rfl⟩ := h
    cases v <;> simp only [UnFn.apply] <;>
      first | exact KT.has_ts hv _ | exact KT.has_tod hv _ | simp [KT.has]
  case structField i =>
    split at h <;> simp only [Option.some.injEq, reduceCtorEq] at h <;> subst h
    · match v, hv with
      | .struct vs, hv => exact Value.fieldsHaveKinds_getD hv i
      | .null, _ => simp [UnFn.apply, KT.has]
      | .int _, hv | .float _, hv | .date _, hv | .ts _, hv | .tod _, hv | .dec _ _, hv
      | .bool _, hv | .str _, hv | .list _, hv =>
        simp [KT.has, KT.toKind, Value.hasKind] at hv
    · simp [KT.has, KT.toKind]
  case listElement off =>
    split at h <;> simp only [Option.some.injEq, reduceCtorEq] at h <;> subst h
    · match v, hv with
      | .list vs, hv => exact Value.listElement_hasKind (Value.hasKind_list.mp hv) off
      | .null, _ => simp [UnFn.apply, KT.has]
      | .int _, hv | .float _, hv | .date _, hv | .ts _, hv | .tod _, hv | .dec _ _, hv
      | .bool _, hv | .str _, hv | .struct _, hv =>
        simp [KT.has, KT.toKind, Value.hasKind] at hv
    · simp [KT.has, KT.toKind]
  case flatten =>
    split at h <;> simp only [Option.some.injEq, reduceCtorEq] at h <;> subst h
    · match v, hv with
      | .list vs, hv =>
        simp only [UnFn.apply, Value.flatten, KT.has, KT.toKind]
        refine Value.hasKind_list.mpr fun w hw => ?_
        obtain ⟨u, hu, hw⟩ := List.mem_flatMap.mp hw
        have := Value.hasKind_list.mp hv u hu
        match u, this, hw with
        | .list ws, hws, hw => exact Value.hasKind_list.mp hws w hw
      | .null, _ => simp [UnFn.apply, Value.flatten, KT.has]
      | .int _, hv | .float _, hv | .date _, hv | .ts _, hv | .tod _, hv | .dec _ _, hv
      | .bool _, hv | .str _, hv | .struct _, hv =>
        simp [KT.has, KT.toKind, Value.hasKind] at hv
    all_goals
      cases v <;> simp [UnFn.apply, Value.flatten, KT.has, KT.toKind, Value.hasKind_list]
  case cardinality =>
    split at h <;> simp only [Option.some.injEq, reduceCtorEq] at h <;> subst h <;> exact hout

/-- What `BinFn.apply` gives, by the function alone, for those whose result
has one kind; `other` for the rest. -/
def BinFn.out : BinFn → Kind
  | .eq | .lt | .and | .or | .startsWith | .endsWith | .like | .ilike | .listFn .contains => .bool
  | .concat | .substr _ _ | .trim _ _ | .strRepeat | .splitFirst => .str
  | .fadd | .fsub | .fmul | .fdiv | .fdivIeee | .fmod | .fpow | .fatan2 | .flogb => .float
  | .strpos | .levenshtein | .idiv | .ipow | .bit _ | .dateDiff | .dadd | .dsub | .dmul | .ddiv
  | .dmod | .listFn .position => .int
  | .dateAdd => .date
  | .add | .sub | .mul | .imod | .pair | .greatest | .least | .bbox2 _ | .listFn .prepend
  | .listFn .concat => .other

omit [Boxes.Ambient] in
theorem and3_hasKind (a b : Value) : (and3 a b).hasKind .bool = true := by
  unfold and3; split <;> rfl

omit [Boxes.Ambient] in
theorem or3_hasKind (a b : Value) : (or3 a b).hasKind .bool = true := by
  unfold or3; split <;> rfl

set_option maxHeartbeats 1000000 in
theorem BinFn.apply_out (f : BinFn) (a b : Value) : (f.apply a b).hasKind f.out = true := by
  cases f
  case and => exact and3_hasKind a b
  case or => exact or3_hasKind a b
  case listFn op =>
    cases op <;> simp only [BinFn.apply, BinFn.out, ListOp.apply] <;> (try exact Value.hasKind_other _)
    · unfold Value.listContains; split <;> (try split) <;> rfl
    · unfold Value.listPosition; split <;> (try split) <;> rfl
  case lt =>
    cases a <;> cases b <;> simp only [BinFn.apply, BinFn.out, Value.numPair] <;>
      (try split) <;> (try simp [Value.hasKind]) <;>
      (generalize Value.listLt3 _ _ = r; rcases r with _ | _ | _ <;> rfl)
  case eq =>
    cases a <;> cases b <;> simp only [BinFn.apply, BinFn.out, Value.numPair] <;>
      (try split) <;> simp [Value.hasKind]
  all_goals simp only [BinFn.out]
  all_goals first
    | exact Value.hasKind_other _
    | (cases a <;> cases b <;> simp only [BinFn.apply, Value.unscaled?] <;>
        (try split) <;> (try split) <;> rfl)

/-- A value of a scalar integer kind, from its integer. -/
def Kind.mk : Kind → Int → Value
  | .int, i => .int i
  | .date, i => .date i
  | .tod, i => .tod i
  | .time, i | .timeTz, i => .ts i
  | _, _ => .null

omit [Boxes.Ambient] in
/-- A value of a scalar integer kind is NULL or that kind's constructor. -/
theorem Value.inv_scalar {k : Kind} (hk : k = .int ∨ k = .date ∨ k = .tod ∨ k = .time ∨ k = .timeTz)
    {a : Value} (h : a.hasKind k = true) : a = .null ∨ ∃ i, a = k.mk i := by
  rcases hk with rfl | rfl | rfl | rfl | rfl <;> cases a <;> simp_all [Value.hasKind, Kind.mk]

/-- The arithmetic tables are sound: two values of the arguments' kinds give
a value of the result's. -/
theorem BinFn.arith_sound {f : BinFn} {K : Kind → Kind → Option Kind}
    (hf : (f = .add ∧ K = Kind.addK) ∨ (f = .sub ∧ K = Kind.subK) ∨ (f = .mul ∧ K = Kind.mulK) ∨
      (f = .imod ∧ K = Kind.modK))
    {ka kb k : Kind} (h : K ka kb = some k) {a b : Value} (ha : a.hasKind ka = true)
    (hb : b.hasKind kb = true) : (f.apply a b).hasKind k = true := by
  rcases hf with ⟨rfl, rfl⟩ | ⟨rfl, rfl⟩ | ⟨rfl, rfl⟩ | ⟨rfl, rfl⟩ <;>
  · first
      | (unfold Kind.addK at h)
      | (unfold Kind.subK at h)
      | (unfold Kind.mulK at h)
      | (unfold Kind.modK at h)
    split at h <;> simp only [Option.some.injEq, reduceCtorEq] at h <;> subst h
    all_goals first
      | exact Value.hasKind_other _
      | skip
    all_goals
      rcases Value.inv_scalar (by simp) ha with rfl | ⟨x, rfl⟩ <;>
      rcases Value.inv_scalar (by simp) hb with rfl | ⟨y, rfl⟩ <;>
      simp [BinFn.apply, Value.hasKind, Kind.mk] <;> split <;> simp [Value.hasKind]

theorem BinFn.kindOf_sound {f : BinFn} {ta tb t' : KT} {a b : Value} (h : f.kindOf ta tb = some t')
    (ha : ta.has a = true) (hb : tb.has b = true) : t'.has (f.apply a b) = true := by
  have hout := f.apply_out a b
  cases f
  case add | sub | mul | imod =>
    simp only [BinFn.kindOf, Option.map_eq_some_iff] at h
    obtain ⟨k, hk, rfl⟩ := h
    exact BinFn.arith_sound (by simp) hk ha hb
  case listFn op =>
    cases op <;> simp only [BinFn.kindOf, BinFn.out, Option.some.injEq,
      Option.ite_none_right_eq_some] at h hout
    · subst h
      show (BinFn.apply _ a b).hasKind (.list .other) = true
      simp only [BinFn.apply, ListOp.apply]
      cases b <;> simp [Value.listPrepend, Value.hasKind_list]
    · subst h
      show (BinFn.apply _ a b).hasKind (.list .other) = true
      simp only [BinFn.apply, ListOp.apply]
      cases a <;> cases b <;> simp [Value.listConcat, Value.hasKind_list]
    · obtain ⟨_, rfl⟩ := h; exact hout
    · obtain ⟨_, rfl⟩ := h; exact hout
  all_goals simp only [BinFn.kindOf, BinFn.out, Option.ite_none_right_eq_some, Option.some.injEq,
    Bool.and_eq_true] at h hout
  all_goals first
    | (obtain ⟨_, rfl⟩ := h; exact hout)
    | (subst h; first | exact hout | (simp [KT.has, KT.toKind]; done))
    | skip
  case pair =>
    subst h
    show (BinFn.apply .pair a b).hasKind (.list .other) = true
    cases a <;> cases b <;> simp [BinFn.apply, Value.hasKind_list]
  case greatest | least =>
    subst_vars
    simp only [BinFn.apply]
    rcases Value.pick_mem (better := _) a b with he | he <;> rw [he]
    · exact KT.has_join_left ha
    · exact KT.has_join_right hb

/-! ### Soundness of expressions -/

omit [Boxes.Ambient] in
theorem Value.has_kt (v : Value) : v.kt.has v = true := by
  cases v <;> simp [Value.kt, KT.has, KT.toKind, Value.hasKind]

omit [Boxes.Ambient] in
theorem Row.HasKinds.cons {ks : List Kind} {row : Row} {k : Kind} {x : Value}
    (h : Row.HasKinds ks row) (hx : x.hasKind k = true) : Row.HasKinds (k :: ks) (x :: row)
  | 0 => hx
  | i + 1 => by simpa using h i

omit [Boxes.Ambient] in
theorem HoFn.match_hasKind (f : HoFn) (hf : f = .anyMatch ∨ f = .allMatch) (v : Value)
    (p : Value → Value) : (f.apply v p).hasKind .bool = true := by
  rcases hf with rfl | rfl <;> cases v <;> simp only [HoFn.apply] <;> (try rfl)
  all_goals
    rename_i vs
    cases vs with
    | nil => rfl
    | cons x xs => simp only [List.foldr_cons]; first | exact or3_hasKind _ _ | exact and3_hasKind _ _

/-- **Soundness of `Expr.kindT`**: on a row of kinds `env`, a well-kinded
expression's value has its kind. -/
theorem Expr.kindT_sound : ∀ {e : Expr} {env : List Kind} {row : Row} {t : KT},
    Row.HasKinds env row → e.kindT env = some t → t.has (e.eval row) = true
  | .lit v, _, _, t, _, h => by
    simp only [kindT, Option.some.injEq] at h; subst h; exact Value.has_kt v
  | .field i, env, row, t, hr, h => by
    simp only [kindT, Option.map_eq_some_iff] at h
    obtain ⟨k, hk, rfl⟩ := h
    have := hr i
    rw [List.getD_eq_getElem?_getD, hk] at this
    exact this
  | .un f a, env, row, t, hr, h => by
    simp only [kindT, Option.bind_eq_some_iff] at h
    obtain ⟨ta, ha, hf⟩ := h
    exact UnFn.kindOf_sound hf (Expr.kindT_sound hr ha)
  | .bin f a b, env, row, t, hr, h => by
    simp only [kindT, Option.bind_eq_some_iff] at h
    obtain ⟨ta, ha, tb, hb, hf⟩ := h
    exact BinFn.kindOf_sound hf (Expr.kindT_sound hr ha) (Expr.kindT_sound hr hb)
  | .ifThen c th el, env, row, t, hr, h => by
    simp only [kindT, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨_, _, tt, ht, te, he, rfl⟩ := h
    simp only [eval]
    split
    · exact KT.has_join_left (Expr.kindT_sound hr ht)
    · exact KT.has_join_right (Expr.kindT_sound hr he)
  | .hof f l b, env, row, t, hr, h => by
    simp only [kindT, Option.bind_eq_some_iff] at h
    obtain ⟨tl, hl, elem, helem, tb, hb, hf⟩ := h
    have hlv := Expr.kindT_sound hr hl
    -- Every element of the list has the element's kind.
    have hx : ∀ x ∈ (l.eval row).elems, x.hasKind elem = true := by
      intro x hxm
      unfold KT.elem? at helem
      split at helem <;> simp only [Option.some.injEq, reduceCtorEq] at helem <;> subst helem
      · rename_i k
        cases hv : l.eval row with
        | list vs =>
          rw [hv] at hlv hxm
          exact Value.hasKind_list.mp hlv x hxm
        | _ => rw [hv] at hxm; simp [Value.elems] at hxm
      · simp
    have hbody : ∀ x ∈ (l.eval row).elems, tb.has (b.eval (x :: row)) = true := fun x hxm =>
      Expr.kindT_sound (hr.cons (hx x hxm)) hb
    simp only [eval]
    cases f <;> simp only [HoFn.kindOf] at hf
    · split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf; subst hf
      exact HoFn.match_hasKind _ (.inl rfl) _ _
    · split at hf <;> simp only [Option.some.injEq, reduceCtorEq] at hf; subst hf
      exact HoFn.match_hasKind _ (.inr rfl) _ _
    · simp only [Option.some.injEq] at hf; subst hf
      cases hv : l.eval row with
      | list vs =>
        rw [hv] at hbody
        simp only [HoFn.apply, KT.has, KT.toKind]
        refine Value.hasKind_list.mpr fun w hw => ?_
        obtain ⟨x, hxm, rfl⟩ := List.mem_map.mp hw
        exact hbody x hxm
      | _ => simp [HoFn.apply, KT.has]
    · simp only [Option.some.injEq] at hf; subst hf
      cases hv : l.eval row with
      | list vs =>
        rw [hv] at hlv
        simp only [HoFn.apply]
        unfold KT.elem? at helem
        split at helem <;> simp only [Option.some.injEq, reduceCtorEq] at helem
        · exact Value.hasKind_list.mpr fun w hw =>
            Value.hasKind_list.mp hlv w (List.mem_filter.mp hw).1
        · simp [KT.has, KT.toKind]
      | _ => simp [HoFn.apply, KT.has]

/-! ## Kinds of relations -/

/-- The kind of the column `e` over columns of kinds `env`, unknown where it is not
well-kinded. -/
def Expr.columnKind (env : List Kind) (e : Expr) : Kind := ((e.kindT env).map KT.toKind).getD .other

theorem Expr.columnKind_sound {env : List Kind} {row : Row} (hr : Row.HasKinds env row) (e : Expr) :
    (e.eval row).hasKind (e.columnKind env) = true := by
  unfold columnKind
  cases h : e.kindT env with
  | none => simp
  | some t => exact Expr.kindT_sound hr h

/-- The kind of a measure's result over columns of kinds `env`: the function's own, or its
argument's where it gives one of its values (`SUM` is an integer or a decimal at its
argument's scale, so it says nothing). -/
def Measure.kindOut (env : List Kind) (m : Measure) : Kind :=
  match m.fn with
  | .count | .iavg | .bit _ => .int
  | .fsum | .avg => .float
  | .concat _ => .str
  | f => if f.selects then m.arg.columnKind env else .other

/-- An aggregate gives a value of its measure's kind on values of its argument's. -/
theorem Measure.apply_kindOut {env : List Kind} {m : Measure} {vs : List Value}
    (hvs : ∀ v ∈ vs, v.hasKind (m.arg.columnKind env) = true) :
    (m.fn.apply vs).hasKind (m.kindOut env) = true := by
  by_cases hs : m.fn.selects = true
  · have : m.kindOut env = m.arg.columnKind env := by
      unfold kindOut; split <;> simp_all [AggFn.selects]
    rw [this]
    rcases AggFn.apply_mem_of_selects hs vs with h | h
    · exact hvs _ h
    · rw [h]; exact Value.hasKind_null _
  · unfold kindOut
    split <;> rename_i hf
    all_goals first
      | (simp only [hs, Bool.false_eq_true, ↓reduceIte]; exact Value.hasKind_other _)
      | (rw [hf]; cases vs <;> simp [AggFn.apply, Value.hasKind])

theorem Measure.inputs_columnKind {env : List Kind} {rows : Relation}
    (hr : ∀ row ∈ rows, Row.HasKinds env row) (m : Measure) :
    ∀ v ∈ m.inputs rows, v.hasKind (m.arg.columnKind env) = true := fun _ hv => by
  obtain ⟨-, row, hrow, rfl⟩ := Measure.mem_inputs hv
  exact Expr.columnKind_sound (hr row hrow) _

theorem Measure.eval_kindOut {env : List Kind} {rows : Relation}
    (hr : ∀ row ∈ rows, Row.HasKinds env row) (m : Measure) :
    (m.eval rows).hasKind (m.kindOut env) = true := by
  have hs : ∀ row ∈ rows.mergeSort (sortLe m.sort), Row.HasKinds env row :=
    fun row h => hr row (List.mem_mergeSort.mp h)
  unfold Measure.eval
  split
  case h_5 => exact Measure.apply_kindOut (Measure.inputs_columnKind hr m)
  all_goals
    rename_i hf
    rw [← hf]; exact Measure.apply_kindOut (Measure.inputs_columnKind hs m)

/-- Does the aggregate take an argument of kind `t`? One that computes with its
values takes their kind only: it would skip a value of another kind, and `SUM` of
strings would be `0` (#4441 W41). The others keep, count or order any value. -/
def AggFn.takes (f : AggFn) (t : KT) : Bool :=
  match f with
  | .sum => t.okI Kind.isIntOrDec
  | .iavg | .bit _ => t.okI Kind.isInt
  | .fsum | .avg | .var _ _ | .quantile true _ _ => t.okI Kind.isFloat
  -- Their argument is `BinFn.pair`'s list of two doubles.
  | .cov _ | .corr => t.okList
  | .concat _ => t.okK .str
  | _ => true

/-- Are a measure's argument and filter well-kinded, and does its aggregate take
the argument? -/
def Measure.wk (env : List Kind) (m : Measure) : Bool :=
  (m.arg.kindT env).any m.fn.takes && m.filter.all fun c => (c.kindT env).isSome

/-- The kind of a window function's column over columns of kinds `env`. The functions that
read a column of another row give that column's kind, `LAG` and `LEAD` where their default
has it too. -/
def WinFn.kindOut (env : List Kind) : WinFn → Kind
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ => .int
  | .percentRank _ | .cumeDist _ => .float
  | .agg m _ _ => m.kindOut env
  | .lag c _ d | .lead c _ d => if d.hasKind (env.getD c .other) then env.getD c .other else .other
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => env.getD c .other

def WinFn.wk (env : List Kind) : WinFn → Bool
  | .agg m _ _ => m.wk env
  | _ => true

theorem WinFn.valueIn_kindOut {env : List Kind} {pb pa : List Row} {x : Row}
    (hr : ∀ row ∈ pb ++ x :: pa, Row.HasKinds env row) (f : WinFn) :
    (f.valueIn pb x pa).hasKind (f.kindOut env) = true := by
  have hcol : ∀ (o : Option Row) (c : Nat) (d : Value), d.hasKind (env.getD c .other) = true →
      (∀ y ∈ o, y ∈ pb ++ x :: pa) →
      (o.elim d (·.getD c .null)).hasKind (env.getD c .other) = true := fun o c d hd ho => by
    cases o with
    | none => exact hd
    | some y => exact hr y (ho y rfl) c
  have hfr : ∀ {fr : Frame} {sort : List SortKey} {y : Row}, y ∈ fr.rows sort pb x pa →
      y ∈ pb ++ x :: pa := Frame.mem_rows
  cases f with
  | lag c k d | lead c k d =>
    simp only [valueIn, kindOut]
    split
    · refine hcol _ _ _ ‹_› fun y hy => ?_
      have := List.mem_of_getElem? hy
      simp only [List.mem_cons, List.mem_reverse] at this
      rcases this with h | h <;> simp [h]
    · exact Value.hasKind_other _
  | firstValue c sort fr => exact hcol _ _ _ (Value.hasKind_null _) fun y hy => hfr (List.mem_of_head? hy)
  | lastValue c sort fr =>
    exact hcol _ _ _ (Value.hasKind_null _) fun y hy => hfr (List.mem_of_getLast? hy)
  | nthValue c n sort fr =>
    exact hcol _ _ _ (Value.hasKind_null _) fun y hy => hfr (List.mem_of_getElem? hy)
  | agg m sort fr => exact Measure.eval_kindOut (fun row h => hr row (hfr h)) m
  | _ => simp only [valueIn, kindOut, floatRatio] <;> (try split) <;> rfl

theorem WinFn.value_kindOut {env : List Kind} {part : List Nat} {before after : List Row} {x : Row}
    (hr : ∀ row ∈ before ++ x :: after, Row.HasKinds env row) (f : WinFn) :
    (f.value part before after x).hasKind (f.kindOut env) = true :=
  WinFn.valueIn_kindOut (fun row h => hr row (by
    simp only [List.mem_append, List.mem_cons, List.mem_filter] at h ⊢
    rcases h with ⟨h, -⟩ | h | ⟨h, -⟩ <;> simp [h])) f

/-- The kinds of a list of expressions, if all are well-kinded. -/
def Expr.kindsT (env : List Kind) : List Expr → Option (List KT)
  | [] => some []
  | e :: es => (e.kindT env).bind fun t => (Expr.kindsT env es).map (t :: ·)

/-- Two columns' kind: their own if equal, else unknown. -/
def Kind.join (a b : Kind) : Kind := if a = b then a else .other

/-- `ks` cut or padded with unknown kinds to `n` columns. -/
def fitKinds (n : Nat) (ks : List Kind) : List Kind := (List.range n).map (ks.getD · .other)

/-- The kinds of a plan's columns, if it is well-kinded: the tables' kinds
are `tk`. Mirrors `Rel.arity`. -/
def Rel.inferKinds (cat : Catalog) (tk : String → List Kind) : Rel → Option (List Kind)
  | .read t => some (fitKinds (cat t).arity (tk t))
  | .values n _ => some (List.replicate n .other)
  | .filter r c => (r.inferKinds cat tk).bind fun ks =>
      if (c.kindT ks).isSome then some ks else none
  | .project r es => (r.inferKinds cat tk).bind fun ks =>
      (Expr.kindsT ks es).map fun ts => ks ++ ts.map KT.toKind
  | .emit r m => (r.inferKinds cat tk).map fun ks => m.map (ks.getD · .other)
  | .cross a b => (a.inferKinds cat tk).bind fun ka => (b.inferKinds cat tk).map (ka ++ ·)
  | .join a b _ on => (a.inferKinds cat tk).bind fun ka =>
      (b.inferKinds cat tk).bind fun kb =>
        if (on.kindT (ka ++ kb)).isSome then some (ka ++ kb) else none
  | .semi a b _ on => (a.inferKinds cat tk).bind fun ka =>
      (b.inferKinds cat tk).bind fun kb =>
        if (on.kindT (ka ++ kb)).isSome then some ka else none
  | .fetch r _ _ | .orderBy r _ | .distinct r => r.inferKinds cat tk
  | .unionAll a b => (a.inferKinds cat tk).bind fun ka =>
      (b.inferKinds cat tk).map fun kb => List.zipWith Kind.join ka kb
  | .window r _ _ fns => (r.inferKinds cat tk).bind fun ks =>
      if fns.all (·.wk ks) then some (ks ++ fns.map (·.kindOut ks)) else none
  | .aggregate r gs ms => (r.inferKinds cat tk).bind fun ks =>
      (Expr.kindsT ks gs).bind fun ts =>
        if ms.all (·.wk ks) then some (ts.map KT.toKind ++ ms.map (·.kindOut ks)) else none
  | .unnest r c => (r.inferKinds cat tk).map fun ks =>
      ks.set c (match ks.getD c .other with | .list k => k | _ => .other)

/-! ### Refusals

A catalog of one table `t` with a double, a timestamp and a list of
integers. -/

private def kcat : Catalog := fun _ => ⟨3, []⟩
private def ktk : String → List Kind := fun _ => [.float, .time, .list .int]

-- `+` of a double and `ftoi` of a timestamp are refused.
#guard (Rel.project (.read "t") [.bin .add (.field 0) (.lit (.int 1))]).inferKinds kcat ktk == none
#guard (Rel.project (.read "t") [.un .ftoi (.field 1)]).inferKinds kcat ktk == none
-- Their well-kinded forms are kinded.
#guard (Rel.project (.read "t") [.bin .fadd (.field 0) (.lit (.int 1))]).inferKinds kcat ktk ==
  some [.float, .time, .list .int, .float]
#guard (Rel.project (.read "t") [.bin .add (.field 1) (.lit (.int 60000000))]).inferKinds kcat ktk ==
  some [.float, .time, .list .int, .time]
-- An integer `SUM` of a timestamp or a double is refused, and so are a double `SUM` of a
-- timestamp and a `STRING_AGG` of a double; `SUM` of a double is `fsum` (#4441 W41).
#guard [(AggFn.sum, 1), (.sum, 0), (.fsum, 1), (.concat ",", 0)].all fun (f, c) =>
  (Rel.aggregate (.read "t") [] [{ fn := f, arg := .field c }]).inferKinds kcat ktk == none
#guard (Rel.aggregate (.read "t") [] [{ fn := .fsum, arg := .field 0 }]).inferKinds kcat ktk ==
  some [.float]
-- A function that gives one of its argument's values has the argument's kind, `LAG` where its
-- default has it too (#6148).
#guard (Rel.aggregate (.read "t") [] [{ fn := .min, arg := .field 1 }, { fn := .mode, arg := .field 0 },
  { fn := .max, arg := .bin .fadd (.field 0) (.field 0) }]).inferKinds kcat ktk == some [.time, .float, .float]
#guard (Rel.window (.read "t") [] [] [.lag 1 1 .null, .lead 0 1 (.float 0), .lag 0 1 (.str ""),
  .firstValue 2 [] ⟨false, .unboundedPreceding, .preceding 0⟩]).inferKinds kcat ktk ==
  some [.float, .time, .list .int, .time, .float, .other, .list .int]
-- So a sum of the previous row's timestamp is refused.
#guard (Rel.aggregate (.window (.read "t") [] [] [.lag 1 1 .null]) []
  [{ fn := .sum, arg := .field 3 }]).inferKinds kcat ktk == none
-- A lambda's body reads its element (field 0) and the row (from field 1, D28).
#guard (Rel.project (.read "t")
    [.hof .transform (.field 2) (.bin .fadd (.un .itof (.field 0)) (.field 1))]).inferKinds kcat ktk ==
  some [.float, .time, .list .int, .list .float]
#guard (Rel.project (.read "t")
    [.hof .filter (.field 2) (.bin .add (.field 0) (.field 1))]).inferKinds kcat ktk == none

/-! ### Soundness -/

omit [Boxes.Ambient] in
theorem Expr.kindsT_length {env : List Kind} :
    ∀ {es : List Expr} {ts : List KT}, Expr.kindsT env es = some ts → ts.length = es.length
  | [], ts, h => by simp only [kindsT, Option.some.injEq] at h; subst h; rfl
  | e :: es, ts, h => by
    simp only [kindsT, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨_, _, ts', h', rfl⟩ := h
    simp [Expr.kindsT_length h']

theorem Expr.kindsT_sound {env : List Kind} {row : Row} (hr : Row.HasKinds env row) :
    ∀ {es : List Expr} {ts : List KT}, Expr.kindsT env es = some ts →
      Row.HasKinds (ts.map KT.toKind) (es.map (·.eval row))
  | [], ts, h, i => by simp only [kindsT, Option.some.injEq] at h; subst h; simp
  | e :: es, ts, h, i => by
    simp only [kindsT, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨t, ht, ts', h', rfl⟩ := h
    cases i with
    | zero => exact Expr.kindT_sound hr ht
    | succ i => simpa using Expr.kindsT_sound hr h' i

omit [Boxes.Ambient] in
theorem Row.HasKinds.append {ka kb : List Kind} {x y : Row} (hx : Row.HasKinds ka x)
    (hy : Row.HasKinds kb y) (hl : ka.length = x.length) : Row.HasKinds (ka ++ kb) (x ++ y) := by
  intro i
  simp only [List.getD_eq_getElem?_getD]
  by_cases hi : i < x.length
  · rw [List.getElem?_append_left hi, List.getElem?_append_left (hl ▸ hi)]
    simpa [List.getD_eq_getElem?_getD] using hx i
  · rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega), hl]
    simpa [List.getD_eq_getElem?_getD] using hy (i - x.length)

omit [Boxes.Ambient] in
theorem Row.HasKinds.nulls (ks : List Kind) (n : Nat) : Row.HasKinds ks (List.replicate n .null) := by
  intro i
  simp only [List.getD_eq_getElem?_getD, List.getElem?_replicate]
  split <;> simp

omit [Boxes.Ambient] in
theorem Row.HasKinds.other (n : Nat) (row : Row) : Row.HasKinds (List.replicate n .other) row := by
  intro i
  simp only [List.getD_eq_getElem?_getD, List.getElem?_replicate]
  split <;> simp

omit [Boxes.Ambient] in
theorem Row.HasKinds.fit {ks : List Kind} {row : Row} (h : Row.HasKinds ks row) (n : Nat) :
    Row.HasKinds (fitKinds n ks) row := by
  intro i
  simp only [fitKinds, List.getD_eq_getElem?_getD, List.getElem?_map]
  by_cases hi : i < n
  · rw [List.getElem?_range hi]; simpa [List.getD_eq_getElem?_getD] using h i
  · rw [List.getElem?_eq_none (by simpa using hi)]; simp

omit [Boxes.Ambient] in
theorem Row.HasKinds.emit {ks : List Kind} {row : Row} (h : Row.HasKinds ks row) (m : List Nat) :
    Row.HasKinds (m.map (ks.getD · .other)) (m.map (row.getD · .null)) := by
  intro i
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  cases m[i]? with
  | none => simp
  | some j => simpa [List.getD_eq_getElem?_getD] using h j

omit [Boxes.Ambient] in
theorem Row.HasKinds.zipJoin {ka kb : List Kind} {row : Row} :
    (Row.HasKinds ka row ∨ Row.HasKinds kb row) → Row.HasKinds (List.zipWith Kind.join ka kb) row := by
  intro h i
  rw [List.getD_eq_getElem?_getD, List.getElem?_zipWith]
  cases ha : ka[i]? <;> cases hb : kb[i]? <;> simp only [
    Option.getD_none, Option.getD_some, Value.hasKind_other]
  rename_i a b
  unfold Kind.join
  split
  · rename_i hab; subst hab
    rcases h with h | h
    · have := h i; rw [List.getD_eq_getElem?_getD, ha, Option.getD_some] at this; exact this
    · have := h i; rw [List.getD_eq_getElem?_getD, hb, Option.getD_some] at this; exact this
  · simp

omit [Boxes.Ambient] in
theorem Row.HasKinds.set {ks : List Kind} {row : Row} (h : Row.HasKinds ks row) (c : Nat) (v : Value)
    (k : Kind) (hv : v.hasKind k = true) : Row.HasKinds (ks.set c k) (row.set c v) := by
  intro i
  simp only [List.getD_eq_getElem?_getD, List.getElem?_set]
  by_cases hi : c = i
  · subst hi
    by_cases hc : c < row.length
    · by_cases hk : c < ks.length
      · simp [hc, hk, hv]
      · simp only [hc, hk, ite_true, ite_false]
        cases hg : ks[c]? <;> simp_all
    · have := List.getElem?_eq_none (l := row) (by omega : row.length ≤ c)
      simp [hc]
  · simpa [hi, List.getD_eq_getElem?_getD] using h i

omit [Boxes.Ambient] in
theorem Rel.inferKinds_length {cat : Catalog} {tk : String → List Kind} :
    ∀ {r : Rel} {ks : List Kind}, r.WF cat → r.inferKinds cat tk = some ks → ks.length = r.arity cat
  | .read t, ks, _, h => by
    simp only [inferKinds, Option.some.injEq] at h; subst h; simp [fitKinds, arity]
  | .values n _, ks, _, h => by
    simp only [inferKinds, Option.some.injEq] at h; subst h; simp [arity]
  | .filter r _, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp only [arity]; exact inferKinds_length hwf.1 h'
  | .project r es, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, rfl⟩ := h
    simp [arity, inferKinds_length hwf.1 h', Expr.kindsT_length hts]
  | .emit r m, ks, _, h => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨_, _, rfl⟩ := h; simp [arity]
  | .cross a b, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    simp [arity, inferKinds_length hwf.1 ha, inferKinds_length hwf.2 hb]
  | .join a b _ _, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp [arity, inferKinds_length hwf.1 ha, inferKinds_length hwf.2.1 hb]
  | .semi a b _ _, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp [arity, inferKinds_length hwf.1 ha]
  | .fetch r _ _, ks, hwf, h => by
    simp only [inferKinds] at h; simp only [arity]; exact inferKinds_length (r := r) hwf h
  | .orderBy r _, ks, hwf, h => by
    simp only [inferKinds] at h; simp only [arity]; exact inferKinds_length (r := r) hwf.1 h
  | .distinct r, ks, hwf, h => by
    simp only [inferKinds] at h; simp only [arity]; exact inferKinds_length (r := r) hwf h
  | .unionAll a b, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    simp [arity, inferKinds_length hwf.1 ha, inferKinds_length hwf.2.1 hb, hwf.2.2]
  | .window r _ _ fns, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp [arity, inferKinds_length hwf.1 h']
  | .aggregate r gs ms, ks, hwf, h => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp [arity, Expr.kindsT_length hts]
  | .unnest r _, ks, hwf, h => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', rfl⟩ := h
    simp [arity, inferKinds_length hwf.1 h']

/-- The tables' rows have their declared kinds. -/
def Catalog.HasKinds (cat : Catalog) (tk : String → List Kind) : Prop :=
  ∀ t, ∀ row ∈ (cat t).rows, Row.HasKinds (tk t) row

/-- **Soundness of the kind checker**: on a well-formed catalog whose rows
have their tables' kinds, every row of a well-formed, well-kinded plan has
the inferred kinds (`KT.num`, an integer literal's, as `int`). -/
theorem Rel.kinds_sound {cat : Catalog} {tk : String → List Kind} (hcat : cat.WF)
    (hk : cat.HasKinds tk) :
    ∀ {r : Rel} {ks : List Kind}, r.WF cat → r.inferKinds cat tk = some ks →
      ∀ row ∈ r.eval cat, Row.HasKinds ks row
  | .read t, ks, _, h, row, hr => by
    simp only [inferKinds, Option.some.injEq] at h; subst h
    exact (hk t row hr).fit _
  | .values n _, ks, _, h, row, _ => by
    simp only [inferKinds, Option.some.injEq] at h; subst h
    exact Row.HasKinds.other n row
  | .filter r _, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp only [eval, List.mem_filter] at hr
    exact kinds_sound hcat hk hwf.1 h' row hr.1
  | .project r es, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, rfl⟩ := h
    simp only [eval, List.mem_map] at hr
    obtain ⟨x, hx, rfl⟩ := hr
    have hxk := kinds_sound hcat hk hwf.1 h' x hx
    exact hxk.append (Expr.kindsT_sound hxk hts)
      ((inferKinds_length hwf.1 h').trans (eval_arity hcat hwf.1 x hx).symm)
  | .emit r m, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', rfl⟩ := h
    simp only [eval, List.mem_map] at hr
    obtain ⟨x, hx, rfl⟩ := hr
    exact (kinds_sound hcat hk hwf.1 h' x hx).emit m
  | .cross a b, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    simp only [eval, mem_crossRows] at hr
    obtain ⟨x, hx, y, hy, rfl⟩ := hr
    exact (kinds_sound hcat hk hwf.1 ha x hx).append (kinds_sound hcat hk hwf.2 hb y hy)
      ((inferKinds_length hwf.1 ha).trans (eval_arity hcat hwf.1 x hx).symm)
  | .join a b ty _, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    cases ty with
    | inner =>
      simp only [eval, List.mem_filter, mem_crossRows] at hr
      obtain ⟨⟨x, hx, y, hy, rfl⟩, _⟩ := hr
      exact (kinds_sound hcat hk hwf.1 ha x hx).append (kinds_sound hcat hk hwf.2.1 hb y hy)
        ((inferKinds_length hwf.1 ha).trans (eval_arity hcat hwf.1 x hx).symm)
    | left =>
      simp only [eval, List.mem_flatMap] at hr
      obtain ⟨x, hx, hr⟩ := hr
      have hxk := kinds_sound hcat hk hwf.1 ha x hx
      have hl := (inferKinds_length hwf.1 ha).trans (eval_arity hcat hwf.1 x hx).symm
      unfold leftJoinRow at hr
      simp only [] at hr
      split at hr
      · simp only [List.mem_singleton] at hr; subst hr
        exact hxk.append (Row.HasKinds.nulls kb _) hl
      · simp only [List.mem_filter, List.mem_map] at hr
        obtain ⟨⟨y, hy, rfl⟩, _⟩ := hr
        exact hxk.append (kinds_sound hcat hk hwf.2.1 hb y hy) hl
  | .semi a b _ _, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    simp only [eval, List.mem_filter] at hr
    exact kinds_sound hcat hk hwf.1 ha row hr.1
  | .fetch r _ _, ks, hwf, h, row, hr => by
    simp only [inferKinds] at h
    simp only [eval] at hr
    have := kinds_sound hcat hk (r := r) hwf h
    split at hr
    · exact this row (List.mem_of_mem_drop hr)
    · exact this row (List.mem_of_mem_drop (List.mem_of_mem_take hr))
  | .orderBy r _, ks, hwf, h, row, hr => by
    simp only [inferKinds] at h
    simp only [eval, List.mem_mergeSort] at hr
    exact kinds_sound hcat hk (r := r) hwf.1 h row hr
  | .distinct r, ks, hwf, h, row, hr => by
    simp only [inferKinds] at h
    simp only [eval] at hr
    exact kinds_sound hcat hk (r := r) hwf h row (canonReps_sub hr)
  | .unionAll a b, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff, Option.map_eq_some_iff] at h
    obtain ⟨ka, ha, kb, hb, rfl⟩ := h
    simp only [eval, List.mem_append] at hr
    rcases hr with hr | hr
    · exact Row.HasKinds.zipJoin (.inl (kinds_sound hcat hk hwf.1 ha row hr))
    · exact Row.HasKinds.zipJoin (.inr (kinds_sound hcat hk hwf.2.1 hb row hr))
  | .window r _ _ fns, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    obtain ⟨_, x, _, he, hx, rfl⟩ := mem_windowEval hr
    refine (kinds_sound hcat hk hwf.1 h' x hx).append (fun i => ?_)
      ((inferKinds_length hwf.1 h').trans (eval_arity hcat hwf.1 x hx).symm)
    simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
    cases fns[i]? with
    | none => simp
    | some f =>
      exact WinFn.value_kindOut (fun y hy => kinds_sound hcat hk hwf.1 h' y
        (List.mem_mergeSort.mp (he ▸ hy))) f
  | .aggregate r gs ms, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.bind_eq_some_iff] at h
    obtain ⟨ks', h', ts, hts, hc⟩ := h
    split at hc <;> simp only [Option.some.injEq, reduceCtorEq] at hc; subst hc
    obtain ⟨k, grp, rfl, hgrp, hk'⟩ := mem_aggregateEval hr
    have hm : Row.HasKinds (ms.map (·.kindOut ks')) (ms.map (·.eval grp)) := fun i => by
      simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
      cases ms[i]? with
      | none => simp
      | some m => exact Measure.eval_kindOut (fun y hy => kinds_sound hcat hk hwf.1 h' y (hgrp y hy)) m
    rcases hk' with ⟨rfl, rfl⟩ | ⟨x, hx, rfl⟩
    · have : ts = [] := by simpa [Expr.kindsT] using hts.symm
      subst this
      simpa using hm
    · have hxk := kinds_sound hcat hk hwf.1 h' x hx
      exact (Expr.kindsT_sound hxk hts).append hm (by simp [Expr.kindsT_length hts])
  | .unnest r c, ks, hwf, h, row, hr => by
    simp only [inferKinds, Option.map_eq_some_iff] at h
    obtain ⟨ks', h', rfl⟩ := h
    simp only [eval, List.mem_flatMap] at hr
    obtain ⟨x, hx, hr⟩ := hr
    obtain ⟨vs, v, hvs, hv, rfl⟩ := mem_unnestRow hr
    have hxk := kinds_sound hcat hk hwf.1 h' x hx
    refine hxk.set c v _ ?_
    have hc := hxk c
    rw [hvs] at hc
    split
    · rename_i k hkc
      rw [hkc] at hc
      exact Value.hasKind_list.mp hc v hv
    · simp


/-! ## Opaque columns (D67)

A column of kind `.opaque` holds a value of a type the model does not read
(binary, a map). The model holds an injective image of the engine's value;
a plan that only carries the column reads nothing from it, so no result
depends on which image. `Rel.opaqueOk`, which `checkPlan` runs beside
`Rel.inferKinds`, refuses every other use: an opaque argument to any
function, measure or window function, a branch of a `CASE`, a cast, a sort,
grouping or partition key, `DISTINCT`, `UNNEST`, and a `UNION ALL` that puts
an opaque column beside another kind. `IS NULL` of the column itself is
admitted (K4). -/

/-- Is `k` an opaque column's kind? -/
def Kind.isOpaque : Kind → Bool
  | .opaque => true
  | _ => false

/-- Does `e` read no opaque column of `env`, but in `IS NULL` of the column
itself? A lambda's element is never opaque (a list holds no opaque values). -/
def Expr.opaqueFree (env : List Kind) : Expr → Bool
  | .lit _ => true
  | .field i => !(env.getD i .other).isOpaque
  | .un .isNull (.field _) => true
  | .un _ a => a.opaqueFree env
  | .bin _ a b => a.opaqueFree env && b.opaqueFree env
  | .ifThen c t e => c.opaqueFree env && t.opaqueFree env && e.opaqueFree env
  | .hof _ l b => l.opaqueFree env && b.opaqueFree (.other :: env)

/-- A projected expression: an opaque column as it is, or one that reads none. -/
def Expr.carries (env : List Kind) : Expr → Bool
  | .field _ => true
  | e => e.opaqueFree env

/-- Does a measure read no opaque column (its argument, filter and order)? -/
def Measure.opaqueFree (env : List Kind) (m : Measure) : Bool :=
  m.arg.opaqueFree env && m.filter.all (·.opaqueFree env) &&
    m.sort.all fun k => !(env.getD k.col .other).isOpaque

/-- Does a window function read no opaque column? `LAG` and the frame's values
of an opaque column are refused with the rest (K2). -/
def WinFn.opaqueFree (env : List Kind) : WinFn → Bool
  | .lag c _ _ | .lead c _ _ => !(env.getD c .other).isOpaque
  | .firstValue c sort _ | .lastValue c sort _ | .nthValue c _ sort _ =>
    !(env.getD c .other).isOpaque && sort.all fun k => !(env.getD k.col .other).isOpaque
  | .agg m sort _ => m.opaqueFree env && sort.all fun k => !(env.getD k.col .other).isOpaque
  | .rank sort | .denseRank sort | .percentRank sort | .cumeDist sort =>
    sort.all fun k => !(env.getD k.col .other).isOpaque
  | .rowNumber | .ntile _ => true

/-- The first use of an opaque column the plan makes beyond carrying it, named
for the refusal (D67), or `none`. A relation's kinds are worked out once, by `on`: named in a
test of each expression, they walked the whole plan below it for every one (#6267). -/
def Rel.opaqueUse? (cat : Catalog) (tk : String → List Kind) : Rel → Option String
  | .read _ | .values _ _ => none
  | .filter r c => r.opaqueUse? cat tk <|> on (kinds r) (c.opaqueFree ·) "a filter on it"
  | .project r es => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => es.all (·.carries ks)) "a function, comparison, CASE or cast of it"
  | .emit r _ | .fetch r _ _ => r.opaqueUse? cat tk
  | .cross a b => a.opaqueUse? cat tk <|> b.opaqueUse? cat tk
  | .join a b _ c | .semi a b _ c => a.opaqueUse? cat tk <|> b.opaqueUse? cat tk <|>
    on (kinds a ++ kinds b) (c.opaqueFree ·) "a join condition on it"
  -- An opaque column meets only an opaque one, so `Kind.join` never makes it
  -- unknown.
  | .unionAll a b => a.opaqueUse? cat tk <|> b.opaqueUse? cat tk <|>
    on (List.zipWith (fun x y => x.isOpaque == y.isOpaque) (kinds a) (kinds b)) (·.all id)
      "a UNION ALL of it with another type"
  | .window r part sort fns => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => part.all (fun c => !(ks.getD c .other).isOpaque) &&
      sort.all (fun k => !(ks.getD k.col .other).isOpaque) &&
      fns.all (·.opaqueFree ks)) "a window partition, order or function of it"
  | .orderBy r keys => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => keys.all fun k => !(ks.getD k.col .other).isOpaque) "ORDER BY it"
  | .distinct r => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => !ks.any Kind.isOpaque) "DISTINCT over it"
  | .aggregate r gs ms => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => gs.all (·.opaqueFree ks) && ms.all (·.opaqueFree ks))
      "a grouping key or an aggregate of it"
  | .unnest r c => r.opaqueUse? cat tk <|>
    on (kinds r) (fun ks => !(ks.getD c .other).isOpaque) "UNNEST of it"
where
  kinds (r : Rel) : List Kind := (r.inferKinds cat tk).getD []
  on {α : Type} (a : α) (ok : α → Bool) (use : String) : Option String :=
    if ok a then none else some use

/-- Does the plan use its opaque columns only by carrying them (D67)? -/
def Rel.opaqueOk (cat : Catalog) (tk : String → List Kind) (r : Rel) : Bool :=
  (r.opaqueUse? cat tk).isNone

/-- The refusal of an opaque column's use (D67). -/
def opaqueRefusal (use : String) : String :=
  s!"an opaque column (of a type sverify does not read, such as binary or a map) can only \
    be carried through, by design; {use} is not supported"

/-- The columns `e` reads, but in `IS NULL` of a column itself: indices into
the row, a lambda's own element left out (D28). -/
def Expr.readsOutsideIsNull : Expr → List Nat
  | .lit _ => []
  | .field i => [i]
  | .un .isNull (.field _) => []
  | .un _ a => a.readsOutsideIsNull
  | .bin _ a b => a.readsOutsideIsNull ++ b.readsOutsideIsNull
  | .ifThen c t e => c.readsOutsideIsNull ++ t.readsOutsideIsNull ++ e.readsOutsideIsNull
  | .hof _ l b => l.readsOutsideIsNull ++ b.readsOutsideIsNull.filterMap
      fun i => if i = 0 then none else some (i - 1)

omit [Boxes.Ambient] in
/-- A function's argument is read where the function is, but in `IS NULL` of a
column itself, which reads nothing. -/
theorem Expr.opaqueFree_un {f : UnFn} {a : Expr} {env : List Kind} {i : Nat}
    (h : (Expr.un f a).opaqueFree env = true) (hi : i ∈ (Expr.un f a).readsOutsideIsNull) :
    a.opaqueFree env = true ∧ i ∈ a.readsOutsideIsNull := by
  cases f <;> cases a <;> simp_all [opaqueFree, readsOutsideIsNull]

omit [Boxes.Ambient] in
/-- **K3**: an expression `Expr.opaqueFree` admits reads no opaque column,
but in `IS NULL` of the column itself (K4). -/
theorem Expr.opaqueFree_reads : ∀ {e : Expr} {env : List Kind}, e.opaqueFree env = true →
    ∀ i ∈ e.readsOutsideIsNull, (env.getD i .other).isOpaque = false
  | .lit _, _, _, i, hi => by simp [readsOutsideIsNull] at hi
  | .field j, env, h, i, hi => by
    simp only [readsOutsideIsNull, List.mem_singleton] at hi; subst hi
    simpa [opaqueFree] using h
  | .un .isNull (.field _), _, _, i, hi => by simp [readsOutsideIsNull] at hi
  | .un f a, env, h, i, hi =>
    have h' := Expr.opaqueFree_un h hi
    Expr.opaqueFree_reads h'.1 i h'.2
  | .bin _ a b, env, h, i, hi => by
    simp only [opaqueFree, Bool.and_eq_true] at h
    simp only [readsOutsideIsNull, List.mem_append] at hi
    rcases hi with hi | hi
    · exact Expr.opaqueFree_reads h.1 i hi
    · exact Expr.opaqueFree_reads h.2 i hi
  | .ifThen c t e, env, h, i, hi => by
    simp only [opaqueFree, Bool.and_eq_true] at h
    simp only [readsOutsideIsNull, List.mem_append] at hi
    rcases hi with (hi | hi) | hi
    · exact Expr.opaqueFree_reads h.1.1 i hi
    · exact Expr.opaqueFree_reads h.1.2 i hi
    · exact Expr.opaqueFree_reads h.2 i hi
  | .hof _ l b, env, h, i, hi => by
    simp only [opaqueFree, Bool.and_eq_true] at h
    simp only [readsOutsideIsNull, List.mem_append, List.mem_filterMap] at hi
    rcases hi with hi | ⟨j, hj, hji⟩
    · exact Expr.opaqueFree_reads h.1 i hi
    · have := Expr.opaqueFree_reads h.2 j hj
      split at hji
      · simp at hji
      · simp only [Option.some.injEq] at hji; subst hji
        obtain ⟨k, rfl⟩ : ∃ k, j = k + 1 := ⟨j - 1, by omega⟩
        simpa using this

/-! ### Refused and admitted uses

A table `t` of an integer, an opaque column and a list of integers. -/

private def ocat : Catalog := fun _ => ⟨3, []⟩
private def otk : String → List Kind := fun _ => [.int, .opaque, .list .int]
private def ook (r : Rel) : Bool := r.opaqueOk ocat otk

-- Carried: projected, filtered on another column, joined on another, limited,
-- and `IS NULL` of it.
#guard ook (.project (.read "t") [.field 1, .un .isNull (.field 1)])
#guard ook (.fetch (.filter (.read "t") (.bin .lt (.field 0) (.lit (.int 3)))) 0 (some 5))
#guard ook (.join (.read "t") (.read "t") .inner (.bin .eq (.field 0) (.field 3)))
#guard ook (.unionAll (.read "t") (.read "t"))
#guard ook (.orderBy (.read "t") [{ col := 0 }])
-- Refused: a function of it, a comparison, a `CASE` branch, a filter on it, a
-- join on it, a sort, grouping or partition key, `DISTINCT`, a measure, `LAG`,
-- and a `UNION ALL` beside another kind.
#guard !ook (.project (.read "t") [.un .length (.field 1)])
#guard !ook (.project (.read "t") [.bin .eq (.field 1) (.field 1)])
#guard !ook (.project (.read "t") [.ifThen (.lit (.bool true)) (.field 1) (.lit .null)])
#guard !ook (.filter (.read "t") (.field 1))
#guard !ook (.join (.read "t") (.read "t") .inner (.bin .eq (.field 1) (.field 4)))
#guard !ook (.orderBy (.read "t") [{ col := 1 }])
#guard !ook (.aggregate (.read "t") [.field 1] [])
#guard !ook (.aggregate (.read "t") [] [{ fn := .count, arg := .field 1 }])
#guard !ook (.window (.read "t") [1] [] [])
#guard !ook (.window (.read "t") [] [] [.lag 1 1 .null])
#guard !ook (.distinct (.read "t"))
#guard !ook (.unnest (.read "t") 1)
#guard !ook (.unionAll (.read "t") (.emit (.project (.read "t") [.field 0]) [0, 3, 2]))
#guard !ook (.project (.read "t") [.hof .transform (.field 2) (.field 2)])

end Substrait
