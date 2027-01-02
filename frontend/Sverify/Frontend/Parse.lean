import Lean.Data.Json
import Sverify.Analysis.Keys
import Sverify.Core.Functions
import Sverify.Core.Options
import Sverify.Core.Kinds
import Sverify.Core.NoDouble
import Sverify.Frontend.Guard
import Sverify.Frontend.GuardedColumns
import Sverify.Frontend.NullForm

/-!
# Parsing Substrait JSON plans

Reads the protobuf-JSON encoding of a Substrait `Plan` (as produced by e.g.
DataFusion's Substrait producer) into `Rel`.

The parser is **unverified, trusted code**: theorems about `Rel` say nothing
about whether this file translates a plan faithfully. Anything outside the
modelled fragment is rejected with an error rather than approximated.

Protobuf-JSON details that matter here:
* fields at their default value are omitted (e.g. `"field": 0` disappears);
* 64-bit integers are encoded as strings (`"i64": "42"`).
-/

namespace Substrait.Parse

open Lean (Json)

abbrev J := Except String

/-- Named tables seen while parsing: arity and the original `baseSchema`
JSON (kept so plans can be written back out). Virtual tables are recorded
too, under `valuesKey`, so that their column kinds are known. -/
abbrev Tables := List (String × Nat × Json)

/-- `n` in base 2⁶⁴, its digits in decimal, most significant first,
separated by `.`. A double's code has hundreds of decimal digits, which
`toString` finds one division by ten at a time. -/
def natKey (n : Nat) : String :=
  if n < 18446744073709551616 then toString n
  else natKey (n / 18446744073709551616) ++ "." ++ toString (n % 18446744073709551616)
termination_by n
decreasing_by exact Nat.div_lt_self (by omega) (by decide)

/-- A value as a string, one per value: each form starts with its tag, an
integer ends with `;` and a string or list gives its length first, so no
encoding is a prefix of another's. It keys virtual tables (`valuesKey`),
where `reprStr` took half of a small plan's check (#825). -/
def valueKey : Value → String
  | .null => "n"
  | .bool b => if b then "t" else "f"
  | .int i => s!"i{intKey i}"
  | .float i => s!"d{intKey i}"
  | .date i => s!"D{intKey i}"
  | .ts i => s!"T{intKey i}"
  | .tod i => s!"o{intKey i}"
  | .dec sc i => s!"m{sc}:{intKey i}"
  | .str s => s!"s{s.length}:{s}"
  | .list vs => s!"l{vs.length}:" ++ String.join (vs.attach.map fun ⟨v, _⟩ => valueKey v)
  | .struct vs => s!"r{vs.length}:" ++ String.join (vs.attach.map fun ⟨v, _⟩ => valueKey v)
where
  intKey (i : Int) : String := s!"{if i < 0 then "-" else ""}{natKey i.natAbs};"

/-- The entry of a virtual table in `Tables`; the parser refuses a plan's
table named so (`isInternalKey`). -/
def valuesKey (n : Nat) (rows : Relation) : String :=
  s!"$values {n} {rows.length}:" ++
    String.join (rows.map fun row => s!"{row.length}:" ++ String.join (row.map valueKey))

/-- The entry in `Tables` of the kinds a projection's source plan declares for
its expressions, where they say more than `Expr.kind`: the model has a
timestamp, a double's `0.0` and a typed `NULL` as plain values (#96). Its
`baseSchema` has one type per expression, `{}` where `Expr.kind` holds. -/
def projectKey (es : List Expr) : String :=
  s!"$project {es.length}:" ++ String.join (es.map exprKey)
where
  /-- An expression as a string, as `valueKey` writes a value: a tag, a
  function by its `reprStr` with its length first, and the operands' keys.
  `reprStr` of the expression printed every double's code in decimal and
  pretty-printed the tree, and the writer and the parser look a projection
  up at every node above it: most of a nested double expression's check
  (#1952). -/
  exprKey : Expr → String
    | .lit v => "l" ++ valueKey v
    | .field i => s!"c{i};"
    | .un f a => "u" ++ fnKey (reprStr f) ++ exprKey a
    | .bin f a b => "b" ++ fnKey (reprStr f) ++ exprKey a ++ exprKey b
    | .ifThen c t e => "i" ++ exprKey c ++ exprKey t ++ exprKey e
    | .hof f l b => "h" ++ fnKey (reprStr f) ++ exprKey l ++ exprKey b
  fnKey (s : String) : String := s!"{s.length}:{s}"

/-- An entry of `Tables` that is not a named table: the keys `valuesKey`,
`projectKey` and `projectBitsKey` write, each a word after `$` and then a
space. The parser refuses a plan's table named so; sverify's own plans name
tables `$merge_a` and the like, which stay plain names. -/
def isInternalKey (t : String) : Bool :=
  ["$values ", "$project ", "$projectBits "].any fun (p : String) => t.startsWith p

/-- Does some entry hold what the source plan declares for a projection of `n` expressions, under
a key that begins with the word `tag` (`projectKey`, `projectBitsKey`)? The key itself holds every
expression, and a projection is looked up at every node above it, so it is written only where this
holds (#1952, #2904, #6237). -/
def declaresFor (tables : Tables) (tag : String) (n : Nat) : Bool :=
  let start := s!"{tag} {n}:"
  tables.any (·.1.startsWith start)

abbrev P := StateT Tables J

/-- The value under `k`, `none` where `j` has none or is no object. `getObjVal?` writes an error's
text for each name it doesn't find, and a type is asked for up to 25 names. -/
def member? : Json → String → Option Json
  | .obj kvs, k => kvs.get? k
  | _, _ => none

theorem member?_eq (j : Json) (k : String) : member? j k = (j.getObjVal? k).toOption := by
  cases j with
  | obj kvs => simp only [member?, Json.getObjVal?]; cases kvs.get? k <;> rfl
  | _ => rfl

/-- Present, non-null field. -/
def field? (j : Json) (k : String) : Option Json := (member? j k).filter (!·.isNull)

def field (j : Json) (k : String) : J Json :=
  match field? j k with
  | some v => pure v
  | none => throw s!"missing field '{k}' in {j.compress}"

def arrD (j : Json) (k : String) : J (List Json) :=
  match field? j k with
  | some v => return (← v.getArr?).toList
  | none => pure []

/-- The array at `k` of a request to the checker, empty where the request has no such field.
Anything else there, `null` too, is an error: read as empty, it would drop what the caller asked
to be proved (#3533). -/
def requestArr (j : Json) (k : String) : J (List Json) :=
  match j.getObjVal? k with
  | .ok (.arr xs) => pure xs.toList
  | .ok v => throw s!"'{k}' must be an array, got {(v.compress.take 80).toString}"
  | .error _ => pure []

#guard ((requestArr (Json.mkObj []) "ensures").toOption.map (·.length)) == some 0
#guard ((requestArr (Json.mkObj [("ensures", Json.arr #[])]) "ensures").toOption.map (·.length)) == some 0
#guard [Json.null, Json.mkObj [], Json.str "x"].all fun v =>
  !(requestArr (Json.mkObj [("ensures", v)]) "ensures").isOk

def getInt (j : Json) : J Int :=
  match j with
  | .str s => match s.toInt? with
    | some i => pure i
    | none => throw s!"expected integer, got \"{s}\""
  | _ => j.getInt?

def getNat (j : Json) : J Nat := do
  let i ← getInt j
  if i < 0 then throw s!"expected non-negative integer, got {i}" else pure i.toNat

/-- Integer field that proto3 may omit when it is zero. -/
def natD (j : Json) (k : String) : J Nat :=
  (field? j k).elim (pure 0) getNat

/-- The member that is set in a protobuf `oneof`. -/
def oneof (what : String) (j : Json) (keys : List String) : J (String × Json) :=
  match keys.findSome? fun k => (field? j k).map (k, ·) with
  | some r => pure r
  | none =>
    let shown := j.compress
    let shown := if shown.length > 80 then (shown.take 80).toString ++ "…" else shown
    throw s!"unsupported {what}: {shown}"

/-- **Refuses a field of `j` that the parser doesn't read** (#6406): `known` names those it reads
and those that change no result. Read as absent, a field gives the plan another meaning. An empty
one states nothing. -/
def onlyFields (what : String) (j : Json) (known : List String) : J Unit :=
  match j with
  | .obj kvs => kvs.toList.forM fun (k, v) =>
      if known.contains k || v == .null || v == .arr #[] then pure ()
      else throw s!"{what}: the field '{k}' is not supported"
  | _ => throw s!"{what}: expected an object, got {(j.compress.take 80).toString}"

/-- An extension of `j`, at `key`, that only gives hints. An `enhancement` changes what a relation
means, so a plan that has one is refused. -/
def onlyHints (what : String) (j : Json) (key : String := "advancedExtension") : J Unit :=
  match field? j key with
  | some x => onlyFields s!"{what}'s {key}" x ["optimization"]
  | none => pure ()

#guard (onlyFields "x" (Json.mkObj [("a", 1), ("b", .null), ("c", .arr #[])]) ["a"]).isOk
#guard !(onlyFields "x" (Json.mkObj [("a", 1), ("b", 0)]) ["a"]).isOk && !(onlyFields "x" 1 []).isOk

/-- A call takes its input's rows and gives its result, in one phase. Another phase takes or gives an
intermediate state. Substrait reads an unspecified phase as `INTERMEDIATE_TO_RESULT`, and sverify
reads it as the whole aggregation, which is what producers that leave it out mean. -/
def checkPhase (call : Json) : J Unit :=
  match field? call "phase" with
  | none | some (.str "AGGREGATION_PHASE_INITIAL_TO_RESULT")
  | some (.str "AGGREGATION_PHASE_UNSPECIFIED") => pure ()
  | some p => throw s!"unsupported aggregation phase: {p.compress}"

/-- The fields of a relation of each kind that `parseRel` reads, beside those every kind has. A
`bestEffortFilter` may be ignored. -/
def relFields : String → List String
  | "read" => ["baseSchema", "filter", "bestEffortFilter", "projection", "namedTable", "virtualTable"]
  | "filter" => ["input", "condition"]
  | "project" => ["input", "expressions"]
  | "cross" => ["left", "right"]
  | "join" => ["left", "right", "expression", "postJoinFilter", "type"]
  | "fetch" => ["input", "offset", "offsetExpr", "count", "countExpr"]
  | "set" => ["inputs", "op"]
  | "sort" => ["input", "sorts"]
  | "aggregate" => ["input", "groupings", "measures", "groupingExpressions"]
  | "extensionSingle" => ["input", "detail"]
  | _ => []

/-- `parseRel` reads every field of the relation, or the field changes no result. -/
def checkRelFields (kind : String) (r : Json) : J Unit := do
  let what := s!"a relation '{kind}'"
  onlyFields what r (["common", "advancedExtension"] ++ relFields kind)
  onlyHints what r
  if let some c := field? r "common" then
    onlyFields s!"{what}'s common" c ["direct", "emit", "hint", "relAnchor", "advancedExtension"]
    onlyHints s!"{what}'s common" c

/-- Is `urn` an extension of Substrait's or of sverify's own? -/
def knownUrn (urn : String) : Bool :=
  urn.startsWith "extension:io.substrait:" || urn.startsWith "extension:io.sverify:"

/-- Function anchors declared in `extensions`, mapped to their base name
(`"lt:i64_i64"` ↦ `"lt"`). The parser reads a function by its name, so one declared under another
producer's URN is refused: it may mean something else (#6433). sverify's own requests declare a URN
for black boxes only, so a function without one, or whose reference no list declares, is read. That
a function's URN is the one Substrait gives it is checked where a plan is imported
(`Report.from_substrait`). -/
def parseExtensions (plan : Json) : J (List (Nat × String)) := do
  let urns ← (← arrD plan "extensionUrns").mapM fun u => do
    pure (← natD u "extensionUrnAnchor", ((field? u "urn").bind (·.getStr?.toOption)).getD "")
  let exts ← arrD plan "extensions"
  exts.filterMapM fun e => do
    match field? e "extensionFunction" with
    | none => pure none
    | some f =>
      let name ← (← field f "name").getStr?
      let ref ← natD f "extensionUrnReference"
      if let some (_, urn) := urns.find? fun (a, urn) => a == ref && !knownUrn urn then
        throw s!"the function '{name}' is from the extension '{urn}', which sverify doesn't know"
      pure (some (← natD f "functionAnchor", name))

/-- `"lt:i64_i64"` ↦ `"lt"` -/
def baseName (name : String) : String := (name.splitOn ":").head!

/-- The argument types of a signature, `"add:date_iday"` ↦ `["date", "iday"]`;
empty for a bare name (DataFusion's producer and sverify's write those). -/
def sigTokens (name : String) : List String :=
  match name.splitOn ":" with
  | [_, sig] => if sig.isEmpty then [] else sig.splitOn "_"
  | _ => []

/-! ## Column kinds

Doubles, timestamps and dates all become integers in the model (see
`core/Sverify/Core/Float.lean`); the parser and the writer track which is which. -/

/-- The integer types and their widths in bits: the one table the parser (kinds,
literals, `wrap`), the writer (the type of a cast) and the analysis (a column's
range, D46) read. -/
def intTags : List (String × Nat) := [("i8", 8), ("i16", 16), ("i32", 32), ("i64", 64)]

/-- The width of an integer type, from its Substrait type (`none` for another). -/
def intTagBits? (ty : Json) : Option Nat :=
  (intTags.find? fun (k, _) => (member? ty k).isSome).map (·.2)

/-- Is the type a `FLOAT`, or the literal one? -/
def isSingle (ty : Json) : Bool := (field? ty "fp32").isSome

/-- The width of a narrow (under 64 bits) integer type. -/
def narrowIntBits? (ty : Json) : Option Nat := (intTagBits? ty).filter (· < 64)

/-- The smallest integer type holding `n` bits (`i64` for more than 32). -/
def intTagFor (n : Nat) : String := ((intTags.find? fun (_, b) => n ≤ b).map (·.1)).getD "i64"

/-- The types the model does not read: a column of one is opaque (D67),
carried and never read. -/
def opaqueTypes : List String := ["binary", "fixedBinary", "map", "uuid", "userDefined"]

/-- A type that is a struct, or a list of a type that holds one. -/
partial def typeHasStruct (ty : Json) : Bool :=
  (member? ty "struct").isSome ||
    match (member? ty "list").bind (member? · "type") with
    | some t => typeHasStruct t
    | none => false

/-- A type's kind. A type the model does not read is opaque (D67), and so is a
list or struct that holds one, as a whole (K5); a timestamp at a precision other
than microseconds or nanoseconds (D61), and a time at one other than
microseconds, too (#2004). A JSON that names no type (an absent output
type) is `.other`, the kind checker's unknown. -/
partial def typeKind (ty : Json) : Kind :=
  let has (k : String) := (member? ty k).isSome
  let precision (t : Json) : Nat := (t.getObjValAs? Nat "precision").toOption.getD 0
  let micros (t : Json) (k : Kind) : Kind := if precision t == 6 then k else .opaque
  -- Nanoseconds are a kind of their own (D61), which meets microseconds only through a cast.
  let timestamp (t : Json) (us ns : Kind) : Kind :=
    match precision t with | 6 => us | 9 => ns | _ => .opaque
  if intTags.any (fun (k, _) => has k) then .int
  else if ["fp32", "fp64"].any has then .float
  else if opaqueTypes.any has then .opaque
  -- Timestamps are microseconds or nanoseconds (D61): a coarser precision (Calcite's
  -- `TIMESTAMP` is seconds) would be read as a count of microseconds, which compares raw
  -- counts of different units (#2004), so such a column is carried only. The Python reader
  -- widens seconds and milliseconds to microseconds before the plan is written.
  else if has "timestamp" then .time
  else if let some t := member? ty "precisionTimestamp" then
    timestamp t .time .timeNs
  -- An instant (#1725), as the naive kind.
  else if let some t := member? ty "precisionTimestampTz" then
    timestamp t .timeTz .timeTzNs
  else if has "timestampTz" then .timeTz
  else if has "date" then .date
  else if has "time" then .tod
  else if let some t := member? ty "precisionTime" then micros t .tod
  else if ["string", "varchar", "fixedChar"].any has then .str
  else if has "bool" then .bool
  else if let some l := member? ty "list" then
    match typeKind ((member? l "type").getD .null) with
    | .opaque => .opaque
    | k => .list k
  else if let some t := member? ty "struct" then
    let ks := ((t.getObjValAs? (Array Json) "types").toOption.getD #[]).toList.map typeKind
    if ks.contains .opaque then .opaque else .struct ks
  -- A scale of 0 is left out of the JSON.
  else if let some d := member? ty "decimal" then
    .dec ((d.getObjValAs? Nat "precision").toOption.getD 38) ((d.getObjValAs? Nat "scale").toOption.getD 0)
  else .other

#guard typeKind (Json.mkObj [("precisionTimestampTz", Json.mkObj [("precision", 6)])]) == .timeTz
#guard typeKind (Json.mkObj [("precisionTimestampTz", Json.mkObj [("precision", 3)])]) == .opaque
-- Nanoseconds are a kind of their own (D61).
#guard typeKind (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6)])]) == .time
#guard typeKind (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])]) == .timeNs
#guard typeKind (Json.mkObj [("precisionTimestampTz", Json.mkObj [("precision", 9)])]) == .timeTzNs
#guard typeKind (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 3)])]) == .opaque
#guard typeKind (Json.mkObj [("precisionTime", Json.mkObj [("precision", 9)])]) == .opaque
#guard typeKind (Json.mkObj [("binary", Json.mkObj [])]) == .opaque
#guard typeKind (Json.mkObj [("list", Json.mkObj [("type", Json.mkObj [("binary", Json.mkObj [])])])])
  == .opaque
#guard typeKind .null == .other

/-- The column types of a `baseSchema`, or of an entry of `Tables`; none where it has no list. -/
def columnTypes (schema : Json) : List Json :=
  (((member? schema "struct").bind
    (·.getObjValAs? (Array Json) "types" |>.toOption)).getD #[]).toList

def schemaKinds (schema : Json) : List Kind := (columnTypes schema).map typeKind

/-- A virtual table's rows with `k` columns of NULLs after its own `n`, which are projected away. -/
def paddedValues (n : Nat) (rows : Relation) (k : Nat) : Rel :=
  .emit (.values (n + k) (rows.map (· ++ List.replicate k .null))) (List.range n)

/-- Padding is undone by projecting it away. -/
theorem map_padded {n k : Nat} {rows : Relation} (h : ∀ row ∈ rows, row.length = n) :
    (rows.map (· ++ List.replicate k .null)).map (fun row => (List.range n).map (row.getD · .null)) =
      rows := by
  rw [List.map_map]
  refine (List.map_congr_left fun row hr => ?_).trans (List.map_id rows)
  refine List.ext_getElem (by simp [h row hr]) fun i hi _ => ?_
  have hi : i < row.length := by simpa [h row hr] using hi
  simp [List.getD_eq_getElem?_getD, List.getElem?_append_left hi, List.getElem?_eq_getElem hi]

/-- The padded table is the table. -/
theorem eval_paddedValues [Boxes.Ambient] (cat : Catalog) (I : Impl) (n k : Nat) (rows : Relation)
    (h : ∀ row ∈ rows, row.length = n) :
    (paddedValues n rows k).eval cat I = (Rel.values n rows).eval cat I := by
  simp only [paddedValues, Rel.eval]
  exact map_padded h

/-- The padded table has the results that the table has, under every profile. -/
theorem allowedP_paddedValues [Boxes.Ambient] (t : ProfileTable) (cat : Catalog) (n k : Nat)
    (rows out : Relation) (h : ∀ row ∈ rows, row.length = n) :
    (paddedValues n rows k).AllowedP t cat out ↔ (Rel.values n rows).AllowedP t cat out := by
  refine exists_congr fun I => and_congr_right fun _ => ?_
  simp only [paddedValues, Rel.AllowedI]
  constructor
  · rintro ⟨i, hi, rfl⟩
    exact (hi.map _).trans (.of_eq (map_padded h))
  · intro ho
    exact ⟨_, ho.map _, (map_padded fun row hr => h row (ho.mem_iff.mp hr)).symm⟩

/-- The projection of `es` over `n` columns with `k` columns of NULLs, projected away again. -/
def paddedProject (n : Nat) (r : Rel) (es : List Expr) (k : Nat) : Rel :=
  .emit (.project r (es ++ List.replicate k (.lit .null))) (List.range (n + es.length))

/-- Its rows are the projection's. -/
theorem paddedProject_rows [Boxes.Ambient] (I : Impl) {n k : Nat} {es : List Expr} {i : Relation}
    (h : ∀ row ∈ i, row.length = n) :
    (i.map fun row => row ++ List.map (fun e : Expr => e.eval row I)
        (es ++ List.replicate k (Expr.lit .null))).map
        (fun row => (List.range (n + es.length)).map (row.getD · .null)) =
      i.map fun row => row ++ List.map (fun e : Expr => e.eval row I) es := by
  refine .trans ?_ (map_padded (n := n + es.length) (k := k) ?_)
  · simp [Expr.eval]
  · intro row hr
    obtain ⟨a, ha, rfl⟩ := List.mem_map.mp hr
    simp [h a ha]

/-- The padded projection is the projection. -/
theorem eval_paddedProject [Boxes.Ambient] (cat : Catalog) (I : Impl) (n k : Nat) (r : Rel)
    (es : List Expr) (h : ∀ row ∈ r.eval cat I, row.length = n) :
    (paddedProject n r es k).eval cat I = (Rel.project r es).eval cat I := by
  simp only [paddedProject, Rel.eval]
  exact paddedProject_rows I h

/-- The padded projection has the results that the projection has, under every profile. -/
theorem allowedP_paddedProject [Boxes.Ambient] (t : ProfileTable) (cat : Catalog) (n k : Nat)
    (r : Rel) (es : List Expr) (out : Relation)
    (h : ∀ I i, r.AllowedI t I cat i → ∀ row ∈ i, row.length = n) :
    (paddedProject n r es k).AllowedP t cat out ↔ (Rel.project r es).AllowedP t cat out := by
  refine exists_congr fun I => and_congr_right fun _ => ?_
  simp only [paddedProject, Rel.AllowedI]
  constructor
  · rintro ⟨_, ⟨i, hi, rfl⟩, rfl⟩
    exact ⟨i, hi, paddedProject_rows I (h I i hi)⟩
  · rintro ⟨i, hi, rfl⟩
    exact ⟨_, ⟨i, hi, rfl⟩, (paddedProject_rows I (h I i hi)).symm⟩

/-- `padded k` for the least `k` whose form is free in `tables`. Forms of different `k` have
different keys there, so one is free among one more than the entries. -/
def padApart {α : Type} (tables : Tables) (padded : Nat → α) (free : α → Bool) : α :=
  (((List.range (tables.length + 1)).map padded).find? free).getD (padded 0)

/-- A virtual table as the plan holds it, with its entry in `Tables`: key, column count and
schema. `Rel.values` has no types, and its entry is found by its rows, so a second table with the
rows of one of other types gets columns of NULLs until no table of other types has its key
(`paddedValues`, #7076). `names` tells types apart only by the fields of a struct. -/
def valuesApart (tables : Tables) (n : Nat) (rows : Relation) (schema : Json) :
    Rel × String × Nat × Json :=
  let names (s : Json) := (s.getObjValAs? (Array Json) "names").toOption.getD #[]
  let typesOf (s : Json) := (columnTypes s, if (names s).size ≤ (columnTypes s).length then #[] else names s)
  let padded (k : Nat) : Rel × String × Nat × Json :=
    if k == 0 then (.values n rows, valuesKey n rows, n, schema) else
    let rows' := rows.map (· ++ List.replicate k .null)
    let pad := Json.mkObj [("i64", Json.mkObj [("nullability", "NULLABILITY_NULLABLE")])]
    (paddedValues n rows k, valuesKey (n + k) rows', n + k, Json.mkObj [
      ("names", Json.arr (names schema ++ (List.range k).toArray.map fun i => Json.str s!"$null{i}")),
      ("struct", Json.mkObj [("nullability", "NULLABILITY_REQUIRED"),
        ("types", Json.arr (columnTypes schema ++ List.replicate k pad).toArray)])])
  let (rel, key, n, schema) := padApart tables padded fun (_, key, _, schema) =>
    (tables.lookup key).all fun (_, was) => typesOf was == typesOf schema
  -- A table read twice has its types alone, as the digests that sinks store have it.
  let schema := if (tables.lookup key).isSome && (typesOf schema).2.isEmpty then
      Json.mkObj [("struct", Json.mkObj [("types", Json.arr (columnTypes schema).toArray)])]
    else schema
  (rel, key, n, schema)

/-- An argument type of a function signature (Substrait's short type names). -/
inductive ArgSig where
  | kind (k : Kind)
  /-- A day/second interval; the parser folds interval literals to microseconds. -/
  | interval
  | any
  | unknown (t : String)

def argSig : String → ArgSig
  | "i8" | "i16" | "i32" | "i64" => .kind .int
  | "fp32" | "fp64" => .kind .float
  | "dec" | "decimal" => .kind (.dec 0 0)
  | "ts" | "pts" => .kind .time
  | "tstz" | "ptstz" => .kind .timeTz
  | "date" => .kind .date
  | "str" | "vchar" | "fchar" => .kind .str
  | "bool" => .kind .bool
  | "iday" => .interval
  | "any" | "any1" | "any2" => .any
  | t => .unknown t

/-- Does the kind leave a value, or the elements of a list, without a type? -/
def _root_.Substrait.Kind.isOpen : Kind → Bool
  | .other => true
  | .list k => k.isOpen
  | _ => false

/-- How many lists deep a kind is. -/
def _root_.Substrait.Kind.depth : Kind → Nat
  | .list k => k.depth + 1
  | _ => 0

/-- Does `b` say more of a value than `a` does? `a` says no type, and `b` says one or is a deeper
list. -/
def _root_.Substrait.Kind.saysLess (a b : Kind) : Bool :=
  a.isOpen && (!b.isOpen || a.depth < b.depth)

/-- The kind of a value that is one of two: `a`'s, or `b`'s where `a` says
nothing, as a NULL and a `CASE` of NULLs do (#5262). -/
def orKind (a b : Kind) : Kind := if a.saysLess b then b else a

/-- A constant's kind. A list's is of the element that says most: `[NULL, 'x']` holds text. -/
def litKind : Value → Kind
  | .int _ => .int
  | .float _ => .float
  | .date _ => .date
  | .ts _ => .time
  | .tod _ => .tod
  | .dec s _ => .dec 38 s
  | .str _ => .str
  | .bool _ => .bool
  | .null => .other
  | .list vs => .list (vs.attach.foldl (fun k ⟨v, _⟩ => orKind k (litKind v)) .other)
  | .struct vs => .struct (vs.attach.map fun ⟨v, _⟩ => litKind v)

/-- The kind of a value that is one of two, neither a literal (#5685). Decimals of
one scale may have other integer digits, since the Ibis producer brings each to the
common scale only: the wider of them (#2693). An integer beside a decimal has up to
19 digits. Else `orKind`. -/
def widerKind : Kind → Kind → Kind
  | .dec p s, .dec p' s' => if s == s' then .dec (max p p') s else .dec p s
  | .dec p s, .int | .int, .dec p s => .dec (min 38 (max p (19 + s))) s
  | a, b => orKind a b

/-- A black box's type as a kind (#325). -/
def bbKind : BlackBox.Ty → Kind
  | .int => .int | .double => .float | .str => .str | .bool => .bool | .date => .date
  | .timestamp => .time
  | .doubles => .list .float | .ints => .list .int | .strs => .list .str
  | .atom | .any => .other

/-- Does a black box take an argument of kind `k` for one of type `t`? -/
def bbAccepts (t : BlackBox.Ty) (k : Kind) : Bool :=
  k == .other || match t with
    | .any => true
    | .atom => k == .int || k == .str || k == .bool
    | t => k == bbKind t

variable [Boxes.Ambient]

/-- The schema-only catalog `tables` describe: each table has its arity and no
rows. The analyses read only the arities. -/
def tablesCatalog (tables : Tables) : Catalog := fun t => match tables.lookup t with
  | some (n, _) => ⟨n, []⟩
  | none => ⟨0, []⟩

/-- The result kind of the scalar black box `name`. -/
def bbScalarKind (name : String) : Kind :=
  ((Boxes.Ambient.boxes.scalar? name).map (bbKind ·.result)).getD .other

/-- The result kind of the aggregate black box `name`. -/
def bbAggKind (name : String) : Kind :=
  ((Boxes.Ambient.boxes.aggregate? name).map (bbKind ·.result)).getD .other

def _root_.Substrait.Expr.kind (cols : List Kind) : Expr → Kind
  | .lit v => litKind v
  | .field i => cols.getD i .other
  | .un .neg a => a.kind cols
  | .un .itof _ | .un .fneg _ | .un .ffloor _ | .un .fceil _ | .un .fround _ | .un .froundEven _
  | .un (.froundTo _) _ => .float
  | .un .ftoi _ | .un (.narrow _) _ | .un (.fit _ _) _ | .un .ftoiOrNull _
  | .un (.narrowOrNull _) _ => .int
  | .un (.wrap _) a => a.kind cols
  | .un (.approx _) a => a.kind cols
  | .un .itos _ | .un .dtext _ | .un .dtextFull _ | .un .upper _ | .un .lower _ | .un .reverse _ | .un (.replace _ _) _
  | .un (.regexExtract _ _) _ | .un (.regexReplace _ _ _) _ | .un .md5 _ | .un .sha256 _ => .str
  | .un .widen _ => .float
  | .un (.atUtc true) _ => .timeTz
  | .un (.atUtc false) _ => .time
  | .un .length _ | .un .ascii _ | .un (.regexMatch _) _ | .un (.datePart _) _ | .un (.dayPart _) _ => .int
  | .un (.dateTrunc _) a => if a.kind cols == .tod then .tod else .time
  | .un .toDate _ | .un (.dayTrunc _) _ => .date
  | .un (.addMonths _ true) _ | .un .asTime _ | .un (.bucket _ _) _ | .un .dateTime _ => .time
  | .un .epochUs _ => .int
  | .un .timeOfDay _ => .tod
  | .un (.strftime _) _ => .str
  | .un (.addMonths _ false) _ => .date
  | .un (.fmath _) _ => .float
  | .un (.decimal p s) _ | .un (.dkind p s) _ => .dec p s
  | .un (.dround _) _ | .un (.dtrunc _) _ | .un (.ftod _ _) _ => .int
  | .un (.dtof _) _ => .float
  | .un (.structField i) a => match a.kind cols with
    | .struct ks => ks.getD i .other
    | _ => .other
  | .un (.listElement _) a => match a.kind cols with
    | .list k => k
    | _ => .other
  | .un .cardinality _ => .int
  | .un .flatten a => match a.kind cols with
    | .list k => k
    | _ => .other
  | .un (.raise _) _ => .other
  | .un (.bbox n) _ => bbScalarKind n
  | .un _ _ => .bool
  | .bin .add a b | .bin .sub a b | .bin .mul a b =>
      match a with
      | .lit _ => b.kind cols
      | _ => a.kind cols
  | .bin .fadd _ _ | .bin .fsub _ _ | .bin .fmul _ _ | .bin .fdiv _ _ | .bin .fdivIeee _ _
  | .bin .fmod _ _ | .bin .fpow _ _ | .bin .fatan2 _ _ | .bin .flogb _ _ => .float
  | .bin .idiv _ _ | .bin .imod _ _ | .bin .ipow _ _ | .bin .strpos _ _ | .bin .dateDiff _ _
  | .bin .levenshtein _ _ | .bin (.bit _) _ _ => .int
  | .bin .dateAdd _ _ => .date
  | .bin .concat _ _ | .bin (.substr _ _) _ _ | .bin (.trim _ _) _ _ | .bin .strRepeat _ _ => .str
  | .bin .dadd _ _ | .bin .dsub _ _ | .bin .dmul _ _ | .bin .ddiv _ _ | .bin .dmod _ _ => .int
  | .bin .pair _ _ => .other
  | .bin (.bbox2 n) _ _ => bbScalarKind n
  -- An empty or `NULL` list says nothing of its elements' kind.
  | .bin (.listFn .prepend) x l => orKind (l.kind cols) (.list (x.kind cols))
  | .bin (.listFn .concat) a b => orKind (a.kind cols) (b.kind cols)
  | .bin (.listFn .position) _ _ => .int
  -- One of the two values; a literal (`GREATEST(x, 0)`'s `0`) says less than
  -- the other one, unless that has no kind (`orKind`).
  | .bin .greatest a b | .bin .least a b =>
      match a, b with
      | .lit _, _ => orKind (b.kind cols) (a.kind cols)
      | _, .lit _ => orKind (a.kind cols) (b.kind cols)
      | _, _ => widerKind (a.kind cols) (b.kind cols)
  | .bin _ _ _ => .bool
  -- A literal branch (`NULLIF`'s `NULL`, `GREATEST(x, 0)`'s `0`) says less
  -- than the other one, unless that has no kind (`orKind`).
  | .ifThen _ (.lit v) e => match e with
    | .lit w => orKind (litKind v) (litKind w)
    | _ => orKind (e.kind cols) (litKind v)
  | .ifThen _ t e => widerKind (t.kind cols) (e.kind cols)
  | .hof .anyMatch _ _ | .hof .allMatch _ _ => .bool
  | .hof .filter l _ => l.kind cols
  -- The body's kind over the element's.
  | .hof .transform l b => .list (b.kind ((match l.kind cols with | .list k => k | _ => .other) :: cols))

-- `Expr.mapFields` (renumbering field references) is in `Contracts.lean`.

def _root_.Substrait.Measure.kind (cols : List Kind) (m : Measure) : Kind :=
  match m.fn with
  | .count => .int
  -- Ten more digits, as Spark and DataFusion type a decimal `SUM` (#27).
  | .sum => match m.arg.kind cols with
    | .dec p s => .dec (min 38 (p + 10)) s
    | _ => .int
  | .fsum | .avg | .var _ _ | .cov _ | .corr => .float
  | .iavg | .bit _ => .int
  | .min | .max | .pick _ | .quantile false _ _ | .mode => m.arg.kind cols
  | .quantile true _ _ => .float
  | .concat _ => .str
  | .collect => .list (m.arg.kind cols)
  | .bbox n => bbAggKind n

def _root_.Substrait.WinFn.kind (cols : List Kind) : WinFn → Kind
  | .rowNumber | .rank _ | .denseRank _ | .ntile _ => .int
  | .percentRank _ | .cumeDist _ => .float
  | .lag c _ d | .lead c _ d => orKind (cols.getD c .other) (litKind d)
  | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ => cols.getD c .other
  | .agg m _ _ => m.kind cols

/-- May the value of `e` hold a double, over columns of the kinds `cols`: by its kind
(`Kind.mayDouble`), which a literal and a raise don't need. A literal shows what it holds, and a
raise gives no value; the kind of `NULL` and of a raise is unknown. -/
def _root_.Substrait.holdsDouble (cols : List Kind) : Expr → Bool
  | .lit v => v.hasDouble
  | .un (.raise _) _ => false
  | e => (e.kind cols).mayDouble

/-- The kinds the source plan declares for a projection of `es` (`projectKey`),
`[]` where it declares none. -/
def declaredProjectKinds (tables : Tables) (es : List Expr) : List Kind :=
  if declaresFor tables "$project" es.length then
    match tables.lookup (projectKey es) with
    | some (_, s) => schemaKinds s
    | none => []
  else []

instance : ColumnKind Kind := ⟨.other, (· == .int), Kind.isOpen⟩

/-- The kinds as the parser reads them. -/
def kindReader : KindReader Kind where
  expr ks e := e.kind ks
  measure ks m := m.kind ks
  window ks f := f.kind ks
  wider := widerKind
  elem | .list k => k | _ => .other

/-- The columns of a relation, each node's from its inputs'. -/
def _root_.Substrait.Rel.columns (tables : Tables) : Rel → Columns Kind
  | r@(.read t) => over r ((tables.lookup t).elim [] fun (_, s) => schemaKinds s) none none
  | r@(.values n rows) =>
    over r ((tables.lookup (valuesKey n rows)).elim (List.replicate n .other) fun (_, s) =>
      schemaKinds s) none none
  | r@(.project a es) => over r (declaredProjectKinds tables es) (a.columns tables) none
  | r@(.filter a _) | r@(.emit a _) | r@(.fetch a _ _) | r@(.orderBy a _) | r@(.distinct a)
  | r@(.semi a _ _ _) | r@(.window a _ _ _) | r@(.aggregate a _ _) | r@(.unnest a _) =>
    over r [] (a.columns tables) none
  | r@(.cross a b) | r@(.join a b _ _) | r@(.unionAll a b) =>
    over r [] (a.columns tables) (b.columns tables)
where
  over (r : Rel) (stated : List Kind) (a b : Option (Columns Kind)) : Columns Kind :=
    r.columnsOver kindReader stated (a.getD (.of [] [])) (b.getD (.of [] []))

def _root_.Substrait.Rel.kinds (tables : Tables) (r : Rel) : List Kind := (r.columns tables).kinds

/-- The kind of an expression over the columns. -/
def _root_.Substrait.Columns.kind (c : Columns Kind) (e : Expr) : Kind :=
  c.kindOf (e.allNull c.nulls) (e.kind ·)

/-- **Has each part of `e` the kind over `ks`, the stated kinds, that it has over `ds`, without
those of the columns `ns` of nothing but NULLs?** Or is it NULL itself, so that its kind decides no
value? Then no cast in `e` was dropped, and no function chosen, by the stated kind of such a
column (ruling 695, R5). -/
def _root_.Substrait.Expr.settled (ks ds : List Kind) (ns : List Bool) : Expr → Bool
  | .lit _ | .field _ => true
  | .un f a => here (.un f a) && a.settled ks ds ns
  | .bin f a b => here (.bin f a b) && a.settled ks ds ns && b.settled ks ds ns
  | .ifThen c t e =>
    here (.ifThen c t e) && c.settled ks ds ns && t.settled ks ds ns && e.settled ks ds ns
  | .hof f l b =>
    here (.hof f l b) && l.settled ks ds ns &&
      b.settled (kindReader.elem (l.kind ks) :: ks) (kindReader.elem (l.kind ds) :: ds) (false :: ns)
where
  here (e : Expr) : Bool := e.allNull ns || e.kind ks == e.kind ds

/-- **What `parse` reads over the columns `c`.** It reads a column of nothing but NULLs at its
stated kind, which a cast of it needs, if that kind decides nothing else in the expressions
`exprs` of the result (`Expr.settled`). Otherwise, and where `parse` refuses the stated kinds, such
a column is read as the `NULL`, which is no mix of types beside a value of any other (rulings 564
and 695). -/
def _root_.Substrait.Columns.read {α : Type} (c : Columns Kind) (exprs : α → List Expr)
    (parse : List Kind → J α) : J α :=
  if !c.nulls.any id then parse c.kinds else
  match parse c.kinds with
  | .ok a => if (exprs a).all (·.settled c.kinds c.reads c.nulls) then .ok a else parse c.reads
  | .error _ => parse c.reads

/-- `Columns.read` of one expression. -/
def _root_.Substrait.Columns.readExpr (c : Columns Kind) (parse : List Kind → J Expr) : J Expr :=
  c.read ([·]) parse

/-! ## Constants

Literals, and expressions built only from literals (`CAST('inf' AS DOUBLE)`,
`INTERVAL 60 SECOND` = `to_seconds(60.0)`), are folded into a single literal. -/

inductive Const where
  | int (i : Int)
  | flt (f : Float)
  /-- A double as its code (zero `0`, one NaN). -/
  | code (c : Int)
  | dec (m : Int) (precision scale : Nat)
  /-- A `DATE`, in days since 1970-01-01. -/
  | date (d : Int)
  /-- A timestamp, in microseconds since 1970-01-01. Dates and timestamps keep
  their kinds so that a cast between them converts the unit (#206). -/
  | ts (us : Int)
  /-- A time of day, in microseconds since midnight. -/
  | tod (us : Int)
  | str (s : String)
  | bool (b : Bool)
  | null

def floatOfScientific (m : Int) (e : Nat) : Float :=
  let f := Float.ofScientific m.natAbs true e
  if m < 0 then -f else f

/-- `CAST(c AS DOUBLE)` of a constant. A string is read strictly: no spaces
around the number, the spellings of infinity and NaN, or a JSON number. These
spellings give one value on every engine; others split them (`' 12'` is 12 on
DuckDB and refused by Polars), so they are refused. -/
def Const.toFloat? : Const → Option Float
  | .int i => some (Float.ofInt i)
  | .flt f => some f
  | .code c => some (FloatCode.toFloat c)
  | .dec m _ s => some (floatOfScientific m s)
  | .str s =>
    -- `Json.parse` skips surrounding spaces, so refuse them first.
    if s.trimAscii.toString != s then none else
    match s.toLower with
    | "inf" | "+inf" | "infinity" | "+infinity" => some (1.0 / 0.0)
    | "-inf" | "-infinity" => some (-1.0 / 0.0)
    | "nan" => some (0.0 / 0.0)
    | t => match Json.parse t with
      -- A JSON number has no `-0.0`: its text form does (D31, #1461).
      | .ok (.num n) =>
        if n.mantissa == 0 && t.startsWith "-" then some (-0.0) else
        some (floatOfScientific n.mantissa n.exponent)
      | _ => none
  | _ => none

/-- An integer written as every engine reads one: an optional sign and ASCII
digits, nothing else. Spaces and `_` separators split the engines (`'1_000'`
is 1000 on DuckDB and refused by Polars), so they are refused. -/
def parseInt? (s : String) : Option Int :=
  let (neg, ds) := match s.toList with
    | '-' :: r => (true, r)
    | '+' :: r => (false, r)
    | r => (false, r)
  if ds.isEmpty || !ds.all Char.isDigit then none
  else
    let n : Nat := ds.foldl (fun n c => 10 * n + (c.toNat - '0'.toNat)) 0
    some (if neg then -(n : Int) else n)

/-- A double truncated toward zero; NaN, ±∞ and doubles outside 64 bits have none. -/
def floatToInt? (f : Float) : Option Int :=
  if f.isNaN || f < -9223372036854775808.0 || f ≥ 9223372036854775808.0 then none
  else some f.toInt64.toInt

/-- `CAST(c AS BIGINT)` of a constant, as the reference casts a column
(`FloatCode.toInt?`), so a constant and a column holding it cast alike: doubles and decimals truncate toward zero, and NaN, ±∞
and doubles outside 64 bits have no value. -/
def Const.toInt? : Const → Option Int
  | .int i => some i
  | .flt f => floatToInt? f
  -- A folded negation of a double is its code (#4441, W44).
  | .code c => floatToInt? (FloatCode.toFloat c)
  | .dec m _ s =>
    let q : Int := (m.natAbs / 10 ^ s : Nat)
    some (if m < 0 then -q else q)
  | .str s => parseInt? s
  | _ => none

/-- Microseconds from seconds, rounded to the nearest (`f * 10⁶` is rarely
exact: `0.3 * 10⁶` is just below 300000). -/
def roundMicros? (f : Float) : Option Int :=
  if f.isNaN || f.isInf then none else some f.round.toInt64.toInt

#guard (Const.dec 27 2 1).toInt? == some 2 && (Const.dec (-25) 2 1).toInt? == some (-2)
#guard (Const.flt 2.7).toInt? == some 2 && (Const.flt (-2.7)).toInt? == some (-2)
#guard (Const.flt 1e30).toInt? == none && (Const.flt (-9223372036854775808.0)).toInt? == some (-2 ^ 63)
#guard (Const.str "+12").toInt? == some 12 && (Const.str "-012").toInt? == some (-12)
#guard [" 12", "12 ", "1_000", "", "-", "١٢"].all fun s => (Const.str s).toInt? == none
#guard (Const.str " 1.5").toFloat? == none && (Const.str "1.5\n").toFloat? == none
#guard (Time.parseTimestamp? " 2024-01-01").isNone && (Time.parseDate? "2024-01-01 ").isNone
#guard roundMicros? (0.3 * 1000000.0) == some 300000
#guard (Const.str "-0.0").toFloat?.map (·.toBits) == some 0x8000000000000000
#guard (Const.str "0.0").toFloat?.map (·.toBits) == some 0

def intBits (ty : Json) : Nat :=
  -- A `FLOAT` is a 32-bit double: arithmetic on it is refused (#208).
  (intTagBits? ty).getD (if isSingle ty then 32 else 64)

/-! ## Integer widths

The model's integers are unbounded; 64-bit arithmetic wraps around in
Polars and in Spark without ANSI mode (`Guards.lean`), and
`analysis/Sverify/Analysis/Safety.lean` reports it. Narrower integers wrap
at their own width, so the parser tracks the width of integer expressions and
marks arithmetic on narrower ones with `UnFn.wrap`. An engine computes at the
widest operand type (`INT + BIGINT` is a `BIGINT`), and an integer literal has
its own type (SQL's `1` is a `BIGINT`, Calcite's an `INT`). Unsigned integers
(a type variation in Substrait) are refused. -/

/-- Is this an integer type with a type variation (an unsigned integer)? -/
def unsignedType (ty : Json) : Bool :=
  intTags.any fun (k, _) =>
    ((field? ty k).bind (field? · "typeVariationReference")).any (·.getNat?.toOption != some 0)

/-- The types within a type: those of a list's elements and of a struct's fields, or itself. -/
partial def leafTypes (ty : Json) : List Json :=
  if let some l := field? ty "list" then leafTypes ((field? l "type").getD .null)
  else if let some s := field? ty "struct" then
    (((field? s "types").bind (·.getArr? |>.toOption)).getD #[]).toList.flatMap leafTypes
  else [ty]

/-- The width of a list or a struct whose doubles all have the known width `w`, at any depth
(`w` may be such a value's own): a column whose table declares them, or one the plan builds, as
`FIRST(x ORDER BY y)` in SQL is `first([x])[1]`. Any other list or struct has 64. -/
def listOf (w : Nat) : Nat :=
  if w == 32 || w == 64 then 100 + w else if w == 132 || w == 164 then w else 64

/-- The width of a list whose integers have the type that the front-end gives it, where the plan
has none to read: a constant (`Rel.outBits`). -/
def asDeclared : Nat := 100

/-- The width of a column of type `ty`: with `floats`, a list or a struct has that of the doubles
in it, where they have one (#5859); without, a list has that of its integers. -/
def columnBits (floats : Bool) (ty : Json) : Nat :=
  if (field? ty "list").isNone && (field? ty "struct").isNone then intBits ty else
  if floats then
    match ((leafTypes ty).filter (typeKind · == .float)).map intBits with
    | w :: ws => if ws.all (· == w) then listOf w else 64
    | [] => 64
  else match field? ty "list", leafTypes ty with
    | some _, [t] => if typeKind t == .int then intBits t else 64
    | _, _ => 64

/-- The declared widths of a schema's columns. -/
def schemaBits (floats : Bool) (schema : Json) : List Nat :=
  (columnTypes schema).map (columnBits floats)

/-- Is this a floor remainder of two expressions (`Expr.floorModOf`)? -/
def _root_.Substrait.Expr.isFloorMod : Expr → Bool
  | .ifThen (.bin .lt a (.lit (.int 0))) (.ifThen (.bin .lt (.lit (.int 0)) b) t e) e' =>
    Expr.ifThen (.bin .lt a (.lit (.int 0))) (.ifThen (.bin .lt (.lit (.int 0)) b) t e) e' ==
      Expr.floorModOf a b
  | _ => false

/-- Does the operation return one of its operands (`AggFn.selects`)? -/
def _root_.Substrait.BinFn.returnsOperand : BinFn → Bool
  | .greatest | .least => true
  | _ => false

/-- Does the expression read a column of the row, past `k` lambda
parameters? -/
def _root_.Substrait.Expr.readsFieldFrom (k : Nat) : Expr → Bool
  | .lit _ => false
  | .field i => k ≤ i
  | .un _ a => a.readsFieldFrom k
  | .bin _ a b => a.readsFieldFrom k || b.readsFieldFrom k
  | .ifThen c t e => c.readsFieldFrom k || t.readsFieldFrom k || e.readsFieldFrom k
  | .hof _ l b => l.readsFieldFrom k || b.readsFieldFrom (k + 1)

/-- Does the expression read a column? One that doesn't is built from
literals. -/
def _root_.Substrait.Expr.readsField (e : Expr) : Bool := e.readsFieldFrom 0

/-- Is the value one of the expression's own literals, or an element of one, whatever the row's
columns are? A `CASE`'s conditions choose among them. -/
def _root_.Substrait.Expr.fromLiterals : Expr → Bool
  | .ifThen _ t e => t.fromLiterals && e.fromLiterals
  | .un (.listElement _) a => a.fromLiterals
  | e => !e.readsField

/-- The width of a computed column that may be a `FLOAT` though its width isn't tracked (a
list's element, a black box's result): no width a type has, and wide wherever integers ask. -/
def untracked : Nat := 65

/-- The width of a double that comes out of a list or a struct whose elements' widths the parser
doesn't know. In a plan that names `FLOAT` what depends on the width is refused (`floatArg`). -/
def element : Nat := 66

/-- The width of a value of kind `k` out of a list or a struct of width `w`. -/
def elementOf (k : Kind) (w : Nat) : Nat :=
  match k with
  | .float => if w > 100 then w - 100 else element
  | .list _ | .struct _ => if w > 100 then w else 64
  | _ => 64

/-- Does a value of the kind have doubles whose width is tracked: is it one, or a list or a
struct that holds some? -/
def _root_.Substrait.Kind.hasWidth (k : Kind) : Bool :=
  !(k matches .other | .opaque) && k.mayDouble

/-- The width of a list made of parts of widths `a` and `b`, of which `ca` and `cb` say that they
are constants: a constant beside a `DOUBLE` becomes one, whatever its own type. -/
def joinBits (a b : Nat) (ca cb : Bool) : Nat :=
  if a > 100 && a == b || a == listOf 64 && cb then a
  else if b == listOf 64 && ca then b else 64

/-- The width of a list of values of kind `k` and width `w`. 64 is a double's only where it is a
`DOUBLE` for certain (`double`), and a nested value's never: a struct with a `FLOAT` and a `DOUBLE`
has it too. -/
def listWith (k : Kind) (w : Nat) (double : Bool) : Nat :=
  listOf (if w > 100 || k == .float && (w != 64 || double) then w else untracked)

mutual
/-- Is the expression, if a double, a `DOUBLE` for certain over columns of widths `cols`? A
`FLOAT` literal is not told from a `DOUBLE` one, so a literal says nothing. -/
def _root_.Substrait.Expr.isDouble (ks : Thunk (List Kind)) (cols : List Nat) : Expr → Bool
  | .field i => cols[i]? == some 64
  | .un .widen _ => true
  | .un (.listElement _) a | .un (.structField _) a => a.bits ks cols == listOf 64
  | .un .fneg a | .un (.froundTo _) a => a.isDouble ks cols
  -- One `DOUBLE` makes the arithmetic one.
  | .bin .fadd a b | .bin .fsub a b | .bin .fmul a b | .bin .fdiv a b =>
    a.isDouble ks cols || b.isDouble ks cols
  | .ifThen _ t e =>
    (t.isDouble ks cols || t matches .lit _) && (e.isDouble ks cols || e matches .lit _) &&
      !(t matches .lit _ && e matches .lit _)
  | .bin f a b =>
    f.returnsOperand && (a.isDouble ks cols || a matches .lit _) &&
      (b.isDouble ks cols || b matches .lit _) && !(a matches .lit _ && b matches .lit _)
  | _ => false

/-- The width of an integer or double expression over columns of kinds `ks` and widths `cols`,
and that of the doubles in a list or a struct (`listOf`); 64 for anything else. `GREATEST` and
`LEAST` have their operands' width for doubles alone:
a dropped cast to `BIGINT` leaves an integer operand's too narrow (ruling 551). A literal does
not widen (the parser looks at its type where it is an argument). Arithmetic without a mark is 64 bits: the parser marks every
narrower one with `UnFn.wrap`, and a cast to `BIGINT` that widened an operand leaves
no trace of its own (#5543). A remainder is never marked, since it always fits its
operands' width, which a floor remainder's inner steps don't say. -/
def _root_.Substrait.Expr.bits (ks : Thunk (List Kind)) (cols : List Nat) : Expr → Nat
  | .field i => cols.getD i 64
  | .lit _ => 8
  | .un (.wrap n) _ | .un (.narrow n) _ | .un (.narrowOrNull n) _ => n
  | .bin .imod a b => max (a.bits ks cols) (b.bits ks cols)
  -- A floor remainder's last branch is the remainder itself.
  | .ifThen c t (.ifThen c' t' e') =>
    if (Expr.ifThen c t (.ifThen c' t' e')).isFloorMod then e'.bits ks cols
    else max (t.bits ks cols) (max (t'.bits ks cols) (e'.bits ks cols))
  | .ifThen _ t e => max (t.bits ks cols) (e.bits ks cols)
  | .bin (.listFn .prepend) a b =>
    let k := a.kind ks.get
    -- A constant has an integer's kind here.
    if !(k.hasWidth || !a.readsField) then 64 else
    let l := listWith k (a.bits ks cols) (a.isDouble ks cols)
    if b == .lit (.list []) then l
    else joinBits l (b.bits ks cols) (!a.readsField) (!b.readsField)
  | .bin (.listFn .concat) a b =>
    joinBits (a.bits ks cols) (b.bits ks cols) (!a.readsField) (!b.readsField)
  | .bin f a b =>
    if f.returnsOperand && (Expr.bin f a b).kind ks.get == .float then
      max (a.bits ks cols) (b.bits ks cols)
    else 64
  | .hof .filter l _ | .un .flatten l => listOf (l.bits ks cols - 100)
  | .hof .transform l b =>
    let k := match l.kind ks.get with | .list k => k | _ => .other
    let ks' : Thunk (List Kind) := .mk fun _ => k :: ks.get
    let cols' := elementOf k (l.bits ks cols) :: cols
    let kb := b.kind ks'.get
    if kb.hasWidth then listWith kb (b.bits ks' cols') (b.isDouble ks' cols') else 64
  | .un (.listElement i) a => elementOf ((Expr.un (.listElement i) a).kind ks.get) (a.bits ks cols)
  | .un (.structField i) a => elementOf ((Expr.un (.structField i) a).kind ks.get) (a.bits ks cols)
  | _ => 64
end

/-- The width of a column computed by `e`. A literal column is a `BIGINT`, the
model's and the written plan's integer: `Expr.bits`'s 8 for a literal only keeps
it from widening the arithmetic around it, and a column has none (#1934). A
narrower declared type is recorded per projection (`recordDeclaredBits`). -/
def _root_.Substrait.Expr.colBits (ks : Thunk (List Kind)) (cols : List Nat) : Expr → Nat
  | .lit _ => 64
  | e => match e.bits ks cols with
    | 64 => if e.isDouble ks cols then 64 else untracked
    | n => n

/-- The width of a lambda's parameter over the list `l`, of elements of kind `k`. -/
def _root_.Substrait.Expr.paramBits (ks : List Kind) (cols : List Nat) (k : Kind) (l : Expr) :
    Nat :=
  elementOf k (l.bits (.pure ks) cols)

/-- How a relation's column widths follow from its expressions': `Expr.colBits` or
`Expr.outBits`. -/
abbrev ColBits := Thunk (List Kind) → List Nat → Expr → Nat

/-- The width of a measure's column: its argument's for `MIN` and `MAX`, and where `floats`,
for every function that returns an argument's value, if that is a double. -/
def _root_.Substrait.Measure.bits (eb : ColBits) (floats : Bool) (ks : Thunk (List Kind))
    (cols : List Nat) (m : Measure) : Nat :=
  match m.fn, m.arg with
  | .min, e | .max, e => eb ks cols e
  | .quantile true _ _, _ | .bbox _, _ => if floats then untracked else 64
  -- A double constant has an integer's kind here (`Expr.kind`): its width isn't known.
  | f, .lit _ => if floats && f.selects then untracked else 64
  | .collect, e =>
    let k := e.kind ks.get
    if floats && k.hasWidth then listWith k (eb ks cols e) true else 64
  | f, e =>
    if floats && f.selects && (e.kind ks.get).hasWidth then
      eb ks cols e
    else 64

def _root_.Substrait.WinFn.bits (eb : ColBits) (floats : Bool) (ks : Thunk (List Kind))
    (cols : List Nat) : WinFn → Nat
  | .lag c _ _ | .lead c _ _ | .firstValue c _ _ | .lastValue c _ _ | .nthValue c _ _ _ =>
    cols.getD c 64
  | .agg m _ _ => m.bits eb floats ks cols
  | _ => 64

/-- The width of a set operation's column of kind `k`, of inputs of kinds `ka` and `kb` and
widths `a` and `b`: a double is a `FLOAT` where either input's is, and unknown where either
input's is; `.other`, as of a column of NULLs, says nothing (#6122). An integer has the first
input's. -/
def unionBits (k ka kb : Kind) (a b : Nat) : Nat :=
  if !k.hasWidth || kb == .other then a
  else if ka == .other then b
  else if a == 32 || b == 32 then 32
  else if a == listOf 32 || b == listOf 32 then listOf 32
  else if k == .float then max a b
  else if a == b then a else 64

/-- The widths of a relation's columns, `floats` as in `Measure.bits`. The kinds are computed
only where a function that returns an argument's value asks for them, or a set operation of
inputs of other widths. `schema` gives a table's schema by its name, and that of `VALUES` by its
key and column count (0 for a table). -/
def _root_.Substrait.Rel.bitsBy (eb : ColBits) (floats : Bool)
    (schema : String → Nat → Option Json) (cat : Catalog) (kinds : Rel → List Kind)
    (proj : Thunk (List Kind) → List Nat → List Expr → List Nat) : Rel → List Nat
  | .read t => match schema t 0 with
    | some s => schemaBits floats s
    | none => []
  | .values n rows => match schema (valuesKey n rows) n with
    | some s => schemaBits floats s
    | none => List.replicate n 64
  | .filter r _ | .fetch r _ _ => r.bitsBy eb floats schema cat kinds proj
  | .project r es =>
      let bs := r.bitsBy eb floats schema cat kinds proj
      bs ++ proj (reads r) bs es
  | .emit r m =>
      let bs := r.bitsBy eb floats schema cat kinds proj
      m.map (bs.getD · 64)
  | .cross a b | .join a b _ _ =>
      a.bitsBy eb floats schema cat kinds proj ++ b.bitsBy eb floats schema cat kinds proj
  | .unionAll a b =>
      let as := a.bitsBy eb floats schema cat kinds proj
      if !floats then as else
      let bs := b.bitsBy eb floats schema cat kinds proj
      if as == bs then as else
      let ks := kinds (.unionAll a b)
      let (ka, kb) := ((reads a).get, (reads b).get)
      as.zipIdx.map fun (w, i) =>
        unionBits (ks.getD i .other) (ka.getD i .other) (kb.getD i .other) w (bs.getD i w)
  | .window r _ _ fns =>
      let bs := r.bitsBy eb floats schema cat kinds proj
      bs ++ fns.map (WinFn.bits eb floats (reads r) bs)
  | .semi a _ _ _ => a.bitsBy eb floats schema cat kinds proj
  | .orderBy r _ | .distinct r => r.bitsBy eb floats schema cat kinds proj
  | .unnest r c =>
      let bs := r.bitsBy eb floats schema cat kinds proj
      let w := bs.getD c 64
      -- Only the elements of a list of a known width need their kind.
      bs.set c (if !floats then 64 else if w > 100 then
        elementOf ((kinds (.unnest r c)).getD c .other) w else element)
  | .aggregate r gs ms =>
      let bs := r.bitsBy eb floats schema cat kinds proj
      let ks := reads r
      gs.map (eb ks bs) ++ ms.map (Measure.bits eb floats ks bs)
where
  -- A column of NULLs has no kind to read, whatever width it states (`Columns.reads`).
  reads (r : Rel) : Thunk (List Kind) := .mk fun _ => dropNullKinds (kinds r) (r.nullCols cat)

/-- The entry in `Tables` of the integer widths a projection's source plan
declares where `Expr.colBits` cannot see them (a `CASE` of literals, #1968):
one type per expression, `{}` where `colBits` holds (`recordDeclaredKinds`).
The expressions are encoded as `projectKey` encodes them: `reprStr` at every
`Rel.bits` call made a deep plan quadratic (#1952). -/
def projectBitsKey (es : List Expr) : String :=
  s!"$projectBits {es.length}:" ++ String.join (es.map projectKey.exprKey)

/-- The widths of a projection's columns: the declared one where the source
plan recorded one, `eb` (`colBits`, or `outBits`) elsewhere. The same expressions may stand
over other columns, so a recorded integer's width says nothing of a double (#5576), and a
recorded `FLOAT` nothing of an integer or of what is a `DOUBLE` there (#6122). In the
`result`, an integer `CASE` is 64 bits whatever its constants declare (ruling 644). -/
def declaredProjectBits (tables : Tables) (eb : ColBits) (ks : Thunk (List Kind))
    (bs : List Nat) (es : List Expr) (result : Bool := false) : List Nat :=
  let declared : List Json :=
    if declaresFor tables "$projectBits" es.length then
      match tables.lookup (projectBitsKey es) with
      | some (_, s) => columnTypes s
      | none => []
    else []
  es.zipIdx.map fun (e, i) => match declared[i]? with
    | some ty =>
      if isSingle ty then
        if (holdsDouble ks.get e || !e.readsField) && !e.isDouble ks bs then 32 else eb ks bs e
      else match intTagBits? ty with
        | some n =>
          -- A value of the plan's literals without a kind has the plan's type: an element of a
          -- `NULL` list, or of one that begins with a `NULL`.
          let isOpen := e.fromLiterals && e.kind ks.get == .other
          if holdsDouble ks.get e && !isOpen || result && e matches .ifThen .. then eb ks bs e
          else n
        | none => eb ks bs e
    | none => eb ks bs e

/-- A table's schema, for `Rel.bitsBy`. -/
def Tables.schema? (tables : Tables) (t : String) (_ : Nat) : Option Json :=
  (tables.lookup t).map (·.2)

/-- The width of each column of a relation's rows as the parser tracks it. -/
def _root_.Substrait.Rel.bits (tables : Tables) (r : Rel) : List Nat :=
  r.bitsBy Expr.colBits true tables.schema? (tablesCatalog tables) (·.kinds tables)
    (declaredProjectBits tables Expr.colBits)

/-- The width that a cast to a narrow integer names, or a cast of each element of a list. -/
def _root_.Substrait.Expr.castBits? : Expr → Option Nat
  | .un (.narrow n) _ | .un (.narrowOrNull n) _ => some n
  | .hof .transform _ b => b.castBits?
  | _ => none

/-- An expression's width in the plan the writer writes: a column keeps its declared width,
a cast to an integer type has the width it names (ruling 114, #1772: the model checks its range,
and `Report.run` casts the result to it), and every other computed integer is 64 bits (the
model's integers are 64-bit and the written plan types them so). The width of a list is that of
its integers (ruling 675). -/
def _root_.Substrait.Expr.outBits (cols : List Nat) : Expr → Nat
  | .field i => cols.getD i 64
  | .lit _ => asDeclared
  | e => e.castBits?.getD 64

/-- May a value of the kind be a list of integers, at any depth? -/
def _root_.Substrait.Kind.listsInt : Kind → Bool
  | .list k => k matches .int | .other || k.listsInt
  | _ => false

/-- The width of each column of the result as the written plan and its run give it
(`Report.output`'s integers, #1484): a projected cast or literal keeps the width the source
plan declares for it, `CAST(b AS BIGINT)` of a `SMALLINT` included (ruling 114, #1772). Of the
functions that return an argument's value only `MIN` and `MAX` have its width here (ruling
551, R3). A list has the width of its integers, or `asDeclared`. -/
def _root_.Substrait.Rel.outBits (tables : Tables) (r : Rel) : List Nat :=
  let bits := r.bitsBy (fun _ => Expr.outBits) false tables.schema? (tablesCatalog tables)
    (·.kinds tables) (declaredProjectBits tables (fun _ => Expr.outBits) (result := true))
  if !bits.contains asDeclared then bits else
  let ks := r.kinds tables
  bits.zipIdx.map fun (n, i) =>
    if n == asDeclared && !(ks.getD i .other).listsInt then 64 else n

/-- Does a black box take the argument `e`, of kind `k`, for one of type `t`? A constant is
checked as a column is (#4441 W39), and a constant list by each of its elements: its kind
(`litKind`) is one element's, which the others' may differ from. -/
def bbTakes (t : BlackBox.Ty) (k : Kind) (e : Expr) : Bool :=
  match e, t with
  | .lit (.list vs), .doubles | .lit (.list vs), .ints | .lit (.list vs), .strs =>
    vs.all fun v => v == .null || bbAccepts t (.list (litKind v))
  | _, _ => bbAccepts t k

#guard letI := Boxes.Ambient.none
  let takes (t : BlackBox.Ty) (vs : List Value) := bbTakes t (litKind (.list vs)) (.lit (.list vs))
  takes .ints [.null, .int 1] && takes .ints [] && takes .doubles [.null] &&
    !takes .ints [.int 1, .float 0] && !takes .ints [.null, .float 0] && !takes .int []

/-- The values the `CASE` `j` may return: each `THEN` and the `ELSE`; `none` if `j` is no
`CASE`. -/
def caseBranches? (j : Json) : Option (List Json) := do
  let c ← field? j "ifThen"
  let ifs := ((field? c "ifs").bind (·.getArr? |>.toOption)).getD #[]
  return ifs.toList.filterMap (field? · "then") ++ (field? c "else").toList

/-- The widest integer literal or cast among the branches of the `CASE` `j`, by its type,
and 8 without one. `Expr.bits` counts a literal as 8 bits and doesn't see a cast to
`BIGINT`, so `CASE WHEN b THEN 5000000000 ELSE 1 END + a` would be 32-bit arithmetic for
an INTEGER `a`. -/
partial def branchBits (j : Json) : Nat :=
  match (field? j "literal").orElse fun _ => (field? j "cast").bind (field? · "type"),
      caseBranches? j with
  | some l, _ => (intTagBits? l).getD 8
  | none, some bs => bs.foldl (fun n b => max n (branchBits b)) 8
  | none, none => 8

-- Integers only: a `CASE` of a `FLOAT` and a literal stays a `FLOAT` for `argBits`.
#guard
  let case_ (t : String) (v : Json) := Json.mkObj [("ifThen", Json.mkObj
    [("ifs", Json.arr #[Json.mkObj [("then", Json.mkObj [("literal", Json.mkObj [(t, v)])])]])])]
  branchBits (case_ "i64" "5") == 64 && branchBits (case_ "i32" 5) == 32 &&
    branchBits (case_ "fp64" 5) == 8 && branchBits (case_ "null" (Json.mkObj [])) == 8

-- Unmarked arithmetic is wide, a remainder is as wide as its operands (#5543).
#guard letI := Boxes.Ambient.none
  let a : Expr := .field 0
  let int : Thunk (List Kind) := .pure [.int]
  (Expr.bin .add a a).bits int [32] == 64 &&
    (Expr.un (.wrap 32) (.bin .add a a)).bits int [32] == 32 &&
    (Expr.un .neg a).bits int [32] == 64 && (Expr.bin .imod a a).bits int [32] == 32 &&
    (Expr.floorModOf a a).bits int [32] == 32 && (Expr.floorDivOf a a).bits int [32] == 64

-- Of a `FLOAT`, every function that returns an argument's value gives one; an integer's
-- width doesn't pass (#5576).
#guard letI := Boxes.Ambient.none
  let a : Expr := .field 0
  let of (k : Kind) (f : AggFn) :=
    Measure.bits Expr.colBits true (.pure [k]) [32] ⟨f, a, false, none, []⟩
  let picks : List AggFn := [.pick false, .pick true, .mode, .quantile false 5 1]
  let two (k : Kind) (f : BinFn) (w : Nat) :=
    (Expr.bin f a (.field 1)).bits (.pure [k, k]) [32, w]
  (AggFn.min :: .max :: picks).all (of .float · == 32) && picks.all (of .int · == 64) &&
    [AggFn.count, .fsum, .avg].all (of .float · == 64) &&
    Measure.bits Expr.colBits true (.pure []) [] ⟨.pick false, .lit (.float 0), false, none, []⟩
      == untracked &&
    [BinFn.greatest, .least].all fun f =>
      two .float f 32 == 32 && two .float f 64 == 64 && two .int f 32 == 64

-- A list the plan builds has its elements' width, any other's elements none (#5576).
#guard letI := Boxes.Ambient.none
  let bits (e : Expr) (k : Kind) (w : Nat) := e.bits (.pure [k]) [w]
  let one : Expr := .bin (.listFn .prepend) (.field 0) (.lit (.list []))
  let two : Expr := .bin (.listFn .prepend) (.field 0) one
  let at0 (e : Expr) : Expr := .un (.listElement 0) e
  [one, two].all (fun l => bits (at0 l) .float 32 == 32 && bits (at0 l) .float 64 == 64 &&
      bits (at0 l) .float element == element && bits (at0 l) .int 32 == 64) &&
    bits (at0 (.field 0)) (.list .float) 64 == element &&
    bits (at0 (.field 0)) (.list .float) (listOf 32) == 32 &&
    bits (at0 (.field 0)) (.list .int) 64 == 64 &&
    (at0 (.field 0)).isDouble (.pure [.list .float]) [listOf 64] &&
    !(at0 (.field 0)).isDouble (.pure [.list .float]) [64] &&
    bits (at0 (.hof .transform (.field 0) (.un .widen (.field 0)))) (.list .float) 64 == 64

-- What is taken out of nested lists and structs, and what `filter`, `transform`, `flatten` and
-- `concat` return, have the width of the doubles in them (#5859).
#guard letI := Boxes.Ambient.none
  let l : Kind := .list .float
  let a : Expr := .field 0
  let at0 (e : Expr) : Expr := .un (.listElement 0) e
  let cons (x l : Expr) : Expr := .bin (.listFn .prepend) x l
  let cat (x y : Expr) : Expr := .bin (.listFn .concat) x y
  let half : Expr := .lit (.float 0)
  let empty : Expr := .lit (.list [])
  [32, 64].all (fun w =>
      let of (k : Kind) (e : Expr) := (e.bits (.pure [k]) [listOf w], e.isDouble (.pure [k]) [listOf w])
      let known := (w, w == 64)
      let struct : Kind := .struct [.int, .float, l]
      of (.list l) (at0 (at0 a)) == known && of (.list l) (at0 (.un .flatten a)) == known &&
        of l (at0 (.hof .filter a (.lit (.bool true)))) == known &&
        of l (at0 (.hof .transform a (.field 0))) == known &&
        of l (at0 (cat a a)) == known && of l (at0 (at0 (cons a empty))) == known &&
        of struct (.un (.structField 1) a) == known && (of struct (.un (.structField 0) a)).1 == 64 &&
        of struct (at0 (.un (.structField 2) a)) == known) &&
    -- A struct of both widths has none, and gives none to what is built around it.
    (let struct : Kind := .struct [.float, .float]
      let eb : ColBits := fun ks cols e => e.colBits ks cols
      [cons a empty, .hof .transform (cons a empty) (.field 0)].all (fun e =>
        e.bits (.pure [struct]) [64] == 64 &&
          !(Expr.un (.structField 1) (at0 e)).isDouble (.pure [struct]) [64]) &&
        Measure.bits eb true (.pure [struct]) [64] { fn := .collect, arg := a } == 64) &&
    -- A constant beside a `DOUBLE` is one; beside a `FLOAT` its own type would count.
    [cons half (cons (.field 0) empty), cons (.field 0) (cons half empty),
        cons (.field 0) (.lit (.list [.float 0]))].all (fun e =>
      (at0 e).isDouble (.pure [.float]) [64] && (at0 e).bits (.pure [.float]) [32] == element) &&
    -- A lambda's body computes a `DOUBLE` where the elements are.
    [(64, 64), (32, element)].all fun (w, out) =>
      (at0 (.hof .transform a (.bin .fmul (.field 0) half))).bits (.pure [l]) [listOf w] == out

-- A list or struct column has the width of the doubles in it, if they have one (#5859).
#guard
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let list (e : Json) := o "list" (o "type" e)
  let struct (ts : List Json) := o "struct" (o "types" (Json.arr ts.toArray))
  let ty (k : String) := o k (Json.mkObj [])
  [ty "fp32", ty "fp64", ty "i32", list (ty "fp32"), list (ty "fp64"), list (ty "i32"),
      list (list (ty "fp64")), struct [ty "fp32", ty "i32"], list (struct [ty "fp64", ty "fp64"]),
      struct [ty "fp32", list (ty "fp64")], struct [ty "i32"]].map (columnBits true) ==
        [32, 64, 32, 132, 164, 64, 164, 132, 164, 64, 64] &&
    [list (ty "fp32"), list (list (ty "i16")), struct [ty "i32"]].map (columnBits false) ==
      [64, 16, 64]

-- A `DOUBLE` for certain: a column, and what returns one; no literal.
#guard letI := Boxes.Ambient.none
  let a : Expr := .field 0
  let l : Expr := .lit (.float 0)
  let double (e : Expr) (w : Nat := 64) := e.isDouble (.pure [.float]) [w]
  double a && !double a 32 && !double a untracked && !double l &&
    double (.bin .greatest a l) && !double (.bin .greatest l l) &&
    double (.ifThen a l a) && !double (.ifThen a l l) &&
    double (.bin .fmul a l) && !double (.bin .fmul a l) 32 && !double (.bin .fmul l l)

/-- The functions that return one of their operands. The integer path computes them on
decimals of one scale, keeping their type (`COALESCE(a, b)`). -/
def returnsOperandFns : List String :=
  ["coalesce", "greatest", "least", "nullif", "greatest_skip_null", "least_skip_null"]

/-- Whether the plan `j` states that its value is a `FLOAT`: a literal's type, a cast's target,
or that of a value it may return. The parsed expression drops a literal's type (#6122). -/
partial def statesFloat (fns : List (Nat × String)) (j : Json) : Bool :=
  let single (ty : Option Json) := ty.any isSingle
  let items (j : Json) (k : String) := (((field? j k).bind (·.getArr? |>.toOption)).getD #[]).toList
  if let some l := field? j "literal" then single l || single (field? l "null")
  else if let some c := field? j "cast" then single (field? c "type")
  else if let some bs := caseBranches? j then bs.any (statesFloat fns)
  else if let some f := field? j "scalarFunction" then
    let name := (fns.lookup ((natD f "functionReference").toOption.getD 0)).map baseName
    name.any returnsOperandFns.contains &&
      (items f "arguments").any fun a => (field? a "value").any (statesFloat fns)
  else false

/-- The width of an argument: a literal's own type, or the expression's. -/
def argBits (fns : List (Nat × String)) (ks : List Kind) (cols : List Nat) (j : Json)
    (e : Expr) : Nat :=
  if (field? j "literal").isNone && (field? j "cast").isNone && statesFloat fns j &&
    !e.isDouble (.pure ks) cols then 32 else
  match field? j "literal", field? j "cast" with
  | some l, _ => if (field? l "null").isSome then 8 else intBits l
  -- A cast has its target's width (`CAST(x AS DOUBLE)` of a `FLOAT` is 64,
  -- `CAST(i AS BIGINT)` of an `INTEGER` is 64: #1541).
  | none, some c => match field? c "type" with
    | some ty => if typeKind ty == .float || typeKind ty == .int then intBits ty
      else e.bits (.pure ks) cols
    | none => e.bits (.pure ks) cols
  -- A call has its declared output type's width: `(10::TINYINT * 10) * 10`
  -- is 8-bit arithmetic throughout (#419). Without one, arithmetic on
  -- constants alone is 64-bit, as DataFusion types it.
  | none, none =>
    match (field? j "scalarFunction").bind (field? · "outputType") with
    | some ty => if (narrowIntBits? ty).isSome
        then intBits ty else if e.readsField then e.bits (.pure ks) cols else 64
    | none => if e.readsField then max (e.bits (.pure ks) cols) (branchBits j) else 64

-- A `FLOAT` constant is told from a `DOUBLE` one, alone or as what a call or a `CASE`
-- returns, and gives way to a `DOUBLE` column (#6122).
#guard letI := Boxes.Ambient.none
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let lit (t : String) := o "literal" (o t (Json.num 1))
  let typedNull := o "literal" (o "null" (o "fp32" (Json.mkObj [])))
  let greatest (as : List Json) := o "scalarFunction" (Json.mkObj [("functionReference", 7),
    ("arguments", Json.arr (as.map (o "value")).toArray)])
  let case_ (t e : Json) := o "ifThen" (Json.mkObj [("ifs", Json.arr #[o "then" t]), ("else", e)])
  let fns := [(7, "greatest:fp32_fp32")]
  let one : Expr := .lit (.float 0)
  [lit "fp32", typedNull, greatest [lit "fp64", lit "fp32"], case_ (lit "fp32") (lit "fp32"),
      case_ (lit "fp64") typedNull].all (statesFloat fns) &&
    ![lit "fp64", greatest [lit "fp64"], o "cast" (o "type" (o "fp64" (Json.mkObj [])))].any
      (statesFloat fns) && !statesFloat [(7, "add")] (greatest [lit "fp32"]) &&
    argBits fns [] [] (greatest [lit "fp32"]) one == 32 &&
    argBits fns [.float] [64] (greatest [lit "fp32"]) (.bin .greatest one (.field 0)) == 64

-- A set operation's double is a `FLOAT` where either input is, an integer the first's.
#guard
  let u := unionBits
  u .float .float .float 64 32 == 32 && u .float .float .float 32 64 == 32 &&
    u .float .float .float 64 element == element && u .float .other .float 64 32 == 32 &&
    u .float .other .float 8 64 == 64 && u .float .float .other 64 8 == 64 &&
    u .int .int .int 64 32 == 64 && u .int .int .int 32 64 == 32 &&
    let l : Kind := .list .float
    u l l l (listOf 64) (listOf 32) == listOf 32 && u l l l (listOf 64) 64 == 64

/-- The entry of the function list that says the plan is one the checker wrote
(`PlanForm.written`): at no function's anchor, it reaches every expression. -/
def writtenMark : Nat × String := (0, "$written")

/-- A plan's two forms, as a reader of plans takes them (`parsePlan`): a front end's or another
producer's, or the written form, which the checker writes. -/
inductive PlanForm
  | frontEnd
  | written
  /-- Either one: arithmetic is read as a front end's. -/
  | either
  deriving BEq, DecidableEq, Repr

/-- The entry of the function list that says the plan is a front end's (`PlanForm.frontEnd`),
at an anchor past every one a plan can name (a `uint32`). -/
def frontMark : Nat × String := (2 ^ 32, "$front")

/-- Does the plan call `greatest` or `least` by its plain name, without a signature, in a form
that doesn't say what a `NULL` argument gives (ruling 568)? Substrait's `greatest` is `NULL`
where any argument is, and other producers mean the one that skips `NULL`s. The written form
means the latter, at the function table's own anchors, which is how a reader of either form
knows it; a front end's plan says `greatest_skip_null`, or gives the signature. -/
def plainExtremum (fns : List (Nat × String)) (anchor : Nat) (name : String) : Bool :=
  ["greatest", "least"].contains (baseName name) && (sigTokens name).isEmpty &&
    !fns.contains writtenMark &&
    (fns.contains frontMark ||
      !Functions.all.any fun r => r.anchor == anchor && r.name == baseName name)

-- Each form over the plain name at another anchor and at the writer's, and over the names that
-- say which one they are.
#guard
  let refused (marks : List (Nat × String)) (a : Nat) (n : String) := plainExtremum marks a n
  [("greatest", 124), ("least", 125)].all (fun (n, own) =>
    refused [frontMark] 1 n && refused [frontMark] own n && refused [] 1 n && !refused [] own n &&
    !refused [writtenMark] 1 n && !refused [writtenMark] own n &&
    [s!"{n}_skip_null", s!"{n}:any", s!"{n}:i64_i64"].all fun n => !refused [frontMark] 1 n) &&
  !refused [frontMark] 1 "coalesce"

/-- The entry of the function list that says the plan names the type `FLOAT` (`namesFloat`),
as `writtenMark` is one. -/
def floatMark : Nat × String := (0, "$float")

/-- Whether a plan names `FLOAT`: a type or a literal under the key `fp32`, or a function whose
name says it. Only from there can a value be a single. -/
partial def namesFloat : Json → Bool
  | .obj kvs => kvs.toList.any fun (k, v) => k == "fp32" || namesFloat v
  | .arr vs => vs.any namesFloat
  | .str s => (s.splitOn "fp32").length > 1
  | _ => false

-- Wherever a type can stand: a column, a list's or a struct's element, a literal, a cast's
-- target, a call's output type, a function's signature.
#guard
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let ty := o "fp32" (Json.mkObj [])
  let types := o "types" (Json.arr #[o "fp64" (Json.mkObj []), ty])
  [o "baseSchema" (o "struct" types), o "list" (o "type" ty), o "struct" types,
    o "map" (o "value" ty), o "literal" (o "fp32" (Json.num 1)), o "literal" (o "null" ty),
    o "literal" (o "emptyList" (o "type" ty)), o "cast" (o "type" ty),
    o "scalarFunction" (o "outputType" ty),
    o "extensionFunction" (o "name" (.str "greatest:fp32_fp32"))].all namesFloat &&
  !namesFloat (o "struct" (o "types" (Json.arr #[o "fp64" (Json.mkObj [])])))

/-- The entry of the function list that says the plan has a constant of under 64 bits
(`narrowConstant`), as `floatMark` is one. -/
def narrowMark : Nat × String := (0, "$narrow")

/-- Whether a plan has an integer constant of under 64 bits: a literal, or a cast of one. Only
beside one does a `BIGINT` constant need a recorded width (`recordDeclaredBits`). -/
partial def narrowConstant : Json → Bool
  | .obj kvs => kvs.toList.any fun (k, v) =>
      (k == "literal" && (narrowIntBits? v).isSome) ||
        (k == "cast" && ((field? v "type").bind narrowIntBits?).isSome &&
          (field? v "input").any constant) || narrowConstant v
  | .arr vs => vs.any narrowConstant
  | _ => false
where
  constant (j : Json) : Bool :=
    (field? j "literal").isSome || (((field? j "cast").bind (field? · "input")).any constant)

#guard
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let lit (t : String) := o "literal" (o t (Json.num 1))
  let cast (t : String) (e : Json) := o "cast" (Json.mkObj [("type", o t (Json.mkObj [])), ("input", e)])
  let column := o "selection" (Json.mkObj [])
  [lit "i8", cast "i8" (lit "i64"), cast "i8" (cast "i64" (lit "i64"))].all
      (fun e => narrowConstant (o "expressions" (Json.arr #[column, e]))) &&
    ![lit "i64", lit "fp32", cast "i8" column, cast "i64" (lit "i64")].any narrowConstant

/-- Whether a double may be a `FLOAT`'s, so that a cast of it to `DOUBLE` is kept: it is one, or
in a plan that names `FLOAT` neither the argument states its type nor its columns do
(`Expr.isDouble`; #5572, #5576). -/
def maybeFloat (fns : List (Nat × String)) (ks : List Kind) (bits : List Nat) (j : Json)
    (e : Expr) : Bool :=
  argBits fns ks bits j e == 32 ||
    fns.contains floatMark && (field? j "literal").isNone && (field? j "cast").isNone &&
      !e.isDouble (.pure ks) bits

/-- What a refusal calls an argument that is a `FLOAT`, or a list's element that may be one, and
the way on. -/
def floatArg (fns : List (Nat × String)) (ks : List Kind) (bits : List Nat) (j : Json)
    (e : Expr) : Option String :=
  let w := argBits fns ks bits j e
  if w == 32 then some "FLOAT (fp32) values is not modelled; cast them to DOUBLE first"
  else if w == element && fns.contains floatMark then
    some ("a list's or a struct's element, which may be a FLOAT (fp32) here, is not modelled; " ++
      "cast a FLOAT to DOUBLE first; a DOUBLE passes once it is stored as a column of another table")
  else none

/-- The operands of a call as sverify's writer writes 64-bit arithmetic: `+`, `-`, `*` or a
negation without an output type. The writer states a narrower check as a cast around the call
(`Write.checkedNarrow`), so without one the arithmetic is 64-bit over columns of any width
(#5543). `[]` in a plan the checker didn't write: the Ibis front end leaves out the type of
narrow arithmetic too. `[]` for any other expression, a division too: one that is NULL on
zero is written without a cast at any width. -/
def bareOperands (fns : List (Nat × String)) (j : Json) (e : Expr) : List (Json × Expr) :=
  if !fns.contains writtenMark then [] else
  match field? j "scalarFunction" with
  | none => []
  | some f =>
    if (field? f "outputType").isSome then [] else
    let args := (((field? f "arguments").bind (·.getArr? |>.toOption)).getD #[]).toList.map
      fun a => (field? a "value").getD .null
    match e, args with
    | .bin .add a b, [ja, jb] | .bin .sub a b, [ja, jb] | .bin .mul a b, [ja, jb] =>
      [(ja, a), (jb, b)]
    | .un .neg a, [ja] => [(ja, a)]
    | _, _ => []

/-- `e` under a cast to `n` bits: the writer's 64-bit arithmetic over operands of just that
width is that width's own arithmetic, checked (`Write.checkedNarrow`). Over any other operands
the cast alone says what is checked: `CAST(CAST(s AS BIGINT) + s AS INTEGER)` of a `SMALLINT`
`s` is no 16-bit arithmetic. -/
def checkedOperands (fns : List (Nat × String)) (ks : List Kind) (bits : List Nat) (n : Nat)
    (j : Json) (e : Expr) : Expr :=
  let ops := bareOperands fns j e
  let w := (ops.map fun (j, e) => argBits fns ks bits j e).foldl max 8
  if !ops.isEmpty && w == n then .un (.wrap n) e else e

/-- Is the double `f` halfway between two adjacent singles? A value rounded
to `f` and then to a single rounds twice there, and may land on the other
single than the value's nearest. -/
def singleTie (f : Float) : Bool :=
  let s := f.toFloat32
  if s.toFloat == f || s.isNaN || s.isInf then false else
  let other := Float32.ofBits (if (s.toFloat < f) == (0 ≤ f) then s.toBits + 1 else s.toBits - 1)
  (s.toFloat + other.toFloat) / 2 == f

#guard singleTie (1.0 + 2.0 ^ (-24 : Float)) && singleTie (-(1.0 + 2.0 ^ (-24 : Float)))
#guard !singleTie 0.1 && !singleTie 1.5

/-- A `DECIMAL(p, p)` cast to a string stays a call: DuckDB prints it without its integer part
(`.500`), so the text depends on the profile (D72) and a constant must not fold it. -/
def keepsDecimalText (ty : Json) (c : Const) : Bool :=
  typeKind ty == .str && (match c with | .dec _ p s => p == s | _ => false)

def castConst (ty : Json) (c : Const) : J Const := do
  if unsignedType ty then throw "unsigned integers are not supported"
  if let .null := c then return .null
  match typeKind ty with
  | .float =>
    let some f := c.toFloat? | throw "cannot cast this value to a double"
    if !isSingle ty then return .flt f
    -- To a `FLOAT`: the nearest single-precision value (#208), rounded once, as
    -- DuckDB casts (ruling 186 P3, duckdb-coerce-real). An integer within 2^53
    -- is its double exactly; a decimal or a string goes through its nearest
    -- double, which rounds to the decimal's single unless it is a tie.
    if let .int i := c then
      if 2 ^ 53 < i.natAbs then
        throw s!"a cast of {i} to FLOAT (fp32) would round twice; cast it to DOUBLE"
    if (c matches .dec .. || c matches .str _) && singleTie f then
      throw "a cast of this value to FLOAT (fp32) would round twice; cast it to DOUBLE"
    let s := f.toFloat32
    if s.isInf && !f.isInf then throw "the value does not fit a FLOAT (fp32)"
    return .flt s.toFloat
  | .int =>
    let some i := c.toInt? | throw "cannot cast this value to an integer"
    let bits := intBits ty
    if -(2 ^ (bits - 1) : Int) ≤ i ∧ i < 2 ^ (bits - 1) then return .int i
    else throw s!"cast of {i} to a {bits}-bit integer overflows"
  | .time =>
    match c with
    | .str s => match Time.parseTimestamp? s with
      | some us => return .ts us
      | none => throw s!"cannot parse timestamp '{s}'"
    | .int us | .ts us => return .ts us
    -- That day at midnight.
    | .date d => return .ts (d * Time.usPerDay)
    | _ => throw "cannot cast this value to a timestamp"
  | .date =>
    match c with
    | .str s => match Time.parseDate? s with
      | some d => return .date d
      | none => throw s!"cannot parse date '{s}'"
    | .int d | .date d => return .date d
    -- The day the instant falls on, rounding down.
    | .ts us => return .date (Time.days us)
    | _ => throw "cannot cast this value to a date"
  | .str =>
    match c with
    | .str s => return .str s
    | .bool b => return .str (if b then "true" else "false")
    | .date d => return .str (Time.strftime "%Y-%m-%d" (d * Time.usPerDay))
    | .dec m _ s => return .str (decText s m)
    | _ => throw "casts of this value to strings are not supported"
  | .tod =>
    match c with
    | .int us | .tod us =>
      if 0 ≤ us ∧ us < Time.usPerDay then return .tod us
      else throw "a time of day outside 00:00 to 24:00"
    | .ts us => return .tod (Time.timeOfDay us)
    | _ => throw "cannot cast this value to a time of day"
  -- To a smaller scale rounds half away from zero (#27).
  | .dec p s =>
    let fromDouble (k : Int) : J Int := match FloatCode.toDecimal? k p s with
      | some m => pure m
      | none => throw <| if FloatCode.infMag ≤ FloatCode.mag k then
          "cannot cast NaN or infinity to a decimal" else s!"this double does not fit DECIMAL({p}, {s})"
    let m ← match c with
      | .int i => pure (i * 10 ^ s)
      | .dec m _ s₀ => pure (if s₀ ≤ s then m * 10 ^ (s - s₀) else roundDiv10 (s₀ - s) m)
      | .flt f => fromDouble (FloatCode.ofFloat f)
      | .code k => fromDouble k
      | .str t =>
        -- `Json.parse` skips surrounding spaces, so refuse them first.
        if t.trimAscii.toString != t then throw s!"cannot parse decimal '{t}'" else
        match Json.parse t with
        | .ok (.num n) => pure (if n.exponent ≤ s then n.mantissa * 10 ^ (s - n.exponent)
            else roundDiv10 (n.exponent - s) n.mantissa)
        | _ => throw s!"cannot parse decimal '{t}'"
      | _ => throw "cannot cast this value to a decimal"
    if fitsDigits p m then return .dec m p s
    else throw s!"cast to DECIMAL({p}, {s}) overflows"
  | _ =>
    -- A constant cast to a timestamp of another precision floors to that unit
    -- (D61), which the model does not state (#2004).
    if let some t := member? ty "precisionTimestamp" then
      let p := (t.getObjValAs? Nat "precision").toOption.getD 0
      throw s!"cast to a timestamp of precision {p} is not supported: timestamps are read at microsecond precision"
    throw "unsupported cast type"

/-- A day/second interval in microseconds. -/
def intervalMicros (d : Json) : J Int := do
  let days ← (field? d "days").elim (pure 0) getInt
  let secs ← (field? d "seconds").elim (pure 0) getInt
  let sub ← (field? d "subseconds").elim (pure 0) getInt
  let p ← natD d "precision"
  let subUs : Int := if p ≥ 6 then sub / 10 ^ (p - 6) else sub * 10 ^ (6 - p)
  return (days * 86400 + secs) * 1_000_000 + subUs

/-- The months of a year/month interval. -/
def yearMonths (ym : Json) : J Int := do
  let years ← (field? ym "years").elim (pure 0) getInt
  let months ← (field? ym "months").elim (pure 0) getInt
  return 12 * years + months

/-- An interval literal as months and microseconds; `none` for other
expressions. -/
def intervalLit? (j : Json) : J (Option (Int × Int)) := do
  let some l := field? j "literal" | return none
  if let some d := field? l "intervalDayToSecond" then return some (0, ← intervalMicros d)
  if let some ym := field? l "intervalYearToMonth" then return some (← yearMonths ym, 0)
  if let some c := field? l "intervalCompound" then
    let m ← (field? c "intervalYearToMonth").elim (pure 0) yearMonths
    let us ← (field? c "intervalDayToSecond").elim (pure 0) intervalMicros
    return some (m, us)
  return none

/-- An interval literal with days or months. A duration (`ts - ts`, `d - d`)
is a number of microseconds, a total order, and a month has no place in it
that every engine gives (DuckDB reads a month as 30 days; Polars has no
duration of months): comparisons with these are refused. Written in hours or
seconds, it compares as a number. -/
def calendarInterval (l : Json) : J Bool := do
  let days (d : Json) : J Bool := do return (← (field? d "days").elim (pure 0) getInt) != 0
  if let some d := field? l "intervalDayToSecond" then return ← days d
  if let some ym := field? l "intervalYearToMonth" then return (← yearMonths ym) != 0
  if let some c := field? l "intervalCompound" then
    let m ← (field? c "intervalYearToMonth").elim (pure 0) yearMonths
    return m != 0 || (← (field? c "intervalDayToSecond").elim (pure false) days)
  return false

/-- What a plan may do with a timestamp with the time zone UTC, an instant
(`.timeTz`, D53, #1725): it is read, compared with other instants, used as a
key and carried through; the rest is refused, and says so. -/
def instantRefusal (what : String) : String :=
  s!"{what} is not supported yet (#1725): a timestamp with a time zone can be read, compared \
    with other such columns, used as a key and written back, and converted to a timestamp at \
    UTC (a cast to a timestamp, `x AT TIME ZONE 'UTC'` in SQL), which the calendar functions \
    read (D69); a function of an instant that reads a zone is refused"

/-- What a plan may do with a timestamp in nanoseconds (`.timeNs`, `.timeTzNs`, D61): as with
an instant, it is read, compared with others of its kind, used as a key, counted, its `MIN`
and `MAX` taken, and carried through. It meets a microsecond timestamp only through a cast. -/
def nanosRefusal (what : String) : String :=
  s!"{what} is not supported: a timestamp in nanoseconds (1677-09-21 to 2262-04-11) can be \
    read, compared with other such columns, used as a key, counted, its MIN and MAX taken and \
    written back; it meets a timestamp in microseconds only through a cast, which is not \
    supported yet"

/-- A timestamp kind that meets only its own kind, which `KT.join` would turn into `.other`
beside another: an instant (#1725) or a timestamp in nanoseconds (D61). -/
def _root_.Substrait.Kind.isStrictTime : Kind → Bool
  | .timeTz | .timeNs | .timeTzNs => true
  | _ => false

/-- How a message names a strict timestamp kind. -/
def _root_.Substrait.Kind.timeName : Kind → String
  | .timeNs => "a timestamp in nanoseconds"
  | .timeTzNs => "a timestamp with a time zone in nanoseconds"
  | _ => "a timestamp with a time zone"

/-- The refusal of `what` for a value of the strict timestamp kind `k`. -/
def strictRefusal (k : Kind) (what : String) : String :=
  if k matches .timeNs | .timeTzNs then nanosRefusal what else instantRefusal what

/-- How a message names a kind. -/
partial def _root_.Substrait.Kind.label : Kind → String
  | .int => "an integer" | .float => "a double" | .str => "text" | .bool => "a boolean"
  | .date => "a date" | .tod => "a time of day" | .time => "a timestamp"
  | .dec p s => s!"DECIMAL({p}, {s})"
  | .list k => s!"a list of ({k.label})"
  | .struct ks => s!"a struct of ({", ".intercalate (ks.map fun k => k.label)})"
  | .opaque => "a type that is only carried"
  | .other => "a NULL"
  | k => k.timeName

/-- The cast that gives values of kinds `a` and `b` one type: of two decimals the one that holds
both. -/
def _root_.Substrait.Kind.castHint (a b : Kind) : String :=
  match a, b with
  | .dec p s, .dec p' s' =>
    s!"cast each to {(Kind.dec (min 38 (max (p - s) (p' - s') + max s s')) (max s s')).label}"
  | _, _ => "cast one to the other's type"

/-- **Values that meet have one kind** (ruling 564, #5715): the branches of a `CASE`, the
operands of `COALESCE`, `GREATEST` and `LEAST`, a column of a set operation, a list and an
element. A column of the model holds one kind, and decimals of one scale, so `what` over
others is refused. A `NULL` has no kind; beside an instant or nanoseconds, which `KT.join`
would turn into `.other`, it is refused too (#1725). -/
def oneKind (what : String) (ks : List Kind) : J Unit := do
  if let some s := ks.find? Kind.isStrictTime then
    if let some k := ks.find? (· != s) then
      throw (strictRefusal s s!"{what} of {s.timeName} and {k.label}")
  if let some (k, k') := ks.findSome? fun k =>
      (ks.find? fun k' => !Kind.comparable k k').map (k, ·) then
    throw s!"{what} of {k.label} and {k'.label}: values that meet have one type, so {k.castHint k'}"

#guard letI := Boxes.Ambient.none; (oneKind "CASE" [.dec 9 2, .other, .dec 18 2]).toBool
#guard letI := Boxes.Ambient.none; !(oneKind "CASE" [.dec 9 2, .dec 12 3]).toBool
#guard letI := Boxes.Ambient.none; !(oneKind "CASE" [.other, .str, .int]).toBool
#guard letI := Boxes.Ambient.none; !(oneKind "UNION" [.list (.dec 9 2), .list (.dec 12 3)]).toBool
#guard letI := Boxes.Ambient.none; !(oneKind "CASE" [.timeTz, .other]).toBool
#guard letI := Boxes.Ambient.none; (Kind.dec 9 2).castHint (.dec 12 5) == "cast each to DECIMAL(12, 5)"

def parseConstLiteral (j : Json) : J Const := do
  if intTags.any (fun (k, _) => (field? j k).isSome) &&
      (field? j "typeVariationReference").any (·.getNat?.toOption != some 0) then
    throw "unsigned integers are not supported"
  let keys := ["boolean", "i8", "i16", "i32", "i64", "fp32", "fp64", "string", "fixedChar",
    "varChar", "null", "decimal",
    "precisionTimestamp", "timestamp", "precisionTimestampTz", "timestampTz", "date",
    "precisionTime", "time", "intervalDayToSecond", "intervalYearToMonth",
    "intervalCompound"]
  match ← oneof "literal" j keys with
  | ("precisionTimestampTz", _) | ("timestampTz", _) =>
    throw (instantRefusal "a literal timestamp with a time zone")
  | ("boolean", b) => return .bool (← b.getBool?)
  | ("string", s) => return .str (← s.getStr?)
  -- `CHAR(n)` literals (Calcite types `'abc'` as `CHAR(3)`) hold exactly their
  -- `n` characters. Engines disagree on what trailing blanks mean (PAD SPACE
  -- comparisons, casts that strip them), so those are refused; without them a
  -- CHAR literal is its string. Comparisons with one are refused in
  -- `parseExpr`, since PAD SPACE also ignores the other side's trailing blanks.
  | ("fixedChar", s) =>
    let s ← s.getStr?
    if s.endsWith " " then throw "CHAR literals with trailing blanks are not supported (blank padding)"
    return .str s
  | ("varChar", v) =>
    let s ← (← field v "value").getStr?
    if s.length > (← natD v "length") then throw "VARCHAR literal longer than its type"
    return .str s
  | ("null", t) =>
    -- No constant of an opaque column's type, not even NULL (D67 K6).
    if typeKind t == .opaque then throw (opaqueRefusal "a constant of its type")
    return .null
  | ("fp32", n) | ("fp64", n) =>
    -- An `fp32` literal is the single-precision value its digits round to,
    -- which a double holds exactly (#208).
    let single := isSingle j
    let f ← match n with
      | .num x => pure (floatOfScientific x.mantissa x.exponent)
      | .str s => match (Const.str s).toFloat? with
        | some f => pure f
        | none => throw s!"cannot parse double {s}"
      | _ => throw "malformed floating-point literal"
    return .flt (if single then f.toFloat32.toFloat else f)
  | ("decimal", d) =>
    let some bytes := Base64.decode (← (← field d "value").getStr?)
      | throw "malformed decimal literal"
    return .dec (Base64.leSigned bytes) (← natD d "precision") (← natD d "scale")
  | ("intervalDayToSecond", d) => return .int (← intervalMicros d)
  | ("date", d) => return .date (← getInt d)
  | ("timestamp", us) => return .ts (← getInt us)
  | ("time", us) => return .tod (← getInt us)
  | ("intervalCompound", c) =>
    if let some ym := field? c "intervalYearToMonth" then
      if (← yearMonths ym) != 0 then
        throw "month and year intervals are only supported added to a date or timestamp"
    return .int (← (field? c "intervalDayToSecond").elim (pure 0) intervalMicros)
  | ("intervalYearToMonth", ym) =>
    if (← yearMonths ym) != 0 then
      throw "month and year intervals are only supported added to a date or timestamp"
    return .int 0
  -- A time of day, in units of 10⁻ᵖ s since midnight.
  | ("precisionTime", t) =>
    let p ← natD t "precision"
    let v ← getInt (← field t "value")
    if p ≤ 6 then return .tod (v * 10 ^ (6 - p))
    else throw "times finer than microseconds are not supported"
  -- Precision `p` counts units of 10⁻ᵖ s (a `TIMESTAMP '…'` literal may be at 0).
  | ("precisionTimestamp", t) =>
    let p ← natD t "precision"
    let v ← getInt (← field t "value")
    if p ≤ 6 then return .ts (v * 10 ^ (6 - p))
    -- Only a virtual table's cell may be finer (`timestampCell`, ruling 457): there its
    -- column gives the unit, where an expression's literal has the kind of microseconds.
    else throw (nanosRefusal "a literal timestamp finer than microseconds")
  | (k, n) =>
    let i ← getInt n
    -- An integer literal holds its tag's width (#1491); the model's integers
    -- are unbounded, so the width is checked here, where the tag is known.
    let bits : Nat := (intTags.lookup k).getD 0
    if bits != 0 && !(decide (-((2 : Int) ^ (bits - 1)) ≤ i) && decide (i < 2 ^ (bits - 1))) then
      throw s!"{k} literal {i} does not fit {k}"
    return .int i

/-- `negate` of a double, as the parse writes it (`mkFloatCall`): IEEE's negation, and
SQL's one NaN stays NaN, read as one NaN (D31). -/
def negateExpr (a : Expr) : Expr :=
  .ifThen (.bin .eq a (.lit (.float FloatCode.nan))) a (.un .fneg a)

/-- Negation of a double constant, as `negateExpr` evaluates it: IEEE's, so `-0.0` and
`0.0` swap, and a NaN of either sign stays as it is (#2799). -/
def fneg (c : Int) : Int := if FloatCode.canon c == FloatCode.nan then c else FloatCode.negI c

-- `ABS` of a double clears the sign (D57, #3774): `abs(-0.0)` is `+0.0`.
#guard letI := Boxes.Ambient.none
  [FloatCode.negZero, 0, FloatCode.ofFloat (-1.5), FloatCode.negInf, FloatCode.nan].map
    (fun c => (Expr.absOf (.lit (.float c))).eval []) ==
  [.float 0, .float 0, .float (FloatCode.ofFloat 1.5), .float FloatCode.posInf, .float FloatCode.nan]
#guard letI := Boxes.Ambient.none; (Expr.absOf (.lit .null)).eval [] == .null

/-- Fold a core function (casts and numbers) applied to constants: the fold
of the function of this name, if the parser folds it. -/
def foldCoreFn? : String → Option (List Const → Option Const)
  -- Negating a double is `negateExpr`'s value (`fneg`).
  | "negate" => some (fun
    | [.int i] => some (.int (-i))
    | [.dec m p s] => some (.dec (-m) p s)
    | [.code c] => some (.code (fneg c))
    | [c] => c.toFloat? >>= fun f => some (.code (fneg (FloatCode.ofFloat f)))
    | _ => none)
  | "trunc" => some (fun
    | [c] => c.toFloat? >>= fun f => some (.flt (if f ≥ 0 then f.floor else f.ceil))
    | _ => none)
  | _ => none

-- The fold is the evaluation (#2799): `negate` of each zero, of NaN of either sign and of
-- the infinities folds to `negateExpr`'s value, and a constant read as a `Float` too.
#guard letI := Boxes.Ambient.none
  [0, FloatCode.negZero, FloatCode.nan, FloatCode.negNan, FloatCode.one, FloatCode.negOne,
    FloatCode.posInf, FloatCode.negInf].all fun c =>
    match (foldCoreFn? "negate").bind (· [.code c]), (negateExpr (.field 0)).eval [.float c] with
    | some (.code k), .float k' => k == k'
    | _, _ => false
#guard (match (foldCoreFn? "negate").bind (· [.flt 0.0]),
    (foldCoreFn? "negate").bind (· [.flt (-0.0)]) with
  | some (.code a), some (.code b) => a == FloatCode.negZero && b == 0
  | _, _ => false)

/-- Fold a temporal function (intervals) applied to constants, as
`foldCoreFn?`. -/
def foldTemporalFn? : String → Option (List Const → Option Const)
  | "to_seconds" => some (fun
    | [c] => c.toFloat? >>= fun f => roundMicros? (f * 1000000.0) >>= (some ∘ .int)
    | _ => none)
  | "to_minutes" => some (fun
    | [c] => c.toInt? >>= fun i => some (.int (i * 60_000_000))
    | _ => none)
  | "to_hours" => some (fun
    | [c] => c.toInt? >>= fun i => some (.int (i * 3_600_000_000))
    | _ => none)
  | "to_days" => some (fun
    | [c] => c.toInt? >>= fun i => some (.int (i * 86_400_000_000))
    | _ => none)
  -- Intervals are plain microseconds here, so normalizing them changes nothing.
  | "normalized_interval" => some (fun | [c] => some c | _ => none)
  | _ => none

/-- The fold of a function applied to constants, if it is one the parser
knows: the first area whose fold knows it. No two areas share a name. -/
def foldFn? (name : String) : Option (List Const → Option Const) :=
  foldCoreFn? name <|> foldTemporalFn? name

partial def constOf? (fns : List (Nat × String)) (j : Json) : J (Option Const) := do
  if let some l := field? j "literal" then
    -- A list or a struct is no constant to fold: `parseExpr` reads it.
    if ["list", "emptyList", "struct"].any (field? l · |>.isSome) then return none
    -- An instant literal is the conversion of a timestamp: `parseExpr` reads it (D53).
    if ["precisionTimestampTz", "timestampTz"].any (field? l · |>.isSome) then return none
    -- Months are not microseconds: `temporalArith` reads these.
    if let some (m, _) ← intervalLit? j then
      if m != 0 then return none
    return some (← parseConstLiteral l)
  if let some c := field? j "cast" then
    -- A cast to an instant keeps its kind: `parseExpr` reads it as the conversion.
    if typeKind (← field c "type") == .timeTz then return none
    let some x ← constOf? fns (← field c "input") | return none
    let ty ← field c "type"
    if keepsDecimalText ty x then return none
    -- An integer outside the calendar (D32) is the cast's overflow, as of a
    -- column: `parseExpr` reads it (#4441, W13).
    if let (.time, .int us) := (typeKind ty, x) then
      if us < Time.tsMin || Time.tsMax < us then return none
    -- A `TRY_CAST` of a number the fold has no value for is read as of a
    -- column, by `parseExpr`: NULL, or its own refusal (W35). Of any other
    -- constant the fold's refusal stands: a column's cast of a timestamp is
    -- `CAST`'s, not `TRY_CAST`'s NULL.
    if field? c "failureBehavior" == some (.str "FAILURE_BEHAVIOR_RETURN_NULL") &&
        (x matches .int _ | .flt _ | .code _ | .dec ..) then
      return (castConst ty x).toOption
    return some (← castConst ty x)
  if let some f := field? j "scalarFunction" then
    let anchor ← natD f "functionReference"
    let some name := fns.lookup anchor | return none
    -- Only a call the parser folds is read further. `parseExpr` asks every
    -- node, and reading the arguments of others walked a chain of `OR`s
    -- (`x IN (...)`) again at each of its levels (#1902).
    let some fold := foldFn? (baseName name) | return none
    let args ← (← arrD f "arguments").mapM fun a => do constOf? fns (← field a "value")
    let some cs := args.mapM id | return none
    -- `negate` of the least integer of its width does not fit it: the call
    -- reads it, by its `overflow` (#241). The width is a literal's or a cast's;
    -- of any other constant the call reads it too (#4441, W12).
    if let ("negate", [.int i], [aj]) := (baseName name, cs, ← (← arrD f "arguments").mapM (field · "value")) then
      let width? := match field? aj "literal", field? aj "cast" with
        | some l, _ => some (intBits l)
        | none, some c => (field? c "type").map intBits
        | none, none => none
      let some w := width? | return none
      if i == -(2 ^ (w - 1) : Int) then return none
    return fold cs
  return none

def constExpr : Const → J Expr
  | .int i => pure (.lit (.int i))
  | .flt f => pure (.lit (.float (FloatCode.ofFloat f)))
  | .code c => pure (.lit (.float c))
  | .date c => pure (.lit (.date c))
  | .ts c => pure (.lit (.ts c))
  | .tod c => pure (.lit (.tod c))
  | .str s => pure (.lit (.str s))
  | .bool b => pure (.lit (.bool b))
  | .null => pure (.lit .null)
  | .dec m p s => pure (.un (.decimal p s) (.lit (.int m)))

/-! ## Argument kinds

The parser dispatches on a function's base name, and the model has one
integer type for integers, doubles (as codes), timestamps (µs), dates (days)
and intervals (µs). So the arguments' kinds must be checked: `add:date_iday`
would otherwise add days and microseconds. A signature suffix (`date_iday`, as
in the extension's signatures) is checked against the arguments the parser sees; a literal
argument (or one built only from literals) has no kind of its own (a
timestamp literal is an integer), so only the signature speaks for it. -/

/-- Functions of doubles only: integer arguments are converted. -/
def doubleFns : List String := ["atan2", "logb"] ++ FMath.all.map (·.name)

/-- Functions whose arguments are numbers, timestamps or intervals. -/
def arithmeticFns : List String :=
  ["add", "subtract", "multiply", "divide", "modulus", "power", "negate", "abs"] ++
    bitFns ++ doubleFns
where
  bitFns := ["bitwise_not", "shift_left", "shift_right"] ++ BitOp.all.map (·.name)

/-- Functions that compare their arguments: these must have one kind. -/
def comparisonFns : List String :=
  ["equal", "not_equal", "lt", "gt", "lte", "gte", "is_distinct_from", "is_not_distinct_from",
   "list_lt"]

/-- Functions on strings, by each of their names, with the positions of their
arguments that are integers (`substring`'s start and length): `Functions.strings`. -/
def stringFns : List (String × List Nat) :=
  Functions.strings.flatMap fun r => (r.name :: r.aliases).map (·, r.ints)

/-- Functions on booleans. -/
def booleanFns : List String := ["and", "or", "not", "xor"]

/-- The scalar functions that take an instant: comparisons, NULL tests, `coalesce`. -/
def instantFns : List String := comparisonFns ++ ["is_null", "is_not_null", "coalesce"]

/-- The aggregates and window functions that take an instant. -/
def instantMeasures : List String := ["min", "max", "count"]

def checkArgKinds (name : String) (cols : List Kind) (args : List Expr) : J Unit := do
  let base := baseName name
  let sigs := (sigTokens name).map argSig
  -- `none` for expressions of literals.
  let ks := args.map fun e =>
    if e.readsField || (e.kind cols).isStrictTime then some (e.kind cols) else none
  let strictK := ks.findSome? (·.filter Kind.isStrictTime)
  let strict := arithmeticFns.contains base || comparisonFns.contains base
  if strict then
    if let some t := sigs.findSome? (fun | .unknown t => some t | _ => none) then
      throw s!"{name}: argument type '{t}' is not supported"
  if arithmeticFns.contains base then
    if sigs.any (· matches .kind .date) || ks.any (· == some .date) then
      throw s!"{name}: date arithmetic is not in the Lean model (dates are days, intervals microseconds)"
    -- A day of a zoned timestamp is 23 or 25 hours across a switch to or from
    -- daylight saving time.
    if ks.any (· == some .timeTz) then
      throw (instantRefusal s!"{name}: arithmetic on a timestamp with a time zone (daylight saving time)")
  -- Refused by default (S2): one list holds what takes an instant, or nanoseconds.
  if let some k := strictK then
    if !instantFns.contains base then throw (strictRefusal k s!"{name} of {k.timeName}")
  if comparisonFns.contains base then
    let known := ((ks.filterMap id).filter (· != .other)) ++
      sigs.filterMap (fun | .kind k => some k | _ => none)
    if let k :: rest := known then
      -- An instant, or nanoseconds, is not comparable with another timestamp or an integer.
      if let some s := known.find? Kind.isStrictTime then
        if known.any (· != s) then
          throw (strictRefusal s s!"{name}: compares {s.timeName} with another kind")
      -- A list of `NULL`s alone compares with a list of any type.
      if rest.any fun k' => k'.numeric != k.numeric &&
          !((k.isOpen || k'.isOpen) && Kind.comparable k k') then
        throw s!"{name}: compares values of different types"
  -- `Rel.eval` gives `NULL` for a string or boolean function of anything
  -- else; DataFusion would cast the argument (`1 || 'a'` is `'1a'`).
  let want (k : Nat) : Option Kind :=
    if booleanFns.contains base then some .bool
    else match stringFns.lookup base with
      | some ints => some (if ints.contains k then .int else .str)
      | none => none
  if base == "cardinality" then
    if let [some k] := ks then
      if !(k matches .list _ | .other) then throw s!"{name}: argument of kind {repr k}, not a list"
  for (k, i) in ks.zipIdx do
    if let (some w, some k) := (want i, k) then
      if k != .other && k != w then
        throw s!"{name}: argument {i + 1} is of kind {repr k}, not {repr w}"
  -- A variadic signature (`and:bool`) names the type of every argument once.
  let sigs := match sigs.getLast? with
    | some s => sigs ++ List.replicate (args.length - sigs.length) s
    | none => sigs
  for (s, k) in sigs.zip ks do
    match s, k with
    | .kind want, some k =>
      if k != .other && k.numeric != want.numeric then
        throw s!"{name}: argument of kind {repr k} where the signature says {repr want}"
    | .interval, some k =>
      if k != .other && k != .int && k != .time then
        throw s!"{name}: argument of kind {repr k} where the signature says an interval"
    | _, _ => pure ()

#guard letI := Boxes.Ambient.none; (checkArgKinds "add:date_iday" [.date] [.field 0, .lit (.int 86400000000)]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "add" [.timeTz] [.field 0, .lit (.int 86400000000)]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "add" [.date] [.field 0, .lit (.int 86400000000)]).toBool == false
-- Two columns of the two kinds are refused: `Kind.numeric` changes decimals only.
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt" [.time, .timeTz] [.field 0, .field 1]).toBool == false
-- An instant (#1725) is compared with another instant, never with a naive timestamp.
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt" [.timeTz, .timeTz] [.field 0, .field 1]).toBool
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt" [.timeTz, .time] [.field 0, .field 1]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "equal" [.time, .timeTz] [.field 0, .field 1]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt:date_date" [.date] [.field 0, .field 0]).toBool
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt:date_pts" [.date] [.field 0, .lit (.int 0)]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt" [.date, .time] [.field 0, .field 1]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "lt" [.time] [.field 0, .bin .sub (.lit (.int 9)) (.lit (.int 1))]).toBool
#guard letI := Boxes.Ambient.none; (checkArgKinds "add:pts_iday" [.time] [.field 0, .lit (.int 1)]).toBool
#guard letI := Boxes.Ambient.none; (checkArgKinds "add:i64_i64" [.float] [.field 0, .lit (.int 1)]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "and:bool" [.bool, .bool, .int] [.field 0, .field 1, .field 2]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "concat" [.int] [.field 0, .lit (.str "a")]).toBool == false
#guard letI := Boxes.Ambient.none; (checkArgKinds "substring" [.str, .int] [.field 0, .field 1]).toBool
#guard letI := Boxes.Ambient.none; (checkArgKinds "or" [.bool, .int] [.field 0, .field 1]).toBool == false

/-! ## Eager conditionals

`Expr.ifThen` evaluates only the branch it takes (`analysis/Sverify/Analysis/Safety.lean`),
as DataFusion's `CASE` does. Two conditionals are eager in DataFusion, though:
`COALESCE` evaluates all its arguments, and the simplifier rewrites a `CASE`
with a boolean value into `AND`/`OR`, which evaluate both sides. The parser
makes these eager by evaluating the other branches in the condition as well:
`c AND (x IS NULL OR … OR TRUE)` is true exactly where `c` is, and evaluates
every `x` on every row. -/

/-- Does evaluating the expression always evaluate `x`? (Not when `x` is only
in a branch of a conditional.) -/
def evaluates (x : Expr) : Expr → Bool
  | e@(.lit _) | e@(.field _) => e == x
  | e@(.un _ a) => e == x || evaluates x a
  | e@(.bin _ a b) => e == x || evaluates x a || evaluates x b
  | e@(.ifThen c _ _) => e == x || evaluates x c
  | e@(.hof _ l _) => e == x || evaluates x l

/-- Does `c` evaluate everything `x` may evaluate? A `CASE` is covered when its
condition and both branches are: a written plan's nested `CASE`s are the
branches of one `CASE` that `eagerly` already evaluated (#238). -/
def covered (c : Expr) : Expr → Bool
  | .lit _ => true
  | x@(.ifThen d t e) => evaluates x c || (covered c d && covered c t && covered c e)
  | x => evaluates x c

/-- The condition `c`, also evaluating each of `xs` on every row. Expressions
it evaluates already are left out, so the parser reads its own written plans
back unchanged. -/
def eagerly (c : Expr) (xs : List Expr) : Expr :=
  match xs.filter fun x => !covered c x with
  | [] => c
  | x :: rest =>
    let tail := rest.foldl (fun acc y => .bin .or acc (.un .isNull y)) (.un .isNull x)
    .bin .and c (.bin .or tail (.lit (.bool true)))

/-! ## Function options

Substrait lets a plan choose some behaviours (`overflow`, `rounding`, …); a
consumer takes the first preference it supports. The reference's choices are
`Profile.reference.table` (`core/Sverify/Core/Options.lean`, #444): an option is
known for a call when its group takes it, and accepted when the reference's
choice is one of its preferences. A choice may also accept behaviours that
differ from the model's only on rows where `analysis/Sverify/Analysis/Safety.lean`
reports an error anyway (what `MIN / -1` gives); anything else is refused. -/

/-- The group whose options a call of `base` takes (`Functions.groups`), on
doubles when `float`; `none` for a call that takes none. The names the parser
reads options of, by their rows in `Functions.lean`; `contains` (read as
`strpos`) has no row of its own, and the remainder of doubles is
`sverify_fmod`'s row. sverify's own functions have no YAML, so no options. -/
def optionGroup (base : String) (float : Bool) : Option String :=
  match base with
  | "add" | "subtract" | "multiply" => some (if float then "fp.arith" else "int.arith")
  | "negate" => some (if float then "fp.neg" else "int.arith")
  | "power" => some (if float then "fp.pow" else "int.pow")
  | "divide" => some (if float then "fp.div" else "int.div")
  | "modulus" => some (if float then "fp.mod" else "int.mod")
  | "abs" => if float then none else some "int.abs"
  | "sum" | "avg" => some (if float then "agg.fsum" else "agg.isum")
  | "round" => if float then some "fp.round" else none
  -- Of integers too: they are converted to doubles, as `avg`'s.
  | "variance" | "std_dev" => some "agg.var"
  | "like" | "contains" | "starts_with" | "ends_with" | "strpos" => some "str.match"
  | "upper" | "lower" => some "str.case"
  | "substring" => some "str.sub"
  -- The elementary functions and logarithms, of integers too.
  | b => if doubleFns.contains b then (Functions.all.find? (·.name == b)).map (·.group) else none

/-- The preferences an option of `base` may list (`none`: any), and whether
the option is known at all. `float` says the call is on doubles. The reference's table also
answers a division of doubles at `on_domain_error` = `NAN`, which only the constructor of IEEE
division asks for (`Ctor.asks`): stated on a `divide` it would say nothing of the other mode,
whose domain error raises, so a plan cannot state it. -/
def optionAccepts (base : String) (float : Bool) (opt : String) : Option (Option (List String)) :=
  (optionGroup base float).bind fun g =>
    if g == "fp.div" && opt == "on_domain_error" then some (some ["ERROR"])
    else Profile.reference.table.accepts g opt

/-- The names the parser reads options of: the function tables' and the parser's own. -/
private def optionNames : List String :=
  (Functions.all.map (·.name) ++ doubleFns ++
    ["contains", "concat", "sum", "avg", "variance", "std_dev", "modulus", "abs", "power"]).eraseDups

-- Each group `optionGroup` gives a name with a row is one of that name's rows'.
#guard optionNames.all fun base => [false, true].all fun float =>
  match optionGroup base float, Functions.all.filter (·.name == base) with
  | some g, rows@(_ :: _) => rows.any (·.group == g) || (base == "modulus" && g == "fp.mod")
  | _, _ => true

/-- The preferences of option `opt` of `base` that the model supports, in the plan's order (Substrait
tries them in order, so the first is the one that applies). -/
def supportedPrefs (base : String) (float : Bool) (opt : String) (prefs : List String) : List String :=
  match optionAccepts base float opt with
  | some (some ok) => prefs.filter ok.contains
  | _ => prefs

/-- The options of a call, refused if one is not supported, with each option's preferences cut to the
supported ones: the first of what is left is the one `optionPref` reads, so the check and the parse
agree on the preference (R1). -/
def checkOptions (name : String) (float : Bool) (opts : List Json) : J (List Json) := do
  let base := baseName name
  opts.mapM fun o => do
    let opt ← (← field o "name").getStr?
    -- `concat`'s `null_handling` is checked where it is parsed.
    if base == "concat" && opt == "null_handling" then return o
    let prefs ← (← arrD o "preference").mapM (·.getStr?)
    match optionAccepts base float opt with
    | none => throw s!"{name}: option {opt} is not supported"
    | some none => return o
    | some (some ok) =>
      let kept := supportedPrefs base float opt prefs
      if !prefs.isEmpty && kept.isEmpty then
        throw s!"{name}: option {opt} = {prefs} is not supported (the model does {ok})"
      return o.setObjVal! "preference" (Json.arr (kept.map Json.str).toArray)

#guard (checkOptions "add" false [Json.mkObj [("name", "overflow"),
  ("preference", Json.arr #["ERROR", "SILENT"])]]).toBool
#guard (checkOptions "add" false [Json.mkObj [("name", "overflow"),
  ("preference", Json.arr #["SATURATE"])]]).toBool
#guard (checkOptions "divide" false [Json.mkObj [("name", "overflow"),
  ("preference", Json.arr #["SATURATE"])]]).toBool == false
#guard (checkOptions "add" false [Json.mkObj [("name", "overflow"),
  ("preference", Json.arr #["SILENT"])]]).toBool
#guard (checkOptions "divide" true [Json.mkObj [("name", "on_division_by_zero"),
  ("preference", Json.arr #["LIMIT"])]]).toBool
#guard (checkOptions "divide" false [Json.mkObj [("name", "on_division_by_zero"),
  ("preference", Json.arr #["IEEE"])]]).toBool == false
#guard (checkOptions "divide" true [Json.mkObj [("name", "on_domain_error"),
  ("preference", Json.arr #["NAN"])]]).toBool == false
#guard (checkOptions "divide" true [Json.mkObj [("name", "on_domain_error"),
  ("preference", Json.arr #["ERROR"])]]).toBool
#guard [("nan_creation", "NAN"), ("float_overflow", "INFINITY")].all fun (o, b) =>
  !(checkOptions "divide" true [Json.mkObj [("name", o), ("preference", Json.arr #[b])]]).toBool
#guard (checkOptions "add" true [Json.mkObj [("name", "rounding"),
  ("preference", Json.arr #["TIE_AWAY_FROM_ZERO"])]]).toBool == false
#guard (checkOptions "like:str_str" false [Json.mkObj [("name", "case_sensitivity"),
  ("preference", Json.arr #["CASE_SENSITIVE"])]]).toBool
#guard (checkOptions "like:str_str" false [Json.mkObj [("name", "case_sensitivity"),
  ("preference", Json.arr #["CASE_INSENSITIVE"])]]).toBool == false
#guard (checkOptions "upper:str" false [Json.mkObj [("name", "char_set"),
  ("preference", Json.arr #["ASCII_ONLY"])]]).toBool == false


/-! ## Dates and intervals

Intervals of days and seconds are microseconds in the model, so they add to
timestamps as integers. Month intervals, and anything added to a DATE (which
is days), are read here instead: `x + INTERVAL '1 month 2 days'` adds the
months first, then the days, as DataFusion does. -/

/-- The kind of an argument: its expression's, or for a literal, its type's
(a date or timestamp literal is an integer in the model). -/
def argKind (cols : List Kind) (j : Json) (e : Expr) : Kind :=
  if e.readsField then e.kind cols else
  match field? j "literal", field? j "cast" with
  | some l, _ =>
    if (field? l "date").isSome then .date
    else if (field? l "precisionTimestamp").isSome || (field? l "timestamp").isSome then .time
    else if (field? l "precisionTimestampTz").isSome || (field? l "timestampTz").isSome then .timeTz
    else if (field? l "precisionTime").isSome || (field? l "time").isSome then .tod
    else .other
  -- A constant cast (`DATE '2024-01-31'` is a cast of a string).
  | none, some c => match typeKind ((field? c "type").getD .null) with
    | .date => .date
    | .time => .time
    | .timeTz => .timeTz
    | _ => .other
  -- A constant computed from literals (`DATE '2024-12-30' + 3 days`) has the
  -- kind of its operation; only a literal's own kind is lost (`litKind`).
  | none, none => match e with
    | .lit _ => .other
    | _ => e.kind cols

/-- `x ± interval` where `x` is a DATE, or a timestamp and the interval has
months. `none` for other calls, which `mkCall` reads. `a` is `aj`, parsed, and `bj` is
parsed only for a DATE, whose call ends here: the caller parses no operand a second time,
or a sum would take twice as long for each term (#6901). -/
def temporalArith (parse : Json → J Expr) (cols : List Kind) (sub : Bool) (a : Expr)
    (aj bj : Json) (out : Kind) : J (Option Expr) := do
  let ka := argKind cols aj a
  -- A time of day plus a constant interval wraps around midnight, both ways
  -- (`duckdb-time-plus-interval`): `timeOfDay` of the sum, the interval
  -- brought into one day so the sum stays small. DuckDB drops an interval's
  -- months there; the model refuses them.
  if ka == .tod then
    let some (m, us) ← intervalLit? bj
      | throw "a time of day plus an interval is only supported for constant intervals"
    if m != 0 then throw "a time of day plus months or years is not supported"
    let c := (if sub then -us else us) % Time.usPerDay
    return some (.un .timeOfDay (.bin .add a (.lit (.int c))))
  if ka != .date && ka != .time then return none
  -- Calcite types `DATE + INTERVAL` as a timestamp; under a cast to DATE
  -- (`parseExpr` retypes it) that is the date.
  if ka == .date && out == .time then
    throw "a date plus an interval typed as a timestamp is not supported"
  let iv ← intervalLit? bj
  if ka == .time && (iv.all fun (m, _) => m == 0) then return none
  -- A month interval literal is not an expression of its own.
  let b ← match iv with
    | some (_, us) => pure (Expr.lit (.int us))
    | none => parse bj
  -- DataFusion's `d - e` is a duration, which it compares with intervals as
  -- `(months, days, nanoseconds)` and fails to beyond ±2⁶³ ns; `date_diff`
  -- is the number of days.
  if ka == .date && argKind cols bj b == .date then
    throw "date - date is not modelled yet (an interval of days, #342); use date_diff"
  let (months, rest) := match iv with
    | some (m, us) => (if sub then -m else m, if us == 0 then none else some (Expr.lit (.int us)))
    | none => (0, some b)
  if ka == .time then
    let x := Expr.un (.addMonths months true) a
    return some (match rest with
      | none => x
      | some r => .bin (if sub then .sub else .add) x r)
  let x := if months == 0 then a else Expr.un (.addMonths months false) a
  let some r := rest | return some x
  -- The days: a constant, or a count times a constant interval of whole days.
  let days ← match r with
    | .lit (.int us) =>
      if us % Time.usPerDay != 0 then throw "a date plus a part of a day is not supported"
      pure (Expr.lit (.int (us / Time.usPerDay)))
    | .bin .mul n (.lit (.int us)) =>
      if us % Time.usPerDay != 0 || us == 0 then
        throw "a date plus a part of a day is not supported"
      if n.kind cols != .int && n.readsField then
        throw "a date plus an interval is only supported with an integer count of days"
      pure (if us == Time.usPerDay then n else .bin .mul n (.lit (.int (us / Time.usPerDay))))
    | _ => throw "a date plus an interval is only supported for constants, or a count of days"
  let days := if !sub then days else match days with
    | .lit (.int k) => .lit (.int (-k))
    | e => .un .neg e
  return some (.bin .dateAdd x days)

-- A time of day plus months or years is refused, so no call of the model adds months to a
-- TIME and none reads `time_interval_months` (`optionApplies`).
#guard letI := Boxes.Ambient.none
  match temporalArith (fun _ => pure (.field 0)) [.tod] false (.field 0)
    (Json.mkObj [("selection", Json.null)])
    (Json.mkObj [("literal", Json.mkObj [("intervalYearToMonth",
      Json.mkObj [("months", Json.num 1)])])]) .tod with
  | .error e => e == "a time of day plus months or years is not supported"
  | .ok _ => false

/-- The preference of option `name` that applies: the first one, or `dflt`
when the plan omits it. `checkOptions` has checked them and kept the supported ones. -/
def optionPref (name dflt : String) (opts : List Json) : String := Id.run do
  for o in opts do
    if (field? o "name") == some (.str name) then
      if let some (Json.str m) := ((field? o "preference").bind (·.getArr? |>.toOption)).bind (·[0]?) then
        return m
  return dflt

/-- `on_division_by_zero`; `ERROR` when the plan omits it (#185). -/
def divByZeroMode : List Json → String := optionPref "on_division_by_zero" "ERROR"

/-- `division_type`; `TRUNCATE` when the plan omits it. -/
def divisionTypeMode : List Json → String := optionPref "division_type" "TRUNCATE"

/-- The preference the parse reads for option `opt` of a call, after `checkOptions`. -/
private def chosen (name : String) (float : Bool) (opt dflt : String) (prefs : List String) : Option String :=
  (checkOptions name float [Json.mkObj [("name", opt), ("preference", Json.arr (prefs.map Json.str).toArray)]]).toOption.map
    (optionPref opt dflt)

-- The first supported preference applies, not the first listed (R1): an integer `divide` with
-- `["IEEE", "NULL"]` divides by zero to `NULL`; `["ERROR", "LEFT_OF_BEGINNING"]` of `substring`'s
-- `negative_start` is `LEFT_OF_BEGINNING`; a double `modulus` with `["IEEE", "NULL"]` is `NULL`.
#guard chosen "divide" false "on_division_by_zero" "ERROR" ["IEEE", "NULL"] == some "NULL"
#guard chosen "substring" false "negative_start" "WRAP_FROM_END" ["ERROR", "LEFT_OF_BEGINNING"] ==
  some "LEFT_OF_BEGINNING"
#guard chosen "modulus" true "on_division_by_zero" "ERROR" ["IEEE", "NULL"] == some "NULL"
#guard chosen "divide" false "on_division_by_zero" "ERROR" ["IEEE"] == none

/-- `a / b` (`div`, which raises on a zero divisor) under `on_division_by_zero`
= `mode`. Other than `ERROR`, the mode is a `CASE` on the divisor:

* `NULL`: `NULL`.
* `IEEE` (doubles): `±∞` by the sign of `a`, and NaN for `0 / 0`. The model
  has one zero (#89), which is positive.
* `LIMIT` (doubles): `±∞` by the sign of `a`, `0 / 0` included.

A NaN dividend stays NaN (`on_domain_error` = `NAN`). `NULL` stays `NULL`. -/
def divByZero (mode : String) (float : Bool) (div : Expr → Expr → Expr) (a b : Expr) : Expr :=
  -- Constants of the operands' kind: a double's code, or an integer (#923).
  let lit (i : Int) : Expr := .lit (if float then .float i else .int i)
  let nan := lit FloatCode.nan
  let byZero : Expr := match mode with
    | "IEEE" => .ifThen (.bin .eq a nan) nan
        (.ifThen (.bin .lt a (lit 0)) (lit FloatCode.negInf)
          (.ifThen (.bin .lt (lit 0) a) (lit FloatCode.posInf) nan))
    | "LIMIT" => .ifThen (.bin .eq a nan) nan
        (.ifThen (.bin .lt a (lit 0)) (lit FloatCode.negInf) (lit FloatCode.posInf))
    | _ => if float then .ifThen (.bin .eq a nan) nan (.lit .null) else .lit .null
  if mode == "ERROR" then div a b else
  .ifThen (.un .not (.bin .eq b (lit 0))) (div a b)
    (.ifThen (.un .isNull b) (.lit .null) (.ifThen (.un .isNull a) (.lit .null) byZero))

/-- `e`, a regular expression function of the constant pattern `p`, if
`p` is in the supported subset (`Text.simpleRegex`). -/
def simpleRegex (p : String) (e : Expr) : J Expr :=
  if Text.simpleRegex p then pure e
  else throw s!"the regular expression {p.quote} is outside the supported subset"

/-- `regexp_replace(a, p, r)`, if RE2 accepts the replacement `r` for `p`. -/
def replacement (p r : String) (global : Bool) (a : Expr) : J Expr :=
  if Text.simpleRegex p && !Text.rewriteOk (Text.regexGroups p) r.toList then
    throw s!"the replacement {r.quote} of regexp_replace is invalid for {p.quote}"
  else simpleRegex p (.un (.regexReplace p r global) a)

/-! ## Function calls

`mkCall` maps Substrait standard-extension functions onto the modelled ones,
one area at a time, the areas of `Write.lean`: core, strings, temporal,
nested. Each area's `mk…Call?` gives `none` for a function it does not know.
Its last arm reads the area's table (`core/Sverify/Core/Functions.lean`): a row
marked `.plain` is read as its constructor, so a function that maps
one-to-one onto a constructor needs only its row. The others get an arm of
their own, at the end of the area's dispatcher before the table's arm, so
pull requests for different areas touch different lines. No two areas share
a name, so the order `mkCall` tries them in does not matter. -/

/-- Logic, comparison and arithmetic. Comparisons are derived: `a > b := b <
a`, `a ≤ b := ¬(b < a)`; under null-propagation these agree with the direct
definitions. -/
def mkCoreCall? : String → List Expr → Option (J Expr)
  | "is_not_null", [a] => some <| pure (.un .not (.un .isNull a))
  -- `x IS TRUE`, `x IS NOT FALSE`, …: never `NULL`.
  | "is_true", [a] => some <| pure (.ifThen a (.lit (.bool true)) (.lit (.bool false)))
  | "is_not_true", [a] => some <| pure (.ifThen a (.lit (.bool false)) (.lit (.bool true)))
  | "is_false", [a] => some <| pure (.ifThen (.un .not a) (.lit (.bool true)) (.lit (.bool false)))
  | "is_not_false", [a] =>
    some <| pure (.ifThen (.un .not a) (.lit (.bool false)) (.lit (.bool true)))
  -- Some producers write unary minus as a one-argument `subtract`.
  | "subtract", [a] => some <| pure (.un .neg a)
  | "not_equal", [a, b] => some <| pure (.un .not (.bin .eq a b))
  -- A shim's guards (#185), which `--write-duckdb` writes.
  | "sverify_raise", [a, .lit (.str msg)] => some <| pure (.un (.raise msg) a)
  | "gt", [a, b] => some <| pure (.bin .lt b a)
  | "lte", [a, b] => some <| pure (.un .not (.bin .lt b a))
  | "gte", [a, b] => some <| pure (.un .not (.bin .lt a b))
  -- There is one NaN, equal to itself.
  | "is_nan", [a] | "isnan", [a] => some <| pure (.bin .eq a (.lit (.float FloatCode.nan)))
  -- `nanvl(x, NaN)` is `x`: the model has one NaN.
  | "nanvl", [a, .lit (.float c)] => some <|
    if c != FloatCode.nan then throw "nanvl is only supported with NaN as its fallback"
    else pure a
  -- `and` / `or` are variadic in Substrait.
  | "and", a :: as => some <| pure (as.foldl (.bin .and) a)
  | "or", a :: as => some <| pure (as.foldl (.bin .or) a)
  -- The frontends' `AND` and `OR` as guards (D50): each operand runs only where
  -- the earlier ones do not decide the result (`Expr.andLift`, `Guard.lean`).
  | "sverify_and", ps@(_ :: _ :: _) => some <| pure (Expr.andLift ps)
  | "sverify_or", ps@(_ :: _ :: _) => some <| pure (Expr.orLift ps)
  -- Null handling and `GREATEST`/`LEAST`, as conditionals. These duplicate
  -- their arguments, which is harmless: expressions have no side effects.
  -- Eager: every argument is evaluated on every row.
  | "coalesce", a :: as => some <| pure <| match coalesce a as with
    | .ifThen c x r => .ifThen (eagerly c as) x r
    | e => e
  | "nullif", [a, b] => some <| pure (.ifThen (.bin .eq a b) (.lit .null) a)
  -- `GREATEST`/`LEAST`, skipping `NULL`s: one operation per pair, which is the
  -- conditional `pick` (`Expr.eval_greatest`) but not a copy of its first
  -- argument at each step (#340).
  | "greatest", a :: as | "greatest_skip_null", a :: as =>
    some <| pure (as.foldl (.bin .greatest) a)
  | "least", a :: as | "least_skip_null", a :: as => some <| pure (as.foldl (.bin .least) a)
  -- `-a` as `a / -1`, which fails on the smallest integer as `ABS` does.
  | "abs", [a] =>
    some <| pure (.ifThen (.bin .lt a (.lit (.int 0))) (.bin .idiv a (.lit (.int (-1)))) a)
  -- Equality where `NULL` equals `NULL`: never `NULL` itself.
  | "is_not_distinct_from", [a, b] => some <| pure (notDistinct a b)
  | "is_distinct_from", [a, b] => some <| pure (.un .not (notDistinct a b))
  -- Integer division and remainder truncate; doubles go to `mkFloatCall`.
  -- Bitwise operations of integers (`core/Sverify/Core/Numeric.lean`); `NOT x`
  -- is `x XOR -1`.
  | "bitwise_not", [a] => some <| pure (.bin (.bit .xor) a (.lit (.int (-1))))
  -- Substrait's names of the shifts; DataFusion's are the table's.
  | "shift_left", [a, b] => some <| pure (.bin (.bit .shl) a b)
  | "shift_right", [a, b] => some <| pure (.bin (.bit .shr) a b)
  | name, args => (Functions.read? Functions.core .plain name args).map pure
where
  notDistinct (a b : Expr) : Expr :=
    .ifThen (.un .isNull a) (.un .isNull b)
      (.ifThen (.un .isNull b) (.lit (.bool false)) (.bin .eq a b))
  /-- `COALESCE(a, as…)`: the first argument that is not `NULL`. -/
  coalesce (a : Expr) : List Expr → Expr
    | [] => a
    | b :: bs => .ifThen (.un .not (.un .isNull a)) a (coalesce b bs)

/-- Strings (`core/Sverify/Core/Text.lean`). -/
def mkStringCall? : String → List Expr → Option (J Expr)
  | "char_length", [a] | "length", [a] => some <| pure (.un .length a)
  | "concat", a :: as => some <| pure (as.foldl (.bin .concat) a)
  -- The third argument is the escape character; `NULL` means a backslash.
  | "like", [a, b, .lit .null] => some <| pure (.bin .like a b)
  | "like", [_, _, _] =>
    some <| throw "LIKE … ESCAPE is not modelled yet; match a literal % or _ with contains or starts_with"
  | "substring", [s, a] => some <| pure (.bin (.substr none true) s a)
  | "substring", [s, a, .lit (.int n)] => some <|
    if n < 0 then throw "a negative substring length always fails"
    else pure (.bin (.substr (some n.toNat) true) s a)
  | "substring", [_, _, _] => some <| throw "substring lengths must be constants"
  | "btrim", [a] => some <| pure (.bin (.trim true true) a (.lit (.str " ")))
  | "ltrim", [a] => some <| pure (.bin (.trim true false) a (.lit (.str " ")))
  | "rtrim", [a] => some <| pure (.bin (.trim false true) a (.lit (.str " ")))
  | "replace", [a, .lit (.str p), .lit (.str r)] => some <| pure (.un (.replace p r) a)
  | "replace", [_, _, _] => some <| throw "replace needs a constant pattern and replacement"
  | "ilike", [a, b, .lit .null] => some <| pure (.bin .ilike a b)
  | "ilike", [_, _, _] =>
    some <| throw "ILIKE … ESCAPE is not modelled yet; match a literal % or _ with contains or starts_with on lower(…)"
  | "regexp_match", _ =>
    some <| throw "regexp_match is only supported as array_length(regexp_match(s, p))"
  -- A constant pattern in `Text.simpleRegex`, which DuckDB checks when it
  -- plans the query (#50).
  | "regexp_extract", [a, .lit (.str p)] => some <| simpleRegex p (.un (.regexExtract p 0) a)
  | "regexp_extract", [a, .lit (.str p), .lit (.int g)] => some <|
    if g < 0 then throw "regexp_extract needs a group number of at least 0"
    else simpleRegex p (.un (.regexExtract p g.toNat) a)
  | "regexp_extract", _ => some <| throw "regexp_extract needs a constant pattern and group"
  | "regexp_replace", [a, .lit (.str p), .lit (.str r)] => some <| replacement p r false a
  | "regexp_replace", [a, .lit (.str p), .lit (.str r), .lit (.str "g")] =>
    some <| replacement p r true a
  | "regexp_replace", [_, .lit (.str _), .lit (.str _), .lit (.str fl)] =>
    some <| throw s!"regexp_replace with the flags '{fl}' is not supported (only 'g')"
  | "regexp_replace", _ => some <| throw "regexp_replace needs a constant pattern and replacement"
  | name, args => (Functions.read? Functions.strings .plain name args).map pure

/-- Dates and times (`core/Sverify/Core/Time.lean`). -/
def mkTemporalCall? : String → List Expr → Option (J Expr)
  -- Intervals are total microseconds, already normalized.
  | "normalized_interval", [a] => some <| pure a
  | "date_part", [.lit (.str p), a] | "datepart", [.lit (.str p), a] => some <|
    match Time.DatePart.ofName? p with
    | some p => pure (.un (.datePart p) a)
    | none => throw s!"unsupported date part '{p}'"
  | "date_trunc", [.lit (.str u), a] | "datetrunc", [.lit (.str u), a] => some <|
    match Time.TimeUnit.ofName? u with
    | some u => pure (.un (.dateTrunc u) a)
    | none => throw s!"unsupported date_trunc unit '{u}'"
  -- chrono's formats; DataFusion's `to_char`. Every directive reads the wall clock, so the
  -- Ibis producer's `strftime` of an instant at UTC is this of its conversion (D69); a zone
  -- directive (`%z`, `%Z`) would print `+0000` for an instant and nothing here, so adding
  -- one to the list needs a decision of its own.
  | "strftime", [a, .lit (.str fmt)] | "to_char", [a, .lit (.str fmt)]
  | "date_format", [a, .lit (.str fmt)] => some <|
    match Time.parseFormat fmt.toList with
    | some _ => pure (.un (.strftime fmt) a)
    | none => throw s!"strftime format '{fmt}' is not supported (only %Y %m %d %H %M %S %j %F %T %%)"
  | name, args => (Functions.read? Functions.temporal .plain name args).map pure

/-- Lists and structs. -/
def mkNestedCall? : String → List Expr → Option (J Expr)
  -- sverify's own `lt` of two lists, which `Write.lean` writes as `list_lt` (#207).
  | "list_lt", [a, b] => some <| pure (.bin .lt a b)
  | name, args => (Functions.read? Functions.nested .plain name args).map pure

/-- Maps Substrait standard-extension functions onto the modelled ones: the
first area that knows the function, else an error. -/
def mkCall (name : String) (args : List Expr) : J Expr :=
  match mkCoreCall? name args <|> mkStringCall? name args <|> mkTemporalCall? name args <|>
      mkNestedCall? name args with
  | some e => e
  | none => throw s!"unsupported function {name}/{args.length}"

/-- The kind as it is written: an integer where it says no type. -/
def _root_.Substrait.Kind.orInt : Kind → Kind
  | .other => .int
  | .list k => .list k.orInt
  | k => k

/-- The kind that the reference segments `seg` read out of a value of kind `k` (`segments`). -/
partial def segmentKind (k : Kind) (seg : Json) : Kind :=
  let (k', child) := match field? seg "structField", field? seg "listElement", k with
    | some sf, _, .struct ks => (ks.getD ((natD sf "field").toOption.getD 0) .other, field? sf "child")
    | none, some le, .list k => (k, field? le "child")
    | _, _, _ => (.other, none)
  match child with
  | some c => segmentKind k' c
  | none => k'

/-- The kind the source plan declares for an expression: a literal's type,
a cast's target, a function's output type, a `CASE`'s branches' (a double if one is),
the element's or field's of a value it declares (`(NULL::BIGINT[])[1]`, #6591).
DataFusion gives functions no output type: arithmetic, rounding and
`COALESCE`-like functions with a double argument give a double (`- CAST(NULL
AS DOUBLE)`, `- COALESCE(0.0, 0.0)`; DataFusion casts mixed arguments). -/
partial def declaredKind (fns : List (Nat × String)) (j : Json) : Kind :=
  if let some l := field? j "literal" then
    match field? l "null", (field? l "list").bind (field? · "values") with
    | some t, _ => typeKind t
    -- A list's elements may all be `NULL`s, which say their type (`[NULL::DATE]`).
    | none, some vs =>
      let ks := (vs.getArr?.toOption.getD #[]).toList.map fun v =>
        declaredKind fns (Json.mkObj [("literal", v)])
      .list ((ks.find? (!·.isOpen)).getD .other)
    | none, none =>
      if (field? l "boolean").isSome then .bool
      else if (field? l "varChar").isSome then .str
      -- Read as microseconds whatever their precision (0 counts seconds).
      else if (field? l "precisionTimestamp").isSome then .time
      else if (field? l "precisionTimestampTz").isSome || (field? l "timestampTz").isSome then .timeTz
      else if (field? l "precisionTime").isSome then .tod
      else typeKind l
  else if let some c := field? j "cast" then typeKind ((field? c "type").getD .null)
  else if let some f := field? j "scalarFunction" then
    match typeKind ((field? f "outputType").getD .null) with
    | .other =>
      let name := (fns.lookup ((natD f "functionReference").toOption.getD 0)).elim "" baseName
      let picks := ["coalesce", "nullif", "greatest", "least", "greatest_skip_null",
        "least_skip_null", "list_concat", "list_prepend", "flatten"].contains name
      if !picks && !(arithmeticFns ++ ["nanvl", "round", "floor", "ceil"]).contains name then
        .other else
      let given : List Json :=
        (((field? f "arguments").bind (·.getArr? |>.toOption)).getD #[]).toList
      let args : List Kind := given.map fun a => declaredKind fns ((field? a "value").getD .null)
      let args : List Kind := match name, args with
        | "list_prepend", k :: ks => Kind.list k :: ks
        | "flatten", [.list k] => [k]
        | _, ks => ks
      if args.contains .float then .float else
      -- The writer states no type for these: one of `NULL`s has its arguments' (#6709).
      match args.filter (!Kind.isOpen ·) with
      | k :: ks => if picks && ks.all (· == k) then k else .other
      | [] => .other
    | k => k
  else if let some i := field? j "ifThen" then
    let ifs := (((field? i "ifs").bind (·.getArr? |>.toOption)).getD #[]).toList
    let ks := (ifs.filterMap (field? · "then") ++ (field? i "else").toList).map (declaredKind fns)
    if ks.contains .float then .float else (ks.find? (· != .other)).getD .other
  else if let some s := field? j "selection" then
    match field? s "expression", field? s "directReference" with
    | some e, some seg => segmentKind (declaredKind fns e) seg
    | _, _ => .other
  else .other

/-- Does the argument stand for a double though its expression may not say
so? A literal double is just its code, which `Expr.kind` calls an integer
(#97). -/
def doubleJ (fns : List (Nat × String)) (j : Json) : Bool := declaredKind fns j == .float

#guard doubleJ [] (Json.mkObj [("literal", Json.mkObj [("fp64", Json.num 2)])])
#guard !doubleJ [] (Json.mkObj [("literal", Json.mkObj [("i64", "1")])])

/-- Arithmetic whose result is a double. -/
def mkFloatCall : String → List Expr → J Expr
  -- Substrait has no `modulus` of doubles, but DataFusion writes one; it is
  -- C's `fmod`, as DuckDB, DataFusion and Spark compute `%`, and raises on a
  -- zero divisor, as on integers (#203).
  | "modulus", [a, b] => pure (.bin .fmod a b)
  -- Code negation would make NaN the smallest code; SQL's one NaN stays NaN.
  | "subtract", [a] | "negate", [a] => pure (negateExpr a)
  -- `ABS` clears the sign (D57, `Expr.absOf`).
  | "abs", [a] => pure a.absOf
  | "round", [a, .lit (.int 0)] => pure (.un .fround a)
  | "round", [a, .lit (.int d)] => pure (.un (.froundTo d) a)
  -- D52: a source mark, the identity; `k` a literal natural number.
  | "sverify_approx", [a, .lit (.int k)] =>
    if 0 ≤ k then pure (.un (.approx k.toNat) a)
    else throw s!"sverify_approx: the bound {k} is negative"
  | "sverify_approx", _ => throw "sverify_approx takes a double and a literal natural number"
  -- `core/Sverify/Core/Numeric.lean`.
  | name, args => match Functions.read? Functions.core .float name args with
    | some e => pure e
    | none => throw s!"unsupported double function {name}/{args.length}"

/-- `x · 10ᵏ`: a decimal brought to a scale `k` digits larger (#27). -/
def upscale (k : Nat) (x : Expr) : Expr :=
  if k = 0 then x else .bin .dmul x (.lit (.int (10 ^ k)))

/-- `SUM · 10⁴ ÷ COUNT` on the columns `s` and `c`, divided first: with `q = SUM tdiv COUNT` and
`r = SUM tmod COUNT`, `q · 10⁴ + (r · 10⁴ ÷ COUNT)`. A plan written for an engine holds it as
`sverify_decimal_avg(SUM, COUNT)` (#5482). -/
def _root_.Substrait.DecimalAvg.quotient (s c : Nat) : Expr :=
  let r : Expr := .bin .dmod (.field s) (.field c)
  let q : Expr := .bin .ddiv (.bin .dsub (.field s) r) (.field c)
  .bin .dadd (.bin .dmul q (.lit (.int 10000))) (.bin .ddiv (.bin .dmul r (.lit (.int 10000))) (.field c))

/-- The columns of the `SUM` and the `COUNT` that `e` divides first (`DecimalAvg.quotient`). -/
def _root_.Substrait.DecimalAvg.quotient? (e : Expr) : Option (Nat × Nat) :=
  match e with
  | .bin .dadd (.bin .dmul (.bin .ddiv (.bin .dsub (.field s) _) _) _) (.bin .ddiv _ (.field c)) =>
    if e == DecimalAvg.quotient s c then some (s, c) else none
  | _ => none

/-- The decimal type an argument is computed at: its own, an integer literal's
own digits (D79: `DECIMAL(max 1 (digits |v|), 0)`, as the engines and both
frontends type it), any other integer's `DECIMAL(19, 0)` (which holds every
`BIGINT`), and the narrowest for `NULL`. A negated literal is a literal: the
parser folds it (`foldCoreFn?`). -/
def decType? (cols : List Kind) : Expr → Option (Nat × Nat)
  | .lit .null => some (1, 0)
  | .lit (.int v) => some ((Nat.toDigits 10 v.natAbs).length, 0)
  | e => match e.kind cols with
    | .dec p s => some (p, s)
    | .int => some (19, 0)
    | _ => none

#guard letI := Boxes.Ambient.none; decType? [] (.lit (.int 1)) == some (1, 0)
#guard letI := Boxes.Ambient.none; decType? [] (.lit (.int (-100))) == some (3, 0)
#guard letI := Boxes.Ambient.none; decType? [] (.lit (.int 0)) == some (1, 0)
#guard letI := Boxes.Ambient.none; decType? [.int] (.field 0) == some (19, 0)

/-- Functions of a decimal that do not depend on its scale: the integer path
computes them on the unscaled value. -/
def decimalScaleFree : List String := ["is_null", "is_not_null"]

/-- A call with a `DECIMAL` argument (#27), or `none` where the integer path
computes it. Decimals are their unscaled integers, so the arguments are
brought to one scale and the arithmetic is exact: `+` and `-` at the larger
scale, `×` at the sum of the scales, as the backends compute them. The result
has the plan's declared precision, else `max(p₁ - s₁, p₂ - s₂) + s + 1` (`+`,
`-`) or `p₁ + p₂ + 1` (`×`), at most 38; `UnFn.decimal` reports a value of
more digits as an overflow. An operand of `+` or `-` whose rescaled value can
have more than 38 digits is checked on its own first (D56). `%` (D62) is the
truncated remainder at the larger scale, of type
`DECIMAL(min(p₁ - s₁, p₂ - s₂) + s, s)`, under the call's options `opts`. -/
def decimalCall (cols : List Kind) (name : String) (outTy : Json) (opts : List Json)
    (args : List Expr) : J (Option Expr) := do
  let some tys := args.mapM (decType? cols)
    | throw s!"{name} of a DECIMAL and a non-number is not supported"
  let declared : Option Nat := match typeKind outTy with
    | .dec p _ => some p
    | _ => none
  -- A plan that declares a smaller scale rounds, which is not modelled.
  let checkScale (s : Nat) : J Unit := do
    if let .dec _ s' := typeKind outTy then
      if s' != s then
        throw s!"{name}: a DECIMAL result of scale {s'} where the exact one has {s} is not supported"
  -- `0` of `e`'s kind: comparisons need one kind on both sides (#923).
  let zeroFor (e : Expr) : Expr := match e.kind cols with
    | .dec _ s => .lit (.dec s 0)
    | _ => .lit (.int 0)
  let oneScale := (tys.map (·.2)).eraseDups.length ≤ 1
  match name, args, tys with
  | "add", [a, b], [(p₁, s₁), (p₂, s₂)] | "subtract", [a, b], [(p₁, s₁), (p₂, s₂)] =>
    let s := max s₁ s₂
    checkScale s
    let p := declared.getD (min 38 (max (p₁ - s₁) (p₂ - s₂) + s + 1))
    let f : BinFn := if name == "add" then .dadd else .dsub
    -- DuckDB casts each operand to the result type before it adds, and raises
    -- there (D56, `duckdb-decimal-addsub-operand-cast`): an operand whose
    -- rescaled value can exceed 38 digits is checked at 38, as `CASE` and
    -- `COALESCE` check theirs. Below that the cast cannot raise.
    let operand (pᵢ sᵢ : Nat) (x : Expr) : Expr :=
      if 38 < pᵢ + (s - sᵢ) then .un (.decimal 38 s) (upscale (s - sᵢ) x) else upscale (s - sᵢ) x
    return some (.un (.decimal p s) (.bin f (operand p₁ s₁ a) (operand p₂ s₂ b)))
  | "multiply", [a, b], [(p₁, s₁), (p₂, s₂)] =>
    let s := s₁ + s₂
    if 38 < s then throw "a DECIMAL product with more than 38 decimal places is not supported"
    checkScale s
    let p := declared.getD (min 38 (p₁ + p₂ + 1))
    return some (.un (.decimal p s) (.bin .dmul a b))
  -- D62: the truncated remainder at the larger scale, which fits
  -- `min(p₁ - s₁, p₂ - s₂) + s` digits (`|r| ≤ |a|` and `|r| < |b|`), so the
  -- precision check never fires. Past 38 digits at that scale the engines
  -- disagree (DuckDB's result becomes a DOUBLE): refused (ruling 188).
  | "modulus", [a, b], [(p₁, s₁), (p₂, s₂)] =>
    let s := max s₁ s₂
    checkScale s
    if 38 < max (p₁ - s₁) (p₂ - s₂) + s then
      throw ("% of decimals whose operands need more than 38 digits at the larger scale is " ++
        "not supported; cast an operand to a DECIMAL with fewer digits")
    let p := declared.getD (min (p₁ - s₁) (p₂ - s₂) + s)
    -- `division_type` = `FLOOR`: Polars's `%`, which takes the divisor's sign;
    -- `|r| < |b|` still, but not `|r| ≤ |a|`, so `p` digits can overflow.
    let rem := if divisionTypeMode opts == "FLOOR" then Expr.floorDModOf else Expr.bin .dmod
    let r : Expr := .un (.decimal p s) (rem (upscale (s - s₁) a) (upscale (s - s₂) b))
    -- `on_division_by_zero` = `NULL`: a `CASE` on the divisor, as for integers
    -- (`divByZero`), against the divisor's own zero.
    if divByZeroMode opts == "ERROR" then return some r
    return some (.ifThen (.un .not (.bin .eq b (zeroFor b))) r (.lit .null))
  -- sverify's own: `a / b`, a decimal by an integer, at the declared scale,
  -- rounded half away from zero; how a decimal `AVG` over a window is written
  -- (`Write.lean`).
  | "sverify_decimal_div", [a, b], [(_, s₁), (_, 0)] => match typeKind outTy with
    | .dec p s =>
      if s₁ ≤ s then return some (.un (.dkind p s) (.bin .ddiv (upscale (s - s₁) a) b))
      else throw "sverify_decimal_div to a smaller scale is not supported"
    | _ => throw "sverify_decimal_div needs a DECIMAL output type"
  -- sverify's own: a `SUM` by its `COUNT`, divided first, in a plan written for an engine.
  | "sverify_decimal_avg", [.field a, .field b], [(_, s₁), (_, 0)] => match typeKind outTy with
    | .dec p s =>
      if s == s₁ + 4 then return some (.un (.dkind p s) (DecimalAvg.quotient a b))
      else throw "sverify_decimal_avg has four more decimal places than its sum"
    | _ => throw "sverify_decimal_avg needs a DECIMAL output type"
  | "negate", [a], [(p, s)] | "subtract", [a], [(p, s)] =>
    return some (.un (.decimal p s) (.bin .dsub (zeroFor a) a))
  | "abs", [a], [(p, s)] =>
    return some (.un (.decimal p s) (.ifThen (.bin .lt a (zeroFor a)) (.bin .dsub (zeroFor a) a) a))
  | _, [a, b], [(_, s₁), (_, s₂)] =>
    if comparisonFns.contains name then
      -- Both sides as decimals of the larger scale: values of one kind
      -- compare (`Value.numPair`, #923). A side that is already a decimal
      -- of that scale stays as it is, so contracts read its bounds.
      let s := max s₁ s₂
      let side (k : Nat) (e : Expr) : Expr := match e.kind cols with
        | .dec _ s' => if k = 0 ∧ s' = s then e else .un (.dkind 38 s) (upscale k e)
        | _ => .un (.dkind 38 s) (upscale k e)
      return some (← mkCall name [side (s - s₁) a, side (s - s₂) b])
    if returnsOperandFns.contains name && oneScale then return none
    throw s!"{name} of DECIMAL is not supported yet (#27)"
  | _, _, _ =>
    if decimalScaleFree.contains name then return none
    if returnsOperandFns.contains name && oneScale then return none
    throw s!"{name} of DECIMAL is not supported yet (#27)"

/-- `base` followed by the reference segments `seg` (`structField`,
`listElement`, each with an optional `child`). A struct field must exist:
Substrait calls a reference outside the struct an invalid plan. -/
partial def segments (cols : List Kind) (base : Expr) (seg : Json) :
    J Expr := do
  let (e, child) ← match field? seg "structField", field? seg "listElement" with
    | some sf, _ =>
      let i ← natD sf "field"
      if let .struct ks := base.kind cols then
        if ks.length ≤ i then throw s!"field {i} of a struct of {ks.length} fields"
      else if base.kind cols != .other then
        throw s!"a struct field of a value of kind {repr (base.kind cols)}"
      pure (Expr.un (.structField i) base, field? sf "child")
    | none, some le =>
      let off : Int := (le.getObjValAs? Int "offset").toOption.getD 0
      if !(base.kind cols matches .list _ | .other) then
        throw s!"a list element of a value of kind {repr (base.kind cols)}"
      pure (Expr.un (.listElement off) base, field? le "child")
    | none, none => throw "only struct field and list element references are supported"
  match child with
  | some c => segments cols e c
  | none => return e

/-- The higher-order functions on lists (`functions_list.yaml`). -/
def hofFn? (name : String) : Option HoFn :=
  Functions.nested.findSome? fun r =>
    if r.name == name then match r.ctor with | some (.hof f) => some f | _ => none else none

/-- A JSON object's entries. -/
def entries (kvs : Std.TreeMap.Raw String Json compare) : List (String × Json) :=
  kvs.foldl (fun acc k v => acc ++ [(k, v)]) []

/-- A lambda's body as an expression over `x :: row` (D28): a reference to
this lambda's parameter (`lambdaParameterReference` with `stepsOut` the
number of lambdas between, `k`) becomes field 0, and a reference into the row
(`rootReference`) moves up by one. A nested lambda's body is rewritten with
`k + 1`, then again when it is parsed, so it reads its own parameter as 0,
the outer one as 1 and the row from 2. `Write.closeRefs` is the inverse. -/
partial def openBody (k : Nat) (j : Json) : J Json := do
  match j with
  | .arr xs => return .arr (← xs.mapM (openBody k))
  | .obj kvs =>
    let es := entries kvs
    if es.any fun (key, _) => key == "outerReference" then
      throw "outer references are not supported"
    if let some p := es.lookup "lambdaParameterReference" then
      let s := (p.getObjValAs? Nat "stepsOut").toOption.getD 0
      if s > k then throw "a lambda body reads the parameter of a lambda it is not in"
      if s < k then return j
      let some d := es.lookup "directReference"
        | throw "a lambda parameter reference without a field"
      let param := ((d.getObjValAs? Json "structField").toOption.bind
          fun sf => (sf.getObjValAs? Nat "field").toOption).getD 0
      if param != 0 then throw "lambdas have one parameter"
      return Json.mkObj (es.map fun (key, v) =>
        if key == "lambdaParameterReference" then ("rootReference", Json.mkObj []) else (key, v))
    if es.any fun (key, _) => key == "rootReference" then
      return Json.mkObj (es.map fun (key, v) =>
        if key == "directReference" then (key, bumpField v) else (key, v))
    let es ← es.mapM fun (key, v) => do
      return (key, ← openBody (if key == "lambda" then k + 1 else k) v)
    return Json.mkObj es
  | _ => return j
where
  /-- The reference's first segment, one field further. -/
  bumpField (d : Json) : Json :=
    match d.getObjValAs? Json "structField" with
    | .ok sf =>
      let f := (sf.getObjValAs? Nat "field").toOption.getD 0
      d.setObjVal! "structField" (sf.setObjVal! "field" (Lean.toJson (f + 1)))
    | .error _ => d

/-- `oneKind` for the calls whose arguments meet in one value or one list. -/
def meet (cols : List Kind) (name : String) (args : List Expr) : J Unit :=
  let ks := args.map (·.kind cols)
  match name, ks with
  | "coalesce", _ => oneKind name ks
  | "greatest", _ | "least", _ | "greatest_skip_null", _ | "least_skip_null", _
  | "list_concat", _ => oneKind name (ks.filter (· != .other))
  | "list_prepend", [k, l] | "list_contains", [l, k] | "list_position", [l, k] =>
    oneKind name [l, .list k]
  | _, _ => pure ()

/-- Parse an expression over input columns of kinds `cols`. -/
partial def parseExpr (fns : List (Nat × String)) (cols : List Kind) (bits : List Nat) (j : Json) :
    J Expr := do
  -- List literals: their elements are literals (without the `literal` key). A value doesn't say
  -- that it's an instant, so one would lose its time zone (#6817).
  let part (e : Json) : J Value := do
    if ["precisionTimestampTz", "timestampTz"].any (field? e · |>.isSome) then
      throw (instantRefusal "a constant with a time zone in a list or struct")
    return (← parseExpr fns [] [] (Json.mkObj [("literal", e)])).eval []
  if let some l := field? j "literal" then
    if let some lj := field? l "list" then
      return .lit (.list (← (← arrD lj "values").mapM part))
    if (field? l "emptyList").isSome then return .lit (.list [])
    -- A struct is its fields, in order (#923).
    if let some sj := field? l "struct" then
      return .lit (.struct (← (← arrD sj "fields").mapM part))
  -- An instant literal: the conversion at UTC of the timestamp literal (D53, `UnFn.atUtc`).
  if let some l := field? j "literal" then
    if let some t := field? l "precisionTimestampTz" then
      let p ← natD t "precision"
      let v ← getInt (← field t "value")
      if p ≤ 6 then return .un (.atUtc true) (.lit (.ts (v * 10 ^ (6 - p))))
      else throw (nanosRefusal "a literal timestamp finer than microseconds")
    if let some us := field? l "timestampTz" then
      return .un (.atUtc true) (.lit (.ts (← getInt us)))
  if let some c ← constOf? fns j then return ← constExpr c
  if (field? j "literal").isSome then
    throw "month and year intervals are only supported added to a date or timestamp"
  match ← oneof "expression" j ["selection", "scalarFunction", "ifThen", "cast", "singularOrList"] with
  | ("selection", s) =>
    if (field? s "outerReference").isSome then
      throw "outer references are not supported"
    let seg ← field s "directReference"
    -- A reference into the input row, or into an expression's value; each
    -- segment then goes one level into a struct or a list (#94).
    match field? s "expression" with
    | some ej =>
      let base ← parseExpr fns cols bits ej
      segments cols base seg
    | none =>
      let sf ← field seg "structField"
      let base := Expr.field (← natD sf "field")
      match field? sf "child" with
      | some c => segments cols base c
      | none => return base
  | ("scalarFunction", f) =>
    let anchor ← natD f "functionReference"
    let some name := fns.lookup anchor
      | throw s!"function reference {anchor} is not declared in extensions"
    if plainExtremum fns anchor name then
      let n := baseName name
      throw s!"{n} without a signature doesn't say what a NULL argument gives: write \
        {n}_skip_null where NULLs are skipped, as SQL's {n.toUpper} does in DuckDB, or Substrait's \
        {n}:any, which is NULL where any argument is"
    -- sverify's own remainder of doubles (#256) is `modulus` on doubles.
    let fmodExt := baseName name == "sverify_fmod"
    let name := if fmodExt then "modulus" else name
    let argJs ← (← arrD f "arguments").mapM fun a => field a "value"
    -- `f(l, x -> body)`; the body reads `x :: row` (D28).
    if let some hf := hofFn? (baseName name) then
      let [lj, fj] := argJs | throw s!"{name} takes a list and a lambda"
      let some lam := field? fj "lambda" | throw s!"{name}: its second argument must be a lambda"
      let ps ← arrD (← field lam "parameters") "types"
      if ps.length != 1 then throw s!"{name}: a lambda of {ps.length} parameters"
      let l ← parseExpr fns cols bits lj
      let elem ← match l.kind cols with
        | .list k => pure k
        | .other => pure .other
        | k => throw s!"{name} of a value of kind {repr k}"
      let bodyJ ← openBody 0 (← field lam "body")
      let body ← parseExpr fns (elem :: cols) (l.paramBits cols bits elem :: bits) bodyJ
      let e := Expr.hof hf l body
      -- The writer has no place for the type of a list of `NULL`s that a lambda gives, and
      -- writes integers (#6775).
      let k := match e.kind cols with | .list k => k | k => k
      if k.isOpen then
        let given := if hf matches .transform then declaredKind fns bodyJ else .other
        -- What the plan states, and what is known of it: of the result, else of an element.
        let (stated, known) :=
          if given.isOpen then ((ps.head?.map typeKind).getD .other, elem) else (given, k)
        if known.isOpen && !stated.isOpen && stated != known.orInt then
          throw s!"the checker doesn't know the type of {name}'s list: it would read it from a \
            NULL, or from a list of NULLs"
      return e
    -- A black box (#325): its row's arguments, written as itself.
    if let some bb := Boxes.Ambient.boxes.scalar? (baseName name) then
      let parsed ← argJs.mapM (parseExpr fns cols bits)
      if parsed.length != bb.args.length then
        throw s!"{bb.name} takes {bb.args.length} argument(s)"
      for (e, t) in parsed.zip bb.args do
        if !bbTakes t (e.kind cols) e then
          throw s!"{bb.name} of a value of kind {repr (e.kind cols)} is not supported"
      match parsed with
      | [a] => return .un (.bbox bb.name) a
      | [a, b] => return .bin (.bbox2 bb.name) a b
      | _ => throw s!"{bb.name}: black boxes of {parsed.length} arguments are not modelled yet"
    -- `array_length(regexp_match(s, p))`: NULL if `p` does not match.
    if baseName name == "array_length" then
      if let [j] := argJs then
        if let some g := field? j "scalarFunction" then
          if (fns.lookup (← natD g "functionReference")).map baseName == some "regexp_match" then
            let gargs ← (← arrD g "arguments").mapM fun a => field a "value"
            let [sj, pj] := gargs | throw "regexp_match with flags is not supported"
            let some (.str p) ← constOf? fns pj | throw "regular expressions must be constants"
            return .un (.regexMatch p) (← parseExpr fns cols bits sj)
    -- A function's result typed as a timestamp of up to microseconds is the exact
    -- microsecond value (`date - 5 days` is `precision_timestamp<0>` in Substrait's
    -- own cases); a finer one is `.other`, as everywhere (#2004).
    let outTy := (field? f "outputType").getD .null
    let out := match (field? outTy "precisionTimestamp").bind (·.getObjValAs? Nat "precision" |>.toOption) with
      | some p => if p ≤ 6 then Kind.time else .other
      | none => typeKind outTy
    let mut head := []
    if ["add", "subtract"].contains (baseName name) then
      if let [aj, bj] := argJs then
        let a ← parseExpr fns cols bits aj
        if let some e ← temporalArith (parseExpr fns cols bits) cols (baseName name == "subtract")
            a aj bj out then return e
        head := [a]
    if comparisonFns.contains (baseName name) then
      for a in argJs do
        if let some l := field? a "literal" then
          if ← calendarInterval l then
            throw s!"{baseName name} with an interval of days or months is not supported: \
              durations compare as microseconds; write the interval in hours or seconds"
    -- Typed decimal NULLs have their declared decimal kind where no other argument gives the
    -- call one, so a call of only such NULLs (`negate(null::dec?<38,0>)`) is a decimal call
    -- (#2026): `DECIMAL(p, s)` of NULL is NULL. Next to a decimal argument they are left alone.
    let raw := head ++ (← (argJs.drop head.length).mapM (parseExpr fns cols bits))
    let parsed := if raw.any (·.kind cols matches .dec _ _) then raw else
      (argJs.zip raw).map fun (a, e) =>
        match (field? a "literal").bind (field? · "null") with
        | some t => match typeKind t with
          | .dec p s => .un (.decimal p s) e
          | _ => e
        | none => e
    if baseName name == "date_diff" then
      if (argJs.zip parsed).any fun (j, e) => argKind cols j e != .date then
        throw "date_diff takes two dates"
    checkArgKinds name cols parsed
    -- Lists of lists: an engine would compare the inner lists natively, with
    -- its own order for NULL elements (`Value.listLt3`).
    if ["lt", "gt", "lte", "gte", "list_lt"].contains (baseName name) then
      if parsed.any fun e => e.kind cols matches .list (.list _) then
        throw s!"{baseName name} of lists of lists is not supported"
    -- Which elements equal a value depends on `nan_equality` and `zero_sign`, and these functions'
    -- group names no option (ruling 561). An engine may compare an integer as a double, so one
    -- side that may hold a double is enough.
    if ["list_contains", "list_position"].contains (baseName name) then
      if parsed.any (holdsDouble cols) then
        throw s!"{baseName name} of a list or a value that may hold a double is not supported (#348)"
    -- A date literal is days and a timestamp literal microseconds, both
    -- integers in the model: comparing one with the other kind would compare
    -- the codes (#206). Producers cast one side; a plan that does not is refused.
    if comparisonFns.contains (baseName name) then
      let ks := ((argJs.zip parsed).map fun (j, e) => argKind cols j e).filter
        (fun k => [Kind.date, .time, .tod].contains k || k.isStrictTime)
      -- An instant, or nanoseconds, against any other kind: the conversion waits for #1725, D61.
      if let some s := ks.find? Kind.isStrictTime then
        if ks.any (· != s) then
          throw (strictRefusal s s!"{name}: compares {s.timeName} with another kind")
      if let k :: rest := ks then
        if rest.any (· != k) then throw s!"{name}: compares a {repr k} with another kind of time"
    let onFloats :=
      (argJs.zip parsed).any (fun (j, e) => e.kind cols == .float || doubleJ fns j) ||
      typeKind ((field? f "outputType").getD .null) == .float
    let fopts ← checkOptions name onFloats (← arrD f "options")
    -- Substrait's `greatest`/`least` are `NULL` if any argument is; the written form's plain
    -- ones skip `NULL`s (`plainExtremum`).
    if ["greatest", "least"].contains (baseName name) && !(sigTokens name).isEmpty then
      meet cols (baseName name) parsed
      let call ← mkCall (baseName name) parsed
      return parsed.foldr (fun a acc => .ifThen (.un .isNull a) (.lit .null) acc) call
    if (comparisonFns ++ ["like", "starts_with", "ends_with"]).contains (baseName name) &&
        argJs.any (fun j => ((field? j "literal").bind (field? · "fixedChar")).isSome) then
      throw s!"{baseName name} with a CHAR literal is not supported (blank-padded comparison)"
    -- Substrait's `concat` is `NULL` if any argument is, unless it is asked to
    -- skip them (as DataFusion's `concat` does): only the former is modelled.
    if baseName name == "concat" then
      let opts ← arrD f "options"
      let accepts ← opts.anyM fun o => do
        if (field? o "name") != some (.str "null_handling") then return false
        return (← arrD o "preference").head? == some (.str "ACCEPT_NULLS")
      if !accepts then throw "concat is only supported with null_handling ACCEPT_NULLS"
    -- `date_bin(INTERVAL k, ts, origin)` of a timestamp, `k` days or less.
    if baseName name == "date_bin" then
      let [kj, tj, oj] := argJs | throw "date_bin takes an interval, a timestamp and an origin"
      let some (0, k) ← intervalLit? kj | throw "date_bin needs a constant interval of days or less"
      if k ≤ 0 then throw "date_bin needs a positive interval"
      let o ← match ← constOf? fns oj with
        | some (.int o) | some (.ts o) => pure o
        | _ => throw "date_bin needs a constant origin"
      -- D32: an origin outside the reference's timestamps is refused here,
      -- never at run time; with one in range, the operand's check covers it.
      if o < Time.tsMin || o > Time.tsMax then
        throw "date_bin's origin is outside the portable profile's timestamps (0001-01-01 to 9999-12-31)"
      let ts ← parseExpr fns cols bits tj
      if (ts.kind cols).isStrictTime then
        throw (strictRefusal (ts.kind cols) s!"date_bin of {(ts.kind cols).timeName}")
      if ts.kind cols != .time then throw "date_bin is only supported on timestamps"
      return .un (.bucket k.toNat o) ts
    if ["strftime", "to_char", "date_format"].contains (baseName name) then
      let k := (parsed.getD 0 (.lit .null)).kind cols
      if k.isStrictTime then throw (strictRefusal k s!"{baseName name} of {k.timeName}")
      if (parsed.getD 0 (.lit .null)).kind cols != .time then
        throw s!"{baseName name} is only supported on timestamps"
    if ["date_part", "datepart", "date_trunc", "datetrunc"].contains (baseName name) then
      -- A timestamp or date literal has its type's kind (`argKind`).
      match argKind cols (argJs.getD 1 .null) (parsed.getD 1 (.lit .null)) with
      | .time => pure ()
      | .tod =>
        -- A time of day is a timestamp on 1970-01-01, for its clock parts.
        match ← mkCall (baseName name) parsed with
        | e@(.un (.datePart p) _) =>
          if [.hour, .minute, .second, .millisecond, .microsecond].contains p then return e
          throw s!"date_part '{p.name}' of a time of day is not supported"
        -- Truncation to a unit of a day or less is a floor of the microseconds,
        -- and stays within the day.
        | e@(.un (.dateTrunc u) _) =>
          if [.hour, .minute, .second, .millisecond, .microsecond].contains u then return e
          throw s!"date_trunc of a time of day to a {u.name} is not supported"
        | _ => throw s!"{baseName name} of a time of day is not supported"
      | .date =>
        -- The same function of a DATE (days).
        match ← mkCall (baseName name) parsed with
        | .un (.datePart p) a => return .un (.dayPart p) a
        | .un (.dateTrunc u) a =>
          if !([.day, .week, .month, .quarter, .year].contains u) then
            throw s!"date_trunc of a date to a {u.name} is not supported"
          return .un (.dayTrunc u) a
        | e => return e
      | k =>
        if k.isStrictTime then throw (strictRefusal k s!"{baseName name} of {k.timeName}")
        throw s!"{baseName name} is only supported on timestamps and dates"
    -- Arithmetic on doubles rounds, so it gets the float operators; integer
    -- arguments of a double function are converted, as DataFusion does
    -- (a plan may type `POWER` of integers as a double).
    let outTy := (field? f "outputType").getD .null
    let floats := ["add", "subtract", "multiply", "divide", "modulus", "negate", "abs", "power",
      "floor", "ceil", "round", "sverify_approx"] ++ doubleFns
    let hasFloat := (argJs.zip parsed).any fun (j, e) => e.kind cols == .float || doubleJ fns j
    let floatCall := floats.contains (baseName name) &&
      (out == .float || hasFloat || doubleFns.contains (baseName name))
    if fmodExt && !floatCall then throw "sverify_fmod takes doubles"
    if arithmeticFns.bitFns.contains (baseName name) && hasFloat then
      throw s!"{baseName name} is only supported on integers"
    -- Decimals (#27) are their unscaled integers: `decimalCall` brings the
    -- arguments to one scale.
    if parsed.any (·.kind cols matches .dec _ _) then
      if ["SILENT", "SATURATE"].contains (optionPref "overflow" "ERROR" fopts) then
        throw s!"{baseName name}: overflow {optionPref "overflow" "ERROR" fopts} is only modelled for integers"
      if hasFloat then
        throw s!"{baseName name} of a DECIMAL and a double is not supported; cast one of them"
      if let some e ← decimalCall cols (baseName name) outTy fopts parsed then return e
    else if out matches .dec _ _ then
      throw s!"{name}: a DECIMAL result of non-decimal arguments is not supported"
    -- An integer constant next to a double, or in a double function, stands
    -- for that double (DataFusion leaves `bpm >= 30` uncast); give it the
    -- double's code.
    -- `ROUND(x, d)`: the digits stay an integer; so does D52's band `k`.
    let keepInt (k : Nat) : Bool := (baseName name == "round" || baseName name == "sverify_approx") && k == 1
    let args ← ((argJs.zip parsed).zipIdx).mapM fun ((j, e), k) => do
      if (hasFloat || floatCall) && !keepInt k then
        if let some (.int i) ← constOf? fns j then return Expr.lit (.float (FloatCode.ofInt i))
      return e
    meet cols (baseName name) args
    -- Arithmetic on `FLOAT`s rounds to 32 bits, which is not modelled
    -- (#208); on their conversion to `DOUBLE` it is exact.
    if floatCall then
      if isSingle outTy then
        throw s!"{baseName name} of FLOAT (fp32) values is not modelled; cast them to DOUBLE first"
      for (j, e) in argJs.zip parsed do
        if e.kind cols == .float || doubleJ fns j then
          if let some why := floatArg fns cols bits j e then throw s!"{baseName name} of {why}"
    if floatCall then
      let args := (argJs.zip args).zipIdx.map fun ((j, e), k) =>
        if e.kind cols == .int && !keepInt k && !(e matches .lit _) && !doubleJ fns j then
          Expr.un .itof e
        else e
      let mode := divByZeroMode fopts
      match baseName name, args with
      -- `IEEE` reads both operands' raw signs (D39): one operation.
      | "divide", [a, b] =>
        return if mode == "IEEE" then .bin .fdivIeee a b else divByZero mode true (.bin .fdiv) a b
      | "modulus", [a, b] =>
        let floor := divisionTypeMode fopts == "FLOOR"
        return divByZero mode true (if floor then Expr.floorFmodOf else .bin .fmod) a b
      -- D55: `rounding: TIE_TO_EVEN` at zero digits is half-to-even; the model has no
      -- other digits for it.
      | "round", [a] | "round", [a, .lit (.int 0)] =>
        return if optionPref "rounding" "TIE_AWAY_FROM_ZERO" fopts == "TIE_TO_EVEN"
          then .un .froundEven a else .un .fround a
      | "round", _ =>
        if optionPref "rounding" "TIE_AWAY_FROM_ZERO" fopts == "TIE_TO_EVEN" then
          throw "round: rounding TIE_TO_EVEN is only modelled at zero digits"
        else mkFloatCall (baseName name) args
      | _, _ => mkFloatCall (baseName name) args
    else
      let mode := divByZeroMode fopts
      -- `division_type` = `FLOOR`: Polars's `//` and `%`, in the reference's
      -- operations (`engines/polars/Sverify/Polars/Profile.lean`).
      let floor := divisionTypeMode fopts == "FLOOR"
      let call ← match baseName name, args with
        | "divide", [a, b] =>
          pure (divByZero mode false (if floor then Expr.floorDivOf else .bin .idiv) a b)
        | "modulus", [a, b] =>
          pure (divByZero mode false (if floor then Expr.floorModOf else .bin .imod) a b)
        | _, _ => mkCall (baseName name) args
      -- A negative start wraps from the end unless the plan says otherwise (#209).
      let call := match call with
        | .bin (.substr n _) x a =>
          .bin (.substr n (optionPref "negative_start" "WRAP_FROM_END" fopts != "LEFT_OF_BEGINNING")) x a
        | c => c
      -- Arithmetic on integers narrower than 64 bits wraps at their width, and at most
      -- at the call's declared one: `Expr.bits` gives 64 to an operand whose width it
      -- doesn't track (`any_value(a)`, `l[1]`, a `CASE` that reads no column; #5257).
      let w := min (((argJs.zip parsed).map fun (j, e) => argBits fns cols bits j e).foldl max 8)
        ((intTagBits? outTy).getD 64)
      -- `overflow` = `SILENT` or `SATURATE`: the exact result, brought to the
      -- width (#241).
      let ov := optionPref "overflow" "ERROR" fopts
      if ov == "SILENT" || ov == "SATURATE" then
        let exact? : Option Expr := if call.kind cols != .int then none else match call with
          | .bin .add a b => some (.bin .dadd a b)
          | .bin .sub a b => some (.bin .dsub a b)
          | .bin .mul a b => some (.bin .dmul a b)
          | .un .neg a => some (.bin .dsub (.lit (.int 0)) a)
          | _ => none
        match exact? with
        | some e => return .un (.fit (if ov == "SILENT" then .silent else .saturate) (.ofBits w)) e
        | none => throw s!"{baseName name}: overflow {ov} is only modelled for integers"
      -- Division too: `MIN / -1` does not fit the width (#334); a remainder always does.
      if ["add", "subtract", "multiply", "negate", "divide"].contains (baseName name) && w < 64 &&
          call.kind cols == .int && (bareOperands fns j call).isEmpty then
        return .un (.wrap w) call
      -- `ABS(MIN)` neither (#616): its branch that negates, as the writer
      -- writes it and reads it back.
      if baseName name == "abs" && w < 64 && call.kind cols == .int then
        if let .ifThen c t e := call then return .ifThen c (.un (.wrap w) t) e
      return call
  | ("ifThen", t) =>
    -- A `CASE` without `ELSE` is `ELSE NULL`.
    let els ← match field? t "else" with
      | some e => parseExpr fns cols bits e
      | none => pure (.lit .null)
    let clauses ← (← arrD t "ifs").mapM fun clause => do
      return (← parseExpr fns cols bits (← field clause "if"), ← parseExpr fns cols bits (← field clause "then"))
    match clauses with
    | [] => return els
    | (c, x) :: rest =>
      let rest' := rest.foldr (fun (c, x) acc => .ifThen c x acc) els
      -- A boolean `CASE` may become `AND`/`OR`: every branch is evaluated.
      let thens := els :: clauses.map (·.2)
      oneKind "a CASE" (clauses.map (·.2.kind cols) ++ [els.kind cols])
      if thens.any (·.kind cols == .bool) then
        return .ifThen (eagerly c (thens ++ rest.map (·.1))) x rest'
      return .ifThen c x rest'
  | ("cast", c) =>
    let input ← field c "input"
    -- `CAST(d + INTERVAL '1' DAY AS DATE)` (Calcite types the sum as a
    -- timestamp, at midnight): the date arithmetic itself.
    let dateType := Json.mkObj [("date", Json.mkObj [])]
    let target ← field c "type"
    let input := match field? input "scalarFunction" with
      | some f =>
        if typeKind target == .date &&
            typeKind ((field? f "outputType").getD .null) == .time then
          Json.mkObj [("scalarFunction", f.setObjVal! "outputType" dateType)]
        else input
      | none => input
    let e ← parseExpr fns cols bits input
    -- `TRY_CAST` (#58): NULL where the cast fails, which is then no error.
    let orNull := (field? c "failureBehavior").any (· == .str "FAILURE_BEHAVIOR_RETURN_NULL")
    if unsignedType target then throw "unsigned integers are not supported"
    let target := typeKind (← field c "type")
    let k := e.kind cols
    if k == .opaque || target == .opaque then throw (opaqueRefusal "a cast of it")
    -- An instant (`.timeTz`) is read, compared and ordered; the conversions and
    -- the calendar's casts wait for #1725.
    if k == .time && target == .timeTz then return .un (.atUtc true) e
    if k == .timeTz && target == .time then return .un (.atUtc false) e
    if k == .timeTz && target == .timeTz then return e
    if k == .timeTz || target == .timeTz then
      throw (instantRefusal "a cast to or from a timestamp with a time zone, but at UTC to a timestamp,")
    -- Nanoseconds (D61) meet microseconds only through a cast, which waits.
    if k.isStrictTime || target.isStrictTime then
      if k == target then return e
      throw (nanosRefusal "a cast to or from a timestamp in nanoseconds")
    -- Decimals (#27): unscaled integers, rescaled, with `UnFn.decimal`
    -- checking the precision. To a smaller scale rounds half away from zero;
    -- to an integer truncates toward zero.
    if let .dec p s := target then
      if orNull then throw "TRY_CAST to DECIMAL is not supported yet"
      let e' ← match k with
        | .dec _ s₀ => pure (if s₀ ≤ s then upscale (s - s₀) e else .un (.dround (s₀ - s)) e)
        | .int => pure (upscale s e)
        | .float =>
          -- A FLOAT's decimal digits depend on its width (ruling 186 P5).
          if let some why := floatArg fns cols bits input e then
            throw s!"a cast to DECIMAL of {why}"
          pure (.un (.ftod p s) e)
        | _ => throw s!"unsupported cast from {repr k} to DECIMAL({p}, {s})"
      return .un (.decimal p s) e'
    -- A cast to `FLOAT` rounds to 32 bits (#208): only one from a `FLOAT`,
    -- which changes nothing. Checked before a decimal's cast to a double (#4440).
    let ty ← field c "type"
    if isSingle ty then
      if k == .float && argBits fns cols bits input e == 32 then return e
      throw "casts to FLOAT (fp32) are not modelled; they round to 32 bits"
    if let .dec p₀ s₀ := k then
      match target with
      | .int =>
        let bits := intBits ty
        -- A `DECIMAL(p, s)` with `p - s ≤ 18` integer digits always fits a `BIGINT`.
        if bits == 64 && p₀ - s₀ ≤ 18 then return .un (.dtrunc s₀) e
        if orNull then throw "TRY_CAST of a DECIMAL to an integer is not supported yet"
        return .un (.narrow bits) (.un (.dtrunc s₀) e)
      | .float => return .un (.dtof s₀) e
      -- A decimal's text: its scale's digits, exact (D72, #346).
      | .str => return .un (if p₀ == s₀ then .dtextFull else .dtext) e
      | _ => throw s!"unsupported cast from DECIMAL to {repr target}"
    -- A duration (`ts - ts`) compared with an interval compares as
    -- microseconds; comparisons with intervals of days or months are refused
    -- (`calendarInterval`), so the order is the duration's.
    if k == .time && ["intervalDayToSecond", "intervalCompound"].any
        fun t => (member? ty t).isSome then return e
    -- A boolean is 1 or 0, and NULL stays NULL (#1911); a narrower integer
    -- keeps its width through a `narrow` mark, as a projected constant does.
    if k == .bool && (target == .int || target == .float) then
      let bit (v : Int) : Expr := .lit (if target == .float then .float (FloatCode.ofInt v) else .int v)
      let b := Expr.ifThen e (bit 1) (.ifThen (.un .not e) (bit 0) (.lit .null))
      let n := intBits ty
      return if target == .int && n < 64 then .un (.narrow n) b else b
    -- A cast to a type holding a struct is refused (#2376): the core's struct kind carries no
    -- field names, so a target of the same field kinds in another order or under other names
    -- would read as the identity, where DuckDB and Polars pair the fields by name and Spark by
    -- position. Until the model pairs them, even a cast to the source's own type is refused.
    if typeHasStruct (← field c "type") then
      throw "casts of structs are not supported: sverify cannot build a struct value yet; cast its fields"
    -- A list casts element by element (#1919): `transform(l, x -> CAST(x AS t))`.
    -- Also where the kinds agree: `array<int64>` to `array<int8>` is `.list .int` on
    -- both sides, and each element narrows as the scalar cast does (#4382). Only
    -- an element cast that changes nothing keeps the list.
    if let .list ek := k then
      if let some et := (member? ty "list").bind (member? · "type") then
        let x := Json.mkObj [("selection", Json.mkObj [("rootReference", Json.mkObj []),
          ("directReference", Json.mkObj [("structField", Json.mkObj [("field", (0 : Int))])])])]
        let body ← parseExpr fns (ek :: cols) (e.paramBits cols bits ek :: bits)
          (Json.mkObj [("cast", (c.setObjVal! "type" et).setObjVal! "input" x)])
        return match body with
          | .field 0 => e
          | _ => .hof .transform e body
    -- A struct casts field by field, which needs a struct the core cannot build
    -- (ruling 186: refused by design for 1.0, D66 reserved).
    if k matches .struct _ then
      throw "casts of structs are not supported: sverify cannot build a struct value yet; cast its fields"
    if target == .float && k == .int then return .un .itof e
    if target == .str && k == .int then return .un .itos e
    -- DuckDB and Spark trim the fraction's trailing zeros and Polars prints six digits
    -- (D72, ruling 244); a format that states the text is the same on every engine.
    if target == .str then
      if k == .time || k == .timeTz then
        throw ("casts of timestamps to strings are not supported: the engines print the fraction " ++
          "differently; write strftime with an explicit format, for example '%Y-%m-%d %H:%M:%S'")
    -- `true` / `false`, as every tier-1 engine prints a boolean; NULL stays NULL (#346).
    if target == .str && k == .bool then
      return .ifThen e (.lit (.str "true")) (.ifThen (.un .not e) (.lit (.str "false")) (.lit .null))
    -- `YYYY-MM-DD`, the date's text in every tier-1 engine inside the calendar of D32 (#346).
    if target == .str && k == .date then return .un (.strftime "%Y-%m-%d") (.un .dateTime e)
    -- `FLOAT` to `DOUBLE`: exact, but kept, so that the written plan widens too.
    if target == .float && k == .float && maybeFloat fns cols bits input e then return .un .widen e
    if target == .date && k == .time then return .un .toDate e
    if target == .tod && k == .time then return .un .timeOfDay e
    -- Microseconds since 1970-01-01 (arrow's cast of an integer).
    if target == .time && k == .int then return .un .asTime e
    -- A DATE's midnight (#807), and a timestamp's microseconds (#809).
    if target == .time && k == .date then return .un .dateTime e
    if target == .int && k == .time && intBits (← field c "type") == 64 then return .un .epochUs e
    -- Fails where the value does not fit, and a double also on NaN and ±∞
    -- (`analysis/Sverify/Analysis/Safety.lean`). A double goes to 64 bits first (#5501).
    if target == .int && (k == .int || k == .float) then
      let bits' := intBits (← field c "type")
      let e := if k == .float then .un (if orNull then .ftoiOrNull else .ftoi) e
        else if bits' < 64 && !orNull then checkedOperands fns cols bits bits' input e else e
      -- Arithmetic already checked at a width that fits (the writer's `checkedNarrow`): the
      -- cast changes nothing. Around a call that states its type, or another cast, it is the
      -- query's own, and only it says the column's type (ruling 114, #6447).
      let typed := (field? input "cast").isSome ||
        ((field? input "scalarFunction").bind (field? · "outputType")).isSome
      if let .un (.wrap n) _ := e then
        if n ≤ bits' && (bits' == 64 || !typed) then return e
      return if bits' < 64 then .un (if orNull then .narrowOrNull bits' else .narrow bits') e else e
    if target == k && target != .other then return e
    throw s!"unsupported cast from {repr k} to {repr target}"
  | ("singularOrList", l) =>
    -- `x IN (a, b)` is `x = a OR x = b`, which has SQL's null semantics.
    let v ← parseExpr fns cols bits (← field l "value")
    let opts ← (← arrD l "options").mapM fun o => do
      if v.kind cols == .float then
        if let some (.int i) ← constOf? fns o then return Expr.lit (.float (FloatCode.ofInt i))
      parseExpr fns cols bits o
    let ks := (v :: opts).map (·.kind cols)
    if !ks.any (· matches .dec _ _) || ks.any Kind.isStrictTime then oneKind "IN" ks
    -- Decimals compare at one scale, as `equal` compares them (#4441 W15).
    let eq (o : Expr) : J Expr := do
      if [v, o].any (·.kind cols matches .dec _ _) then
        if let some e ← decimalCall cols "equal" .null [] [v, o] then return e
      return .bin .eq v o
    match ← opts.mapM eq with
    | [] => return .lit (.bool false)
    | e :: es => return es.foldl (.bin .or) e
  | (k, _) => throw s!"unsupported expression: {k}"

-- What `Expr.bits` rests on (#5543, ruling 543): every arithmetic the parser reads over 32-bit
-- columns is 32 bits, also where it builds the expression itself (floor division and
-- remainder, `ABS`, a division that is NULL on zero). A bare call is 64 bits in
-- the checker's own text alone.
#guard letI := Boxes.Ambient.none
  let field (i : Nat) := Json.mkObj [("value", Json.mkObj [("selection", Json.mkObj
    [("directReference", Json.mkObj [("structField", Json.mkObj [("field", Lean.toJson i)])]),
      ("rootReference", Json.mkObj [])])])]
  let width (typed : Bool) (mark : List (Nat × String)) :
      String × Nat × List (String × String) → Option Nat
    | (f, n, opts) =>
      let call := [("functionReference", Lean.toJson 1),
        ("arguments", Json.arr ((List.range n).map field).toArray),
        ("options", Json.arr (opts.map fun (k, v) => Json.mkObj
          [("name", Lean.toJson k), ("preference", Json.arr #[Lean.toJson v])]).toArray)] ++
        if typed then [("outputType", Json.mkObj [("i32", Json.mkObj [])])] else []
      (parseExpr ((1, f) :: mark) [.int, .int] [32, 32]
        (Json.mkObj [("scalarFunction", Json.mkObj call)])).toOption.map
          (·.bits (.pure [.int, .int]) [32, 32])
  let bare := [("add", 2, []), ("subtract", 2, []), ("multiply", 2, []), ("negate", 1, [])]
  (bare ++ [("abs", 1, []), ("divide", 2, []), ("divide", 2, [("division_type", "FLOOR")]),
    ("divide", 2, [("on_division_by_zero", "NULL")]), ("modulus", 2, []),
    ("modulus", 2, [("division_type", "FLOOR")])]).all (fun f =>
      width true [] f == some 32 && width false [] f == some 32 &&
        width true [writtenMark] f == some 32) &&
    bare.all fun f => width false [writtenMark] f == some 64

def parseColumn (fns : List (Nat × String)) (cols : List Kind) (what : String) (j : Json) : J Nat := do
  match ← parseExpr fns cols [] j with
  | .field i =>
    -- A measure's sort is not in `Rel.WF`, so its column is checked here (#4441 W34).
    if i < cols.length then pure i
    else throw s!"column {i} of the {what} is out of range: the input has {cols.length} columns"
  | _ => throw s!"window {what} must be columns"

/-- A filter's or join's condition, and each operand of its `AND`, `OR` and
`NOT`, is a boolean (#4441 W40): no row passes an integer or a string, which an
engine reads its own way (`WHERE 1`). An operand of unknown kind (a NULL, a
black box) passes. -/
def checkCondition (what : String) (cols : Columns Kind) : Expr → J Unit
  | .bin .and a b | .bin .or a b => do
    checkCondition what cols a; checkCondition what cols b
  | .un .not a => checkCondition what cols a
  | c => match cols.kind c with
    | .bool | .other => pure ()
    | _ => throw s!"a {what} condition must be a boolean"

/-- A sort field. A `SortRel`'s (`rel`) may also leave its direction
unspecified, read as ascending with the NULL placement open, or be clustered
(D6, `SortKey.nullsOpen`, `SortKey.clustered`); a window's or a measure's
order must state one. -/
def parseSortKey (fns : List (Nat × String)) (cols : List Kind) (s : Json) (rel : Bool := false) :
    J SortKey := do
  onlyFields "a sort field" s ["expr", "direction"]
  let col ← parseColumn fns cols "sort keys" (← field s "expr")
  match field? s "direction" with
    | some (.str "SORT_DIRECTION_ASC_NULLS_FIRST") => return { col, nullsFirst := true }
    | some (.str "SORT_DIRECTION_ASC_NULLS_LAST") => return { col }
    | some (.str "SORT_DIRECTION_DESC_NULLS_FIRST") => return { col, desc := true, nullsFirst := true }
    | some (.str "SORT_DIRECTION_DESC_NULLS_LAST") => return { col, desc := true }
    | none | some (.str "SORT_DIRECTION_UNSPECIFIED") =>
      if rel then return { col, nullsOpen := true }
      else throw "a window's or a measure's sort direction must be specified"
    | some (.str "SORT_DIRECTION_CLUSTERED") =>
      if rel then return { col, clustered := true }
      else throw "a window's or a measure's sort direction cannot be clustered"
    | some d => throw s!"unsupported sort direction: {d.compress}"

/-- `AVG` of a `DECIMAL(p, s)`: its quotient is a `DECIMAL(p + 4, s + 4)`
(`decimalAvgs`), wrapped in `dkind`, which has no overflow check, so the parser
checks that 38 digits hold it: `p ≤ 34` (a double output has no such limit) and
`s ≤ 34` (#1497). -/
def checkDecimalAvgWidth (p s : Nat) (dbl : Bool) : J Unit := do
  if 34 < s then throw "avg of a DECIMAL with more than 34 decimal places is not supported"
  if !dbl && 34 < p then
    throw ("avg of a DECIMAL with more than 34 digits is not supported: its DECIMAL(p + 4, s + 4) " ++
      "result does not fit 38 digits; cast the argument to DECIMAL(34, s) or narrower first")

#guard (checkDecimalAvgWidth 34 4 false).toBool && (checkDecimalAvgWidth 38 4 true).toBool
#guard (checkDecimalAvgWidth 35 0 false).toBool == false && (checkDecimalAvgWidth 20 35 true).toBool == false

/-- The aggregates that only pick, order or count values. The result of any other depends on the
width of `FLOAT` (fp32) values: a sum, a mean, a moment, an interpolated quantile (ruling 186
P5). -/
def floatFreeAggs : List String :=
  ["count", "min", "max", "first", "last", "any_value", "mode", "arg_min", "arg_max", "array_agg",
    "quantile_disc"]

/-- One `AggregateRel` measure. `AVG` of integers averages their conversions
to double; `COUNT(*)` may come with no argument. -/
def parseMeasure (fns : List (Nat × String)) (cols : List Kind) (bits : List Nat) (mj : Json) :
    J (Measure × Option (Nat × Nat × Bool)) := do
  onlyFields "a measure" mj ["measure", "filter"]
  let m ← field mj "measure"
  onlyFields "an aggregate function" m
    ["functionReference", "arguments", "options", "outputType", "phase", "sorts", "invocation"]
  checkPhase m
  let anchor ← natD m "functionReference"
  let some name := fns.lookup anchor
    | throw s!"function reference {anchor} is not declared in extensions"
  let name := baseName name
  -- Only `ARRAY_AGG`, `FIRST`, `LAST`, `STRING_AGG` and `MODE` depend on the
  -- order of their rows.
  let sort ← (← arrD m "sorts").mapM fun k => (parseSortKey fns cols k : J SortKey)
  if !sort.isEmpty && !["array_agg", "first", "last", "string_agg", "mode"].contains name then
    throw s!"ordered aggregates are not supported: {name}"
  -- `MODE` breaks ties by first occurrence (#53), so it needs an order:
  -- `mode(x ORDER BY x)` takes the smallest of the most frequent values.
  if sort.isEmpty && name == "mode" then
    throw ("mode without ORDER BY breaks ties in the engine's order, which is not supported; " ++
      "give it an order (mode(x ORDER BY x) takes the smallest of the most frequent values)")
  -- Without an order, `FIRST` is any row's value and `STRING_AGG` joins the
  -- values in any order: the model takes them in list order, `Measure.Allowed`
  -- allows every order, contracts see only "a string" (`Measure.abs`), and
  -- `Rel.windowsTotal` reports the result as the engine's choice unless the
  -- group's columns contain a key (Ibis's `distinct(on=)`, #55).
  let distinct ← match field? m "invocation" with
    | none | some (.str "AGGREGATION_INVOCATION_ALL")
    | some (.str "AGGREGATION_INVOCATION_UNSPECIFIED") => pure false
    | some (.str "AGGREGATION_INVOCATION_DISTINCT") => pure true
    | some i => throw s!"unsupported aggregate invocation: {i.compress}"
  let filter ← (field? mj "filter").mapM fun c => (parseExpr fns cols bits c : J Expr)
  -- `variance` and `std_dev` take the distribution as a leading enum argument
  -- (Substrait 0.88 on); the deprecated signature's `distribution` option is
  -- read below.
  let (dist, argJs) ← match ["variance", "std_dev"].contains name, ← arrD m "arguments" with
    | true, a :: rest => match field? a "enum" with
      | some (.str d) =>
        if ["SAMPLE", "POPULATION"].contains d then pure (some d, rest)
        else throw s!"{name}: distribution {d} is not one of SAMPLE, POPULATION"
      | _ => pure (none, a :: rest)
    | _, js => pure (none, js)
  let args ← argJs.mapM fun a => field a "value"
  if !floatFreeAggs.contains name then
    for j in args do
      let e ← parseExpr fns cols bits j
      if e.kind cols == .float then
        if let some why := floatArg fns cols bits j e then throw s!"{name} of {why}"
  -- Doubles, or integers converted to doubles, as a two-argument aggregate's.
  let double (j : Json) : J Expr := do
    let e ← parseExpr fns cols bits j
    match e.kind cols with
    | .float => pure e
    | .int => pure (if doubleJ fns j then e else .un .itof e)
    | k => throw s!"{name} of a value of kind {repr k} is not supported"
  let arg ← match args with
    | [a] => parseExpr fns cols bits a
    | [a, b] =>
      if ["covar_samp", "covar_pop", "corr"].contains name then
        pure (.bin .pair (← double a) (← double b))
      else if ["string_agg", "quantile_cont", "quantile_disc", "arg_min", "arg_max"].contains name
      then parseExpr fns cols bits a
      else throw s!"{name} takes one argument"
    | [] => if name == "count" then pure (.lit (.int 1)) else throw s!"{name} needs an argument"
    | _ => throw s!"{name} takes one argument"
  if ["covar_samp", "covar_pop", "corr"].contains name && !(arg matches .bin .pair _ _) then
    throw s!"{name} takes two arguments"
  -- `STRING_AGG(x, sep)`: a constant separator (#55).
  let sep ← match name, args with
    | "string_agg", [_, s] => match ← parseExpr fns cols bits s with
      | .lit (.str s) => pure s
      | _ => throw "string_agg needs a constant separator"
    | "string_agg", _ => throw "string_agg takes a value and a separator"
    | _, _ => pure ""
  -- A quantile's fraction (#53): a constant decimal `num / 10 ^ scale` in
  -- `[0, 1]`, which DuckDB reads exactly. `MEDIAN` is the `0.5` quantile.
  let frac : Nat × Nat ← match name, args with
    | "median", _ => pure (5, 1)
    | "quantile_cont", [_, q] | "quantile_disc", [_, q] => match ← constOf? fns q with
      | some (.dec n _ s) =>
        if 0 ≤ n ∧ n ≤ 10 ^ s then pure (n.toNat, s)
        else throw s!"{name} needs a fraction between 0 and 1"
      | some (.int n) =>
        if n == 0 || n == 1 then pure (n.toNat, 0)
        else throw s!"{name} needs a fraction between 0 and 1"
      | _ => throw s!"{name} needs a constant decimal fraction"
    | "quantile_cont", _ | "quantile_disc", _ => throw s!"{name} takes a value and a fraction"
    | _, _ => pure (0, 0)
  -- `ARG_MIN(x, y)` and `ARG_MAX(x, y)` (#53): `x` at the row with the
  -- smallest (largest) `y`, over the rows where neither is NULL, which is
  -- `FIRST(x ORDER BY y)` (`DESC`) filtered by `y IS NOT NULL`. Ties make it
  -- the engine's, as for `FIRST` (`Rel.windowsTotal`).
  let argBy : Option Nat ← match name, args with
    | "arg_min", [_, b] | "arg_max", [_, b] => match ← parseExpr fns cols bits b with
      | .field c => pure (some c)
      | _ => throw s!"{name} orders by a column only"
    | "arg_min", _ | "arg_max", _ => throw s!"{name} takes a value and a column to order by"
    | _, _ => pure none
  if argBy.isSome && distinct then throw s!"{name}(DISTINCT …) is not supported"
  let (sort, filter) : List SortKey × Option Expr := match argBy with
    | some c =>
      let notNull := Expr.un .not (.un .isNull (.field c))
      ([{ col := c, desc := name == "arg_max" }],
        some (match filter with | some f => .bin .and f notNull | none => notNull))
    | none => (sort, filter)
  -- A double constant is its code, which `Expr.kind` calls an integer (#205).
  let valueArgs := if ["string_agg", "quantile_cont", "quantile_disc", "arg_min", "arg_max"].contains name
    then args.take 1 else args
  let k : Kind := if valueArgs.any (doubleJ fns) then .float else arg.kind cols
  -- An instant takes `MIN`, `MAX` and `COUNT` (#1725).
  if k.isStrictTime && !instantMeasures.contains name then
    throw (strictRefusal k s!"{name} of {k.timeName}")
  let mopts ← checkOptions name (k == .float || name == "avg") (← arrD m "options")
  -- `AVG` of a `DECIMAL(p, s)` (#27) is its `SUM` here, divided by a `COUNT`
  -- in `decimalAvgs`: a decimal, or a double if the plan says so (as DuckDB
  -- types it).
  let dblOut := (field? m "outputType").any (typeKind · == .float)
  let decAvg : Option (Nat × Nat × Bool) := match name, k with
    | "avg", .dec p s => some (p, s, dblOut)
    | _, _ => none
  if let some (p, s, dbl) := decAvg then checkDecimalAvgWidth p s dbl
  -- `AVG` of integers follows the plan's declared output type (#209): a
  -- double (the mean of their conversions), or an integer (`AggFn.iavg`).
  let intOut := name == "avg" && k == .int && (field? m "outputType").any (typeKind · == .int)
  if name == "avg" && decAvg.isNone && !intOut then
    if let some ty := field? m "outputType" then
      if typeKind ty != .float then throw "avg with a non-double result is not supported"
  -- Doubles compare by their codes, as DuckDB orders them (`Float.lean`,
  -- #371); engines that order them otherwise refuse the plan.
  let minMax (k : Kind) :=
    k == .int || k == .float || k == .str || k == .bool || k == .time || k == .date ||
      k matches .dec _ _
  let (fn, arg) ← match name, k with
    | "count", _ => pure (AggFn.count, arg)
    | "sum", .int => pure (.sum, arg)
    | "sum", .float => pure (.fsum, arg)
    -- Marked as a decimal: the sum fits the result's precision (`Measure.sumOk`).
    | "sum", .dec p s => pure (.sum, .un (.decimal p s) arg)
    | "avg", .int => pure (if intOut then (.iavg, arg) else (.avg, .un .itof arg))
    | "avg", .float => pure (.avg, arg)
    | "avg", .dec p s => pure (.sum, .un (.decimal p s) arg)
    | "min", _ => if minMax k || k.isStrictTime then pure (.min, arg) else throw "min of this type is not supported"
    | "max", _ => if minMax k || k.isStrictTime then pure (.max, arg) else throw "max of this type is not supported"
    | "sum", _ | "avg", _ => throw s!"{name} of this type is not supported"
    -- NULLs are skipped (`Measure.inputs`), as with Ibis's
    -- `ARRAY_AGG(x) FILTER (WHERE x IS NOT NULL)`, so the filter must say so.
    | "array_agg", _ => pure (.collect, arg)
    | "first", _ | "last", _ => pure (.pick (name == "last"), arg)
    | "string_agg", .str => pure (.concat sep, arg)
    | "string_agg", _ => throw "string_agg of a value that is not a string is not supported"
    -- Of doubles, or of integers converted to doubles, as DuckDB interpolates
    -- them (#53).
    | "median", .int | "quantile_cont", .int => pure (.quantile true frac.1 frac.2, .un .itof arg)
    | "median", .float | "quantile_cont", .float => pure (.quantile true frac.1 frac.2, arg)
    | "median", _ | "quantile_cont", _ =>
      throw s!"{name} of a value that is not a number is not supported"
    | "quantile_disc", _ =>
      if minMax k then pure (.quantile false frac.1 frac.2, arg)
      else throw "quantile_disc of this type is not supported"
    | "mode", _ => if minMax k then pure (.mode, arg) else throw "mode of this type is not supported"
    | "arg_min", _ | "arg_max", _ => pure (.pick false, arg)
    -- 64-bit integers only (#53): a narrower one would need its own width.
    | "bit_and", .int | "bit_or", .int | "bit_xor", .int =>
      if argBits fns cols bits (args.headD .null) arg < 64 then
        throw s!"{name} of an integer narrower than 64 bits is not supported"
      pure (.bit (if name == "bit_and" then .and else if name == "bit_or" then .or else .xor), arg)
    -- Of doubles, or of integers converted to doubles, as `avg` (#54); the
    -- sample's unless the plan asks for the population's.
    | "variance", .float | "std_dev", .float | "variance", .int | "std_dev", .int =>
      let sample := dist.getD (optionPref "distribution" "SAMPLE" mopts) != "POPULATION"
      pure (.var sample (name == "std_dev"), if k == .int then .un .itof arg else arg)
    -- Of two doubles (#54); `arg` is their `pair`.
    | "covar_samp", _ => pure (.cov true, arg)
    | "covar_pop", _ => pure (.cov false, arg)
    | "corr", _ => pure (.corr, arg)
    -- A black box (#325): NULLs skipped, its row's `empty` without values.
    | n, _ => match Boxes.Ambient.boxes.aggregate? n with
      | some bb =>
        -- Integers become doubles, as DuckDB converts them (#326).
        if bb.arg == .double && k == .int then pure (.bbox bb.name, .un .itof arg)
        else if !bbTakes bb.arg k arg then
          throw s!"{n} of a value of kind {repr k} is not supported"
        else pure (.bbox bb.name, arg)
      | none => throw s!"unsupported aggregate function: {n}"
  if fn == .collect then
    if distinct then throw "array_agg(DISTINCT …) is not supported"
    let skipsNull := match filter with
      | some f => f == .un .not (.un .isNull arg) ||
          (match f with | .bin .and _ (.un .not (.un .isNull a)) => a == arg | _ => false)
      | none => false
    if !skipsNull then
      throw "array_agg keeps NULLs; only array_agg(x) FILTER (WHERE x IS NOT NULL) is supported"
  return ({ fn, arg, distinct, filter, sort }, decAvg)

-- A `SUM` of a `DECIMAL(15,2)` column has 25 digits (`Measure.sumDigits`): its argument is
-- marked as a decimal, so `overflow`'s scope at it is its type's (ruling 311).
#guard letI := Boxes.Ambient.none;
  let mj := "{\"measure\": {\"functionReference\": 1, \"arguments\": [{\"value\": \
    {\"selection\": {\"directReference\": {\"structField\": {\"field\": 0}}, \
    \"rootReference\": {}}}}]}}"
  match Json.parse mj >>= parseMeasure [(1, "sum")] [.dec 15 2] [] with
  | .ok (m, _) => m.sumDigits == some 25
  | .error _ => false

/-- An aggregate whose decimal `AVG`s (#27) are computed from their `SUM`
(the measure `parseMeasure` gives for them) and a `COUNT` of the same values:
a `DECIMAL(p + 4, s + 4)`, the quotient rounded half away from zero, as Spark
computes it. The counts are appended, divided in a projection, and the emit
puts every column back in its place. -/
def decimalAvgs (inp : Rel) (gs : List Expr) (ms : List (Measure × Option (Nat × Nat × Bool))) :
    Rel :=
  let avgs := ms.zipIdx.filterMap fun ((m, d), i) => d.map fun ps => (i, m, ps)
  if avgs.isEmpty then .aggregate inp gs (ms.map (·.1)) else
  let g := gs.length
  let n := ms.length
  let counts := avgs.map fun (_, m, _) => { m with fn := AggFn.count }
  let quotients := avgs.zipIdx.map fun ((i, _, p, s, dbl), j) =>
    let (total, count) := (Expr.field (g + i), Expr.field (g + n + j))
    -- A double: the sum as a double by the count, NULL without values.
    if dbl then .ifThen (.bin .eq count (.lit (.int 0))) (.lit .null)
      (.bin .fdiv (.un (.dtof s) total) (.un .itof count))
    else Expr.un (.dkind (min 38 (p + 4)) (s + 4)) (.bin .ddiv (upscale 4 total) count)
  let total := g + n + avgs.length
  let column (i : Nat) : Nat := match avgs.findIdx? (·.1 == i) with
    | some j => total + j
    | none => g + i
  .emit (.project (.aggregate inp gs (ms.map (·.1) ++ counts)) quotients)
    (List.range g ++ (List.range n).map column)

/-! ## Window functions -/

/-- A frame bound (Substrait's `WindowFunction.Bound`); `CURRENT ROW` is
`preceding 0`. -/
def parseBound (lower : Bool) (b : Option Json) : J FrameBound := do
  let unbounded : FrameBound := if lower then .unboundedPreceding else .unboundedFollowing
  let some b := b | return unbounded
  let offset (j : Json) : J Nat := do
    onlyFields "a frame bound" j ["offset"]
    let k ← (field? j "offset").elim (pure 0) getInt
    if k < 0 then throw "negative frame offsets are not supported" else return k.toNat
  let (kind, j) ← oneof "frame bound" b ["unbounded", "currentRow", "preceding", "following"]
  onlyFields "a frame bound" b [kind]
  match kind with
  | "preceding" => return .preceding (← offset j)
  | "following" => return .following (← offset j)
  | _ =>
    onlyFields "a frame bound" j []
    return if kind == "unbounded" then unbounded else .preceding 0

-- An absent `offset` is 0, and an `offsetExpr`, a second kind or a field of `CURRENT ROW` is refused.
#guard
  let bound (b : List (String × List (String × Json))) :=
    (parseBound true (some (Json.mkObj (b.map fun (k, f) => (k, Json.mkObj f))))).toOption
  bound [("preceding", [("offset", "2")])] == some (.preceding 2) &&
    bound [("preceding", [])] == some (.preceding 0) &&
    bound [("unbounded", [])] == some .unboundedPreceding &&
    [bound [("preceding", [("offsetExpr", Json.mkObj [])])],
      bound [("following", [("offset", "2"), ("offsetExpr", Json.mkObj [])])],
      bound [("currentRow", [("offset", "2")])],
      bound [("preceding", [("offset", "2")]), ("following", [("offset", "2")])]].all (· == none)

/-- A window's frame. Offsets of a `RANGE` frame are in the unit of its one
sort key, an integer, timestamp (microseconds) or date (days). -/
def parseFrame (cols : List Kind) (sort : List SortKey) (w : Json) : J Frame := do
  let range ← match field? w "boundsType" with
    | some (.str "BOUNDS_TYPE_ROWS") => pure false
    | none | some (.str "BOUNDS_TYPE_RANGE") | some (.str "BOUNDS_TYPE_UNSPECIFIED") => pure true
    | some b => throw s!"unsupported window bounds type: {b.compress}"
  let fr : Frame := ⟨range, ← parseBound true (field? w "lowerBound"),
    ← parseBound false (field? w "upperBound")⟩
  if range && ([fr.lo.offset, fr.hi.offset].any fun o => o.any (· != 0)) then
    let [k] := sort | throw "RANGE frames with offsets need exactly one sort key"
    if ![Kind.int, .time, .timeTz, .date].contains (cols.getD k.col .other) then
      throw "RANGE frames with offsets need an integer, timestamp or date sort key"
  return fr

/-- An expression evaluating it cannot fail: columns, constants and their
conversions to doubles. Window aggregates only take these, so their rows
raise nothing (`Safety.lean` counts only sums wrapping around). -/
def issueFree : Expr → Bool
  | .lit _ | .field _ => true
  | .un .itof a => issueFree a
  | _ => false

/-- The aggregates a window takes. Not `array_agg`: no engine writes it over a window, and the
proofs of the engines' rows at `agg.list` read a group's `FILTER` alone (ruling 354 L1). -/
def windowAggregates : List String :=
  ["count", "sum", "avg", "min", "max", "variance", "std_dev", "first", "last", "string_agg"]

#guard !windowAggregates.contains "array_agg"

/-- A `windowFunction` expression: its `PARTITION BY`, `ORDER BY` and function.
The frame matters to aggregates and `FIRST_VALUE`/`LAST_VALUE`/`NTH_VALUE`
only; ranks and `ROW_NUMBER`, `LAG`, `LEAD` ignore it. -/
def parseWindow (fns : List (Nat × String)) (cols : List Kind) (bits : List Nat) (w : Json) :
    J (List Nat × List SortKey × List WinFn × Option (Nat × Nat × Bool)) := do
  onlyFields "a window function" w ["functionReference", "arguments", "options", "outputType", "phase",
    "sorts", "invocation", "partitions", "boundsType", "lowerBound", "upperBound"]
  checkPhase w
  let anchor ← natD w "functionReference"
  let some name := fns.lookup anchor
    | throw s!"function reference {anchor} is not declared in extensions"
  -- No window function is evaluated over distinct values: the measure below is
  -- rebuilt without the invocation, so it is read here, for every function (#4438).
  match field? w "invocation" with
    | none | some (.str "AGGREGATION_INVOCATION_ALL")
    | some (.str "AGGREGATION_INVOCATION_UNSPECIFIED") => pure ()
    | some (.str "AGGREGATION_INVOCATION_DISTINCT") =>
      throw "DISTINCT window aggregates are not supported"
    | some i => throw s!"unsupported aggregate invocation: {i.compress}"
  let part ← (← arrD w "partitions").mapM (parseColumn fns cols "partitions")
  let sort ← (← arrD w "sorts").mapM (parseSortKey fns cols)
  -- A variance's distribution may be a leading enum argument (`parseMeasure`).
  let argJs ← arrD w "arguments"
  let args := argJs.filterMap (field? · "value")
  if args.length != argJs.length && !["variance", "std_dev"].contains (baseName name) then
    throw s!"{baseName name} over a window takes values only, no enum or type argument"
  -- An instant takes `MIN`, `MAX` and `COUNT` (#1725): every other window function over one
  -- is refused, `LAG` and `FIRST_VALUE` among them.
  if !instantMeasures.contains (baseName name) then
    for a in args do
      if let .ok e := parseExpr fns cols bits a then
        if (e.kind cols).isStrictTime then
          throw (strictRefusal (e.kind cols) s!"{baseName name} over {(e.kind cols).timeName}")
  -- `LAG(c [, offset [, default]])`; a double column's default is a code.
  let shifted (args : List Json) : J (Nat × Nat × Value) := do
    let some c := args.head? | throw s!"{name} needs a column"
    if 3 < args.length then throw s!"{name} takes at most three arguments"
    let c ← parseColumn fns cols "function arguments" c
    let offset ← match args[1]? with
      | none => pure 1
      | some j => match ← constOf? fns j with
        | some (.int k) => if k ≥ 0 then pure k.toNat else throw s!"negative {name} offset"
        | _ => throw s!"{name} offsets must be integer constants"
    let dflt ← match args[2]? with
      | none => pure Value.null
      | some j => match ← constOf? fns j with
        | some (.int i) => pure (if cols.getD c .other == .float then .float (FloatCode.ofInt i) else .int i)
        | some k => match ← constExpr k with
          | .lit v => pure v
          | _ => throw s!"{name} defaults must be constants"
        | none => throw s!"{name} defaults must be constants"
    -- The default is a value of the column's kind (#4441 W45).
    let fits := match cols.getD c .other, litKind dflt with
      | _, .other | .other, _ => true
      | .dec _ s, .dec _ s' => s == s'
      | k, k' => k == k'
    if !fits then throw s!"{name}'s default is not a value of its column's type"
    return (c, offset, dflt)
  let positive (j : Json) : J Nat := do
    match ← constOf? fns j with
    | some (.int k) => if 0 < k then pure k.toNat else throw s!"{name} needs a positive constant"
    | _ => throw s!"{name} needs a positive constant"
  -- `null_handling: IGNORE_NULLS` skips NULLs; `ACCEPT_NULLS` or none keeps them.
  let wopts ← arrD w "options"
  let isNH (o : Json) : Bool := field? o "name" == some (.str "null_handling")
  let skip ← match wopts.filter isNH with
    | [] => pure false
    | [o] => match (← arrD o "preference").head? with
      | some (.str "IGNORE_NULLS") => pure true
      | some (.str "ACCEPT_NULLS") | none => pure false
      | some p => throw s!"{baseName name}: null_handling {p.compress} is not supported"
    | _ => throw s!"{baseName name}: null_handling is given twice"
  -- A value function's model keeps NULLs (#4441 W31), and a rank reads none. `parseMeasure` checks
  -- an aggregate's other options.
  if ["row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
      "first_value", "last_value", "nth_value"].contains (baseName name) then
    if skip then throw s!"{baseName name} with IGNORE NULLS is not supported"
    if let some o := wopts.find? (!isNH ·) then
      throw s!"{baseName name}: the option {((field? o "name").getD .null).compress} is not supported"
  let noArgs (f : WinFn) : J WinFn :=
    if args.isEmpty then pure f else throw s!"{baseName name} takes no arguments"
  -- The function, and for a decimal `AVG` the `COUNT` that goes with its `SUM`.
  let f : WinFn × Option WinFn ← match baseName name, args with
    | "row_number", _ => pure (← noArgs .rowNumber, none)
    | "rank", _ => pure (← noArgs (.rank sort), none)
    | "dense_rank", _ => pure (← noArgs (.denseRank sort), none)
    | "percent_rank", _ => pure (← noArgs (.percentRank sort), none)
    | "cume_dist", _ => pure (← noArgs (.cumeDist sort), none)
    | "ntile", [k] => pure (.ntile (← positive k), none)
    | "lag", _ => do let (c, k, d) ← shifted args; pure (.lag c k d, none)
    | "lead", _ => do let (c, k, d) ← shifted args; pure (.lead c k d, none)
    | "first_value", [c] =>
      pure (.firstValue (← parseColumn fns cols "function arguments" c) sort (← parseFrame cols sort w),
        none)
    | "last_value", [c] =>
      pure (.lastValue (← parseColumn fns cols "function arguments" c) sort (← parseFrame cols sort w),
        none)
    | "nth_value", [c, n] =>
      pure (.nthValue (← parseColumn fns cols "function arguments" c) (← positive n) sort
        (← parseFrame cols sort w), none)
    | n, _ =>
      -- `first`/`last` over a frame take its first (last) non-NULL value in
      -- the window's order (the frame's rows are in it, and the measure has
      -- no sort of its own): `FIRST_VALUE(x IGNORE NULLS)` (#811).
      if !windowAggregates.contains n then
        throw s!"unsupported window function: {n}"
      -- `null_handling: IGNORE_NULLS` is the `nulls` shim's filter, `NOT arg IS NULL`, the
      -- one filter a window measure carries (ruling 353).
      -- The window's own sort keys order the frame, not the aggregate.
      let (m, decAvg) ← parseMeasure fns cols bits (Json.mkObj [("measure", Json.mkObj [
        ("functionReference", (field? w "functionReference").getD .null),
        ("arguments", (field? w "arguments").getD (.arr #[])),
        ("outputType", (field? w "outputType").getD .null),
        ("options", Json.arr (wopts.filter (!isNH ·)).toArray)])])
      -- A decimal `SUM` (and the `SUM` of a decimal `AVG`) takes its column
      -- bare: the sum of the unscaled values is the decimal's (#27).
      let m := match m.fn, m.arg with
        | .sum, .un (.decimal _ _) x => if issueFree x then { m with arg := x } else m
        | _, _ => m
      let m := if skip then { m with filter := some (.un .not (.un .isNull m.arg)) } else m
      -- An argument that is an expression is computed under the window
      -- (`parseWindowProject`).
      let fr ← parseFrame cols sort w
      -- `VARIANCE` and `STDDEV` over a frame are the reference's own two
      -- passes (`varOf`) over the frame's rows; writers compute them so.
      if m.fn matches .cov _ || m.fn matches .corr then
        throw s!"{n} over a window is not supported"
      -- A decimal `AVG` is its `SUM` and `COUNT` over the frame, divided
      -- (`parseWindowProject`), as for aggregates (`decimalAvgs`).
      if decAvg.isSome then
        pure (.agg m sort fr, some (.agg { m with fn := .count } sort fr))
      else pure (.agg m sort fr, none)
  -- A double if the plan says so, as DuckDB types it (as `decimalAvgs`).
  let dblOut := (field? w "outputType").any (typeKind · == .float)
  let decAvg : Option (Nat × Nat × Bool) := match f.2, f.1 with
    | some _, .agg m _ _ => match m.arg.kind cols with
      | .dec p s => some (p, s, dblOut)
      | _ => none
    | _, _ => none
  return (part, sort, f.1 :: f.2.toList, decAvg)

/-- The nodes under `key` inside an expression, in the order `replaceNodes`
visits them. A node's own contents are not searched. -/
partial def nodesIn (key : String) : Json → List Json
  | .arr a => a.toList.flatMap (nodesIn key)
  | j@(.obj kvs) => match field? j key with
    | some w => [w]
    | none => kvs.toList.flatMap (nodesIn key ·.2)
  | _ => []

/-- Replace the `k`-th node under `key` (from `k₀`) by `col k`. -/
partial def replaceNodes (key : String) (col : Nat → Json) : Json → StateM Nat Json
  | .arr a => return .arr (← a.mapM (replaceNodes key col))
  | j@(.obj kvs) => do
    if (field? j key).isSome then
      let k ← get
      set (k + 1)
      return col k
    let kvs' ← kvs.toList.mapM fun (k, v) => do return (k, ← replaceNodes key col v)
    return Json.mkObj kvs'
  | j => return j

/-- `e` with column `i` replaced by `x` (in a lambda's body, column `i + 1`
by `x` shifted, D28). -/
def _root_.Substrait.Expr.replaceField (i : Nat) (x : Expr) : Expr → Expr
  | .field j => if j = i then x else .field j
  | .un f a => .un f (Expr.replaceField i x a)
  | .bin f a b => .bin f (Expr.replaceField i x a) (Expr.replaceField i x b)
  | .ifThen c t e => .ifThen (Expr.replaceField i x c) (Expr.replaceField i x t)
      (Expr.replaceField i x e)
  | .hof f l b => .hof f (Expr.replaceField i x l) (Expr.replaceField (i + 1) (x.shift 0) b)
  | e => e

/-- The window functions inside an expression. -/
def windowsIn : Json → List Json := nodesIn "windowFunction"

def replaceWindows (col : Nat → Json) : Json → StateM Nat Json := replaceNodes "windowFunction" col

/-- A reference to input column `i`. -/
def fieldJson (i : Nat) : Json :=
  Json.mkObj [("selection", Json.mkObj [("directReference", Json.mkObj
    [("structField", Json.mkObj [("field", (i : Int))])])])]

/-- A `ProjectRel` whose expressions use window functions, at the top or
nested (`ROW_NUMBER() OVER (…) - 1`). The windows are hoisted into
`Rel.window`s: those with the same `PARTITION BY` and `ORDER BY` share one
(stacked in order of first use), each use getting its own column. The
expressions then read those columns; an emit restores Substrait's column
order: input columns, then each expression. -/
def parseWindowProject (fns : List (Nat × String)) (inp : Rel) (cols : Columns Kind) (bits : List Nat)
    (es : List Json) : J Rel := do
  let n := cols.kinds.length
  let uses ← (es.flatMap windowsIn).mapM fun w =>
    cols.read (fun (_, _, fs, _) => fs.flatMap fun | .agg m _ _ => m.exprs | _ => [])
      fun ks => parseWindow fns ks bits w
  -- Window aggregates take columns (`issueFree`): an argument that is an
  -- expression is computed by a projection under the windows (each distinct
  -- one once), so its issues are a projection's, and the aggregate reads
  -- its column. An emit drops these columns again.
  let hoisted := uses.foldl (init := ([] : List Expr)) fun hs (_, _, fs, _) =>
    fs.foldl (init := hs) fun hs f => match f with
      | .agg m _ _ => if issueFree m.arg || hs.contains m.arg then hs else hs ++ [m.arg]
      | _ => hs
  -- Its `IGNORE NULLS` filter names the argument, so it follows it (#4441 W29).
  let notNull (e : Expr) : Expr := .un .not (.un .isNull e)
  let hoist (f : WinFn) : WinFn := match f with
    | .agg m sort fr => match hoisted.idxOf? m.arg with
      | some j =>
        let arg : Expr := .field (n + j)
        let filter := m.filter.map fun c => if c == notNull m.arg then notNull arg else c
        .agg { m with arg, filter } sort fr
      | none => f
    | f => f
  let uses := uses.map fun (part, sort, fs, d) => (part, sort, fs.map hoist, d)
  let inp := if hoisted.isEmpty then inp else Rel.project inp hoisted
  -- The windows' columns start after the input's and the hoisted ones.
  let n' := n + hoisted.length
  -- Group the uses: (partition, sort, functions), in order of first use. A
  -- use has one function, or two for a decimal `AVG` (its `SUM`, `COUNT`).
  let groups := uses.foldl (init := ([] : List (List Nat × List SortKey × List WinFn)))
    fun gs (part, sort, f, _) =>
      if gs.any (fun (p', s', _) => p' == part && s' == sort) then
        gs.map fun (p', s', fs) => if p' == part && s' == sort then (p', s', fs ++ f) else (p', s', fs)
      else gs ++ [(part, sort, f)]
  let windowed := groups.foldl (fun r (part, sort, fs) => Rel.window r part sort fs) inp
  let width := (groups.map (·.2.2.length)).sum
  -- The column of the k-th use's first function: its group's offset plus
  -- the functions of the group's earlier uses (they come in order).
  let column (k : Nat) : Nat := Id.run do
    let some (part, sort, _, _) := uses[k]? | return 0
    let before := (((uses.take k).filter fun (p', s', _, _) => p' == part && s' == sort).map
      (·.2.2.1.length)).sum
    let mut off := n'
    for (p', s', fs) in groups do
      if p' == part && s' == sort then return off + before
      off := off + fs.length
    return off
  let (rewritten, _) := (es.mapM (replaceWindows (fieldJson ∘ column))).run 0
  -- A decimal `AVG`'s column stands for its `SUM` divided by its `COUNT`
  -- (the next column), as `decimalAvgs` computes it.
  let avgs := uses.zipIdx.filterMap fun ((_, _, _, d), k) =>
    d.map fun (p, s, dbl) => (column k, p, s, dbl)
  -- The kinds over the windows, from the input's (`cols`): `windowed.kinds`
  -- has no table metadata here, so a `LAG` of a read column was `.other`
  -- (#4439, W32). An `AVG` is the kind of its quotient in the expressions
  -- over it, not its `SUM`'s: a double, or a decimal at four more places
  -- (W8, as `withAvgs` computes it).
  let wcols := groups.foldl
    (init := cols.append (.of (hoisted.map cols.kind) (hoisted.map (·.nullForm cols.nulls))))
    fun c (_, _, fs) => c.append (.of (fs.map fun f => c.kindOf (f.nullForm c.nulls) (WinFn.kind · f))
      (fs.map (·.nullForm c.nulls)))
  let wcols : Columns Kind := .of (avgs.foldl (init := wcols.kinds) fun ks (c, p, s, dbl) =>
    ks.set c (if dbl then .float else .dec (min 38 (p + 4)) (s + 4))) wcols.nulls
  -- The widths too, for doubles; an integer's stay as `windowed.bits` gives them.
  let own := bits ++ hoisted.map (·.colBits (.pure cols.reads) bits)
  let fbits := (groups.foldl (init := own) fun bs (_, _, fs) =>
    bs ++ fs.map (WinFn.bits Expr.colBits true (.pure wcols.reads) bs)).drop n'
  let wbits := own ++ (((windowed.bits []).drop n').zip fbits).zipIdx.map fun ((w, f), i) =>
    if wcols.kinds[n' + i]? == some .float then f else w
  let withAvgs (e : Expr) : Expr := avgs.foldl (init := e) fun e (c, p, s, dbl) =>
    let (total, count) := (Expr.field c, Expr.field (c + 1))
    -- A double: the sum as a double by the count, NULL without values.
    Expr.replaceField c (if dbl then .ifThen (.bin .eq count (.lit (.int 0))) (.lit .null)
        (.bin .fdiv (.un (.dtof s) total) (.un .itof count))
      else .un (.dkind (min 38 (p + 4)) (s + 4)) (.bin .ddiv (upscale 4 total) count)) e
  -- Bare window functions are their columns; other expressions are computed
  -- after the windows.
  let parsed ← rewritten.mapM fun e => do
    match withAvgs (← wcols.readExpr fun ks => parseExpr fns ks wbits e) with
    | .field i => if n' ≤ i then pure (Sum.inl i) else pure (Sum.inr (Expr.field i))
    | e => pure (Sum.inr e)
  let scalars := parsed.filterMap fun p => match p with | .inr e => some e | .inl _ => none
  let (mapping, _) := parsed.foldl (init := (([] : List Nat), 0))
    fun (m, j) p => match p with
    | .inl i => (m ++ [i], j)
    | .inr _ => (m ++ [n' + width + j], j + 1)
  let full := List.range n ++ mapping
  if scalars.isEmpty && full == List.range (n' + width) then return windowed
  let core := if scalars.isEmpty then windowed else Rel.project windowed scalars
  return .emit core full

def schemaArity (read : Json) : J Nat := do
  let schema ← field read "baseSchema"
  match field? schema "struct" with
  | some s => return (← arrD s "types").length
  | none => return (← arrD schema "names").length

/-- `ReadRel.projection` is a mask selecting top-level fields, in order. -/
def parseMask (mask : Json) : J (List Nat) := do
  let items ← arrD (← field mask "select") "structItems"
  items.mapM fun item => do
    if (field? item "child").isSome then
      throw "nested projection masks are not supported"
    natD item "field"

/-- Does the value of a `VALUES` cell fit its column's type (#1491)? `NULL`
fits every type. An integer type takes an integer inside its width, a decimal
type a decimal of at most its precision, and a double, string or boolean type a
value of that kind. The other types are not compared here. -/
def literalFits (ty : Json) (v : Value) : Bool :=
  match v with
  | .null => true
  | _ =>
    match typeKind ty, v with
    | .int, .int i =>
      let bits := intBits ty
      decide (-((2 : Int) ^ (bits - 1)) ≤ i) && decide (i < 2 ^ (bits - 1))
    | .int, _ => false
    | .float, .float _ => true
    | .float, _ => false
    | .str, .str _ => true
    | .str, _ => false
    | .bool, .bool _ => true
    | .bool, _ => false
    -- A decimal cell has at most the `p - s` integer digits of its column, whatever its
    -- own scale `s'`: `|u| / 10^s' < 10^(p - s)` (#4441 W37).
    | .dec p s, .dec s' u => decide (u.natAbs * 10 ^ s < 10 ^ (p + s'))
    | _, _ => true

/-- The precision of a timestamp type or literal: `precisionTimestamp`'s and
`precisionTimestampTz`'s own, microseconds for the older `timestamp` and `timestampTz`;
`none` for anything else. -/
def timestampPrecision? (j : Json) : Option Nat :=
  match ["precisionTimestamp", "precisionTimestampTz"].findSome? (field? j ·) with
  | some t => (t.getObjValAs? Nat "precision").toOption
  | none => if (field? j "timestamp").isSome || (field? j "timestampTz").isSome then some 6 else none

/-- `timestampCell` of a cell, or of a list cell's element, that is no list. -/
def timestampScalar (ty lit : Json) (i : Nat) : J (Option Value) := do
  let (some cp, some p) := (timestampPrecision? ty, timestampPrecision? lit) | return none
  let mismatch := s!"VALUES column {i} cannot hold {lit.compress}: its type is {ty.compress}"
  if cp == 9 then
    let some t := ["precisionTimestamp", "precisionTimestampTz"].findSome? (field? lit ·)
      | throw mismatch
    if p != 9 then throw mismatch
    return some (.ts (← getInt (← field t "value")))
  if p > 6 then throw mismatch
  return none

/-- A timestamp cell `lit` (a literal's body) of a virtual table's column `i` of type `ty`
(ruling 457). The cell's precision is its column's, and its value the count in that unit: a
nanosecond column takes precision 9 only, read here as a count of nanoseconds, and a
microsecond column takes precision 6 or coarser, which `parseExpr` scales as it scales an
expression's literal (`none`). A cell of another precision is refused: read in its column's
unit, its count would be off by a power of ten. A list cell's elements follow the same rule
with the column's element type; its other elements (a NULL) are read as `parseExpr` reads a
list literal's. `none` too for a cell or column that holds no timestamp. -/
def timestampCell (ty lit : Json) (i : Nat) : J (Option Value) := do
  if let some et := (member? ty "list").bind (member? · "type") then
    let some l := field? lit "list" | return none
    let vs ← arrD l "values"
    let cs ← vs.mapM (timestampScalar et · i)
    if cs.all (·.isNone) then return none
    return some (.list (← (vs.zip cs).mapM fun
      | (_, some c) => pure c
      | (e, none) => return (← parseExpr [] [] [] (Json.mkObj [("literal", e)])).eval []))
  timestampScalar ty lit i

#guard letI := Boxes.Ambient.none; (timestampCell (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])
  (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9), ("value", "1199145601889268321")])])
  0).toOption == some (some (.ts 1199145601889268321))
#guard letI := Boxes.Ambient.none; (timestampCell (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])
  (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6), ("value", "1")])]) 0).isOk == false
#guard letI := Boxes.Ambient.none; (timestampCell (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])
  (Json.mkObj [("timestamp", "1")]) 0).isOk == false
#guard letI := Boxes.Ambient.none; (timestampCell (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6)])])
  (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9), ("value", "1")])]) 0).isOk == false
#guard letI := Boxes.Ambient.none; (timestampCell (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6)])])
  (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 3), ("value", "1")])]) 0).toOption
  == some none
-- A list cell of a `list<precision_timestamp(9)>` column, with a NULL element (#4182's
-- Polars replay, `test_rolling_group_by_extrema[dtype8]`).
#guard letI := Boxes.Ambient.none; (timestampCell
  (Json.mkObj [("list", Json.mkObj [("type", Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])])])
  (Json.mkObj [("list", Json.mkObj [("values", Json.arr #[
    Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9), ("value", "6")])],
    Json.mkObj [("null", Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])]])])])
  0).toOption == some (some (.list [.ts 6, .null]))
#guard letI := Boxes.Ambient.none; (timestampCell
  (Json.mkObj [("list", Json.mkObj [("type", Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])])])
  (Json.mkObj [("list", Json.mkObj [("values", Json.arr #[
    Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6), ("value", "6")])]])])])
  0).isOk == false

def parseRead (fns : List (Nat × String)) (r : Json) : P Rel := do
  let arity ← schemaArity r
  -- The model's times are microseconds, and its timestamps microseconds or nanoseconds (D61,
  -- `typeKind`).
  for ty in ← arrD ((field? (← field r "baseSchema") "struct").getD .null) "types" do
    if unsignedType ty then throw "unsigned integer columns are not supported"
    for (tag, ps) in [("precisionTimestamp", [6, 9]), ("precisionTimestampTz", [6, 9]),
        ("precisionTime", [6])] do
      if let some t := field? ty tag then
        if !ps.contains (← natD t "precision") then
          throw "timestamp columns of a precision other than microseconds or nanoseconds, and \
            time columns of one other than microseconds, are not supported"
  let base ← match ← oneof "read type" r ["namedTable", "virtualTable"] with
    | ("namedTable", t) =>
      onlyFields "a named table" t ["names", "advancedExtension"]
      onlyHints "a named table" t
      let names ← (← arrD t "names").mapM (·.getStr?)
      let name := ".".intercalate names
      -- The parser's own entries (`isInternalKey`) are no plan's table: its
      -- reads would be merged without the schema check.
      if isInternalKey name then
        throw s!"table {name}: a name starting with `$values `, `$project ` or \
          `$projectBits ` is reserved for the parser's own tables"
      modify ((name, arity, ← field r "baseSchema") :: ·)
      pure (Rel.read name)
    | (_, v) =>
      -- Current encoding: `expressions`; deprecated encoding: `values` of literals.
      -- A field is a literal: evaluated here with the total evaluator, an
      -- expression would lose the overflow or division by zero it raises, so a
      -- computed field is refused, as the SQL lift refuses it (#1491).
      let types := (← arrD ((field? (← field r "baseSchema") "struct").getD .null) "types")
      let cell (lit : Json) (i : Nat) (read : P Value) : P Value := do
        match ← timestampCell (types.getD i .null) lit i with
        | some c => pure c
        | none => read
      let rows ← match field? v "expressions" with
        | some _ => (← arrD v "expressions").mapM fun row => do
            (← arrD row "fields").zipIdx.mapM fun (e, i) => do
              let some lit := field? e "literal"
                | throw "VALUES of computed values is not supported (a virtual table field is not a literal)"
              cell lit i do pure ((← parseExpr fns [] [] e).eval [])
        | none => (← arrD v "values").mapM fun row => do
            (← arrD row "fields").zipIdx.mapM fun (e, i) => do
              cell e i do return (← constExpr (← parseConstLiteral e)).eval []
      -- Each cell holds its column's type, or `--write` would emit a plan no
      -- consumer accepts.
      for row in rows do
        for ((cell, ty), i) in (row.zip types).zipIdx do
          if !literalFits ty cell then
            throw s!"VALUES column {i} cannot hold {repr cell}: its type is {ty.compress}"
      let schema ← field r "baseSchema"
      let (rel, key, width, schema) := valuesApart (← get) arity rows schema
      modify ((key, width, schema) :: ·)
      pure rel
  -- `ReadRel.filter` must be applied exactly (`bestEffortFilter` may be
  -- ignored). It refers to the base schema, so it comes before the mask.
  let filtered ← match field? r "filter" with
    | some c =>
      let schema ← field r "baseSchema"
      pure (Rel.filter base (← parseExpr fns (schemaKinds schema) (schemaBits true schema) c))
    | none => pure base
  match field? r "projection" with
  | some m => return .emit filtered (← parseMask m)
  | none => return filtered

/-! ## Subqueries

A subquery expression (`Expression.subquery`) in a filter or a projection
becomes a column appended to the input, computed by joining the subquery's
relation; the expression then reads that column. Outer references are
refused, so only uncorrelated subqueries get here. -/

/-- Does `r` have at most one row, on every catalog with the tables' arities?
`Rel.keys` derives the empty key (`Rel.keys_sound`, `KeyOn.nil_iff`). -/
def atMostOneRow (tables : Tables) (r : Rel) : Bool :=
  (r.keys (tablesCatalog tables) (fun _ => []) (fun _ => []) { keys := fun _ => [] }).contains []

/-- `inp` with one more column: the value of the subquery `sq` on each row.

* `(SELECT …)`: a left join on `TRUE`. A scalar subquery is one value, and
  the reference gives several rows no value; no guarantee of a verified run
  rests on an engine raising (D70), so the subquery must provably have at
  most one row (`atMostOneRow`). With none, the value is `NULL`.
* `x IN (SELECT y …)`: `TRUE` if some `y = x`; otherwise `NULL` if `x` is
  `NULL` (and there are `y`s) or some `y` is, else `FALSE`. A left join with
  the distinct non-`NULL` `y`s finds the match (at most one per row), and a
  cross join with `COUNT(*)` and `COUNT(y)` (one row) says the rest.
* `EXISTS (…)`: a cross join with its `COUNT(*)` (one row), compared with 0. -/
def liftSubquery (fns : List (Nat × String)) (parse : Json → P Rel) (inp : Rel) (sq : Json) :
    P Rel := do
  let cols := inp.kinds (← get)
  let n := cols.length
  let oneColumn (what : String) (q : Rel) : P Unit := do
    if (q.kinds (← get)).length != 1 then throw s!"{what} must return one column"
  let count (e : Expr) : Measure := { fn := .count, arg := e }
  match ← oneof "subquery" sq ["scalar", "inPredicate", "setPredicate"] with
  | ("scalar", s) =>
    let q ← parse (← field s "input")
    oneColumn "a scalar subquery" q
    if !atMostOneRow (← get) q then
      throw "a scalar subquery must have at most one row (the engines raise on more), \
        and the checker cannot prove it (it can for an aggregate without groups, or LIMIT 1)"
    return .join inp q .left (.lit (.bool true))
  | ("inPredicate", ip) =>
    let [nj] ← arrD ip "needles" | throw "IN with several needles is not supported"
    let tables ← get
    let x ← (inp.columns tables).readExpr fun ks => parseExpr fns ks (inp.bits tables) nj
    let hay ← parse (← field ip "haystack")
    oneColumn "an IN subquery" hay
    let ys := Rel.distinct (.filter hay (.un .not (.un .isNull (.field 0))))
    let counts := Rel.aggregate hay [] [count (.lit (.int 1)), count (.field 0)]
    let both := Rel.cross (.join inp ys .left (.bin .eq x (.field n))) counts
    let (y, c, cy) := (Expr.field n, Expr.field (n + 1), Expr.field (n + 2))
    let (none_, unknown) := (Expr.bin .eq c (.lit (.int 0)), Expr.bin .or (.un .isNull x) (.bin .lt cy c))
    -- As the parser reads this `CASE` back from a written plan (`eagerly`, #238).
    let value := Expr.ifThen (eagerly (.un .not (.un .isNull y)) [none_, unknown]) (.lit (.bool true))
      (.ifThen none_ (.lit (.bool false)) (.ifThen unknown (.lit .null) (.lit (.bool false))))
    return .emit (.project both [value]) (List.range n ++ [n + 3])
  | (_, sp) =>
    if field? sp "predicateOp" != some (.str "PREDICATE_OP_EXISTS") then
      throw "only EXISTS set predicates are supported"
    let q ← parse (← field sp "tuples")
    let exists_ := Expr.bin .lt (.lit (.int 0)) (.field n)
    return .emit (.project (.cross inp (.aggregate q [] [count (.lit (.int 1))])) [exists_])
      (List.range n ++ [n + 1])

/-- Parse the expressions `es` over `inp`, lifting their subqueries
(`liftSubquery`): the lifted input, and the expressions over it. -/
def parseLifted (fns : List (Nat × String)) (parse : Json → P Rel) (inp : Rel) (es : List Json) :
    P (Rel × List Expr) := do
  let n := (inp.kinds (← get)).length
  let lifted ← (es.flatMap (nodesIn "subquery")).foldlM (liftSubquery fns parse) inp
  let (rewritten, _) := (es.mapM (replaceNodes "subquery" (fieldJson ∘ (n + ·)))).run 0
  let tables ← get
  let over := lifted.columns tables
  let bits := lifted.bits tables
  return (lifted, ← rewritten.mapM fun e => over.readExpr fun ks => parseExpr fns ks bits e)

/-- A type of kind `k`, as `typeKind` reads it back; `{}` for others. -/
def kindSchemaType : Kind → Json
  | .float => Json.mkObj [("fp64", Json.mkObj [])]
  | .time => Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6)])]
  | .date => Json.mkObj [("date", Json.mkObj [])]
  | .tod => Json.mkObj [("precisionTime", Json.mkObj [("precision", 6)])]
  | .str => Json.mkObj [("string", Json.mkObj [])]
  | .bool => Json.mkObj [("bool", Json.mkObj [])]
  | .int => Json.mkObj [("i64", Json.mkObj [])]
  | .dec p s => Json.mkObj [("decimal", Json.mkObj [("precision", p), ("scale", s)])]
  | .timeNs => Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])]
  | .timeTz => Json.mkObj [("precisionTimestampTz", Json.mkObj [("precision", 6)])]
  | .timeTzNs => Json.mkObj [("precisionTimestampTz", Json.mkObj [("precision", 9)])]
  | .list k => Json.mkObj [("list", Json.mkObj [("type", kindSchemaType k)])]
  | .struct ks => Json.mkObj [("struct", Json.mkObj [
      ("types", Json.arr (ks.attach.map fun ⟨k, _⟩ => kindSchemaType k).toArray)])]
  | .other | .opaque => Json.mkObj []

#guard [Kind.float, .time, .date, .tod, .str, .bool, .int, .dec 27 2, .dec 38 0, .timeNs, .timeTz,
    .timeTzNs, .list .str, .list (.list (.dec 9 2)), .struct [.int, .list .date]].all fun k =>
  typeKind (kindSchemaType k) == k

/-- Tables of these types over one list of rows, each in the plan after those before it: the
column counts, and the kinds found for each at the end. -/
private def apartKinds (rows : Relation) (types : List Kind) :
    List Nat × List (List Kind) :=
  let (tables, keys) := types.foldl (init := (([] : Tables), ([] : List (String × Nat)))) fun (ts, ks) k =>
    let schema := Json.mkObj [("names", Json.arr #["x"]), ("struct", Json.mkObj [("types", Json.arr #[kindSchemaType k])])]
    let (_, key, width, schema) := valuesApart ts 1 rows schema
    ((key, width, schema) :: ts, ks ++ [(key, width)])
  (keys.map (·.2), keys.map fun (key, _) => ((tables.lookup key).elim [] (schemaKinds ·.2)).take 1)

-- Each keeps its own type, also where the rows are NULLs or none, and equal types share an entry.
#guard [[], [[.null]], [[.ts 0]]].all fun rows =>
  apartKinds rows [.time, .timeTz, .time, .dec 9 2, .dec 18 2, .timeTz] ==
    ([1, 2, 1, 3, 4, 2], [[.time], [.timeTz], [.time], [.dec 9 2], [.dec 18 2], [.timeTz]])

/-- A `DECIMAL(9, 2)` column `m` in a union with a column of `NULL`s, which says nothing of the
other's kind and leaves its precision: a `NULL` without a type, and `SUM(NULL)`, an integer. -/
def nullUnions : List Rel :=
  let m := Rel.read "m"
  let nulls := [Rel.emit (.project m [.lit .null]) [1],
    .aggregate m [] [⟨.sum, .lit .null, false, none, []⟩]]
  nulls.flatMap fun n => [.unionAll m n, .unionAll n m]

/-- The type of `m` in `nullUnions`. -/
def nullUnionsSchema : Json :=
  Json.mkObj [("struct", Json.mkObj [("types", Json.arr #[kindSchemaType (.dec 9 2)])])]

#guard letI := Boxes.Ambient.none
  nullUnions.all fun r => r.kinds [("m", 1, nullUnionsSchema)] == [.dec 9 2]

-- **Beside an untyped NULL column, a value's kind is its own** (#7112, ruling 695). `u` is such a
-- column, stated as an integer, and `x` has the kind `k`. `coalesce(u, x)` and `max` of it have
-- `k` in every step above, also an unknown `k`. Alone, or in arithmetic that gives NULL, `u` keeps
-- its stated kind.
#guard letI := Boxes.Ambient.none
  let null : Expr := .lit .null
  let schema (k : Kind) := Json.mkObj [("struct", Json.mkObj [("types", Json.arr #[kindSchemaType k])])]
  let tables (k : Kind) : Tables := [("t", 1, schema k), (projectKey [null], 1, schema .int)]
  let (x, u) : Expr × Expr := (.field 0, .field 1)
  let either : Expr := .ifThen (.un .isNull u) x u
  let t : Rel := .project (.read "t") [null]
  let last (k : Kind) (r : Rel) := (r.kinds (tables k)).getLast?
  [Kind.float, .bool, .str, .date, .tod, .list .int, .dec 9 2, .other].all fun k =>
    last k (.project (.filter t (.un .isNull x)) [either]) == some k &&
      last k (.project (.project t [either]) [.field 2]) == some k &&
      last k (.aggregate t [] [{ fn := .max, arg := either }]) == some k &&
      last k (.unionAll (.emit t [1]) (.emit t [0])) == some k &&
      [u, .bin .add u (.lit (.int 1)), .ifThen (.un .isNull x) u null].all fun e =>
        last k (.project t [e]) == some .int

-- A reading at the stated kind stands only where that kind decides nothing: a cast of `u` itself
-- does, and one dropped from `coalesce(u, x)` doesn't.
#guard letI := Boxes.Ambient.none
  let (x, u) : Expr × Expr := (.field 0, .field 1)
  let c (k : Kind) : Columns Kind := .of [k, .int] [false, true]
  let read (k : Kind) (e : Expr) := (c k).readExpr fun ks =>
    if e.kind ks == .int then .ok e else .error "a cast that is kept"
  (read .other u).isOk && (read .int (.ifThen (.un .isNull u) x u)).isOk &&
    [Kind.other, .float, .list .int].all fun k => !(read k (.ifThen (.un .isNull u) x u)).isOk

/-- The integer width the source plan declares for an expression where
`Expr.colBits` cannot see it: a literal's tag, a cast's target, and for a
`CASE` the widest of its branches' (a `NULL` branch says nothing); `none` where
a branch is anything else (#1968). -/
partial def declaredIntBits? (j : Json) : Option Nat :=
  if let some l := field? j "literal" then
    if (field? l "null").isSome then some 0 else intTagBits? l
  else if let some c := field? j "cast" then intTagBits? ((field? c "type").getD .null)
  else if let some js := caseBranches? j then do
    let n := (← js.mapM declaredIntBits?).foldl max 0
    if n == 0 then none else some n
  else none

/-- Is the literal a `NULL`, or a list that begins with one? -/
partial def isOpenLit (l : Json) : Bool :=
  (field? l "null").isSome ||
    match (field? l "list").bind (field? · "values") with
    | some vs => (vs.getArr?.toOption.getD #[])[0]?.any isOpenLit
    | none => false

/-- The types that the reference segments `seg` read out of a value of type `ty`, as `segmentKind`.
A literal stands for its type, by its tag, and a list literal for those of its elements. -/
partial def segmentTypes? (seg ty : Json) : Option (List Json) := do
  let (tys, child) ← match field? seg "structField", field? seg "listElement" with
    | some sf, _ => do
      let ts ← ((← field? (← field? ty "struct") "types").getArr?).toOption
      pure ([← ts[(natD sf "field").toOption.getD 0]?], field? sf "child")
    | none, some le => do
      let l ← field? ty "list"
      let tys ← match field? l "type", field? l "values" with
        | some t, _ => some [t]
        | none, some vs => some <| (vs.getArr?.toOption.getD #[]).toList.map fun v =>
            (field? v "null").getD v
        | none, none => none
      pure (tys, field? le "child")
    | none, none => none
  match child with
  | some c => return (← tys.mapM (segmentTypes? c)).flatten
  | none => some tys

/-- The types that the plan states for `j` where it's an `isOpenLit`, else none: those
of a `NULL`, of a `CASE` of them, and of what is read out of one or out of a list that begins with
one (`(NULL::INTEGER[])[1]`, `[NULL, 7][2]`, #6591). -/
partial def openTypes? (j : Json) : Option (List Json) :=
  if let some js := caseBranches? j then return (← js.mapM openTypes?).flatten
  else if let some s := field? j "selection" then do
    let seg ← field? s "directReference"
    return (← (← openTypes? (← field? s "expression")).mapM (segmentTypes? seg)).flatten
  else do
    let l ← field? j "literal"
    if isOpenLit l then some [(field? l "null").getD l] else none

/-- The integer width of a column whose value has no type: a `NULL`'s type states it
(ruling 556), and a `CASE` of `NULL`s has the widest of theirs (#6128). -/
def nullBits? (j : Json) : Option Nat := do
  return (← (← openTypes? j).mapM intTagBits?).foldl max 0

/-- Is the integer `e`, parsed from `j` over columns of the widths `bits`, a cast to `BIGINT`
that only `j` shows? It parses to its operand, which is narrower here. -/
def isWideCast (bits : List Nat) (j : Json) (e : Expr) : Bool :=
  (field? j "cast").isSome && declaredIntBits? j == some 64 &&
    min (e.outBits bits) (e.colBits (.pure []) bits) < 64

/-- The integer width that the source plan states for `j`. -/
def statedBits (j : Json) : Option Nat :=
  (nullBits? j).or ((declaredIntBits? j).filter (· != 0))

/-- The expressions of a projection, each with its source. Projections of the same expressions share
the entry of their widths (`projectBitsKey`), so where another has these at an integer width that
the plan doesn't state here, columns of `NULL`s follow until none has (`paddedProject`, #7082). -/
def widthsApart (tables : Tables) (bound : List (Json × Expr)) : List (Json × Expr) :=
  let pad := Json.mkObj [("literal", Json.mkObj [("null", Json.mkObj [("i64", Json.mkObj [])])])]
  padApart tables (fun k => bound ++ List.replicate k (pad, .lit .null)) fun bound =>
    let es := bound.unzip.2
    let types := (tables.lookup (projectBitsKey es)).elim [] (columnTypes ·.2)
    let kinds := declaredProjectKinds tables es
    !(types.zip bound).zipIdx.any fun ((ty, j, e), i) =>
      -- The entry leaves out the 64 bits of an integer `NULL`.
      let was := (intTagBits? ty).or (if e == .lit .null && kinds[i]? == some .int then some 64 else none)
      match was, statedBits j with
      | some was, some now => was != now
      | _, _ => false

/-- Record the widths a projection's source plan declares where `Expr.colBits`
gives another (`projectBitsKey`): a `TINYINT` constant is 8 bits, a `FLOAT` one 32
(#6122), and a `CASE` of `BIGINT` literals 64, where the literals alone say
nothing (#1934, #1968). Projections with the same
expressions share an entry, which has the widest integer of them: a `BIGINT` read as an
`INTEGER` overflows too soon, and an `INTEGER` read as a `BIGINT` has its value (#5988,
#6186). So a `BIGINT` constant is recorded too where the plan has a narrower one
(`narrowMark`), which may follow with the same value. A `FLOAT` stays one beside a `DOUBLE`
of the same constant, whose value alone doesn't tell them apart; a `NULL` has no value to
round, so another type beside it leaves none, and its entry is kept where it states the
default too: a later `NULL`'s type would be taken for its own. A `FLOAT` column's
expression needs no entry, and an integer's of the same form would lose its width to one
(`CASE WHEN k THEN f END`). -/
def recordDeclaredBits (fns : List (Nat × String)) (bits : List Nat) (ejs : List Json)
    (es : List Expr) : P Unit := do
  let key := projectBitsKey es
  let prev := ((← get).lookup key).map fun (_, s) => columnTypes s
  let floats := Thunk.pure (bits.map fun _ => Kind.float)
  let widths : List (Expr × Bool × Option Nat × Nat) := (ejs.zip es).map fun (j, e) =>
    (e, statesFloat fns j && !e.isDouble floats bits && e.colBits floats bits != 32,
      statedBits j,
      min 64 (e.colBits (.pure []) bits))
  -- The width to record, unless `colBits` gives it for every projection of these expressions.
  let narrow := fns.contains narrowMark
  let own (e : Expr) (d : Option Nat) (b : Nat) : Option Nat :=
    d.filter fun n => n != b || narrow && (e matches .lit (.int _)) && n == 64
  if prev.isNone && !es.contains (.lit .null) &&
    widths.all (fun (e, single, d, b) => !single && (own e d b).isNone) then return
  let none' := Json.mkObj []
  let types := widths.zipIdx.map fun ((e, single, d, b), i) =>
    let old := prev.map fun ts => (ts[i]?).getD none'
    let was := old.any isSingle
    if single || was then
      if e == .lit .null && old.isSome && single != was then none'
      else Json.mkObj [("fp32", none')]
    else
      let n := ((old.bind intTagBits?).map (max · (d.getD b))).or
        (if e == .lit .null && old.isSome then none else own e d b)
      n.elim none' fun n => Json.mkObj [(intTagFor n, none')]
  modify ((key, es.length, Json.mkObj [("struct", Json.mkObj [
    ("types", Json.arr types.toArray)])]) :: ·)

/-- The input and the keys of a grouping by `keys`, each with its source, over the `n` columns of
`inp`: a cast to `BIGINT` (`isWideCast`) is computed in a projection below, which records its
width as any projection's (#6519). -/
def wideKeys (fns : List (Nat × String)) (inp : Rel) (n : Nat) (bits : List Nat)
    (keys : List (Json × Expr)) : P (Rel × List Expr) := do
  let wide := keys.filter fun (j, e) => isWideCast bits j e
  if wide.isEmpty then return (inp, keys.map (·.2))
  let (ejs, es) := wide.unzip
  recordDeclaredBits fns bits ejs es
  let (_, gs) := keys.foldl (init := (n, [])) fun (i, gs) (j, e) =>
    if isWideCast bits j e then (i + 1, gs ++ [.field i]) else (i, gs ++ [e])
  return (.project inp es, gs)

-- `CAST($0 AS BIGINT)` of an `INTEGER` beside `$0` is a `BIGINT` in either order, and so is a
-- `BIGINT` constant beside a `TINYINT` one. A double keeps its own width.
#guard letI := Boxes.Ambient.none
  let column := Json.mkObj [("selection", Json.mkObj [])]
  let wide := Json.mkObj [("cast", Json.mkObj
    [("type", Json.mkObj [("i64", Json.mkObj [])]), ("input", column)])]
  let bits (e : Expr) (ps : List (Nat × Json)) (k : Kind) (own : Nat) : Option (List Nat) :=
    match (ps.forM fun (w, j) => recordDeclaredBits [narrowMark] [w] [j] [e] : P Unit).run [] with
    | .ok (_, tables) => some (declaredProjectBits tables Expr.colBits (.pure [k]) [own] [e])
    | .error _ => none
  let a : Expr := .field 0
  let lit (t : String) := Json.mkObj [("literal", Json.mkObj [(t, Json.num 1)])]
  let cast := (32, wide)
  bits a [cast, (64, column)] .int 32 == some [64] &&
    bits a [cast, (32, column)] .int 32 == some [64] &&
    [[(64, lit "i8")], [(64, lit "i8"), (64, lit "i8")]].all
      (bits (.lit (.int 1)) · .int 64 == some [8]) &&
    [[(64, lit "i8"), (64, lit "i64")], [(64, lit "i64"), (64, lit "i8")]].all
      (bits (.lit (.int 1)) · .int 64 == some [64]) &&
    bits (.bin .imod a a) [cast, (64, column)] .int 32 == some [64] &&
    [32, untracked].all fun w =>
      bits a [cast, (w, column)] .float w == some [w] &&
        bits a [(w, column), cast] .float w == some [w] &&
        bits a [(w, column), cast] .int 32 == some [64]

-- Of the keys `$0` and `CAST($0 AS BIGINT)` of an `INTEGER`, the second is a column of its own
-- with 64 bits. Of a `BIGINT`, both stay as they are.
#guard letI := Boxes.Ambient.none
  let column := Json.mkObj [("selection", Json.mkObj [])]
  let wide := Json.mkObj [("cast", Json.mkObj
    [("type", Json.mkObj [("i64", Json.mkObj [])]), ("input", column)])]
  let a : Expr := .field 0
  let keys (w : Nat) := match (wideKeys [] (.read "t") 1 [w] [(column, a), (wide, a)]).run [] with
    | .ok ((r, gs), tables) =>
      some (r, gs, declaredProjectBits tables Expr.colBits (.pure [.int]) [w] [a])
    | .error _ => none
  keys 32 == some (.project (.read "t") [a], [a, .field 1], [64]) &&
    keys 64 == some (.read "t", [a, a], [64])

-- `CASE WHEN k THEN f END` of a `FLOAT`, whose `ELSE` the SQL lift writes as `NULL::fp32`, takes
-- no width from `CAST(CASE WHEN k THEN s END AS BIGINT)` of a `SMALLINT` after it.
#guard letI := Boxes.Ambient.none
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let typedNull (t : String) := o "literal" (o "null" (o t (Json.mkObj [])))
  let case_ (t : String) := o "ifThen" (Json.mkObj
    [("ifs", Json.arr #[o "then" (o "selection" (Json.mkObj []))]), ("else", typedNull t)])
  let wide := o "cast" (Json.mkObj [("type", o "i64" (Json.mkObj [])), ("input", case_ "i16")])
  let e : Expr := .ifThen (.field 0) (.field 1) (.lit .null)
  match (do recordDeclaredBits [] [64, 32] [case_ "fp32"] [e]
            recordDeclaredBits [] [64, 16] [wide] [e] : P Unit).run [] with
  | .ok (_, tables) =>
    let bits (k : Kind) (w : Nat) :=
      declaredProjectBits tables Expr.colBits (.pure [.bool, k]) [64, w] [e]
    bits .int 16 == [64] && bits .float 32 == [32]
  | .error _ => false

-- A `FLOAT` constant is one beside a `DOUBLE` of its value in either order, and says nothing of
-- a `DOUBLE` column's or an integer's expression (#6122).
#guard letI := Boxes.Ambient.none
  let o (k : String) (v : Json) := Json.mkObj [(k, v)]
  let lit (t : String) := o "literal" (o t (Json.num 1))
  let typedNull (t : String) := o "literal" (o "null" (o t (Json.mkObj [])))
  let greatest (a : Json) := o "scalarFunction" (Json.mkObj [("functionReference", 7),
    ("arguments", Json.arr #[o "value" (o "selection" (Json.mkObj [])), o "value" a])])
  let bits (e : Expr) (js : List Json) (ks : List Kind) (own : List Nat) : Option (List Nat) :=
    match (js.forM fun j => recordDeclaredBits [(7, "greatest")] own [j] [e] : P Unit).run [] with
    | .ok (_, tables) => some (declaredProjectBits tables Expr.colBits (.pure ks) own [e])
    | .error _ => none
  let one : Expr := .lit (.float 0)
  let most : Expr := .bin .greatest (.field 0) one
  [[lit "fp32"], [lit "fp32", lit "fp64"], [lit "fp64", lit "fp32"]].all
      (bits one · [] [] == some [32]) &&
    bits one [lit "fp64"] [] [] == some [64] &&
    bits (.lit .null) [typedNull "fp32"] [] [] == some [32] &&
    bits (.lit .null) [typedNull "i32"] [] [] == some [32] &&
    bits (.lit .null) [typedNull "fp64"] [] [] == some [64] &&
    ["fp32", "i32"].all (fun t => ["i64", "fp64"].all fun u =>
      [[typedNull t, typedNull u], [typedNull u, typedNull t]].all
        (bits (.lit .null) · [] [] == some [64])) &&
    bits most [greatest (lit "fp32")] [.float] [element] == some [32] &&
    bits most [greatest (lit "fp32")] [.float] [64] == some [64]

/-- Record `kinds`, `.other` where nothing is declared, for a projection of `es`
(`projectKey`). Projections with the same expressions share an entry; where
their kinds differ, `Expr.kind` holds. One that declares nothing is recorded too
where it has a bare `NULL`: another's kinds would be taken for its own (#5398). -/
def recordKinds (es : List Expr) (kinds : List Kind) : P Unit := do
  let key := projectKey es
  let prev := (← get).lookup key
  if prev.isNone && kinds.all (· == .other) && !es.contains (.lit .null) then return
  let kinds := match prev with
    | some (_, s) =>
      let pk := schemaKinds s
      kinds.zipIdx.map fun ((k : Kind), (i : Nat)) => if pk[i]? == some k then k else Kind.other
    | none => kinds
  modify ((key, es.length, Json.mkObj [("struct", Json.mkObj [
    ("types", Json.arr (kinds.map kindSchemaType).toArray)])]) :: ·)

/-- Is the value a column with a type, or a `CASE` that may give one? -/
def _root_.Substrait.Expr.valueColumn (cols : List Kind) : Expr → Bool
  | .field i => cols.getD i .other != .other
  | .ifThen _ t e => t.valueColumn cols || e.valueColumn cols
  | _ => false

/-- Does a column that a `CASE` may give have a type? It decides the `CASE`'s, and a
typed `NULL` beside it doesn't widen it (ruling 556, #5625). -/
def _root_.Substrait.Expr.columnBranch (cols : List Kind) : Expr → Bool
  | .field _ => false
  | e => e.valueColumn cols

/-- Record the kinds a projection's source plan declares (`recordKinds`)
where `Expr.kind` gives an integer or nothing: a projected `0.0`, timestamp
or typed `NULL` (#96). A `NULL` keeps any type: engines otherwise read it as
untyped (`CAST(NULL AS BIGINT)` under `DISTINCT`, a list #6370), and the writer
pads a set's input with a decimal one (a full outer join's branch, #1904). -/
def recordDeclaredKinds (fns : List (Nat × String)) (cols : List Kind) (ejs : List Json)
    (es : List Expr) : P Unit := do
  recordKinds es <| (ejs.zip es).map fun (j, e) =>
    let k := declaredKind fns j
    if e.columnBranch cols then Kind.other
    else match e.kind cols with
      | .other => k
      | .int => if [Kind.float, .time, .date, .tod, .str, .bool].contains k then k else .other
      -- A list of `NULL`s alone (#6591).
      | k' => if k'.isOpen && !k.isOpen then k else .other

-- Integer `NULL`s and constants of other widths stand apart, in every order; equal widths share an
-- entry, and so does a `NULL` of another kind.
#guard letI := Boxes.Ambient.none
  let null (t : String) := Json.mkObj [("literal", Json.mkObj [("null", Json.mkObj [(t, Json.mkObj [])])])]
  let one (t : String) := Json.mkObj [("literal", Json.mkObj [(t, Json.num 1)])]
  let columns (e : Expr) (js : List Json) : Option (List Nat) :=
    match (js.mapM fun j => do
      let (ejs, es) := (widthsApart (← get) [(j, e)]).unzip
      recordKinds es (ejs.map (declaredKind [])); recordDeclaredBits [narrowMark] [] ejs es
      pure es.length : P (List Nat)).run [] with
    | .ok (ns, _) => some ns
    | .error _ => none
  columns (.lit .null) (["i16", "i64", "i32", "i16"].map null) == some [1, 2, 3, 1] &&
    columns (.lit .null) (["i64", "i16", "i64"].map null) == some [1, 2, 1] &&
    columns (.lit .null) (["date", "i16"].map null) == some [1, 1] &&
    columns (.lit (.int 1)) (["i64", "i16", "i32", "i64"].map one) == some [1, 2, 3, 1]

/-- How many of its first arguments a call of an aggregate or window function reads as values
whose type its result shows: none of a count's or of `ntile`'s. The others must stay constants,
such as an offset, a default, a separator or a fraction. -/
def typedArity (fns : List (Nat × String)) (call : Json) : Nat :=
  let name := (fns.lookup ((natD call "functionReference").toOption.getD 0)).elim "" baseName
  if ["count", "ntile"].contains name then 0
  else if ["arg_min", "arg_max", "covar_samp", "covar_pop", "corr"].contains name then 2 else 1

/-- `f` on each value that the call reads (`typedArity`). -/
def mapArgs (fns : List (Nat × String)) (f : Json → Json) (call : Json) : Json :=
  match field? call "arguments" with
  | some (.arr args) => call.setObjVal! "arguments" (.arr (args.mapIdx fun i a =>
      match field? a "value" with
      | some v => if i < typedArity fns call then a.setObjVal! "value" (f v) else a
      | none => a))
  | _ => call

/-- The values that the calls read (`typedArity`). -/
def typedArgs (fns : List (Nat × String)) (calls : List Json) : List Json :=
  calls.flatMap fun call =>
    (((arrD call "arguments").toOption.getD []).take (typedArity fns call)).filterMap
      (field? · "value")

/-- Is the kind a struct's, or a list's of them at any depth? -/
def _root_.Substrait.Kind.holdsStruct : Kind → Bool
  | .struct _ => true
  | .list k => k.holdsStruct
  | _ => false

/-- The expression of `j` over the columns `over`, where only `j` states its type: a `NULL`, or
what is read out of a list of them (#6709). A struct's stays where it is: the SQL writer has no
form for a column of it. -/
def typedNull? (fns : List (Nat × String)) (over : Columns Kind) (bits : List Nat) (j : Json) :
    Option Expr :=
  let k := declaredKind fns j
  if k.isOpen || k.holdsStruct then none else
  match over.readExpr fun ks => parseExpr fns ks bits j with
  | .ok e => if (over.kind e).isOpen then some e else none
  | .error _ => none

/-- `j` with `DOUBLE` for every `FLOAT` type. -/
partial def floatsAsDoubles : Json → Json
  | .obj kvs => Json.mkObj (kvs.toList.map fun (k, v) =>
      (if k == "fp32" then "fp64" else k, floatsAsDoubles v))
  | .arr vs => .arr (vs.map floatsAsDoubles)
  | j => j

/-- The call with `NULL::DOUBLE` for a `NULL::FLOAT` whose width its result would depend on
(`floatFreeAggs`): it is `NULL` at either, and a `FLOAT`'s is refused. -/
def widenNulls (fns : List (Nat × String)) (over : Columns Kind) (bits : List Nat) (call : Json) :
    Json :=
  let name := (fns.lookup ((natD call "functionReference").toOption.getD 0)).elim "" baseName
  if (floatFreeAggs ++ ["lag", "lead", "first_value", "last_value", "nth_value"]).contains name then
    call
  else mapArgs fns (fun j => if (typedNull? fns over bits j).isSome then floatsAsDoubles j else j) call

/-- The input of an aggregate or a window with a column for each typed `NULL` among `js`, its keys
and arguments, and the reference that takes its place. A projection records its expressions'
types (`recordDeclaredKinds`), which a key or an argument has no place for (#6709). Projections of
the same expressions share that record, and every `NULL` is the same expression, so the first
column is repeated until no projection of other types has these. -/
def bindNulls (fns : List (Nat × String)) (inp : Rel) (js : List Json) :
    P (Rel × (Json → Json)) := do
  let over := inp.columns (← get)
  let bits := inp.bits (← get)
  let bound := js.eraseDups.filterMap fun j => (typedNull? fns over bits j).map (j, ·)
  if bound.isEmpty then return (inp, id)
  let tables ← get
  let record (bound : List (Json × Expr)) : P Unit := do
    recordDeclaredKinds fns over.kinds bound.unzip.1 bound.unzip.2
    recordDeclaredBits fns bits bound.unzip.1 bound.unzip.2
  let apart (bound : List (Json × Expr)) : Bool :=
    [projectKey bound.unzip.2, projectBitsKey bound.unzip.2].all fun key =>
      match tables.lookup key, (record bound).run (tables.filter (·.1 != key)) with
      | none, _ => true
      | some old, .ok (_, new) => new.lookup key == some old
      | _, .error _ => false
  let bound := padApart tables (fun k => bound ++ (List.replicate k (bound.take 1)).flatten) apart
  record bound
  let (ejs, es) := bound.unzip
  return (.project inp es, fun j => match ejs.idxOf? j with
    | some i => fieldJson (over.kinds.length + i)
    | none => j)

/-! ### Guarded columns beyond the cap (D50-d, #1719)

The frontends write `AND` and `OR` as `sverify_and` and `sverify_or` at every
depth. The parser lifts the top `liftLevels` levels of a nest with the chain
(`Expr.andLift`). Deeper, a filter's condition is bound (`Rel.guardedFilter`,
whose plan has the lift's rows and raises, `Rel.guardedFilter_eval` and
`Rel.guardedFilter_raises`), and anywhere else the connectives below the cap are
read eagerly, as before D50-d (`capChains`). -/

/-- How many levels of nested `AND` and `OR` the chain lifts (ruling 183, O2). -/
def liftLevels : Nat := 3

/-- `sverify_and` (`true`) or `sverify_or` with its operands. -/
def chainCall? (fns : List (Nat × String)) (j : Json) : Option (Bool × List Json) := do
  let f ← field? j "scalarFunction"
  let anchor ← (natD f "functionReference").toOption
  let name ← fns.lookup anchor
  let isAnd ← match baseName name with
    | "sverify_and" => some true
    | "sverify_or" => some false
    | _ => none
  let args ← (arrD f "arguments").toOption
  let vs ← args.mapM fun a => field? a "value"
  return (isAnd, vs)

/-- The deepest nest of lifted connectives in `j`. -/
partial def liftDepth (fns : List (Nat × String)) (j : Json) : Nat :=
  match chainCall? fns j with
  | some (_, args) => 1 + args.foldl (fun m a => max m (liftDepth fns a)) 0
  | none => match j with
    | .obj kvs => kvs.toList.foldl (fun m (_, v) => max m (liftDepth fns v)) 0
    | .arr a => a.foldl (fun m v => max m (liftDepth fns v)) 0
    | _ => 0

/-- `j` with each outermost chain replaced by a reference to column `base + k`,
`k` the chain's index in the state. A lambda's body and a subquery keep theirs. -/
partial def extractChains (fns : List (Nat × String)) (base : Nat) (j : Json) :
    StateM (Array (Bool × List Json)) Json := do
  match chainCall? fns j with
  | some c =>
    let k := (← get).size
    modify (·.push c)
    return fieldJson (base + k)
  | none => match j with
    | .obj kvs =>
      if (field? j "lambda").isSome || (field? j "subquery").isSome then return j
      return Json.mkObj (← kvs.toList.mapM fun (k, v) => do return (k, ← extractChains fns base v))
    | .arr a => return .arr (← a.mapM (extractChains fns base))
    | _ => return j

/-- A condition with its chains kept apart (`LExpr`): the body reads chain `k`
at column `cols.length + k`, a boolean, and each operand is parsed as the
parser parses it in place. -/
partial def toLExpr (fns : List (Nat × String)) (cols : List Kind) (bits : List Nat) (j : Json) :
    J LExpr := do
  let (body, cs) := (extractChains fns cols.length j).run #[]
  let body ← parseExpr fns (cols ++ cs.toList.map fun _ => .bool) (bits ++ cs.toList.map fun _ => 64) body
  let chains ← cs.toList.mapM fun (isAnd, ops) => do
    return LChain.mk isAnd (← ops.mapM (toLExpr fns cols bits))
  return .mk body chains

/-- `j` with every chain at `liftLevels` or more lifted ones above it written as
the eager `and` (`andA`) or `or` (`orA`), the frontends' reading before D50-d. -/
partial def capChains (fns : List (Nat × String)) (andA orA : Nat) (level : Nat) (j : Json) : Json :=
  match chainCall? fns j with
  | some (isAnd, args) =>
    let args := args.map (capChains fns andA orA (level + 1))
    let anchor := if level ≥ liftLevels then (if isAnd then andA else orA)
      else ((field? j "scalarFunction").bind fun f => (natD f "functionReference").toOption).getD 0
    let f := (field? j "scalarFunction").getD (Json.mkObj [])
    Json.mkObj [("scalarFunction", f.setObjVal! "functionReference" (Lean.toJson anchor)
      |>.setObjVal! "arguments" (Json.arr (args.map fun a => Json.mkObj [("value", a)]).toArray))]
  | none => match j with
    | .obj kvs => Json.mkObj (kvs.toList.map fun (k, v) => (k, capChains fns andA orA level v))
    | .arr a => .arr (a.map (capChains fns andA orA level))
    | _ => j

/-- A filter's condition the binder takes: deeper than the cap, with no subquery. -/
def bindsCondition (fns : List (Nat × String)) (cond : Json) : Bool :=
  liftLevels < liftDepth fns cond && (nodesIn "subquery" cond).isEmpty

/-- A projection's expressions the binder takes: one deeper than the cap, and no
subquery or window function. -/
def bindsProject (fns : List (Nat × String)) (ejs : List Json) : Bool :=
  ejs.any (fun e => liftLevels < liftDepth fns e) &&
    (ejs.flatMap (nodesIn "subquery")).isEmpty && (ejs.flatMap (nodesIn "windowFunction")).isEmpty

/-- The plan with every chain beyond the cap read eagerly (`capChains`), but in
the filter conditions and projections the binder takes. -/
partial def capPlan (fns : List (Nat × String)) (andA orA : Nat) (j : Json) : Json :=
  match j with
  | .obj kvs =>
    -- A projection the binder takes keeps its expressions; its input is capped.
    let keep : Option String := (field? j "project").bind fun pj =>
      match (field? pj "expressions").bind (·.getArr?.toOption) with
      | some ejs => if bindsProject fns ejs.toList then some "project" else none
      | none => none
    if let some key := keep then
      let pj := (field? j key).getD (Json.mkObj [])
      let pj' := Json.mkObj ((match pj with | .obj m => m.toList | _ => []).map fun (k, v) =>
        (k, if k == "expressions" then v else capPlan fns andA orA v))
      Json.mkObj (kvs.toList.map fun (k, v) => (k, if k == key then pj' else capPlan fns andA orA v))
    else
    match field? j "filter" with
    | some f =>
      match field? f "condition" with
      | some c =>
        if bindsCondition fns c then
          let f' := Json.mkObj (((match f with | .obj m => m.toList | _ => []).map fun (k, v) =>
            (k, if k == "condition" then v else capPlan fns andA orA v)))
          Json.mkObj (kvs.toList.map fun (k, v) => (k, if k == "filter" then f' else capPlan fns andA orA v))
        else Json.mkObj (kvs.toList.map fun (k, v) => (k, capPlan fns andA orA v))
      | none => Json.mkObj (kvs.toList.map fun (k, v) => (k, capPlan fns andA orA v))
    | none =>
      if (chainCall? fns j).isSome then capChains fns andA orA 0 j
      else Json.mkObj (kvs.toList.map fun (k, v) => (k, capPlan fns andA orA v))
  | .arr a => .arr (a.map (capPlan fns andA orA))
  | _ => j

/-- The conjuncts of a condition, splitting top-level `and` calls. -/
partial def conjuncts (fns : List (Nat × String)) (j : Json) : J (List Json) := do
  if let some f := field? j "scalarFunction" then
    if (fns.lookup (← natD f "functionReference")).map baseName == some "and" then
      let args ← (← arrD f "arguments").mapM fun a => field a "value"
      return (← args.mapM (conjuncts fns)).flatten
  return [j]

partial def parseRel (fns : List (Nat × String)) (j : Json) : P Rel := do
  let (kind, r) ← oneof "relation" j
    ["read", "filter", "project", "cross", "join", "fetch", "set", "sort", "aggregate",
      "extensionSingle"]
  checkRelFields kind r
  let input := fun (k : String) => do parseRel fns (← field r k)
  let core ← match kind with
    | "read" => parseRead fns r
    | "filter" =>
      let inp ← input "input"
      let over := inp.columns (← get)
      let cols := over.kinds
      let bits := inp.bits (← get)
      -- Beyond the cap, the chains are bound below the filter (D50-d).
      let cond ← field r "condition"
      let checked (f : Rel) : P Rel := do
        match f with
        | .filter s c | .emit (.filter s c) _ => checkCondition "filter" (s.columns (← get)) c
        | _ => pure ()
        pure f
      if bindsCondition fns cond then
        let chain ← over.read LExpr.exprs fun ks => toLExpr fns ks bits cond
        checked (Rel.guardedFilter inp cols.length chain)
      else do
        -- `x IN (subquery)` conjuncts become semi joins; the rest stays a filter,
        -- with other subqueries lifted into columns that an emit drops after.
        let mut base := inp
        let mut rest : List Json := []
        for c in ← conjuncts fns (← field r "condition") do
          match (field? c "subquery").bind (field? · "inPredicate") with
          | some ip =>
            let [nj] ← arrD ip "needles" | throw "IN with several needles is not supported"
            let needle ← over.readExpr fun ks => parseExpr fns ks bits nj
            let hay ← parseRel fns (← field ip "haystack")
            if (hay.kinds (← get)).length != 1 then throw "IN subquery must return one column"
            base := .semi base hay false (.bin .eq needle (.field cols.length))
          | none => rest := rest ++ [c]
        let (lifted, conds) ← parseLifted fns (parseRel fns) base rest
        let filtered := match conds with
          | [] => lifted
          | e :: es => .filter lifted (es.foldl (.bin .and) e)
        let filtered ← checked filtered
        if (rest.flatMap (nodesIn "subquery")).isEmpty then pure filtered
        else pure (.emit filtered (List.range cols.length))
    | "project" =>
      let inp ← input "input"
      let over := inp.columns (← get)
      let cols := over.kinds
      let bits := inp.bits (← get)
      let ejs ← arrD r "expressions"
      let k := (ejs.flatMap (nodesIn "subquery")).length
      if !(ejs.flatMap windowsIn).isEmpty then
        if k != 0 then throw "a projection with window functions and subqueries is not supported"
        let calls := (ejs.flatMap windowsIn).map (widenNulls fns over bits)
        let (bound, place) ← bindNulls fns inp (typedArgs fns calls)
        let over := bound.columns (← get)
        let n := over.kinds.length
        if n == cols.length then parseWindowProject fns inp over bits ejs else
        let calls := (calls.map fun w => Json.mkObj [("windowFunction", mapArgs fns place w)]).toArray
        let (ejs, _) := (ejs.mapM (replaceWindows (calls.getD · .null))).run 0
        let bits := bound.bits (← get)
        let r ← parseWindowProject fns bound over bits ejs
        -- Without the columns of the `NULL`s.
        let keep := List.range cols.length ++ (List.range ejs.length).map (n + ·)
        pure (match r with
          | .emit r m => .emit r (keep.map (m.getD · 0))
          | r => .emit r keep)
      else if k != 0 then
        let (lifted, es) ← parseLifted fns (parseRel fns) inp ejs
        let count := es.length
        let (ejs, es) := (widthsApart (← get) (ejs.zip es)).unzip
        recordDeclaredKinds fns (lifted.kinds (← get)) ejs es
        recordDeclaredBits fns (lifted.bits (← get)) ejs es
        let n := cols.length
        pure (.emit (.project lifted es) (List.range n ++ (List.range count).map (n + k + ·)))
      else if bindsProject fns ejs then
        -- Beyond the cap, the chains are bound below the projection (D50-d).
        let chains ← ejs.mapM fun e => over.read LExpr.exprs fun ks => toLExpr fns ks bits e
        pure (Rel.guardedProject inp cols.length chains)
      else
        let es ← ejs.mapM fun e => over.readExpr fun ks => parseExpr fns ks bits e
        -- A project that appends nothing is the identity (used to carry `emit`).
        if es.isEmpty then pure inp else
          let (ejs', es') := (widthsApart (← get) (ejs.zip es)).unzip
          recordDeclaredKinds fns cols ejs' es'
          recordDeclaredBits fns bits ejs' es'
          pure (if es'.length == es.length then .project inp es
            else paddedProject cols.length inp es (es'.length - es.length))
    | "cross" => pure (.cross (← input "left") (← input "right"))
    | "join" =>
      let ty := match field? r "type" with
        | some (.str t) => t
        | _ => "unspecified"
      if (field? r "postJoinFilter").isSome then
        throw "JoinRel.postJoinFilter is not supported"
      let left ← input "left"
      let right ← input "right"
      let (n, m) := ((left.kinds (← get)).length, (right.kinds (← get)).length)
      let over := (left.columns (← get)).append (right.columns (← get))
      let cols := over.kinds
      let bits := left.bits (← get) ++ right.bits (← get)
      let on ← (field? r "expression").elim (pure (Expr.lit (.bool true)))
        fun e => do over.readExpr fun ks => parseExpr fns ks bits e
      checkCondition "join" over on
      -- The condition with the sides swapped: a's columns `i < n` move to
      -- `m + i`, b's columns `n + j` to `j`.
      let swapped := on.mapFields fun i => if i < n then m + i else i - n
      -- `b`'s columns, then `a`'s: put back in order.
      let back := (List.range n).map (m + ·) ++ List.range m
      match ty with
      | "JOIN_TYPE_INNER" => pure (.join left right .inner on)
      | "JOIN_TYPE_LEFT" => pure (.join left right .left on)
      | "JOIN_TYPE_RIGHT" => pure (.emit (.join right left .left swapped) back)
      | "JOIN_TYPE_LEFT_SEMI" => pure (.semi left right false on)
      | "JOIN_TYPE_LEFT_ANTI" => pure (.semi left right true on)
      | "JOIN_TYPE_RIGHT_SEMI" => pure (.semi right left false swapped)
      | "JOIN_TYPE_RIGHT_ANTI" => pure (.semi right left true swapped)
      -- The left join, plus the right rows nothing matches, padded with NULLs.
      | "JOIN_TYPE_OUTER" =>
        let nulls := List.replicate n (Expr.lit .null)
        recordKinds nulls (cols.take n)
        let unmatched := Rel.project (.semi right left true swapped) nulls
        pure (.unionAll (.join left right .left on) (.emit unmatched ((List.range n).map (m + ·) ++ List.range m)))
      | t => throw s!"unsupported join type: {t}"
    | "fetch" =>
      -- Current encoding: `offsetExpr`/`countExpr` (constants only here);
      -- deprecated encoding: `offset`/`count`.
      let constInt (key : String) : J (Option Int) := do
        match field? r (key ++ "Expr") with
        | some e => match ← constOf? fns e with
          | some (.int i) => pure (some i)
          | some .null => pure none
          | _ => throw s!"FetchRel.{key}Expr must be an integer constant"
        | none => (field? r key).mapM getInt
      let offset ← match ← constInt "offset" with
        | some i => if i < 0 then throw "negative FetchRel offset" else pure i.toNat
        | none => pure 0
      -- An absent count, or the legacy `-1`, means "all remaining rows".
      let count := (← constInt "count").bind fun n => if n < 0 then none else some n.toNat
      pure (.fetch (← input "input") offset count)
    | "sort" =>
      let inp ← input "input"
      let cols := inp.kinds (← get)
      pure (.orderBy inp (← (← arrD r "sorts").mapM fun k => (parseSortKey fns cols k true : J SortKey)))
    | "aggregate" =>
      let inp ← input "input"
      let measures ← arrD r "measures"
      let keys ← match ← arrD r "groupings" with
        | [] => pure (some [])
        | [g] =>
          onlyFields "a grouping" g ["expressionReferences", "groupingExpressions"]
          -- DataFusion writes `DISTINCT` as one empty grouping (which its own
          -- consumer rejects); without measures it can only mean all columns.
          if (field? g "expressionReferences").isNone && (field? g "groupingExpressions").isNone then
            pure (if measures.isEmpty then none else some [])
          else
            let top ← arrD r "groupingExpressions"
            match field? g "expressionReferences" with
            | some _ => some <$> (← arrD g "expressionReferences").mapM fun i => do
                let k ← getNat i
                match top[k]? with
                | some e => pure e
                | none => throw s!"grouping expression {k} does not exist"
            | none => some <$> arrD g "groupingExpressions"
        | _ => throw "grouping sets are not supported"
      let tables ← get
      let measures := measures.map fun m => match field? m "measure" with
        | some call => m.setObjVal! "measure"
            (widenNulls fns (inp.columns tables) (inp.bits tables) call)
        | none => m
      let (inp, place) ← bindNulls fns inp
        (keys.getD [] ++ typedArgs fns (measures.filterMap (field? · "measure")))
      let over := inp.columns (← get)
      let cols := over.kinds
      let bits := inp.bits (← get)
      let (inp, groups) ← match keys with
        | none => pure (inp, none)
        | some keys =>
          let keys := keys.map place
          let gs ← keys.mapM fun e => over.readExpr fun ks => parseExpr fns ks bits e
          let (inp, gs) ← wideKeys fns inp cols.length bits (keys.zip gs)
          pure (inp, some gs)
      let columns (gs : List Expr) : Option (List Nat) :=
        gs.mapM fun | .field i => some i | _ => none
      match groups, measures with
      | none, _ => pure (.distinct inp)
      | some [], [] => throw "an aggregate without groupings needs measures"
      | some gs, [] => match columns gs with
        | some keys =>
          if keys == List.range cols.length then pure (.distinct inp)
          else pure (.distinct (.emit inp keys))
        | none => pure (.aggregate inp gs [])
      | some gs, ms =>
        let parsed ← ms.mapM fun m =>
          let m := match field? m "measure" with
            | some call => m.setObjVal! "measure" (mapArgs fns place call)
            | none => m
          over.read (·.1.exprs) fun ks => parseMeasure fns ks bits m
        pure (decimalAvgs inp gs parsed)
    | "extensionSingle" =>
      -- `UNNEST`, our own extension (`docs/nested-values.md`).
      let d ← field r "detail"
      if field? d "@type" != some (.str "type.googleapis.com/sverify.Unnest") then
        throw "unsupported ExtensionSingleRel"
      if field? d "keepEmpty" == some (.bool true) then
        throw "UNNEST keeping empty lists is not supported"
      let inp ← input "input"
      let c ← natD d "column"
      match (inp.kinds (← get)).getD c .other with
      | .list _ => pure (.unnest inp c)
      | _ => throw s!"UNNEST of column {c}, which is not a list"
    | _ =>
      let inputs ← (← arrD r "inputs").mapM (parseRel fns)
      let tables ← get
      let kindsOf := inputs.map (·.columns tables |>.reads)
      let width := (kindsOf.head?.map (·.length)).getD 0
      for i in List.range width do
        oneKind s!"a set operation over column {i}" (kindsOf.map (·.getD i .other))
      let union ← match inputs with
        | a :: as => pure (as.foldl .unionAll a)
        | [] => throw "SetRel without inputs"
      match field? r "op" with
      | some (.str "SET_OP_UNION_ALL") => pure union
      | some (.str "SET_OP_UNION_DISTINCT") => pure (.distinct union)
      | op => throw s!"unsupported set operation: {(op.map (·.compress)).getD "unspecified"}"
  match (field? r "common").bind (field? · "emit") with
  | some e =>
    let m ← (← arrD e "outputMapping").mapM fun i => return (← getNat i)
    -- Compose with an emit the relation itself produced, as the writer does.
    match core with
    | .emit r' m' => return .emit r' (m.map (m'.getD · 0))
    | _ => return .emit core m
  | none => return core

structure Plan where
  root : Rel
  /-- Output column names from `RelRoot.names`. -/
  names : List String
  /-- Arity of every named table, taken from the plan's `baseSchema`s. -/
  tables : Tables

/-- The schema-only catalog a plan describes: each named table has the arity
its `baseSchema` declares and no rows. -/
def Plan.catalog (p : Plan) : Catalog := tablesCatalog p.tables

/-- The kinds of each named table's columns, from its `baseSchema`
(`Rel.inferKinds` reads them). -/
def Plan.tableKinds (p : Plan) (t : String) : List Kind :=
  match p.tables.lookup t with
  | some (_, s) => schemaKinds s
  | none => []

omit [Boxes.Ambient] in
/-- The schema-only catalog has no rows, so they have any kinds. -/
theorem Plan.catalog_hasKinds (p : Plan) : p.catalog.HasKinds p.tableKinds := by
  intro t row h
  simp only [catalog, tablesCatalog] at h
  split at h <;> simp at h

omit [Boxes.Ambient] in
theorem Plan.catalog_wf (p : Plan) : p.catalog.WF := by
  intro t row h
  simp only [catalog, tablesCatalog] at h
  split at h <;> simp at h

/-! ## The declared type of a decimal quotient (#1497)

`UnFn.dkind p s` around a division is `DECIMAL(p, s)` without the overflow
check. The quotient `a · 10ᵏ / b` of a scale-0 divisor `b ≠ 0` has at most
`P + k` digits, where `P` bounds `|a|`: the precision of `a`'s kind, or, when
`a` is the `SUM` of some values and `b` the `COUNT` of the same values, the
precision of the summed argument (`|SUM| ≤ COUNT · max |x|`). So one
inequality, `p ≥ P + k`, with `s` the numerator's scale plus `k`, makes the
declared type hold the value. The kinds alone never cover a written `AVG`:
a decimal `SUM` is typed ten digits wider than its argument. -/

/-- Where column `c` of `r`'s output was computed: the aggregate or window node
that made it, and its column there. The rows stay as they are through `filter`,
`fetch`, `orderBy`, `distinct`, `emit` and the columns a `project` or a window
passes on; a join, a union or an `unnest` ends the trace. -/
def _root_.Substrait.Rel.sourceOf (tables : Tables) : Rel → Nat → Option (Rel × Nat)
  | .filter r _, c | .fetch r _ _, c | .orderBy r _, c | .distinct r, c => r.sourceOf tables c
  | .emit r m, c => m[c]? >>= r.sourceOf tables
  | .project r _, c => if c < (r.kinds tables).length then r.sourceOf tables c else none
  | n@(.window r _ _ _), c => if c < (r.kinds tables).length then r.sourceOf tables c else some (n, c)
  | n@(.aggregate ..), c => some (n, c)
  | _, _ => none

/-- The measure that column `c` of an aggregate or window node holds, with its
window's sort and frame (none for an aggregate) and the kinds of its input. -/
def measureAt (tables : Tables) : Rel → Nat → Option (Measure × Option (List SortKey × Frame) × List Kind)
  | .aggregate r gs ms, c =>
    if gs.length ≤ c then (ms[c - gs.length]?).map fun m => (m, none, r.kinds tables) else none
  | .window r _ _ fns, c =>
    let n := (r.kinds tables).length
    if n ≤ c then match fns[c - n]? with
      | some (.agg m sort fr) => some (m, some (sort, fr), r.kinds tables)
      | _ => none
    else none
  | _, _ => none

/-- The precision and scale of the values summed, when `a` and `b` are the
`SUM` and the `COUNT` of the same argument, `distinct`, `filter`, sort and frame
in one aggregate or window node of `inp`. The `COUNT` of a plan's text counts
the argument before the decimal cast the `SUM` carries. -/
def sumCountOf? (tables : Tables) (inp : Rel) (a b : Expr) : Option (Nat × Nat) := do
  let .field i := a | none
  let .field j := b | none
  let (n₁, c₁) ← inp.sourceOf tables i
  let (n₂, c₂) ← inp.sourceOf tables j
  guard (n₁ == n₂)
  let (sm, w₁, ks) ← measureAt tables n₁ c₁
  let (cm, w₂, _) ← measureAt tables n₂ c₂
  guard (sm.fn == .sum && cm.fn == .count && w₁ == w₂ && { sm with fn := .count, arg := cm.arg } == cm)
  guard (cm.arg == sm.arg || (match sm.arg with | .un (.decimal _ _) x => x == cm.arg | _ => false))
  decType? ks sm.arg

/-- Does the declared `DECIMAL(p, s)` hold the quotient `num / b` read on the
columns of `inp` (`num` is `a · 10ᵏ` or `a`)? -/
def divOk (tables : Tables) (inp : Rel) (p s : Nat) (num b : Expr) : Bool :=
  let ks := inp.kinds tables
  let (a, k) := match num with
    | .bin .dmul a (.lit (.int n)) => match (List.range 39).find? fun k => (10 : Int) ^ k == n with
      | some k => (a, k)
      | none => (num, 0)
    | _ => (num, 0)
  let fromKinds := match decType? ks a, decType? ks b with
    | some (p₁, s₁), some (_, 0) => s == s₁ + k && p₁ + k ≤ p
    | _, _ => false
  fromKinds || match sumCountOf? tables inp a b with
    | some (px, sx) => s == sx + k && px + k ≤ p
    | none => false

/-- Reads every `sverify_decimal_div` and `sverify_decimal_avg` quotient of an expression as `dkind`
where `ok` says its declared type holds the value, else as the checked `decimal`
(which reports an overflow where the value has more digits). A lambda's body
reads other columns, so it may hold none. -/
def _root_.Substrait.Expr.settleDivs (ok : Nat → Nat → Expr → Expr → Bool) : Expr → Expr
  | .un (.dkind p s) (.bin .ddiv n b) | .un (.decimal p s) (.bin .ddiv n b) =>
    let n := n.settleDivs ok
    let b := b.settleDivs ok
    .un (if ok p s n b then .dkind p s else .decimal p s) (.bin .ddiv n b)
  | .un (.dkind p s) q@(.bin .dadd _ _) => match DecimalAvg.quotient? q with
    | some (a, b) => .un (if ok p s (upscale 4 (.field a)) (.field b) then .dkind p s else .decimal p s) q
    | none => .un (.dkind p s) (q.settleDivs ok)
  | .un f a => .un f (a.settleDivs ok)
  | .bin f a b => .bin f (a.settleDivs ok) (b.settleDivs ok)
  | .ifThen c t e => .ifThen (c.settleDivs ok) (t.settleDivs ok) (e.settleDivs ok)
  | .hof f l body => .hof f (l.settleDivs ok) (body.settleDivs fun _ _ _ _ => false)
  | e@(.lit _) | e@(.field _) => e

def _root_.Substrait.Measure.settleDivs (ok : Nat → Nat → Expr → Expr → Bool) (m : Measure) : Measure :=
  { m with arg := m.arg.settleDivs ok, filter := m.filter.map (·.settleDivs ok) }

/-- `settleDivs` through a plan, each expression with the `ok` of the columns it
reads (`divOk`). -/
def _root_.Substrait.Rel.settleDivs (tables : Tables) : Rel → Rel
  | r@(.read _) | r@(.values ..) => r
  | .filter i c => .filter (i.settleDivs tables) (c.settleDivs (divOk tables i))
  | .project i es => .project (i.settleDivs tables) (es.map (·.settleDivs (divOk tables i)))
  | .emit i m => .emit (i.settleDivs tables) m
  | .fetch i o c => .fetch (i.settleDivs tables) o c
  | .orderBy i k => .orderBy (i.settleDivs tables) k
  | .distinct i => .distinct (i.settleDivs tables)
  | .unnest i c => .unnest (i.settleDivs tables) c
  | .cross a b => .cross (a.settleDivs tables) (b.settleDivs tables)
  | .unionAll a b => .unionAll (a.settleDivs tables) (b.settleDivs tables)
  | n@(.join a b t cnd) =>
    .join (a.settleDivs tables) (b.settleDivs tables) t (cnd.settleDivs (divOk tables n))
  | n@(.semi a b anti cnd) =>
    .semi (a.settleDivs tables) (b.settleDivs tables) anti (cnd.settleDivs (divOk tables n))
  | .window i ps os fns => .window (i.settleDivs tables) ps os (fns.map fun
    | .agg m x y => .agg (m.settleDivs (divOk tables i)) x y
    | f => f)
  | .aggregate i gs ms => .aggregate (i.settleDivs tables)
    (gs.map (·.settleDivs (divOk tables i))) (ms.map (·.settleDivs (divOk tables i)))

private def decTable (p s : Nat) : Tables :=
  [("t", 1, Json.mkObj [("struct", Json.mkObj [("types", Json.arr #[Json.mkObj
    [("decimal", Json.mkObj [("precision", Lean.toJson p), ("scale", Lean.toJson s)])]])])])]

private def avgSum (px s : Nat) : Measure := { fn := .sum, arg := .un (.decimal px s) (.field 0) }

/-- The plan `decimalAvgs` makes: `SUM` and `COUNT` of `x`, divided, as `k`. -/
private def avgPlan (k : Nat → Nat → UnFn) (cnt : Measure) (px s p : Nat) : Rel :=
  .project (.aggregate (.read "t") [] [avgSum px s, cnt])
    [.un (k p (s + 4)) (.bin .ddiv (upscale 4 (.field 0)) (.field 1))]

-- A written grouped `AVG` (`decimalAvgs`): `p ≥ p_x + 4` stays `dkind`, also through `emit`.
private def cnt (px s : Nat) : Measure := { avgSum px s with fn := .count }
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind (cnt 20 2) 20 2 24).settleDivs (decTable 20 2) == avgPlan .dkind (cnt 20 2) 20 2 24
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind (cnt 20 2) 20 2 25).settleDivs (decTable 20 2) == avgPlan .dkind (cnt 20 2) 20 2 25
#guard letI := Boxes.Ambient.none;
  (Rel.emit (avgPlan .dkind (cnt 20 2) 20 2 24) [2]).settleDivs (decTable 20 2) == .emit (avgPlan .dkind (cnt 20 2) 20 2 24) [2]
-- The count of the argument before its cast, as a plan's text has it.
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind { fn := .count, arg := .field 0 } 20 2 24).settleDivs (decTable 20 2) ==
    avgPlan .dkind { fn := .count, arg := .field 0 } 20 2 24
-- Too narrow (`p_x = 36` over a `DECIMAL(38, s + 4)`, and `p_x + 3`): the checked `decimal`.
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind (cnt 36 2) 36 2 38).settleDivs (decTable 36 2) == avgPlan .decimal (cnt 36 2) 36 2 38
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind (cnt 20 2) 20 2 23).settleDivs (decTable 20 2) == avgPlan .decimal (cnt 20 2) 20 2 23
-- The count of other values, other `DISTINCT` or another `FILTER`: checked.
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind { fn := .count, arg := .lit (.int 1) } 20 2 24).settleDivs (decTable 20 2) ==
    avgPlan .decimal { fn := .count, arg := .lit (.int 1) } 20 2 24
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind { cnt 20 2 with distinct := true } 20 2 24).settleDivs (decTable 20 2) ==
    avgPlan .decimal { cnt 20 2 with distinct := true } 20 2 24
#guard letI := Boxes.Ambient.none;
  (avgPlan .dkind { cnt 20 2 with filter := some (.lit (.bool true)) } 20 2 24).settleDivs (decTable 20 2) ==
    avgPlan .decimal { cnt 20 2 with filter := some (.lit (.bool true)) } 20 2 24
-- A hand-written quotient, the kinds branch: `DECIMAL(10, 0)` over `1` to `DECIMAL(5, 2)` does
-- not fit and is checked; to `DECIMAL(12, 2)` it does.
private def handDiv (k : UnFn) : Rel :=
  .project (.read "t") [.un k (.bin .ddiv (upscale 2 (.field 0)) (.lit (.int 1)))]
#guard letI := Boxes.Ambient.none; (handDiv (.dkind 5 2)).settleDivs (decTable 10 0) == handDiv (.decimal 5 2)
#guard letI := Boxes.Ambient.none; (handDiv (.dkind 12 2)).settleDivs (decTable 10 0) == handDiv (.dkind 12 2)
-- The incremental AVG's quotient: a column of the state table (a `SUM` kind `p + 10`) over a
-- count column is checked, and the call is the same term when written back (`Write.lean`).
#guard letI := Boxes.Ambient.none;
  (Rel.project (.read "t") [.un (.dkind 24 6) (.bin .ddiv (upscale 4 (.field 0)) (.field 1))]).settleDivs
    [("t", 2, Json.mkObj [("struct", Json.mkObj [("types", Json.arr #[
      Json.mkObj [("decimal", Json.mkObj [("precision", Lean.toJson 30), ("scale", Lean.toJson 2)])],
      Json.mkObj [("i64", Json.mkObj [])]])])])] ==
    Rel.project (.read "t") [.un (.decimal 24 6) (.bin .ddiv (upscale 4 (.field 0)) (.field 1))]
-- A windowed `AVG`: `SUM` and `COUNT` over one frame stays `dkind`; another frame is checked.
private def avgWindow (k : UnFn) (fr : Frame) : Rel :=
  .project (.window (.read "t") [] [] [.agg (avgSum 20 2) [] Frame.all,
      .agg { avgSum 20 2 with fn := .count } [] fr])
    [.un k (.bin .ddiv (upscale 4 (.field 1)) (.field 2))]
#guard letI := Boxes.Ambient.none;
  (avgWindow (.dkind 24 6) Frame.all).settleDivs (decTable 20 2) == avgWindow (.dkind 24 6) Frame.all
#guard letI := Boxes.Ambient.none;
  (avgWindow (.dkind 24 6) { Frame.all with range := true }).settleDivs (decTable 20 2) ==
    avgWindow (.decimal 24 6) { Frame.all with range := true }

/-- Does the parser read a call of `name` as a function, an aggregate or a window function of its
own: one of the function table's, one it folds, or one it builds from others (`gt`, `concat`)? The
builders are asked with columns and constants as arguments, since each knows its names by the
arguments they take. -/
def knowsName (name : String) : Bool :=
  let x := Expr.field 0
  let probes : List (List Expr) := [[x], [x, x], [x, x, x], [x, .lit (.str "")], [.lit (.str ""), x],
    [x, .lit (.float FloatCode.nan)], [x, x, .lit .null], [x, .lit (.int 1)], []]
  Functions.all.any (·.name == name) || (foldFn? name).isSome ||
    (arithmeticFns ++ comparisonFns ++ stringFns.map (·.1) ++ otherNames).contains name ||
    probes.any fun args => (mkCoreCall? name args <|> mkStringCall? name args <|>
      mkTemporalCall? name args <|> mkNestedCall? name args).isSome
where
  /-- Names that `parseExpr` and `parseMeasure` read themselves. -/
  otherNames := ["sverify_fmod", "sverify_approx", "date_diff", "date_bin", "array_length",
    "regexp_match", "to_char", "count", "sum", "avg", "min", "max", "median", "quantile_cont",
    "quantile_disc", "mode", "arg_min", "arg_max", "bit_and", "bit_or", "bit_xor", "variance",
    "std_dev", "covar_samp", "covar_pop", "corr", "array_agg", "first", "last", "any_value",
    "string_agg", "contains", "xor"]

#guard ["negate", "trunc", "to_days", "gt", "concat", "date_trunc", "nanvl", "sverify_raise", "sum",
  "row_number", "lag", "equal", "sverify_fmod"].all knowsName && !knowsName "base64"

/-- Refuse a plan whose calls could mean a black box or another function (#6895, ruling 682 B4): one
that calls a function from the black boxes' extension without a row, or a row whose name the parser
knows, which it would take for that function. `Boxes.combine` refuses such a row in a catalogue. -/
def checkBlackBoxes (plan : Json) : J Unit := do
  let names := Boxes.Ambient.boxes.names
  let urns ← (← arrD plan "extensionUrns").mapM fun u => do
    pure (← natD u "extensionUrnAnchor", (field? u "urn").bind (·.getStr?.toOption))
  for e in ← arrD plan "extensions" do
    let some f := field? e "extensionFunction" | continue
    let name := baseName (← (← field f "name").getStr?)
    if names.contains name then
      if knowsName name then
        throw (Boxes.nameTaken name)
    else if urns.contains (← natD f "extensionUrnReference", some BlackBox.blackBoxUrn) then
      throw s!"'{name}' isn't a black box of this checker's engines"

/-- Read a plan. A plan has two forms: a front end's, which `--contract` and the checks read,
and the written form, which `--write` gives and an engine's runner takes. They
differ in integer arithmetic without an output type: in the written form `+`, `-`, `*` and a
negation are 64-bit and a narrower check is the cast around the call (`bareOperands`), in a
front end's they are as wide as their arguments. A division is read alike in both.
They differ in the plain names `greatest` and `least` too (`plainExtremum`, ruling 568): the
written form's skip `NULL`s, and a front end's are refused.
Each command of the checker says which form it takes (`Checker.Flag.takes`). -/
def parsePlan (s : String) (form : PlanForm) : J Plan := do
  let j ← Json.parse s
  onlyHints "the plan" j "advancedExtensions"
  let fns ← parseExtensions j
  checkBlackBoxes j
  let some root := (← arrD j "relations").findSome? (field? · "root")
    | throw "plan has no root relation"
  -- The eager connectives the cap writes below `liftLevels`, at fresh anchors.
  let fresh := fns.foldl (fun m (a, _) => max m (a + 1)) 0
  let fns := fns ++ [(fresh, "and"), (fresh + 1, "or")] ++
    (match form with
      | .written => [writtenMark]
      | .frontEnd => [frontMark]
      | .either => []) ++ (if namesFloat j then [floatMark] else []) ++
    if narrowConstant j then [narrowMark] else []
  let input := capPlan fns fresh (fresh + 1) (← field root "input")
  let (rel, tables) ← (parseRel fns input).run []
  let rel := rel.settleDivs tables
  let names ← (← arrD root "names").mapM (·.getStr?)
  return { root := rel, names, tables }

end Substrait.Parse
