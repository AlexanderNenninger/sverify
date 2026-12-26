/-!
# Values, rows and relations

A deliberately small model of Substrait's type system: nullable booleans,
64-bit-ish integers (modelled as unbounded `Int`) and strings. Every type is
nullable, mirroring Substrait's `NULLABILITY_NULLABLE`.

Relations use **bag semantics**: a relation is a `List Row`, and two relations
are considered equal as bags when they are permutations of each other
(`List.Perm`, written `~`).
-/

namespace Substrait

/-- A value, tagged by its kind (#923): a function applied to a value of
the wrong kind is a non-matching pattern. Doubles are their codes
(`core/Sverify/Core/Float.lean`), dates days since 1970-01-01, timestamps
(`ts`, with or without a time zone) and times of day (`tod`) microseconds,
decimals their unscaled integer at their scale. A struct is its fields in
order. -/
inductive Value where
  | null
  | bool (b : Bool)
  | int (i : Int)
  /-- A double, as its code (`FloatCode`). -/
  | float (c : Int)
  /-- A `DATE`: days since 1970-01-01. -/
  | date (days : Int)
  /-- A `TIMESTAMP`: microseconds since 1970-01-01. -/
  | ts (micros : Int)
  /-- A `TIME`: microseconds since midnight. -/
  | tod (micros : Int)
  /-- A `DECIMAL` of scale `scale`: `unscaled / 10 ^ scale`. -/
  | dec (scale : Nat) (unscaled : Int)
  | str (s : String)
  | list (vs : List Value)
  | struct (vs : List Value)
  deriving Repr, Inhabited

mutual
def Value.decEq : (a b : Value) → Decidable (a = b)
  | .null, .null => isTrue rfl
  | .bool a, .bool b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .int a, .int b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .float a, .float b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .date a, .date b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .ts a, .ts b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .tod a, .tod b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .dec s a, .dec t b =>
    if h : s = t ∧ a = b then isTrue (by obtain ⟨rfl, rfl⟩ := h; rfl)
    else isFalse (by simp only [Value.dec.injEq]; exact h)
  | .str a, .str b => if h : a = b then isTrue (h ▸ rfl) else isFalse (by simp [h])
  | .list as, .list bs => match Value.decEqList as bs with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (by simp [h])
  | .struct as, .struct bs => match Value.decEqList as bs with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (by simp [h])
  | .null, .bool _ | .null, .int _ | .null, .float _ | .null, .date _ | .null, .ts _
  | .null, .tod _ | .null, .dec _ _ | .null, .str _ | .null, .list _ | .null, .struct _
  | .bool _, .null | .bool _, .int _ | .bool _, .float _ | .bool _, .date _ | .bool _, .ts _
  | .bool _, .tod _ | .bool _, .dec _ _ | .bool _, .str _ | .bool _, .list _
  | .bool _, .struct _ | .int _, .null | .int _, .bool _ | .int _, .float _ | .int _, .date _
  | .int _, .ts _ | .int _, .tod _ | .int _, .dec _ _ | .int _, .str _ | .int _, .list _
  | .int _, .struct _ | .float _, .null | .float _, .bool _ | .float _, .int _
  | .float _, .date _ | .float _, .ts _ | .float _, .tod _ | .float _, .dec _ _
  | .float _, .str _ | .float _, .list _ | .float _, .struct _ | .date _, .null
  | .date _, .bool _ | .date _, .int _ | .date _, .float _ | .date _, .ts _ | .date _, .tod _
  | .date _, .dec _ _ | .date _, .str _ | .date _, .list _ | .date _, .struct _ | .ts _, .null
  | .ts _, .bool _ | .ts _, .int _ | .ts _, .float _ | .ts _, .date _ | .ts _, .tod _
  | .ts _, .dec _ _ | .ts _, .str _ | .ts _, .list _ | .ts _, .struct _ | .tod _, .null
  | .tod _, .bool _ | .tod _, .int _ | .tod _, .float _ | .tod _, .date _ | .tod _, .ts _
  | .tod _, .dec _ _ | .tod _, .str _ | .tod _, .list _ | .tod _, .struct _ | .dec _ _, .null
  | .dec _ _, .bool _ | .dec _ _, .int _ | .dec _ _, .float _ | .dec _ _, .date _
  | .dec _ _, .ts _ | .dec _ _, .tod _ | .dec _ _, .str _ | .dec _ _, .list _
  | .dec _ _, .struct _ | .str _, .null | .str _, .bool _ | .str _, .int _ | .str _, .float _
  | .str _, .date _ | .str _, .ts _ | .str _, .tod _ | .str _, .dec _ _ | .str _, .list _
  | .str _, .struct _ | .list _, .null | .list _, .bool _ | .list _, .int _ | .list _, .float _
  | .list _, .date _ | .list _, .ts _ | .list _, .tod _ | .list _, .dec _ _ | .list _, .str _
  | .list _, .struct _ | .struct _, .null | .struct _, .bool _ | .struct _, .int _
  | .struct _, .float _ | .struct _, .date _ | .struct _, .ts _ | .struct _, .tod _
  | .struct _, .dec _ _ | .struct _, .str _ | .struct _, .list _ =>
    isFalse (by simp)

def Value.decEqList : (as bs : List Value) → Decidable (as = bs)
  | [], [] => isTrue rfl
  | [], _ :: _ | _ :: _, [] => isFalse (by simp)
  | a :: as, b :: bs => match Value.decEq a b, Value.decEqList as bs with
    | isTrue h, isTrue h' => isTrue (h ▸ h' ▸ rfl)
    | isFalse h, _ => isFalse (by simp [h])
    | _, isFalse h' => isFalse (by simp [h'])
end

instance : DecidableEq Value := Value.decEq

/-- The numeric kinds (#923): each has its `Value` constructor, of an
integer (a double's code, days, microseconds, a decimal's unscaled value). -/
inductive NumKind where
  | int | float | date | ts | tod
  | dec (scale : Nat)
  deriving Repr, DecidableEq

/-- The value of kind `k` with integer `i`. -/
def NumKind.val : NumKind → Int → Value
  | .int, i => .int i
  | .float, i => .float i
  | .date, i => .date i
  | .ts, i => .ts i
  | .tod, i => .tod i
  | .dec s, i => .dec s i

/-- A number's kind and integer. -/
def Value.numOf? : Value → Option (NumKind × Int)
  | .int i => some (.int, i)
  | .float i => some (.float, i)
  | .date i => some (.date, i)
  | .ts i => some (.ts, i)
  | .tod i => some (.tod, i)
  | .dec s i => some (.dec s, i)
  | _ => none

@[simp] theorem NumKind.numOf?_val (k : NumKind) (i : Int) : (k.val i).numOf? = some (k, i) := by
  cases k <;> rfl

theorem NumKind.val_inj₂ {k k' : NumKind} {x y : Int} (h : k.val x = k'.val y) : k = k' ∧ x = y := by
  cases k <;> cases k' <;> simp_all [NumKind.val]

/-- One kind's numbers are its integers. -/
theorem NumKind.val_inj {k : NumKind} {i j : Int} (h : k.val i = k.val j) : i = j :=
  (NumKind.val_inj₂ h).2

theorem NumKind.val_ne_null (k : NumKind) (i : Int) : k.val i ≠ .null := by
  cases k <;> simp [NumKind.val]

theorem Value.numOf?_some {v : Value} {k : NumKind} {i : Int} (h : v.numOf? = some (k, i)) :
    v = k.val i := by
  cases v <;> simp_all [Value.numOf?, NumKind.val]
  all_goals (obtain ⟨rfl, rfl⟩ := h; rfl)

/-- A row is a positional tuple; Substrait addresses fields by ordinal. -/
abbrev Row := List Value

/-- A relation is a bag of rows. -/
abbrev Relation := List Row

/-- SQL/Substrait filters keep a row only when the predicate is *true*
(not false, not null). -/
def Value.isTrue : Value → Bool
  | .bool true => true
  | _ => false

/-! ## Numbers by kind (#923)

The interface the analyses read numbers through (#1005): `NumKind.val`,
`Value.numOf?` and `Value.num?` above and below, and these lemmas. -/

/-- The integer a number carries, of whatever kind. -/
def Value.num? (v : Value) : Option Int := v.numOf?.map (·.2)

@[simp] theorem NumKind.num?_val (k : NumKind) (i : Int) : (k.val i).num? = some i := by
  cases k <;> rfl

/-! ## Column kinds

Doubles, timestamps and dates all become integers in the model (see
`core/Sverify/Core/Float.lean`); the parser and the writer track which is which,
and `Rel.inferKinds` (`core/Sverify/Core/Kinds.lean`) checks it. -/

inductive Kind where
  /-- `tod`: a time of day (`TIME`), in microseconds since midnight. -/
  | int | float | time | date | str | bool | tod | other
  /-- A timestamp with a time zone: an instant, whose calendar arithmetic
  depends on a time zone the plan does not state (the session's, duckdb-timestamptz-session-zone
  and spark-timestamp-session-zone, or the column's, polars-datetime-zone), so it is refused. -/
  | timeTz
  /-- A timestamp in nanoseconds (D61): the count of nanoseconds since 1970,
  which 64 bits bound to 1677-09-21 … 2262-04-11. It meets a microsecond
  timestamp only through a written cast, and calendar functions refuse it. -/
  | timeNs
  /-- A timestamp with a time zone in nanoseconds (D61), as `timeNs`. -/
  | timeTzNs
  /-- A list of values of the element kind. -/
  | list (elem : Kind)
  /-- A struct of fields of these kinds, in order. Its value is the list of
  its fields (`docs/nested-values.md`). -/
  | struct (fields : List Kind)
  /-- `DECIMAL(p, s)`, as its unscaled integer (#27). -/
  | dec (p s : Nat)
  /-- An opaque column (D67): a column of a type the model does not read
  (binary, a map, or any type containing one). The plan carries it and reads
  nothing from it: the kind checker refuses every use but carrying it and
  `IS NULL` (`Rel.inferKinds`). Its value is an injective image of the
  engine's, among the existing constructors. -/
  | opaque
  deriving Repr, BEq, Inhabited

mutual
/-- `DecidableEq` by hand: the deriving handler does not take the list in
`struct` (as for `Value.decEq`). -/
def Kind.decEq : (a b : Kind) → Decidable (a = b)
  | .int, .int => isTrue rfl
  | .float, .float => isTrue rfl
  | .time, .time => isTrue rfl
  | .date, .date => isTrue rfl
  | .str, .str => isTrue rfl
  | .bool, .bool => isTrue rfl
  | .tod, .tod => isTrue rfl
  | .other, .other => isTrue rfl
  | .timeTz, .timeTz => isTrue rfl
  | .timeNs, .timeNs => isTrue rfl
  | .timeTzNs, .timeTzNs => isTrue rfl
  | .opaque, .opaque => isTrue rfl
  | .list a, .list b => match Kind.decEq a b with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (by simp [h])
  | .struct as, .struct bs => match Kind.decEqList as bs with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (by simp [h])
  | .dec p s, .dec q t =>
    if h : p = q ∧ s = t then isTrue (by obtain ⟨rfl, rfl⟩ := h; rfl)
    else isFalse (by simp only [Kind.dec.injEq]; exact h)
  | .int, .float | .int, .time | .int, .date | .int, .str | .int, .bool | .int, .tod | .int, .other
  | .int, .timeTz | .int, .timeNs | .int, .timeTzNs | .int, .list _ | .int, .struct _
  | .int, .dec _ _ | .int, .opaque | .float, .int | .float, .time | .float, .date | .float, .str
  | .float, .bool | .float, .tod | .float, .other | .float, .timeTz | .float, .timeNs
  | .float, .timeTzNs | .float, .list _ | .float, .struct _ | .float, .dec _ _ | .float, .opaque
  | .time, .int | .time, .float | .time, .date | .time, .str | .time, .bool | .time, .tod
  | .time, .other | .time, .timeTz | .time, .timeNs | .time, .timeTzNs | .time, .list _
  | .time, .struct _ | .time, .dec _ _ | .time, .opaque | .date, .int | .date, .float | .date, .time
  | .date, .str | .date, .bool | .date, .tod | .date, .other | .date, .timeTz | .date, .timeNs
  | .date, .timeTzNs | .date, .list _ | .date, .struct _ | .date, .dec _ _ | .date, .opaque
  | .str, .int | .str, .float | .str, .time | .str, .date | .str, .bool | .str, .tod | .str, .other
  | .str, .timeTz | .str, .timeNs | .str, .timeTzNs | .str, .list _ | .str, .struct _
  | .str, .dec _ _ | .str, .opaque | .bool, .int | .bool, .float | .bool, .time | .bool, .date
  | .bool, .str | .bool, .tod | .bool, .other | .bool, .timeTz | .bool, .timeNs | .bool, .timeTzNs
  | .bool, .list _ | .bool, .struct _ | .bool, .dec _ _ | .bool, .opaque | .tod, .int | .tod, .float
  | .tod, .time | .tod, .date | .tod, .str | .tod, .bool | .tod, .other | .tod, .timeTz
  | .tod, .timeNs | .tod, .timeTzNs | .tod, .list _ | .tod, .struct _ | .tod, .dec _ _
  | .tod, .opaque | .other, .int | .other, .float | .other, .time | .other, .date | .other, .str
  | .other, .bool | .other, .tod | .other, .timeTz | .other, .timeNs | .other, .timeTzNs
  | .other, .list _ | .other, .struct _ | .other, .dec _ _ | .other, .opaque | .timeTz, .int
  | .timeTz, .float | .timeTz, .time | .timeTz, .date | .timeTz, .str | .timeTz, .bool
  | .timeTz, .tod | .timeTz, .other | .timeTz, .timeNs | .timeTz, .timeTzNs | .timeTz, .list _
  | .timeTz, .struct _ | .timeTz, .dec _ _ | .timeTz, .opaque | .timeNs, .int | .timeNs, .float
  | .timeNs, .time | .timeNs, .date | .timeNs, .str | .timeNs, .bool | .timeNs, .tod
  | .timeNs, .other | .timeNs, .timeTz | .timeNs, .timeTzNs | .timeNs, .list _ | .timeNs, .struct _
  | .timeNs, .dec _ _ | .timeNs, .opaque | .timeTzNs, .int | .timeTzNs, .float | .timeTzNs, .time
  | .timeTzNs, .date | .timeTzNs, .str | .timeTzNs, .bool | .timeTzNs, .tod | .timeTzNs, .other
  | .timeTzNs, .timeTz | .timeTzNs, .timeNs | .timeTzNs, .list _ | .timeTzNs, .struct _
  | .timeTzNs, .dec _ _ | .timeTzNs, .opaque | .list _, .int | .list _, .float | .list _, .time
  | .list _, .date | .list _, .str | .list _, .bool | .list _, .tod | .list _, .other
  | .list _, .timeTz | .list _, .timeNs | .list _, .timeTzNs | .list _, .struct _
  | .list _, .dec _ _ | .list _, .opaque | .struct _, .int | .struct _, .float | .struct _, .time
  | .struct _, .date | .struct _, .str | .struct _, .bool | .struct _, .tod | .struct _, .other
  | .struct _, .timeTz | .struct _, .timeNs | .struct _, .timeTzNs | .struct _, .list _
  | .struct _, .dec _ _ | .struct _, .opaque | .dec _ _, .int | .dec _ _, .float | .dec _ _, .time
  | .dec _ _, .date | .dec _ _, .str | .dec _ _, .bool | .dec _ _, .tod | .dec _ _, .other
  | .dec _ _, .timeTz | .dec _ _, .timeNs | .dec _ _, .timeTzNs | .dec _ _, .list _
  | .dec _ _, .struct _ | .dec _ _, .opaque | .opaque, .int | .opaque, .float | .opaque, .time
  | .opaque, .date | .opaque, .str | .opaque, .bool | .opaque, .tod | .opaque, .other
  | .opaque, .timeTz | .opaque, .timeNs | .opaque, .timeTzNs | .opaque, .list _ | .opaque, .struct _
  | .opaque, .dec _ _
    =>
    isFalse (by simp)

def Kind.decEqList : (as bs : List Kind) → Decidable (as = bs)
  | [], [] => isTrue rfl
  | [], _ :: _ | _ :: _, [] => isFalse (by simp)
  | a :: as, b :: bs => match Kind.decEq a b, Kind.decEqList as bs with
    | isTrue h, isTrue h' => isTrue (h ▸ h' ▸ rfl)
    | isFalse h, _ => isFalse (by simp [h])
    | _, isFalse h' => isFalse (by simp [h'])
end

instance : DecidableEq Kind := Kind.decEq

/-- Decimals of any type and integers compare as numbers: `decimalCall`
brings them to one scale. -/
def Kind.numeric : Kind → Kind
  | .dec _ _ => .int
  | k => k


end Substrait
