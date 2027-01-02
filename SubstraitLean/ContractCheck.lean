import Sverify.Analysis.Contracts
import Sverify.Analysis.Safety
import Sverify.Analysis.AssumedCheck
import Sverify.Analysis.Guards
import Sverify.Analysis.Keys
import Sverify.Core.Check
import Sverify.Frontend.Parse
import Sverify.Core.Pretty
import Sverify.Analysis.Semantic
import Sverify.Frontend.Write
import Sverify.Core.WriteSorts
import Sverify.Frontend.Bind
import Sverify.Frontend.NullColumns
import Sverify.Analysis.Infer
import Sverify.Analysis.Rows
import Sverify.Analysis.Bytes
import Sverify.Analysis.Knowledge
import Sverify.Analysis.Implied
import Sverify.Core.Robust
import Sverify.Core.AllowedNear
import Sverify.Analysis.AllowedAnalysis
import Sverify.Analysis.AnalysisCongr
import Sverify.Analysis.FixedMembers
import Sverify.Analysis.LeftFk
import Sverify.Analysis.Contracts.AllowedSound
import Sverify.Analysis.KeysAllowed
import Sverify.Analysis.LeftFkAllowed

/-!
# Checking a contract

Input (JSON):

```json
{ "requires": [<plan>, ...],   -- each: one table, select of its preconditions
  "ensures": [<plan>, ...],    -- each: the transformation, select of postconditions;
      -- `parse` keeps only the selected conditions and refuses a plan that
      -- selects from anything other than the transformation (`postOf`)
  "transform": <plan>,         -- the transformation, which the postconditions are over
  "keys": {"<table>": [[<col>, ...], ...]},   -- input keys (by column position)
  "ranges": {"<table>": [{"by": [<col>, ...], "lo": <col>, "hi": <col>}, ...]},
      -- non-overlapping ranges (`sv.non_overlapping`, #814, `RangeOn`)
  "ensures_keys": [[<col>, ...], ...],        -- keys to prove on the output
  "references": {"<table>": [[[<col>, ...], "<table>", [<col>, ...]], ...]},
      -- input foreign keys: every row whose parts are all non-NULL has a row of
      -- the other table with equal parts; one-column ones are `ForeignKeys.Hold`
      -- (a bare <col> reads as a list of one)
  "max_rows": {"<table>": <n>},
      -- row caps (`sv.max_rows`): the postconditions, facts and issues are
      -- checked on the plan with these reads capped (`Rel.capReads`), which is the plan
      -- on data within the caps (`Rel.capReads_eval`); float `SUM` and `AVG`
      -- get their error bounds from them (#85)
  "min_rows": {"<table>": <n>},
      -- at least <n> rows (`Knowledge.minRows`, ruling 391): internal, set by
      -- verify only for the context source (D80), whose one row it adds; a
      -- scalar subquery over it then keeps its columns' nullability
  "rows_per": {"<table>": [[[<col>, ...], <n>], ...]},
  "text": {"<table>": {"<col>": [<fact>, ...]}}, <fact> = "ascii" | "plain" | "upper_agreed" | "lower_agreed" }
      -- facts of text columns: ASCII (`plain`: without a vertical tab either), or in the
      -- agreed alphabet of `UPPER` (`upper_agreed`) or `LOWER` (`lower_agreed`), that is, free
      -- of the scalars the engines map differently; as trusted as the schema's nullability.
      -- `Issue.nonAscii` and `Issue.caseDiffers` are ruled out where every text operand has
      -- the fact (`AVal.ascii`, `plain`, `upperAgreed`, `lowerAgreed`; D43, D51)
      -- at most <n> rows per value of the columns (`sv.rows_per`, `RowsPer`):
      -- an aggregate grouping by them has groups of at most <n> rows, which
      -- bound its integer and decimal `SUM`s (`Rel.issuesCapped_sound`)
```

Output: a JSON report (`Report.json`). Besides what is proved, it carries
`optimized`, the transformation rewritten with the facts and keys of the
preconditions by every rule (`Rel.optimize`), in Lean's written form, and
`rewrites`, the names of the rewrites applied. On data meeting the
preconditions `optimized` gives the transformation's rows (`Rel.optimize_sound`,
`check_optimized_sound`), which says nothing of the errors it raises: it is
for inspection. The plan an engine runs is `run_plan` (`Request.runPlanIn`,
`check_run_plan_sound`). `input_checks` gives, for each table with row
preconditions, the plan that checks them on the data and the position in
`requires` of each of its columns' plans (`Request.inputChecks`,
`checked_requires_rows`).

A postcondition is **proved** when its column of `ensures` is certainly TRUE
under `Rel.aeval` with each table described by its schema refined by its
preconditions; `contract_sound` is the theorem that makes this a proof.

`Rel.eval` breaks ties in a window's `ORDER BY` one particular way. The
proofs are about the engine's result only when no window has ties, which
`Rel.windowsTotal` checks with the input keys (`Rel.window_deterministic`).
Otherwise nothing is reported as proved: the result depends on the engine.

The schema description (`schemaEnv`, from `baseSchema` types and nullability) and
the JSON handling are trusted.
-/

namespace Substrait.ContractCheck

open Lean (Json)
open Parse

/-- A timestamp column's values with `p` digits of fractional seconds: the
reference's calendar (D32, `Time.tsMin` … `Time.tsMax` in microseconds)
counted in `10^-p` seconds. No engine's own encoding narrows it: 64 bits of
nanoseconds end in 1677 and 2262, and a source may hold other years (#6861,
ruling 684 B2). -/
def tsBounds (p : Nat) : Int × Int :=
  if 6 ≤ p then (Time.tsMin * 10 ^ (p - 6), (Time.tsMax + 1) * 10 ^ (p - 6) - 1)
  else (Time.tsMin / 10 ^ (6 - p), Time.tsMax / 10 ^ (6 - p))

#guard tsBounds 6 == (Time.tsMin, Time.tsMax)
#guard tsBounds 9 == (-62135596800000000000, 253402300799999999999)
#guard tsBounds 3 == (-62135596800000, 253402300799999)

/-- What a column's declared type allows: a list's elements and a struct's
fields by their types (#925), `depth` levels down. -/
def typeEnv : Nat → Json → AVal
  | 0, _ => AVal.top
  | depth + 1, ty =>
    -- Numbers: integers, doubles (by their codes, `core/Sverify/Core/Float.lean`), timestamps and dates.
    let ints := ["i8", "i16", "i32", "i64", "fp32", "fp64", "precisionTimestamp", "timestamp", "date"]
    let kinds := ints ++ ["string", "varchar", "fixedChar", "bool", "decimal", "list", "struct"]
    let kind := (kinds.find? fun k => (ty.getObjVal? k).toOption.isSome).getD ""
    -- A type without a description of its own (a timestamp with a time zone,
    -- a time, an interval) still states its nullability (#3255).
    let others := ["precisionTimestampTz", "timestampTz", "precisionTime", "time", "intervalDay",
      "intervalYear", "intervalCompound", "uuid", "binary", "fixedBinary", "varchar", "map",
      "userDefined"]
    let other : Json := (others.findSome? fun k => (ty.getObjVal? k).toOption).getD Json.null
    let body := if kind == "" then other else ty.getObjValD kind
    let nullable := (body.getObjValAs? String "nullability").toOption != some "NULLABILITY_REQUIRED"
    -- The column's number kind (#923).
    let nk : Option NumKind :=
      if (Parse.intTags.lookup kind).isSome then some .int
      else if ["fp32", "fp64"].contains kind then some .float
      else if ["precisionTimestamp", "timestamp"].contains kind then some .ts
      else if kind == "date" then some .date
      else none
    -- `BIGINT` is 64-bit: what makes `a / 2` safe. A DATE or TIMESTAMP of the
    -- reference lies in 0001-01-01 … 9999-12-31 by its type (D32,
    -- `Value.InCalendar`): what makes `date_part` of a column read safe. The
    -- source read checks it (`sverify.engine.Connection.put`).
    -- The same for a narrow integer: its type's range (D46), which the run's
    -- schema check holds the data to (#1540).
    let width : Option Nat := (Parse.narrowIntBits? ty).map (· - 1)
    if kind == "i64" then
      { null := nullable, int := some ⟨some FloatCode.minI64, some FloatCode.maxI64⟩, nk := nk }
    else if let some w := width then
      { null := nullable, int := some ⟨some (-(2 ^ w : Int)), some (2 ^ w - 1)⟩, nk := nk }
    else if ["precisionTimestamp", "timestamp"].contains kind then
      -- The calendar in the column's own unit (#4475, X25): its integers count
      -- `10^-p` seconds.
      let p := (body.getObjValAs? Nat "precision").toOption.getD 6
      let (lo, hi) := tsBounds p
      { null := nullable, int := some ⟨some lo, some hi⟩, nk := nk }
    else if kind == "date" then
      { null := nullable, int := some ⟨some Time.dayMin, some Time.dayMax⟩, nk := nk }
    else if ints.contains kind then { null := nullable, int := some Bound.top, nk := nk }
    else if ["string", "varchar", "fixedChar"].contains kind then
      { null := nullable, str := true }
    else if kind == "bool" then { null := nullable, tt := true, ff := true }
    -- A decimal is its unscaled integer, of at most `p` digits (#27): what makes
    -- `a + b` of two columns fit its precision.
    else if kind == "decimal" then
      let p := (body.getObjValAs? Nat "precision").toOption.getD 38
      let sc := (body.getObjValAs? Nat "scale").toOption.getD 0
      { null := nullable, int := some ⟨some (1 - 10 ^ p), some (10 ^ p - 1)⟩, nk := some (.dec sc) }
    else if kind == "list" then
      { null := nullable, list := true, elems := some (typeEnv depth (body.getObjValD "type")) }
    else if kind == "struct" then
      let tys := ((body.getObjValAs? (Array Json) "types").toOption.getD #[]).toList
      { null := nullable, struct := true, fields := some (tys.map (typeEnv depth)) }
    else { AVal.top with null := nullable }

#guard !(typeEnv 8 (Json.mkObj [("precisionTimestampTz",
  Json.mkObj [("precision", 6), ("nullability", "NULLABILITY_REQUIRED")])])).null
#guard (typeEnv 8 (Json.mkObj [("precisionTimestampTz",
  Json.mkObj [("precision", 6), ("nullability", "NULLABILITY_NULLABLE")])])).null
-- A count of nanoseconds is bounded by the calendar in nanoseconds, not by the
-- microseconds' count of it, and not by 64 bits (#6861).
#guard (typeEnv 8 (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])).int ==
  some ⟨some (Time.tsMin * 1000), some (Time.tsMax * 1000 + 999)⟩
#guard (typeEnv 8 (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 6)])])).int ==
  some ⟨some Time.tsMin, some Time.tsMax⟩
-- So a nanosecond column that is read is not known to lie within 64 bits:
-- 9999-12-31 may be among its values. It is known to lie in the calendar.
#guard
  letI := Boxes.Ambient.none
  let col := typeEnv 8 (Json.mkObj [("precisionTimestamp", Json.mkObj [("precision", 9)])])
  let known (a b : Expr) := ((Expr.bin .lt a b).absD [{ col with null := false }] []).certainlyTrue
  let ns (i : Int) : Expr := .lit (.ts i)
  !known (.field 0) (ns (FloatCode.maxI64 + 1)) && !known (ns (FloatCode.minI64 - 1)) (.field 0) &&
    known (.field 0) (ns ((Time.tsMax + 1) * 1000)) &&
    known (ns (Time.tsMin * 1000 - 1)) (.field 0)

def schemaEnv (schema : Json) : List AVal := (columnTypes schema).map (typeEnv 8)

/-- A type without its `typeVariationReference`s, which sverify doesn't read
and producers may leave out or spell `0`. -/
partial def dropVariations : Json → Json
  | .obj kvs => Json.mkObj (kvs.toList.filterMap fun (k, v) =>
      if k == "typeVariationReference" then none else some (k, dropVariations v))
  | .arr vs => .arr (vs.map dropVariations)
  | j => j

/-- A `baseSchema`'s column types, each with its nullability. -/
def schemaTypes (schema : Json) : List Json := (columnTypes schema).map dropVariations

/-- A `baseSchema`'s column types, each with its nullability, and its column
names: what two reads of one table must agree on (#3604). The names too
(#4475, X18): the proof reads a column by position, and a writer by name. -/
def schemaShape (schema : Json) : List Json × List Json :=
  (schemaTypes schema, ((schema.getObjValAs? (Array Json) "names").toOption.getD #[]).toList)

/-- Bounds near the 64-bit limits every `BIGINT` has go without saying
(leaving them out only weakens what is shown). Not for double codes. -/
def _root_.Substrait.Bound.shown (b : Bound) : Bound :=
  ⟨b.lo.filter (-2 ^ 60 < ·), b.hi.filter (· < 2 ^ 60)⟩

def _root_.Substrait.Bound.render (b : Bound) : String :=
  let b := b.shown
  match b.lo, b.hi with
  | none, none => "any integer"
  | some l, some h => if l == h then s!"the integer {l}" else s!"an integer in [{l}, {h}]"
  | some l, none => s!"an integer ≥ {l}"
  | none, some h => s!"an integer ≤ {h}"

/-- A decimal's bound (`Bound.render`) in its digits at scale `s`, as the
column's type says (#250): `DECIMAL(38, 4) ≥ 45.0000`, not its unscaled
`450000`. -/
def _root_.Substrait.Bound.renderDecimal (p s : Nat) (b : Bound) : String :=
  let b := b.shown
  let ty := s!"decimal({p}, {s})"
  let txt := decimalString s
  match b.lo, b.hi with
  | none, none => s!"any {ty}"
  | some l, some h => if l == h then s!"the {ty} {txt l}" else s!"a {ty} in [{txt l}, {txt h}]"
  | some l, none => s!"a {ty} ≥ {txt l}"
  | none, some h => s!"a {ty} ≤ {txt h}"

/-- A string literal as SQL writes it. -/
def sqlString (s : String) : String := "'" ++ s.replace "'" "''" ++ "'"

/-- The strings a column may hold (#708). -/
def _root_.Substrait.AVal.renderStrs (a : AVal) : String :=
  match a.strs with
  | some [s] => s!"the string {sqlString s}"
  | some l => s!"one of the strings {", ".intercalate (l.map sqlString)}"
  | none => "a string"

/-- A list's length, in `b` (#925). -/
def _root_.Substrait.Bound.renderLen (b : Bound) : Option String :=
  match b.lo.filter (0 < ·), b.hi with
  | none, none => none
  | some l, some h => some (if l == h then s!"length {l}" else s!"length in [{l}, {h}]")
  | some l, none => some s!"length ≥ {l}"
  | none, some h => some s!"length ≤ {h}"

/-- What `a` describes, `depth` levels into lists (#925). -/
def _root_.Substrait.AVal.renderD : Nat → AVal → Option (Nat × Nat) → String
  | depth, a, dec =>
  let bound (b : Bound) := match dec with
    | some (p, s) => b.renderDecimal p s
    | none => b.render
  -- A list by its length and its elements: "a list (length ≤ 5; of a string)".
  let list : String :=
    let elems := match depth, a.elems with
      | d + 1, some e => [s!"of {e.renderD d none}"]
      | _, _ => []
    match a.card.renderLen.toList ++ elems with
    | [] => "a list"
    | ps => s!"a list ({"; ".intercalate ps})"
  let parts := (if a.tt then ["TRUE"] else []) ++ (if a.ff then ["FALSE"] else []) ++
    (a.int.map fun b => [bound b]).getD [] ++ (if a.str then [a.renderStrs] else []) ++
    (if a.list then [list] else []) ++ (if a.struct then ["a struct"] else []) ++
    (if a.null then ["NULL"] else [])
  match parts with
  | [] => "nothing (no rows)"
  | [p] => p
  | ps => ", ".intercalate ps.dropLast ++ " or " ++ ps.getLast!

def _root_.Substrait.AVal.render (a : AVal) (dec : Option (Nat × Nat) := none) : String :=
  a.renderD 2 dec

/-- Machine-readable abstract value, so callers can display codes as doubles
or timestamps. -/
def _root_.Substrait.AVal.json (a : AVal) (dec : Option (Nat × Nat) := none) : Json :=
  let bound (o : Option Int) : Json := (o.map fun i => Json.str (toString i)).getD .null
  Json.mkObj ([("null", Lean.toJson a.null), ("true", Lean.toJson a.tt), ("false", Lean.toJson a.ff),
    ("string", Lean.toJson a.str),
    -- Every string is one of these (#708), or any string may be.
    ("strings", match a.strs with
      | some l => if a.str then Lean.toJson l else .null
      | none => .null),
    ("int", match a.int with
      | some b => Json.mkObj [("lo", bound b.lo), ("hi", bound b.hi)]
      | none => .null)] ++
    -- A decimal's integers are unscaled, at this precision and scale (#250).
    (dec.map fun (p, s) => [("decimal", Json.mkObj [("precision", Lean.toJson p),
      ("scale", Lean.toJson s)])]).getD [])

def need (n : String × Nat × Bound) : Json :=
  let bound (o : Option Int) : Json := (o.map fun i => Json.str (toString i)).getD .null
  Json.mkObj [("table", Lean.toJson n.1), ("col", Lean.toJson n.2.1),
    ("lo", bound n.2.2.lo), ("hi", bound n.2.2.hi)]

/-- A value column `col` of `table` must not hold. -/
def needNe (n : String × Nat × Int) : Json :=
  Json.mkObj [("table", Lean.toJson n.1), ("col", Lean.toJson n.2.1),
    ("ne", Json.str (toString n.2.2))]

/-- A column of `table` that must not be NULL. -/
def needNotNull (n : String × Nat) : Json :=
  Json.mkObj [("table", Lean.toJson n.1), ("col", Lean.toJson n.2), ("not_null", Lean.toJson true)]

/-- A relation of the transformation, as the report lists it (#219). -/
structure RelationBound where
  /-- The operator (`opName`). -/
  op : String
  /-- The depth in the plan, the root at 0. -/
  depth : Nat
  /-- At most this many rows (`Rel.maxRows_sound_all` of its capped plan). -/
  rows : Option Nat
  /-- For an aggregate, at most this many rows in a group (`Rel.groupRows_sound`). -/
  groupRows : Option Nat
  /-- At most this many bytes of data per row (`AVal.rowMax`): with `rows`,
  the relation's data size is at most `rows * rowBytes`
  (`Rel.bytes_le_capped_all`). -/
  rowBytes : Option Nat
  deriving Inhabited

/-- A text column of `table` that must satisfy a `TextNeed`. -/
def needText (n : String × Nat × Infer.TextNeed) : Json :=
  Json.mkObj [("table", Lean.toJson n.1), ("col", Lean.toJson n.2.1),
    ("text", Json.str n.2.2.name)]

def _root_.Substrait.Infer.Bounds.json (b : Infer.Bounds) : Json :=
  Json.mkObj [("needs",
      Json.arr (b.needs.map need ++ b.nes.map needNe ++ b.notNull.map needNotNull ++
        b.text.map needText).toArray),
    ("split", Lean.toJson b.split), ("lambdas", Lean.toJson b.lambdas),
    ("why", match b.why with | some w => Lean.toJson w | none => .null)]

structure Report where
  /-- For each postcondition plan, in the request's order, each column's
  name, whether the analysis proves it TRUE, and its abstract value
  (`Request.ensureResults`, `check_proved_sound`). -/
  ensures : List (List (String × Bool × String))
  /-- For each postcondition column, in `ensures`' order flattened, the issues
  its condition may raise (`Request.postRaisesIn`, #4469). Untrusted: it only
  names why a column is not proved. -/
  raises : List (List (Issue × Expr)) := []
  /-- For each postcondition, the base-table ranges that would make it hold
  (`Infer.suggest`): untrusted, and only suggested. -/
  suggestions : List Infer.Bounds := []
  /-- For each postcondition: unproved, and proved where every window orders
  its rows totally, so only the order of ties leaves it open. Untrusted: it
  only spares the counterexample search (#691, #825). -/
  tiesOnly : List Bool := []
  /-- For each postcondition, the components of an observation its value
  depends on (`Expr.depends`): an observation that coarsens none of them
  keeps it TRUE (`Expr.robust_of_depends`). `none` where the plan is not a
  selection of conditions from the transformation. -/
  depends : List (Option (List String)) := []
  /-- For each postcondition, the components the request's observation
  ignores that its value depends on (#1071): `depends` filtered by the
  components the observation coarsens, but for `"zeros"`, which no
  comparison of reference codes sees (`Expr.robust_of_depends_canon`), and
  for `"floats"` under the plan's bound or an `approx` condition, with
  `"picks"` and `"elements"` for the open aggregate columns an unproved one
  reads (`Rel.openCol`; a proved one holds for every choice they leave,
  `contract_sound_all`). `none` where `depends` is, or without an
  observation in the request. -/
  ignores : List (Option (List String)) := []
  /-- For each table condition of the request's observation (`table_reads`), the open aggregate
  columns it reads and the components the observation ignores that its columns' kinds fall
  under (#1071): a table condition (`unique`, `references`, `max_rows`, `rows_per`) is no
  expression, so `ignores` has no entry for it. The open ones apply where the condition is
  unproved, as for `ignores`. -/
  tableIgnores : List (List String × List String) := []
  facts : List (String × String × Json)
  /-- Do the facts hold on every result the reference allows: the analysis with
  window keys covers them (`Rel.aeval_sound_allowedSz`, `Rel.keyedWindows_soundAllI`,
  ruling 383). False in an answer that does not say. -/
  factsAllowed : Bool := false
  /-- The output columns' types as the writer types them (`Write.relKinds`, the
  reference's: a decimal `SUM` is `DECIMAL(min(38, p + 10), s)`, an `AVG` is
  `DECIMAL(p + 4, s + 4)`, p up to 34; an integer carries its width, a computed
  one is 64), as `outputKindJson` renders them, in the output's order. Empty where the transformation is not well-formed. -/
  outputKinds : List Json := []
  /-- Requested output keys, and whether `Rel.keys_sound` proves them. -/
  keys : List (List Nat × Bool)
  /-- Does the transformation leave the engine no choice but the order of its
  rows (`Rel.detPlan`), and no zero to its order of additions (`Rel.zeroFree`,
  ruling 411), or is each tied down (`Request.deterministicIn`): then every
  result the reference allows is `Rel.eval`'s up to that order
  (`check_deterministic_sound`). -/
  deterministic : Bool := true
  /-- Is the transformation closed (`Rel.closedB`): no measure the reference
  leaves open (`VAR_*`, `STDDEV_*`, `COVAR_*`, `CORR`, `QUANTILE_CONT`), so
  every result it allows is one of an order's (`Rel.allowed_orderAllowed`)? -/
  closed : Bool := false
  /-- Does every window order its partitions totally? A `FETCH` over ties
  keeps every proof (it takes some rows of an allowed order) and the written
  SQL breaks its ties by input order; only a rerun may differ. -/
  windowsTotal : Bool := true
  /-- Where the transformation leaves its result open: each relation in the
  pre-order of `relations`, by its index, its operator and what is open
  (`tiesHere`). Empty exactly when `deterministic`
  (`Request.deterministicIn_eq`). -/
  tiePlaces : List (Nat × String × String × String) := []
  /-- Is the transformation determined up to the class (`Rel.detClass`, D48):
  every allowed result `Rel.eval`'s up to row order and the member of each
  class of D31 (`check_class_determined_sound`)? -/
  classDetermined : Bool := false
  /-- Where the transformation is not determined up to the class: open ties,
  and operators that read a value picked from a class (`classHere`). Empty
  exactly when `classDetermined` (`Request.classDeterminedIn_eq`). -/
  classPlaces : List (Nat × String × String) := []
  /-- Is the transformation determined as a sequence of rows
  (`Rel.seqTotal`): `deterministic`, and its sort has no ties, so every allowed
  result is `Rel.eval`'s in `Rel.eval`'s order
  (`check_sequence_determined_sound`)? -/
  sequenceDetermined : Bool := false
  /-- Runtime errors and wrap-arounds `Rel.issuesCapped_sound` cannot rule
  out: an integer `SUM` the row caps or the bounds on rows per key keep
  within 64 bits is left out. -/
  issues : List (Issue × Expr) := []
  /-- Of `issues`, those not assumed that happen only where an assumed `SUM`
  of the list leaves its type (`Request.restsOnSumsIn`, #5642): a cast of a
  `SUM` that its type's every value fits. The check of the `SUM` covers them
  (`check_unmarked_issues_sound`). -/
  restsOnSums : List (Issue × Expr) := []
  /-- The plan's constant errors (`Rel.constIssues`, #609, D21) of expressions the checker
  computes, also in `issues`: they raise on any data, so no precondition rules them out. -/
  constant : List (Issue × Expr) := []
  /-- The issues' expressions that sit inside an operand of an `AND` or `OR`
  (`Expr.underAndOr`): untrusted, for the report's suggestion (#604). -/
  underAndOr : List Expr := []
  /-- At most this many output rows, on inputs within their caps
  (`Rel.maxRows_sound` of the capped plan). -/
  rows : Option Nat := none
  /-- Each relation of the transformation, in pre-order (`RelationBound`). -/
  relations : List RelationBound := []
  /-- The transformation runs correctly without row-level checks
  (`Rel.guardFree_sound`): every issue is an integer `SUM`. -/
  guardFree : Bool := false
  /-- The expressions that run correctly without their checks, in the root
  the checker writes (`Parse.Plan.writtenRoot`; `Rel.evalG_marks`,
  `Rel.duckdb_marks_written`), as `Rel.marksJson`; `.null` when none is
  known. -/
  unchecked : Json := .null
  /-- The transformation after `Rel.optimize` with every rule, as Substrait
  JSON, for inspection: it gives the transformation's rows
  (`check_optimized_sound`), and no theorem runs it on an engine. -/
  optimized : Json := .null
  /-- The rewrites `Rel.optimize` applied. -/
  rewrites : List String := []
  /-- The precondition check plans, in the written form
  (`Request.inputChecksJson`). -/
  inputChecks : Json := .arr #[]
  /-- The transformation's left joins that a foreign key would give every left
  row a match in (table, column, referenced table, column), and whether the
  request declares it (`references`): the proofs read the declared ones as
  inner joins (`contract_sound_all_fk`). Untrusted: the account of the step. -/
  fkJoins : List ((String × Nat × String × Nat) × Bool) := []
  /-- For each issue, what would rule it out (`analysis/Sverify/Analysis/Infer.lean`):
  untrusted candidates, which the caller proves by adding them to the
  preconditions. -/
  bounds : List (Issue × Expr × Infer.Bounds) := []
  /-- The ranges of `bounds` that follow from the operations alone, merged
  per base-table column. Like the three fields below, without the issues in `restsOnSums`: the
  run checks those. -/
  inferred : List (String × Nat × Bound) := []
  /-- The values `bounds` rule out per base-table column (a divisor's 0). -/
  inferredNes : List (String × Nat × Int) := []
  /-- The base-table columns `bounds` need not NULL (a divisor's `COUNT`). -/
  inferredNotNull : List (String × Nat) := []
  /-- The base-table text columns `bounds` need ASCII (D43). -/
  inferredText : List (String × Nat × Infer.TextNeed) := []
  /-- Predicates the transformation implies on its base tables (#81): for
  each table, abstract rows (as column bounds) one of which every row that
  reaches the output lies in (`Rel.need`, `Rel.need_eval`). -/
  implied : List (String × List (List (Nat × Bound))) := []

/-- The node's name in `sverify.sql`'s model. -/
def _root_.Substrait.Rel.nodeName : Rel → String
  | .read _ => "Read" | .values _ _ => "Values" | .filter _ _ => "Filter"
  | .project _ _ => "Project" | .emit _ _ => "Emit" | .cross _ _ => "Cross"
  | .join _ _ _ _ => "Join" | .fetch _ _ _ => "Fetch" | .unionAll _ _ => "UnionAll"
  | .window _ _ _ _ => "Window" | .semi _ _ _ _ => "Semi" | .orderBy _ _ => "OrderBy"
  | .distinct _ => "Distinct" | .unnest _ _ => "Unnest" | .aggregate _ _ _ => "Aggregate"

/-- The inputs of a node, in the order of `Marks.input`. -/
def _root_.Substrait.Rel.inputs : Rel → List Rel
  | .read _ | .values _ _ => []
  | .filter r _ | .project r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _
  | .distinct r | .unnest r _ | .aggregate r _ _ => [r]
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => [a, b]

/-- `Marks` as JSON, each node named, so the SQL writer can check it walks
the same tree: `{"node": "Filter", "slots": [0], "inputs": [...]}`. -/
partial def _root_.Substrait.Rel.marksJson (r : Rel) (m : Marks) : Json :=
  Json.mkObj [("node", Lean.toJson r.nodeName), ("slots", Lean.toJson m.slots),
    ("inputs", Json.arr (r.inputs.zipIdx.map fun (x, i) => x.marksJson (m.input i)).toArray)]

/-- The plan with its arguments bound (`Rel.bindArgs`) at the catalog `cat`. A filtered measure
of a strict timestamp (`Kind.isStrictTime`) keeps its argument: under the filter's mask it would
stand beside a NULL, which the parser refuses, so no argument of the plan would be bound
(#5493). -/
def _root_.Substrait.Parse.Plan.boundRoot [Boxes.Ambient] (plan : Parse.Plan) (cat : Catalog) : Rel :=
  let ps := Write.planSchemas plan
  plan.root.bindArgs cat (fun r => (Write.relColumns ps cat r).reads.map Write.WKind.toKind)
    fun kinds e => !(e.kind kinds).isStrictTime

/-- Is a `NULL` one of the values that `e` may give? -/
def _root_.Substrait.Expr.mayBeNullLit : Expr → Bool
  | .lit v => v == .null
  | .ifThen _ t e => t.mayBeNullLit || e.mayBeNullLit
  | _ => false

/-- The projections of a plan, each with its input, the lowest first. -/
def _root_.Substrait.Rel.projections : Rel → List (Rel × List Expr)
  | .read _ | .values _ _ => []
  | .project r es => r.projections ++ [(r, es)]
  | .filter r _ | .emit r _ | .fetch r _ _ | .window r _ _ _ | .orderBy r _ | .distinct r
  | .unnest r _ | .aggregate r _ _ => r.projections
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => a.projections ++ b.projections

/-- `plan` with the root `r`, each reference to a column of `NULL`s that has no type of its
own replaced by the `NULL` (`Rel.fillNulls`, #5630, ruling 556). A projection keeps the kinds
the source plan declares for it (`Write.declaredKinds`): they hang on the text of its
expressions, which the rewrite changes. -/
def _root_.Substrait.Parse.Plan.filled [Boxes.Ambient] (plan : Parse.Plan) (r : Rel) : Parse.Plan :=
  let ps := Write.planSchemas plan
  let cat := plan.catalog
  let kinds := fun r => (Write.relKinds ps cat r).map Write.WKind.toKind
  if !r.anyExpr (·.mayBeNullLit) then { plan with root := r } else
  let filled := r.fillNulls cat kinds
  if filled == r then { plan with root := r } else
  { plan with
    root := filled
    -- The rewrite keeps the plan's form, so the two plans' projections pair up.
    tables := (r.projections.zip filled.projections).foldl (init := plan.tables)
        fun tables ((below, es), (below', es')) =>
      let ks := Write.declaredKinds ps cat 64 below es
      let now := Write.declaredKinds (Write.planSchemas { plan with tables }) cat 64 below' es'
      if ks.isEmpty || now == ks then tables
      else match (Parse.recordKinds es' ks).run tables with
        | .ok (_, t) => t
        | .error _ => tables }

/-- `plan` with the `NULL`s of its expressions in place (`filled`), for an analysis that reads the
kinds of expressions: a double beside a column of `NULL`s stated as an integer is a double there. -/
def _root_.Substrait.Parse.Plan.typed [Boxes.Ambient] (plan : Parse.Plan) : Parse.Plan :=
  plan.filled plan.root

/-- **The plan the checker writes** (`--write`): columns of `NULL`s filled in
(`Plan.filled`) and the arguments of nested calls bound as columns (`Rel.bindArgs`, #821), so
the writers' guards read a column where they would copy a call, where that parses back as
itself; decimal arithmetic stays as the parser read it (#27). A plan with a call that
has to say its width (`Write.wideArgs`) keeps its arguments where they stand: it was written so
before the text could say it, and a stored table's record holds that text (#5552). -/
def _root_.Substrait.Parse.Plan.writtenPlan [Boxes.Ambient] (plan : Parse.Plan) : Parse.Plan :=
  let bound := plan.filled (plan.boundRoot plan.catalog)
  if plan.root.decimalOps || !Write.roundtrips bound (statesWidths := false) then
    let own := plan.typed
    -- The filled plan has the same rows (`Rel.eval_fillNulls`), so it goes where `plan` itself
    -- doesn't parse back either (`max` of a `NULL`).
    if own.root == plan.root || Write.roundtrips own || !Write.roundtrips plan then own else plan
  else bound

/-- The root of `writtenPlan`. -/
def _root_.Substrait.Parse.Plan.writtenRoot [Boxes.Ambient] (plan : Parse.Plan) : Rel :=
  plan.writtenPlan.root

/-- **The written form of a plan**, as `--write` gives it: `writtenPlan` with every sort
key's placement stated (`Rel.writeSorts`, ruling 289 O1). The error says what the writer
can't state: decimal arithmetic that doesn't parse back as itself (#27), or the filter of a
window measure (ruling 353), or a column that stands beside a value of another type
(`Write.mixedRefusal?`). -/
def _root_.Substrait.Parse.Plan.written [Boxes.Ambient] (plan : Parse.Plan) :
    Except String Parse.Plan :=
  if plan.root.decimalOps && !Write.roundtrips plan then
    .error "this decimal arithmetic cannot be written for the engines yet (#27)"
  else
    let w := plan.writtenPlan
    let r := w.root.writeSorts
    if !r.windowFiltersWritable then
      .error "a window measure's filter cannot be written (ruling 353)"
    else match Write.mixedRefusal? (Write.planSchemas w) w.catalog r with
      | some why => .error why
      | none => .ok { w with root := r }

/-- A plan the checker made, for an engine to run as it is: `"plan"` in the written form
(`Plan.written`), and where it has none `"refused"` with the reason beside the plan as the
checker holds it, which a run then refuses. -/
def _root_.Substrait.Parse.Plan.writtenJson [Boxes.Ambient] (plan : Parse.Plan) :
    List (String × Json) :=
  let write (p : Parse.Plan) := Write.writePlan (Write.planSchemas p) p.catalog p.root p.names
  match plan.written with
  | .ok p => [("plan", write p)]
  | .error e => [("plan", write plan), ("refused", Lean.toJson e)]

/-- Does `e` occur in `t`? -/
partial def _root_.Substrait.Expr.hasSub (e : Expr) (t : Expr) : Bool :=
  t == e || match t with
    | .un _ a => e.hasSub a
    | .bin _ a b => e.hasSub a || e.hasSub b
    | .ifThen c x y => e.hasSub c || e.hasSub x || e.hasSub y
    | .hof _ l b => e.hasSub l || e.hasSub b
    | _ => false

/-- Is `e` inside an operand of an `AND` or `OR` of `t`? Both operands are
evaluated (#604, D19), so a guard in the other operand does not keep `e`'s
error away: the report suggests a `CASE`. -/
partial def _root_.Substrait.Expr.underAndOr (e : Expr) (t : Expr) : Bool :=
  match t with
    | .bin .and a b | .bin .or a b => e.hasSub a || e.hasSub b
    | .un _ a => e.underAndOr a
    | .bin _ a b => e.underAndOr a || e.underAndOr b
    | .ifThen c x y => e.underAndOr c || e.underAndOr x || e.underAndOr y
    | .hof _ l b => e.underAndOr l || e.underAndOr b
    | _ => false

/-- Every expression of a plan. -/
partial def _root_.Substrait.Rel.allExprs : Rel → List Expr
  | .read _ | .values _ _ => []
  | .filter r c => c :: r.allExprs
  | .project r es => es ++ r.allExprs
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ | .window r _ _ _ =>
    r.allExprs
  | .cross a b | .unionAll a b => a.allExprs ++ b.allExprs
  | .join a b _ on | .semi a b _ on => on :: a.allExprs ++ b.allExprs
  | .aggregate r gs ms => gs ++ ms.flatMap Measure.exprs ++ r.allExprs

/-- A postcondition column's possible issues (`Report.raises`), as the report
writes them. -/
def raisesJson (rs : List (Issue × Expr)) : Json :=
  Json.arr (rs.map fun p =>
    Json.mkObj [("kind", Lean.toJson (Issue.name p.1)), ("expr", Lean.toJson p.2.render)]).toArray

def Report.json (r : Report) : Json :=
  let ensures := r.ensures.flatten
  Json.mkObj [
    ("ensures", Json.arr ((((((ensures.zip (r.suggestions ++
        List.replicate ensures.length ({ why := none } : Infer.Bounds))).zip
        (r.tiesOnly ++ List.replicate ensures.length false)).zip
        (r.depends ++ List.replicate ensures.length none)).zip
        (r.ignores ++ List.replicate ensures.length none)).zip
        (r.raises ++ List.replicate ensures.length [])).map
          fun ((((((n, ok, v), b), t), d), ig), rs) =>
      Json.mkObj ([("name", Lean.toJson n), ("proved", Lean.toJson ok),
        ("value", Lean.toJson v), ("suggest", if ok then .null else b.json),
        ("ties", Lean.toJson t), ("depends", match d with
          | some l => Lean.toJson l
          | none => .null), -- A proved column holds on every result the reference allows
          -- (`check_proved_allowed`).
          ("allowed", Lean.toJson ok), ("ignores", match ig with
          | some l => Lean.toJson l
          | none => .null)] ++
        if rs.isEmpty then [] else [("raises", raisesJson rs)])).toArray),
    ("facts", Json.arr (r.facts.map fun (n, v, a) =>
      Json.mkObj [("name", Lean.toJson n), ("value", Lean.toJson v), ("abstract", a)]).toArray),
    ("table_ignores", Json.arr (r.tableIgnores.map fun (o, g) =>
      Json.mkObj [("opened", Lean.toJson o), ("ignored", Lean.toJson g)]).toArray),
    ("outputKinds", Json.arr r.outputKinds.toArray),
    ("keys", Json.arr (r.keys.map fun (k, ok) =>
      -- A derived key holds on every allowed result (`check_keys_sound_allowed`).
      Json.mkObj [("cols", Lean.toJson k), ("proved", Lean.toJson ok),
        ("allowed", Lean.toJson ok)]).toArray),
    ("facts_allowed", Lean.toJson r.factsAllowed),
    ("deterministic", Lean.toJson r.deterministic),
    ("closed", Lean.toJson r.closed),
    ("windows_total", Lean.toJson r.windowsTotal),
    ("tie_places", Json.arr (r.tiePlaces.map fun (i, op, kind, what) => Json.mkObj
      [("relation", Lean.toJson i), ("op", Lean.toJson op), ("kind", Lean.toJson kind),
        ("what", Lean.toJson what)]).toArray),
    ("class_determined", Lean.toJson r.classDetermined),
    ("sequence_determined", Lean.toJson r.sequenceDetermined),
    ("class_places", Json.arr (r.classPlaces.map fun (i, op, what) => Json.mkObj
      [("relation", Lean.toJson i), ("op", Lean.toJson op), ("what", Lean.toJson what)]).toArray),
    ("rows", match r.rows with | some n => Lean.toJson n | none => .null),
    ("relations", Json.arr (r.relations.map fun b =>
      Json.mkObj [("op", Lean.toJson b.op), ("depth", Lean.toJson b.depth),
        ("rows", Lean.toJson b.rows), ("group_rows", Lean.toJson b.groupRows),
        ("row_bytes", Lean.toJson b.rowBytes)]).toArray),
    ("issues", Json.arr (r.issues.map fun (i, e) =>
      Json.mkObj [("kind", Lean.toJson (Issue.name i)), ("error", Lean.toJson i.isError),
        ("assumed", Lean.toJson i.assumed),
        ("rests_on", if r.restsOnSums.contains (i, e) then Lean.toJson Issue.sumWraps.name else .null),
        ("expr", Lean.toJson e.render),
        ("constant", Lean.toJson (r.constant.contains (i, e))),
        ("under_and_or", Lean.toJson (r.underAndOr.contains e)),
        -- A column's bound before an element's, which reads the same in a list (#5664).
        ("bound",
          let bs := r.bounds.filterMap fun (i', e', b) => if i' == i && e' == e then some b else none
          match (bs.find? (·.lambdas == 0)).or bs.head? with
          | some b => b.json
          | none => .null)]).toArray),
    ("inferred", Json.arr (r.inferred.map need ++ r.inferredNes.map needNe ++
      r.inferredNotNull.map needNotNull ++ r.inferredText.map needText).toArray),
    ("implied", Json.arr (r.implied.map fun (t, Es) =>
      Json.mkObj [("table", Lean.toJson t), ("any", Json.arr (Es.map fun E =>
        Json.arr (E.map fun (j, b) => need (t, j, b)).toArray).toArray)]).toArray),
    ("guard_free", Lean.toJson r.guardFree),
    ("unchecked", r.unchecked),
    ("optimized", r.optimized),
    ("rewrites", Lean.toJson r.rewrites),
    ("fk_joins", Json.arr (r.fkJoins.map fun ((t, c, s, p), used) => Json.mkObj
      [("table", Lean.toJson t), ("column", Lean.toJson c), ("to_table", Lean.toJson s),
        ("to_column", Lean.toJson p), ("declared", Lean.toJson used)]).toArray),
    ("input_checks", r.inputChecks)]

/-- Every postcondition and key proved, and every issue ruled out but the
assumed ones (`Issue.assumed`), which the data is checked against while the
job runs (`Report.assumed` in Python, #575), and those that rest on one
(`Report.restsOnSums`). -/
def Report.allProved (r : Report) : Bool :=
  r.ensures.flatten.all (·.2.1) && r.keys.all (·.2) &&
    !r.issues.any fun p => p.1.isError && !p.1.assumed && !r.restsOnSums.contains p

/-- Is every entry of `j` a list of column positions? `natLists` reads only
such a list: a name in place of a position would drop out of it and leave a
shorter key, the empty key at worst (#4475, X17), so `parse` refuses it. -/
def natListsOk (j : Json) : Bool :=
  ((j.getArr?).toOption.getD #[]).all fun k =>
    ((k.getArr?).toOption.map (·.all ((·.getNat?.toOption.isSome)))).getD false

#guard natListsOk (Json.arr #[Json.arr #[(0 : Nat), (2 : Nat)]])
#guard !natListsOk (Json.arr #[Json.arr #["x"]])
#guard !natListsOk (Json.arr #["x"])

def natLists (j : Json) : List (List Nat) :=
  ((j.getArr?).toOption.getD #[]).toList.map fun k =>
    ((k.getArr?).toOption.getD #[]).toList.filterMap fun c => (c.getNat?).toOption

/-- The range conditions of a table's entry of `"ranges"`. -/
def rangeConds (j : Json) : List RangeCond :=
  ((j.getArr?).toOption.getD #[]).toList.filterMap fun r => do
    pure ⟨(← (r.getObjValAs? (Array Nat) "by").toOption).toList,
      ← (r.getObjValAs? Nat "lo").toOption, ← (r.getObjValAs? Nat "hi").toOption⟩

/-- One side of a foreign key: its column positions, or a bare position as
0.x manifests wrote it. -/
def fkParts (j : Json) : Option (List Nat) :=
  match j.getNat?.toOption with
  | some n => some [n]
  | none => j.getArr?.toOption.bind (·.toList.mapM (·.getNat?.toOption))

/-- The foreign keys of one-column entries. `ForeignKeys` states one column per
key, so a composite entry (#2223) is skipped: it is still checked on the
data, and a hypothesis left out assumes less. -/
def foreignKeys (j : Json) : ForeignKeys := fun t =>
  (((j.getObjVal? t).toOption.bind (·.getArr?.toOption)).getD #[]).toList.filterMap fun fk =>
    match fk.getArr?.toOption.map Array.toList with
    | some [c, s, p] =>
      match fkParts c, s.getStr?.toOption, fkParts p with
      | some [c], some s, some [p] => some (c, s, p)
      | some (_ :: _ :: _), some _, some (_ :: _ :: _) => none  -- composite: skipped
      | _, _, _ => none
    | _ => none

#guard foreignKeys ((Json.parse
    "{\"t\": [[[0], \"u\", [1]], [2, \"u\", 3], [[0, 1], \"u\", [1, 2]]]}").toOption.getD .null)
    "t" == [(0, "u", 1), (2, "u", 3)]

variable [Boxes.Ambient]
/-- The predicates `r` implies on each base table it reads (`Rel.need` from
the root), as column bounds, one list per abstract row; tables where an
abstract row bounds no column are left out (their predicate is TRUE). -/
def impliedOf (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (r : Rel) :
    List (String × List (List (Nat × Bound))) :=
  r.tables.eraseDups.filterMap fun t =>
    match Rel.need cat A F t (.lit (.bool true)) r with
    | some Es =>
      let bs := Es.map fun E => (envBounds E).map fun (j, _, b) => (j, b)
      if bs.isEmpty || bs.any (·.isEmpty) then none else some (t, bs)
    | none => none

/-- A plan of a request: a front end's, unless the request says otherwise. -/
def parseJsonPlan (j : Json) (form : Parse.PlanForm := .frontEnd) : Except String Plan :=
  parsePlan j.compress form

def rowCaps (j : Json) : String → Option Nat := fun t =>
  (j.getObjValAs? Nat t).toOption

/-- The bounds on rows per key of each table (`sv.rows_per`). -/
def rowsPer (j : Json) : String → List (List Nat × Nat) := fun t =>
  (((j.getObjVal? t).toOption.bind (·.getArr?.toOption)).getD #[]).toList.filterMap fun e =>
    match e.getArr?.toOption.map Array.toList with
    | some [k, n] => do
      let n ← n.getNat?.toOption
      pure (((k.getArr?).toOption.getD #[]).toList.filterMap (·.getNat?.toOption), n)
    | _ => none

/-- The operator of a relation, as the report names it. -/
def opName : Rel → String
  | .read t => s!"read {t}"
  | .values _ _ => "values"
  | .filter _ _ => "filter"
  | .project _ _ => "project"
  | .emit _ _ => "emit"
  | .cross _ _ => "cross"
  | .join _ _ .inner _ => "join"
  | .join _ _ .left _ => "left join"
  | .fetch _ _ _ => "fetch"
  | .unionAll _ _ => "union all"
  | .window _ _ _ _ => "window"
  | .semi _ _ false _ => "semi join"
  | .semi _ _ true _ => "anti join"
  | .orderBy _ _ => "order by"
  | .distinct _ => "distinct"
  | .aggregate _ _ _ => "aggregate"
  | .unnest _ _ => "unnest"

/-- Each relation of `r` in pre-order, with its depth, its row bound on
the capped plan, an aggregate's bound on the rows of a group, and the bound
on its rows' data size at its kinds (`AVal.rowMax`, `Rel.bytes_le_capped_all`;
`none` where the parser's kinds don't cover its columns). Returns `r`'s lane
too, so each node's description comes from its inputs' (`Rel.laneStep`,
`Rel.lane_eq`: its `env` is `Rel.aeval` with `T = .none`) and the pass stays
linear in the plan, where an `aeval` per node would be quadratic in its depth. -/
def relationBoundsLane (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (caps : String → Option Nat)
    (P : String → List (List Nat × Nat)) (tables : Tables) (d : Nat) (r : Rel) :
    Rel.Lane × List RelationBound :=
  let (la, lb, rest) : Rel.Lane × Rel.Lane × List RelationBound := match r with
    | .read _ | .values _ _ => (default, default, [])
    | .filter i _ | .project i _ | .emit i _ | .fetch i _ _ | .window i _ _ _ | .orderBy i _
    | .distinct i | .aggregate i _ _ | .unnest i _ =>
      let (l, xs) := relationBoundsLane cat A F K caps P tables (d + 1) i
      (l, default, xs)
    | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ =>
      let (l₁, xs₁) := relationBoundsLane cat A F K caps P tables (d + 1) a
      let (l₂, xs₂) := relationBoundsLane cat A F K caps P tables (d + 1) b
      (l₁, l₂, xs₁ ++ xs₂)
  let lane := r.laneStep cat A F .none false false (fun _ => 0) la lb
  let group := match r with
    | .aggregate i gs _ =>
      let c := i.capped cat A F K caps
      let g := c.groupRows cat A F K P gs
      match g, c.maxRows with
      | some a, some b => some (min a b)
      | some a, none => some a
      | none, b => if gs.isEmpty then b else none
    | _ => none
  let ks := r.kinds tables
  let bytes := if ks.length == lane.arity then AVal.rowMax ks lane.env else none
  let here : RelationBound :=
    { op := opName r, depth := d, rows := (r.capped cat A F K caps).maxRows, groupRows := group,
      rowBytes := bytes }
  (lane, here :: rest)

/-- `relationBoundsLane`'s relations. -/
def relationBounds (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (caps : String → Option Nat)
    (P : String → List (List Nat × Nat)) (tables : Tables) (d : Nat) (r : Rel) :
    List RelationBound :=
  (relationBoundsLane cat A F K caps P tables d r).2

/-- The relations of `r` in pre-order, as `relationBounds` lists them. -/
def preorder (r : Rel) : List Rel :=
  r :: match r with
    | .read _ | .values _ _ => []
    | .filter i _ | .project i _ | .emit i _ | .fetch i _ _ | .window i _ _ _ | .orderBy i _
    | .distinct i | .aggregate i _ _ | .unnest i _ => preorder i
    | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => preorder a ++ preorder b

/-- What `placesFrom` lists below an emit over `a` (`P` is `placesFrom`): at a
credited as-of site (`Rel.asofCredit`, #4675), `site` of its inputs at the
emit's index and the inputs' places, none from the site's interior, whose
numbering's ties are names only; below any other emit, `a`'s places. -/
def asofPlaces {α : Type} (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (site : Rel → Rel → List α) (P : Nat → Rel → List (Nat × String × α))
    (n : Nat) (a : Rel) (m : List Nat) : List (Nat × String × α) :=
  match a with
  | .filter (.emit (.project (.window (.join (.emit (.project (.window l [] _ [.rowNumber]) _) _)
      rt _ _) [_] [_] [.rowNumber]) _) _) _ =>
    if Rel.asofCredit cat A F K a m then
      (site l rt).map (n, "emit", ·) ++ P (n + 9) l ++ P (n + 9 + (preorder l).length) rt
    else P (n + 1) a
  | _ => P (n + 1) a

/-- `here`'s reasons at relation `r`, at index `n`: the index, the operator and
the reason. -/
@[simp] def hereAt {α : Type} (here : Rel → List α) (n : Nat) (r : Rel) : List (Nat × String × α) :=
  (here r).map (n, opName r, ·)

/-- `here`'s reasons at each relation of `r`, from index `n` of `preorder`:
the relation's index, its operator and the reason. Inside a credited as-of
site, `site` of its inputs instead (`asofPlaces`). The indices are
`preorder r`'s, so a site's places keep their numbers. -/
def placesFrom {α : Type} (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (here : Rel → List α) (site : Rel → Rel → List α) :
    Nat → Rel → List (Nat × String × α)
  | n, .read t => hereAt here n (.read t)
  | n, .values k rows => hereAt here n (.values k rows)
  | n, .filter a c => hereAt here n (.filter a c) ++ placesFrom cat A F K here site (n + 1) a
  | n, .project a es => hereAt here n (.project a es) ++ placesFrom cat A F K here site (n + 1) a
  | n, .fetch a o c => hereAt here n (.fetch a o c) ++ placesFrom cat A F K here site (n + 1) a
  | n, .window a p s f =>
    hereAt here n (.window a p s f) ++ placesFrom cat A F K here site (n + 1) a
  | n, .orderBy a k => hereAt here n (.orderBy a k) ++ placesFrom cat A F K here site (n + 1) a
  | n, .distinct a => hereAt here n (.distinct a) ++ placesFrom cat A F K here site (n + 1) a
  | n, .aggregate a g ms =>
    hereAt here n (.aggregate a g ms) ++ placesFrom cat A F K here site (n + 1) a
  | n, .unnest a c => hereAt here n (.unnest a c) ++ placesFrom cat A F K here site (n + 1) a
  | n, .emit a m =>
    let below := placesFrom cat A F K here site (n + 1) a
    hereAt here n (.emit a m) ++ match a with
    | .filter (.emit (.project (.window (.join (.emit (.project (.window l [] _ [.rowNumber]) _) _)
        rt _ _) [_] [_] [.rowNumber]) _) _) _ =>
      if Rel.asofCredit cat A F K a m then
        (site l rt).map (n, "emit", ·) ++ placesFrom cat A F K here site (n + 9) l ++
          placesFrom cat A F K here site (n + 9 + (preorder l).length) rt
      else below
    | _ => below
  | n, .cross a b => hereAt here n (.cross a b) ++ placesFrom cat A F K here site (n + 1) a ++
      placesFrom cat A F K here site (n + 1 + (preorder a).length) b
  | n, .join a b ty on =>
    hereAt here n (.join a b ty on) ++ placesFrom cat A F K here site (n + 1) a ++
      placesFrom cat A F K here site (n + 1 + (preorder a).length) b
  | n, .unionAll a b => hereAt here n (.unionAll a b) ++ placesFrom cat A F K here site (n + 1) a ++
      placesFrom cat A F K here site (n + 1 + (preorder a).length) b
  | n, .semi a b an on =>
    hereAt here n (.semi a b an on) ++ placesFrom cat A F K here site (n + 1) a ++
      placesFrom cat A F K here site (n + 1 + (preorder a).length) b

theorem placesFrom_emit {α : Type} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {K : TableCond} {here : Rel → List α} {site : Rel → Rel → List α}
    (n : Nat) (a : Rel) (m : List Nat) :
    placesFrom cat A F K here site n (.emit a m) = hereAt here n (.emit a m) ++
      asofPlaces cat A F K site (placesFrom cat A F K here site) n a m := by
  unfold asofPlaces
  split
  · rfl
  · next hn =>
    simp [placesFrom]

theorem asofPlaces_of_not {α : Type} {cat : Catalog} {A : String → List AVal}
    {F : String → List Fact} {K : TableCond} {site : Rel → Rel → List α}
    {P : Nat → Rel → List (Nat × String × α)} {n : Nat} {a : Rel} {m : List Nat}
    (hc : Rel.asofCredit cat A F K a m = false) : asofPlaces cat A F K site P n a m = P (n + 1) a := by
  unfold asofPlaces
  split
  · simp [hc]
  · rfl

/-- What the measure `m` leaves open when `Measure.detIn` fails: rows that
tie in its order (`Measure.mode_signed_zero_open` for doubles that tie), a
double between two neighbours (`contAllowed`), or a function of its values
that is not proved (`AggFn.orderFree` lists the proved ones). -/
def measureTies (m : Measure) : String :=
  if m.fn.sorts then
    s!"{m.render} over rows that tie in its ORDER BY: no key among the group's and the " ++
      "order's columns, and its argument is not among the order's columns or holds doubles"
  else if m.fn matches .quantile true _ _ then
    s!"{m.render}: any double between the two neighbours"
  else s!"{m.render}: not proved a function of its values"

/-- Which member of a class of doubles (`0.0` and `-0.0`, the NaNs, D31), and the
tie-down that fixes it (`tieDownSql`, ruling 301): a projection of it above the
pick makes the column exact (`Rel.fixedCols`). -/
def doublesTies (what col : String) : String :=
  s!"{what} keeps any member of a class of doubles (0.0 and -0.0, the NaNs); a " ++
    s!"projection above it fixes the member: {tieDownSql "c"}, with c {col}"

/-- What the relation `r` leaves open beyond its inputs: each check of
`Rel.detPlan` at `r` that fails (`tiesIn_eq_nil`). -/
def tiesHere (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → List (String × String)
  | .distinct r =>
    if (r.aeval cat A F .none).all AVal.noDoubles then [] else [("class", doublesTies "DISTINCT" "each double column")]
  | .window r part sort fns =>
    (if Rel.windowDetAt cat A F K r part sort fns then [] else
      let fs := ", ".intercalate ((fns.filter (!·.orderFree)).map WinFn.render)
      [("tie", s!"{fs} over rows that tie in PARTITION BY {part.map (s!"${·}")} ORDER BY " ++
        s!"{sort.map (s!"${·.col}")}, with no key among those columns")]) ++
      (fns.filter fun f => !WinFn.pickFixed cat A F r f).map fun f =>
        ("class", doublesTies f.render s!"the column of {f.render}")
  | .aggregate r gs ms =>
    let env := r.aeval cat A F .none
    (gs.filter fun g => !(g.abs env).noDoubles).map
        (fun g => ("class", doublesTies s!"GROUP BY {g.render}" s!"the column of {g.render}" ++
          "; a tie-down below the aggregate is not carried through its keys (#2949)")) ++
      -- A measure that only picks a member of a class says so, its one open place.
      (ms.filter fun m => !Measure.detIn cat A F K r gs m && Measure.pickFixed cat A F r m).map
        (("tie", measureTies ·)) ++
      (ms.filter fun m => !Measure.pickFixed cat A F r m).map fun m =>
        ("class", doublesTies m.render s!"the column of {m.render}")
  | .fetch (.orderBy i keys) _ _ =>
    if Rel.fetchTotalAt cat A F K i keys then [] else
      if keys.any (·.clustered) then
        [("tie", s!"ORDER BY {keys.map (s!"${·.col}")} clusters its groups in any order")]
      else
        [("tie", s!"the rows it takes tie in ORDER BY {keys.map (s!"${·.col}")}, with no key " ++
          "among those columns")]
  | .fetch _ _ _ => [("tie", "the rows it takes have no ORDER BY")]
  | _ => []

/-- **The reasons are the flag's**: `r` leaves nothing open
(`Rel.detPlan`) exactly where no relation of it names a reason. -/
theorem tiesIn_eq_nil (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) :
    ∀ (n : Nat) (r : Rel),
      placesFrom cat A F K (tiesHere cat A F K) (fun _ _ => []) n r = [] ↔ r.detPlan cat A F K = true
  | _, .read _ | _, .values _ _ => by simp [placesFrom, tiesHere, Rel.detPlan]
  | n, .filter r _ | n, .project r _ | n, .orderBy r _ | n, .unnest r _ => by
    simp [placesFrom, tiesHere, Rel.detPlan, tiesIn_eq_nil cat A F K (n + 1) r]
  | n, .emit a m => by
    rw [placesFrom_emit, show hereAt (tiesHere cat A F K) n (.emit a m) = [] from rfl,
      List.nil_append, Rel.detPlan_emit]
    cases hc : Rel.asofCredit cat A F K a m
    · rw [asofPlaces_of_not hc, Rel.asofDet_of_not hc, Bool.or_false]
      exact tiesIn_eq_nil cat A F K (n + 1) a
    · -- A credited as-of site: its inputs' places (#4675).
      obtain ⟨l, lsort, les, lm, rt, ty, on, c', kk, ps, em, cond, rfl⟩ := Rel.asofCredit_shape hc
      have hs := Rel.sizeOf_lt_asofChain l lsort les lm rt ty on c' kk ps em cond m
      have hin : (Rel.asofChain l lsort les lm rt ty on c' kk ps em cond).detPlan cat A F K = true →
          l.detPlan cat A F K = true ∧ rt.detPlan cat A F K = true := fun h =>
        Rel.asofChain_inputs_det (Rel.detClass_of_detPlan h)
      rw [asofPlaces, Rel.asofDet_chain]
      simp only [hc, ↓reduceIte, List.map_nil, List.nil_append, List.append_eq_nil_iff,
        tiesIn_eq_nil cat A F K (n + 9) l, tiesIn_eq_nil cat A F K _ rt, Bool.true_and,
        Bool.or_eq_true, Bool.and_eq_true]
      exact ⟨Or.inr, fun h => h.elim hin id⟩
  | n, .distinct r => by
    cases h : (r.aeval cat A F .none).all AVal.noDoubles <;>
      simp [placesFrom, tiesHere, Rel.detPlan, tiesIn_eq_nil cat A F K (n + 1) r, h]
  | n, .window r part sort fns => by
    cases h : Rel.windowDetAt cat A F K r part sort fns <;>
      simp [placesFrom, tiesHere, Rel.detPlan, tiesIn_eq_nil cat A F K (n + 1) r, h,
        List.filter_eq_nil_iff, List.all_eq_true, and_comm]
  | n, .aggregate r gs ms => by
    simp only [placesFrom, hereAt, tiesHere, Rel.detPlan, List.append_eq_nil_iff,
      List.map_eq_nil_iff, List.filter_eq_nil_iff, tiesIn_eq_nil cat A F K (n + 1) r,
      Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true', Bool.not_eq_false]
    constructor
    · rintro ⟨⟨⟨hg, hm⟩, hmm⟩, hd⟩
      refine ⟨⟨⟨hd, fun m h => ?_⟩, hg⟩, hmm⟩
      cases hdm : Measure.detIn cat A F K r gs m
      · exact absurd ⟨hdm, hmm m h⟩ (hm m h)
      · rfl
    · rintro ⟨⟨⟨hd, hm⟩, hg⟩, hmm⟩
      exact ⟨⟨⟨hg, fun m h ⟨hf, _⟩ => by rw [hm m h] at hf; cases hf⟩, hmm⟩, hd⟩
  | n, .fetch (.orderBy i keys) _ _ => by
    cases h : Rel.fetchTotalAt cat A F K i keys <;> cases h' : keys.any (·.clustered) <;>
      simp [placesFrom, tiesHere, Rel.detPlan, tiesIn_eq_nil cat A F K (n + 1 + 1) i, h, h']
  | n, .fetch (.read _) _ _ | n, .fetch (.values _ _) _ _ | n, .fetch (.filter _ _) _ _
  | n, .fetch (.project _ _) _ _ | n, .fetch (.emit _ _) _ _ | n, .fetch (.cross _ _) _ _
  | n, .fetch (.join _ _ _ _) _ _ | n, .fetch (.fetch _ _ _) _ _ | n, .fetch (.unionAll _ _) _ _
  | n, .fetch (.window _ _ _ _) _ _ | n, .fetch (.semi _ _ _ _) _ _ | n, .fetch (.distinct _) _ _
  | n, .fetch (.aggregate _ _ _) _ _ | n, .fetch (.unnest _ _) _ _ => by
    simp [placesFrom, tiesHere, Rel.detPlan]
  | n, .cross a b | n, .join a b _ _ | n, .unionAll a b | n, .semi a b _ _ => by
    simp [placesFrom, tiesHere, Rel.detPlan, tiesIn_eq_nil cat A F K (n + 1) a,
      tiesIn_eq_nil cat A F K _ b]
termination_by _ r => sizeOf r

/-- Where `r` leaves the order of ties open: each relation's index in
`preorder r`, its operator and what is open. -/
def tiePlaces (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) : List (Nat × String × String × String) :=
  placesFrom cat A F K (tiesHere cat A F K) (fun _ _ => []) 0 r

theorem tiePlaces_eq_nil (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) :
    tiePlaces cat A F K r = [] ↔ r.detPlan cat A F K = true :=
  tiesIn_eq_nil cat A F K 0 r

/-- A double `SUM` or `AVG` whose zero the engine's order of additions picks
(`AggFn.zeroOpen`, ruling 411), and the tie-down that fixes it (ruling 301).
The suggestion tests for NaN too: a column without its flag is read up to its
class (`Row.view`), which holds both zeros and the NaNs, so the `ELSE` passes a
member through only where both are ruled out (`Expr.fixedIn`). -/
def zeroTies (what col : String) : String :=
  s!"{what} gives -0.0 or 0.0 by the engine's order of additions; a projection above " ++
    s!"it fixes the zero: {tieDownSql "c"}, with c {col}"

/-- The open zeros of the relation `r` itself (`Rel.zeroFree`). -/
def zerosHere : Rel → List (String × String)
  | .aggregate _ _ ms => (ms.filter (·.fn.zeroOpen)).map fun m =>
      ("zero", zeroTies m.render s!"the column of {m.render}")
  | .window _ _ _ fns => (fns.filter (·.zeroOpen)).map fun f =>
      ("zero", zeroTies f.render s!"the column of {f.render}")
  | _ => []

omit [Boxes.Ambient] in
/-- **The zero places are the flag's**: `r` computes no open zero
(`Rel.zeroFree`) exactly where no relation of it names one. -/
theorem zerosIn_eq_nil : ∀ r : Rel, (preorder r).flatMap zerosHere = [] ↔ r.zeroFree = true
  | .read _ | .values _ _ => by simp [preorder, zerosHere, Rel.zeroFree]
  | .filter r _ | .project r _ | .emit r _ | .orderBy r _ | .unnest r _ | .distinct r
  | .fetch r _ _ => by
    simp [preorder, zerosHere, Rel.zeroFree, zerosIn_eq_nil r]
  | .window r _ _ _ => by
    simp [preorder, zerosHere, Rel.zeroFree, zerosIn_eq_nil r, List.filter_eq_nil_iff, and_comm]
  | .aggregate r _ _ => by
    simp [preorder, zerosHere, Rel.zeroFree, zerosIn_eq_nil r, List.filter_eq_nil_iff, and_comm]
  | .cross a b | .join a b _ _ | .unionAll a b | .semi a b _ _ => by
    simp [preorder, zerosHere, Rel.zeroFree, zerosIn_eq_nil a, zerosIn_eq_nil b]

/-- Where `r` leaves a zero to the engine (`zerosHere`), as `tiePlaces` lists
its places: each relation's index in `preorder r`, its operator, `"zero"` and
what is open. -/
def zeroPlaces (r : Rel) : List (Nat × String × String × String) :=
  (preorder r).zipIdx.flatMap fun (n, i) => (zerosHere n).map fun (k, w) => (i, opName n, k, w)

omit [Boxes.Ambient] in
/-- No zero place exactly where `r` computes no open zero. -/
theorem zeroPlaces_eq_nil (r : Rel) : zeroPlaces r = [] ↔ r.zeroFree = true := by
  rw [← zerosIn_eq_nil]
  simp only [zeroPlaces, List.flatMap_eq_nil_iff, List.map_eq_nil_iff, Prod.forall]
  constructor
  · intro h n hn
    obtain ⟨i, hi, he⟩ := List.getElem_of_mem hn
    exact h n i (List.mem_zipIdx_iff_getElem?.mpr (by rw [List.getElem?_eq_getElem hi, he]))
  · intro h n i hi
    exact h n (List.mem_of_getElem? (List.mem_zipIdx_iff_getElem?.mp hi))

/-- Where `r` leaves its result open at the exact level: its ties and class
picks (`tiePlaces`), then its open zeros (`zeroPlaces`). -/
def exactPlaces (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) : List (Nat × String × String × String) :=
  tiePlaces cat A F K r ++ zeroPlaces r

theorem exactPlaces_eq_nil (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) :
    exactPlaces cat A F K r = [] ↔ (r.detPlan cat A F K && r.zeroFree) = true := by
  rw [exactPlaces, List.append_eq_nil_iff, tiePlaces_eq_nil, zeroPlaces_eq_nil, Bool.and_eq_true]

/-- A column's kind as an observation sees it (`ColKind`). -/
def colKindOf : Kind → ColKind
  | .float => .double
  | .time => .timestamp
  | .str => .string
  | .dec _ _ => .decimal
  | _ => .other

/-- Might a column of this kind hold a list (at any depth)? `other` and
`opaque` count: the checker does not know their type, and an opaque map holds
one (D67). -/
def mayHoldList : Kind → Bool
  | .list _ | .struct _ | .other | .opaque => true
  | _ => false

-- The two theorems belong to `Substrait`, beside the ones they extend.
end Substrait.ContractCheck

namespace Substrait
variable [Boxes.Ambient]

omit [Boxes.Ambient] in
/-- A value of a kind that holds no list is flat. -/
theorem Value.flat_of_hasKind {k : Kind} {v : Value} (hv : v.hasKind k = true)
    (hk : ContractCheck.mayHoldList k = false) : v.Flat = true := by
  cases v <;> cases k <;> simp_all [Value.hasKind, Value.Flat, ContractCheck.mayHoldList]

/-- **What `postIgnores` spares of `"elements"` is sound** (#2005). On rows of
the plan's kinds `ks` (`Row.HasKinds`, which `Rel.kinds_sound` gives a
well-kinded plan's output), a postcondition is robust under `q` when `q`
coarsens none of its components but zeros and the order of elements, and the
order of elements only where no column it reads other than through
`cardinality` or `isNull` (`Expr.listCols`) may hold a list: the `listy` test of `postIgnores`. -/
theorem Expr.robust_of_kinds {q : Obs} {ctx : ObsCtx} {e : Expr} {ks : List Kind}
    (h : (e.dependsC ctx).all (fun c => c == "zeros" || c == "elements" || !q.coarsens c) = true)
    (hl : q.coarsens "elements" = true →
      (e.listCols.any fun c => ContractCheck.mayHoldList (ks.getD c .other)) = false)
    {r r' : Row} (hk : Row.HasKinds ks r) (hr : Row.DoubleCodes ctx r)
    (hr' : Row.DoubleCodes ctx r') (he : Row.Equiv q ctx r r')
    (ht : (e.eval r).isTrue = true) : (e.eval r').isTrue = true :=
  Expr.robust_of_depends_flat h (fun hq i hi => Value.flat_of_hasKind (hk i) <| by
    have := hl hq
    simp only [List.any_eq_false, Bool.not_eq_true] at this
    exact this i hi) hr hr' he ht

end Substrait

namespace Substrait.ContractCheck

open Lean (Json)
open Parse
variable [Boxes.Ambient]

/-- The columns of a plan `T.select(c, …)`, as expressions over `T`'s
output, with `T`'s column kinds; `none` for another shape. -/
def postExprs (cat : Catalog) (tables : Tables) : Rel → Option (List Expr × List Kind)
  | .emit (.project t es) m =>
    let n := t.arity cat
    some (m.map fun j => if j < n then .field j else es.getD (j - n) (.lit .null), t.kinds tables)
  | .project t es => some ((List.range (t.arity cat)).map .field ++ es, t.kinds tables)
  | _ => none

/-- What each postcondition column's value depends on (`Expr.depends`). -/
def postDepends (cat : Catalog) (tables : Tables) (r : Rel) (n : Nat) :
    List (Option (List String)) :=
  match postExprs cat tables r with
  | some (es, ks) =>
    if es.length != n then List.replicate n none else
      let ctx : ObsCtx := { kind := fun i => colKindOf (ks.getD i .other) }
      es.map fun e => some (e.depends ctx).eraseDups
  | none => List.replicate n none

/-- Where the reference leaves column `j` of `r` open (D1): `"picks"` for
`FIRST`, `LAST` or `ARBITRARY` without an order, `"elements"` for `collect`
or `STRING_AGG` without one, traced through projections, emits, filters and
sorts to its aggregate. -/
def _root_.Substrait.Rel.openCol (cat : Catalog) : Rel → Nat → Option String
  | .aggregate _ gs ms, j =>
    if j < gs.length then none else
    match ms[j - gs.length]? with
    | some m =>
      if !m.sort.isEmpty then none else
      match m.fn with
      | .pick _ => some "picks"
      | .collect | .concat _ => some "elements"
      | _ => none
    | none => none
  | .project r es, j =>
    if j < r.arity cat then r.openCol cat j else
    match es[j - r.arity cat]? with
    | some (.field i) => r.openCol cat i
    | _ => none
  | .emit r m, j => match m[j]? with
    | some i => r.openCol cat i
    | none => none
  | .filter r _, j | .orderBy r _, j | .fetch r _ _, j | .distinct r, j => r.openCol cat j
  | _, _ => none

/-- The columns `e` reads other than through a function that ignores the
order of a list's elements (`cardinality`, `list_contains`, `any_match`,
`all_match`). -/
def _root_.Substrait.Expr.bareCols (guarded : Bool) : Expr → List Nat
  | .lit _ => []
  | .field i => if guarded then [] else [i]
  | .un f a => a.bareCols (guarded || f == .cardinality)
  | .bin f a b =>
    let g := guarded || f == .listFn .contains
    a.bareCols g ++ b.bareCols g
  | .ifThen c t e => c.bareCols guarded ++ t.bareCols guarded ++ e.bareCols guarded
  | .hof f l b =>
    let g := guarded || f == .anyMatch || f == .allMatch
    l.bareCols g ++ (b.bareCols g).filterMap fun i => if i = 0 then none else some (i - 1)

/-- For each postcondition column, its open components (`Rel.openCol` of
the columns it reads, `"elements"` only where it reads the list bare) and
the observation's ignored components it depends on, but for `"zeros"`
(`Expr.robust_of_depends_canon`) and `"floats"` under the plan's bound or an
`approx` condition (`floatsOk`). `"elements"` stays where the condition reads
a column that may hold a list (`mayHoldList`) other than as the argument of
`cardinality` or `isNull` (`Expr.listCols`): the checker spares it only where every such
column holds no list, which `Expr.robust_of_kinds` proves sound on rows of the
plan's kinds (#2005). -/
def postIgnores (cat : Catalog) (tables : Tables) (r : Rel) (n : Nat) (coarsens : List String)
    (floatsOk : Bool) : List (Option (List String × List String)) :=
  match postExprs cat tables r with
  | some (es, ks) =>
    if es.length != n then List.replicate n none else
      let ctx : ObsCtx := { kind := fun i => colKindOf (ks.getD i .other) }
      let t := match r with
        | .emit (.project t _) _ | .project t _ => t
        | _ => r
      es.map fun e =>
        let bare := e.bareCols false
        let opened := (e.cols.filterMap fun c => match t.openCol cat c with
          | some "elements" => if bare.contains c then some "elements" else none
          | o => o).eraseDups
        let base := (e.dependsC ctx).eraseDups.filter fun c =>
          c != "zeros" && c != "elements" && coarsens.contains c && !(c == "floats" && floatsOk)
        -- A lens that ignores the order of a list's elements ignores it in
        -- every list the condition reads but through `cardinality` and `isNull` (#2005,
        -- #6349): a position (`list_position(l, a) = 1`) changes between lens-equal results,
        -- a length and a NULL do not (`Expr.eval_congr_seesNoOrder`). Only a column
        -- that cannot hold a list is spared.
        let listy := coarsens.contains "elements" &&
          e.listCols.any fun c => mayHoldList (ks.getD c .other)
        some (opened, if listy then base ++ ["elements"] else base)
  | none => List.replicate n none

/-- A postcondition's ignored components: its open ones first (none where
`noOpen`: windows order totally, or the transformation is SQL), then the
observation's. -/
def combineIgnores (noOpen : Bool) (pre : List (Option (List String × List String))) :
    List (Option (List String)) :=
  pre.map fun o => o.map fun p =>
    let op : List String := if noOpen then [] else p.1
    op ++ p.2.filter fun c => !op.contains c

/-- The component of an observation that a column of this kind falls under, where the observation
may coarsen it: `none` for integers, booleans, dates and times of day, whose values it compares
exactly. A list, a struct and `other` count as `"elements"` (`mayHoldList`). -/
def kindComponent : Kind → Option String
  | .float => some "floats"
  | .time | .timeTz | .timeNs | .timeTzNs => some "timestamps"
  | .str => some "strings"
  | .dec _ _ => some "decimals"
  | .int | .bool | .date | .tod => none
  | _ => some "elements"

/-- What a table condition reading columns `reads` of the transformation `r` depends on (#1071):
the open aggregate columns among them (none where `noOpen`: windows order totally, or the
transformation is SQL), and, apart from those, the components the observation ignores that their kinds fall under:
not `"rows"`, `"zeros"` or `"errors"`, and not `"floats"` under the plan's bound or a
tolerance (`floatsOk`). `none` reads every column. -/
def tableIgnores (cat : Catalog) (tables : Tables) (r : Rel) (coarsens : List String)
    (floatsOk noOpen : Bool) (reads : Option (List Nat)) : List String × List String :=
  let ks := r.kinds tables
  let cols := reads.getD (List.range ks.length)
  let opened : List String := if noOpen then [] else (cols.filterMap (r.openCol cat)).eraseDups
  let ignored := (cols.filterMap fun j => kindComponent (ks.getD j .other)).eraseDups.filter fun c =>
    coarsens.contains c && c != "rows" && c != "zeros" && c != "errors" &&
      !(c == "floats" && floatsOk)
  (opened, ignored)

/-- The issues' expressions under an `AND` or `OR` of the plan. -/
def issuesUnderAndOr (transform : Option Plan) (issues : List (Issue × Expr)) : List Expr :=
  match transform with
  | some p =>
    let all := p.root.allExprs
    issues.filterMap fun (_, e) => if all.any (e.underAndOr ·) then some e else none
  | none => []

/-- A postcondition as `parse` reads it from its plan in `ensures`: the
condition columns it projects over the transformation's output and the
columns it keeps (#1484, finding 2). The checker builds the postcondition's
plan over the transformation itself (`Post.plan`), so the plan it proves is
the transformation's by construction. -/
structure Post where
  exprs : List Expr
  mapping : List Nat
  names : List String

/-- Postcondition `p`'s plan over the transformation `T`: `p`'s conditions
projected over `T`'s output, `p`'s columns kept. -/
def Post.plan (T : Plan) (p : Post) : Plan :=
  { root := .emit (.project T.root p.exprs) p.mapping, names := p.names, tables := T.tables }

/-- The postcondition a plan of `ensures` states over the transformation `T`:
the plan must project its conditions over a relation equal to `T`'s root
(`==`; the checker then builds the plan from `T` itself, `Post.plan`, so no
law of `==` is trusted). `k` numbers it in messages. -/
def postOf (T : Plan) (k : Nat) (q : Plan) : Except String Post :=
  match q.root with
  | .emit (.project r es) m =>
    if r == T.root then .ok { exprs := es, mapping := m, names := q.names }
    else .error s!"postcondition {k} does not select from the transformation"
  | _ => .error s!"postcondition {k} is not a selection of conditions over the transformation"

/-- For each column a postcondition plan outputs (`m`, over the
transformation's columns `t.1` and then the conditions `es`), the issues its
condition may raise on a row the analysis allows (`Expr.mayIssues`, under the
transformation's values and facts `t`) that the profile counts (`keep`). A
column of the transformation itself has none here: its issues are the
transformation's, which the report lists. -/
def raisesOf (keep : Issue → Bool) (es : List Expr) (m : List Nat) (t : List AVal × List Fact) :
    List (List (Issue × Expr)) :=
  m.map fun j => if j < t.1.length then [] else
    ((es.getD (j - t.1.length) (.lit .null)).mayIssues t.1 t.2).filter (keep ·.1)

/-- For each column of a postcondition plan, whether its condition raises on
no row (`raisesOf`). -/
def safeCols (keep : Issue → Bool) (es : List Expr) (m : List Nat) (t : List AVal × List Fact) :
    List Bool :=
  (raisesOf keep es m t).map (·.isEmpty)

/-- `env` with every column that is not `safe` read as `AVal.top`: a condition
that may raise is proved TRUE on no row (#4469). -/
def maskIssues (env : List AVal) (safe : List Bool) : List AVal :=
  env.mapIdx fun i a => if safe.getD i true then a else AVal.top

omit [Boxes.Ambient] in
theorem AVal.top_not_certainlyTrue : AVal.top.certainlyTrue = false := by decide

omit [Boxes.Ambient] in
/-- A masked environment proved TRUE throughout is the environment itself
proved TRUE throughout: `AVal.top` is never `certainlyTrue`. -/
theorem maskIssues_all {env : List AVal} {safe : List Bool}
    (h : (maskIssues env safe).all AVal.certainlyTrue = true) :
    env.all AVal.certainlyTrue = true := by
  simp only [maskIssues, List.all_eq_true, List.mem_mapIdx] at h ⊢
  intro a ha
  obtain ⟨i, hi, rfl⟩ := List.getElem_of_mem ha
  have := h _ ⟨i, hi, rfl⟩
  split at this
  · exact this
  · rw [AVal.top_not_certainlyTrue] at this; cases this

omit [Boxes.Ambient] in
/-- A masked environment proved TRUE throughout has every column safe. -/
theorem maskIssues_safe {env : List AVal} {safe : List Bool}
    (h : (maskIssues env safe).all AVal.certainlyTrue = true) {i : Nat} (hi : i < env.length) :
    safe.getD i true = true := by
  simp only [maskIssues, List.all_eq_true, List.mem_mapIdx] at h
  have := h _ ⟨i, hi, rfl⟩
  split at this
  · assumption
  · rw [AVal.top_not_certainlyTrue] at this; cases this

/-- A postcondition's abstract values from the transformation's and the
facts its projections read (`Request.transformEnvIn`), a condition that may
raise read as `AVal.top` (`safeCols`). -/
def Post.envFrom (keep : Issue → Bool) (p : Post) (t : List AVal × List Fact) : List AVal :=
  maskIssues (p.mapping.map ((t.1 ++ p.exprs.map (·.absF t.1 t.2)).getD · AVal.top))
    (safeCols keep p.exprs p.mapping t)

/-- A `--contract` request as `parse` reads it: the transformation, the
postconditions over it, the precondition plans and the tables they read. Each
table's preconditions are the precondition plans' columns (`Request.pre`).
Everything `Request.check` analyses is a function of it (`check_proved_sound`
reads it). -/
structure Request where
  input : Json
  posts : List Post
  requires : List Plan
  transform : Option Plan
  tables : Tables

/-- The first table that `reads` reads under another schema than `tables` has
for it. Every read of a table declares the same column types, nullability and
names, since the entry in `tables` is the table's environment for every
analysis. The parser's own entries (`isInternalKey`; it refuses a plan's table
named so) are keyed by their contents, and it merges their schemas where reads
differ. -/
def schemaConflict (tables reads : Tables) : Option String :=
  (reads.find? fun (t, n, s) => !isInternalKey t &&
    (tables.lookup t).any fun (n₀, s₀) => n₀ != n || schemaShape s₀ != schemaShape s).map (·.1)

/-- Read a request: its plans, their tables (one schema per table), and the
preconditions, each plan a selection of conditions from one table. -/
def parse (input : Json) : Except String Request := do
  let ensures ← (← requestArr input "ensures").mapM parseJsonPlan
  let requires ← (← requestArr input "requires").mapM parseJsonPlan
  let transform ← match (input.getObjVal? "transform").toOption with
    | some j => some <$> parseJsonPlan j
    | none => pure none
  let posts ← match transform, ensures with
    | _, [] => pure []
    | some T, _ => (ensures.zip (List.range ensures.length)).mapM fun (q, k) => postOf T (k + 1) q
    | none, _ => throw "postconditions need the transformation (\"transform\")"
  let plans := ensures ++ requires ++ transform.toList
  -- A plan lists a table at each of its reads; the request keeps one entry per
  -- table, the first, which is the one `lookup` finds (#2873).
  let reads : Tables := plans.flatMap (·.tables)
  let tables : Tables := (reads.foldl (init := [])
    fun acc e => if acc.any (·.1 == e.1) then acc else e :: acc).reverse
  if let some t := schemaConflict tables reads then
    throw s!"table {t} has different schemas in different plans"
  -- Keys name columns by position (`natListsOk`).
  let keys := match (input.getObjVal? "keys").toOption with
    | some (.obj kvs) => kvs.toList
    | _ => []
  for (t, k) in keys do
    unless natListsOk k do throw s!"a key of table {t} is not a list of column positions"
  unless natListsOk ((input.getObjVal? "ensures_keys").toOption.getD (.arr #[])) do
    throw "a key in ensures_keys is not a list of column positions"
  -- Each precondition plan selects conditions from one table (`Request.pre`).
  for p in requires do
    if (p.root.colExprs (tablesCatalog tables)).isNone then
      throw "a precondition plan must only select from one table"
  return { input, posts, requires, transform, tables }

/-- One output column's type for the report: a decimal with its precision and
scale, an integer with its width in bits (`Rel.outBits`), a list with that of the integers in
it, otherwise the kind's name. -/
def outputKindJson (k : Write.WKind) (bits : Nat) : Json := match k with
  | .dec p s => Json.mkObj [("kind", "dec"), ("precision", Lean.toJson p), ("scale", Lean.toJson s)]
  | .int => Json.mkObj [("kind", "int"), ("bits", Lean.toJson bits)]
  | .float => Json.mkObj [("kind", "float")]
  | .str => Json.mkObj [("kind", "str")]
  | .bool => Json.mkObj [("kind", "bool")]
  | .date => Json.mkObj [("kind", "date")]
  | .time => Json.mkObj [("kind", "time")]
  | .instant => Json.mkObj [("kind", "instant")]
  -- Nanoseconds (D61): the run's types keep their precision.
  | .timeNs => Json.mkObj [("kind", "timeNs")]
  | .instantNs => Json.mkObj [("kind", "instantNs")]
  | .interval => Json.mkObj [("kind", "interval")]
  | .tod => Json.mkObj [("kind", "tod")]
  | .list _ => Json.mkObj (("kind", "list") ::
      if bits == asDeclared then [] else [("bits", Lean.toJson bits)])
  | .struct _ => Json.mkObj [("kind", "struct")]
  | .other => Json.mkObj [("kind", "other")]

namespace Request

variable (R : Request)

def cat : Catalog := tablesCatalog R.tables

/-- Each precondition plan's position in `requires`, table and conditions
(`Rel.colExprs`), last first. `parse` refuses a plan that selects anything
else. -/
def preIdx : List (Nat × String × List Expr) :=
  (R.requires.zipIdx.filterMap fun (p, i) =>
    (p.root.colExprs R.cat).map fun (t, cs) => (i, t, cs)).reverse

/-- Each precondition plan's table and conditions, last first. -/
def pre : List (String × List Expr) := R.preIdx.map (·.2)

/-- The postcondition plans, each built over the transformation (`Post.plan`). -/
def ensures : List Plan := match R.transform with
  | some T => R.posts.map (·.plan T)
  | none => []

/-- Each table's declared schema, as abstract values. -/
def schemas (t : String) : List AVal :=
  let declared := (R.input.getObjVal? "text").toOption.bind (·.getObjVal? t |>.toOption)
  let flags (i : Nat) : List String :=
    match declared.bind fun d => (d.getObjVal? (toString i)).toOption with
    | some (.arr ks) => ks.toList.filterMap fun | .str k => some k | _ => none
    | _ => []
  match R.tables.lookup t with
  | some (_, s) => (schemaEnv s).zipIdx.map fun (a, i) =>
    -- A text column's declared facts (D43, D51), as trusted as its nullability.
    if !a.str then a else (flags i).foldl (fun a k => match k with
      | "plain" => { a with ascii := true, plain := true }
      | "ascii" => { a with ascii := true }
      | "upper_agreed" => { a with upperAgreed := true }
      | "lower_agreed" => { a with lowerAgreed := true }
      | _ => a) a
  | none => []

def preOf (t : String) : List Expr := (R.pre.filter (·.1 == t)).flatMap (·.2)

/-- For each condition of `preOf t`, in its order, the position in `requires`
of the plan it comes from: a plan with several conditions stands on several. -/
def preIndicesOf (t : String) : List Nat :=
  (R.preIdx.filter (·.2.1 == t)).flatMap fun (i, _, cs) => cs.map fun _ => i

/-- **A table's check plan** (D4, ruling 482 K and L): the table's read with
its preconditions, `preOf t`, as its columns, in that order. -/
def tableCheck (t : String) : Rel :=
  .emit (.project (.read t) (R.preOf t))
    ((List.range (R.preOf t).length).map ((R.cat t).arity + ·))

/-- The tables with row preconditions, each once. -/
def preTables : List String := (R.pre.map (·.1)).eraseDups

/-- **The precondition check plans** (D4): for each table with row
preconditions, its check plan and, for each of the plan's columns, the
position in `requires` of the plan it comes from. Data on which each has a
run with every value TRUE meets the preconditions (`checked_requires_rows`). -/
def inputChecks : List (String × Rel × List Nat) :=
  R.preTables.map fun t => (t, R.tableCheck t, R.preIndicesOf t)

/-- `inputChecks` in JSON: each table, its plan in the written form (`Plan.writtenJson`), its
columns named `c0`, `c1`, …, and their positions in `requires`. -/
def inputChecksJson : Json :=
  Json.arr (R.inputChecks.map fun (t, q, ix) =>
    let plan : Parse.Plan :=
      { root := q, names := (List.range ix.length).map (s!"c{·}"), tables := R.tables }
    Json.mkObj ([("table", Lean.toJson t), ("indices", Lean.toJson ix)] ++
      plan.writtenJson)).toArray

def keysOf (t : String) : List (List Nat) :=
  natLists (((R.input.getObjVal? "keys").toOption.bind (·.getObjVal? t |>.toOption)).getD
    (.arr #[]))

def rangesOf (t : String) : List RangeCond :=
  rangeConds (((R.input.getObjVal? "ranges").toOption.bind (·.getObjVal? t |>.toOption)).getD
    (.arr #[]))

def caps : String → Option Nat := rowCaps ((R.input.getObjVal? "max_rows").toOption.getD (.obj {}))

/-- The tables' lower bounds on rows (`min_rows`, ruling 391), `0` where
the request states none. -/
def minRowsOf (t : String) : Nat :=
  (rowCaps ((R.input.getObjVal? "min_rows").toOption.getD (.obj {})) t).getD 0

/-- `knows` as a description of the inputs, `know` for a table it lacks. -/
@[noinline] def memoKnowledge (knows : List (String × Knowledge)) (know : String → Knowledge) :
    KnowledgeEnv :=
  fun t => (knows.lookup t).getD (know t)

/-- A table's knowledge: its schema, preconditions and keys. -/
def know (t : String) : Knowledge :=
  ⟨tableEnv (R.schemas t) (R.preOf t), (R.preOf t).flatMap Expr.factsOf, R.keysOf t, none,
    R.rangesOf t, R.minRowsOf t⟩

/-- Every table's knowledge, as data. -/
def knowsTable : List (String × Knowledge) :=
  (R.tables.map (·.1) |>.eraseDups).map fun t => (t, R.know t)

/-- The description of the inputs the analyses start from
(`KnowledgeEnv.ofSpec`, sound by `KnowledgeEnv.ofSpec_sound`). A
`KnowledgeEnv` is a function, so the compiler would give `kenv` the table as a
second argument and evaluate its body at every read of it, which made a check over a wide
table 20 times slower (#825, #2873, #5420). So it is for statements only, and `noncomputable`:
code binds `memoKnowledge R.knowsTable R.know` once and passes it on (`kenv_memo`). -/
noncomputable def kenv : KnowledgeEnv := memoKnowledge R.knowsTable R.know

omit [Boxes.Ambient] in
/-- What compiled code binds is `kenv`. -/
theorem kenv_memo : memoKnowledge R.knowsTable R.know = R.kenv := rfl

/-- The input foreign keys (`references`). -/
def foreignKeysOf : ForeignKeys :=
  foreignKeys ((R.input.getObjVal? "references").toOption.getD (.obj {}))

/-- The semantics a request may name whose verdict a native run realizes: SQL lifted
with the engine's own meaning (D54) and checked under its own profile (ruling 375 S1).
An engine's profile states it (`EngineProfile.ownVerdict`), and `#check_engine_profiles` holds this list
to every entry. It is a list and not read from the entries, since this file and the proofs above it import no
engine. A manifest from outside can't state it. -/
def _root_.Substrait.ContractCheck.liftedSemantics : List String := ["duckdb"]

/-- Is the request's plan read under the reference, with its run the portable route? It
is under the reference, and under an engine whose run is the portable route (Polars,
Spark, one from outside: ruling 152 F1, ruling 308 V1), though its table may choose
`INFINITY` at `float_overflow` as well. It is not under a lifted semantics
(`liftedSemantics`), whose plan means the engine's own values and whose run is native
(DuckDB's lift, #575, ruling 375), nor for Substrait's own report: there an overflow to
`±∞` of a scalar operation is the value and no issue, and the rewrite gates
(`Confirm`, `RunPlan`) stay shut (ruling 152 R1). An aggregate measure over doubles keeps
the issue (`Rel.aggArgs`, ruling 200 A4(2)): the engine's running sum overflows where the
exact sum, which the model gives, does not. An engine from outside has no such verdict until
its manifest is loaded (#5012). -/
def underReference : Bool :=
  let name := (R.input.getObjValAs? String "profile").toOption.getD "reference"
  name != "substrait" && !liftedSemantics.contains name

/-- Does the profile count issue `i` as an issue of a scalar expression? Every
issue does, but an overflow to `±∞` off the reference (`underReference`),
where it is the value. -/
def keepIssue (i : Issue) : Bool := R.underReference || i != .infinite

/-- A postcondition plan's abstract values under the description `K` of the
inputs, the rows it reads capped. `Request.check` computes `K` once per
request (`kenv`) and passes it here and to the other analyses. -/
def ensureEnvRawIn (K : KnowledgeEnv) (q : Plan) : List AVal :=
  ((q.root.capReads R.caps).fkLeft R.cat K.cols K.facts (K.windows R.cat) R.foreignKeysOf).aeval
    R.cat K.cols K.facts (K.windows R.cat) false false K.minRows

/-- A relation's abstract values and the facts its projections read, under
`K`, its reads capped. -/
def rootEnvIn (K : KnowledgeEnv) (r : Rel) : List AVal × List Fact :=
  let r := (r.capReads R.caps).fkLeft R.cat K.cols K.facts (K.windows R.cat) R.foreignKeysOf
  (r.aeval R.cat K.cols K.facts (K.windows R.cat) false false K.minRows,
    r.facts R.cat K.facts (K.windows R.cat) ++
      r.ratioPart R.cat K.cols K.facts (K.windows R.cat) false false K.minRows)

/-- A postcondition plan's abstract values, as `ensureEnvRawIn`, with each
condition that may raise on a row read as `AVal.top` (`safeCols`, #4469): a
condition proved TRUE also raises on no row. -/
def ensureEnvIn (K : KnowledgeEnv) (q : Plan) : List AVal :=
  maskIssues (R.ensureEnvRawIn K q) (match q.root with
    | .emit (.project r es) m => safeCols R.keepIssue es m (R.rootEnvIn K r)
    | _ => [])

/-- A postcondition plan's abstract values, the rows it reads capped. -/
def ensureEnv (q : Plan) : List AVal := R.ensureEnvIn (memoKnowledge R.knowsTable R.know) q

/-- For each column of postcondition plan `q`, the issues its condition may
raise that the profile counts (`raisesOf`): the report's reason where such a
column is not proved (#4469). Untrusted: the verdict reads `safeCols`. -/
def postRaisesIn (K : KnowledgeEnv) (q : Plan) : List (List (Issue × Expr)) :=
  match q.root with
  | .emit (.project r es) m => raisesOf R.keepIssue es m (R.rootEnvIn K r)
  | _ => []

/-- The transformation's abstract values and the facts its projections read,
under `K`, its reads capped. Every postcondition's analysis starts from them
(`ensureEnvIn_plan`), so `check` computes them once per request rather than
once per postcondition. -/
def transformEnvIn (K : KnowledgeEnv) (T : Plan) : List AVal × List Fact :=
  R.rootEnvIn K T.root

/-- Each postcondition's abstract values under `K`, the transformation
analysed once (`postEnvs_eq`). -/
def postEnvs (K : KnowledgeEnv) : List (List AVal) := match R.transform with
  | some T => let t := R.transformEnvIn K T; R.posts.map (·.envFrom R.keepIssue t)
  | none => []

/-- Each postcondition's abstract values and the issues its columns may raise, from one
analysis of the transformation shared by both (`postAnalyses_fst`, `postRaises_eq`):
`check`'s verdicts and its report's `raises` read the same pass. -/
def postAnalyses (K : KnowledgeEnv) : List (List AVal × List (List (Issue × Expr))) :=
  match R.transform with
  | some T =>
    let t := R.transformEnvIn K T
    R.posts.map fun p => (p.envFrom R.keepIssue t, raisesOf R.keepIssue p.exprs p.mapping t)
  | none => []

/-- Each postcondition's `postRaisesIn` under `K`, the transformation analysed once
(`postRaises_eq`). -/
def postRaises (K : KnowledgeEnv) : List (List (List (Issue × Expr))) :=
  (R.postAnalyses K).map (·.2)

/-- A postcondition plan's columns, each with whether the analysis proves it
TRUE and its abstract value: proved for every order of the ties
(`contract_sound_all`, with `Rel.orderAllowed_capReads` and
`Rel.keyedWindows_soundAll`, D24). -/
def ensureResults (q : Plan) : List (String × Bool × String) :=
  resultsOf q (R.ensureEnv q)
where
  resultsOf (q : Plan) (env : List AVal) : List (String × Bool × String) :=
    let names := if q.names.length == env.length then q.names
      else (List.range env.length).map (s!"#{·}")
    names.zip (env.map fun a => (a.certainlyTrue, a.render))

end Request

namespace Request

variable (R : Request)

/-- The output keys the request asks for (`ensures_keys`). -/
def wantedKeys : List (List Nat) :=
  natLists ((R.input.getObjVal? "ensures_keys").toOption.getD (.arr #[]))

/-- The bounds on rows per key value (`rows_per`). -/
def perKeyOf : String → List (List Nat × Nat) :=
  rowsPer ((R.input.getObjVal? "rows_per").toOption.getD (.obj {}))

/-- The keys the analysis derives under `K` for the plan `p` with its reads capped
(`Rel.capReads`): a row cap bounds a `ROW_NUMBER()`, so a cast to `INT` keeps it
(#5299). -/
def derivedKeys (K : KnowledgeEnv) (p : Plan) : List (List Nat) :=
  (p.root.capReads R.caps).keys R.cat K.cols K.facts K.keys

/-- Each requested output key, and whether it contains a derived one
(`derivedKeys`, `check_keys_sound_allowed`). -/
def keysIn (K : KnowledgeEnv) : List (List Nat × Bool) := match R.transform with
  | some p =>
    let derived := R.derivedKeys K p
    R.wantedKeys.map fun k => (k, derived.any fun k' => k'.all (k.contains ·))
  | none => R.wantedKeys.map (·, false)

/-- The issues the report lists under `K`: those of the plan with its reads
and joins capped and its sums bounded per key (`Rel.issuesCapped`), and its
constant errors, an overflow to `±∞` of a scalar operation only under the reference
(`check_issues_sound`). -/
def issuesIn (K : KnowledgeEnv) : List (Issue × Expr) := match R.transform with
  | some p =>
    if p.root.checkWF R.cat then
      ((p.root.issuesCapped R.cat K.cols K.facts (K.windows R.cat) K.keys R.caps R.perKeyOf) ++
        p.root.constIssues).eraseDups.filter fun (i, e) =>
          R.keepIssue i || p.root.aggArgs.contains e
    else []
  | none => []

/-- Of the report's issues `is`, those that rest on an assumed `SUM` (#5642):
not assumed, and none of the plan's whose `SUM`s are kept within their types
(`Rel.cutSums`). So one happens only where a `SUM` of the report leaves its
type, which the job checks on the data (`check_unmarked_issues_sound`). -/
def restsOnSumsIn (K : KnowledgeEnv) (is : List (Issue × Expr)) : List (Issue × Expr) :=
  match R.transform with
  | some p =>
    -- A `SUM`'s own overflow is assumed, so `fitIssues` keeps it: the reads' caps are enough,
    -- without `Rel.issuesCapped`'s second analysis for the `SUM`s.
    let fit := fitIssues is fun _ => ((p.root.cutSums R.cat).capReads R.caps).mayIssues R.cat
      K.cols K.facts (K.windows R.cat) false ++ p.root.constIssues
    is.filter fun q => decide (q ∉ fit)
  | none => []

/-- Does the reference's verdict rest on assumed issues the job checks (ruling
341)? Every error the report `rep` of this request lists is assumed or rests on
an assumed `SUM` (PROVED_WITH_CHECKS), and each issue that may happen while the
`SUM`s fit (`Rel.mayIssuesFit`, which the engine's report absorbs on) is an
assumed one among those listed, whose sites the job checks on the data before it
uses the result (`assumedCheckJson`). The engine's report reads this list, the
one the job checks, never a second one. -/
def assumedChecked (K : KnowledgeEnv) (rep : Report) : Bool := match R.transform with
  | some p =>
    rep.issues.all (fun q => q.1.assumed || !q.1.isError || rep.restsOnSums.contains q) &&
      let m := p.root.mayIssuesFit R.cat K.cols K.facts (K.windows R.cat)
      !m.isEmpty && m.all fun q => q.1.assumed && rep.issues.contains q
  | none => false

/-- Does the transformation run as written with unchecked functions under `K`:
well-formed, its loose inputs its own, only assumed issues and no constant
error (`check_guard_free_sound`)? -/
def guardFreeIn (K : KnowledgeEnv) : Bool := match R.transform with
  | some p =>
    p.root.checkWF R.cat && p.root.looseSub &&
      (p.root.mayIssues R.cat K.cols K.facts (K.windows R.cat) false).all (·.1.assumed) &&
      p.root.constIssues.isEmpty
  | none => false

/-- Is the transformation closed (`Rel.closedB`): the report's `closed`. -/
def closedIn : Bool := R.transform.any (·.root.closedB)

/-- The transformation rewritten under `K` with the inputs' facts, keys and
foreign keys by every rule (`Rel.optimize`, `check_optimized_sound`), and the
rules applied. The report shows it for inspection; the plan an engine runs is
gated (`Request.runPlanIn`, `check_run_plan_sound`, `SubstraitLean/RunPlan.lean`). -/
def optimizedIn (K : KnowledgeEnv) : Option (Rel × List Rule) :=
  R.transform.map fun p => p.root.optimize R.cat K.cols K.facts K.keys R.foreignKeysOf fun _ => true

/-- The report's `optimized` and `rewrites`: `optimizedIn`'s plan in the
writer's JSON (trusted, round-tripped where the CLI writes plans), and its
rewrites. -/
def optimizedJson (K : KnowledgeEnv) : Json × List String :=
  match R.transform, R.optimizedIn K with
  | some p, some (q, log) => (Write.writePlan (Write.planSchemas p) R.cat q p.names, log.map (·.name))
  | _, _ => (.null, [])

/-- The check of the assumed issues under `K` (#2018, ruling 195): the plan
whose one row checks them on the plan as written (`assumedCheck`), and for
each of its columns the index in the report's `issues` of the issue it checks.
None where the report has no assumed issue. -/
def assumedCheckIn (K : KnowledgeEnv) : Option (Rel × List Nat) :=
  let issues := R.issuesIn K
  match R.transform with
  | some p => if issues.any (·.1.assumed) then assumedCheck R.cat p.root issues else none
  | none => none

/-- Does the check of the assumed issues run as its own statement (D3, ruling
482 amendment Q): its plan well-formed and without choices (`Rel.detPlan`), so
any run of it gives the reference's one result up to the order of its rows
(`assumed_pass_standalone`)? The same under every profile: a property of the
check plan. False where there is no check. -/
def assumedStandaloneIn (K : KnowledgeEnv) : Bool := match R.assumedCheckIn K with
  | some (q, _) => q.checkWF R.cat && q.detPlan R.cat K.cols K.facts K.keys
  | none => false

/-- Does the check cover every assumed issue of the report (`Rel.AssumedCoveredIn`,
ruling 512, A2), as `assumed_pass_standalone` asks (`assumedCovered_of_in`)? A
property of the plan and its issues, like `standalone`: the theorem is about
the reference, so under an engine's profile it says nothing. -/
def assumedCoveredIn (K : KnowledgeEnv) : Bool := match R.transform with
  | some p => (R.issuesIn K).all fun q => !q.1.assumed || decide (p.root.AssumedCoveredIn R.cat K.cols K.facts K.keys q)
  | none => false

/-- Why the check is tested and not proved, where it doesn't cover every assumed issue
(`assumedCoveredIn`; ruling 692, B3 and C2). A mark that rests on such a `SUM` (`restsOnSumsIn`) is
tested for the same reason. -/
def assumedTestedBecause (K : KnowledgeEnv) : List String := match R.transform with
  | some p =>
    let open_ := (R.issuesIn K).filter fun q =>
      q.1.assumed && !decide (p.root.AssumedCoveredIn R.cat K.cols K.facts K.keys q)
    let ties := open_.any fun q => q.1 == .sumWraps &&
      p.root.sumCoveredBy (fun _ _ _ m _ _ => m.sumSeen) q.2
    (if ties then ["the theorem speaks of every order of the tied rows, and the check of the one \
      that ran: a sort key that breaks the ties, or a RANGE frame, makes the SUM covered"] else []) ++
    if open_.any fun q => !(q.1 == .sumWraps && p.root.sumCoveredBy (fun _ _ _ m _ _ => m.sumSeen) q.2)
    then ["no theorem covers the check of a SUM(DISTINCT) of integers, or of an aggregate's own \
      overflow to infinity"] else []
  | none => []

/-- The report's `assumed_check`: `assumedCheckIn`'s plan in the writer's JSON,
its columns' issue indices, `standalone` (`assumedStandaloneIn`), `covered`
(`assumedCoveredIn`) and `tested_because` (`assumedTestedBecause`), empty where it is covered. Null
where the report has no assumed issue. -/
def assumedCheckJson (K : KnowledgeEnv) : Json :=
  match R.transform, R.assumedCheckIn K with
  | some p, some (q, cols) => let w := p.filled q; Json.mkObj [
      ("plan", Write.writePlan (Write.planSchemas w) R.cat w.root.writeSorts
        ((List.range cols.length).map (s!"c{·}"))),
      ("issues", Lean.toJson cols),
      ("standalone", Lean.toJson (R.assumedStandaloneIn K)),
      ("covered", Lean.toJson (R.assumedCoveredIn K)),
      ("tested_because", Lean.toJson (R.assumedTestedBecause K))]
  | _, _ => .null

end Request

/-- An operator over `x` that needs `x` determined exactly, where it is only
determined up to the class (D48). -/
def readsClass (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (x : Rel) (what : String) : List String :=
  if x.detClass cat A F K && !x.detPlan cat A F K then
    [s!"{what} reads a value picked from a class of doubles (0.0 and -0.0, the NaNs)"]
  else []

/-- What the relation `r` leaves open at the class level (D48): each check of
`Rel.detClass` at `r` that fails (`classIn_eq_nil`). Open ties, and operators
that read a value a class pick below them chose. -/
def classHere (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) : Rel → List String
  | .filter r c => if c.canonSafe then [] else readsClass cat A F K r s!"WHERE {c.render}"
  | .project r es =>
    if es.all Expr.classCongr then [] else
      readsClass cat A F K r (", ".intercalate ((es.filter (!·.classCongr)).map Expr.render))
  | .window r part sort fns =>
    readsClass cat A F K r "the window" ++
      (if Rel.windowDetAt cat A F K r part sort fns then [] else
        let fs := ", ".intercalate ((fns.filter (!·.orderFree)).map WinFn.render)
        [s!"{fs} over rows that tie in PARTITION BY {part.map (s!"${·}")} ORDER BY " ++
          s!"{sort.map (s!"${·.col}")}, with no key among those columns"])
  | .aggregate r gs ms =>
    readsClass cat A F K r "the aggregate" ++
      (ms.filter fun m => !Measure.detIn cat A F K r gs m).map measureTies
  | .fetch (.orderBy i keys) _ _ =>
    readsClass cat A F K (.orderBy i keys) "the FETCH" ++
      (if Rel.fetchTotalAt cat A F K i keys then [] else
        if keys.any (·.clustered) then
          [s!"ORDER BY {keys.map (s!"${·.col}")} clusters its groups in any order"]
        else
          [s!"the rows it takes tie in ORDER BY {keys.map (s!"${·.col}")}, with no key " ++
            "among those columns"])
  | .fetch _ _ _ => ["the rows it takes have no ORDER BY"]
  | .cross a b | .join a b _ _ | .semi a b _ _ =>
    readsClass cat A F K a "the join" ++ readsClass cat A F K b "the join"
  | .unnest r _ => readsClass cat A F K r "the UNNEST"
  | _ => []

theorem readsClass_eq_nil {cat : Catalog} {A : String → List AVal} {F : String → List Fact}
    {K : TableCond} {x : Rel} {what : String} (hx : x.detClass cat A F K = true) :
    readsClass cat A F K x what = [] ↔ x.detPlan cat A F K = true := by
  unfold readsClass
  cases h : x.detPlan cat A F K <;> simp [hx]

/-- What a credited as-of site names at the class level (#4675): an input
determined only up to the class, which the site's numbering reads exactly. -/
def asofReads (cat : Catalog) (A : String → List AVal) (F : String → List Fact) (K : TableCond)
    (l rt : Rel) : List String :=
  readsClass cat A F K l "the as-of join" ++ readsClass cat A F K rt "the as-of join"

/-- **The class-level reasons are the flag's**: `r` is determined up to the
class (`Rel.detClass`) exactly where no relation of it names a reason. -/
theorem classIn_eq_nil (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) :
    ∀ (n : Nat) (r : Rel), placesFrom cat A F K (classHere cat A F K) (asofReads cat A F K) n r = [] ↔
      r.detClass cat A F K = true
  | _, .read _ | _, .values _ _ => by simp [placesFrom, classHere, Rel.detClass]
  | n, .orderBy r _ | n, .distinct r => by
    simp [placesFrom, classHere, Rel.detClass, classIn_eq_nil cat A F K (n + 1) r]
  | n, .emit a m => by
    rw [placesFrom_emit, show hereAt (classHere cat A F K) n (.emit a m) = [] from rfl,
      List.nil_append]
    simp only [Rel.detClass, Bool.or_eq_true]
    cases hc : Rel.asofCredit cat A F K a m
    · rw [asofPlaces_of_not hc, classIn_eq_nil cat A F K (n + 1) a, Rel.detPlan_emit,
        Rel.asofDet_of_not hc, Bool.or_false]
      exact ⟨Or.inl, fun h => h.elim id Rel.detClass_of_detPlan⟩
    · -- A credited as-of site: its inputs' places, and an input determined only
      -- up to the class (#4675).
      obtain ⟨l, lsort, les, lm, rt, ty, on, c', kk, ps, em, cond, rfl⟩ := Rel.asofCredit_shape hc
      have hs := Rel.sizeOf_lt_asofChain l lsort les lm rt ty on c' kk ps em cond m
      rw [asofPlaces, Rel.detPlan_emit, Rel.asofDet_chain]
      simp only [hc, ↓reduceIte, asofReads, List.map_append, List.append_eq_nil_iff,
        List.map_eq_nil_iff, classIn_eq_nil cat A F K (n + 9) l, classIn_eq_nil cat A F K _ rt,
        Bool.true_and, Bool.or_eq_true, Bool.and_eq_true]
      have hin : (Rel.asofChain l lsort les lm rt ty on c' kk ps em cond).detClass cat A F K = true →
          l.detPlan cat A F K = true ∧ rt.detPlan cat A F K = true := Rel.asofChain_inputs_det
      have hin' : (Rel.asofChain l lsort les lm rt ty on c' kk ps em cond).detPlan cat A F K =
          true → l.detPlan cat A F K = true ∧ rt.detPlan cat A F K = true := fun h =>
        hin (Rel.detClass_of_detPlan h)
      have hkl : l.detPlan cat A F K = true → l.detClass cat A F K = true :=
        Rel.detClass_of_detPlan
      have hkr : rt.detPlan cat A F K = true → rt.detClass cat A F K = true :=
        Rel.detClass_of_detPlan
      cases hpl : l.detPlan cat A F K <;> cases hpr : rt.detPlan cat A F K <;>
        cases hql : l.detClass cat A F K <;> cases hqr : rt.detClass cat A F K <;>
        simp_all [readsClass]
  | n, .unionAll a b => by
    simp [placesFrom, classHere, Rel.detClass, classIn_eq_nil cat A F K (n + 1) a,
      classIn_eq_nil cat A F K _ b]
  | n, .filter r c => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, List.append_eq_nil_iff, List.map_eq_nil_iff,
      classIn_eq_nil cat A F K (n + 1) r, Bool.and_eq_true, Bool.or_eq_true]
    by_cases hc : r.detClass cat A F K = true
    · cases c.canonSafe <;> simp [hc, readsClass_eq_nil hc]
    · simp [hc]
  | n, .project r es => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, List.append_eq_nil_iff, List.map_eq_nil_iff,
      classIn_eq_nil cat A F K (n + 1) r, Bool.and_eq_true, Bool.or_eq_true]
    by_cases hc : r.detClass cat A F K = true
    · cases es.all Expr.classCongr <;> simp [hc, readsClass_eq_nil hc]
    · simp [hc]
  | n, .window r part sort fns => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, List.append_eq_nil_iff, List.map_eq_nil_iff,
      classIn_eq_nil cat A F K (n + 1) r, Bool.and_eq_true]
    by_cases hc : r.detClass cat A F K = true
    · cases Rel.windowDetAt cat A F K r part sort fns <;> simp [hc, readsClass_eq_nil hc]
    · have hp : ¬r.detPlan cat A F K = true := fun h => hc (Rel.detClass_of_detPlan h)
      simp [hc, hp]
  | n, .aggregate r gs ms => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, List.append_eq_nil_iff, List.map_eq_nil_iff,
      classIn_eq_nil cat A F K (n + 1) r, Bool.and_eq_true, List.map_eq_nil_iff, List.filter_eq_nil_iff,
      List.all_eq_true, Bool.not_eq_true']
    by_cases hc : r.detClass cat A F K = true
    · simp only [hc, readsClass_eq_nil hc, and_true]
      constructor
      · rintro ⟨hd, hm⟩; exact ⟨hd, fun m h => by simpa using hm m h⟩
      · rintro ⟨hd, hm⟩; exact ⟨hd, fun m h => by simp [hm m h]⟩
    · have hp : ¬r.detPlan cat A F K = true := fun h => hc (Rel.detClass_of_detPlan h)
      simp [hc, hp]
  | n, .fetch (.orderBy i keys) o c => by
    rw [show placesFrom cat A F K (classHere cat A F K) (asofReads cat A F K) n
        (Rel.fetch (.orderBy i keys) o c) =
      (classHere cat A F K (.fetch (.orderBy i keys) o c)).map (n, "fetch", ·) ++
        placesFrom cat A F K (classHere cat A F K) (asofReads cat A F K) (n + 1) (.orderBy i keys)
        from rfl, List.append_eq_nil_iff, List.map_eq_nil_iff,
      classIn_eq_nil cat A F K (n + 1) (.orderBy i keys)]
    simp only [classHere, Rel.detClass, Rel.detPlan, Bool.and_eq_true, List.append_eq_nil_iff]
    by_cases hc : (Rel.orderBy i keys).detClass cat A F K = true
    · have hci : i.detClass cat A F K = true := by simpa [Rel.detClass] using hc
      rw [readsClass_eq_nil hc]
      cases Rel.fetchTotalAt cat A F K i keys <;> cases keys.any (·.clustered) <;>
        simp [hci, Rel.detPlan]
    · have hp : ¬i.detPlan cat A F K = true := fun h =>
        hc (Rel.detClass_of_detPlan (r := .orderBy i keys) (by simpa [Rel.detPlan] using h))
      exact ⟨fun h => absurd h.2 hc, fun h => absurd h.1 hp⟩
  | _, .fetch (.read _) _ _ | _, .fetch (.values _ _) _ _ | _, .fetch (.filter _ _) _ _
  | _, .fetch (.project _ _) _ _ | _, .fetch (.emit _ _) _ _ | _, .fetch (.cross _ _) _ _
  | _, .fetch (.join _ _ _ _) _ _ | _, .fetch (.fetch _ _ _) _ _ | _, .fetch (.unionAll _ _) _ _
  | _, .fetch (.window _ _ _ _) _ _ | _, .fetch (.semi _ _ _ _) _ _ | _, .fetch (.distinct _) _ _
  | _, .fetch (.aggregate _ _ _) _ _ | _, .fetch (.unnest _ _) _ _ => by
    simp [placesFrom, classHere, Rel.detClass, Rel.detPlan]
  | n, .cross a b | n, .join a b _ _ | n, .semi a b _ _ => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, Rel.detPlan, List.append_eq_nil_iff,
      List.map_eq_nil_iff, classIn_eq_nil cat A F K (n + 1) a,
      classIn_eq_nil cat A F K _ b, Bool.and_eq_true]
    by_cases ha : a.detClass cat A F K = true
    · by_cases hb : b.detClass cat A F K = true
      · simp only [ha, hb, readsClass_eq_nil ha, readsClass_eq_nil hb, and_true]
      · have hp : ¬b.detPlan cat A F K = true := fun h => hb (Rel.detClass_of_detPlan h)
        simp [hb, hp]
    · have hp : ¬a.detPlan cat A F K = true := fun h => ha (Rel.detClass_of_detPlan h)
      simp [ha, hp]
  | n, .unnest r _ => by
    simp only [placesFrom, hereAt, classHere, Rel.detClass, Rel.detPlan, List.append_eq_nil_iff,
      List.map_eq_nil_iff, classIn_eq_nil cat A F K (n + 1) r]
    by_cases hc : r.detClass cat A F K = true
    · simp [hc, readsClass_eq_nil hc]
    · have hp : ¬r.detPlan cat A F K = true := fun h => hc (Rel.detClass_of_detPlan h)
      simp [hc, hp]

termination_by _ r => sizeOf r

/-- Where `r` is open at the class level: each relation's index in
`preorder r`, its operator and what is open. -/
def classPlaces (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) : List (Nat × String × String) :=
  placesFrom cat A F K (classHere cat A F K) (asofReads cat A F K) 0 r

theorem classPlaces_eq_nil (cat : Catalog) (A : String → List AVal) (F : String → List Fact)
    (K : TableCond) (r : Rel) :
    classPlaces cat A F K r = [] ↔ r.detClass cat A F K = true :=
  classIn_eq_nil cat A F K 0 r

/-- Is the transformation well-formed and without choices but the order of
its rows under the description `K` of the inputs: without choices at all
(`Rel.detPlan`) and without a zero an engine's additions pick
(`Rel.zeroFree`, ruling 411), or with every class pick and open zero tied
down above it, so that every output column has one member (`Rel.allFixed`,
ruling 301). The report's `deterministic` (`check_deterministic_sound`), which
the exact rerun (`Realize.rerunCheck`) and the `zeros="exact"` lens read. -/
def Request.deterministicIn (R : Request) (K : KnowledgeEnv) : Bool := match R.transform with
  | some T => T.root.checkWF R.cat &&
      (T.root.detPlan R.cat K.cols K.facts K.keys && T.root.zeroFree ||
        T.root.allFixed R.cat K.cols K.facts K.keys)
  | none => false

/-- Where the transformation leaves its result open (`exactPlaces`): the
report's `tie_places`, none where every class pick and open zero is tied down
(`Rel.allFixed`). A transformation that is not well-formed is open as a whole
(`check` refuses it). -/
def Request.tiePlacesIn (R : Request) (K : KnowledgeEnv) : List (Nat × String × String × String) :=
  match R.transform with
  | some T => if T.root.checkWF R.cat then
      let ps := exactPlaces R.cat K.cols K.facts K.keys T.root
      if !ps.isEmpty && T.root.allFixed R.cat K.cols K.facts K.keys then [] else ps
    else [(0, opName T.root, "tie", "the transformation plan is not well-formed")]
  | none => []

/-- **The transformation is determined exactly where the report names no
place that leaves it open**, so `check` reads the flag off the places and
analyses the plan once. -/
theorem Request.deterministicIn_eq (R : Request) (K : KnowledgeEnv) :
    R.deterministicIn K = (R.transform.isSome && (R.tiePlacesIn K).isEmpty) := by
  unfold Request.deterministicIn Request.tiePlacesIn
  cases R.transform with
  | none => rfl
  | some T =>
    cases hw : T.root.checkWF R.cat
    · simp [hw]
    · simp only [hw, Option.isSome_some, Bool.true_and, ↓reduceIte]
      have he : (exactPlaces R.cat K.cols K.facts K.keys T.root).isEmpty =
          (T.root.detPlan R.cat K.cols K.facts K.keys && T.root.zeroFree) :=
        Bool.eq_iff_iff.mpr (by rw [List.isEmpty_iff, exactPlaces_eq_nil])
      rw [← he]
      cases h₁ : (exactPlaces R.cat K.cols K.facts K.keys T.root).isEmpty <;>
        cases T.root.allFixed R.cat K.cols K.facts K.keys <;> simp [h₁]

/-- Is the transformation well-formed and determined up to the class
(`Rel.detClass`, D48) under the description `K` of the inputs, or determined
exactly (`Rel.detPlan`, `Rel.allFixed`: a tie-down above each class pick,
ruling 301), which implies it: the report's `class_determined`
(`check_class_determined_sound`). -/
def Request.classDeterminedIn (R : Request) (K : KnowledgeEnv) : Bool := match R.transform with
  | some T => T.root.checkWF R.cat && (T.root.detClass R.cat K.cols K.facts K.keys ||
      (T.root.detPlan R.cat K.cols K.facts K.keys || T.root.allFixed R.cat K.cols K.facts K.keys))
  | none => false

/-- Is the transformation without choices but the order of its rows, and does
its sort leave none about that order (`Rel.seqTotal`) under the description `K`
of the inputs: the report's `sequence_determined`
(`check_sequence_determined_sound`). -/
def Request.sequenceDeterminedIn (R : Request) (K : KnowledgeEnv) : Bool := match R.transform with
  | some T => T.root.checkWF R.cat && T.root.detPlan R.cat K.cols K.facts K.keys &&
      T.root.seqTotal R.cat K.cols K.facts K.keys
  | none => false

/-- Where the transformation is open at the class level (`classPlaces`): the
report's `class_places`, none where it is determined exactly. -/
def Request.classPlacesIn (R : Request) (K : KnowledgeEnv) : List (Nat × String × String) :=
  match R.transform with
  | some T => if T.root.checkWF R.cat then
      let ps := classPlaces R.cat K.cols K.facts K.keys T.root
      if !ps.isEmpty && (T.root.detPlan R.cat K.cols K.facts K.keys ||
          T.root.allFixed R.cat K.cols K.facts K.keys) then [] else ps
    else [(0, opName T.root, "the transformation plan is not well-formed")]
  | none => []

/-- **The transformation is determined up to the class exactly where the
report names no place open at that level.** -/
theorem Request.classDeterminedIn_eq (R : Request) (K : KnowledgeEnv) :
    R.classDeterminedIn K = (R.transform.isSome && (R.classPlacesIn K).isEmpty) := by
  unfold Request.classDeterminedIn Request.classPlacesIn
  cases R.transform with
  | none => rfl
  | some T =>
    cases hw : T.root.checkWF R.cat
    · simp [hw]
    · simp only [hw, Option.isSome_some, Bool.true_and, ↓reduceIte]
      have he : (classPlaces R.cat K.cols K.facts K.keys T.root).isEmpty =
          T.root.detClass R.cat K.cols K.facts K.keys :=
        Bool.eq_iff_iff.mpr (by rw [List.isEmpty_iff, classPlaces_eq_nil])
      rw [← he]
      cases h₁ : (classPlaces R.cat K.cols K.facts K.keys T.root).isEmpty <;>
        cases T.root.detPlan R.cat K.cols K.facts K.keys <;>
        cases T.root.allFixed R.cat K.cols K.facts K.keys <;> simp [h₁]

/-- The analyses of a parsed request, given each postcondition's abstract
values (`ensureEnv`), but for the postconditions' verdicts and the preconditions inferred
from `bounds` (`Request.check`). -/
def Request.analyses (R : Request) (envs : List (List AVal))
    (raises : List (List (List (Issue × Expr)))) (kenv : KnowledgeEnv)
    (keys : List (List Nat × Bool)) (issues : List (Issue × Expr)) (guardFree : Bool) :
    Except String Report := do
  let input := R.input
  let ensures := R.ensures
  let transform := R.transform
  let tables := R.tables
  let cat := R.cat
  let A := kenv.cols
  let F := kenv.facts
  let inputKeys := kenv.keys
  let T := kenv.windows cat
  let implied : List (String × List (List (Nat × Bound))) :=
    ((transform.map (·.root)).filter (·.checkWF cat)).elim [] (impliedOf cat A F)
  let caps := R.caps
  let perKey := R.perKeyOf
  let mut suggestions : List Infer.Bounds := []
  let mut tiesOnly : List Bool := []
  let mut depends : List (Option (List String)) := []
  -- The request's observation (#1071): the components it coarsens, whether
  -- doubles compare under the plan's bound, which postconditions are
  -- `approx`, and whether the transformation is SQL (whose open columns the
  -- report leaves to Python for now).
  let obsJ := (input.getObjVal? "observation").toOption
  let coarsens : List String :=
    ((obsJ.bind (·.getObjValAs? (Array String) "coarsens" |>.toOption)).getD #[]).toList
  let floatsPlan := (obsJ.bind (·.getObjValAs? Bool "floats_plan" |>.toOption)).getD false
  let approxs : List Bool :=
    ((obsJ.bind (·.getObjValAs? (Array Bool) "approx" |>.toOption)).getD #[]).toList
  let sqlT := (obsJ.bind (·.getObjValAs? Bool "sql" |>.toOption)).getD false
  let mut ignoresPre : List (Option (List String × List String)) := []
  let mut qi := 0
  for ((q, env), rs) in (ensures.zip envs).zip raises do
    depends := depends ++ postDepends cat tables q.root env.length
    -- A proved column holds for every choice the plan leaves open (every
    -- order, `contract_sound_all`), so only an unproved one names them.
    ignoresPre := ignoresPre ++ ((postIgnores cat tables q.root env.length coarsens
      (floatsPlan || approxs.getD qi false)).zip env).map fun (o, a) =>
        if a.certainlyTrue then o.map fun p => ([], p.2) else o
    qi := qi + 1
    -- Suggestions only for what is unproved: the report drops the others.
    suggestions := suggestions ++ (List.range env.length).map fun i =>
      if (env.getD i AVal.top).certainlyTrue then ({ why := none } : Infer.Bounds) else
        let b := Infer.suggest cat A F T q.root i
        { b with needs := Infer.trim A b.needs }
    -- What every window ordering its rows totally would prove.
    let total : Option (List AVal) :=
      if env.all (·.certainlyTrue) then none
      else some ((q.root.capReads caps).aeval cat A F fun _ _ _ => true)
    -- A column that may raise is not proved for any order (#4469).
    let safe := rs.map (·.isEmpty)
    tiesOnly := tiesOnly ++ (List.range env.length).map fun i =>
      !(env.getD i AVal.top).certainlyTrue && safe.getD i false &&
        (total.map fun t => (t.getD i AVal.top).certainlyTrue).getD false
  let facts := match transform with
    | some p =>
      if !p.root.checkWF cat then []
      else
        let fenv := (p.root.capReads caps).aeval cat A F T
        let fnames := if p.names.length == fenv.length then p.names
          else (List.range fenv.length).map (s!"#{·}")
        let decs := (p.root.kinds tables).map fun | .dec pr sc => some (pr, sc) | _ => none
        fnames.zip ((fenv.zip (decs ++ List.replicate fenv.length none)).map fun (a, d) =>
          (a.render d, a.json d))
    | none => []
  let outputKinds := match transform with
    | some p =>
      if p.root.checkWF cat then
        let ks := Write.relKinds (Write.planSchemas p) cat p.root
        let bits := p.root.outBits tables
        (ks.zipIdx.map fun (k, i) => outputKindJson k (bits.getD i 64))
      else []
    | none => []
  -- Keys: a requested key holds if it contains a derived one (`KeyOn.superset`).
  -- Windows that order their partitions totally: otherwise a rerun may give
  -- other rows (D10).
  let windowsDet := transform.all (·.root.windowsTotal cat A F inputKeys)
  let constant := match transform with
    | some p => if p.root.checkWF cat then p.root.constIssues.filter (·.2.evaluable) else []
    | none => []
  let relations := match transform with
    | some p =>
      if p.root.checkWF cat then relationBounds cat A F inputKeys caps perKey tables 0 p.root else []
    | none => []
  -- The output's row bound is the root's, the first relation (`relationBounds`).
  let rows := relations.head?.bind (·.rows)
  let bounds := match transform with
    | some p =>
      if !p.root.checkWF cat then [] else
        (Infer.Rel.bounds cat A F T false p.root).map fun (i, e, b) =>
          (i, e, { b with needs := Infer.trim A b.needs })
    | none => []
  -- The marks of the root the checker writes (`--write`), the plan a run
  -- sends (ruling 228, `Rel.duckdb_marks_written`): given where the theorem's
  -- decidable hypotheses hold on that root and on the transform (B2), and where
  -- the root is the transform or the transform bound at this catalog (B3),
  -- which is well formed with it (`Rel.WF_bindArgs`).
  let unchecked := match transform with
    | some p =>
      if p.root.checkWF cat then
        let w := p.writtenRoot
        if w.looseSub && (w == p.root || w == p.boundRoot cat) then
          w.marksJson (w.marks cat A F T caps false)
        else .null
      else .null
    | none => .null
  let ignores := if obsJ.isNone then [] else combineIgnores (sqlT || windowsDet) ignoresPre
  let tableReads : List (Option (List Nat) × Bool) :=
    ((obsJ.bind (·.getObjValAs? (Array Json) "table_reads" |>.toOption)).getD #[]).toList.map fun j =>
      (((j.getObjValAs? (Array Nat) "reads").toOption).map (·.toList),
        (j.getObjValAs? Bool "tolerant").toOption.getD false)
  let tableIgnores := match transform.map (·.root) with
    | some r => tableReads.map fun (rd, tol) =>
        ContractCheck.tableIgnores cat tables r coarsens (floatsPlan || tol) (sqlT || windowsDet) rd
    | none => []
  return {
    implied
    ensures := []
    suggestions
    tiesOnly
    depends
    ignores
    tableIgnores
    facts
    factsAllowed := true
    outputKinds
    keys
    windowsTotal := windowsDet
    issues
    rows
    relations
    bounds
    guardFree
    constant
    underAndOr := issuesUnderAndOr transform issues
    unchecked }

/-- The report of a parsed request. Each postcondition is analysed once
(`ensureEnv`); its verdicts are read from that analysis (`ensureResults`,
`check_ensures`), and so are the other analyses of the postconditions. -/
def Request.check (R : Request) : Except String Report :=
  -- `contract_sound` needs the postcondition plans to be well-formed (`check_wf`).
  if !R.ensures.all fun q => (q.root.capReads R.caps).checkWF R.cat then
    throw "a postcondition plan is not well-formed"
  else if !R.transform.all fun T => T.root.checkWF R.cat then
    throw "the transformation plan is not well-formed"
  -- An opaque column is carried, and no plan reads it (`checkPlan`, D67).
  else if let some use := (R.transform.toList ++ R.ensures).findSome? fun p =>
      p.root.opaqueUse? p.catalog p.tableKinds then
    throw (opaqueRefusal use)
  else
    -- `R.kenv`, with every table's knowledge evaluated once (`knowsTable`):
    -- `R.kenv` itself would evaluate it again at each read.
    let K := memoKnowledge R.knowsTable R.know
    -- One analysis of the transformation for every postcondition's values and raises.
    let posts := R.postAnalyses K
    let envs := posts.map (·.1)
    let raises := posts.map (·.2)
    -- The fields the checker's theorems speak of, each computed once
    -- (`check_keys_sound_allowed`, `check_issues_sound`, `check_guard_free_sound`).
    let keys := R.keysIn K
    let issues := R.issuesIn K
    let guardFree := R.guardFreeIn K
    match R.analyses envs raises K keys issues guardFree with
    | .error e => .error e
    | .ok rep =>
      let ensures := (R.ensures.zip envs).map fun (q, env) => Request.ensureResults.resultsOf q env
      let tiePlaces := R.tiePlacesIn K
      let deterministic := R.transform.isSome && tiePlaces.isEmpty
      let rep := { rep with closed := R.closedIn }
      let classPlaces := R.classPlacesIn K
      let classDetermined := R.transform.isSome && classPlaces.isEmpty
      let (optimized, rewrites) := R.optimizedJson K
      let sequenceDetermined := R.sequenceDeterminedIn K
      let rep := { rep with classPlaces, classDetermined, sequenceDetermined }
      let fkJoins := match R.transform with
        | some p => (p.root.capReads R.caps).fkJoins R.cat K.cols K.facts (K.windows R.cat)
            R.foreignKeysOf
        | none => []
      let raises := raises.flatten
      let rep := { rep with ensures, raises, tiePlaces, deterministic, keys, issues, guardFree }
      let rep := { rep with restsOnSums := R.restsOnSumsIn K issues }
      -- No precondition for what a `SUM`'s own check covers (#6964), or the caps rule out.
      let open' := rep.bounds.filter fun (i, e, _) =>
        i.isError && issues.contains (i, e) && !rep.restsOnSums.contains (i, e)
      let rep := { rep with
        inferred := Infer.merged K.cols open', inferredNes := Infer.mergedNes open'
        inferredNotNull := Infer.mergedNotNull open', inferredText := Infer.mergedText open' }
      .ok { rep with optimized, rewrites, fkJoins, inputChecks := R.inputChecksJson }

/-- Check a `--contract` request. -/
def check (input : Json) : Except String Report := do
  (← parse input).check

/-- A postcondition's abstract values from the transformation's are those of
its plan. -/
theorem Request.ensureEnvIn_plan (R : Request) (K : KnowledgeEnv) (T : Plan) (p : Post) :
    R.ensureEnvIn K (p.plan T) = p.envFrom R.keepIssue (R.transformEnvIn K T) := by
  simp only [Request.ensureEnvIn, Request.ensureEnvRawIn, Request.rootEnvIn, Post.plan, Rel.capReads,
    Rel.fkLeft, Rel.aeval, Request.transformEnvIn,
    Post.envFrom]

theorem Request.postEnvs_eq (R : Request) (K : KnowledgeEnv) :
    R.postEnvs K = R.ensures.map (R.ensureEnvIn K) := by
  unfold Request.postEnvs Request.ensures
  split <;> simp [List.map_map, Function.comp_def, Request.ensureEnvIn_plan]

/-- A postcondition's issues from the transformation's analysis are those of its plan. -/
theorem Request.postRaisesIn_plan (R : Request) (K : KnowledgeEnv) (T : Plan) (p : Post) :
    R.postRaisesIn K (p.plan T) = raisesOf R.keepIssue p.exprs p.mapping (R.transformEnvIn K T) :=
  rfl

theorem Request.postAnalyses_fst (R : Request) (K : KnowledgeEnv) :
    (R.postAnalyses K).map (·.1) = R.postEnvs K := by
  unfold Request.postAnalyses Request.postEnvs
  split <;> simp [List.map_map, Function.comp_def]

theorem Request.postRaises_eq (R : Request) (K : KnowledgeEnv) :
    R.postRaises K = R.ensures.map (R.postRaisesIn K) := by
  unfold Request.postRaises Request.postAnalyses Request.ensures
  split <;> simp [List.map_map, Function.comp_def, Request.postRaisesIn_plan]

theorem Request.zip_results (R : Request) : ∀ qs : List Plan,
    ((qs.zip (qs.map R.ensureEnv)).map fun (q, env) => Request.ensureResults.resultsOf q env) =
      qs.map R.ensureResults
  | [] => rfl
  | q :: qs => by
    simp only [List.map_cons, List.zip_cons_cons, R.zip_results qs]
    rfl

/-- What a report `Request.check` gives is made of: the plans are
well-formed, and each field a theorem speaks of is its function's. -/
structure Request.CheckOk (R : Request) (rep : Report) : Prop where
  wf : (R.ensures.all fun q => (q.root.capReads R.caps).checkWF R.cat) = true
  transformWF : (R.transform.all fun T => T.root.checkWF R.cat) = true
  ensures : rep.ensures = R.ensures.map R.ensureResults
  deterministic : rep.deterministic = R.deterministicIn R.kenv
  tiePlaces : rep.tiePlaces = R.tiePlacesIn R.kenv
  closed : rep.closed = R.closedIn
  classDetermined : rep.classDetermined = R.classDeterminedIn R.kenv
  classPlaces : rep.classPlaces = R.classPlacesIn R.kenv
  sequenceDetermined : rep.sequenceDetermined = R.sequenceDeterminedIn R.kenv
  keys : rep.keys = R.keysIn R.kenv
  issues : rep.issues = R.issuesIn R.kenv
  restsOnSums : rep.restsOnSums = R.restsOnSumsIn R.kenv (R.issuesIn R.kenv)
  guardFree : rep.guardFree = R.guardFreeIn R.kenv
  optimized : (rep.optimized, rep.rewrites) = R.optimizedJson R.kenv
  inputChecks : rep.inputChecks = R.inputChecksJson

theorem Request.check_ok {R : Request} {rep : Report} (hc : R.check = .ok rep) :
    R.CheckOk rep := by
  unfold Request.check at hc
  split at hc
  · cases hc
  · rename_i hwf
    split at hc
    · cases hc
    · rename_i htw
      split at hc
      · cases hc
      simp only at hc
      split at hc
      · cases hc
      · cases hc
        rw [Request.postAnalyses_fst, Request.postEnvs_eq]
        exact ⟨by simpa using hwf, by simpa using htw, R.zip_results R.ensures,
          (R.deterministicIn_eq _).symm, rfl, rfl, (R.classDeterminedIn_eq _).symm, rfl, rfl, rfl, rfl,
          rfl, rfl, rfl, rfl⟩

theorem check_parse {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) : R.check = .ok rep := by
  simpa [check, hR, bind, Except.bind] using hc

/-- The verdicts `check` reports are those of `ensureResults` on the parsed
postconditions, one list per postcondition plan. -/
theorem check_ensures {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.ensures = R.ensures.map R.ensureResults :=
  (Request.check_ok (check_parse hR hc)).ensures

/-- The report's `deterministic` is `Request.deterministicIn`'s. -/
theorem check_deterministic {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.deterministic = R.deterministicIn R.kenv :=
  (Request.check_ok (check_parse hR hc)).deterministic

/-- The report's `input_checks` are `Request.inputChecks`, written. -/
theorem check_inputChecks {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.inputChecks = R.inputChecksJson :=
  (Request.check_ok (check_parse hR hc)).inputChecks

/-- The report's `closed` is `Request.closedIn`'s. -/
theorem check_closed {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) : rep.closed = R.closedIn :=
  (Request.check_ok (check_parse hR hc)).closed

/-- The report's `tie_places` are `Request.tiePlacesIn`'s. -/
theorem check_tiePlaces {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.tiePlaces = R.tiePlacesIn R.kenv :=
  (Request.check_ok (check_parse hR hc)).tiePlaces

/-- **The report's flag and its places agree**: a report of a transformation
is `deterministic` exactly when it names no place that leaves the result
open (`tiesIn_eq_nil`, `Request.deterministicIn_eq`). -/
theorem check_deterministic_iff {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.deterministic = true ↔ R.transform.isSome = true ∧ rep.tiePlaces = [] := by
  have h := Request.check_ok (check_parse hR hc)
  rw [h.deterministic, h.tiePlaces, Request.deterministicIn_eq]
  simp [List.isEmpty_iff]

/-- The postcondition plans `check` analysed are well-formed. -/
theorem check_wf {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    ∀ q ∈ R.ensures, (q.root.capReads R.caps).checkWF R.cat = true := by
  have h := (Request.check_ok (check_parse hR hc)).wf
  simpa only [List.all_eq_true] using h

/-! ### The checker's verdict is the contract theorem (#1088)

`check` parses the request (`parse`, trusted: the JSON reader and
`schemaEnv`) and analyses it on a catalog with the tables' arities and no rows
(`tablesCatalog`). `check_proved_sound` takes a postcondition the report marks
proved to the contract theorem on the data's catalog, through
`check_ensures` (the report's verdicts are `ensureResults`'), `check_wf`
(the analysed plans are well-formed), `Request.kenv_eq` (the description of
the inputs is `KnowledgeEnv.ofSpec`'s) and the analyses' congruence in the
catalog's arities (`AnalysisCongr.lean`). -/

omit [Boxes.Ambient] in
theorem lookup_map_self {β : Type} (f : String → β) (t : String) :
    ∀ l : List String, (l.map fun x => (x, f x)).lookup t = if t ∈ l then some (f t) else none
  | [] => rfl
  | x :: l => by
    simp only [List.map_cons, List.lookup_cons, List.mem_cons]
    by_cases h : t = x
    · subst h; simp
    · have : (t == x) = false := by simpa using h
      simp [this, h, lookup_map_self f t l]

omit [Boxes.Ambient] in
/-- The description of the inputs `check` computes once per table is
`KnowledgeEnv.ofSpec`'s. -/
theorem Request.kenv_eq (R : Request) :
    R.kenv = KnowledgeEnv.ofSpec R.schemas R.preOf R.keysOf R.rangesOf R.minRowsOf := by
  funext t
  simp only [Request.kenv, memoKnowledge, Request.knowsTable, Request.know, KnowledgeEnv.ofSpec,
    lookup_map_self]
  split <;> rfl

omit [Boxes.Ambient] in
theorem Request.resultsOf_all (q : Plan) (env : List AVal)
    (h : ∀ e ∈ Request.ensureResults.resultsOf q env, e.2.1 = true) :
    env.all AVal.certainlyTrue = true := by
  simp only [Request.ensureResults.resultsOf] at h
  rw [List.all_eq_true]
  intro a ha
  obtain ⟨i, hi, rfl⟩ := List.getElem_of_mem ha
  split at h
  · rename_i hn
    have hn := (beq_iff_eq.mp hn)
    have hi' : i < (q.names.zip (env.map fun a => (a.certainlyTrue, a.render))).length := by
      simp [hn, hi]
    have := h _ (List.getElem_mem hi')
    simpa using this
  · have hi' : i < ((List.range env.length).map (s!"#{·}") |>.zip
        (env.map fun a => (a.certainlyTrue, a.render))).length := by simp [hi]
    have := h _ (List.getElem_mem hi')
    simpa using this

/-- **The data meets the request** (#1484): it has the request's tables with
their arities, and meets their schemas, their preconditions (those stated and
those sverify inferred and assumed, both in the request), their keys and their
row caps (`sv.max_rows`). The checker's theorems take it as their one
hypothesis on the data; the run-time checks of the preconditions decide it. -/
structure DataMeets (R : Request) (data : Catalog) : Prop where
  wf : data.WF
  arity : ∀ t, (data t).arity = (R.cat t).arity
  schemas : ∀ t, ∀ row ∈ (data t).rows, EnvMem (R.schemas t) row
  pre : ∀ t, ∀ row ∈ (data t).rows, ∀ e ∈ R.preOf t, (e.eval row).isTrue = true
  keys : ∀ t, ∀ k ∈ R.keysOf t, KeyOn k (data t).rows
  ranges : ∀ t, ∀ c ∈ R.rangesOf t, RangeOn c (data t).rows
  caps : ∀ t n, R.caps t = some n → (data t).rows.length ≤ n
  /-- The lower bounds on rows (`min_rows`) hold: the context source has its row. -/
  minRows : ∀ t, R.minRowsOf t ≤ (data t).rows.length
  /-- The declared foreign keys (`sv.references`) hold. -/
  fks : R.foreignKeysOf.Hold data

/-- **A proved postcondition holds on every result the reference allows** for
its plan, whichever values the plan's open measures take (rulings 377, 381,
382, M3): `check_proved_sound` over `Rel.Allowed`, through the same analysis,
with window keys and the foreign-key rewrite (`contract_sound_allowed_fk`). -/
theorem check_proved_allowed {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, (Rel.emit (.project T.root p.exprs) p.mapping).Allowed data out →
      ∀ row ∈ out, ∀ v ∈ row, v = .bool true := by
  intro out ho
  let q := p.plan T
  have hq : R.ensures[k]? = some q := by
    simp [Request.ensures, hT, hp, q]
  have hall : (R.ensureEnv q).all AVal.certainlyTrue = true := by
    rw [check_ensures hR hc, List.getD_eq_getElem?_getD, List.getElem?_map, hq] at hproved
    exact Request.resultsOf_all q _ hproved
  replace hall : (R.ensureEnvRawIn R.kenv q).all AVal.certainlyTrue = true := maskIssues_all hall
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hQ : (q.root.capReads R.caps).WF data :=
    Rel.wf_congr hD.arity (Rel.checkWF_iff.mp (check_wf hR hc q (List.mem_of_getElem? hq)))
  have henv : R.ensureEnvRawIn R.kenv q = (((q.root.capReads R.caps).fkLeft data R.kenv.cols
      R.kenv.facts (R.kenv.windows data) R.foreignKeysOf).analyse data R.kenv).cols := by
    simp only [Request.ensureEnvRawIn, Rel.analyse, KnowledgeEnv.windows,
      Rel.keyedWindows_congr hD.arity, (Rel.aeval_congrL hD.arity _ _ _ false _ _).1,
      Rel.fkLeft_congr hD.arity]
  rw [henv] at hall
  have hall' : (((q.root.capReads R.caps).fkLeft data R.kenv.cols R.kenv.facts
      (R.kenv.windows data) R.foreignKeysOf).aeval data R.kenv.cols R.kenv.facts
      (R.kenv.windows data) false false R.kenv.minRows).all AVal.certainlyTrue = true := hall
  exact contract_sound_allowed_fk hD.wf hK.cols hK.facts hQ (T := R.kenv.windows data)
    (Rel.keyedWindows_soundAllI hD.wf hK.cols hK.facts hK.keys) hD.fks hK.minRows hall'
    (Rel.allowed_capReads hD.caps ho)

/-- **The checker's verdict is the contract theorem** (#1088). When `check`
reports every column of the request's `k`-th postcondition proved, the
postcondition, its conditions projected over the request's transformation `T`
(#1484, finding 2: `parse` builds the plan from `T`, `Post.plan`), holds on
every row of every result the reference allows
(`Rel.OrderAllowed`: every order of the ties, D24), for any data that meets
the request (`DataMeets`).

`check` analyses under the reference whatever profile the request names: a
request for DuckDB's, Polars's or Spark's profile gets the reference's report,
labelled `"reference"` and marked `"pending"` by `underProfile`
(`SubstraitCheck.lean`), until #2545 gives those engines reports of their own. A tolerance or an observation on the engine's doubles
belongs to the engine's soundness (`Engine.Sound`), which starts from this
conclusion.

The issues the report lists, the assumed ones among them (`Issue.assumed`: a
`SUM` that leaves its type, an overflow to `±∞`), are not hypotheses:
`Rel.OrderAllowed` gives a value at each, and the analysis is sound for that
value. Where the reference raises instead (`Profile.reference`, `raiseIf`),
it gives no result for the statement to speak of. An assumed issue is a
statement about the engine's run: whether it raises, whether it widens, and
whether its value means anything. It enters the engine's corollary as a
hypothesis through `Engine.Runs`, and leaves no hole in this lemma. -/
theorem check_proved_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, (Rel.emit (.project T.root p.exprs) p.mapping).OrderAllowed data out →
      ∀ row ∈ out, ∀ v ∈ row, v = .bool true :=
  fun ho => check_proved_allowed hR hc hD hT hp hproved (Rel.orderAllowed_allowed ho)

/-- The step of `check_proved_raises_not` and `check_proved_raises_not_allowed` on one
row the transformation's analysis describes: the verdict's mask leaves each
condition column safe, so its condition raises nothing the profile counts there. -/
private theorem check_proved_raises_not_row {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) {row : List Value}
    (hmem : EnvMem (R.rootEnvIn R.kenv T.root).1 row)
    (hfacts : FactsHold (R.rootEnvIn R.kenv T.root).2 row) :
    ∀ j ∈ p.mapping, T.root.arity data ≤ j →
      ∀ q ∈ (p.exprs.getD (j - T.root.arity data) (.lit .null)).issues row, R.keepIssue q.1 = false := by
  intro j hj hle q hq
  let pq := p.plan T
  have hq' : R.ensures[k]? = some pq := by
    simp [Request.ensures, hT, hp, pq]
  have hall : (R.ensureEnv pq).all AVal.certainlyTrue = true := by
    rw [check_ensures hR hc, List.getD_eq_getElem?_getD, List.getElem?_map, hq'] at hproved
    exact Request.resultsOf_all pq _ hproved
  have htw := (Request.check_ok (check_parse hR hc)).transformWF
  simp only [hT, Option.all_some] at htw
  have hwfC : T.root.WF R.cat := Rel.checkWF_iff.mp htw
  let t := R.rootEnvIn R.kenv T.root
  have hlen : t.1.length = T.root.arity data := by
    simp only [t, Request.rootEnvIn]
    rw [Rel.aeval_length (Rel.fkLeft_wf _ (Rel.capReads_wf (caps := R.caps) hwfC)), Rel.arity_fkLeft,
      Rel.capReads_arity, Rel.arity_congr hD.arity]
  -- The verdict's mask leaves column `i` (`p.mapping[i] = j`) safe.
  obtain ⟨i, hi, rfl⟩ := List.getElem_of_mem hj
  have henv : R.ensureEnv pq = maskIssues (R.ensureEnvRawIn R.kenv pq)
      (safeCols R.keepIssue p.exprs p.mapping t) := by
    simp only [Request.ensureEnv, Request.kenv_memo, Request.ensureEnvIn, pq, Post.plan, t]
  have hrawlen : (R.ensureEnvRawIn R.kenv pq).length = p.mapping.length := by
    simp [Request.ensureEnvRawIn, pq, Post.plan, Rel.capReads, Rel.fkLeft, Rel.aeval]
  have hsafe := maskIssues_safe (henv ▸ hall) (i := i) (hrawlen ▸ hi)
  simp only [safeCols, raisesOf, List.map_map, Function.comp_def, List.getD_eq_getElem?_getD,
    List.getElem?_map, List.getElem?_eq_getElem hi, Option.map_some, Option.getD_some, hlen,
    Nat.not_lt.mpr hle, ↓reduceIte, List.isEmpty_iff, List.filter_eq_nil_iff] at hsafe
  have := Expr.mayIssues_sound hmem hfacts (ks := []) (fun _ h => by simp at h) _ q hq
  have hk := hsafe q this
  simpa using hk

/-- **A proved postcondition raises on no row** (#4469, ruling 475 K1-K3): when
`check` reports every column of the request's `k`-th postcondition proved, the
condition of each column it adds to the transformation's (`p.mapping`, past the
transformation's arity) has no issue the profile counts (`keepIssue`) on any
row of any result of the transformation in an order the reference allows
(`check_proved_raises_not_allowed` for every result it allows). With
`check_proved_sound`, a proved postcondition is TRUE on every output row and
its own evaluation cannot raise there. No hypothesis beyond
`check_proved_sound`'s: the verdict reads each condition's issues
(`safeCols`, `Expr.mayIssues`) under the transformation's analysis, which
holds on its rows. -/
theorem check_proved_raises_not {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, T.root.OrderAllowed data out → ∀ row ∈ out, ∀ j ∈ p.mapping,
      T.root.arity data ≤ j →
      ∀ q ∈ (p.exprs.getD (j - T.root.arity data) (.lit .null)).issues row, R.keepIssue q.1 = false := by
  intro out ho row hrow
  have hK : R.kenv.Sound data :=
    R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have htw := (Request.check_ok (check_parse hR hc)).transformWF
  simp only [hT, Option.all_some] at htw
  have hwfT : T.root.WF data := Rel.wf_congr hD.arity (Rel.checkWF_iff.mp htw)
  let r := (T.root.capReads R.caps).fkLeft data R.kenv.cols R.kenv.facts (R.kenv.windows data)
    R.foreignKeysOf
  have ht : R.rootEnvIn R.kenv T.root = (r.aeval data R.kenv.cols R.kenv.facts
      (R.kenv.windows data) false false R.kenv.minRows, r.facts data R.kenv.facts
      (R.kenv.windows data) ++ r.ratioPart data R.kenv.cols R.kenv.facts (R.kenv.windows data)
      false false R.kenv.minRows) := by
    simp only [r, Request.rootEnvIn, KnowledgeEnv.windows, Rel.keyedWindows_congr hD.arity,
      (Rel.aeval_congrL hD.arity _ _ _ false _ _).1, (Rel.aeval_congrL hD.arity _ _ _ false _ _).2,
      Rel.facts_congr hD.arity, Rel.fkLeft_congr hD.arity]
  have hwfr : r.WF data := Rel.fkLeft_wf _ (Rel.capReads_wf (caps := R.caps) hwfT)
  have hor : r.OrderAllowed data out :=
    Rel.fkLeft_orderAllowed hD.wf hK.cols hK.facts (hK.windows hD.wf) hD.fks
      (Rel.capReads_wf (caps := R.caps) hwfT) (Rel.orderAllowed_capReads hD.caps ho)
  refine check_proved_raises_not_row hR hc hD hT hp hproved ?_ ?_
  · rw [ht]
    exact Rel.aeval_sound_allWith hD.wf hK.cols hK.facts (hK.windows hD.wf) hK.minRows hwfr hor
      row hrow
  · rw [ht]
    exact FactsHold.append (Rel.facts_sound_all hD.wf hK.facts (hK.windows hD.wf) hwfr hor row hrow)
      (Rel.ratioPart_sound_allSzWith hD.wf hK.cols hK.facts (hK.windows hD.wf) hK.minRows
        (sz := false) hwfr nofun hor row hrow)

/-- **A proved postcondition raises on no row of any allowed result**:
`check_proved_raises_not` over `Rel.Allowed`, whichever values the plan's open
measures take (ruling 475, amendment A), through the same analysis, with window
keys and the foreign-key rewrite, as `check_proved_allowed`. -/
theorem check_proved_raises_not_allowed {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, T.root.Allowed data out → ∀ row ∈ out, ∀ j ∈ p.mapping,
      T.root.arity data ≤ j →
      ∀ q ∈ (p.exprs.getD (j - T.root.arity data) (.lit .null)).issues row, R.keepIssue q.1 = false := by
  intro out ho row hrow
  have hK : R.kenv.Sound data :=
    R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have htw := (Request.check_ok (check_parse hR hc)).transformWF
  simp only [hT, Option.all_some] at htw
  have hwfT : T.root.WF data := Rel.wf_congr hD.arity (Rel.checkWF_iff.mp htw)
  let r := (T.root.capReads R.caps).fkLeft data R.kenv.cols R.kenv.facts (R.kenv.windows data)
    R.foreignKeysOf
  have ht : R.rootEnvIn R.kenv T.root = (r.aeval data R.kenv.cols R.kenv.facts
      (R.kenv.windows data) false false R.kenv.minRows, r.facts data R.kenv.facts
      (R.kenv.windows data) ++ r.ratioPart data R.kenv.cols R.kenv.facts (R.kenv.windows data)
      false false R.kenv.minRows) := by
    simp only [r, Request.rootEnvIn, KnowledgeEnv.windows, Rel.keyedWindows_congr hD.arity,
      (Rel.aeval_congrL hD.arity _ _ _ false _ _).1, (Rel.aeval_congrL hD.arity _ _ _ false _ _).2,
      Rel.facts_congr hD.arity, Rel.fkLeft_congr hD.arity]
  have hW := Rel.keyedWindows_soundAllI hD.wf hK.cols hK.facts hK.keys
  have hwfr : r.WF data := Rel.fkLeft_wf _ (Rel.capReads_wf (caps := R.caps) hwfT)
  have hor : r.Allowed data out :=
    Rel.fkLeft_allowed hD.wf hK.cols hK.facts hW hD.fks (Rel.capReads_wf (caps := R.caps) hwfT)
      (Rel.allowed_capReads hD.caps ho)
  refine check_proved_raises_not_row hR hc hD hT hp hproved ?_ ?_
  · rw [ht]
    exact Rel.aeval_sound_allowedSzWith hD.wf hK.cols hK.facts hW hK.minRows (sz := false) hwfr
      nofun hor row hrow
  · rw [ht]
    exact FactsHold.append (Rel.facts_sound_allI .reference hD.wf hK.facts hW hwfr hor.toI row hrow)
      (Rel.ratioPart_sound_allowedSzWith hD.wf hK.cols hK.facts hW hK.minRows (sz := false) hwfr
        nofun hor row hrow)

/-- `p` keeps each of its conditions: over a transformation of arity `n`, the
column of every expression in `p.exprs` is among those `p.mapping` keeps.
The plans `sverify` sends keep exactly their conditions. -/
def Post.Selects (p : Post) (n : Nat) : Prop := ∀ i < p.exprs.length, n + i ∈ p.mapping

/-- **A proved postcondition over the transformation's own rows**: on every
result the reference allows for the transformation, every row makes each
column `p` keeps TRUE: the transformation's columns it keeps and its
conditions (`check_proved_sound`, through the `project` and `emit` cases of
`Rel.OrderAllowed`). `Expr.eval` is total: a condition that raises on a row
has no result in the reference (`raiseIf`) for this to speak of. -/
theorem check_proved_rows {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, T.root.OrderAllowed data out → ∀ row ∈ out,
      ∀ j ∈ p.mapping, (row ++ p.exprs.map (·.eval row)).getD j .null = .bool true := by
  intro out ho row hrow j hj
  have h := check_proved_sound hR hc hD hT hp hproved
    (out := (out.map fun row => row ++ p.exprs.map (·.eval row)).map
      fun row => p.mapping.map (row.getD · .null))
    ⟨_, ⟨out, ho, rfl⟩, rfl⟩
  exact h _ (List.mem_map.mpr ⟨_, List.mem_map.mpr ⟨row, hrow, rfl⟩, rfl⟩) _
    (List.mem_map.mpr ⟨j, hj, rfl⟩)

/-- `check_proved_rows` for each condition of a postcondition that keeps
them all (`Post.Selects`): every row of every result the reference allows for
the transformation makes each of `p.exprs` TRUE. -/
theorem check_proved_conds {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) {k : Nat} {p : Post} (hp : R.posts[k]? = some p)
    (hsel : p.Selects (T.root.arity R.cat))
    (hproved : ∀ e ∈ rep.ensures.getD k [], e.2.1 = true) :
    ∀ {out : Relation}, T.root.OrderAllowed data out → ∀ row ∈ out,
      ∀ e ∈ p.exprs, e.eval row = .bool true := by
  intro out ho row hrow e he
  obtain ⟨i, hi, rfl⟩ := List.getElem_of_mem he
  have hq : R.ensures[k]? = some (p.plan T) := by simp [Request.ensures, hT, hp]
  have hQ : ((p.plan T).root.capReads R.caps).WF data :=
    Rel.wf_congr hD.arity (Rel.checkWF_iff.mp (check_wf hR hc _ (List.mem_of_getElem? hq)))
  have hT' : (T.root.capReads R.caps).WF data := by
    simp only [Post.plan, Rel.capReads, Rel.WF] at hQ
    exact hQ.1.1
  have hlen : row.length = T.root.arity R.cat := by
    rw [← Rel.arity_congr hD.arity, ← Rel.capReads_arity R.caps]
    exact Rel.orderAllowed_arity hD.wf hT' (Rel.orderAllowed_capReads hD.caps ho) row hrow
  have h := check_proved_rows hR hc hD hT hp hproved ho row hrow _
    (hsel i hi)
  rw [← hlen] at h
  have hcol : (row ++ p.exprs.map (·.eval row)).getD (row.length + i) .null =
      p.exprs[i].eval row := by
    simp [List.getD_eq_getElem?_getD, List.getElem?_append_right, List.getElem?_eq_getElem hi]
  rwa [hcol] at h

/-- The exact level from either of its checks: without choices (`Rel.detPlan`)
or with every class pick tied down (`Rel.allFixed`, ruling 301), every allowed
result is `Rel.eval`'s up to row order. Both `check_deterministic_sound` and
`check_class_determined_sound` take it. -/
theorem DataMeets.allowed_perm_of_exact {R : Request} {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hwf : T.root.checkWF R.cat = true)
    (hx : (T.root.detPlan R.cat R.kenv.cols R.kenv.facts R.kenv.keys ||
      T.root.allFixed R.cat R.kenv.cols R.kenv.facts R.kenv.keys) = true) :
    ∀ {out : Relation}, T.root.Allowed data out → out.Perm (T.root.eval data) := by
  intro out ho
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hw : T.root.WF data := Rel.wf_congr hD.arity (Rel.checkWF_iff.mp hwf)
  rcases Bool.or_eq_true_iff.mp hx with hdp | hfx
  · have hd : T.root.detPlan data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
      rw [Rel.detPlan_congr hD.arity]
      exact hdp
    exact Knowledge.allowed_perm_eval hD.wf hK hw hd ho
  · have hd : T.root.allFixed data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
      rw [Rel.allFixed_congr hD.arity]
      exact hfx
    exact Rel.allowed_perm_eval_of_allFixed hD.wf hK.cols hK.facts hK.keys hw hd ho

/-- **The checker's `deterministic` is a theorem** (#1484, finding 9). When
`check` reports the transformation deterministic, every result the reference
allows for it (`Rel.Allowed`), is `Rel.eval`'s
up to the order of its rows, for any data that meets the request
(`DataMeets`): through `Rel.detPlan` (`check_deterministic`) and
`Rel.allowed_perm_eval`, or with every class pick tied down through
`Rel.allFixed` and `Rel.allowed_perm_eval_of_allFixed` (ruling 301). -/
theorem check_deterministic_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hdet : rep.deterministic = true) :
    ∀ {out : Relation}, T.root.Allowed data out → out.Perm (T.root.eval data) := by
  rw [check_deterministic hR hc] at hdet
  simp only [Request.deterministicIn, hT, Bool.and_eq_true, Bool.or_eq_true] at hdet
  obtain ⟨hw, hx⟩ := hdet
  exact hD.allowed_perm_of_exact hw (Bool.or_eq_true_iff.mpr (hx.imp And.left id))

/-- **A deterministic report means one result up to `Obs.members`** (the instance
of `Rel.DeterminedUpTo` at the exact level, in every context: a multiset of rows
is a permutation, `Relation.Equiv_multiset_perm`). -/
theorem check_deterministic_determined {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hdet : rep.deterministic = true) (ctx : ObsCtx) :
    T.root.DeterminedUpTo Obs.members ctx data :=
  fun _ h => Relation.Equiv_multiset_perm.2 (check_deterministic_sound hR hc hD hT hdet h)

/-- The report's `class_determined` is `Request.classDeterminedIn`'s. -/
theorem check_classDetermined {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.classDetermined = R.classDeterminedIn R.kenv :=
  (Request.check_ok (check_parse hR hc)).classDetermined

/-- The report's `sequence_determined` is `Request.sequenceDeterminedIn`'s. -/
theorem check_sequenceDetermined {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.sequenceDetermined = R.sequenceDeterminedIn R.kenv :=
  (Request.check_ok (check_parse hR hc)).sequenceDetermined

/-- **The checker's `sequence_determined` is a theorem.** When `check` reports
the transformation determined as a sequence, every result the reference allows
for it is `Rel.eval`'s, row by row, for any data that meets the request
(`DataMeets`): through `Rel.detPlan`, `Rel.seqTotal` and `Rel.allowed_eq_eval`.
The sort's columns contain a key of its input, so no two rows tie. -/
theorem check_sequence_determined_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hseq : rep.sequenceDetermined = true) :
    ∀ {out : Relation}, T.root.Allowed data out → out = T.root.eval data := by
  intro out ho
  rw [check_sequenceDetermined hR hc] at hseq
  simp only [Request.sequenceDeterminedIn, hT, Bool.and_eq_true] at hseq
  obtain ⟨hdet, hs⟩ := hseq
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hwf : T.root.WF data := Rel.wf_congr hD.arity (Rel.checkWF_iff.mp hdet.1)
  have hd : T.root.detPlan data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
    rw [Rel.detPlan_congr hD.arity]
    exact hdet.2
  have hs' : T.root.seqTotal data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
    rw [Rel.seqTotal_congr hD.arity]
    exact hs
  exact Knowledge.allowed_eq_eval hD.wf hK hwf hd hs' ho

/-- **A sequence-determined report means one result as a sequence**: the
instance of `Rel.DeterminedUpTo` at the identity observation, in every context
(`Relation.Equiv_exact`). -/
theorem check_sequence_determined_determined {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hseq : rep.sequenceDetermined = true) (ctx : ObsCtx) :
    T.root.DeterminedUpTo Obs.exact ctx data :=
  fun _ h => Relation.Equiv_exact.2 (check_sequence_determined_sound hR hc hD hT hseq h)

/-- The report's `class_places` are `Request.classPlacesIn`'s. -/
theorem check_classPlaces {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) :
    rep.classPlaces = R.classPlacesIn R.kenv :=
  (Request.check_ok (check_parse hR hc)).classPlaces

/-- **The checker's `class_determined` is a theorem** (D48). When `check`
reports the transformation determined up to the class, every result the
reference allows for it (`Rel.Allowed`), is
`Rel.eval`'s up to the order of its rows and the member of each class of D31
(`Row.canon`), for any data that meets the request (`DataMeets`): through
`Rel.detClass` and `Rel.allowed_canon_perm_eval`, or from the exact level
(`Rel.detPlan`, `Rel.allFixed`), whose permutation maps to the classes. -/
theorem check_class_determined_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hdet : rep.classDetermined = true) :
    ∀ {out : Relation}, T.root.Allowed data out →
      (out.map Row.canon).Perm ((T.root.eval data).map Row.canon) := by
  intro out ho
  rw [check_classDetermined hR hc] at hdet
  simp only [Request.classDeterminedIn, hT, Bool.and_eq_true] at hdet
  rcases Bool.or_eq_true_iff.mp hdet.2 with hdc | hx
  · have hK : R.kenv.Sound data :=
      R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
    have hwf : T.root.WF data := Rel.wf_congr hD.arity (Rel.checkWF_iff.mp hdet.1)
    have hd : T.root.detClass data R.kenv.cols R.kenv.facts R.kenv.keys = true := by
      rw [Rel.detClass_congr hD.arity]
      exact hdc
    exact Knowledge.allowed_canon_perm_eval hD.wf hK hwf hd ho
  · exact (hD.allowed_perm_of_exact hdet.1 hx ho).map Row.canon

/-- **A class-determined report means one result up to `Obs.classes`** (the
instance of `Rel.DeterminedUpTo` at the class level), in a context that reads
every double of `Rel.eval`'s result as a double (`Relation.DoublesKinded`): the
bridge `Relation.Equiv_classes_of_canon_perm` from `Row.canon`. The converse
of the bridge fails (one kind per column), so `check_class_determined_sound`
stays the primary theorem. -/
theorem check_class_determined_determined {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data)
    {T : Plan} (hT : R.transform = some T) (hdet : rep.classDetermined = true) (ctx : ObsCtx)
    (hk : Relation.DoublesKinded ctx (T.root.eval data)) :
    T.root.DeterminedUpTo Obs.classes ctx data :=
  fun _ h => Relation.Equiv_classes_of_canon_perm
    (check_class_determined_sound hR hc hD hT hdet h) hk

/-! ### The other fields the engine theorems read (#1484, A4)

Each report field an engine's theorem reads is a theorem of the checker, in
the shape of `check_proved_sound`: the analysis theorem on the data's catalog,
through `Request.check_ok` (the field is its function's) and the analyses'
congruence in the catalog's arities (`AnalysisCongr.lean`). -/

/-- The transformation `check` analysed is well-formed on the data. -/
theorem check_transform_wf {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep) {data : Catalog}
    (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T) : T.root.WF data := by
  have htw := (Request.check_ok (check_parse hR hc)).transformWF
  simp only [hT, Option.all_some] at htw
  exact Rel.wf_congr hD.arity (Rel.checkWF_iff.mp htw)

/-- **A key the checker reports proved is a key of every result the reference
allows** for the transformation, whichever values its open measures take
(`Rel.keys_sound_allowed`, M3): a key reads an aggregate's groups, never a
measure. -/
theorem check_keys_sound_allowed {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T)
    {k : List Nat} (hk : (k, true) ∈ rep.keys) :
    ∀ {out : Relation}, T.root.Allowed data out → KeyOn k out := by
  intro out ho
  rw [(Request.check_ok (check_parse hR hc)).keys] at hk
  simp only [Request.keysIn, Request.derivedKeys, hT, List.mem_map, Prod.mk.injEq] at hk
  obtain ⟨k0, -, rfl, hany⟩ := hk
  obtain ⟨k', hk', hsub⟩ := List.any_eq_true.mp hany
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  rw [← Rel.keys_congr hD.arity] at hk'
  exact (Rel.keys_sound_allowed hD.wf hK.cols hK.facts hK.keys
    (Rel.capReads_wf (check_transform_wf hR hc hD hT)) k' hk'
    (Rel.allowed_capReads hD.caps ho)).superset (by simpa [List.all_eq_true] using hsub)

/-- **Every issue that can happen is reported** (`Rel.issuesCapped_sound`):
on data that meets the request and its bounds per key (`rows_per`), and whose
windows and aggregates read fewer rows than the size hypothesis allows
(`Rel.Small`), each issue of the transformation (`Rel.HasIssue`) is in the
report, but an overflow to `±∞` of a scalar operation under a profile other than
the reference,
where it is the engine's value. -/
theorem check_issues_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T)
    (hP : ∀ t, ∀ kn ∈ R.perKeyOf t, RowsPer kn.1 kn.2 (data t).rows)
    (hsm : T.root.Small data) :
    ∀ p, T.root.HasIssue data false p →
      p ∈ rep.issues ∨ (p.1 = .infinite ∧ R.underReference = false ∧ p.2 ∉ T.root.aggArgs) := by
  intro p hp
  have hok := Request.check_ok (check_parse hR hc)
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hwf := check_transform_wf hR hc hD hT
  have hin := Rel.issuesCapped_sound hD.wf hK.cols hK.facts (hK.windows hD.wf) hK.keys hD.caps hP
    hwf hsm p hp
  rw [Rel.issuesCapped_congr hD.arity] at hin
  have htw := hok.transformWF
  simp only [hT, Option.all_some] at htw
  rw [hok.issues]
  simp only [Request.issuesIn, Request.keepIssue, hT, htw, ↓reduceIte, List.mem_filter,
    List.mem_eraseDups,
    List.mem_append, KnowledgeEnv.windows, ← Rel.keyedWindows_congr hD.arity]
  by_cases hinf : p.1 = .infinite ∧ R.underReference = false ∧ p.2 ∉ T.root.aggArgs
  · exact .inr hinf
  · refine .inl ⟨.inl (by simpa [KnowledgeEnv.windows] using hin), ?_⟩
    obtain ⟨i, e⟩ := p
    simp only at hinf ⊢
    cases hr : R.underReference
    · by_cases hi : i = .infinite
      · subst hi
        by_cases he : e ∈ T.root.aggArgs
        · simp [he]
        · exact absurd ⟨rfl, hr, he⟩ hinf
      · simp [hi]
    · simp

/-- **An issue that rests on an assumed `SUM` happens only where that check
fails** (#5642): on data `check_issues_sound` speaks of, and where no assumed
issue happens (`Rel.AssumedHold`), as the job checks, each issue of the
transformation is in the report and is not one of `restsOnSums`. -/
theorem check_unmarked_issues_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T)
    (hP : ∀ t, ∀ kn ∈ R.perKeyOf t, RowsPer kn.1 kn.2 (data t).rows)
    (hsm : T.root.Small data) (hok : T.root.AssumedHold data) :
    ∀ p, T.root.HasIssue data false p → p ∈ rep.issues ∧ p ∉ rep.restsOnSums := by
  intro p hp
  have hin : p ∈ rep.issues := by
    rcases check_issues_sound hR hc hD hT hP hsm p hp with h | ⟨h, -⟩
    · exact h
    · have := hok p hp
      rw [h] at this
      cases this
  refine ⟨hin, ?_⟩
  have hrep := Request.check_ok (check_parse hR hc)
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  have hwf := check_transform_wf hR hc hD hT
  have hcut := Rel.mayIssues_sound hD.wf hK.cols hK.facts (hK.windows hD.wf)
    (Rel.capReads_wf (Rel.cutSums_wf hwf))
    (Rel.capReads_small hD.caps (Rel.cutSums_small hD.wf hwf hok.sumsFit hsm)) p
    (Rel.hasIssue_capReads hD.caps (Rel.hasIssue_cutSums hD.wf hwf hok.sumsFit hp))
  rw [Rel.mayIssues_congr hD.arity, Rel.cutSums_congr hD.arity] at hcut
  rw [hrep.restsOnSums, ← hrep.issues]
  simp only [Request.restsOnSumsIn, hT, List.mem_filter, decide_eq_true_eq, not_and,
    Classical.not_not, KnowledgeEnv.windows, ← Rel.keyedWindows_congr hD.arity]
  exact fun _ => mem_fitIssues hin
    (List.mem_append_left _ (by simpa [KnowledgeEnv.windows] using hcut))

/-- **A guard-free transformation needs no checks** (`Rel.guardFree_sound`):
when the report says `guard_free`, the transformation computes the same rows
with any faithful functions, unchecked ones among them, on data that meets
the request and the size hypothesis. -/
theorem check_guard_free_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T)
    (hsm : T.root.Small data) (hg : rep.guardFree = true) {I : Impl} (hI : I.Faithful) :
    T.root.eval data I = T.root.eval data := by
  rw [(Request.check_ok (check_parse hR hc)).guardFree] at hg
  simp only [Request.guardFreeIn, hT, Bool.and_eq_true] at hg
  obtain ⟨⟨⟨-, hloose⟩, hm⟩, -⟩ := hg
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  rw [KnowledgeEnv.windows, ← Rel.keyedWindows_congr hD.arity, ← Rel.mayIssues_congr hD.arity] at hm
  exact Rel.guardFree_sound hD.wf hK.cols hK.facts (hK.windows hD.wf) (check_transform_wf hR hc hD hT)
    hsm hloose hm hI

/-- **The optimized plan computes the transformation's rows** (`Rel.optimize_sound`):
on data that meets the request and its foreign keys (`references`), the plan
`check` rewrites the transformation into is well-formed, has its arity and
gives the same rows. The report's `optimized` is this plan in the writer's
JSON (`Request.CheckOk.optimized`). `Same` says nothing of the errors the plan
raises, so this licenses no run: the plan an engine runs is the run plan
(`check_run_plan_sound`). -/
theorem check_optimized_sound {input : Json} {R : Request} {rep : Report}
    (hR : parse input = .ok R) (hc : check input = .ok rep)
    {data : Catalog} (hD : DataMeets R data) {T : Plan} (hT : R.transform = some T)
    {q : Rel} {log : List Rule}
    (hq : R.optimizedIn R.kenv = some (q, log)) : Same data T.root q := by
  have hK : R.kenv.Sound data := R.kenv_eq ▸ KnowledgeEnv.ofSpec_sound hD.schemas hD.pre hD.keys hD.ranges hD.minRows
  simp only [Request.optimizedIn, hT, Option.map_some, Option.some.injEq] at hq
  rw [← Rel.optimize_congr hD.arity] at hq
  have := Rel.optimize_sound (use := fun _ => true) hD.wf hK.cols hK.facts hK.keys hD.fks
    (check_transform_wf hR hc hD hT)
  rw [hq] at this
  exact this

end Substrait.ContractCheck
