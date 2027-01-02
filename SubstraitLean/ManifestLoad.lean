import SubstraitLean.Manifests
import SubstraitLean.Obligations
import SubstraitLean.Realize
import Sverify.DuckDB.Boxes

/-!
# The checks a manifest passes when it is loaded (#5011)

`Manifest.load` reads a file (`Manifest.decode`) and holds its claims to what this sverify knows, so
that an engine from outside answers for itself as the built-in ones do:

* the model: a manifest that names a theorem speaks of the model its proofs are about, so it must
  state this checker's. One without proofs loads whatever build printed it;
* the theorems it names are in its own list, which the build that printed it holds, or in this
  sverify's (`shippedTheorems`);
* its tables pass the checks `#check_engine_profiles` runs (`EngineProfile.problem?`), and
  `unmodelled` is what they give.

A refusal is `<key>: <reason>`, the first that is found. An option a table leaves out is refused
where a plan reads it (`Realize.unstatedAt`), not here.
-/

namespace Substrait

/-- The theorems the checker names itself, which a manifest may name without listing them: those its
own engines' manifests name, and `float-bounds`'s. -/
def shippedTheorems : List String :=
  ((builtinManifests .unknown).flatMap fun m => m.cites.map (·.2)).eraseDups ++ floatBoundsTheorems

namespace Manifest

/-- The first row or rerun claim of `m` that rests on a theorem about one engine (`theoremEngine?`) whose
lowering, and so whose shims, `m`'s isn't (#6862). -/
def otherLowering? (m : Manifest) : Option String :=
  let same (engine : String) : Bool :=
    match (builtinManifests .unknown).find? (·.header.engine == engine) with
    | some b => match b.lowering, m.lowering with
      | some l, some l' => l.un == l'.un && l.bin == l'.bin && l.families == l'.families
      | _, _ => false
    | none => false
  m.cites.findSome? fun (key, thm) =>
    if !(key.startsWith "rows[" || key.startsWith "profile.reruns[") then none else
      (theoremEngine? thm).bind fun engine =>
        bif same engine then none else
          some s!"{key}: {thm}: a theorem about {engine}, and this engine's lowering is another; count it as tested"

/-- The names of the engine's own functions. -/
def boxNames (m : Manifest) : List String := (m.black_boxes.map (·.names)).getD []

/-- Why a function of the engine's own can't have its name, or none: a plan's reader has one of that name,
or sverify's own catalogue (ruling 682 B4). -/
def boxNameProblem? (m : Manifest) : Option String :=
  (m.boxNames.find? fun n => Parse.knowsName n || Boxes.duckdb.names.contains n).map fun n =>
    s!"black_boxes: {Boxes.nameTaken n}"

/-- A model as a message names it. -/
def Model.words (m : Option Model) : String := match m with
  | some m => s!"sverify {m.sverify} ({m.hash.take 12})"
  | none => "no model"

/-- Why `m`'s claims are refused by the checker whose model is `model`, or none. -/
def claimProblem? (m : Manifest) (model : Option Model) : Option String :=
  let cites := m.cites
  let own := (m.theorems.map (·.cited)).getD []
  let ofModel : Option String := do
    let (key, thm) ← cites.head?
    let some own := model
      | some s!"header.model: this checker states no model of its own, so it can't tell whether {thm} \
          ({key}) holds for it; load the manifest with sverify's checker"
    if m.header.model.map (·.hash) == some own.hash then none
    else some s!"header.model: {Model.words m.header.model}, and this checker's is {Model.words own}: \
      {thm} ({key}) is a theorem about the model it was proved for; print the manifest with this sverify"
  let checks : List (Unit → Option String) := [
    fun _ => ofModel,
    fun _ => (cites.find? fun (_, thm) => !(own.contains thm || shippedTheorems.contains thm)).map
      fun (key, thm) => s!"{key}: {thm}: no theorem of the manifest's or of this sverify's",
    fun _ => m.toRows.bind (·.problem?),
    fun _ => m.otherLowering?,
    fun _ => do
      let table := (← m.toRows).table
      let stated := (← m.profile).«unmodelled»
      if table.unmodelled == stated then none
      else some s!"profile.unmodelled: states {stated}, and the table's is {table.unmodelled}"]
  checks.findSome? (· ())

/-- **Load a manifest**: whole and unchanged, its sections fit, and its claims hold as far as this
checker can tell. Why not otherwise, as `<key>: <reason>`. -/
def load (text : String) (model : Option Model) (own : Unit → List Manifest := fun _ => []) :
    Except String Manifest := do
  let m ← decode text
  -- The model comes first: another sverify's build may give other sections or tables.
  if let some why := (m.claimProblem? model).filter (·.startsWith "header.model") then throw why
  m.sections own
  if let some why := m.boxNameProblem? then throw why
  if let some why := m.claimProblem? model then throw why
  return m

/-- Do the theorems `m` names grant anything? Only where the build that printed it checked the generated
proofs and says which axioms they rest on, all of them within sverify's trusted base (`trustedAxioms`). -/
def granted (m : Manifest) : Bool :=
  m.header.generated_proofs && m.header.axioms.any (·.all ((trustedAxioms.map toString).contains ·))

/-- `m`, from outside, with its proofs counted as tests, and what its theorems grant withheld, where
nothing says that they hold (`granted`). The engine's rows say so too (`Loaded.engines`), for a plan
that cites none of them. -/
def capped (m : Manifest) : Manifest :=
  if m.granted then m
  else
    let tested : Evidence → Evidence
      | .proved _ ids => .tested ids none
      | e => e
    { m with
      rows := m.rows.map (·.map fun (g, o, r) =>
        (g, o, { r with evidence := tested r.evidence, rerunEvidence := tested r.rerunEvidence }))
      profile := m.profile.map fun p =>
        { p with exactRuns := none, exactKeys := none, reruns := p.reruns.map fun (g, o, s, e) => (g, o, s, tested e) }
      lift := m.lift.map ({ · with ownVerdict := false })
      theorems := none }

end Manifest

/-! ## The engines a running checker loads (#5012) -/

/-- The manifests a checker process has loaded, and the engines it refused, each with why. -/
structure Loaded where
  manifests : List Manifest := []
  refused : List (String × String) := []

/-- The loaded engines, as the per-plan answers read them. -/
def Loaded.engines (l : Loaded) : List LoadedEngine :=
  l.manifests.filterMap fun m => m.toRows.map fun rows =>
    { rows := { rows with unvouched := !m.granted }, view := m.lowering.map (·.view), claims := m.engineClaims,
      kind := m.lowering.bind (·.kind?), decides := m.granted }

/-- The loaded engines' tables, beside the built-in ones'. -/
def Loaded.rows (l : Loaded) : List EngineProfile := l.engines.map (·.rows)

/-- The checker's own black boxes, in scope, with those of the manifests `ms`; none where no manifest has
any. None too where the rows don't fit together, which `Loaded.of` and `Manifest.load` rule out: a plan
that calls one is then refused, as one without a row is. -/
def Loaded.catalogue? [Boxes.Ambient] (ms : List Manifest) : Option Boxes.Ambient := do
  let rows := ms.filterMap fun m => m.black_boxes.bind fun b => (b.read m.header.engine).toOption
  guard (rows.any (!·.names.isEmpty))
  let B ← (Boxes.combine Parse.knowsName (Boxes.Ambient.boxes :: rows)).toOption
  if h : B.check = true then some ⟨B, Boxes.wf_of_check h⟩ else none

/-- The catalogue that a request is answered over: the checker's own black boxes with those of each loaded
engine whose function the text `input` names, or none where it names no such function. So a plan that names
none is answered as if no engine were loaded, down to the anchors `Write.blackBoxFns` gives by a row's
place, and no verdict depends on the other engines installed (ruling 682 A5). One with such a name for a
column has other anchors, which it declares. Every function's name starts with its engine's (`boxNamed`), so
one search of the text per engine is enough where it names none. -/
def Loaded.boxesOf? [Boxes.Ambient] (l : Loaded) (input : String) : Option Boxes.Ambient :=
  let named (n : String) : Bool := (input.splitOn n).length > 1
  Loaded.catalogue? <| l.manifests.filter fun m =>
    !m.boxNames.isEmpty && named (m.header.engine ++ "_") && m.boxNames.any named

/-- The loaded engine whose own function `name` is, or none. -/
def Loaded.owner? (l : Loaded) (name : String) : Option String :=
  (l.manifests.find? (·.boxNames.contains name)).map (·.header.engine)

/-- One text's answer: the engine it names, if it can be read, and its manifest or why not. -/
structure Loaded.Answer where
  engine : Option String
  /-- The manifest as it is used (`Manifest.capped`), and the seal of the file's own contents. -/
  result : Except String (Manifest × String)

/-- The longest text that is parsed. DuckDB's manifest has about 172 kB. -/
def Loaded.maxBytes : Nat := 4 * 1024 * 1024

/-- What the served tables put behind an engine's name for a key of its own, beside `-portable`
(`liftTableJson`), which no name can end with. -/
def Loaded.suffixes : List String := ["_families", "_renderings", "_asks"]

/-- Why no manifest may be for the engine `name`, or none: `builtin` are sverify's own engines, and
`keys` the keys that `--lowering-table` has for them and that `--dependencies` has beside them. A
loaded engine's name is a key of the served tables, so it is none they have, and none they make of
another engine's name. -/
def Loaded.taken? (builtin keys : List String) (name : String) : Option String :=
  let small (c : Char) : Bool := 'a' ≤ c && c ≤ 'z'
  if builtin.contains name then
    some s!"header.engine: {name}: an engine of sverify's own, which a manifest doesn't replace"
  else if !(name.toList.head?.any small && name.all fun c => small c || c.isDigit || c == '_') then
    some s!"header.engine: {repr name}: a name is lower-case letters, digits and _, from a letter on"
  else if (["reference", "portable", "core", "substrait"] ++ keys).contains name ||
      suffixes.any (name.endsWith ·) then
    some s!"header.engine: {name}: a name sverify keeps"
  else none

/-- The engine a manifest's text names, read before its checks, so that a refusal can name it. -/
def Loaded.engineOf (text : String) : Option String := do
  let j ← (Lean.Json.parse text).toOption
  ((j.getObjVal? "header").toOption.bind fun h => (h.getObjValAs? String "engine").toOption)

/-- One text, read by the checker of `model` with the engines `builtin` and the tables' `keys`. -/
def Loaded.answer (model : Option Manifest.Model) (builtin keys : List String) (text : String) :
    Answer :=
  if text.utf8ByteSize > maxBytes then
    { engine := none, result := .error s!"size: {text.utf8ByteSize} bytes, and a manifest has at most {maxBytes}" }
  else
    let engine := engineOf text
    { engine, result := match engine.bind (taken? builtin keys) with
        | some why => .error why
        | none => (Manifest.load text model).map fun m => (m.capped, Manifest.sealOf m.contents) }

/-- The process's engines after `answers`, and the answers with two for one engine both refused, as two
that state a function of one name are. The order of the texts changes nothing but the order of the
answers. A refused text for an engine of `builtin` leaves that engine as it is, so a request may name it. -/
def Loaded.of (builtin : List String) (answers : List Answer) : List Answer × Loaded :=
  let named := answers.filterMap (·.engine)
  let answers := answers.map fun a => match a.engine with
    | some n => if (named.filter (· == n)).length > 1 then
        { a with result := .error s!"header.engine: {n}: {(named.filter (· == n)).length} manifests are for it" }
      else a
    | none => a
  let stating (name : String) : List String :=
    (answers.filterMap fun a => a.result.toOption.bind fun (m, _) =>
      if m.boxNames.contains name then some m.header.engine else none).mergeSort (· ≤ ·)
  let shared (m : Manifest) : Option String := m.boxNames.find? fun n => (stating n).length > 1
  let twice (n : String) : String :=
    s!"black_boxes: {n}: stated by the manifests of {" and ".intercalate (stating n)}"
  let answers := answers.map fun a => match a.result.toOption.bind fun (m, _) => shared m with
    | some n => { a with result := .error (twice n) }
    | none => a
  let ms := answers.filterMap fun a => a.result.toOption.map (·.1)
  let refused := answers.filterMap fun a => match a.engine, a.result with
    | some n, .error why => if builtin.contains n then none else some (n, why)
    | _, _ => none
  (answers, { manifests := ms.mergeSort fun a b => decide (a.header.engine ≤ b.header.engine)
              refused := refused.eraseDups })

/-! ## Manifests without a Lean build (ruling 683) -/

/-- The manifest of the engine `name` that runs on `base`, printed by the build `b` whose manifests are
`printed`: `base`'s entry under the new name, without the kind of exactness decision it selects, whose claim
is about `base`. It names `Engine.renamed_sound` and theorems of `base`'s. The former rests on no other
axiom than `base`'s soundness does, so the axioms are `base`'s. `keys` are the tables' (`Loaded.taken?`). -/
def Manifest.derive (entries : List EngineEntry) (printed : List Manifest) (b : Manifest.Build)
    (keys : List String) (base name : String) : Except String Manifest := do
  let some e := entries.find? (·.name == base)
    | throw s!"{base}: no engine of this checker's; it has {", ".intercalate (entries.map (·.name))}"
  if let some why := Loaded.taken? (entries.map (·.name)) keys name then throw why
  let m : Manifest := Manifest.ofEntry b (e.renamed name)
  let axioms := (printed.find? (·.header.engine == base)).bind (·.header.axioms)
  let m : Manifest := { m with
    header := { m.header with axioms := axioms }
    lowering := m.lowering.map fun (l : Manifest.LoweringTable) => { l with decisions := [] } }
  return { m with
    theorems := m.theorems.map fun (t : Manifest.Theorems) =>
      { t with cited := (m.cites.map (·.2)).eraseDups } }

open Lean (Json toJson) in
/-- Seal a manifest written by hand, which no build speaks for: the header says so, whatever the file
says there. It names no theorem, so its rows are at most tested. Why not otherwise, by the key that is
wrong. -/
def Manifest.sealWritten (model : Option Manifest.Model) (builtin keys : List String) (text : String) :
    Except String Manifest := do
  let j ← (Json.parse text).mapError fun e => s!"not JSON, or cut short: {e}"
  let .obj hs ← (j.getObjVal? "header").mapError fun _ => "header: missing" | throw "header: not an object"
  let unbuilt := ["model", "toolchain", "axioms", "source"].foldl (fun hs k => hs.insert k .null)
    ((hs.erase "seal").insert "generated_proofs" (.bool false))
  let contents := j.setObjVal! "header" (.obj unbuilt)
  let whole := contents.setObjVal! "header" (.obj (unbuilt.insert "seal" (toJson (Manifest.sealOf contents))))
  let m ← Manifest.decode whole.compress
  if let some why := Loaded.taken? builtin keys m.header.engine then throw why
  if let some (key, thm) := m.cites.head? then
    throw s!"{key}: {thm}: a manifest written by hand names no theorem; count it as tested"
  Manifest.load whole.compress model

open Lean (Json toJson) in
def Loaded.Answer.json (a : Answer) : Json :=
  Json.mkObj [("engine", toJson a.engine), match a.result with
    | .ok (_, s) => ("seal", toJson s)
    | .error why => ("refused", toJson why)]

/-! ## What is loaded, and what is refused

The tests below run in every build. One with `check_generated` off rests the engines' entries on
`sorryAx`, over which `#eval` stops, so they use `#eval!` (#5586). Only proofs are left out there, and
none of them runs. -/

private def aModel : Manifest.Model := { hash := "0123456789abcdef", sverify := "1.0.0" }
private def aBuild : Manifest.Build :=
  { model := some aModel, toolchain := none, generatedProofs := false }

/-- Why the checker of `aModel` refuses `m`, sealed again; empty where it loads. -/
private def whyNot (m : Manifest) : String :=
  match Manifest.load m.print.compress (some aModel) fun _ => builtinManifests aBuild with
  | .ok _ => ""
  | .error e => e

private def edited (m : Manifest) (rows : ObsTable → ObsTable := id)
    (choices : List (Option String × String × Choice) → List (Option String × String × Choice) := id) :
    Manifest :=
  { m with rows := m.rows.map rows, table := m.table.map fun t => { t with choices := choices t.choices } }

/-- `m` without a proof: each proved row tested, and nothing that names a theorem. -/
private def withoutProof (m : Manifest) : Manifest :=
  let tested : Evidence → Evidence
    | .proved _ ids => .tested (if ids.isEmpty then ["a-fact"] else ids) (some 1)
    | e => e
  { m with
    header := { m.header with model := none }
    rows := m.rows.map (·.map fun (g, o, r) =>
      (g, o, { r with evidence := tested r.evidence, rerunEvidence := tested r.rerunEvidence }))
    profile := m.profile.map fun p =>
      { p with exactRuns := none, exactKeys := none, reruns := p.reruns.map fun (g, o, s, e) => (g, o, s, tested e) }
    lowering := m.lowering.map ({ · with decisions := [] }), lift := none, theorems := none }

/-- What `whyNot` finds in `m`'s claims alone, without printing, hashing and reading it. -/
private def whyClaims (m : Manifest) : String := (m.claimProblem? (some aModel)).getD ""

/-- The manifests `ms` whose refusal `why` gives doesn't hold `part` (isn't empty, where `part` is),
each with what it says. -/
private def expect (ms : List Manifest) (what : String) (why : Manifest → String) (part : String) :
    List String :=
  ms.filterMap fun m =>
    let got := why m
    if (if part.isEmpty then got.isEmpty else (got.splitOn part).length > 1) then none
    else some s!"{what}, {m.header.engine}: expected '{part}', and it says '{got}'"

private def evidenceOf (e : Evidence) (rows : ObsTable) : ObsTable :=
  rows.map fun (g, o, r) => (g, o, { r with evidence := e })

-- This repository's engines load, and under another model none does. Without a proof one loads whatever
-- its model says. What names something unknown, or claims too much, is refused by its key.
#eval! show IO Unit from do
  let ms := builtinManifests aBuild
  let expect := expect ms
  let wrong := [
    expect "as printed" (fun m => whyNot m) "",
    expect "another model" (fun m =>
        (m.claimProblem? (some { aModel with hash := "fedcba9876543210" })).getD "")
      "header.model: sverify 1.0.0 (0123456789ab), and this checker's is sverify 1.0.0 (fedcba987654)",
    expect "no model" (fun m => whyClaims { m with header := { m.header with model := none } })
      "header.model: no model",
    expect "a checker without a model" (fun m => (m.claimProblem? none).getD "")
      "header.model: this checker states no model of its own",
    expect "no model on either side" (fun m =>
        ({ m with header := { m.header with model := none } }.claimProblem? none).getD "")
      "header.model: this checker states no model of its own",
    expect "names in it without a proof"
      (fun m => ", ".intercalate ((withoutProof m).cites.map (·.2))) "",
    expect "without a proof" (fun m => whyNot (withoutProof m)) "",
    expect "without a proof, from another model" (fun m =>
      let bare := withoutProof m
      whyClaims { bare with header := { bare.header with model := some { aModel with hash := "x" } } }) "",
    expect "an unknown option" (fun m => whyClaims <| edited m
        ((none, "no_such", { cls := .refines, evidence := .tested ["f"] (some 1) }) :: ·))
      "rows[0]: no_such: an option this sverify does not know",
    expect "an unknown group" (fun m => whyClaims <| edited m (choices := ((some "no.group", "overflow", .any) :: ·)))
      "table.choices[0]: no.group: a group this sverify does not know",
    expect "an unknown behaviour" (fun m => whyClaims <| edited m (choices := ((none, "overflow", .oneOf ["NO_SUCH"]) :: ·)))
      "table.choices[0]: NO_SUCH: a behaviour of overflow this sverify does not know",
    expect "no behaviour" (fun m => whyClaims <| edited m (choices := ((none, "overflow", .oneOf []) :: ·)))
      "table.choices[0]: overflow: no behaviour",
    expect "no probed version" (fun m => whyClaims { m with header := { m.header with versions := [] } })
      "header.versions: no version",
    expect "an unknown function" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with missing := ("no_such", []) :: p.missing } })
      "profile.missing[0]: no_such: a function this sverify does not know",
    expect "a negative bound" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with elemUlps := ("ln", -1) :: p.elemUlps } })
      "profile.elemUlps[0]: ln: a negative bound",
    expect "functions without a bound" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with sameLibm := none, elemUlps := p.elemUlps.filter (·.1 == "logb") } })
      "profile.elemUlps: no bound for exp, ln, ",
    expect "an unknown theorem" (fun m => whyClaims <| edited m (evidenceOf (.proved "NoSuchTheorem" [])))
      "NoSuchTheorem: no theorem of the manifest's or of this sverify's",
    expect "a theorem about something else" (fun m =>
        whyClaims <| edited
          { m with theorems := m.theorems.map ({ · with cited := ["Shim.sum_empty_null"] }) }
          (evidenceOf (.proved "Shim.sum_empty_null" [])))
      "Shim.sum_empty_null: no theorem that sverify lists for this option; count it as tested",
    expect "a definition" (fun m => whyClaims <| edited
        { m with theorems := m.theorems.map ({ · with cited := ["Engine.mine"] }) }
        (evidenceOf (.proved "Engine.mine" [])))
      "Engine.mine: no theorem that sverify lists for this option; count it as tested",
    expect "a theorem about another engine's lowering" (fun m => whyClaims { m with
        lowering := m.lowering.map fun l => { l with un := l.un.drop 1 } })
      "and this engine's lowering is another",
    expect "another engine's shim" (fun m => (({ m with
        lowering := m.lowering.map fun l => { l with un := l.un.drop 1 }
        profile := m.profile.map ({ · with reruns := [] })
        rows := some [(none, "overflow", (ObsRow.native ["f"]).proved "Spark.partial_sums_fit")] }
          : Manifest).otherLowering?).getD "")
      "rows[0].evidence: Spark.partial_sums_fit: a theorem about spark, and this engine's lowering is another",
    expect "a shared shim" (fun m => (({ m with
        lowering := m.lowering.map fun l => { l with un := l.un.drop 1 }
        profile := m.profile.map ({ · with reruns := [] })
        rows := some [(none, "null_order", (ObsRow.native ["f"]).proved "Shim.null_order")] }
          : Manifest).otherLowering?).getD "") "",
    expect "a setting of an unknown option" (fun m =>
        let unknown : EngineSetting :=
          { name := "x", expected := [.flag true], affects := "", options := ["no_such"] }
        whyClaims { m with settings := some [unknown] })
      "settings[0]: no_such: an option this sverify does not know",
    expect "a theorem for the keys of a run that none covers" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with exactRuns := none, exactKeys := some "ContractCheck.keys_polars_runs_exact" } })
      "profile.exactKeys: ",
    expect "a range that leaves out a probed version" (fun m => whyClaims
        { m with header := { m.header with version_range := some ("1", "1.5") } })
      "header.version_range: ",
    expect "a tested row that names no issue" (fun m => whyClaims <| edited m (evidenceOf (.tested ["f"] none)))
      "",
    expect "a list of unmodelled options" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with «unmodelled» := [("rel.sort", "x")] } })
      "profile.unmodelled"].flatten
  unless wrong.isEmpty do throw <| IO.userError ("\n".intercalate wrong)

/-- `m` for an engine from outside. -/
private def asEngine (name : String) (m : Manifest) : Manifest :=
  { m with header := { m.header with engine := name }
           lift := m.lift.map ({ · with ownVerdict := false }) }

-- An engine from outside is loaded beside one that is refused, and a second manifest for it refuses both.
-- None replaces an engine of sverify's own, which a request may name as before.
#guard
  let ms := builtinManifests aBuild
  let text (name : String) : String := ((ms.find? (·.header.engine == "polars")).map fun m =>
    (asEngine name m).print.compress).getD ""
  let own := ms.map (·.header.engine)
  let load (ts : List String) : List (Option String × Bool) × List String × List String :=
    let (as, l) := Loaded.of own (ts.map (Loaded.answer (some aModel) own ["floor"]))
    (as.map fun a => (a.engine, a.result.toBool), l.rows.map (·.name), l.refused.map (·.1))
  load [text "mydb", "{", text "duckdb", text "other"] ==
      ([(some "mydb", true), (none, false), (some "duckdb", false), (some "other", true)],
        ["mydb", "other"], []) &&
    load [text "mydb", text "mydb"] == ([(some "mydb", false), (some "mydb", false)], [], ["mydb"]) &&
    ["floor", "core", "polars_families", "x_asks", "duckdb-portable", "DuckDB", "", "x y", "1x", "é"].all
      (fun n => (load [text n]).1 == [(some n, false)]) &&
    (load [text "my_db2"]).2.1 == ["my_db2"]

private def boxes (names : List String) (m : Manifest) : Manifest :=
  { m with black_boxes := some {
      scalars := names.map fun n => { name := n, sql := "", args := ["str"], result := "str", strict := true
                                      raises := "never", laws := [], sample := "a", evidence := .tested ["a-fact"] none }
      aggregates := [] } }

-- A function that a plan's reader knows, or sverify's own catalogue, or the manifest's own list of functions,
-- is no function of the engine's own.
#guard
  let ms := builtinManifests aBuild
  let named (engine name : String) : List Manifest := ms.map fun m => boxes [name] (asEngine engine m)
  let taken (engine name : String) : Bool :=
    (named engine name).all (·.boxNameProblem? == some s!"black_boxes: {Boxes.nameTaken name}")
  (named "mydb" "mydb_soundex").all (·.boxNameProblem?.isNone) && taken "bit" "bit_and" &&
    taken "string" "string_split"
#guard (builtinManifests aBuild).map (whyNot <| boxes ["mydb_soundex"] <| asEngine "mydb" ·) == ["", "", ""]
#guard
  let why := (builtinManifests aBuild).map (whyNot <| boxes ["to_days"] <| asEngine "to" ·)
  why.all (·.startsWith s!"black_boxes: {Boxes.nameTaken "to_days"}")
#guard (builtinManifests aBuild).all fun m =>
  (whyNot <| boxes ["mydb_soundex"]
    { asEngine "mydb" m with functions := { m.functions with extra := ["mydb_soundex"] } }).startsWith
      "functions: mydb_soundex: a row of black_boxes"

-- The loaded engines' functions join the checker's own, in either order of the texts. Two engines that state
-- one name are both refused, and a refused one leaves the others' functions.
#guard
  let ms := builtinManifests aBuild
  let text (name : String) (fns : List String) : String := ((ms.find? (·.header.engine == "polars")).map fun m =>
    (boxes fns (asEngine name m)).print.compress).getD ""
  let own := ms.map (·.header.engine)
  let load (ts : List String) : List Bool × Option (List String) × List (Option String) :=
    letI : Boxes.Ambient := ⟨Boxes.duckdb, Boxes.duckdb_wf⟩
    let (as, l) := Loaded.of own (ts.map (Loaded.answer (some aModel) own ["floor"]))
    let found := Loaded.catalogue? l.manifests
    (as.map (·.result.toBool), found.map fun B => B.boxes.names.filter (!Boxes.duckdb.names.contains ·),
      ["my_db_f", "my_f", "other_f"].map l.owner?)
  let (my, mydb, other) := (text "my" ["my_f"], text "my_db" ["my_db_f"], text "other" ["other_f"])
  load [my, other] == ([true, true], some ["my_f", "other_f"], [none, some "my", some "other"]) &&
    load [other, my] == load [my, other] && load [my, mydb] == ([true, true], some ["my_f", "my_db_f"],
      [some "my_db", some "my", none]) &&
    load [text "my" ["my_db_f"], mydb, other] ==
      ([false, false, true], some ["other_f"], [none, none, some "other"]) &&
    load [text "my" []] == ([true], none, [none, none, none])

-- A request is answered over the functions of the engines whose functions it names, and over the checker's
-- own catalogue alone where it names none.
#guard
  letI : Boxes.Ambient := ⟨Boxes.duckdb, Boxes.duckdb_wf⟩
  let of (name : String) (fns : List String) : List Manifest :=
    ((builtinManifests aBuild).take 1).map (boxes fns <| asEngine name ·)
  let l : Loaded := { manifests := of "my" ["my_f", "my_g"] ++ of "other" ["other_f"] }
  let found (input : String) : Option (List String) :=
    (l.boxesOf? input).map (·.boxes.names.filter (!Boxes.duckdb.names.contains ·))
  found "{\"name\": \"my_f\"}" == some ["my_f", "my_g"] && found "{\"name\": \"other_f\"}" == some ["other_f"] &&
    found "my_f other_f" == some ["my_f", "my_g", "other_f"] && found "{\"name\": \"base64\"}" == none

-- An engine that runs on one of sverify's own, under a name of its own: its manifest loads, and is the
-- base's but for the name, the theorem of its soundness and what is about the base alone.
#guard letI := Boxes.Ambient.none
  let ms := builtinManifests aBuild
  ms.all fun b => match Manifest.derive builtinEntries ms aBuild ["floor"] b.header.engine "mydb" with
    | .error _ => false
    | .ok m => whyNot m == "" && m.header == { b.header with engine := "mydb" } &&
        m.lowering == b.lowering.map ({ · with decisions := [] }) && m.functions == b.functions && m.table == b.table && m.rows == b.rows &&
        m.settings == b.settings && m.lift.isNone &&
        m.profile == b.profile.map ({ · with exactRuns := none, exactKeys := none }) &&
        m.theorems.any fun t => t.sound == "Engine.renamed_sound" && t.guardFree.isNone && t.marks.isNone
#guard
  let ms := builtinManifests aBuild
  let refused (base name part : String) : Bool :=
    match Manifest.derive builtinEntries ms aBuild ["floor"] base name with
    | .ok _ => false
    | .error why => (why.splitOn part).length > 1
  refused "mydb" "other" "mydb: no engine of this checker's" &&
    refused "duckdb" "polars" "an engine of sverify's own" && refused "duckdb" "MyDB" "lower-case letters" &&
    refused "duckdb" "floor" "a name sverify keeps"

-- A manifest written by hand is sealed where nothing in it is proved, and says that no build made it.
#guard
  let ms := (builtinManifests aBuild).map (asEngine "mydb")
  let sealed (m : Manifest) := Manifest.sealWritten (some aModel) ["duckdb"] ["floor"] m.print.pretty
  let says (m : Manifest) (part : String) : Bool := match sealed m with
    | .ok _ => false
    | .error why => (why.splitOn part).length > 1
  ms.all fun m =>
    let bare := withoutProof m
    (match sealed bare with
      | .ok s => whyNot s == "" && s.header.model.isNone && s.header.toolchain.isNone && s.header.source.isNone &&
          { s with header := bare.header } == bare
      | .error _ => false) &&
    says { bare with rows := bare.rows.map (·.map fun (g, o, r) =>
        (g, o, { r with evidence := .proved "Rel.polars_sound" [] })) }
      "rows[0].evidence: Rel.polars_sound: a manifest written by hand names no theorem" &&
    says { bare with header := { bare.header with engine := "duckdb" } } "an engine of sverify's own"

-- The proofs of a manifest from outside count where its build checked the generated ones and states
-- axioms of sverify's trusted base alone, and otherwise as tests that grant nothing.
#guard (builtinManifests aBuild).all fun m =>
  let proved (m : Manifest) : Bool :=
    m.theorems.isSome || (m.lift.any (·.ownVerdict)) || (m.toRows.any fun e => e.exactRuns.isSome ||
      e.obs.any fun (_, _, r) => r.evidence.theorem?.isSome || r.rerunEvidence.theorem?.isSome)
  let built (generated_proofs : Bool) (axioms : Option (List String)) : Bool :=
    let c := { m with header := { m.header with generated_proofs, axioms } }.capped
    -- The engine's rows say whether it was capped.
    proved c && ({ manifests := [c] } : Loaded).rows.all (!·.unvouched)
  proved m && !proved m.capped && built true (some ["propext"]) && !built false (some ["propext"]) &&
    !built true none && !built true (some ["propext", "my.axiom"]) && !built true (some ["sorryAx"]) &&
    ({ manifests := [m.capped] } : Loaded).rows.all (·.unvouched)

-- What an engine's verdict reads beside its rows is the same from its entry and from its manifest, with a
-- decision and without one (ruling 584). A capped manifest names no theorem, and one without a lowering no
-- guard-free one.
#guard ((builtinManifests aBuild).zip builtinEntries).all fun (m, e) =>
  let kept : Manifest := { m with header := { m.header with generated_proofs := true, axioms := some [] } }
  let bare : Manifest := { kept with lowering := m.lowering.map ({ · with decisions := [] }) }
  kept.capped.engineClaims == e.engineClaims && bare.capped.engineClaims == e.engineClaims &&
    m.capped.engineClaims == { e.engineClaims with guardFree := none, marks := none } &&
    ({ m with lowering := none } : Manifest).engineClaims.guardFree.isNone
#guard builtinEntries.map (fun e => let c := e.engineClaims; (c.guardFree, c.marks)) ==
  [(none, some "Rel.duckdb_marks_written"), (some "Rel.polars_sound_divided", none), (none, none)]

-- A kind that a loaded engine selects is its compiled entry's, and its yes counts only where the manifest's
-- theorems do (ruling 585).
#guard letI := Boxes.Ambient.none
  ((builtinManifests aBuild).zip builtinEntries).all fun (m, e) =>
    let kept : Manifest := { m with header := { m.header with generated_proofs := true, axioms := some [] } }
    let kinds (ms : List Manifest) := (Loaded.engines { manifests := ms }).map fun l => (l.kind.map (·.name), l.decides)
    let name := e.lowered.bind fun l => l.decision.map (·.kind.name)
    kinds [m.capped, kept.capped] == [(name, false), (name, true)]

-- `float-bounds`'s axioms are within the trusted base, so an engine of sverify's own that cites one of
-- its theorems is not capped for it.
#guard floatBoundsAxioms.all ((trustedAxioms.map toString).contains ·)

-- `--lowering-table` prints a loaded engine's templates as it prints a compiled one's.
#guard letI := Boxes.Ambient.none
  (builtinManifests aBuild).map (·.lowering.map (·.tableJson)) ==
    builtinEntries.map (·.lowered.map (·.tableJson))

-- For every function a lowering lists, the printed lowering tells the per-plan answers what the compiled one
-- tells them, also after the manifest is read back (#5020). No scale past 38 is stated.
#guard letI := Boxes.Ambient.none
  let fns := LoweringExport.unFns.map Functions.Ctor.un ++ LoweringExport.binFns.map Functions.Ctor.bin
  builtinEntries.all fun e =>
    match e.lowered, (Manifest.ofEntry aBuild e).lowering, (Manifest.decode (Manifest.ofEntry aBuild e).print.compress) with
    | some l, some printed, .ok read =>
      let missing (c : Functions.Ctor) := (Manifest.missingReason e.missing c).isSome
      (fns.all fun c => missing c || (printed.view c == l.lowering.view c &&
        (read.lowering.bind (·.view c)) == l.lowering.view c)) &&
      (printed.view (.un (.dround 39))).isNone && fns.any fun c => printed.view.native c
    | _, _, _ => false

-- A function of the lowering that is unknown is named with its place.
#guard (builtinManifests aBuild).all fun m =>
  let j := m.print
  let l := (j.getObjVal? "lowering").toOption.getD .null
  match Manifest.decode (j.setObjVal! "lowering" (l.setObjVal! "un"
      (.arr #[.arr #["noSuch", .null]]))).compress with
  | .ok _ => false
  | .error e => e == "lowering.un[0]: \"noSuch\": a function this sverify does not know"

end Substrait
