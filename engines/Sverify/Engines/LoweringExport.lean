import Sverify.Engines.LoweringSearch

/-!
# A generated lowering, exported (#241, #271)

`substrait-check --lowering-table` prints each engine's entries that are not
native as JSON (and the core's `FLOOR` templates under `"floor"`), for the
table interpreters that write each construct as its template says instead of
by hand: DuckDB's SQL printer (`sverify.sql.lowering`, #241), and Polars's
(#271). Shared by every engine's table.
-/

namespace Substrait

/-- A kind of operand a writer hook runs on, where the engine's own call serves the others:
`"decimal"` for DuckDB's `=` and `<`. -/
inductive Operand where
  | decimal | list | timestamp | timeOfDay | bool | double
  deriving Repr, DecidableEq

/-- Is a value of the kind such an operand? One of a kind that is not known may be. -/
def Operand.mayBe : Operand → Kind → Bool
  | _, .other => true
  | .decimal, .dec .. | .list, .list _ | .timeOfDay, .tod => true
  | .bool, .bool | .double, .float => true
  | .timestamp, .time | .timestamp, .timeTz | .timestamp, .timeNs | .timestamp, .timeTzNs => true
  | _, _ => false

/-- A named rendering (ruling 314, R3): an entry the table calls native whose
writer hook composes several of the engine's functions, for one model
function, over the call's own arguments. `construct` is its row of the
table's coverage, `hook` the writer's method, `facts` the probe facts that
describe the rendering as written, and `test` the differential test over the
function's edge classes. `params` is, for a family over one integer (`froundTo`'s
digit count), the inclusive range of it the hook renders; elsewhere the table's
own entry stands. `docs/trusted-base.md` lists each one.

A named exception (ruling 369, K1; R2) has the same shape for a function whose
writer composes relational steps (a sort, a rank), over a group the plan's reads
share with proved functions, so that a row cannot carry the label. `construct`
is then the function's name in `Functions`, the plan's functions find it
(`Realize.enginesJson`), and the report says the verdict rests on the writer's
translation of that function.

A plan that calls a rendered function is tested on the engine (ruling 576,
`LoweredEntry.rendered`). `operands` are the kinds of operand the hook runs on, where
it does not run on every one: the engine's own call serves the rest. -/
structure Rendering where
  construct : String
  hook : String
  facts : List String
  test : String
  params : Option (Int × Int) := none
  exception : Bool := false
  operands : List Operand := []

/-- Does the hook write every call of its construct? -/
def Rendering.whole (r : Rendering) : Bool := !r.exception && r.params.isNone && r.operands.isEmpty

/-! ## Aggregates, window functions and lambdas, which the coverage has no row for -/

/-- The constructs of `T` with their type's name, `"WinFn.rank"`. -/
def Rendering.names (type : String) (ctors : List String) : List String := ctors.map (s!"{type}.{·}")

def aggNames : List String := Rendering.names "AggFn" (constructors% AggFn)
def winNames : List String := Rendering.names "WinFn" (constructors% WinFn)
def hofNames : List String := Rendering.names "HoFn" (constructors% HoFn)

/-- What a measure adds to its aggregate: a `FILTER`, a `DISTINCT`, and the `DISTINCT` of a `COUNT`,
which the SQL engines have. -/
def measureNames : List String := ["Measure.filter", "Measure.distinct", "Measure.countDistinct"]

/-- The constructs the writers write that no entry of a lowering stands for. -/
def Rendering.beyond : List String := aggNames ++ winNames ++ hofNames ++ measureNames

def AggFn.construct (f : AggFn) : String := aggNames[f.ctorIdx]?.getD ""
def WinFn.construct (f : WinFn) : String := winNames[f.ctorIdx]?.getD ""

#guard (AggFn.quantile true 5 1).construct == "AggFn.quantile"
#guard (WinFn.nthValue 0 1 [] .all).construct == "WinFn.nthValue"

/-- A coverage row's label: `rendered: <hook> (<facts>)` where a rendering
names the construct, else the table's own. -/
def Rendering.label (rs : List Rendering) (construct how : String) : String :=
  match rs.find? (fun r => !r.exception && r.construct == construct) with
  | some r => s!"rendered: {r.hook} ({", ".intercalate r.facts})"
  | none => how

/-- The named exceptions' coverage lines, beside the `rendered` ones: `<function>\texception:
<hook> (<facts>)` (ruling 369, K2). -/
def Rendering.exceptionLines (rs : List Rendering) : List String :=
  (rs.filter (·.exception)).map fun r =>
    s!"{r.construct}\texception: {r.hook} ({", ".intercalate r.facts})"

/-- Each rendering of a whole construct names one the table lowers natively, or one
the lowering refuses where `stated` says the profile states the engine's own function
for it (`UnFn.polarsTmpl`'s `ftod`, ruling 369, P2): the lowering never reaches the
construct, and the run path writes the rendering instead. A rendering of a family
(`params`) is checked per value by its engine's `#guard`, since the coverage has one
row for the family. An exception (ruling 369, K1) and a construct `beyond` the table are not
checked here: the table has no row for them. -/
def Rendering.onNative (rs : List Rendering) (coverage : List (String × String × Nat))
    (stated : String → Bool := fun _ => false) : Bool :=
  rs.all fun r => r.params.isSome || r.exception || beyond.contains r.construct || coverage.any fun (c, how, _) =>
    c == r.construct && (how == "native" || (how == "refused" && stated c))

/-- **No native construct is left unnamed** (ruling 576, Q4). `native` says only that the table adds
no template, not who writes the call, so each construct the coverage calls native, and each `beyond`
it, is one of four: a rendering, the engine's own call (`own`), one the writer refuses (`unwritten`),
or an aggregate `judged` by its group's rows, which state what the writer adds and which every plan
that calls it reads (`test_a_judged_aggregate_is_tested`). A construct
rendered at some operands or numbers only is the engine's own call at the others, so it is in `own`
too, and so is one with a hand-built entry whose template is the call itself (`froundTo`). An own
call is one function or operator, with no branch, no check that raises and no cast that
can change a value or raise. That an `own` construct is written so is a test's
(`test_an_own_call_is_one_call`), since Lean doesn't see the writer. -/
def Rendering.partition (rs : List Rendering) (own unwritten judged : List String)
    (coverage : List (String × String × Nat)) : Bool :=
  let native := (coverage.filter (·.2.1 == "native")).map (·.1) ++ beyond
  let whole := (rs.filter (·.whole)).map (·.construct)
  let byHand := (coverage.filter (·.2.1.startsWith "hand-built")).map (·.1)
  native.all (fun c => [whole, own, unwritten, judged].countP (·.contains c) == 1) &&
    own.all (native ++ byHand).contains && unwritten.all native.contains &&
    judged.all aggNames.contains &&
    rs.all fun r => r.whole || r.exception || own.contains r.construct

/-- The renderings, as JSON: the construct, the hook, the facts and the range
(`--lowering-table`'s `"<engine>_renderings"`). -/
def Rendering.json (rs : List Rendering) : Lean.Json :=
  Lean.Json.arr (rs.map fun r => Lean.Json.mkObj [("construct", Lean.toJson r.construct),
    ("hook", Lean.toJson r.hook), ("facts", Lean.toJson r.facts),
    ("params", match r.params with
      | some (lo, hi) => Lean.toJson [lo, hi]
      | none => Lean.Json.null),
    ("operands", Lean.toJson (r.operands.map fun o => (reprStr o).splitOn "." |>.getLast!)),
    ("exception", Lean.toJson r.exception)]).toArray

/-- The constructs that are the engine's own call, those the writer refuses, and the aggregates
`judged` by their rows, as JSON
(`--lowering-table`'s `"<engine>_own"`): the test of the writers reads them there. -/
def Rendering.ownJson (own unwritten judged : List String) : Lean.Json :=
  Lean.Json.mkObj [("calls", Lean.toJson own), ("unwritten", Lean.toJson unwritten),
    ("judged", Lean.toJson judged)]

namespace LoweringExport

open Lean (Json)

/-- A function's name in the export: the model's, with its parameters. -/
def unName : UnFn → String
  | .isNum _ => "isNum" | .isNull => "isNull" | .not => "not" | .ffloor => "ffloor"
  | .raise _ => "raise" | .fmath f => s!"fmath:{f.name}"
  | .fit m w => s!"fit:{m.name}:{w.bits}"
  -- One name for every digit count or scale: the count is the call's `"d"`, the scale its `"k"`.
  | .froundTo _ => "Substrait.UnFn.froundTo"
  | .dtrunc _ => "Substrait.UnFn.dtrunc" | .dround _ => "Substrait.UnFn.dround"
  | f => reprStr f

def binName : BinFn → String
  | .eq => "eq" | .lt => "lt" | .and => "and" | .or => "or" | .add => "add" | .sub => "sub"
  | .dadd => "dadd" | .dsub => "dsub" | .dmul => "dmul" | .dmod => "dmod" | .imod => "imod"
  | .idiv => "idiv"
  | .fadd => "fadd" | .fsub => "fsub" | .fmul => "fmul" | .fdiv => "fdiv" | .fmod => "fmod"
  | .fdivIeee => "fdivIeee" | .fpow => "fpow" | .fatan2 => "fatan2" | .bit op => s!"bit:{op.name}"
  -- One name for every length and either start rule: the length is the call's `"n"`.
  | .substr _ _ => "Substrait.BinFn.substr"
  | f => reprStr f

/-- A literal: a double by its code (`core/Sverify/Core/Float.lean`), a date by
its days since 1970-01-01. -/
def litJson : Value → Json
  | .null => Json.mkObj [("null", true)]
  | .bool b => Json.mkObj [("bool", b)]
  | .int i => Json.mkObj [("int", toString i)]
  | .float c => Json.mkObj [("code", toString c)]
  | .date d => Json.mkObj [("date", toString d)]
  | .str s => Json.mkObj [("str", s)]
  | v => Json.mkObj [("unsupported", reprStr v)]

/-- A call as JSON, of the argument `a`: the function's name and its parameters. -/
def unJson (f : UnFn) (a : Json) : Json :=
  Json.mkObj ([("fn", Json.str (unName f)), ("args", Json.arr #[a])] ++
    match f with
    | .raise m => [("message", Json.str m)]
    | .froundTo d => [("d", Lean.toJson d)]
    | .dtrunc k | .dround k => [("k", Lean.toJson k)]
    | _ => [])

@[inherit_doc unJson]
def binJson (f : BinFn) (a b : Json) : Json :=
  Json.mkObj ([("fn", Json.str (binName f)), ("args", Json.arr #[a, b])] ++
    match f with
    | .substr n _ => [("n", match n with | some k => Lean.toJson k | none => Json.null)]
    | _ => [])

def ifJson (c t e : Json) : Json := Json.mkObj [("if", c), ("then", t), ("else", e)]

/-- A template as JSON: fields, literals, calls and `CASE`s. -/
def exprJson : Expr → Json
  | .field i => Json.mkObj [("field", i)]
  | .lit v => litJson v
  | .un f a => unJson f (exprJson a)
  | .bin f a b => binJson f (exprJson a) (exprJson b)
  | .ifThen c t e => ifJson (exprJson c) (exprJson t) (exprJson e)
  | .hof .. => Json.mkObj [("unsupported", "a higher-order function")]

/-- The `FLOOR` templates of the core (`Expr.floorDivOf`, `Expr.floorModOf`,
`Expr.floorFmodOf`), with the arguments as fields 0 and 1: the SQL writer's
`division_type: FLOOR` renders these (#1202). -/
def floorJson : Json :=
  Json.mkObj [("div", exprJson (Expr.floorDivOf (.field 0) (.field 1))),
    ("mod", exprJson (Expr.floorModOf (.field 0) (.field 1))),
    ("fmod", exprJson (Expr.floorFmodOf (.field 0) (.field 1)))]

/-- The constructs a table's export looks at: every function with finite
parameters, from the types themselves (`finite_values%`). A function with an
infinite parameter (a message, a decimal scale) is left out: native, refused, or
hand-built (Polars's decimal rescale, `Polars.droundEntry`), and the
translations write it themselves. -/
def unFns : List UnFn := finite_values% UnFn
def binFns : List BinFn := finite_values% BinFn

variable [Boxes.Ambient]
/-- The entries of a table that are not the native call. -/
def tableJson {p : Profile} (L : Lowering p) : Json :=
  let un := unFns.filterMap fun f => (L.un f).bind fun e =>
    let native := Expr.un f (.field 0)
    if e.tmpl == native then none
    else some (Json.mkObj [("fn", Json.str (unName f)), ("arity", (1 : Nat)),
      ("template", exprJson e.tmpl)])
  let bin := binFns.filterMap fun f => (L.bin f).bind fun e =>
    let native := Expr.bin f (.field 0) (.field 1)
    if e.tmpl == native then none
    else some (Json.mkObj [("fn", Json.str (binName f)), ("arity", (2 : Nat)),
      ("template", exprJson e.tmpl)])
  Json.arr (un ++ bin).toArray

end LoweringExport

end Substrait
