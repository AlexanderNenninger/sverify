import Sverify.Frontend.Parse
import Sverify.Analysis.Weighted

/-!
# Writing `Rel` back out as Substrait JSON

Like the parser, this is **trusted, unverified code**. The CLI checks that
every plan it writes parses back to the same `Rel` (a round trip), and the
golden tests run that check on every fixture.

Conventions:
* `Rel.emit` becomes `RelCommon.emit` on a `ProjectRel` (wrapping the child
  in an empty project if needed); directly nested emits are composed.
* Every function a plan calls is declared in `extensions`, with a fixed anchor,
  and no other.
-/

namespace Substrait.Write

open Lean (Json toJson)

/-! ## Function anchors

Every function the writer can emit has a fixed anchor, from its area's table
in `core/Sverify/Core/Functions.lean` (black boxes from the black-box
catalogue in scope, DuckDB's in `engines/duckdb/Sverify/DuckDB/Boxes.lean`,
checked in `SubstraitLean/Examples.lean`). Anchors below 100 predate the areas' ranges
and stay as they are. The checks below reject a duplicate anchor or name and
an anchor outside its area's range; `Functions.lean` checks its rows.

DataFusion resolves functions by name and argument types, so the same `add`
serves integers, doubles, dates and timestamps. -/

/-- `(anchor, Substrait name)` of the rows `rows`, once each. -/
def declaredOf (rows : List Functions.FnRow) : List (Nat × String) :=
  (rows.map fun r => (r.anchor, r.name)).eraseDups

/-- The functions of the function table, area by area: no black box. -/
def fnAreas : List (List (Nat × String) × Nat) :=
  Functions.areas.map fun (_, rows, lo) => (declaredOf rows, lo)

/-- Every function-table row's `(anchor, name)` is among `fnAreas`. -/
theorem fnAreas_rows : Functions.all.all fun r =>
    (fnAreas.flatMap (·.1)).contains (r.anchor, r.name) := by
  decide +kernel

variable [Boxes.Ambient]

/-- Black boxes (#325), scalar and aggregate: anchors 700–799, in the order of
the black-box catalogue in scope, under its URN (`BlackBox.blackBoxUrn`). -/
def blackBoxFns : List (Nat × String) :=
  Boxes.Ambient.boxes.names.zipIdx.map fun (n, i) => (700 + i, n)

/-- Each area's functions and the range its new anchors come from. -/
def areas : List (List (Nat × String) × Nat) := fnAreas ++ [(blackBoxFns, 700)]

/-- Every declared `(anchor, Substrait name)`, area by area, once each (`add`
is core's and temporal's). -/
def declared : List (Nat × String) := (areas.flatMap (·.1)).eraseDups

/-- `(anchor, Substrait name)` for every function the writer can emit, by anchor. -/
def functions : List (Nat × String) := declared.mergeSort fun a b => a.1 ≤ b.1

-- The anchors under DuckDB's black boxes are checked in `Examples.lean`:
-- this module, and the verdict that imports it, depend on no engine (#1484, S1).

theorem declared_rows : Functions.all.all fun r => declared.contains (r.anchor, r.name) := by
  have h0 := fnAreas_rows
  simp only [List.all_eq_true] at h0 ⊢
  intro r hr
  have h := h0 r hr
  simp only [List.contains_iff_mem, declared, List.mem_eraseDups, areas,
    List.flatMap_append, List.mem_append] at h ⊢
  exact .inl h

/-- A row's anchor is declared. -/
theorem row_declared {r : Functions.FnRow} (h : r ∈ Functions.all) :
    r.anchor ∈ declared.map (·.1) := by
  have := List.all_eq_true.mp declared_rows r h
  exact List.mem_map.mpr ⟨_, List.elem_iff.mp this, rfl⟩

theorem anchorOf_declared (c : Functions.Ctor) :
    Functions.anchorOf c = 0 ∨ Functions.anchorOf c ∈ declared.map (·.1) := by
  rcases Functions.anchorOf_mem c with h | ⟨r, hr, he⟩
  · exact Or.inl h
  · exact Or.inr (he ▸ row_declared hr)

/-- The anchor of the black box `name` (0 for a name without a row). -/
def bbAnchor (name : String) : Nat :=
  ((blackBoxFns.find? (·.2 == name)).map (·.1)).getD 0

theorem bbAnchor_declared (name : String) :
    bbAnchor name = 0 ∨ bbAnchor name ∈ declared.map (·.1) := by
  unfold bbAnchor
  cases h : blackBoxFns.find? (·.2 == name) with
  | none => exact Or.inl rfl
  | some p =>
    have ha : (blackBoxFns, 700) ∈ areas := List.mem_append_right _ (List.mem_singleton_self _)
    refine Or.inr (List.mem_map.mpr ⟨p, List.mem_eraseDups.mpr (List.mem_flatMap.mpr
      ⟨_, ha, List.mem_of_find?_eq_some h⟩), rfl⟩)

def AggFn.anchor : AggFn → Nat
  | .bbox n => bbAnchor n
  | f => Functions.anchorOf (.agg f)

/-- 0 for a function written as a cast, a reference or the arithmetic inside
(`wrap`, `fit`, decimals' rescaling), which have no row. -/
def UnFn.anchor : UnFn → Nat
  | .bbox n => bbAnchor n
  | f => Functions.anchorOf (.un f)

def BinFn.anchor : BinFn → Nat
  | .bbox2 n => bbAnchor n
  | f => Functions.anchorOf (.bin f)

/-- The anchor of a function by its Substrait name (`Functions.anchorNamed`). -/
abbrev fn (name : String) : Nat := Functions.anchorNamed name

/-- Every anchor a function is written with is declared (0 marks no call,
or a black box without a row). -/
theorem AggFn.anchor_declared (f : AggFn) :
    AggFn.anchor f = 0 ∨ AggFn.anchor f ∈ declared.map (·.1) := by
  cases f
  case bbox n => exact bbAnchor_declared n
  all_goals exact anchorOf_declared _

theorem UnFn.anchor_declared (f : UnFn) :
    UnFn.anchor f = 0 ∨ UnFn.anchor f ∈ declared.map (·.1) := by
  cases f
  case bbox n => exact bbAnchor_declared n
  all_goals exact anchorOf_declared _

theorem BinFn.anchor_declared (f : BinFn) :
    BinFn.anchor f = 0 ∨ BinFn.anchor f ∈ declared.map (·.1) := by
  cases f
  case bbox2 n => exact bbAnchor_declared n
  all_goals exact anchorOf_declared _

def obj (kvs : List (String × Json)) : Json := Json.mkObj kvs

/-- A double literal: exact, since `m · 2⁻¹⁰⁷⁴ = m · 5¹⁰⁷⁴ · 10⁻¹⁰⁷⁴`. -/
def writeDouble (c : Int) : Json :=
  if c == FloatCode.nan then "NaN"
  else if c == FloatCode.posInf then "Infinity"
  else if c == FloatCode.negInf then "-Infinity"
  else
    let (negative, m) := FloatCode.finiteParts c
    let mant : Int := m * 5 ^ 1074
    -- Lean renders a zero mantissa with a large exponent as `0.e-1064`, and a
    -- JSON number has no `-0.0`: its text form does (D31, as the parser reads it).
    if m == 0 then (if negative then "-0.0" else Json.num 0)
    else Json.num ⟨if negative then -mant else mant, 1074⟩

/-- A decimal literal of precision `p`: its unscaled integer (#27). -/
def writeDecimal (p s : Nat) (m : Int) : Json :=
  obj [("decimal", obj [("value", toJson (Base64.encode (Base64.leBytes16 m))),
    ("precision", toJson p), ("scale", toJson s)])]

/-- A literal by its constructor (#923). -/
def writeValue : Value → Json
  | .null => obj [("null", obj [("i64", obj [])])]
  | .bool b => obj [("boolean", toJson b)]
  | .int i => obj [("i64", toJson (toString i))]
  | .float c => obj [("fp64", writeDouble c)]
  | .date d => obj [("date", toJson d)]
  | .ts us => obj [("precisionTimestamp", obj [("precision", toJson 6), ("value", toJson (toString us))])]
  | .tod us => obj [("precisionTime", obj [("precision", toJson 6), ("value", toJson (toString us))])]
  | .dec s m => writeDecimal 38 s m
  | .str s => obj [("string", toJson s)]
  | .list [] => obj [("emptyList", obj [("type", obj [("i64", obj [])])])]
  | .list vs => obj [("list", obj [("values", Json.arr (vs.attach.map fun ⟨v, _⟩ => writeValue v).toArray)])]
  | .struct vs =>
    obj [("struct", obj [("fields", Json.arr (vs.attach.map fun ⟨v, _⟩ => writeValue v).toArray)])]

def fp64Type : Json := obj [("fp64", obj [("nullability", "NULLABILITY_NULLABLE")])]
def i64Type : Json := obj [("i64", obj [("nullability", "NULLABILITY_NULLABLE")])]


def call (anchor : Nat) (args : List Json) : Json :=
  obj [("scalarFunction", obj [
    ("functionReference", toJson anchor),
    ("arguments", Json.arr (args.map fun a => obj [("value", a)]).toArray)])]

/-- A call with one option of one preference. -/
def callOpt (anchor : Nat) (args : List Json) (opt pref : String) : Json :=
  obj [("scalarFunction", obj [
    ("functionReference", toJson anchor),
    ("arguments", Json.arr (args.map fun a => obj [("value", a)]).toArray),
    ("options", Json.arr #[obj [("name", toJson opt), ("preference", Json.arr #[toJson pref])]])])]

/-- The (nullable) Substrait type of a kind, `i64` where it is unknown. -/
def kindType : Kind → Json
  | .float => fp64Type
  | .str => obj [("string", nullable)]
  | .bool => obj [("bool", nullable)]
  | .time => obj [("precisionTimestamp", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]
  | .timeTz => obj [("precisionTimestampTz", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]
  | .timeNs => obj [("precisionTimestamp", obj [("precision", toJson 9),
      ("nullability", "NULLABILITY_NULLABLE")])]
  | .timeTzNs => obj [("precisionTimestampTz", obj [("precision", toJson 9),
      ("nullability", "NULLABILITY_NULLABLE")])]
  | .date => obj [("date", nullable)]
  | .dec p s => obj [("decimal", obj [("precision", toJson p), ("scale", toJson s),
      ("nullability", "NULLABILITY_NULLABLE")])]
  | .tod => obj [("precisionTime", obj [("precision", toJson 6), ("nullability", "NULLABILITY_NULLABLE")])]
  | .list k => obj [("list", obj [("type", kindType k), ("nullability", "NULLABILITY_NULLABLE")])]
  | .struct ks => obj [("struct", obj [("types", Json.arr (ks.attach.map fun ⟨k, _⟩ => kindType k).toArray),
      ("nullability", "NULLABILITY_NULLABLE")])]
  -- An opaque column is only ever a column reference (D67 K8), so no plan
  -- writes its type from its kind.
  | .int | .other | .opaque => i64Type
where nullable := obj [("nullability", "NULLABILITY_NULLABLE")]

/-- The kind of a column or expression as the writer sees it: the parser's
`Kind`, and day/second intervals. The model has both timestamps and intervals
as microseconds, and `Expr.kind` calls `ts - ts` a time; the writer must tell
them apart to write a literal compared with, or added to, an interval as an
interval (#65). -/
inductive WKind where
  | int | float | time | instant | date | interval | str | bool | tod | other
  /-- Timestamps in nanoseconds (D61), naive and instants. -/
  | timeNs | instantNs
  | list (elem : WKind)
  | struct (fields : List WKind)
  | dec (p s : Nat)
  deriving BEq

def WKind.ofKind : Kind → WKind
  | .int => .int | .float => .float | .time => .time | .date => .date
  | .str => .str | .bool => .bool | .tod => .tod | .other => .other | .list k => .list (ofKind k)
  | .struct ks => .struct (ks.attach.map fun ⟨k, _⟩ => ofKind k)
  | .dec p s => .dec p s
  -- An instant (#1725): compared with another instant, never mixed (`checkArgKinds`).
  | .timeTz => .instant
  | .timeNs => .timeNs | .timeTzNs => .instantNs
  -- Carried, never read (D67).
  | .opaque => .other

/-- The model's view: an interval is a time (`Expr.kind`). -/
def WKind.toKind : WKind → Kind
  | .int => .int | .float => .float | .time | .interval => .time | .instant => .timeTz
  | .timeNs => .timeNs | .instantNs => .timeTzNs
  | .date => .date
  | .str => .str | .bool => .bool | .tod => .tod | .other => .other | .list k => .list (toKind k)
  | .struct ks => .struct (ks.attach.map fun ⟨k, _⟩ => toKind k)
  | .dec p s => .dec p s

/-- An expression without field references. -/
def isConst : Expr → Bool
  | .lit _ => true
  | .field _ => false
  | .hof _ l b => isConst l && !b.readsFieldFrom 1
  | .un _ a => isConst a
  | .bin _ a b => isConst a && isConst b
  | .ifThen c t e => isConst c && isConst t && isConst e

/-- A literal's kind, by its constructor (#923). -/
def litWKind (v : Value) : WKind := .ofKind (Parse.litKind v)

/-- `Parse.orKind`, telling intervals from times. -/
def WKind.orMore (a b : WKind) : WKind := if a.toKind.saysLess b.toKind then b else a

/-- `Parse.widerKind`, telling intervals from times. -/
def widerWKind (a b : WKind) : WKind := match a.toKind, b.toKind with
  | .dec _ _, _ | _, .dec _ _ => .ofKind (Parse.widerKind a.toKind b.toKind)
  | _, _ => a.orMore b

/-- `Expr.kind`, telling intervals from times: `ts - ts` and an interval
column `± x` are intervals, `ts ± x` is a time. -/
def wkind (cols : List WKind) : Expr → WKind
  | .lit v => litWKind v
  | .field i => cols.getD i .other
  | .un .neg a => wkind cols a
  | .bin .add a b | .bin .sub a b | .bin .mul a b =>
      match wkind cols a, wkind cols b, a with
      | .time, .time, _ => .interval
      | .interval, .time, _ | .time, _, _ => .time
      | _, kb, .lit _ => kb
      | ka, _, _ => ka
  | .ifThen _ (.lit v) e => match e with
    | .lit w => .ofKind (Parse.orKind (Parse.litKind v) (Parse.litKind w))
    | _ => (wkind cols e).orMore (litWKind v)
  | .ifThen _ t e => widerWKind (wkind cols t) (wkind cols e)
  | e => .ofKind (e.kind (cols.map WKind.toKind))

/-- The kind to write a list of kind `k` with, in a context of kind `ctx`. A list of `NULL`s
alone says no type for its elements, or not even that it's a list, so it takes the context's. -/
def listWKind (k ctx : WKind) : WKind :=
  k.orMore (match ctx with | .list _ => ctx | _ => .list .other)

/-- How to write the operands of `a ± b`, in a context of kind `ctx`: a
constant operand takes its kind from the other operand, or, if both are
constant, from the context (`ts < TIMESTAMP '…' - INTERVAL '15 minutes'`). -/
def sumKinds (sub : Bool) (cols : List WKind) (ctx : WKind) (a b : Expr) : WKind × WKind :=
  let ka := wkind cols a
  let kb := wkind cols b
  match isConst a, isConst b with
  | false, false => (ka, kb)
  | false, true => (ka, if ka == .time then .interval else ka)
  | true, false => match kb with
    | .time => (if sub then .time else .interval, kb)
    | .interval => (if ctx == .time then .time else .interval, kb)
    | _ => (kb, kb)
  | true, true => match ctx with
    | .time => (.time, .interval)
    | .interval => (.interval, .interval)
    | _ => (kb, ka)

/-- A day/second interval of `us` microseconds. -/
def writeInterval (us : Int) : Json :=
  obj [("literal", obj [("intervalDayToSecond", obj [
    ("seconds", toJson (us / 1_000_000)), ("subseconds", toJson (toString (us % 1_000_000))),
    ("precision", toJson 6)])])]

/-- A literal (the body of `Expression.literal`) of kind `k`: an integer is
written as the kind of value it stands for. -/
def writeLitBody (k : WKind) (v : Value) : Json :=
  match k, v with
  | .interval, .int us => (writeInterval us).getObjValD "literal"
  | .tod, .null => obj [("null", obj [("precisionTime", obj [("precision", toJson 6)])])]
  -- A typed `NULL`, so that e.g. `CASE … THEN NULL ELSE name END` type-checks.
  | .float, .null => obj [("null", fp64Type)]
  | .str, .null => obj [("null", obj [("string", obj [])])]
  | .bool, .null => obj [("null", obj [("bool", obj [])])]
  | .time, .null => obj [("null", obj [("precisionTimestamp", obj [("precision", toJson 6)])])]
  -- A timestamp in nanoseconds is a count of nanoseconds, at precision 9 (ruling 457): only a
  -- virtual table's cell has one, and the parser reads it in its column's unit.
  | .timeNs, .ts ns =>
    obj [("precisionTimestamp", obj [("precision", toJson 9), ("value", toJson (toString ns))])]
  -- An instant is a constant in a virtual table's cell only; an expression converts one (D53).
  | .instant, .ts us =>
    obj [("precisionTimestampTz", obj [("precision", toJson 6), ("value", toJson (toString us))])]
  | .instantNs, .ts ns =>
    obj [("precisionTimestampTz", obj [("precision", toJson 9), ("value", toJson (toString ns))])]
  | .instant, .null | .timeNs, .null | .instantNs, .null => obj [("null", kindType k.toKind)]
  | .date, .null => obj [("null", obj [("date", obj [])])]
  | .interval, .null => obj [("null", obj [("intervalDayToSecond", obj [("precision", toJson 6)])])]
  | .list _, .null => obj [("null", kindType k.toKind)]
  | .list e, .list [] => obj [("emptyList", obj [("type", kindType e.toKind)])]
  | .list e, .list vs =>
    obj [("list", obj [("values", Json.arr (vs.attach.map fun ⟨v, _⟩ => writeLitBody e v).toArray)])]
  | .struct _, .null => obj [("null", kindType k.toKind)]
  | .struct _, .struct vs => obj [("struct", obj [("fields", Json.arr (vs.map writeValue).toArray)])]
  -- A decimal is its unscaled integer (#27), at the context's precision.
  | .dec p _, .dec s m => writeDecimal p s m
  | .dec _ _, .null => obj [("null", kindType k.toKind)]
  | _, v => writeValue v

-- A `NULL` of every kind reads back as that kind (#6370).
#guard [Kind.int, .float, .time, .timeTz, .timeNs, .timeTzNs, .date, .tod, .str, .bool, .dec 27 2,
    .list .str, .list (.list .timeTz), .struct [.int, .list .date]].all fun k =>
  match (writeLitBody (.ofKind k) .null).getObjVal? "null" with
  | .ok ty => Parse.typeKind ty == k
  | .error _ => false

/-- A literal of kind `k`. An integer `NULL` is `CAST(NULL AS BIGINT)`: a bare
`i64` null is what the writer gives a `NULL` of unknown kind, which readers
do not take as a type. -/
def writeLit (k : WKind) (v : Value) : Json :=
  match k, v with
  | .int, .null => obj [("cast", obj [("type", i64Type),
      ("input", obj [("literal", obj [("null", i64Type)])]),
      ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]
  | _, _ => obj [("literal", writeLitBody k v)]

/-- An interval of `m` months. -/
def writeMonths (m : Int) : Json :=
  obj [("literal", obj [("intervalCompound", obj [
    ("intervalYearToMonth", obj [("months", toJson m)]),
    ("intervalDayToSecond", obj [("precision", toJson 6)])])])]

/-- A constant of a virtual table, as a literal of its column's type `ty`
(integers of the column's width). -/
def valuesLit (ty : Json) (v : Value) : Json :=
  match Parse.narrowIntBits? ty, v with
  | some n, .int i => obj [("literal", obj [(Parse.intTagFor n, toJson i)])]
  -- A literal, which a virtual table's fields must be.
  | _, _ => obj [("literal", writeLitBody (.ofKind (Parse.typeKind ty)) v)]

/-- `CAST(j AS INT<n>)` that raises where the value does not fit. -/
def checkedNarrow (n : Nat) (j : Json) : Json :=
  let ty := Parse.intTagFor n
  obj [("cast", obj [("type", obj [(ty, obj [("nullability", "NULLABILITY_NULLABLE")])]),
    ("input", j), ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]

/-- `x`, written as `j`, or as an integer literal of `n` bits. -/
def narrowLit (n : Nat) (x : Expr) (j : Json) : Json :=
  match x with
  | .lit (.int i) =>
    obj [("literal", obj [(Parse.intTagFor n, toJson i)])]
  | _ => j

/-- An argument of arithmetic at width `w`: a literal at that width. -/
def fitArg (w : IntWidth) (x : Expr) (j : Json) : Json :=
  if w.bits < 64 then narrowLit w.bits x j else j

/-- A field reference with the segment `seg` into the value of `e`. -/
def reference (seg e : Json) : Json :=
  obj [("selection", obj [("directReference", seg), ("expression", e)])]

def HoFn.anchor (f : HoFn) : Nat := Functions.anchorOf (.hof f)

/-- A lambda's body, written over `x :: row` (D28), with its references as
Substrait reads them: field 0 is this lambda's parameter
(`lambdaParameterReference`, `stepsOut` the `k` lambdas between), field
`i + 1` the row's column `i`. A nested lambda's body is written already, with
its own parameter's references in place; it is rewritten with `k + 1`.
`Parse.openBody` is the inverse. -/
partial def closeRefs (k : Nat) : Json → Json
  | .arr xs => .arr (xs.map (closeRefs k))
  | .obj kvs =>
    let es := Parse.entries kvs
    if es.any (·.1 == "rootReference") then
      let f := match es.lookup "directReference" with
        | some d => ((d.getObjValAs? Json "structField").toOption.bind
            fun sf => (sf.getObjValAs? Nat "field").toOption).getD 0
        | none => 0
      if f == 0 then
        Json.mkObj (es.map fun (key, v) =>
          if key == "rootReference" then ("lambdaParameterReference",
            if k == 0 then obj [] else obj [("stepsOut", toJson k)]) else (key, v))
      else Json.mkObj (es.map fun (key, v) =>
        if key == "directReference" then (key, setField v (f - 1)) else (key, v))
    else Json.mkObj (es.map fun (key, v) =>
      (key, closeRefs (if key == "lambda" then k + 1 else k) v))
  | j => j
where
  setField (d : Json) (f : Nat) : Json :=
    match d.getObjValAs? Json "structField" with
    | .ok sf => d.setObjVal! "structField" (sf.setObjVal! "field" (toJson f))
    | .error _ => d

/-! ### Decimals (#27)

The parser computes a decimal as its unscaled integer: `Parse.decimalCall`
brings operands to one scale with `Parse.upscale` (`x · 10ᵏ`) and checks the
result's precision with `UnFn.decimal`; a decimal cast rescales the same way.
The writer undoes that: it writes the Substrait call or cast the parser reads
back as the same `Expr` (the round trip checks it). A bare `dmul` by a power
of ten is only ever an `upscale`. -/

/-- `10ᵏ` for `k ≥ 1`. -/
def isPow10 (n : Int) : Bool :=
  let t := toString n
  n > 1 && t.toList == '1' :: List.replicate (t.length - 1) '0'

def decType (p s : Nat) : Json := kindType (.dec p s)

/-- A call with a declared output type (the parser takes a decimal result's
precision from it). -/
def callTyped (anchor : Nat) (args : List Json) (ty : Json) : Json :=
  obj [("scalarFunction", obj [
    ("functionReference", toJson anchor),
    ("arguments", Json.arr (args.map fun a => obj [("value", a)]).toArray),
    ("outputType", ty)])]

/-- `callTyped` with one option, `opt` = `pref`. -/
def callTypedOpt (anchor : Nat) (args : List Json) (ty : Json) (opt pref : String) : Json :=
  obj [("scalarFunction", obj [
    ("functionReference", toJson anchor),
    ("arguments", Json.arr (args.map fun a => obj [("value", a)]).toArray),
    ("options", Json.arr #[obj [("name", toJson opt), ("preference", Json.arr #[toJson pref])]]),
    ("outputType", ty)])]

def castTo (ty input : Json) : Json :=
  obj [("cast", obj [("type", ty), ("input", input),
    ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]

/-- A `DECIMAL(p, s)` literal of unscaled value `m`. -/
def decimalLit (p s : Nat) (m : Int) : Json := writeLit (.dec p s) (.dec s m)

/-- An operand `x · n` of decimal `+` or `-`, written as `x` where `n` is the
power of ten `Parse.upscale` brought it to the common scale with (it always
is; the parser rescales it again). -/
def upscaled (n : Int) (x : Json) : Json :=
  if isPow10 n then x else call (fn "multiply") [x, writeLit .int (.int n)]

/-- A comparison (`anchor`) of decimals `x` and `y`, one of which (`left`
or not) the parser brought to the common scale by `· n`: written without it,
since the parser rescales it again. -/
def decimalCompare (anchor : Nat) (n : Int) (left : Bool) (x y : Json) : Json :=
  if isPow10 n then call anchor [x, y]
  else
    let scaled (z : Json) := call (fn "multiply") [z, writeLit .int (.int n)]
    call anchor (if left then [scaled x, y] else [x, scaled y])

/-- The scale of a decimal, `0` for an integer (`Parse.decType?`). -/
def decScale? : WKind → Option Nat
  | .dec _ s => some s
  | .int => some 0
  | _ => none

/-- `CASE WHEN c THEN t ELSE e END`, with an `ELSE` that is itself a `CASE`
merged into one `CASE` of several `WHEN`s: the parser reads it back as the
same nested conditionals, and evaluates its branches eagerly once rather
than once per level (`Parse.eagerly`, #238). -/
def caseChain (c t e : Json) : Json :=
  let first := obj [("if", c), ("then", t)]
  match e.getObjValD "ifThen" with
  | Json.obj kv =>
    match (Json.obj kv).getObjValD "ifs", (Json.obj kv).getObjValD "else" with
    | Json.arr ifs, els => obj [("ifThen", obj [("ifs", Json.arr (#[first] ++ ifs)), ("else", els)])]
    | _, _ => obj [("ifThen", obj [("ifs", Json.arr #[first]), ("else", e)])]
  | _ => obj [("ifThen", obj [("ifs", Json.arr #[first]), ("else", e)])]

/-- The options of `v IN (o₁, …, oₙ)` as `Parse` reads it,
`((v = o₁ OR v = o₂) OR …) OR v = oₙ`, from the chain's left operand `e`
down, with the options above it in `acc`; `none` for any other expression. -/
def inOptions (v : Expr) (acc : List Value) : Expr → Option (List Value)
  | .bin .or a (.bin .eq v' (.lit o)) => if v' == v then inOptions v (o :: acc) a else none
  | .bin .eq v' (.lit o) => if v' == v then some (o :: acc) else none
  | _ => none

/-- The integer width of each input column as the parser reads it back
(`Schemas.bits`), worked out only where an expression's text needs it. -/
class Widths where
  bits : Thunk (List Nat)
  /-- `Schemas.statesWidths`. -/
  states : Bool := true

/-- The arguments `args` of a 64-bit call whose text alone doesn't say so, the first cast to
`BIGINT` where the parser would read them all as narrower (`Parse.argBits`): a call is as wide
as its widest argument. The parser drops the cast and reads the call at 64 bits (#5552, ruling
543 D1). A cast that can't fail states no failure behaviour. -/
def wideArgs [w : Widths] (cols : List WKind) (args : List (Expr × Json)) : List Json :=
  if !w.states then args.map (·.2) else
  let ks := cols.map WKind.toKind
  -- The functions' names tell which calls return a `FLOAT`, and an integer call has none.
  let bits := (args.map fun (e, j) => Parse.argBits [] ks w.bits.get j e).foldl max 8
  match args.map (·.2) with
  | j :: js => (if bits < 64 then obj [("cast", obj [("type", i64Type), ("input", j)])] else j) :: js
  | [] => []

/-- A call of integers at width `n` with `overflow` = `pref` over `args`. A narrow one declares its
width as its output type, since a reader without the columns' types takes 64 bits (#5893); a wide
one says it in its arguments (`wideArgs`). -/
def fitCall [Widths] (cols : List WKind) (anchor : Nat) (n : IntWidth) (pref : String)
    (args : List (Expr × Json)) : Json :=
  let args := args.map fun (x, j) => (x, fitArg n x j)
  if n.bits < 64 then
    callTypedOpt anchor (args.map (·.2))
      (obj [(Parse.intTagFor n.bits, obj [("nullability", "NULLABILITY_NULLABLE")])]) "overflow" pref
  else callOpt anchor (wideArgs cols args) "overflow" pref

/-- `e` as a decimal `AVG` divided first (`DecimalAvg.quotient`): its declared type, and the columns of
its `SUM` and its `COUNT`. -/
def dividedAvg? : Expr → Option (Nat × Nat × Nat × Nat)
  | .un (.dkind p s) q | .un (.decimal p s) q => (DecimalAvg.quotient? q).map fun (a, c) => (p, s, a, c)
  | _ => none

/-- Write `e` over input columns of kinds `cols`; `ctx` is the kind a literal
at the top should be written as. `narrow`: `e` is a division under `UnFn.wrap`, checked at its
operands' width, which its text leaves out where a `CASE` stands around it. -/
def writeExpr [w : Widths] (cols : List WKind) (ctx : WKind) (e : Expr) (narrow : Bool := false) :
    Json :=
  let column (i : Nat) : Json := obj [("selection", obj [
    ("directReference", obj [("structField", obj [("field", toJson i)])]),
    ("rootReference", obj [])])]
  -- A decimal `AVG` divided first, which only the plan written for an engine holds (#5482).
  if let some (p, s, a, c) := dividedAvg? e then
    callTyped (fn "sverify_decimal_avg") [column a, column c] (decType p s)
  else match e with
  | .lit v => writeLit ctx v
  | .field i => column i
  -- Decimals (#27): see above. The operands of `+`, `-` and comparisons
  -- are written without their `upscale`.
  | .un (.decimal p s) (.lit (.int m)) => decimalLit p s m
  -- A typed decimal `NULL` (#2026): `Parse` gives it its declared kind.
  | .un (.decimal p s) (.lit .null) => writeLit (.dec p s) .null
  -- `abs(a)`: `Parse.decimalCall` makes it `CASE WHEN a < 0 THEN 0 - a ELSE a END`.
  | .un (.decimal p s) (.ifThen (.bin .lt a (.lit z)) (.bin .dsub (.lit z') a') a'') =>
    let wa := writeExpr cols (wkind cols a) a
    if a == a' && a == a'' && z.unscaled? == some 0 && z == z' then call (fn "abs") [wa]
    else
      let zero := writeLit .int (.int 0)
      castTo (decType p s) (obj [("ifThen", obj [
        ("ifs", Json.arr #[obj [("if", call (fn "lt") [wa, zero]),
          ("then", call (fn "subtract") [zero, writeExpr cols (wkind cols a') a'])]]),
        ("else", writeExpr cols (wkind cols a'') a'')])])
  -- `a / b` at scale `s`, rounded half away from zero (`Parse.decimalCall`'s
  -- `sverify_decimal_div`): a decimal `AVG` over a window.
  | .un (.dkind p s) (.bin .ddiv (.bin .dmul a (.lit (.int n))) b)
  | .un (.decimal p s) (.bin .ddiv (.bin .dmul a (.lit (.int n))) b) =>
    callTyped (fn "sverify_decimal_div") [upscaled n (writeExpr cols (wkind cols a) a), writeExpr cols (wkind cols b) b]
      (decType p s)
  | .un (.dkind p s) (.bin .ddiv a b) | .un (.decimal p s) (.bin .ddiv a b) =>
    callTyped (fn "sverify_decimal_div") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b] (decType p s)
  | .un (.decimal p s) (.bin .dadd (.bin .dmul x (.lit (.int n))) b) =>
    let wa := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "add") [wa, writeExpr cols (wkind cols b) b] (decType p s)
  | .un (.decimal p s) (.bin .dadd a (.bin .dmul x (.lit (.int n)))) =>
    let wb := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "add") [writeExpr cols (wkind cols a) a, wb] (decType p s)
  | .un (.decimal p s) (.bin .dadd a b) =>
    callTyped (fn "add") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b] (decType p s)
  | .un (.decimal p s) (.bin .dsub (.bin .dmul x (.lit (.int n))) b) =>
    let wa := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "subtract") [wa, writeExpr cols (wkind cols b) b] (decType p s)
  | .un (.decimal p s) (.bin .dsub a (.bin .dmul x (.lit (.int n)))) =>
    let wb := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "subtract") [writeExpr cols (wkind cols a) a, wb] (decType p s)
  | .un (.decimal p s) (.bin .dsub a b) =>
    let wb := writeExpr cols (wkind cols b) b
    -- `negate`: `0 - b` at `b`'s own type.
    if (a == .lit (.int 0) || a == .lit (.dec s 0)) && wkind cols b == .dec p s then call (fn "negate") [wb]
    else callTyped (fn "subtract") [writeExpr cols (wkind cols a) a, wb] (decType p s)
  -- `CAST(a AS DECIMAL(p, s))` to a larger scale is an `upscale`; otherwise
  -- this is a product.
  | .un (.decimal p s) (.bin .dmul a (.lit (.int n))) =>
    let wa := writeExpr cols (wkind cols a) a
    let k := (toString n).length - 1
    -- A `NULL` in the place of an integer column (`Rel.fillNulls`) is cast as the column is.
    let scale? := if a == .lit .null then some 0 else decScale? (wkind cols a)
    if isPow10 n && scale?.map (· + k) == some s then castTo (decType p s) wa
    else callTyped (fn "multiply") [wa, writeLit .int (.int n)] (decType p s)
  | .un (.decimal p s) (.bin .dmul a b) =>
    callTyped (fn "multiply") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b] (decType p s)
  -- `a % b` (D62): its operands without their `upscale`, as for `+` and `-`.
  | .un (.decimal p s) (.bin .dmod (.bin .dmul x (.lit (.int n))) b) =>
    let wa := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "modulus") [wa, writeExpr cols (wkind cols b) b] (decType p s)
  | .un (.decimal p s) (.bin .dmod a (.bin .dmul x (.lit (.int n)))) =>
    let wb := upscaled n (writeExpr cols (wkind cols x) x)
    callTyped (fn "modulus") [writeExpr cols (wkind cols a) a, wb] (decType p s)
  | .un (.decimal p s) (.bin .dmod a b) =>
    callTyped (fn "modulus") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b] (decType p s)
  -- `a % b` with `division_type` = `FLOOR` (`Expr.floorDModOf`): the call with the option.
  | .un (.decimal p s) (.ifThen (.bin .lt (.bin .dmod a b) (.lit (.int 0))) t e) =>
    -- Each operand without its `upscale`, as for `+` and `-`.
    let da := writeExpr cols (wkind cols a) a
    let db := writeExpr cols (wkind cols b) b
    if Expr.ifThen (.bin .lt (.bin .dmod a b) (.lit (.int 0))) t e == Expr.floorDModOf a b then
      let wa := match a with
        | .bin .dmul a' (.lit (.int n)) => upscaled n (writeExpr cols (wkind cols a') a')
        | _ => da
      let wb := match b with
        | .bin .dmul b' (.lit (.int n)) => upscaled n (writeExpr cols (wkind cols b') b')
        | _ => db
      callTypedOpt (fn "modulus") [wa, wb] (decType p s) "division_type" "FLOOR"
    else
      -- Never parsed: the `CASE` as it stands.
      castTo (decType p s) (caseChain
        (call (BinFn.anchor .lt) [call (BinFn.anchor .dmod) [da, db], writeLit .int (.int 0)])
        (writeExpr cols (wkind cols t) t) (writeExpr cols (wkind cols e) e))
  | .un (.decimal p s) (.un (.dround _) a) | .un (.decimal p s) (.un (.ftod _ _) a) =>
    castTo (decType p s) (writeExpr cols (wkind cols a) a)
  | .un (.decimal p s) a => castTo (decType p s) (writeExpr cols (wkind cols a) a)
  | .un (.narrow n) (.un (.dtrunc _) a) =>
    let ty := Parse.intTagFor n
    castTo (obj [(ty, obj [("nullability", "NULLABILITY_NULLABLE")])]) (writeExpr cols (wkind cols a) a)
  | .un (.dtrunc _) a => castTo i64Type (writeExpr cols (wkind cols a) a)
  | .un (.dtof _) a => castTo fp64Type (writeExpr cols (wkind cols a) a)
  -- A decimal comparison: both sides tagged with the common scale
  -- (`Parse.decimalCall`), one of them maybe upscaled.
  | .bin .lt (.un (.dkind _ _) (.bin .dmul a (.lit (.int n)))) (.un (.dkind _ _) b) =>
    decimalCompare 8 n true (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .eq (.un (.dkind _ _) (.bin .dmul a (.lit (.int n)))) (.un (.dkind _ _) b) =>
    decimalCompare 7 n true (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .lt (.un (.dkind _ _) a) (.un (.dkind _ _) (.bin .dmul b (.lit (.int n)))) =>
    decimalCompare 8 n false (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .eq (.un (.dkind _ _) a) (.un (.dkind _ _) (.bin .dmul b (.lit (.int n)))) =>
    decimalCompare 7 n false (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .lt (.un (.dkind _ _) a) (.un (.dkind _ _) b) =>
    call (fn "lt") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b]
  | .bin .eq (.un (.dkind _ _) a) (.un (.dkind _ _) b) =>
    call (fn "equal") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b]
  -- One side tagged: the other is a decimal at the common scale already.
  | .bin .lt (.un (.dkind _ _) (.bin .dmul a (.lit (.int n)))) b =>
    decimalCompare 8 n true (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .eq (.un (.dkind _ _) (.bin .dmul a (.lit (.int n)))) b =>
    decimalCompare 7 n true (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .lt a (.un (.dkind _ _) (.bin .dmul b (.lit (.int n)))) =>
    decimalCompare 8 n false (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .eq a (.un (.dkind _ _) (.bin .dmul b (.lit (.int n)))) =>
    decimalCompare 7 n false (writeExpr cols (wkind cols a) a) (writeExpr cols (wkind cols b) b)
  | .bin .lt (.un (.dkind _ _) a) b | .bin .lt a (.un (.dkind _ _) b) =>
    call (fn "lt") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b]
  | .bin .eq (.un (.dkind _ _) a) b | .bin .eq a (.un (.dkind _ _) b) =>
    call (fn "equal") [writeExpr cols (wkind cols a) a, writeExpr cols (wkind cols b) b]
  | .un .itof a => obj [("cast", obj [("type", fp64Type), ("input", writeExpr cols .int a)])]
  | .un .toDate a => obj [("cast", obj [("type", obj [("date", obj [("nullability", "NULLABILITY_NULLABLE")])]),
      ("input", writeExpr cols .time a)])]
  | .un .fneg a => call (fn "negate") [writeExpr cols .float a]
  | .un .ftoi a => obj [("cast", obj [("type", i64Type), ("input", writeExpr cols .float a),
      ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]
  | .un (.narrow n) a =>
    let ty := Parse.intTagFor n
    obj [("cast", obj [("type", obj [(ty, obj [("nullability", "NULLABILITY_NULLABLE")])]),
      ("input", writeExpr cols .int a), ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]
  -- `TRY_CAST` (#58).
  | .un .ftoiOrNull a => obj [("cast", obj [("type", i64Type), ("input", writeExpr cols .float a),
      ("failureBehavior", "FAILURE_BEHAVIOR_RETURN_NULL")])]
  | .un (.narrowOrNull n) a =>
    let ty := Parse.intTagFor n
    obj [("cast", obj [("type", obj [(ty, obj [("nullability", "NULLABILITY_NULLABLE")])]),
      ("input", writeExpr cols .int a), ("failureBehavior", "FAILURE_BEHAVIOR_RETURN_NULL")])]
  -- Arithmetic at `n` bits: its integer literals are written at that width,
  -- which is what makes the engine compute at it, and the result is cast to
  -- it, which raises where it does not fit (#202). The parser reads the cast
  -- back as the same `wrap`.
  | .un (.wrap n) (.bin f x y) => checkedNarrow n
    (call (BinFn.anchor f) [narrowLit n x (writeExpr cols .int x), narrowLit n y (writeExpr cols .int y)])
  | .un (.wrap n) (.un .neg x) => checkedNarrow n (call (fn "negate") [narrowLit n x (writeExpr cols .int x)])
  | .un (.wrap _) a => writeExpr cols ctx a (narrow := true)
  -- `overflow` = `SILENT` or `SATURATE` (#241): the arithmetic at the width,
  -- with the option; the parser reads it back as the same `fit`.
  | .un (.fit m n) (.bin .dsub (.lit (.int 0)) x) =>
    fitCall cols (fn "negate") n m.name [(x, writeExpr cols .int x)]
  | .un (.fit m n) (.bin f x y) =>
    fitCall cols (BinFn.anchor f) n m.name [(x, writeExpr cols .int x), (y, writeExpr cols .int y)]
  | .un .widen a => obj [("cast", obj [("type", fp64Type), ("input", writeExpr cols .float a)])]
  | .un (.atUtc inst) a =>
    obj [("cast", obj [("type", kindType (if inst then .timeTz else .time)),
      ("input", writeExpr cols (if inst then .time else .instant) a),
      ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]
  | .un .dtext a | .un .dtextFull a =>
    castTo (obj [("string", obj [("nullability", "NULLABILITY_NULLABLE")])])
      (writeExpr cols (wkind cols a) a)
  -- The decimal at one more digit of precision (D72); the argument as it is otherwise.
  | .un .dwiden a => match (wkind cols a).toKind with
    | .dec p s => castTo (decType (p + 1) s) (writeExpr cols (wkind cols a) a)
    | _ => writeExpr cols (wkind cols a) a
  | .un .itos a => obj [("cast", obj [("type", obj [("string", obj [("nullability", "NULLABILITY_NULLABLE")])]),
      ("input", writeExpr cols .int a), ("failureBehavior", "FAILURE_BEHAVIOR_THROW_EXCEPTION")])]
  | .un (.froundTo d) a =>
    call (fn "round") [writeExpr cols .float a, obj [("literal", obj [("i64", toJson (toString d))])]]
  | .un (.approx k) a =>
    call (fn "sverify_approx") [writeExpr cols .float a, obj [("literal", obj [("i64", toJson (toString k))])]]
  | .un .ffloor a => call (fn "floor") [writeExpr cols .float a]
  | .un .fceil a => call (fn "ceil") [writeExpr cols .float a]
  | .un .fround a => call (fn "round") [writeExpr cols .float a]
  | .un .froundEven a => callOpt (fn "round") [writeExpr cols .float a] "rounding" "TIE_TO_EVEN"
  | .un (.fmath f) a => call (UnFn.anchor (.fmath f)) [writeExpr cols .float a]
  | .un .neg a => call (fn "negate") [writeExpr cols ctx a]
  | .un (.regexMatch p) a =>
    call (fn "array_length") [call (fn "regexp_match") [writeExpr cols .str a, obj [("literal", writeValue (.str p))]]]
  | .un (.datePart p) a =>
    let k := if wkind cols a == .tod then .tod else .time
    call (fn "date_part") [obj [("literal", writeValue (.str p.name))], writeExpr cols k a]
  -- A time of day plus a constant (`temporalArith`): the time plus an interval,
  -- which wraps around midnight.
  -- A constant's time of day is the same, so it is written as a TIME.
  | .un .timeOfDay (.bin .add a (.lit (.int c))) =>
    if let .lit (.tod x) := a then
      call (BinFn.anchor .add) [writeLit .tod (.tod (x % Time.usPerDay)), writeInterval c]
    else if wkind cols a == .tod then call (BinFn.anchor .add) [writeExpr cols .tod a, writeInterval c]
    else obj [("cast", obj [("type", obj [("precisionTime", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]),
      ("input", writeExpr cols .time (.bin .add a (.lit (.int c))))])]
  | .un .timeOfDay a => obj [("cast", obj [("type", obj [("precisionTime", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]), ("input", writeExpr cols .time a)])]
  | .un .asTime a => obj [("cast", obj [("type", obj [("precisionTimestamp", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]), ("input", writeExpr cols .int a)])]
  | .un .dateTime a => obj [("cast", obj [("type", obj [("precisionTimestamp", obj [("precision", toJson 6),
      ("nullability", "NULLABILITY_NULLABLE")])]), ("input", writeExpr cols .date a)])]
  | .un .epochUs a => obj [("cast", obj [("type", i64Type), ("input", writeExpr cols .time a)])]
  | .un (.strftime fmt) a => call (fn "strftime") [writeExpr cols .time a, obj [("literal", writeValue (.str fmt))]]
  | .un (.bucket k o) a => call (fn "date_bin") [writeInterval k, writeExpr cols .time a, writeLit .time (.int o)]
  | .un (.dateTrunc u) a =>
    let k := if wkind cols a == .tod then .tod else .time
    call (fn "date_trunc") [obj [("literal", writeValue (.str u.name))], writeExpr cols k a]
  | .un (.dayPart p) a => call (fn "date_part") [obj [("literal", writeValue (.str p.name))], writeExpr cols .date a]
  | .un (.dayTrunc u) a => call (fn "date_trunc") [obj [("literal", writeValue (.str u.name))], writeExpr cols .date a]
  | .un (.addMonths m t) a => call (fn "add") [writeExpr cols (if t then .time else .date) a, writeMonths m]
  -- The argument's kind from the function, for a bare `NULL` (#96).
  | .un .not a => call (UnFn.anchor .not) [writeExpr cols .bool a]
  | .un .upper a => call (UnFn.anchor .upper) [writeExpr cols .str a]
  | .un .lower a => call (UnFn.anchor .lower) [writeExpr cols .str a]
  | .un .length a => call (UnFn.anchor .length) [writeExpr cols .str a]
  | .un (.raise msg) a => call (fn "sverify_raise") [writeExpr cols (wkind cols a) a, writeLit .str (.str msg)]
  | .un (.replace p r) a => call (fn "replace") [writeExpr cols .str a, writeLit .str (.str p), writeLit .str (.str r)]
  | .un (.regexExtract p g) a =>
    call (fn "regexp_extract") [writeExpr cols .str a, writeLit .str (.str p), writeLit .int (.int g)]
  -- DuckDB's and DataFusion's flags argument: `'g'` replaces every match.
  | .un (.regexReplace p r g) a =>
    call (fn "regexp_replace") ([writeExpr cols .str a, writeLit .str (.str p), writeLit .str (.str r)] ++
      if g then [writeLit .str (.str "g")] else [])
  | .un .md5 a => call (fn "md5") [writeExpr cols .str a]
  | .un .sha256 a => call (fn "sha256") [writeExpr cols .str a]
  -- A reference into the value of `a` (#94).
  | .un (.structField i) a => reference (obj [("structField", obj [("field", toJson i)])])
      (writeExpr cols (wkind cols a) a)
  | .un (.listElement off) a =>
    reference (obj [("listElement", obj [("offset", toJson off)])])
      (writeExpr cols (listWKind (wkind cols a) (.list ctx)) a)
  | .un .cardinality a => call (UnFn.anchor .cardinality) [writeExpr cols (listWKind (wkind cols a) .other) a]
  | .un .flatten a => call (UnFn.anchor .flatten) [writeExpr cols (listWKind (wkind cols a) (.list (listWKind .other ctx))) a]
  | .un f a => call (UnFn.anchor f) [writeExpr cols (wkind cols a) a]
  | .bin f a b =>
    let ka := if isConst a then wkind cols b else wkind cols a
    let kb := if isConst b then wkind cols a else wkind cols b
    match f with
    | .fadd | .fsub | .fmul | .fdiv | .fmod | .fpow | .fatan2 | .flogb =>
      call (BinFn.anchor f) [writeExpr cols .float a, writeExpr cols .float b]
    -- IEEE division (D39): `divide` with `on_division_by_zero` = `IEEE`.
    | .fdivIeee =>
      callOpt (BinFn.anchor .fdiv) [writeExpr cols .float a, writeExpr cols .float b]
        "on_division_by_zero" "IEEE"
    | .add | .sub =>
      -- `timestamp ± constant`: the constant is an interval in microseconds.
      let (ka, kb) := sumKinds (f matches .sub) cols ctx a b
      call (BinFn.anchor f) [writeExpr cols ka a, writeExpr cols kb b]
    -- Days added to a date: an interval of days, or a count of them.
    | .dateAdd => match b with
      | .lit (.int k) => call (fn "add") [writeExpr cols .date a, writeInterval (k * Time.usPerDay)]
      | _ => call (fn "add") [writeExpr cols .date a, call (fn "multiply") [writeExpr cols .int b, writeInterval Time.usPerDay]]
    | .idiv =>
      let args := [(a, writeExpr cols ka a), (b, writeExpr cols kb b)]
      call (BinFn.anchor f) (if narrow then args.map (·.2) else wideArgs cols args)
    | .dateDiff => call (fn "date_diff") [writeExpr cols .date a, writeExpr cols .date b]
    -- `WRAP_FROM_END` is what a plan without the option means.
    | .substr n wrap =>
      let args := [writeExpr cols .str a, writeExpr cols .int b] ++
        (n.map fun n => obj [("literal", writeValue (.int n))]).toList
      if wrap then call (fn "substring") args else callOpt (fn "substring") args "negative_start" "LEFT_OF_BEGINNING"
    | .strRepeat => call (fn "repeat") [writeExpr cols .str a, writeExpr cols .int b]
    | .lt => match ka, kb with
      | .list _, _ | _, .list _ => call (fn "list_lt") [writeExpr cols ka a, writeExpr cols kb b]
      | _, _ => call (BinFn.anchor f) [writeExpr cols ka a, writeExpr cols kb b]
    | .concat | .strpos | .startsWith | .endsWith | .like | .trim _ _ | .ilike | .levenshtein =>
      call (BinFn.anchor f) [writeExpr cols .str a, writeExpr cols .str b]
    -- DuckDB's list functions (#812): a constant list or element takes its
    -- kind from the other operand.
    | .listFn .prepend | .listFn .concat =>
      let kl := listWKind (wkind cols (.bin f a b)) ctx
      let ke := match f, kl with
        | .listFn .prepend, .list k =>
          if isConst a && !k.toKind.isOpen then k else (wkind cols a).orMore k
        | .listFn .prepend, _ => wkind cols a
        | _, _ => kl
      call (BinFn.anchor f) [writeExpr cols ke a, writeExpr cols kl b]
    | .listFn .contains | .listFn .position =>
      let kl := match wkind cols a with
        | .list .other => .list (wkind cols b)
        | k => if isConst a then .list (wkind cols b) else k
      let ke := match kl with
        | .list k => if isConst b then k else wkind cols b
        | _ => wkind cols b
      call (BinFn.anchor f) [writeExpr cols kl a, writeExpr cols ke b]
    -- Lists are written as the conditional they equal (`Expr.eval_greatest`):
    -- the engines order lists otherwise than `lt` (`listLt3`'s undecided).
    | .greatest | .least => match ka, kb with
      | .list _, _ | _, .list _ =>
        let (ja, jb) := (writeExpr cols ka a, writeExpr cols kb b)
        let better := if f matches .greatest then call (fn "list_lt") [ja, jb] else call (fn "list_lt") [jb, ja]
        caseChain (call (UnFn.anchor .isNull) [ja]) jb
          (caseChain (call (UnFn.anchor .isNull) [jb]) ja (caseChain better jb ja))
      -- Two constants are of the context's kind: a date or a timestamp is an
      -- integer to the model, but not to the engines (#381).
      | _, _ =>
        let (ka, kb) := if isConst a && isConst b then (ctx, ctx) else (ka, kb)
        call (BinFn.anchor f) [writeExpr cols ka a, writeExpr cols kb b]
    -- `v IN (o₁, …)` as one `or` of its equalities, which `Parse` reads back
    -- as the same chain: flat, where the chain of `OR`s nests a level per
    -- option (#3370), and `v` written once, where each level would ask the
    -- kind of the chain below it (#1902). Each equality is the one the
    -- chain's own level writes. A `singularOrList` would need its options'
    -- nullability to match `v`'s, which the writer does not know.
    | .or =>
      let dflt := fun (_ : Unit) => call (BinFn.anchor f) [writeExpr cols ka a, writeExpr cols kb b]
      match b with
      | .bin .eq v (.lit o) =>
        let chain := if isConst v || v matches .un (.dkind _ _) _ then none else inOptions v [o] a
        match chain with
        | some os =>
          let k := wkind cols v
          let wv := writeExpr cols k v
          call (BinFn.anchor .or) (os.map fun o => call (BinFn.anchor .eq) [wv, writeLit k o])
        | none => dflt ()
      | _ => dflt ()
    | _ => call (BinFn.anchor f) [writeExpr cols ka a, writeExpr cols kb b]
  -- A double's negation and `ABS` (`Expr.absOf`), as the parser reads `negate`
  -- and `abs` of a double (`Parse.mkFloatCall`): written as those calls, so
  -- that they read back as they were.
  | .ifThen (.bin .eq a (.lit (.float k))) t (.un .fneg e) =>
    if k == FloatCode.nan && t == a && e == a then call (fn "negate") [writeExpr cols .float a]
    else obj [("ifThen", obj [
      ("ifs", Json.arr #[obj [("if", writeExpr cols .bool (.bin .eq a (.lit (.float k)))),
        ("then", writeExpr cols ctx t)]]),
      ("else", writeExpr cols ctx (.un .fneg e))])]
  | .ifThen (.bin .lt a (.lit (.float 0))) (.un .fneg t) e =>
    -- `Expr.absOf`, and the `|x|` of a bound (`Partition.fabsExpr`), which differs on `-0.0` only.
    if t == a && (e == a || e == .ifThen (.bin .eq a (.lit (.float 0))) (.lit (.float 0)) a) &&
        wkind cols a == .float then call (fn "abs") [writeExpr cols .float a]
    else obj [("ifThen", obj [
      ("ifs", Json.arr #[obj [("if", writeExpr cols .bool (.bin .lt a (.lit (.float 0)))),
        ("then", writeExpr cols ctx (.un .fneg t))]]),
      ("else", writeExpr cols ctx e)])]
  -- Integer `//` and `%` with `division_type` = `FLOOR`, as the parser reads
  -- them (`Expr.floorDivOf`, `Expr.floorModOf`): written back as the calls
  -- with the option the plan stated. Polars runs them as its own `//` and
  -- `%`; the SQL writer computes them in truncating operations.
  | .ifThen c t e =>
    let dflt := caseChain (writeExpr cols .bool c) (writeExpr cols ctx t narrow)
      (writeExpr cols ctx e narrow)
    match c, t with
    | .bin .lt a (.lit (.int 0)), .ifThen (.bin .lt (.lit (.int 0)) b) _ _ =>
      let ka := if isConst a then wkind cols b else wkind cols a
      let kb := if isConst b then wkind cols a else wkind cols b
      let args := [(a, writeExpr cols ka a), (b, writeExpr cols kb b)]
      if Expr.ifThen c t e == Expr.floorDivOf a b then
        callOpt (BinFn.anchor .idiv) (if narrow then args.map (·.2) else wideArgs cols args)
          "division_type" "FLOOR"
      else if Expr.ifThen c t e == Expr.floorModOf a b then
        callOpt (BinFn.anchor .imod) (args.map (·.2)) "division_type" "FLOOR"
      else dflt
    | _, _ => dflt
  | .hof f l b =>
    let kl := wkind cols l
    let elem := match kl with | .list k => k | _ => .other
    let inner : Widths := { w with
      bits := l.paramBits (cols.map WKind.toKind) w.bits.get elem.toKind :: w.bits.get }
    let lam := obj [("lambda", obj [
      ("parameters", obj [("types", Json.arr #[kindType elem.toKind]),
        ("nullability", "NULLABILITY_REQUIRED")]),
      ("body", closeRefs 0 (writeExpr (w := inner) (elem :: cols) (wkind (elem :: cols) b) b))])]
    call (HoFn.anchor f) [writeExpr cols kl l, lam]

/-- `baseSchema` of each table: the parsed one, or a placeholder of `i64`
columns for tables the parser never saw. -/
structure Schemas where
  lookup : String → Nat → Json
  /-- Does some entry hold the kinds the source plan declares for a projection of so many
  expressions (`Parse.declaresFor`)? Without one, `declaredKinds` never writes the key. -/
  declaresProjects : Nat → Bool := fun _ => true
  /-- Does a 64-bit call over narrower arguments say its width (`wideArgs`)? Without, the parser
  reads it as narrow, which `Parse.Plan.writtenRoot` asks for. -/
  statesWidths : Bool := true

instance : CoeFun Schemas (fun _ => String → Nat → Json) := ⟨Schemas.lookup⟩

def placeholderSchema (n : Nat) : Json :=
  obj [("names", Json.arr ((List.range n).map fun i => toJson s!"c{i}").toArray),
       ("struct", obj [("types", Json.arr (List.replicate n i64Type).toArray),
                       ("nullability", "NULLABILITY_REQUIRED")])]

/-- Attach an output mapping. It is always put on a `ProjectRel` (other
relations get wrapped in a project with no expressions, which the parser reads
back as the identity), the form every consumer handles. -/
def withCommon (kind : String) (body : List (String × Json)) (emit : Option (List Nat)) : Json :=
  let common (m : List Nat) := ("common", obj [("emit", obj [("outputMapping", toJson m)])])
  match emit with
  | none => obj [(kind, obj body)]
  | some m =>
    if kind == "project" then obj [(kind, obj (common m :: body))]
    else obj [("project", obj [common m, ("input", obj [(kind, obj body)]),
      ("expressions", Json.arr #[])])]

/-- The number of nodes of an expression. -/
def exprSize : Expr → Nat
  | .lit _ | .field _ => 1
  | .un _ a => exprSize a + 1
  | .bin _ a b => exprSize a + exprSize b + 1
  | .ifThen c t e => exprSize c + exprSize t + exprSize e + 1
  | .hof _ l b => exprSize l + exprSize b + 1

/-- The most nodes `declaredKinds` lets a projection's expressions reach. -/
def unbindBudget : Nat := 2048

/-- The kinds the source plan declares for a projection of `es` over `below`
(`Parse.projectKey`), `[]` where it declares none. The plan the writer prints
binds the arguments of nested calls as columns (`Rel.bindArgs`, #821), so the
expressions it projects read them and are not the ones the source plan
declared kinds for: substituting the bound columns back gives those
(`Rel.bindStep_spec`, #2102). The projections below are written back in level
by level, and each level is looked up, since the source plan's own projections
sit under the writer's and the kinds belong to the level above them (#2764).
The search stops where the next level would pass `unbindBudget` nodes: a
binding exists because an argument repeats, so each level can double them
(#2338). -/
def declaredKinds (schemas : Schemas) (cat : Catalog) (fuel : Nat) (below : Rel)
    (es : List Expr) : List Kind :=
  if !schemas.declaresProjects es.length then [] else
  match Parse.schemaKinds (schemas (Parse.projectKey es) 0), fuel, below with
  | [], fuel + 1, .project r ss =>
    let es' := es.map (·.subst ((List.range (r.arity cat)).map .field ++ ss))
    if (es'.map exprSize).foldl (· + ·) 0 > unbindBudget then []
    else declaredKinds schemas cat fuel r es'
  | ks, _, _ => ks

/-- The kinds of a projection's expressions over columns of kinds `ks`:
`wkind`, or the kind the source plan declares where `Parse.projectKey`
records one (a projected `0.0`, timestamp or typed `NULL`, #96). -/
def projKinds (schemas : Schemas) (cat : Catalog) (below : Rel) (ks : List WKind)
    (es : List Expr) : List WKind :=
  let declared := declaredKinds schemas cat 64 below es
  es.zipIdx.map fun (e, i) => match declared[i]? with
    | some k => if k == .other then wkind ks e else .ofKind k
    | none => wkind ks e

/-- A `SUM`'s kind: an integer, or a decimal with ten more digits (#27). -/
def sumKind : WKind → WKind
  | .dec p s => .dec (min 38 (p + 10)) s
  | _ => .int

/-- Does the expression compute with decimals (#27)? Their plans are written
only where they parse back as themselves (`roundtrips`). -/
def _root_.Substrait.Expr.decimalOps : Expr → Bool
  | .lit _ | .field _ => false
  | .un f a =>
    (match f with
      | .decimal _ _ | .dkind _ _ | .dround _ | .dtrunc _ | .ftod _ _ | .dtof _ | .dtext
      | .dtextFull | .dwiden => true
      | _ => false) ||
      a.decimalOps
  | .bin f a b =>
    (match f with | .dadd | .dsub | .dmul | .ddiv | .dmod => true | _ => false) || a.decimalOps ||
      b.decimalOps
  | .ifThen c t e => c.decimalOps || t.decimalOps || e.decimalOps
  | .hof _ l b => l.decimalOps || b.decimalOps

/-- Does some expression of the plan satisfy `p`? -/
def _root_.Substrait.Rel.anyExpr (p : Expr → Bool) : Rel → Bool
  | .read _ | .values _ _ => false
  | .filter r c => r.anyExpr p || p c
  | .project r es => r.anyExpr p || es.any p
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ => r.anyExpr p
  | .cross a b | .unionAll a b => a.anyExpr p || b.anyExpr p
  | .join a b _ on | .semi a b _ on => a.anyExpr p || b.anyExpr p || p on
  | .window r _ _ fns =>
    r.anyExpr p || fns.any (fun | .agg m _ _ => m.exprs.any p | _ => false)
  | .aggregate r gs ms => r.anyExpr p || gs.any p || ms.any fun m => m.exprs.any p

def _root_.Substrait.Rel.decimalOps (r : Rel) : Bool := r.anyExpr Expr.decimalOps

/-- The column kinds of `r`, given the kinds `ka` of its first input and `kb`
of its second, from the schemas the writer uses. -/
def kindsOver (schemas : Schemas) (cat : Catalog) (r : Rel) (ka kb : List WKind) : List WKind :=
  match r with
  | .read t => (Parse.schemaKinds (schemas t (cat t).arity)).map .ofKind
  | .values n rows => (Parse.schemaKinds (schemas (Parse.valuesKey n rows) n)).map .ofKind
  | .filter .. | .fetch .. | .orderBy .. | .distinct _ | .semi .. => ka
  -- A column of NULLs in one input says nothing of the other's kind.
  | .unionAll a b =>
    if ka == kb then ka else
    let (na, nb) := (a.nullCols cat, b.nullCols cat)
    ka.zipIdx.map fun (k, i) =>
      let k' := kb.getD i .other
      if k == .int && nullIn na i && k' != .other then k'
      else if k' == .int && nullIn nb i && k != .other then k
      else widerWKind k k'
  | .project r es => ka ++ projKinds schemas cat r ka es
  | .emit _ m => m.map (ka.getD · .other)
  | .cross .. | .join .. => ka ++ kb
  | .window _ _ _ fns =>
      ka ++ fns.map fun
        | .rowNumber | .rank _ | .denseRank _ | .ntile _ => .int
        | .percentRank _ | .cumeDist _ => .float
        | .lag c _ _ | .lead c _ _ | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ =>
          ka.getD c .other
        | .agg m _ _ => measureKind ka m
  | .aggregate _ gs ms => gs.map (wkind ka) ++ ms.map (measureKind ka)
  | .unnest _ c => ka.set c (match ka.getD c .other with | .list k => k | _ => .other)
where
  measureKind (ks : List WKind) (m : Measure) : WKind := match m.fn with
    | .count | .iavg | .bit _ => .int
    | .sum => sumKind (wkind ks m.arg)
    | .fsum | .avg | .var _ _ | .cov _ | .corr => .float
    | .min | .max | .pick _ | .quantile false _ _ | .mode => wkind ks m.arg
    | .quantile true _ _ => .float
    | .concat _ => .str
    | .collect => .list (wkind ks m.arg)
    | .bbox n => .ofKind (Parse.bbAggKind n)

/-- Column kinds, from the schemas the writer uses. -/
def relKinds (schemas : Schemas) (cat : Catalog) : Rel → List WKind
  | r@(.read _) | r@(.values _ _) => kindsOver schemas cat r [] []
  | r@(.filter a _) | r@(.fetch a _ _) | r@(.orderBy a _) | r@(.distinct a) | r@(.semi a _ _ _)
  | r@(.project a _) | r@(.emit a _) | r@(.window a _ _ _)
  | r@(.aggregate a _ _) | r@(.unnest a _) => kindsOver schemas cat r (relKinds schemas cat a) []
  | r@(.unionAll a b) | r@(.cross a b) | r@(.join a b _ _) =>
      kindsOver schemas cat r (relKinds schemas cat a) (relKinds schemas cat b)

/-- The width of each column of `r` as the parser reads the written plan. A width that only the
source plan declares (`Parse.projectBitsKey`), as for `CAST(a AS BIGINT) AS x`, isn't in the
text and doesn't count. -/
@[instance_reducible]
def Schemas.bits (schemas : Schemas) (cat : Catalog) (r : Rel) : Widths where
  states := schemas.statesWidths
  bits := Thunk.mk fun _ =>
    r.bitsBy Expr.colBits true
      (fun t n => some (schemas t (if n == 0 then (cat t).arity else n))) cat
      (fun r => (relKinds schemas cat r).map WKind.toKind)
      (fun ks bs es => es.map (Expr.colBits ks bs))

#guard letI := Boxes.Ambient.none
  let schemas : Schemas :=
    { lookup := fun _ _ => Parse.nullUnionsSchema, declaresProjects := fun _ => false }
  Parse.nullUnions.all fun r => relKinds schemas (fun _ => ⟨1, []⟩) r == [.dec 9 2]

/-- The expressions among which `e` chooses its value: a `CASE`'s branches, and the operands
of `greatest` and `least`. -/
def _root_.Substrait.Expr.choices : Expr → List Expr
  | .ifThen _ t e => t.choices ++ e.choices
  | .bin .greatest a b | .bin .least a b => a.choices ++ b.choices
  | e => [e]

/-- The column of `cols` in `e` that is written as an integer beside a value of another type,
and that type's name. An engine converts one to the other there, which the model doesn't
(ruling 556): a column of `NULL`s that nothing shows to be one, beside the text `'007'`. -/
def mixedColumn? (cols : List WKind) : Expr → Option (Nat × String)
  | .lit _ | .field _ => none
  | .un _ a => mixedColumn? cols a
  | .bin f a b =>
    here (.bin f a b) <|> mixedColumn? cols a <|> mixedColumn? cols b
  | .ifThen c t e =>
    here (.ifThen c t e) <|> mixedColumn? cols c <|> mixedColumn? cols t <|> mixedColumn? cols e
  | .hof _ l b =>
    mixedColumn? cols l <|> mixedColumn? ((match wkind cols l with | .list k => k | _ => .int) :: cols) b
where
  here (e : Expr) : Option (Nat × String) :=
    match e.choices with
    | [_] => none
    | cs =>
      match cs.findSome? fun
          | .field i => if [WKind.int, .other].contains (cols.getD i .other) then some i else none
          | _ => none with
      | none => none
      | some i => (cs.findSome? fun c => typeName? (wkind cols c)).map (i, ·)
  typeName? : WKind → Option String
    | .str => some "text" | .bool => some "a boolean" | .date => some "a date"
    | .float => some "a double" | .time | .instant | .timeNs | .instantNs => some "a timestamp"
    | .tod => some "a time" | .dec .. => some "a decimal"
    | _ => none

/-- `mixedColumn?` of every expression of a plan, with the column kinds of each node. -/
def mixedColumnIn (schemas : Schemas) (cat : Catalog) :
    Rel → List WKind × Option (Nat × String)
  | r@(.read _) | r@(.values _ _) => (kindsOver schemas cat r [] [], none)
  | r@(.fetch a _ _) | r@(.orderBy a _) | r@(.distinct a) | r@(.emit a _) | r@(.unnest a _) =>
    let (ka, m) := mixedColumnIn schemas cat a
    (kindsOver schemas cat r ka [], m)
  | r@(.filter a c) =>
    let (ka, m) := mixedColumnIn schemas cat a
    (kindsOver schemas cat r ka [], m <|> mixedColumn? ka c)
  | r@(.project a es) =>
    let (ka, m) := mixedColumnIn schemas cat a
    (kindsOver schemas cat r ka [], m <|> es.findSome? (mixedColumn? ka))
  | r@(.aggregate a gs ms) =>
    let (ka, m) := mixedColumnIn schemas cat a
    (kindsOver schemas cat r ka [],
      m <|> (gs ++ ms.flatMap Measure.exprs).findSome? (mixedColumn? ka))
  | r@(.window a _ _ fns) =>
    let (ka, m) := mixedColumnIn schemas cat a
    (kindsOver schemas cat r ka [], m <|> fns.findSome? fun
      | .agg f _ _ => f.exprs.findSome? (mixedColumn? ka)
      -- The column and the default meet, as the branches of a `CASE` do.
      | .lag c _ d | .lead c _ d => mixedColumn? ka (.ifThen (.lit .null) (.field c) (.lit d))
      | _ => none)
  | r@(.cross a b) | r@(.unionAll a b) =>
    let (ka, m) := mixedColumnIn schemas cat a
    let (kb, n) := mixedColumnIn schemas cat b
    (kindsOver schemas cat r ka kb, m <|> n)
  | r@(.join a b _ on) | r@(.semi a b _ on) =>
    let (ka, m) := mixedColumnIn schemas cat a
    let (kb, n) := mixedColumnIn schemas cat b
    (kindsOver schemas cat r ka kb, m <|> n <|> mixedColumn? (ka ++ kb) on)

/-- Why `root` can't be written, if a column of it mixes types (`mixedColumn?`). -/
def mixedRefusal? (schemas : Schemas) (cat : Catalog) (root : Rel) : Option String :=
  (mixedColumnIn schemas cat root).2.map fun (i, ty) =>
    s!"column {i + 1} of a step is an integer or a NULL without a type, and a CASE, COALESCE, \
      GREATEST, LEAST, LAG or LEAD has it beside {ty}: give it that type where it is made, for example \
      CAST(NULL AS VARCHAR) for text"

def writeSortKey [Widths] (cols : List WKind) (k : SortKey) : Json :=
  let dir : Json := if k.clustered then "SORT_DIRECTION_CLUSTERED"
    else if k.nullsOpen && !k.desc then "SORT_DIRECTION_UNSPECIFIED"
    else match k.desc, k.firstNulls with
    | false, true => "SORT_DIRECTION_ASC_NULLS_FIRST"
    | false, false => "SORT_DIRECTION_ASC_NULLS_LAST"
    | true, true => "SORT_DIRECTION_DESC_NULLS_FIRST"
    | true, false => "SORT_DIRECTION_DESC_NULLS_LAST"
  obj [("expr", writeExpr cols .other (.field k.col)), ("direction", dir)]

def writeBound : FrameBound → Json
  | .unboundedPreceding | .unboundedFollowing => obj [("unbounded", obj [])]
  | .preceding 0 => obj [("currentRow", obj [])]
  | .preceding k => obj [("preceding", obj [("offset", toJson (toString k))])]
  | .following k => obj [("following", obj [("offset", toJson (toString k))])]

/-- A measure's argument. A decimal `SUM`'s is marked by `UnFn.decimal` at
its own type (`Parse.parseMeasure`), which the parser adds again (#27). -/
def measureArg [Widths] (cols : List WKind) (m : Measure) : Json :=
  match m.fn, m.arg with
  | .sum, .un (.decimal p s) x =>
    if wkind cols x == .dec p s then writeExpr cols (wkind cols x) x
    else writeExpr cols (wkind cols m.arg) m.arg
  | _, _ => writeExpr cols (wkind cols m.arg) m.arg

/-- Is `c` `NOT arg IS NULL`, or an `AND` of such conditions: the `nulls` shim
applied to a measure that already skips NULLs ANDs a second one on (#4441 W30). -/
def skipsNullsOf (arg : Expr) : Expr → Bool
  | .un .not (.un .isNull a) => a == arg
  | .bin .and a b => skipsNullsOf arg a && skipsNullsOf arg b
  | _ => false

/-- Does a window measure skip its NULLs (ruling 353)? A window measure's only filter is
the `nulls` and `collect` shims' `NOT arg IS NULL` (Substrait's `WindowFunction` has no
filter, so the parser builds none other): `some true` for that filter, or an `AND` of copies
of it (`skipsNullsOf`), which is written
as `null_handling: IGNORE_NULLS`; `some false` for none; `none` for any other filter,
which the window cannot carry (`Rel.windowFiltersWritable`). -/
def windowSkip? (m : Measure) : Option Bool :=
  match m.filter with
  | none => some false
  | some c => if skipsNullsOf m.arg c then some true else none

/-- Does every window measure of the plan carry its filter in the written plan
(`windowSkip?`)? The checker refuses to write a plan where one does not (ruling 353 N1):
it never drops a filter. -/
def _root_.Substrait.Rel.windowFiltersWritable : Rel → Bool
  | .read _ | .values _ _ => true
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .aggregate r _ _ => r.windowFiltersWritable
  | .cross a b | .unionAll a b | .join a b _ _ | .semi a b _ _ =>
    a.windowFiltersWritable && b.windowFiltersWritable
  | .window r _ _ fns => r.windowFiltersWritable &&
    fns.all fun | .agg m _ _ => (windowSkip? m).isSome | _ => true

/-- A window function over input columns of kinds `cols`. -/
def writeWindow [Widths] (cols : List WKind) (part : List Nat) (sort : List SortKey) (f : WinFn) : Json :=
  let col (i : Nat) := writeExpr cols .other (.field i)
  let (anchor, args, fr) : Nat × List Json × Frame := match f with
    | .rowNumber => (fn "row_number", [], .all)
    | .lag c k d | .lead c k d =>
      let base := [col c, writeLit .int (.int k)]
      (fn (if f matches .lag .. then "lag" else "lead"),
        if d == Value.null then base else base ++ [writeLit (cols.getD c .other) d], .all)
    | .rank _ => (fn "rank", [], .all)
    | .denseRank _ => (fn "dense_rank", [], .all)
    | .percentRank _ => (fn "percent_rank", [], .all)
    | .cumeDist _ => (fn "cume_dist", [], .all)
    | .ntile k => (fn "ntile", [writeLit .int (.int k)], .all)
    | .agg m _ fr => (Write.AggFn.anchor m.fn, measureArg cols m ::
        -- `STRING_AGG`'s separator is its second argument (#1915).
        (match m.fn with | .concat sep => [writeLit .str (.str sep)] | _ => []), fr)
    | .firstValue c _ fr => (fn "first_value", [col c], fr)
    | .lastValue c _ fr => (fn "last_value", [col c], fr)
    | .nthValue c n _ fr => (fn "nth_value", [col c, writeLit .int (.int n)], fr)
  obj [("windowFunction", obj ([
    ("functionReference", toJson anchor),
    ("partitions", Json.arr (part.map col).toArray),
    ("sorts", Json.arr (sort.map (writeSortKey cols)).toArray),
    ("arguments", Json.arr (args.map fun a => obj [("value", a)]).toArray),
    ("lowerBound", writeBound fr.lo), ("upperBound", writeBound fr.hi),
    ("boundsType", if fr.range then "BOUNDS_TYPE_RANGE" else "BOUNDS_TYPE_ROWS")] ++
    -- An integer `AVG` says so by its output type (`AggFn.iavg`), and a
    -- variance whether it is of a sample or of a population.
    -- A measure that skips its NULLs says so by `null_handling` (ruling 353).
    (match f with
      | .agg m _ _ =>
        let skip : List Json := if windowSkip? m == some true then
          [obj [("name", "null_handling"), ("preference", Json.arr #["IGNORE_NULLS"])]] else []
        let opts : List Json := (match m.fn with
          | .var sample _ => [obj [("name", "distribution"),
              ("preference", Json.arr #[if sample then "SAMPLE" else "POPULATION"])]]
          | _ => []) ++ skip
        -- A distinct measure says so, and the parser refuses it (#4438).
        (if m.distinct then [("invocation", Json.str "AGGREGATION_INVOCATION_DISTINCT")] else []) ++
        (match m.fn with | .iavg => [("outputType", i64Type)] | _ => []) ++
          (if opts.isEmpty then [] else [("options", Json.arr opts.toArray)])
      | _ => [])))]

/-- An `AggregateRel` measure over input columns of kinds `cols`. -/
def writeMeasure [Widths] (cols : List WKind) (m : Measure) : Json :=
  let arg := measureArg cols m
  let measure := obj [
    ("functionReference", toJson (AggFn.anchor m.fn)),
    ("invocation", if m.distinct then "AGGREGATION_INVOCATION_DISTINCT" else "AGGREGATION_INVOCATION_ALL"),
    -- A two-argument aggregate's `pair x y` is its two arguments (#54).
    ("arguments", match m.arg with
      | .bin .pair x y => Json.arr #[obj [("value", writeExpr cols .float x)],
          obj [("value", writeExpr cols .float y)]]
      -- `STRING_AGG`'s separator is its second argument (#55).
      | _ => match m.fn with
        | .concat sep => Json.arr #[obj [("value", arg)], obj [("value", writeLit .str (.str sep))]]
        -- A quantile's fraction is its second argument, an exact decimal (#53).
        | .quantile _ num scale => Json.arr #[obj [("value", arg)],
            obj [("value", writeLit (.dec (scale + 1) scale) (.dec scale num))]]
        | _ => Json.arr #[obj [("value", arg)]]),
    ("sorts", Json.arr (m.sort.map (writeSortKey cols)).toArray)]
  -- An integer `AVG` says so by its output type (`AggFn.iavg`).
  let measure := if m.fn matches .iavg then measure.setObjVal! "outputType" i64Type else measure
  -- A variance says whether it is of a sample or of a population.
  let measure := match m.fn with
    | .var sample _ => measure.setObjVal! "options" (Json.arr #[obj [("name", "distribution"),
        ("preference", Json.arr #[if sample then "SAMPLE" else "POPULATION"])]])
    | _ => measure
  obj ([("measure", measure)] ++
    (m.filter.map fun c => [("filter", writeExpr cols .bool c)]).getD [])

/-- An `AggregateRel` of the written input `input`, whose columns have kinds
`ks`. -/
def aggregateJson [Widths] (input : Json) (ks : List WKind) (gs : List Expr)
    (ms : List Measure) (out : Option (List Nat)) : Json :=
  let agg := withCommon "aggregate" [
    ("input", input),
    ("groupingExpressions", Json.arr (gs.map fun g => writeExpr ks (wkind ks g) g).toArray),
    ("groupings", if gs.isEmpty then Json.arr #[] else
      Json.arr #[obj [("expressionReferences", toJson (List.range gs.length))]]),
    ("measures", Json.arr (ms.map (writeMeasure ks)).toArray)]
  agg out

/-- The decimal `AVG`s of `Parse.decimalAvgs` (#27): an emit `m` of the
quotients `qs` over an aggregate with `g` groups whose last measures count the
inputs of the `AVG`s' sums. Gives the measures as written, `avg` in place of
those sums, and the emit over their aggregate's columns. -/
def decimalAvgsOf (g : Nat) (ms : List Measure) (qs : List Expr) (m : List Nat) :
    Option (List Measure × List Nat) := do
  let k := qs.length
  if k == 0 || ms.length < k then none
  let n := ms.length - k
  let avgs ← qs.zipIdx.mapM fun (q, j) => match q with
    | .un (.dkind p' s') (.bin .ddiv (.bin .dmul (.field c) (.lit (.int 10000))) (.field c')) =>
      if g ≤ c && c < g + n && c' == g + n + j then
        match ms[c - g]?, ms[n + j]? with
        | some sm, some cm => match sm.fn, sm.arg with
          | .sum, .un (.decimal p s) x =>
            if p' == min 38 (p + 4) && s' == s + 4 && cm == { sm with fn := .count } then
              some (c - g, x)
            else none
          | _, _ => none
        | _, _ => none
      else none
    | _ => none
  let total := g + n + k
  let canon := List.range g ++ (List.range n).map fun i =>
    match avgs.findIdx? (·.1 == i) with
    | some j => total + j
    | none => g + i
  let emit ← m.mapM canon.idxOf?
  let written := (ms.take n).zipIdx.map fun (sm, i) =>
    match avgs.find? (·.1 == i) with
    | some (_, x) => { sm with fn := .avg, arg := x }
    | none => sm
  return (written, emit)

/-- Write a relation; `emit` is an output mapping to put on its `RelCommon`.
Gives its column kinds (`relKinds`) too, so each node's kinds are computed
once, from its inputs', and not again at every node above it (#2904). -/
def writeRelKinds (schemas : Schemas) (cat : Catalog)
    (hint : List WKind := []) : Rel → Option (List Nat) → Json × List WKind
  -- Decimal `AVG`s, written back as `avg` measures (`decimalAvgsOf`).
  | r@(.emit p@(.project a@(.aggregate r' gs ms) qs) m), out =>
    match decimalAvgsOf gs.length ms qs m with
    | some (ms', m') =>
      let (j, kr) := writeRelKinds schemas cat [] r' none
      letI := schemas.bits cat r'
      let kp := kindsOver schemas cat p (kindsOver schemas cat a kr []) []
      (aggregateJson j kr gs ms' (some (match out with
          | none => m'
          | some o => o.map (m'.getD · 0))),
        kindsOver schemas cat r kp [])
    | none =>
      let (j, kp) := writeRelKinds schemas cat (emitHint hint m) p (some (match out with
        | none => m
        | some o => o.map (m.getD · 0)))
      (j, kindsOver schemas cat r kp [])
  | r@(.emit p m), out =>
    let (j, kp) := writeRelKinds schemas cat (emitHint hint m) p (some (match out with
      | none => m
      | some o => o.map (m.getD · 0)))
    (j, kindsOver schemas cat r kp [])
  | r@(.read t), out => (withCommon "read" [
      ("baseSchema", schemas t (cat t).arity),
      ("namedTable", obj [("names", toJson (t.splitOn "."))])] out, kindsOver schemas cat r [] [])
  | .values n rows, out =>
    -- The parsed `baseSchema`, and literals of its types: DataFusion checks
    -- the rows against the schema.
    let s := schemas (Parse.valuesKey n rows) n
    let tys := (s.getObjVal? "struct" >>= (·.getObjValAs? (Array Json) "types")).toOption.getD #[]
    (withCommon "read" [
      ("baseSchema", s),
      ("virtualTable", obj [("expressions", Json.arr (rows.map fun row =>
        obj [("fields", Json.arr (row.zipIdx.map fun (v, i) =>
          valuesLit (tys.getD i i64Type) v).toArray)]).toArray)])] out,
      (Parse.schemaKinds s).map .ofKind)
  | .filter r c, out =>
    letI := schemas.bits cat r
    let (j, ks) := writeRelKinds schemas cat hint r none
    (withCommon "filter" [("input", j), ("condition", writeExpr ks .bool c)] out, ks)
  | .project r es, out =>
    letI := schemas.bits cat r
    let (j, ks) := writeRelKinds schemas cat (hint.take (r.arity cat)) r none
    let pks := projKinds schemas cat r ks es
    (withCommon "project" [
      ("input", j),
      ("expressions", Json.arr ((es.zip pks).zipIdx.map fun ((e, k), i) =>
        writeExpr ks (if k == .other then hint.getD (ks.length + i) .other else k) e).toArray)] out,
      ks ++ pks)
  | .cross a b, out =>
    let (ja, ka) := writeRelKinds schemas cat (hint.take (a.arity cat)) a none
    let (jb, kb) := writeRelKinds schemas cat (hint.drop (a.arity cat)) b none
    (withCommon "cross" [("left", ja), ("right", jb)] out, ka ++ kb)
  | .join a b ty on, out =>
    letI := schemas.bits cat (.cross a b)
    let (ja, ka) := writeRelKinds schemas cat (hint.take (a.arity cat)) a none
    let (jb, kb) := writeRelKinds schemas cat (hint.drop (a.arity cat)) b none
    (withCommon "join" [
      ("left", ja), ("right", jb),
      ("expression", writeExpr (ka ++ kb) .bool on),
      ("type", match ty with | .inner => "JOIN_TYPE_INNER" | .left => "JOIN_TYPE_LEFT")] out,
      ka ++ kb)
  -- The current encoding, `offsetExpr`/`countExpr`: DataFusion's protobuf no
  -- longer has the deprecated `offset`/`count`.
  | .fetch r off cnt, out =>
    let (j, ks) := writeRelKinds schemas cat hint r none
    (withCommon "fetch" ([
      ("input", j),
      ("offsetExpr", obj [("literal", writeValue (.int off))])] ++
      (cnt.map fun c => [("countExpr", obj [("literal", writeValue (.int c))])]).getD []) out, ks)
  -- A branch's bare `NULL`s take the other branch's column kinds: a FULL
  -- JOIN's padding (#96). Each branch's kinds are
  -- needed before the other is written, so they come from `relKinds`.
  | r@(.unionAll a b), out =>
    let (ja, ka) := writeRelKinds schemas cat (relKinds schemas cat b) a none
    let (jb, kb) := writeRelKinds schemas cat ka b none
    (withCommon "set" [
      ("inputs", Json.arr #[ja, jb]),
      ("op", "SET_OP_UNION_ALL")] out, kindsOver schemas cat r ka kb)
  | .semi a b anti on, out =>
    letI := schemas.bits cat (.cross a b)
    let (ja, ka) := writeRelKinds schemas cat hint a none
    let (jb, kb) := writeRelKinds schemas cat [] b none
    (withCommon "join" [
      ("left", ja), ("right", jb),
      ("expression", writeExpr (ka ++ kb) .bool on),
      ("type", if anti then "JOIN_TYPE_LEFT_ANTI" else "JOIN_TYPE_LEFT_SEMI")] out, ka)
  | .orderBy r keys, out =>
    letI := schemas.bits cat r
    let (j, ks) := writeRelKinds schemas cat hint r none
    (withCommon "sort" [("input", j), ("sorts", Json.arr (keys.map (writeSortKey ks)).toArray)] out,
      ks)
  -- Grouping by every column, with no measures.
  | .distinct r, out =>
    letI := schemas.bits cat r
    let (j, ks) := writeRelKinds schemas cat hint r none
    (withCommon "aggregate" [
      ("input", j),
      ("groupingExpressions", Json.arr ((List.range ks.length).map fun i =>
        writeExpr ks .other (.field i)).toArray),
      ("groupings", Json.arr #[obj [("expressionReferences",
        Json.arr ((List.range ks.length).map toJson).toArray)]])] out, ks)
  | r@(.aggregate r' gs ms), out =>
    letI := schemas.bits cat r'
    let (j, ks) := writeRelKinds schemas cat [] r' none
    (aggregateJson j ks gs ms out, kindsOver schemas cat r ks [])
  | r@(.unnest r' c), out =>
    let (j, ks) := writeRelKinds schemas cat [] r' none
    (withCommon "extensionSingle" [
      ("input", j),
      ("detail", obj [("@type", "type.googleapis.com/sverify.Unnest"), ("column", toJson c)])] out,
      kindsOver schemas cat r ks [])
  | r@(.window r' part sort fns), out =>
    letI := schemas.bits cat r'
    let (j, ks) := writeRelKinds schemas cat (hint.take (r'.arity cat)) r' none
    (withCommon "project" [
      ("input", j),
      ("expressions", Json.arr (fns.map (writeWindow ks part sort)).toArray)] out,
      kindsOver schemas cat r ks [])
where
  /-- The hint for an emit's input: its column `c` is emitted at `m.idxOf c`,
  and a column it doesn't emit has none. -/
  emitHint (hint : List WKind) (m : List Nat) : List WKind :=
    (List.range (m.foldl (fun n c => max n (c + 1)) 0)).map fun c =>
      ((m.idxOf? c).bind (hint[·]?)).getD .other

/-- Write a relation; `emit` is an output mapping to put on its `RelCommon`. -/
def writeRel (schemas : Schemas) (cat : Catalog) (hint : List WKind := []) (r : Rel)
    (emit : Option (List Nat)) : Json :=
  (writeRelKinds schemas cat hint r emit).1

/-- The function anchors a written relation calls (`functionReference`). -/
partial def usedAnchors : Json → List Nat
  | .arr xs => xs.toList.flatMap usedAnchors
  | .obj kvs => (Parse.entries kvs).flatMap fun (key, v) =>
      if key == "functionReference" then (v.getNat?.toOption.toList) else usedAnchors v
  | _ => []

/-- A plan with its relation, declaring the functions it calls and no others
(#1787 item 5: the table holds 152). The parser refuses a reference to an
undeclared anchor, so `roundtrips` fails on a missing one. -/
def writePlan (schemas : Schemas) (cat : Catalog) (root : Rel) (names : List String) : Json :=
  let rel := writeRel schemas cat [] root none
  let used := usedAnchors rel
  let declared := functions.filter fun (a, _) => used.contains a
  obj [
    -- The black boxes' URN (#325), always: a plan's digest keeps it
    -- (`sverify.incremental.plan_digest`). The other functions are Substrait's own.
    ("extensionUrns", Json.arr #[obj [("extensionUrnAnchor", toJson 1),
      ("urn", toJson BlackBox.blackBoxUrn)]]),
    ("extensions", Json.arr (declared.map fun (a, n) => obj [("extensionFunction", obj ([
      ("functionAnchor", toJson a), ("name", toJson n)] ++
      if blackBoxFns.contains (a, n) then [("extensionUrnReference", toJson 1)] else []))]).toArray),
    ("relations", Json.arr #[obj [("root", obj [("input", rel), ("names", toJson names)])]])]

/-- Schemas recorded by the parser, falling back to placeholders. -/
def planSchemas (p : Parse.Plan) : Schemas where
  lookup t n := match p.tables.lookup t with
    | some (_, s) => s
    | none => placeholderSchema n
  declaresProjects := Parse.declaresFor p.tables "$project"

/-- `root` in the writer's JSON, where the parser reads it back as `root`
(#4260). The writer guesses the kinds of what the parser never saw, such as a
bare `NULL` a rewrite left, and the parser types each
function by its arguments' kinds, so a wrong guess would change what the plan
computes: a double `SUM` read back as an integer one. Nor is one written that
`mixedRefusal?` refuses. A plan the checker built
rather than parsed (a rewrite, a plan to run) is written through this. -/
def writeReadBack (schemas : Schemas) (cat : Catalog) (root : Rel) (names : List String) :
    Option Json :=
  if (mixedRefusal? schemas cat root).isSome then none else
  let j := writePlan schemas cat root names
  match Parse.parsePlan j.compress .either with
  | .ok p => if p.root == root then some j else none
  | .error _ => none

-- 64-bit arithmetic over narrower columns reads back as it was in `--write-engine`, wherever
-- it stands: the engines' plan was checked at the columns' width (#5543). Narrow arithmetic
-- keeps its check, which a `CASE` around it has inside, on the division (#5552).
#guard letI := Boxes.Ambient.none
  let ty (t : String) := obj [(t, obj [("nullability", "NULLABILITY_NULLABLE")])]
  let schemas : Schemas := { lookup := fun _ _ => obj [("names", toJson ["a", "b", "c"]),
    ("struct", obj [("types", Json.arr #[ty "i32", ty "i16", ty "i64"]),
      ("nullability", "NULLABILITY_REQUIRED")])] }
  let (a, b) : Expr × Expr := (.field 0, .field 1)
  let sum : Expr := .bin .add a b
  let es : List Expr := [sum, .bin .sub a b, .bin .mul b b, .un (.wrap 32) (.bin .idiv a b), .un .neg a,
    .bin .add (.bin .imod a b) b, .bin .mul (Expr.floorModOf a b) a, .bin .add (.field 2) a,
    .ifThen (.bin .lt a b) sum (.lit (.int 0)), .un (.wrap 32) sum, .un (.wrap 16) (.un .neg b),
    .bin .add (.un (.wrap 32) sum) a, .un (.wrap 32) (.bin .add (.un (.wrap 32) sum) b)]
  -- Every form of a division, 64-bit and checked at its operands' width (#5552).
  let nullOnZero := Parse.divByZero "NULL" false
  let divs : List Expr := [.bin .idiv a b, Expr.floorDivOf a b, nullOnZero (.bin .idiv) a b,
    nullOnZero Expr.floorDivOf a b]
  let c : Expr := .field 2
  let es := es ++ divs ++ [.un (.wrap 32) (Expr.floorDivOf a b), .un (.narrow 32) (.bin .idiv b b),
    nullOnZero (.bin .idiv) (nullOnZero (.bin .idiv) a b) b,
    nullOnZero (.bin .idiv) a c, nullOnZero (.bin .idiv) c a, nullOnZero (.bin .idiv) a (.lit (.int 2)),
    .bin .imod a b, Expr.floorModOf a b, nullOnZero Expr.floorModOf a b,
    .un (.fit .silent .i64) (.bin .dadd a a), .un (.fit .silent .i32) (.bin .dadd a a),
    .un (.fit .saturate .i64) (.bin .dmul a b), .un (.fit .saturate .i32) (.bin .dmul a b),
    .un (.fit .silent .i16) (.bin .dsub (.lit (.int 0)) b), .un (.fit .saturate .i64) (.bin .dsub (.lit (.int 0)) a)]
  let inside (n : Nat) (div : Expr → Expr → Expr) (x y : Expr) : Expr × Expr :=
    (.un (.wrap n) (nullOnZero div x y), nullOnZero (fun x y => .un (.wrap n) (div x y)) x y)
  let checked := inside 32 (.bin .idiv) a b
  let es := es.map (fun e => (e, e)) ++ [checked, inside 32 Expr.floorDivOf a b,
    (nullOnZero (.bin .idiv) checked.1 b, nullOnZero (.bin .idiv) checked.2 b), inside 16 (.bin .idiv) b b, inside 32 (.bin .idiv) (.un (.wrap 32) (.bin .idiv a b)) b]
  let t : Rel := .read "t"
  let cat : Catalog := Parse.tablesCatalog [("t", 3, schemas "t" 3)]
  es.all fun (e, e') =>
    let back (n : Nat) (plan : Expr → Rel) : Bool :=
      match Parse.parsePlan (writePlan schemas cat (plan e) (List.replicate n "q")).compress .written with
      | .ok p => p.root == plan e'
      | .error _ => false
    back 1 (fun e => .aggregate t [] [{ fn := .max, arg := e }]) &&
    back 2 (fun e => .aggregate t [e] [{ fn := .count, arg := a }]) &&
    back 1 (fun e => .emit (.project (.emit (.project t [e]) [3]) [.bin .add (.field 0) (.field 0)]) [1]) &&
    back 3 (fun e => .filter t (.bin .lt e (.lit (.int 5))))

-- A cast around 64-bit arithmetic keeps its own width as the only check (ruling 543). `wrap n` and
-- `narrow n` of a sum have one text, which reads as `wrap n` over operands of `n` bits and as
-- `narrow n` over others: the two check the same range.
#guard letI := Boxes.Ambient.none
  let ty (t : String) := obj [(t, obj [("nullability", "NULLABILITY_NULLABLE")])]
  let schemas : Schemas := { lookup := fun _ _ => obj [("names", toJson ["a", "b"]),
    ("struct", obj [("types", Json.arr #[ty "i32", ty "i16"]),
      ("nullability", "NULLABILITY_REQUIRED")])] }
  let cat : Catalog := Parse.tablesCatalog [("t", 2, schemas "t" 2)]
  let plan (e : Expr) : Rel := .aggregate (.read "t") [] [{ fn := .max, arg := e }]
  let reads (e e' : Expr) : Bool :=
    match Parse.parsePlan (writePlan schemas cat (plan e) ["q"]).compress .written with
    | .ok p => p.root == plan e'
    | .error _ => false
  let (a, b) : Expr × Expr := (.bin .add (.field 0) (.field 0), .bin .add (.field 1) (.field 1))
  let wrap (n : Nat) (e : Expr) : Expr := .un (.wrap n) e
  let narrow (n : Nat) (e : Expr) : Expr := .un (.narrow n) e
  [narrow 32 b, narrow 16 a, narrow 8 b, narrow 16 (wrap 32 a), narrow 32 (wrap 16 b),
    narrow 16 (wrap 16 b), .un (.narrowOrNull 32) a, .un (.narrowOrNull 32) b].all
      (fun e => reads e e) &&
    reads (narrow 32 a) (wrap 32 a) && reads (wrap 32 b) (narrow 32 b)

/-- Does writing `p.root` and parsing it back give the same plan? With `statesWidths` false, also
where no call says that it is wider than its arguments. -/
def roundtrips (p : Parse.Plan) (statesWidths : Bool := true) : Bool :=
  let json := writePlan { planSchemas p with statesWidths } p.catalog p.root p.names
  match Parse.parsePlan json.compress .either with
  | .ok p' => p'.root == p.root && p'.names == p.names
  | .error _ => false

/-! ## Delta plans for an engine -/

def deltaName (t : String) : String := t ++ "$delta"

/-- In any case, as an engine may read names without it. -/
def isDeltaName (t : String) : Bool := t.toLower.endsWith "$delta"

/-- Whether the `baseSchema` names a column as the weight of a change, in any case
(`isDeltaName`). -/
def hasWeight (base : Json) : Bool :=
  match base.getObjValAs? (Array String) "names" with
  | .ok ns => ns.any (·.toLower == "__weight") | .error _ => false

/-- Change tables have the base table's columns plus a trailing `__weight`. -/
def deltaSchema (base : Json) : Json :=
  let names := match base.getObjValAs? (Array String) "names" with
    | .ok ns => ns.push "__weight" | .error _ => #["__weight"]
  let st := (base.getObjVal? "struct").toOption.getD (obj [])
  let types := match st.getObjValAs? (Array Json) "types" with
    | .ok ts => ts.push i64Type | .error _ => #[i64Type]
  obj [("names", toJson names),
       ("struct", obj [("types", Json.arr types), ("nullability", "NULLABILITY_REQUIRED")])]

/-- The arity catalog `Rel.weighted_eval` is stated over: change tables
have their base table's arity (the weight column is not counted). -/
def deltaCatalog (p : Parse.Plan) : Catalog := fun t =>
  if isDeltaName t then p.catalog (t.dropEnd 6).toString else p.catalog t

/-- The virtual tables a plan reads: their arity and rows. -/
def virtualTables : Rel → List (Nat × Relation)
  | .values n rows => [(n, rows)]
  | .read _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _
  | .distinct r | .unnest r _ | .aggregate r _ _ => virtualTables r
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => virtualTables a ++ virtualTables b

/-- The delta plan `d` (`Rel.delta`) as the engine runs it: after the
weight-column encoding (`Rel.weighted_eval`), over the engine's tables. -/
def writeDeltaPlan (p : Parse.Plan) (d : Rel) : Json :=
  let base := planSchemas p
  -- A virtual table's schema is found by its rows, and `Rel.weighted` adds the weight to each.
  let weighted := (virtualTables d).map fun (n, rows) =>
    (Parse.valuesKey (n + 1) (rows.map (· ++ [.int 1])),
      deltaSchema (base (Parse.valuesKey n rows) n))
  let schemas : Schemas := { base with
    lookup t n := if isDeltaName t then deltaSchema (base (t.dropEnd 6).toString (n - 1))
      else (weighted.lookup t).getD (base t n) }
  -- The engine's tables: change tables have one more (weight) column.
  let engineCat : Catalog := fun t =>
    let c := deltaCatalog p t
    if isDeltaName t then ⟨c.arity + 1, []⟩ else c
  writePlan schemas engineCat (d.weighted (deltaCatalog p) isDeltaName) (p.names ++ ["__weight"])

/-! ### A window measure's filter, written and read back (ruling 353 N3) -/

section WindowFilter
open Lean (Json)

/-- A window measure written and parsed back. -/
private def windowBack (f : WinFn) : Parse.J (List WinFn) := do
  let some w := (letI : Widths := { bits := [64] }; writeWindow [.int] [] [] f).getObjVal? "windowFunction" |>.toOption
    | throw "no windowFunction"
  let (_, _, fs, _) ← Parse.parseWindow functions [.int] [] w
  return fs

private def skipped (fn : AggFn) : Measure :=
  { fn, arg := .field 0, filter := some (.un .not (.un .isNull (.field 0))) }

-- `first` and `last` with the shims' filter come back with it, and unfiltered without one. (No
-- window `list` parses, so none is written.)
private def comesBack (f : WinFn) : Bool :=
  match windowBack f with
  | .ok fs => fs == [f]
  | .error _ => false

#guard letI := Boxes.Ambient.none; [AggFn.pick false, .pick true].all fun fn =>
  comesBack (.agg (skipped fn) [] .all) && comesBack (.agg { skipped fn with filter := none } [] .all)
-- Another filter is not written: the checker refuses the plan (`windowFiltersWritable`).
#guard letI := Boxes.Ambient.none
  !(Rel.window (.read "t") [] [] [.agg { skipped (.pick false) with filter := some (.field 0) } [] .all]).windowFiltersWritable &&
    (Rel.window (.read "t") [] [] [.agg (skipped (.pick false)) [] .all]).windowFiltersWritable

end WindowFilter

end Substrait.Write
