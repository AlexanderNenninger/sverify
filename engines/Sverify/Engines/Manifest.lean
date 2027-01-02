import Sverify.Core.Digest
import Sverify.Engines.Entry
import Sverify.Engines.Families
import Sverify.Engines.Transfer

/-!
# An engine's manifest (#5010, ruling 494 Amendment A)

A `Manifest` is everything the checker needs to answer for one engine, and every claim the
engine's package makes, each with its evidence, as one JSON file. `Manifest.print` writes it and
`Manifest.read` reads it back; `substrait-check --manifest ENGINE` and `--check-manifest FILE`
call them.

Each section is a Lean structure, one key per field: the JSON instances are derived from the
types, so a field or a behaviour added to one is printed and read without a second place to
change. `--options` and `--lowering-table` are views for Python, computed from the same values.

`Manifest.read` takes a file only where printing what it read gives the file's contents again, so
a key it does not know, or one that is missing, is refused by its path (`Json.diff?`). That the
two are inverse is tested (`Manifest.roundTrips`), not proved (`docs/trusted-base.md`).

The seal is the SHA-256 of the contents. It finds a file that was cut, merged or edited by hand.
It is no signature: whoever writes the file can compute it.
-/

namespace Substrait

open Lean (Json ToJson FromJson toJson fromJson?)

/-! ## The encoding -/

/-- A rational is its numerator and denominator, `"9/2"`: the canonical form has no fraction. -/
instance : ToJson Rat := ⟨fun q => s!"{q.num}/{q.den}"⟩

instance : FromJson Rat where
  fromJson? j := do
    let s ← j.getStr?
    match s.splitOn "/" with
    | [n, d] => match n.toInt?, d.toNat? with
      | some n, some d => if d == 0 then throw s!"{s}: a denominator of 0" else return mkRat n d
      | _, _ => throw s!"{s} is no fraction of two integers"
    | _ => throw s!"{s} is no fraction of two integers"

deriving instance ToJson, FromJson for Choice, ProfileTable
deriving instance ToJson, FromJson for RowsObs, ElemsObs, DecObs, FloatObs, ZeroNaNObs, TimeUnit,
  TimeObs, StringObs, ErrorObs, Obs, Cls, Evidence, ObsRow
deriving instance ToJson, FromJson for RerunStmt, ShimCost, Rendering

deriving instance ToJson, FromJson for FMath, OverflowMode, IntWidth, NumKind, BitOp, ListOp, HoFn,
  Time.DatePart, Time.TimeUnit
deriving instance ToJson, FromJson for UnFn
deriving instance ToJson, FromJson for BinFn
deriving instance ToJson, FromJson for Value
deriving instance ToJson, FromJson for Substrait.Expr
deriving instance BEq for Rendering
deriving instance ToJson, FromJson for Hole, Template, Values, Form, Family.Case, Family

/-! ## The sections -/

/-- The commit a build ran on, and whether its tree had no other change. -/
structure Manifest.Source where
  commit : String
  clean : Bool
  deriving ToJson, FromJson, BEq, Repr

/-- Which sverify an engine's claims were made against: the hash of its Lean sources, which is
compared, and its version, which a message names. -/
structure Manifest.Model where
  hash : String
  sverify : String
  deriving ToJson, FromJson, BEq, Repr

/-- What the file is and which build printed it. Python reads this section alone. -/
structure Manifest.Header where
  /-- The version of the manifest's schema (`Manifest.schema`). -/
  schema : Nat
  engine : String
  /-- The engine versions the facts were probed at. -/
  versions : List String
  /-- The versions the profile holds at (`EngineProfile.versionRange`): the lowest and the first above
  it, or none. -/
  version_range : Option (String × String)
  /-- The sverify the claims were made against; none where the build could not say, or for a
  manifest written by hand. -/
  model : Option Manifest.Model
  /-- The Lean toolchain of the build; none for a manifest written by hand. -/
  toolchain : Option String
  /-- Did the build check the generated entries' proofs (`--build`)? -/
  generated_proofs : Bool
  /-- The axioms that the theorems the manifest names rest on (`with_axioms%`). None where the build did
  not say: the manifest's proofs then count as tests (`Manifest.capped`). -/
  axioms : Option (List String)
  source : Option Manifest.Source
  deriving ToJson, FromJson, BEq, Repr

/-- The engine's choice table (`ProfileTable`), whose name and version the header states. -/
structure Manifest.Table where
  choices : List (Option String × String × Choice)
  facts : List (String × List String)
  deriving ToJson, FromJson, BEq

/-- The rest of `EngineProfile`, beside its table and rows. -/
structure Manifest.Traits where
  shims : List (String × ShimCost)
  executes : String
  missing : List (String × List String)
  /-- The facts that say so, or none where the engine has functions of its own. -/
  sameLibm : Option (List String)
  context : Option ContextFact
  /-- The theorem that covers an exact run, by name. -/
  exactRuns : Option String
  /-- The theorem that covers the keys of an exact run, by name. -/
  exactKeys : Option String
  elemUlps : List (String × Rat)
  reruns : RerunTable
  /-- `EngineEntry.unmodelled`. -/
  «unmodelled» : List (String × String)
  deriving ToJson, FromJson, BEq

/-- An exactness decision the engine selects (`Lowering.ExactChoice`). -/
structure Manifest.Decision where
  /-- The kind, by name (`ExactKind.all`). -/
  kind : String
  /-- The theorem that the engine meets the kind's claim, by name. -/
  claim : String
  deriving ToJson, FromJson, BEq

/-- What the engine's rendering of a function asks for at an option (`LoweredEntry.asks`). -/
structure Manifest.Ask where
  /-- The function, as the templates write it (`LoweringExport.unName`). -/
  fn : String
  option : String
  behaviour : Behaviour
  deriving ToJson, FromJson, BEq

/-- An engine's lowering: an entry for every function whose parameters are finite, in the types'
order (`LoweringExport.unFns`, `binFns`), and the families of the others. -/
structure Manifest.LoweringTable where
  un : List (UnFn × Form Substrait.Expr) := []
  bin : List (BinFn × Form Substrait.Expr) := []
  families : List Family := []
  renderings : List Rendering := []
  asks : List Manifest.Ask := []
  /-- At most one: no theorem composes two. -/
  decisions : List Manifest.Decision := []
  deriving ToJson, FromJson, BEq

/-- How a SQL construct lifts: the Substrait expression over its arguments (field references `0`,
`1`, …), or for an aggregate its measures and the expression that finishes them, as
`--lift-table` prints them; or why the lift refuses it. -/
inductive Manifest.LiftForm where
  | template (tmpl : Json)
  | refused (reason : String)
  deriving ToJson, FromJson, BEq

/-- One SQL function or aggregate of a lift table, at one signature. -/
structure Manifest.LiftRow where
  construct : String
  /-- The Substrait types of the arguments and of the result. -/
  args : List String
  result : String
  form : Manifest.LiftForm
  /-- The generated entry whose type holds the proof that the template means the construct
  (`LiftSurface.Entry.agree`); none for a refused row. A build that did not check the generated
  proofs (`Header.generated_proofs`) gives it as tested. -/
  «proved» : Option String
  deriving ToJson, FromJson, BEq

/-- What an engine's SQL functions and aggregates lift to under one reading. -/
structure Manifest.LiftTable where
  scalars : List Manifest.LiftRow
  aggregates : List Manifest.LiftRow
  deriving ToJson, FromJson, BEq

/-- The rows of a table that are neither proved nor refused. -/
def Manifest.LiftTable.unproved (t : Manifest.LiftTable) : List String :=
  (t.scalars ++ t.aggregates).filterMap fun r => match r.form, r.proved with
    | .template _, some _ | .refused _, none => none
    | _, _ => some r.construct

/-- How the engine's SQL is read. Absent for an engine without a SQL dialect. -/
structure Manifest.Lift where
  /-- The SQL with the engine's own meaning (`semantics=` the engine's name). -/
  own : Manifest.LiftTable
  /-- The SQL with the portable meaning (`semantics="portable"`). -/
  portable : Manifest.LiftTable
  /-- The theorem that a portable template gives the engine's value wherever it gives one (D54). -/
  refines : String
  /-- Does a verdict under the engine's own semantics stand for the engine's own run
  (`EngineProfile.ownVerdict`)? Only where every row of `own` is proved or refused. -/
  ownVerdict : Bool
  deriving ToJson, FromJson, BEq

/-- A scalar function of the engine's own whose value sverify doesn't model (`BlackBox.Scalar`), as the
engine's package states it. Its types, laws and sample are written as `--black-boxes` and `--rows`
print them. -/
structure Manifest.BlackBoxScalar where
  /-- The function's name in a plan: the engine's, an underscore, and the function. -/
  name : String
  /-- The engine's SQL for it, with `{0}`, `{1}`, … for the arguments. -/
  sql : String
  args : List String
  result : String
  strict : Bool
  /-- `never` or `sometimes`. -/
  raises : String
  laws : List Json
  sample : Json
  /-- What shows that it is a function of its arguments. -/
  evidence : Evidence
  deriving ToJson, FromJson, BEq

/-- An aggregate of the engine's own whose value sverify doesn't model (`BlackBox.Aggregate`). -/
structure Manifest.BlackBoxAggregate where
  name : String
  sql : String
  arg : String
  result : String
  raises : String
  /-- The result without values. -/
  empty : Json
  laws : List Json
  sample : Json
  evidence : Evidence
  deriving ToJson, FromJson, BEq

/-- The engine's own functions that a plan may call as black boxes (ruling 682), which the checker reads
as a catalogue (`Manifest.BlackBoxes.read`). -/
structure Manifest.BlackBoxes where
  scalars : List Manifest.BlackBoxScalar
  aggregates : List Manifest.BlackBoxAggregate
  deriving ToJson, FromJson, BEq

/-- Each type of a black box under the name that `--black-boxes` and a manifest give it. -/
def BlackBox.Ty.names : List (BlackBox.Ty × String) :=
  [(.int, "int"), (.double, "double"), (.str, "str"), (.bool, "bool"), (.date, "date"),
    (.timestamp, "timestamp"), (.atom, "atom"), (.doubles, "doubles"), (.ints, "ints"), (.strs, "strs"),
    (.any, "any")]

def BlackBox.Ty.name (t : BlackBox.Ty) : String := (names.lookup t).getD ""

def BlackBox.Ty.ofName? (n : String) : Option BlackBox.Ty := (names.find? (·.2 == n)).map (·.1)

#guard BlackBox.Ty.names.all fun (t, n) => t.name == n && BlackBox.Ty.ofName? n == some t

namespace Manifest

/-! ### The functions as a catalogue

A row comes with no function, so the checker never computes one (`BlackBox.unevaluated`): what it proves
of a plan holds for every function that fits the row. Each part of a row is read or refused. -/

/-- A type a row names. -/
def boxType (key n : String) : Except String BlackBox.Ty :=
  match BlackBox.Ty.ofName? n with
  | some t => .ok t
  | none => .error s!"{key}: {n}: a type this sverify does not know; it knows \
      {", ".intercalate (BlackBox.Ty.names.map (·.2))}"

/-- The type of a result, which is one type: `atom` and `any` stand for several. -/
def boxResult (n : String) : Except String BlackBox.Ty := do
  let t ← boxType "result" n
  if t == .atom || t == .any then throw s!"result: {n}: stands for several types, and a result has one"
  return t

/-- The code of the double nearest to `q`, as a manifest states one: a whole number or a fraction, `"1/2"`.
None where `q` is past the largest double. A bound keeps its sense when it is rounded so: no double lies
between `q` and the nearest one. -/
def boxDouble (j : Json) : Option Int := do
  let q : Rat ← match (fromJson? j : Except String Int) with
    | .ok i => some i
    | .error _ => (fromJson? j : Except String Rat).toOption
  guard (q.num.natAbs ≤ (2 ^ 53 - 1) * 2 ^ 971 * q.den)
  return FloatCode.signedCode (decide (q.num < 0)) (FloatCode.roundRat (q.num.natAbs * 2 ^ 1074) q.den)

#guard (boxDouble 1, boxDouble "1/2", boxDouble "-1/3", boxDouble 0) ==
  (some (FloatCode.ofFloat 1.0), some (FloatCode.ofFloat 0.5), some (FloatCode.ofFloat (-1.0 / 3.0)), some 0)
#guard boxDouble (toJson ((2 ^ 53 - 1) * 2 ^ 971 : Int)) == some (FloatCode.ofFloat 1.7976931348623157e308) &&
  boxDouble (toJson (2 ^ 1024 : Int)) == none && boxDouble "0.5" == none && boxDouble .null == none

/-- A value of type `t`: a double as `boxDouble` reads it, a date in days and a timestamp in microseconds
since 1970-01-01. -/
def boxValue (key : String) (t : BlackBox.Ty) (j : Json) : Except String Value :=
  let wrong {α : Type} : Except String α := .error s!"{key}: {j.compress}: no value of type {t.name}"
  let int (f : Int → Value) (j : Json) : Except String Value :=
    match (fromJson? j : Except String Int) with | .ok i => .ok (f i) | .error _ => wrong
  let dbl (j : Json) : Except String Value := ((boxDouble j).map (.ok <| .float ·)).getD wrong
  let str (j : Json) : Except String Value := match j with | .str s => .ok (.str s) | _ => wrong
  let list (f : Json → Except String Value) : Except String Value := match j with
    | .arr vs => .list <$> vs.toList.mapM fun v => if v == .null then .ok .null else f v
    | _ => wrong
  if j == .null then .ok .null else match t with
    | .int => int .int j
    | .double => dbl j
    | .date => int .date j
    | .timestamp => int .ts j
    | .str => str j
    | .bool => match j with | .bool b => .ok (.bool b) | _ => wrong
    | .ints => list (int .int)
    | .doubles => list dbl
    | .strs => list str
    | .atom | .any => wrong

/-- A law of a result of type `t`, its bound as `boxValue` reads a value. A bound on a value that has no number would say nothing
(`BlackBox.Law.holds`), so it is refused. -/
def boxLaw (t : BlackBox.Ty) (j : Json) : Except String BlackBox.Law :=
  let bound (k : Json) (f : Int → BlackBox.Law) : Except String BlackBox.Law :=
    if ![.int, .double, .date, .timestamp].contains t then
      .error s!"laws: {j.compress}: a bound, and the result is of type {t.name}"
    else match boxValue "laws" t k with
      | .ok (.int k) | .ok (.float k) | .ok (.date k) | .ok (.ts k) => .ok (f k)
      | _ => .error s!"laws: {j.compress}: the bound is no value of type {t.name}"
  match j with
  | .arr #[.str "non_null"] => .ok .nonNull
  | .arr #[.str "at_least", k] => bound k .atLeast
  | .arr #[.str "at_most", k] => bound k .atMost
  | _ => .error s!"laws: {j.compress}: a law this sverify does not know"

def boxRaises : String → Except String BlackBox.Raises
  | "never" => .ok .never
  | "sometimes" => .ok .sometimes
  | r => .error s!"raises: {r}: never or sometimes"

/-- Is `n` a name for a function of the engine's own: the engine's, an underscore, and the function? -/
def boxNamed (engine n : String) : Bool :=
  let first := engine ++ "_"
  n.startsWith first && n.length > first.length &&
    n.all fun c => ('a' ≤ c && c ≤ 'z') || c.isDigit || c == '_'

/-- What holds of a scalar's and of an aggregate's row, of `args` arguments. The SQL is empty where
none can be written from the arguments; else it has each of them, and no other. The evidence names what
shows that the function gives equal results on equal arguments, which no proof can: sverify has no
definition of it. -/
def boxCommon (engine name sql : String) (args : Nat) (evidence : Evidence) : Except String Unit := do
  unless boxNamed engine name do
    throw s!"name: a function of {engine}'s own is named {engine}_ and the function, in lower-case \
      letters, digits and _"
  let held (i : Nat) : Bool := (sql.splitOn ("{" ++ toString i ++ "}")).length > 1
  unless sql.isEmpty do
    if let some i := (List.range args).find? (!held ·) then
      throw s!"sql: has no \{{i}}, and the function takes {args} argument(s)"
    if held args then throw s!"sql: has \{{args}}, and the function takes {args} argument(s)"
  match evidence with
  | .proved thm _ => throw s!"evidence: {thm}: no theorem is about a function that sverify has no \
      definition of; name the facts that show it"
  | .tested ids _ | .probed ids _ => if ids.all (·.isEmpty) then unshown
  | .none => unshown
where
  unshown : Except String Unit := throw "evidence: names nothing that shows that equal arguments give equal results"

def boxSample (t : BlackBox.Ty) (laws : List BlackBox.Law) (j : Json) : Except String Value := do
  let v ← boxValue "sample" t j
  unless BlackBox.ok t laws true v do
    throw s!"sample: {j.compress}: no value of type {t.name} that keeps the laws"
  return v

def BlackBoxScalar.read (engine : String) (b : BlackBoxScalar) : Except String BlackBox.Scalar := do
  boxCommon engine b.name b.sql b.args.length b.evidence
  unless b.args.length == 1 || b.args.length == 2 do
    throw s!"args: {b.args.length} of them, and a plan calls a black box with one or two"
  let result ← boxResult b.result
  let laws ← b.laws.mapM (boxLaw result)
  return { name := b.name, sql := b.sql, args := ← b.args.mapM (boxType "args"), result
           strict := b.strict, raises := ← boxRaises b.raises, laws
           sample := ← boxSample result laws b.sample }

def BlackBoxAggregate.read (engine : String) (b : BlackBoxAggregate) :
    Except String BlackBox.Aggregate := do
  boxCommon engine b.name b.sql 1 b.evidence
  let result ← boxResult b.result
  let laws ← b.laws.mapM (boxLaw result)
  let empty ← boxValue "empty" result b.empty
  unless result.has empty do throw s!"empty: {b.empty.compress}: no value of type {b.result}"
  return { name := b.name, sql := b.sql, arg := ← boxType "arg" b.arg, result
           raises := ← boxRaises b.raises, empty, laws, sample := ← boxSample result laws b.sample }

def BlackBoxes.names (b : BlackBoxes) : List String :=
  b.scalars.map (·.name) ++ b.aggregates.map (·.name)

/-- The rows as a catalogue of `engine`'s. Why not otherwise, by the function and the key. -/
def BlackBoxes.read (engine : String) (b : BlackBoxes) : Except String Boxes := do
  let of {α : Type} (name : String) (row : Except String α) : Except String α :=
    row.mapError fun e => s!"black_boxes: {name}: {e}"
  let scalars ← b.scalars.mapM fun s => of s.name (s.read engine)
  let aggregates ← b.aggregates.mapM fun a => of a.name (a.read engine)
  if let some n := b.names.find? fun n => b.names.count n > 1 then
    throw s!"black_boxes: {n}: stated twice"
  return { scalars, aggregates }

end Manifest

/-- The theorems the engine's soundness rests on, by name. -/
structure Manifest.Theorems where
  /-- `EngineEntry.soundName`. -/
  sound : String
  /-- `EngineEntry.sideName`. -/
  side : String
  /-- `EngineEntry.guardFree` and `marks`, by name. -/
  guardFree : Option String
  marks : Option String
  /-- Every theorem the manifest names elsewhere, which the build that printed it holds. -/
  cited : List String
  deriving ToJson, FromJson, BEq, Repr

/-- One engine, as its manifest states it. The header and the functions are always there. The `lowering`
is there where the build has the proof that the engine lowers by it (`EngineEntry.lowers`), and in a
manifest without a table. The `table`, `rows`, `profile` and `settings` are there together, or not at all for an engine
without a profile. A manifest without proofs has no `theorems`. A section that is absent says so, and stands for no
default. -/
structure Manifest where
  header : Manifest.Header
  lowering : Option Manifest.LoweringTable := none
  functions : EngineFunctions := {}
  black_boxes : Option Manifest.BlackBoxes := none
  table : Option Manifest.Table := none
  /-- The engine's observation rows as its entry states them. What reruns give is added where
  they are read (`withReruns`, `Manifest.toRows`). -/
  rows : Option ObsTable := none
  profile : Option Manifest.Traits := none
  settings : Option (List EngineSetting) := none
  lift : Option Manifest.Lift := none
  theorems : Option Manifest.Theorems := none
  deriving ToJson, FromJson, BEq

/-! ## From a build -/

namespace Manifest

/-- The schema this checker prints and reads. A change of the format gets the next number. -/
def schema : Nat := 2

/-- The reason a function in `missing` is refused with. -/
def missingReason (missing : List (String × List String)) (c : Functions.Ctor) : Option String := do
  let row ← Functions.rowOf c
  let facts ← missing.lookup row.name
  return s!"the engine has no such function ({", ".intercalate facts})"

/-- A function as the templates write it. -/
def writtenName : Functions.Ctor → String
  | .un f => LoweringExport.unName f
  | .bin f => LoweringExport.binName f
  | .agg f => reprStr f
  | .hof f => reprStr f

def Ask.of : Functions.Ctor × String × Behaviour → Ask
  | (c, option, behaviour) => { fn := writtenName c, option, behaviour }

/-- The function of the lowering that the templates write as `name`. -/
def ctorWritten? (name : String) : Option Functions.Ctor :=
  ((LoweringExport.unFns ++ Family.unCalls).map Functions.Ctor.un ++
    (LoweringExport.binFns ++ Family.binCalls).map Functions.Ctor.bin).find? (writtenName · == name)

variable [Boxes.Ambient] in
/-- The lowering of `l` as the manifest states it. `missing` are the functions the engine has no
expression for: the lowering speaks of the model's profile of the engine, which may give them a
value, and the manifest says that the engine refuses them. -/
def LoweringTable.of (l : LoweredEntry) (missing : List (String × List String)) : LoweringTable :=
  let why (c : Functions.Ctor) : String := (l.refusals.lookup c).getD ""
  { un := LoweringExport.unFns.map fun f => (f, match missingReason missing (.un f), l.lowering.un f with
      | some why, _ => .refused why
      | none, some e => if e.tmpl == .un f (.field 0) then .native e.exact e.onDbl
        else .template e.tmpl e.exact e.onDbl
      | none, none => .refused (why (.un f)))
    bin := LoweringExport.binFns.map fun f => (f, match missingReason missing (.bin f), l.lowering.bin f with
      | some why, _ => .refused why
      | none, some e => if e.tmpl == .bin f (.field 0) (.field 1) then .native e.exact e.onDbl
        else .template e.tmpl e.exact e.onDbl
      | none, none => .refused (why (.bin f)))
    families := l.families
    renderings := l.renderings
    asks := l.asks.map Ask.of
    decisions := l.decision.toList.map fun d =>
      { kind := d.kind.name, claim := reportedName d.claimName } }

/-- The kind of exactness decision a printed lowering selects, by its name (`Manifest.decisionProblem?`
holds it to the kind's needs). Its rewrite gives the same rows whatever the engine (`ExactKind.same`), so
it needs no proof of the engine's. -/
def LoweringTable.kind? [Boxes.Ambient] (l : LoweringTable) : Option ExactKind :=
  l.decisions.head?.bind fun d => ExactKind.all.find? (·.name == d.kind)

/-- The functions the lowering writes with a template and those of its kind (`ExactKind.rows`), as
`--lowering-table` prints an engine's (`LoweredEntry.tableJson`). -/
def LoweringTable.tableJson [Boxes.Ambient] (l : LoweringTable) : Json :=
  let row (fn : String) (arity : Nat) : Form Substrait.Expr → Option Json
    | .template tmpl .. => some (Json.mkObj [("fn", Json.str fn), ("arity", arity),
        ("template", LoweringExport.exprJson tmpl)])
    | _ => none
  Json.arr ((l.un.filterMap fun (f, x) => row (LoweringExport.unName f) 1 x) ++
    (l.bin.filterMap fun (f, x) => row (LoweringExport.binName f) 2 x) ++
    ((l.kind?.map (·.rows)).getD [])).toArray

/-- Is the entry one the engine runs? -/
def _root_.Substrait.Form.runs {T : Type} : Form T → Bool
  | .refused _ => false
  | _ => true

/-- Does the lowering run the function, at some value of its parameter? -/
def LoweringTable.runs (l : LoweringTable) : Functions.Ctor → Bool
  | .un f => match f.family? with
    | some (fn, _) => family fn
    | none => (l.un.lookup f).any (·.runs)
  | .bin f => match f.family? with
    | some (fn, _, _) => family fn
    | none => (l.bin.lookup f).any (·.runs)
  | _ => false
where family (fn : String) : Bool := l.families.any fun F => F.fn == fn && F.cases.any (·.form.runs)

/-- The first entry that is refused without a reason, by its key and its function. -/
def LoweringTable.unexplained? (l : LoweringTable) : Option String :=
  let silent {T : Type} : Form T → Bool := fun | .refused why => why.isEmpty | _ => false
  let first (table : String) (xs : List (String × Bool)) : Option String :=
    xs.zipIdx.findSome? fun ((fn, bad), i) =>
      if bad then some s!"lowering.{table}[{i}]: {fn}: refused, and no reason" else none
  first "un" (l.un.map fun (f, x) => (writtenName (.un f), silent x)) <|>
    first "bin" (l.bin.map fun (f, x) => (writtenName (.bin f), silent x)) <|>
    first "families" (l.families.map fun F => (F.fn, F.cases.any (silent ·.form)))

/-- What is wrong with an ask, by its key, or none: its function is one the lowering runs, which reads
the option, and the behaviour is one of the option's. -/
def LoweringTable.askProblem? (l : LoweringTable) : Option String :=
  l.asks.zipIdx.findSome? fun (a, i) =>
    let why : Option String := match ctorWritten? a.fn, OptionSpec.find? a.option with
      | none, _ => some s!"{a.fn}: a function this sverify does not know"
      | some c, spec? =>
        if !l.runs c then some s!"{a.fn}: a function the lowering refuses"
        else match spec? with
          | none => some s!"{a.option}: an option this sverify does not know"
          | some spec =>
            if !(ctorReads c).any (·.2.1 == a.option) then some s!"{a.fn} does not read {a.option}"
            else if !spec.core.contains a.behaviour then
              some s!"{a.behaviour}: a behaviour of {a.option} this sverify does not know"
            else none
    why.map (s!"lowering.asks[{i}]: " ++ ·)

/-- The first function in `missing` that the lowering does not refuse, by its name in a plan. -/
def LoweringTable.missing? (l : LoweringTable) (missing : List (String × List String)) : Option String :=
  let named (c : Functions.Ctor) : Option String :=
    (Functions.rowOf c).bind fun r => (missing.lookup r.name).map fun _ => r.name
  let cs : List Functions.Ctor := l.un.map (fun (f, _) => .un f) ++ l.bin.map (fun (f, _) => .bin f) ++
    Family.unCalls.map Functions.Ctor.un ++ Family.binCalls.map Functions.Ctor.bin
  cs.findSome? fun c => (named c).filter fun _ => l.runs c

/-- The functions that the lowering refuses and never runs, by their names in a plan. -/
def LoweringTable.refused (l : LoweringTable) : List String :=
  let stated : List (Functions.Ctor × Bool) :=
    l.un.map (fun (f, x) => (.un f, x.runs)) ++ l.bin.map fun (f, x) => (.bin f, x.runs)
  let named := stated.filterMap fun (c, runs) => (Functions.rowOf c).map fun r => (r.name, runs)
  ((named.filter (!·.2)).map (·.1)).eraseDups.filter fun n => !named.contains (n, true)

/-- The functions that the lowering refuses and `functions` and `profile.missing` don't name. A
plan that calls one isn't refused for it: the engine may run it all the same, as Polars runs `%` of
doubles. -/
def unrefused (m : Manifest) : List String :=
  let missing := (m.profile.map (·.missing.map (·.1))).getD []
  ((m.lowering.map (·.refused)).getD []).filter fun n =>
    !(m.functions.refused.any (·.name == n) || m.functions.extra.contains n || missing.contains n)

/-- The kinds of exactness decision the lowering selects. -/
def decisions (m : Manifest) : List Decision := (m.lowering.map (·.decisions)).getD []

/-- The theorems the manifest names, each with its key: of its rows and reruns, of an exact run, of its
lift and of its decision, and those `theorems` names beside its list. -/
def cites (m : Manifest) : List (String × String) :=
  let evidence (key : String) : Evidence → List (String × String)
    | .proved thm _ => [(key, thm)]
    | _ => []
  let rows := (m.rows.getD []).zipIdx.flatMap fun ((_, _, r), i) =>
    evidence s!"rows[{i}].evidence" r.evidence ++ evidence s!"rows[{i}].rerunEvidence" r.rerunEvidence
  let profile := m.profile.toList.flatMap fun p =>
    (p.reruns.zipIdx.flatMap fun ((_, _, _, ev), i) => evidence s!"profile.reruns[{i}]" ev) ++
      p.exactRuns.toList.map ("profile.exactRuns", ·) ++
      p.exactKeys.toList.map ("profile.exactKeys", ·)
  let lift := m.lift.toList.flatMap fun l =>
    ("lift.refines", l.refines) :: [("own", l.own), ("portable", l.portable)].flatMap fun (k, t) =>
      (t.scalars ++ t.aggregates).filterMap fun r => r.proved.map (s!"lift.{k}.{r.construct}", ·)
  let theorems := m.theorems.toList.flatMap fun t => ("theorems.sound", t.sound) ::
    (t.guardFree.toList.map ("theorems.guardFree", ·) ++ t.marks.toList.map ("theorems.marks", ·))
  rows ++ profile ++ lift ++ m.decisions.map (("lowering.decisions", ·.claim)) ++ theorems

/-- What a build knows of itself. -/
structure Build where
  model : Option Model
  toolchain : Option String
  generatedProofs : Bool
  source : Option Source := none

/-- A build that says nothing of itself. -/
def Build.unknown : Build := { model := none, toolchain := none, generatedProofs := false }

/-- The manifest of the entry `e`, printed by the build `b`; `lift` is how its SQL is read, for an engine
with a dialect. Its lowering is the entry's, which the entry proves to be the engine's
(`EngineEntry.lowers`), and an entry without one gives a manifest without one. It states no axioms: `with_axioms%` adds them, in a file where
every theorem it names is built. -/
def ofEntry (b : Build) (e : EngineEntry) (lift : Option Lift := none) : Manifest :=
  letI := Boxes.Ambient.none
  let r := e.rows
  let named (n? : Option Lean.Name) : Option String := n?.map reportedName
  let m : Manifest := {
    header := { schema, engine := r.name, versions := r.table.version :: r.alsoProbed,
                version_range := r.versionRange, model := b.model, toolchain := b.toolchain,
                generated_proofs := b.generatedProofs, axioms := none, source := b.source }
    lowering := e.lowered.map (.of · e.missing)
    functions := r.functions
    table := some { choices := r.table.choices, facts := r.table.facts }
    rows := some e.engine.obs
    profile := some { shims := r.shims, executes := r.executes, missing := r.missing,
                      sameLibm := if r.sameLibm.isEmpty then none else some r.sameLibm
                      context := r.context, exactRuns := named r.exactRuns,
                      exactKeys := named r.exactKeys,
                      elemUlps := r.elemUlps, reruns := r.reruns, «unmodelled» := e.«unmodelled» }
    settings := some r.settings
    lift := lift.map fun l => { l with ownVerdict := r.ownVerdict }
    theorems := some { sound := reportedName e.soundName, side := reportedName e.sideName,
                       guardFree := named e.guardFreeName?,
                       marks := named e.marksName?, cited := [] } }
  let cited := (m.cites.map (·.2)).eraseDups
  { m with theorems := m.theorems.map fun t => { t with cited } }

/-- The manifest with the axioms that `axioms` gives for its engine (`with_axioms%`). -/
def withAxioms (axioms : List (String × List String)) (m : Manifest) : Manifest :=
  { m with header := { m.header with axioms := axioms.lookup m.header.engine } }

/-- `f`'s manifests, each with its axioms (`withAxioms`). -/
def addAxioms (axioms : List (String × List String)) (f : Build → List Manifest) (b : Build) :
    List Manifest := (f b).map (·.withAxioms axioms)

/-- The engine's rows as the reports read them (`EngineEntry.rows`), from its manifest: none for
an engine without a profile. -/
def toRows (m : Manifest) : Option EngineProfile := do
  let t ← m.table
  let p ← m.profile
  return {
    table := { name := m.header.engine, choices := t.choices, facts := t.facts,
               version := m.header.versions.headD "" }
    obs := withReruns (← m.rows)
    shims := p.shims, executes := p.executes, alsoProbed := m.header.versions.drop 1,
    versionRange := m.header.version_range, context := p.context, functions := m.functions,
    settings := m.settings.getD [], missing := p.missing, sameLibm := p.sameLibm.getD []
    exactRuns := p.exactRuns.map fun n => `Substrait ++ n.toName
    exactKeys := p.exactKeys.map fun n => `Substrait ++ n.toName
    ownVerdict := m.lift.any (·.ownVerdict), elemUlps := p.elemUlps, reruns := p.reruns }

/-! ## Printing and reading -/

/-- The seal of a manifest's contents: the SHA-256 of their canonical form. That is what
`Json.compress` writes of the parsed value, not the file's own bytes: no whitespace, the keys of
every object in Lean's order of strings (by code point), and integers alone for numbers. -/
def sealOf (j : Json) : String := Digest.sha256 j.compress

/-- The manifest's sections, those that are absent left out. -/
def contents (m : Manifest) : Json :=
  match toJson m with
  | .obj ss => .obj (ss.filter fun _ v => !v.isNull)
  | j => j

/-- The manifest's JSON, its seal in the header. -/
def print (m : Manifest) : Json :=
  let contents := m.contents
  match contents.getObjVal? "header" with
  | .ok h => contents.setObjVal! "header" (h.setObjVal! "seal" (sealOf contents))
  | .error _ => contents

/-- The first place where `read` (what was read, printed again) and `file` differ, with why. -/
partial def diff? (path : String) (read file : Json) : Option String :=
  let at_ (k : String) := if path.isEmpty then k else s!"{path}.{k}"
  match read, file with
  | .obj a, .obj b =>
    let ka := a.toList.map (·.1)
    let kb := b.toList.map (·.1)
    match kb.find? (!ka.contains ·), ka.find? (!kb.contains ·) with
    | some k, _ => some s!"{at_ k}: a key this sverify does not know"
    | none, some k => some s!"{at_ k}: missing"
    | none, none => a.toList.findSome? fun (k, v) =>
        diff? (at_ k) v ((file.getObjVal? k).toOption.getD .null)
  | .arr a, .arr b =>
    if a.size != b.size then some s!"{path}: {b.size} values, of which {a.size} were read"
    else (List.range a.size).findSome? fun i =>
      diff? s!"{path}[{i}]" (a[i]?.getD .null) (b[i]?.getD .null)
  | a, b => if a == b then none else some s!"{path}: {b.compress} was read as {a.compress}"

/-- Is `m` one of the manifests `own` that the checker prints itself? What the header says of the build
that printed the file is not compared; its engine, versions and version range are. -/
def isOwn (m : Manifest) (own : Unit → List Manifest) : Bool :=
  (own ()).any fun b => m == { b with header := { m.header with
    schema := b.header.schema, engine := b.header.engine, versions := b.header.versions,
    version_range := b.header.version_range } }

end Manifest

/-! ## A manifest's view -/

/-- An entry, as a manifest states it, of the function that `call` calls natively. -/
def Form.view (call : Expr) : Form Expr → Option LoweringView.Entry
  | .native exact _ => some ⟨exact, true⟩
  | .template t exact _ => some ⟨exact, t == call⟩
  | .refused _ => none

/-- A function's scale is one the families are proved for (`Family.Of`). -/
def UnFn.familyStated : UnFn → Bool
  | .dtrunc k | .dround k => decide (k ≤ Family.maxScale)
  | _ => true

/-- An entry of a family, of the function that `call` calls natively. -/
def Family.Stated.view (call : Expr) (s : Family.Stated) : LoweringView.Entry := ⟨s.2.1, s.1 == call⟩

namespace Manifest

/-- **What the per-plan answers read of a manifest's lowering.** A function that it refuses, or that it
doesn't state, has no entry. -/
def LoweringTable.view (l : LoweringTable) : LoweringView
  | .un f => match Family.un l.families f with
    | some s => if f.familyStated then s.map (·.view (.un f (.field 0))) else none
    | none => (l.un.lookup f).bind (·.view (.un f (.field 0)))
  | .bin f => match Family.bin l.families f with
    | some s => s.map (·.view (.bin f (.field 0) (.field 1)))
    | none => (l.bin.lookup f).bind (·.view (.bin f (.field 0) (.field 1)))
  | .agg _ | .hof _ => none

theorem lookup_map_self {α β : Type} [BEq α] [LawfulBEq α] {g : α → β} {a : α} {b : β} :
    ∀ {xs : List α}, (xs.map fun x => (x, g x)).lookup a = some b → b = g a
  | [], h => by simp at h
  | x :: xs, h => by
    simp only [List.map_cons, List.lookup_cons] at h
    split at h
    · rename_i hx
      rw [← Option.some.inj h, eq_of_beq hx]
    · exact lookup_map_self h

variable [Boxes.Ambient]

/-- **What a printed lowering states of a function is the compiled entry's.** -/
theorem LoweringTable.view_of {l : LoweredEntry} {missing : List (String × List String)}
    {c : Functions.Ctor} {x : LoweringView.Entry} (h : (LoweringTable.of l missing).view c = some x) :
    l.lowering.view c = some x := by
  match c with
  | .agg _ | .hof _ => cases h
  | .un f =>
    simp only [LoweringTable.view] at h
    split at h
    · rename_i s hs
      split at h
      · rename_i hk
        rw [Lowering.view]
        have := l.familiesOf.un f s
          (fun k hf => by rcases hf with rfl | rfl <;> simpa [UnFn.familyStated] using hk) hs
        rw [← this] at h
        simpa [Family.Stated.view, Option.map_map, Function.comp_def] using h
      · cases h
    · obtain ⟨y, hy, hx⟩ := Option.bind_eq_some_iff.mp h
      have hy := lookup_map_self hy
      subst hy
      rw [Lowering.view]
      cases hm : missingReason missing (.un f) with
      | some _ => simp [hm, Form.view] at hx
      | none =>
        cases he : l.lowering.un f with
        | none => simp [hm, he, Form.view] at hx
        | some e =>
          simp only [hm, he] at hx
          split at hx <;> rename_i ht <;> simpa [Form.view, ht] using hx
  | .bin f =>
    simp only [LoweringTable.view] at h
    split at h
    · rename_i s hs
      rw [Lowering.view]
      have := l.familiesOf.bin f s hs
      rw [← this] at h
      simpa [Family.Stated.view, Option.map_map, Function.comp_def] using h
    · obtain ⟨y, hy, hx⟩ := Option.bind_eq_some_iff.mp h
      have hy := lookup_map_self hy
      subst hy
      rw [Lowering.view]
      cases hm : missingReason missing (.bin f) with
      | some _ => simp [hm, Form.view] at hx
      | none =>
        cases he : l.lowering.bin f with
        | none => simp [hm, he, Form.view] at hx
        | some e =>
          simp only [hm, he] at hx
          split at hx <;> rename_i ht <;> simpa [Form.view, ht] using hx

/-- **A kind's yes over the printed lowering is its yes over the compiled one.** -/
theorem LoweringTable.decide_of {l : LoweredEntry} {missing : List (String × List String)}
    {k : ExactKind} {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys}
    {r : Rel} (h : k.decide (LoweringTable.of l missing).view cat A F T r = true) :
    k.decide l.lowering.view cat A F T r = true :=
  k.mono (fun _ _ => view_of) h

/-- A plan that the printed lowering says is lowered exactly, the compiled one lowers exactly. -/
theorem LoweringTable.exactOnV_of {l : LoweredEntry} {missing : List (String × List String)} {r : Rel}
    (h : r.exactOnV (LoweringTable.of l missing).view = true) : r.exactOnV l.lowering.view = true := by
  simp only [Rel.exactOnV, List.all_eq_true] at h ⊢
  refine fun e he => Expr.allCalls_mono (fun c hc => ?_) (h e he)
  obtain ⟨x, hx, hb⟩ := (Option.any_eq_true ..).mp hc
  exact (Option.any_eq_true ..).mpr ⟨x, view_of hx, hb⟩

/-- A plan of native calls alone by the printed lowering is one by the compiled one. -/
theorem LoweringTable.nativeOnV_of {l : LoweredEntry} {missing : List (String × List String)} {r : Rel}
    (h : r.nativeOnV (LoweringTable.of l missing).view = true) :
    r.nativeOnV l.lowering.view = true := by
  simp only [Rel.nativeOnV, List.all_eq_true] at h ⊢
  refine fun e he => Expr.allCalls_mono (fun c hc => ?_) (h e he)
  obtain ⟨x, hx, hb⟩ := (Option.any_eq_true ..).mp hc
  exact (Option.any_eq_true ..).mpr ⟨x, view_of hx, hb⟩

end Manifest

/-- **What an engine's verdict reads beside its rows** (ruling 584): the theorems by which a run there may
leave out checks, by name. A compiled entry gives one (`EngineEntry.engineClaims`), and so does a
manifest (`Manifest.engineClaims`). -/
structure EngineClaims where
  /-- The theorem of `EngineEntry.guardFree`. -/
  guardFree : Option String := none
  /-- The theorem of `EngineEntry.marks`. -/
  marks : Option String := none
  deriving BEq

def EngineEntry.engineClaims (e : EngineEntry) : EngineClaims where
  guardFree := e.guardFreeName?.map reportedName
  marks := e.marksName?.map reportedName

/-- A manifest's claims, once it is `Manifest.capped`. The guard-free theorem speaks of the engine's
lowering, so a manifest without one has none. It covers a run only of a plan that `exact_lowering` says yes
to (`LoadedEngine.exactly`). -/
def Manifest.engineClaims (m : Manifest) : EngineClaims where
  guardFree := m.lowering.bind fun _ => m.theorems.bind (·.guardFree)
  marks := m.theorems.bind (·.marks)

/-- What a checker answers for a loaded engine from (#5012): its rows, its lowering where its manifest
states one, and its claims. -/
structure LoadedEngine where
  rows : EngineProfile
  view : Option LoweringView
  claims : EngineClaims
  /-- The kind the engine selects: the plan it runs is the kind's rewrite. -/
  kind : ∀ [Boxes.Ambient], Option ExactKind := none
  /-- Does the kind's yes count? It rests on the kind's claim, which no entry shows, so it counts only where
  the manifest's theorems do (`Manifest.granted`, ruling 585). -/
  decides : Bool := false

/-- Is the plan lowered exactly by a loaded engine, by its exact entries or by the kind it selects? A yes is
its compiled entry's yes (`LoadedEngine.exactly_of`). -/
def LoadedEngine.exactly [Boxes.Ambient] (e : LoadedEngine) (cat : Catalog) (A : String → List AVal)
    (F : String → List Fact) (T : WindowKeys) (r : Rel) : Bool :=
  e.view.any fun V => r.exactOnV V || (e.decides && e.kind.any (·.decide V cat A F T r))

/-- **An engine loaded from its own printed lowering says yes to no plan its compiled entry doesn't.** -/
theorem LoadedEngine.exactly_of [Boxes.Ambient] {e : LoadedEngine} {l : LoweredEntry}
    {missing : List (String × List String)} (hv : e.view = some (Manifest.LoweringTable.of l missing).view)
    (hk : ∀ k, e.kind = some k → ∃ d, l.decision = some d ∧ d.kind = k)
    {cat : Catalog} {A : String → List AVal} {F : String → List Fact} {T : WindowKeys} {r : Rel}
    (h : e.exactly cat A F T r = true) : l.exactly cat A F T r = true := by
  simp only [exactly, hv, Option.any_some, Bool.or_eq_true, Bool.and_eq_true] at h
  simp only [LoweredEntry.exactly, Bool.or_eq_true]
  refine h.imp Manifest.LoweringTable.exactOnV_of fun ⟨_, h⟩ => ?_
  obtain ⟨k, hk', h⟩ := (Option.any_eq_true ..).mp h
  obtain ⟨d, hd, rfl⟩ := hk k hk'
  exact (Option.any_eq_true ..).mpr ⟨d, hd, Manifest.LoweringTable.decide_of h⟩

namespace Manifest

/-- Why `m`'s decisions are refused, or none. An engine selects at most one kind, one this sverify
knows, whose needs its own entries meet, and lists the functions its plans then hold among those it runs. -/
def decisionProblem? (m : Manifest) : Option String :=
  letI := Boxes.Ambient.none
  match m.decisions with
  | [] => none
  | [d] => match m.lowering.bind (·.kind?) with
    | none => some s!"{d.kind}: a kind this sverify does not know"
    | some k =>
      if !m.lowering.any (k.needs ·.view) then
        some s!"{d.kind}: the lowering's entries are not what the kind needs"
      else (k.calls.find? fun (fn, _) => !m.functions.extra.contains fn).map fun (fn, _) =>
        s!"{d.kind}: the engine's plans hold {fn}, which functions.extra does not list"
  | ds => some s!"{ds.length} kinds: an engine selects at most one"

/-- The first function of the lowering this sverify does not know, by its key. -/
def unknownFunction? (contents : Json) : Option String := do
  let l ← (contents.getObjVal? "lowering").toOption
  let first (table : String) (knows : Json → Bool) : Option String := do
    let .arr rows := (l.getObjVal? table).toOption.getD .null | none
    rows.toList.zipIdx.findSome? fun (row, i) => match row with
      | .arr #[f, _] => if knows f then none
        else some s!"lowering.{table}[{i}]: {f.compress}: a function this sverify does not know"
      | _ => none
  (first "un" fun f => (fromJson? f : Except String UnFn).toBool) <|>
    first "bin" fun f => (fromJson? f : Except String BinFn).toBool

/-- What a file holds, whole and unchanged: its JSON, its schema's version, its keys and its seal. Why
not otherwise, by the key that is wrong. -/
def decode (text : String) : Except String Manifest := do
  let j ← (Json.parse text).mapError fun e => s!"not JSON, or cut short: {e}"
  let h ← (j.getObjVal? "header").mapError fun _ => "header: missing"
  let version ← (h.getObjVal? "schema").mapError fun _ => "header.schema: missing"
  unless version == toJson schema do
    throw s!"header.schema: {version.compress}, and this sverify reads schema {schema}: print the manifest \
      again with this sverify. In one written by hand, set header.schema to {schema}, write each entry of \
      functions.refused as an object with name, reason, ids and issue, and seal it"
  let some stated := (h.getObjValAs? String "seal").toOption
    | throw "header.seal: missing: a manifest is sealed by the build that prints it"
  let .obj hs := h | throw "header: not an object"
  let contents := j.setObjVal! "header" (.obj (hs.erase "seal"))
  let m : Manifest ← (fromJson? contents).mapError fun e => (unknownFunction? contents).getD <|
    (e.replace "Substrait.Manifest." "").replace "Substrait." ""
  if let some why := diff? "" m.contents contents then throw why
  let found := sealOf contents
  unless found == stated do
    throw s!"header.seal: {stated}, and the contents' is {found}: the file was changed after it was sealed"
  return m

/-- Do `m`'s sections fit together? Why not, by the key that is wrong. -/
def sections (m : Manifest) (own : Unit → List Manifest) : Except String Unit := do
  let sections := [("table", m.table.isSome), ("rows", m.rows.isSome), ("profile", m.profile.isSome),
    ("settings", m.settings.isSome)]
  if let some (k, _) := sections.find? (!·.2) then
    if let some (k', _) := sections.find? (·.2) then
      throw s!"{k}: missing: a manifest with {k'} has it too"
  if m.lowering.isNone && m.table.isNone then
    throw "lowering: missing: a manifest without a table states one"
  if let some l := m.lowering then
    if let some (_, i) := l.families.zipIdx.find? fun (F, _) => !F.wf then
      throw s!"lowering.families[{i}]: two cases share a value, or a length or scale falls below 0"
    if let some why := l.unexplained? <|> l.askProblem? then throw why
    if let some fn := m.profile.bind fun p => l.missing? p.missing then
      throw s!"profile.missing: {fn}, which the lowering runs"
  if let some why := m.functions.problem? then throw why
  if let some b := m.black_boxes then
    let _ ← b.read m.header.engine
    let f := m.functions
    if let some n := b.names.find? (f.extra ++ f.window ++ f.refused.map (·.name)).contains then
      throw s!"functions: {n}: a row of black_boxes, which alone says what is known of it"
  if let some l := m.lift then
    if m.table.isNone then throw "table: missing: a manifest with lift has it too"
    if let some c := l.own.unproved.head? then
      if l.ownVerdict then
        throw s!"lift.ownVerdict: {c} has no proof, and a verdict that stands for the engine's own run rests on every row of lift.own"
    if l.ownVerdict && l.own.scalars.isEmpty && l.own.aggregates.isEmpty then
      throw "lift.ownVerdict: lift.own has no row for a verdict to rest on"
    if l.ownVerdict && !m.isOwn own then
      throw "lift.ownVerdict: true, and only an engine of sverify's own runs its SQL as written under a verdict of its own"
  if m.profile.any (·.sameLibm == some []) then throw "profile.sameLibm: names no fact"
  if m.theorems.isSome && m.table.isNone then
    throw "table: missing: a manifest with theorems has it too"
  if m.lowering.isNone && m.theorems.any (·.guardFree.isSome) then
    throw "theorems.guardFree: the theorem is about the engine's lowering, and the manifest states none"
  if let some why := m.decisionProblem? then throw s!"lowering.decisions: {why}"

/-- Read a manifest: `decode` and `sections`. `own` are the manifests the checker prints itself. The
checks of its claims are `Manifest.load`'s. -/
def read (text : String) (own : Unit → List Manifest := fun _ => []) : Except String Manifest := do
  let m ← decode text
  m.sections own
  return m

/-- Printed and read back, `m` is itself. -/
def roundTrips (m : Manifest) : Bool :=
  match read m.print.compress fun _ => [m] with
  | .ok m' => m' == m
  | .error _ => false

end Manifest

end Substrait
