import SubstraitLean.Manifests
import SubstraitLean.Obligations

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
  let build : Manifest.Build := { model := none, toolchain := none, generatedProofs := false }
  ((builtinManifests build).flatMap fun m => m.cites.map (·.2)).eraseDups ++ floatBoundsTheorems

namespace Manifest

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
  if let some why := m.claimProblem? model then throw why
  return m

end Manifest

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
      { p with exactRuns := none, reruns := p.reruns.map fun (g, o, s, e) => (g, o, s, tested e) }
    lowering := { m.lowering with decisions := [] }, lift := none, theorems := none }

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
    expect "an unknown function" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with missing := ("no_such", []) :: p.missing } })
      "profile.missing[0]: no_such: a function this sverify does not know",
    expect "an unknown theorem" (fun m => whyClaims <| edited m (evidenceOf (.proved "NoSuchTheorem" [])))
      "NoSuchTheorem: no theorem of the manifest's or of this sverify's",
    expect "an untracked row" (fun m => whyClaims <| edited m (evidenceOf (.tested ["f"] none)))
      "names no issue tracking its proof",
    expect "a list of unmodelled options" (fun m => whyClaims { m with profile := m.profile.map fun p =>
        { p with «unmodelled» := [("rel.sort", "x")] } })
      "profile.unmodelled"].flatten
  unless wrong.isEmpty do throw <| IO.userError ("\n".intercalate wrong)

-- A function of the lowering that is unknown is named with its place.
#guard (builtinManifests aBuild).all fun m =>
  let j := m.print
  let l := (j.getObjVal? "lowering").toOption.getD .null
  match Manifest.decode (j.setObjVal! "lowering" (l.setObjVal! "un"
      (.arr #[.arr #["noSuch", .null]]))).compress with
  | .ok _ => false
  | .error e => e == "lowering.un[0]: \"noSuch\": a function this sverify does not know"

end Substrait
