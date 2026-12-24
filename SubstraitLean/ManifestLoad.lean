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
where a plan reads it (`Realize.unstated`), not here.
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
    if m.header.model.isSome && (m.header.model.map (·.hash)) == model.map (·.hash) then none
    else some s!"header.model: {Model.words m.header.model}, and this checker's is {Model.words model}: \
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

/-! ## What is loaded, and what is refused -/

private def aModel : Manifest.Model := { hash := "0123456789abcdef", sverify := "1.0.0" }
private def aBuild : Manifest.Build :=
  { model := some aModel, toolchain := none, generatedProofs := false }

/-- Why the checker of `aModel` refuses `m`, sealed again; empty where it loads. -/
private def whyNot (m : Manifest) (model : Option Manifest.Model := some aModel) : String :=
  match Manifest.load m.print.compress model fun _ => builtinManifests aBuild with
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

-- This repository's engines load, and under another model none does.
#guard (builtinManifests aBuild).all (whyNot · == "")
#guard (builtinManifests aBuild).all fun m =>
  (whyNot m (some { aModel with hash := "fedcba9876543210" })).startsWith
      "header.model: sverify 1.0.0 (0123456789ab), and this checker's is sverify 1.0.0 (fedcba987654)" &&
    (whyNot { m with header := { m.header with model := none } }).startsWith "header.model: no model"

-- Without a proof one loads whatever its model says, and is told apart by its evidence.
#guard (builtinManifests aBuild).all fun m =>
  let bare := withoutProof m
  bare.cites.isEmpty && whyNot bare == "" &&
    whyNot { bare with header := { bare.header with model := some { aModel with hash := "x" } } } == ""

-- What a manifest that names something unknown, or claims too much, is refused with. An edited one is
-- none of the checker's own, so it may select no decision (`Manifest.decisionProblem?`).
#guard (builtinManifests aBuild).all fun m =>
  let m := { m with lowering := { m.lowering with decisions := [] } }
  let has (s part : String) : Bool := (s.splitOn part).length > 1
  let row (o : String) (e : Evidence) : Option String × String × ObsRow := (none, o, { cls := .refines, evidence := e })
  has (whyNot (edited m (row "no_such" (.tested ["f"] (some 1)) :: ·)))
      "rows[0]: no_such: an option this sverify does not know" &&
    has (whyNot (edited m (choices := ((some "no.group", "overflow", .any) :: ·))))
      "table.choices[0]: no.group: a group this sverify does not know" &&
    has (whyNot (edited m (choices := ((none, "overflow", .oneOf ["NO_SUCH"]) :: ·))))
      "table.choices[0]: NO_SUCH: a behaviour of overflow this sverify does not know" &&
    has (whyNot { m with profile := m.profile.map fun p => { p with missing := ("no_such", []) :: p.missing } })
      "profile.missing[0]: no_such: a function this sverify does not know" &&
    has (whyNot (edited m (·.map fun (g, o, r) => (g, o, { r with evidence := .proved "NoSuchTheorem" []}))))
      "NoSuchTheorem: no theorem of the manifest's or of this sverify's" &&
    has (whyNot (edited m (·.map fun (g, o, r) => (g, o, { r with evidence := .tested ["f"] none }))))
      "names no issue tracking its proof" &&
    has (whyNot { m with profile := m.profile.map fun p => { p with «unmodelled» := [("rel.sort", "x")] } })
      "profile.unmodelled"

-- A function of the lowering that is unknown is named with its place.
#guard (builtinManifests aBuild).all fun m =>
  let j := m.print
  let l := (j.getObjVal? "lowering").toOption.getD .null
  match Manifest.decode (j.setObjVal! "lowering" (l.setObjVal! "un"
      (.arr #[.arr #["noSuch", .null]]))).compress with
  | .ok _ => false
  | .error e => e == "lowering.un[0]: \"noSuch\": a function this sverify does not know"

end Substrait
