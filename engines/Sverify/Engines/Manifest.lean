import Sverify.Core.Digest
import Sverify.Engines.Entry
import Sverify.Engines.Families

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
  /-- The sverify the claims were made against; none where the build could not say, or for a
  manifest written by hand. -/
  model : Option Manifest.Model
  /-- The Lean toolchain of the build; none for a manifest written by hand. -/
  toolchain : Option String
  /-- Did the build check the generated entries' proofs (`--build`)? -/
  generated_proofs : Bool
  /-- The axioms the soundness theorem rests on. -/
  axioms : List String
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
  sameLibm : Bool
  /-- The theorem that covers an exact run, by name. -/
  exactRuns : Option String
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

/-- An engine's lowering: an entry for every function whose parameters are finite, in the types'
order (`LoweringExport.unFns`, `binFns`), and the families of the others. -/
structure Manifest.LoweringTable where
  un : List (UnFn × Form Substrait.Expr) := []
  bin : List (BinFn × Form Substrait.Expr) := []
  families : List Family := []
  renderings : List Rendering := []
  /-- At most one: no theorem composes two. -/
  decisions : List Manifest.Decision := []
  deriving ToJson, FromJson, BEq

/-- `Lowering.exact?` of a stated lowering. -/
def Manifest.LoweringTable.exact? (l : Manifest.LoweringTable) (f : BinFn) : Option Bool :=
  match l.bin.lookup f with
  | some (.native exact _) | some (.template _ exact _) => some exact
  | some (.refused _) | none => none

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

/-- The theorems the engine's soundness rests on, by name. -/
structure Manifest.Theorems where
  /-- `EngineEntry.soundName`. -/
  sound : String
  /-- `EngineEntry.sideName`. -/
  side : String
  /-- `LoweredEntry.guardFree` and `marks`. -/
  guardFree : Option String
  marks : Option String
  /-- Every theorem the manifest names elsewhere, which the build that printed it holds. -/
  cited : List String
  deriving ToJson, FromJson, BEq, Repr

/-- One engine, as its manifest states it. The header and the lowering are always there. The
`table`, `rows` and `profile` are there together, or not at all for an engine without a profile. A
manifest without proofs has no `theorems`. A section that is absent says so, and stands for no
default. -/
structure Manifest where
  header : Manifest.Header
  lowering : Manifest.LoweringTable
  table : Option Manifest.Table := none
  /-- The engine's observation rows as its entry states them. What reruns give is added where
  they are read (`withReruns`, `Manifest.toRows`). -/
  rows : Option ObsTable := none
  profile : Option Manifest.Traits := none
  lift : Option Manifest.Lift := none
  theorems : Option Manifest.Theorems := none
  deriving ToJson, FromJson, BEq

/-! ## From a build -/

namespace Manifest

/-- The schema this checker prints and reads: 0 until every section of the design is there
(#5012, #5014), so that 1 names one format. -/
def schema : Nat := 0

/-- The reason a function in `missing` is refused with. -/
def missingReason (missing : List (String × List String)) (c : Functions.Ctor) : Option String := do
  let row ← Functions.rowOf c
  let facts ← missing.lookup row.name
  return s!"the engine has no such function ({", ".intercalate facts})"

variable [Boxes.Ambient] in
/-- The lowering `L` as the manifest states it. `missing` are the functions the engine has no
expression for: the lowering speaks of the model's profile of the engine, which may give them a
value, and the manifest says that the engine refuses them. -/
def LoweringTable.of {p : Profile} (L : Lowering p) (families : List Family)
    (renderings : List Rendering) (missing : List (String × List String))
    (decision : Option L.ExactChoice := none) : LoweringTable where
  un := LoweringExport.unFns.map fun f => (f, match missingReason missing (.un f), L.un f with
    | some why, _ => .refused (some why)
    | none, some e => if e.tmpl == .un f (.field 0) then .native e.exact e.onDbl
      else .template e.tmpl e.exact e.onDbl
    | none, none => .refused none)
  bin := LoweringExport.binFns.map fun f => (f, match missingReason missing (.bin f), L.bin f with
    | some why, _ => .refused (some why)
    | none, some e => if e.tmpl == .bin f (.field 0) (.field 1) then .native e.exact e.onDbl
      else .template e.tmpl e.exact e.onDbl
    | none, none => .refused none)
  families
  renderings
  decisions := decision.toList.map fun d => { kind := d.kind.name, claim := reportedName d.claimName }

/-- The functions the lowering writes with a template, as `--lowering-table` prints an engine's
(`LoweringExport.tableJson`). -/
def LoweringTable.tableJson (l : LoweringTable) : Json :=
  let row (fn : String) (arity : Nat) : Form Substrait.Expr → Option Json
    | .template tmpl .. => some (Json.mkObj [("fn", Json.str fn), ("arity", arity),
        ("template", LoweringExport.exprJson tmpl)])
    | _ => none
  Json.arr ((l.un.filterMap fun (f, x) => row (LoweringExport.unName f) 1 x) ++
    l.bin.filterMap fun (f, x) => row (LoweringExport.binName f) 2 x).toArray

/-- The first function in `missing` that the lowering does not refuse, by its name in a plan. -/
def LoweringTable.missing? (l : LoweringTable) (missing : List (String × List String)) : Option String :=
  let named (c : Functions.Ctor) : Option String :=
    (Functions.rowOf c).bind fun r => (missing.lookup r.name).map fun _ => r.name
  let runs {T : Type} : Form T → Bool := fun | .refused _ => false | _ => true
  let family (fn? : Option String) (c : Functions.Ctor) : Option String :=
    if l.families.any fun F => fn? == some F.fn && F.cases.any (runs ·.form) then named c else none
  l.un.findSome? (fun (f, x) => if runs x then named (.un f) else none) <|>
    l.bin.findSome? (fun (f, x) => if runs x then named (.bin f) else none) <|>
    Family.unCalls.findSome? (fun f => family (f.family?.map (·.1)) (.un f)) <|>
    Family.binCalls.findSome? (fun f => family (f.family?.map (·.1)) (.bin f))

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
      p.exactRuns.toList.map ("profile.exactRuns", ·)
  let lift := m.lift.toList.flatMap fun l =>
    ("lift.refines", l.refines) :: [("own", l.own), ("portable", l.portable)].flatMap fun (k, t) =>
      (t.scalars ++ t.aggregates).filterMap fun r => r.proved.map (s!"lift.{k}.{r.construct}", ·)
  let theorems := m.theorems.toList.flatMap fun t => ("theorems.sound", t.sound) ::
    (t.guardFree.toList.map ("theorems.guardFree", ·) ++ t.marks.toList.map ("theorems.marks", ·))
  rows ++ profile ++ lift ++ m.lowering.decisions.map (("lowering.decisions", ·.claim)) ++ theorems

/-- What a build knows of itself. -/
structure Build where
  model : Option Model
  toolchain : Option String
  generatedProofs : Bool
  source : Option Source := none

/-- The manifest of the entry `e`, lowered by `l`, whose soundness rests on `axioms`, printed by
the build `b`; `lift` is how its SQL is read, for an engine with a dialect. -/
def ofEntry (b : Build) (e : EngineEntry) (l : LoweringTable) (axioms : List String)
    (lift : Option Lift := none) : Manifest :=
  let r := e.rows
  let named (n? : Option Lean.Name) : Option String := n?.map reportedName
  let m : Manifest := {
    header := { schema, engine := r.name, versions := r.table.version :: r.alsoProbed,
                model := b.model, toolchain := b.toolchain, generated_proofs := b.generatedProofs,
                axioms, source := b.source }
    lowering := l
    table := some { choices := r.table.choices, facts := r.table.facts }
    rows := some (letI := Boxes.Ambient.none; e.engine.obs)
    profile := some { shims := r.shims, executes := r.executes, missing := r.missing,
                      sameLibm := r.sameLibm, exactRuns := named r.exactRuns,
                      elemUlps := r.elemUlps, reruns := r.reruns, «unmodelled» := e.«unmodelled» }
    lift := lift.map fun l => { l with ownVerdict := r.ownVerdict }
    theorems := some { sound := reportedName e.soundName, side := reportedName e.sideName,
                       guardFree := named (e.lowered.bind (·.guardFree)),
                       marks := named (e.lowered.bind (·.marks)), cited := [] } }
  let cited := (m.cites.map (·.2)).eraseDups
  { m with theorems := m.theorems.map fun t => { t with cited } }

/-- The manifest of an entry that holds its own lowering (`EngineEntry.lowered`): what a package
with an engine of its own prints. Its families, renderings and decision are the lowering's, and
what it lacks (`EngineEntry.missing`) is refused. None for an entry without a lowering: it has
nothing of its own to state, and `Manifest.alias` derives one from another engine's (#5017). -/
def ofLowered (b : Build) (e : EngineEntry) (axioms : List String) (lift : Option Lift := none) :
    Option Manifest :=
  letI := Boxes.Ambient.none
  e.lowered.map fun l =>
    ofEntry b e (.of l.lowering l.families l.renderings e.missing l.decision) axioms lift

/-- The manifest of an engine that runs on another engine (ruling 447): `base`'s lowering under
the entry `e`'s name, table, rows and soundness theorem, and none where `base`'s table is not the
entry's choices and facts (an alias's table is the base's, renamed, T1). The package answers for
its engine running `base`'s lowering, as for a `LoweredEntry`. The lowering's decision stays with
`base`, since an engine from outside selects none (#5482). The SQL's reading is not `base`'s: a
dialect states its own `lift` or none. -/
def alias (base : Manifest) (b : Build) (e : EngineEntry) (axioms : List String)
    (lift : Option Lift := none) : Option Manifest :=
  let t := e.rows.table
  if base.table == some { choices := t.choices, facts := t.facts } then
    some (ofEntry b e { base.lowering with decisions := [] } axioms lift)
  else none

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
    missing := p.missing, sameLibm := p.sameLibm
    exactRuns := p.exactRuns.map fun n => `Substrait ++ n.toName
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

/-- Why `m`'s decisions are refused, or none. An engine selects at most one kind, one this sverify
knows, whose needs its own entries meet. Only the manifests the checker prints itself (`own`) may
select one: nobody would apply the kind's rewrite to the plan another engine runs (#5482). What the
header says of the build that printed the file is not compared; its engine and versions are. -/
def decisionProblem? (m : Manifest) (own : Unit → List Manifest) : Option String :=
  letI := Boxes.Ambient.none
  match m.lowering.decisions with
  | [] => none
  | [d] => match ExactKind.all.find? (·.name == d.kind) with
    | none => some s!"{d.kind}: a kind this sverify does not know"
    | some k =>
      if !k.needs m.lowering.exact? then
        some s!"{d.kind}: the lowering's entries are not what the kind needs"
      else if (own ()).any fun b => m == { b with header := { m.header with
          schema := b.header.schema, engine := b.header.engine, versions := b.header.versions } } then
        none
      else some "only sverify's own engines select a kind, until every engine runs the plan the checker rewrites (https://github.com/AlexanderNenninger/sverify/issues/5482)"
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
    throw s!"header.schema: {version.compress}, and this sverify reads schema {schema}"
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
  let sections := [("table", m.table.isSome), ("rows", m.rows.isSome), ("profile", m.profile.isSome)]
  if let some (k, _) := sections.find? (!·.2) then
    if let some (k', _) := sections.find? (·.2) then
      throw s!"{k}: missing: a manifest with {k'} has it too"
  if let some (_, i) := m.lowering.families.zipIdx.find? fun (F, _) => !F.wf then
    throw s!"lowering.families[{i}]: two cases share a value, or a length or scale falls below 0"
  if let some l := m.lift then
    if m.table.isNone then throw "table: missing: a manifest with lift has it too"
    if let some c := l.own.unproved.head? then
      if l.ownVerdict then
        throw s!"lift.ownVerdict: {c} has no proof, and a verdict that stands for the engine's own run rests on every row of lift.own"
    if l.ownVerdict && l.own.scalars.isEmpty && l.own.aggregates.isEmpty then
      throw "lift.ownVerdict: lift.own has no row for a verdict to rest on"
  if let some fn := m.profile.bind fun p => m.lowering.missing? p.missing then
    throw s!"profile.missing: {fn}, which the lowering runs"
  if m.theorems.isSome && m.table.isNone then
    throw "table: missing: a manifest with theorems has it too"
  if let some why := m.decisionProblem? own then throw s!"lowering.decisions: {why}"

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
