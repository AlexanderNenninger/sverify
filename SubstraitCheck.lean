import SubstraitLean
import Sverify.Engines.ProfileReportAssumed

/-!
`substrait-check`: Sverify's Lean checker. `substrait-check plan.json` parses
a Substrait JSON plan, checks it is well-formed, and evaluates it; the other
modes and commands, each with its line of `--help`, are `modes` and
`commands` below, and `--serve` answers the modes' requests on stdin.

Exit codes: 0 ok (for `--contract`: every postcondition proved), 1
parse/unsupported error, 2 ill-formed plan or a usage error (an unknown
flag, a file that can't be read), 3 not incrementally maintainable, 4 some
postcondition not proved, 5 the plan cannot be split into shards.
-/

open Substrait Parse

namespace Substrait.Checker

/-- Were the generated entries' proofs checked in this build (`--build`)? -/
def generatedChecked : Bool := generated_checked%

/-- The version of what the checker prints and reads, which `sverify` checks
at startup (`sverify.engine.PROTOCOL`): bump both when the output of a mode
changes shape (a JSON field added, renamed or dropped, a new mode), when sverify
starts reading a new key or row of it, or when the plans the checker writes
change (a shim added or dropped), or when a proof is corrected so that a
verdict changes (a check that proved too much, #4990), so that a stale build
fails with a clear message instead of a `KeyError`, a plan its writers misread
(#3843) or a verdict the fix withdrew. 7: a postcondition that may raise is not
proved (#4469, ruling 475). 8: the report's `run_engines`, and `run_plan` gated
per engine (#5007, ruling 494 R3). 9: an engine verdict's `unreached`, which a fused
stage's evidence reads (#4930, ruling 511). 10: `assumed_check.covered` (#3811,
ruling 512). 11: the transfer check reads the options of an IEEE division and refuses an
option the target has no answer at (#5114, ruling 517); it rules out the checkers from before
#5118 too. 12: `unchecked_on`, the marks an engine runs with and the checks it keeps
(#5230, ruling 521 R, T); a checker without it would leave the check out unseen. 13: the
lowering table's families (`polars_families`), which the writers fill in, in place of `--entry`
(#5013). 14: the lift table's portable readings are named after their engine
(`duckdb-portable`, `spark-portable`), and `--options` says whose own verdict stands for its run
(`own_verdict`, #5014). 15: an own verdict's `assumed_moved` (#5272, ruling 521 Z), and a double's
cast to a narrow integer checks the type's range (#5501). 16: `--serve` loads engines' manifests
(`--load-manifests`) and answers the tables over them, and an engine whose table leaves out an
option a plan reads is refused it (`option_unstated`, #5011, #5012). 17: a double's cast to a
decimal ends below `10ᵖ` as a number and as a double, and is printed with its precision (#5502).
18: an issue's `rests_on`, the kind of the assumed issue it happens only with (#5642).
19: a manifest of schema 1 is read, one of schema 0 refused, and `--options` gives each engine's
functions, settings and clock (#5649). 20: a bound's `lambdas`, how many lists' elements an issue's
expression reads (#5664). 21: a transfer's row says that its option decides an order (`orders`),
which unproves the whole report, a comparison of lists included (#5628, ruling 575). 22: a loaded
engine's exact lowering, exact route and branch, and `exact_lowering` names DuckDB (#5020). 23: a
division that a cast widens is written with its dividend cast to 64 bits (#5552, ruling 543).
24: `unchecked_on` has every engine, and lists each check its run may stop on at a limit of its own;
`marks` is there only for an engine that reads them (#6141, ruling 578). 25: the lowering
table has DuckDB's templates under `duckdb`, as every other engine's (#5020). 26:
`assumed_moved` also lists a `SUM` whose operand a rounded value moves (#5615, ruling 521 AB).
27: `meaning`'s `without_assumed`, a condition or key that holds whatever the assumed issues do
(#6353, ruling 631). 28: the plan written for Polars holds a decimal `AVG` as
`sverify_decimal_avg`, whose row of the lowering table is `written`, and `unchecked_on` lists a
decimal product past 126 bits (#5482). 29: an engine states how close its `exp` is (`elemUlps`),
and one without a profile has no bound (#6327). 30: an
engine's evidence is `proved` where its profile carries the plan, and `tested_because` names every
reason where it isn't; the verdict has no `exceptions` (#6093). 31: a plain
`greatest` or `least` without a signature is refused where a front end's plan is read, and a
contract over one from outside is no longer proved by SQL's rule for NULLs (#5905, ruling 568). 32: a
manifest of schema 2 is read, and `--options` gives a refused function as an object, with what tracks it
(#6904, ruling 688). 33: an engine's `picks_read`, whether the plan reads a picked value whose zero or
NaN the engine may change, and an engine states `zero_sign` of `agg.first` itself (#6996, ruling 655).
34: an `assumed_check` has `tested_because`, why its pass proves nothing (#6960, ruling 692).
35: a delta plan holds each virtual table with its rows and its columns' types (#7047).
36: the plan for Polars guards a `string_agg` of no values, and the report names
the no-values guard at every aggregate whose group has the option (#6360, ruling 626).
37: a manifest's `black_boxes` are read, and `--serve` answers `--black-boxes` with the engine of each
(#6904, ruling 682). -/
def protocol : Nat := 37

open Lean Elab in
/-- The git blob id of each source a checker is built from, one `<blob> <path>`
line each, the path from the repository's root: the file that uses it, the
modules of its import closure inside the repository, their packages'
lakefiles, `lean-toolchain` and `lake-manifest.json`. `Main.lean` prints it for
`--sources`, and sverify, in a repository checkout, warns when a file there
differs: a checker built from other sources than the checkout's (#3843). Empty
without git or outside a repository. -/
elab "checker_sources%" : term => do
  let git (args : Array String) : IO (Option String) := do
    try
      let out ← IO.Process.output { cmd := "git", args }
      return if out.exitCode == 0 then some out.stdout else none
    catch _ => return none
  let some top ← git #["rev-parse", "--show-toplevel"] | return mkStrLit ""
  let root := (← IO.FS.realPath (System.FilePath.mk top.trimAscii.toString)).toString ++ "/"
  let rel (p : System.FilePath) : IO (Option String) := do
    if !(← p.pathExists) then return none
    let s := (← IO.FS.realPath p).toString
    return if s.startsWith root then some (toString (s.drop root.length)) else none
  let mut files : Array String := #["lean-toolchain", "lake-manifest.json"]
  if let some f ← rel (System.FilePath.mk (← readThe Core.Context).fileName) then
    files := files.push f
  for m in (← getEnv).header.moduleNames do
    let some (pkg, lean) ← moduleSource? m | continue
    -- A dependency's sources under `.lake/packages` are pinned by the manifest instead.
    if (pkg.splitOn "/.lake/packages/").length > 1 then continue
    for src in [lean, s!"{pkg}/lakefile.lean", s!"{pkg}/lakefile.toml"] do
      if let some f ← rel (System.FilePath.mk src) then
        if !files.contains f then files := files.push f
  let some out ← git (#["-C", root, "hash-object", "--"] ++ files) | return mkStrLit ""
  let blobs := (out.splitOn "\n").filter (· ≠ "")
  if blobs.length ≠ files.size then return mkStrLit ""
  return mkStrLit (String.join ((blobs.zip files.toList).map fun (b, f) => s!"{b} {f}\n"))

/-- Shared static checks; `none` means the plan passed. -/
def checkPlan (plan : Plan) : Option (UInt32 × String) :=
  let cat := plan.catalog
  let arity := plan.root.arity cat
  -- `checkWF_iff` makes this the decision procedure for `Rel.WF`.
  if !plan.root.checkWF cat then some (2, "well-formed: no")
  else if !plan.names.isEmpty && plan.names.length != arity then
    some (2, s!"well-formed: no (root names {plan.names} do not match arity {arity})")
  -- `Rel.kinds_sound`: a well-kinded plan evaluates to its kinds.
  else if (plan.root.inferKinds cat plan.tableKinds).isNone then some (2, "well-kinded: no")
  -- D67: an opaque column is carried, and nothing reads it.
  else if let some use := plan.root.opaqueUse? cat plan.tableKinds then
    some (2, s!"well-kinded: no ({opaqueRefusal use})")
  else none

/-- Why a plan has no delta rule: each operator that blocks it (`Rel.blockers`)
with the tables it reads, e.g. `aggregate over orders; left join over a, b`. -/
def blockedMessage (bs : List (String × List String)) : String :=
  let one := fun (k, ts) =>
    if ts.isEmpty then k else s!"{k} over {", ".intercalate ts.eraseDups}"
  s!"not incrementally maintainable: no delta rule for {"; ".intercalate (bs.map one)}"

variable [Boxes.Ambient]
/-- `--delta`: the Substrait JSON plan an engine runs to maintain the plan
incrementally, on one line. It reads the old tables `t` and change tables
`t$delta` (the same columns plus a trailing `__weight`); its output is the
change to the result, with a trailing `__weight` column. -/
def delta (plan : Plan) : IO UInt32 := do
  if let some (code, msg) := checkPlan plan then
    IO.eprintln msg; return code
  -- The delta plan reads the changes of `t` as `t$delta`, so neither may be the plan's own (#5871).
  if let some (t, _) := plan.tables.find? (fun (t, _) => Write.isDeltaName t) then
    IO.eprintln s!"the plan reads {t}: a name that ends in $delta is that of a table's changes. \
      Rename the table"
    return 2
  if let some (t, _) := plan.tables.find? (fun (_, _, s) => Write.hasWeight s) then
    IO.eprintln s!"{t} has a column __weight, which its changes have beside its columns. \
      Rename the column"
    return 2
  -- `isIncremental_iff`: this decides `Rel.Incremental`.
  if !plan.root.isIncremental then
    IO.eprintln (blockedMessage plan.root.blockers); return 3
  let d := plan.root.delta Write.deltaName
  -- `Rel.weighted_eval` needs the delta plan to be incremental and well-formed.
  if !d.isIncremental || !d.checkWF (Write.deltaCatalog plan) then
    IO.eprintln "the delta plan failed its static checks"; return 2
  IO.println (Write.writeDeltaPlan plan d.writeSorts).compress
  return 0

/-- `--reads`: the columns of each table the plan needs. `Rel.allowedI_prune`
proves that a store keeping a superset of them allows the same results: the
set printed is `S` with `Rel.readsOnly` true, for a well-formed plan of
`Rel.prunable`, and `"all"` for any other. -/
def reads (plan : Plan) : IO UInt32 := do
  if let some (code, msg) := checkPlan plan then
    IO.eprintln msg; return code
  let cat := plan.catalog
  let r := plan.root
  let cols (t : String) : Lean.Json :=
    -- What `Rel.allowedI_prune` and `Rel.allowedI_mask` ask of the plan.
    if r.prunable then
      .arr ((r.colsOf cat t (List.range (r.arity cat))).eraseDups.mergeSort.map
        (fun i => Lean.toJson i)).toArray
    else .str "all"
  IO.println (Lean.Json.mkObj (r.tables.eraseDups.map fun t => (t, cols t))).compress
  return 0

/-- `--asof-sites`: the as-of join sites of a plan in its written form
(`Epsilon.asofSitesJson`), which an engine's writer writes as its own as-of
join. A writer asks for the plan it takes, so the paths are that plan's. A
join is listed at every node above it that reads as a site
(`Rel.asofSitesAt`), outermost first: the writer takes the innermost whose
layers are a builder's, and what the plan does above that node stays. -/
def asofSites (plan : Plan) : IO UInt32 := do
  if let some (code, msg) := checkPlan plan then
    IO.eprintln msg; return code
  let sites := plan.root.asofSitesAt plan.catalog []
  IO.println (Epsilon.asofSitesJson plan plan.catalog sites).compress
  return 0

/-- A result value, printed by its column's kind: integers (unbounded in the
model, so `MAX + 1` is a value) exactly, doubles as doubles, and the values
in a list or struct by their own kinds (a decimal in a list with its scale,
#628). A column of unknown kind falls back to `Value.render`. With `codes`, a
double is its code, as `valueJson` writes it, so the text keeps every bit
(`--rows-codes`). -/
partial def renderCellWith (codes : Bool) : Kind → Value → String
  | _, .float c => if codes then toString c else s!"{FloatCode.toFloat c}d"
  | _, .dec s i => decimalString s i
  | _, .int i | _, .ts i | _, .date i => toString i
  | .list k, .list vs => "[" ++ ", ".intercalate (vs.map (renderCellWith codes k)) ++ "]"
  | .struct ks, .struct vs =>
    "[" ++ ", ".intercalate
      ((vs.zipIdx).map fun (v, i) => renderCellWith codes (ks.getD i .other) v) ++ "]"
  | _, v => v.render

/-- `renderCellWith` with doubles as doubles, the checker's default text. -/
def renderCell : Kind → Value → String := renderCellWith false

#guard renderCell (.list (.dec 4 1)) (.list [.dec 1 10, .null, .dec 1 25]) == "[1.0, NULL, 2.5]"
#guard renderCellWith true (.list .float) (.list [.float 7, .null]) == "[7, NULL]"
#guard renderCell (.struct [.str, .dec 9 3]) (.struct [.str "a", .dec 3 1500]) == "[\"a\", 1.500]"

/-- A value as JSON, doubles as their codes (`core/Sverify/Core/Float.lean`). -/
def valueJson : Value → Lean.Json
  | .null => .null
  | .bool b => .bool b
  | .int i | .float i | .date i | .ts i | .tod i | .dec _ i => .num (Lean.JsonNumber.fromInt i)
  | .str s => .str s
  | .list vs | .struct vs => .arr (vs.attach.map fun ⟨v, _⟩ => valueJson v).toArray

/-- `--outcomes`: a `Project` over a `VALUES`, each row's expressions
evaluated under the profile `p` (`Expr.evalP`): the value, or the error it
raises. One JSON list per row, for probing an engine's functions (#242).
`--outcomes-<engine>` evaluates under the engine's own profile, for each engine
the checker is built with. -/
def outcomes (p : Profile := Profile.reference) (plan : Plan) : IO UInt32 := do
  let rec body : Rel → Option (Relation × List Expr)
    | .emit r _ => body r
    | .project (.values _ rows) es => some (rows, es)
    | _ => none
  let some (rows, es) := body plan.root
    | IO.eprintln "error: --outcomes needs a Project over a VALUES"; return 1
  for row in rows do
    let outs := es.map fun e => match e.evalP p row with
      | .ok v => Lean.Json.mkObj [("ok", valueJson v)]
      | .error k => Lean.Json.mkObj [("error", toString (repr k))]
    IO.println (Lean.Json.arr outs.toArray).compress
  return 0

/-- The first error the reference profile `p` raises evaluating `es` on `rows`
(`Expr.evalP`), as its name. -/
def firstError (p : Profile) (rows : Relation) (es : List Expr) : Option String :=
  rows.findSome? fun row => es.findSome? fun e => match e.evalP p row with
    | .error k => some (toString (repr k))
    | .ok _ => none

/-- The first error a measure raises on the rows `rows`: in its filter, or in
its argument on the rows it keeps. -/
def measureError (p : Profile) (m : Measure) (rows : Relation) : Option String :=
  firstError p rows m.filter.toList <|> firstError p (m.kept rows) [m.arg]

/-- The domain error of a double aggregate that IEEE makes NaN from the numbers
of one group `grp` (`AggFn.makesNan`; D37, #4441 W26). A window's frame is not
checked: `Rel.HasIssue` has no clause for a window's aggregates yet (#4441
W11). -/
def nanError (m : Measure) (grp : Relation) : Option String :=
  if m.fn.makesNan (m.inputs grp) then some (toString (repr Issue.domain)) else none

/-- The first error the reference profile `p` raises in the arguments and filters
of a window's aggregates, each on the frame of each row (`WinFn.valueIn`), the
rows in sort order. A row's partition comes from `idx` and its place in it from
`seen`, as in `windowRowsFast`. -/
def windowRaisedIn (p : Profile) (part : List Nat) (fns : List WinFn)
    (idx : Std.HashMap Row (Array Row)) : Std.HashMap Row Nat → List Row → Option String
  | _, [] => none
  | seen, x :: after =>
    let k := partKey part x
    let i := seen.getD k 0
    let rows := (idx.getD k #[]).toList
    let pb := rows.take i
    let pa := rows.drop (i + 1)
    (fns.findSome? fun
      | .agg m sort fr =>
        let frame := fr.rows sort pb x pa
        measureError p m frame
      | _ => none) <|> windowRaisedIn p part fns idx (seen.insert k (i + 1)) after

/-- `windowRaisedIn` over `rows`, sorted. -/
def windowRaised (p : Profile) (part : List Nat) (fns : List WinFn) (rows : List Row) :
    Option String :=
  windowRaisedIn p part fns (indexBy (partKey part) rows) ∅ rows

-- A window aggregate raises only on the rows a frame holds: `12.35` (a `DECIMAL(3, 2)` of
-- 4 digits) is the last row, so `1 PRECEDING` holds it in no frame, and the whole
-- partition holds it in the last row's.
section
local instance : Boxes.Ambient := Boxes.Ambient.none
private def windowRows' : Relation := [[.int 1, .dec 2 5], [.int 2, .dec 2 1235]]
private def windowAgg (fr : Frame) : List WinFn :=
  [.agg { fn := .sum, arg := .un (.decimal 3 2) (.field 1) } [{ col := 0 }] fr]
#guard (windowRaised Profile.reference [] (windowAgg ⟨false, .preceding 1, .preceding 1⟩)
  windowRows').isNone
#guard (windowRaised Profile.reference [] (windowAgg Frame.all) windowRows').isSome
end

/-- The first error the reference profile `p` raises in the plan: each
filter, projection and aggregate evaluates its expressions on the rows its
input gives (`Rel.evalFast`, which equals `Rel.eval`), inputs first. An
aggregate's argument is evaluated on the rows its filter keeps. A join's or
semi join's condition is evaluated on the pairs `Rel.evalFast` tests, the left
row with the right rows of its equi-join keys (`JoinIndex.candidates`; all of
them where the condition has none), not on the cross product, which is
quadratic (`test_eval_fast`). So a raise on a pair the key index drops can be
missed: the reference evaluates `on` eagerly on every pair (D19), and no
theorem says `evalFast` raises where `Rel.eval` does (`candidates_eq` says only
that a dropped pair's `on` is not TRUE). Every error reported is real. A window's
aggregates are evaluated on the frame of each row, as `WinFn.valueIn` does: a row
that no frame holds raises nothing (`windowRaised`). -/
def relRaised (cat : Catalog) (p : Profile) : Rel → Option String
  | .read _ | .values _ _ => none
  | .filter r c => relRaised cat p r <|> firstError p (r.evalFast cat) [c]
  | .project r es => relRaised cat p r <|> firstError p (r.evalFast cat) es
  | .emit r _ | .fetch r _ _ | .orderBy r _ | .distinct r | .unnest r _ =>
    relRaised cat p r
  | .window r part sort fns =>
    relRaised cat p r <|> windowRaised p part fns ((r.evalFast cat).mergeSort (sortLe sort))
  | .cross a b | .unionAll a b => relRaised cat p a <|> relRaised cat p b
  | .join a b _ on | .semi a b _ on =>
    let index := JoinIndex.make on (a.arity cat) (b.evalFast cat)
    relRaised cat p a <|> relRaised cat p b <|> (a.evalFast cat).findSome? fun x =>
      firstError p ((index.candidates x).map (x ++ ·)) [on]
  | .aggregate r gs ms =>
    let rows := r.evalFast cat
    relRaised cat p r <|> firstError p rows gs <|> ms.findSome? fun m =>
      measureError p m rows <|> (aggGroups gs rows).findSome? (nanError m ·)

/-- `--raises`: the first error the reference raises anywhere in the plan
(`relRaised`), printed as its name; nothing where it raises none. -/
def raises (plan : Plan) : IO UInt32 := do
  if let some e := relRaised plan.catalog Profile.reference plan.root then
    IO.println e
  return 0

/-- The first assumed issue (`Issue.assumed`) the plan as written runs into on
its data, evaluated as `Rel.HasIssue` states it: `Expr.issues` on every row an
operator evaluates (its loose input under a filter or join, `Rel.loose`), and
per group the true `SUM` (`Measure.sumOk`) and an aggregate of finite doubles
that is `±∞` (`Measure.makesInf`). With `may`, an aggregate of doubles
counts where some order of its finite values overflows instead
(`Measure.finiteMayOverflow`, ruling 417): where an engine may raise
`infinite` though the reference has a value. A window's aggregates are not
evaluated, though the plan below a window is (#4441 W28). The test oracle of the assumed check
(#2018). -/
def relAssumed (cat : Catalog) (may : Bool := false) : Bool → Rel → Option (Issue × Expr)
  | _, .read _ | _, .values _ _ => none
  | _, .filter r c => relAssumed cat may true r <|> exprAssumed ((r.loose cat).evalFast cat) [c]
  | u, .project r es =>
    relAssumed cat may u r <|> exprAssumed ((if u then r.loose cat else r).evalFast cat) es
  | u, .emit r _ | u, .fetch r _ _ | u, .orderBy r _ | u, .distinct r | u, .unnest r _ =>
    relAssumed cat may u r
  | u, .window r _ _ _ => relAssumed cat may u r
  | u, .cross a b | u, .unionAll a b => relAssumed cat may u a <|> relAssumed cat may u b
  | _, .join a b _ on | _, .semi a b _ on =>
    relAssumed cat may true a <|> relAssumed cat may true b <|>
      exprAssumed ((Rel.cross (a.loose cat) (b.loose cat)).evalFast cat) [on]
  | u, .aggregate r gs ms =>
    let rows := r.evalFast cat
    relAssumed cat may u r <|>
      exprAssumed ((if u then r.loose cat else r).evalFast cat) (gs ++ ms.flatMap Measure.exprs) <|>
      ms.findSome? fun m => (aggGroups gs rows).findSome? fun grp =>
        if m.fn = .sum ∧ !m.sumOk (intSum (m.inputs grp)) then some (.sumWraps, m.arg)
        else if (if may then m.finiteMayOverflow grp else m.makesInf grp) then
          some (.infinite, m.arg)
        else none
where
  exprAssumed (rows : Relation) (es : List Expr) : Option (Issue × Expr) :=
    rows.findSome? fun row => es.findSome? fun e => (e.issues row).find? (·.1.assumed)

/-- `--assumed`: the first assumed issue the plan runs into on its data
(`relAssumed`), printed as its name; nothing where it runs into none. With
`may` (`--may-raise`), the first an engine may raise on it, an overflow of
some order of an aggregate's finite doubles included (ruling 417). -/
def assumed (may : Bool) (plan : Plan) : IO UInt32 := do
  if let some (i, _) := relAssumed plan.catalog may false plan.root then
    IO.println (Issue.name i)
  return 0

/-- `spec`: evaluate with `Rel.eval`, the specification, in place of
`Rel.evalFast` (equal by `Rel.evalFast_eq`; `--eval-spec`, for tests).
`full := false` prints only the well-formedness verdict and the rows
(`--rows`); `codes` prints doubles as their codes (`--rows-codes`). -/
def check (plan : Plan) (spec : Bool := false) (full : Bool := true) (codes : Bool := false) :
    IO UInt32 := do
  let cat := plan.catalog
  if full then
    IO.println plan.root.render
    let tables := (plan.tables.filter (!isInternalKey ·.1) |>.map fun (t, n, _) => s!"{t}({n})").eraseDups
    unless tables.isEmpty do
      IO.println s!"tables: {", ".intercalate tables}"
    IO.println s!"arity: {plan.root.arity cat}"
  if let some (code, msg) := checkPlan plan then
    IO.println msg; return code
  IO.println "well-formed: yes"
  if full then
    IO.println s!"incremental: {if plan.root.isIncremental then "yes" else "no"}"
    IO.println s!"roundtrip: {if Write.roundtrips plan then "ok" else "FAILED"}"
  -- Named tables have no data in the schema-only catalog, so only
  -- `VirtualTable` rows show up here.
  -- Lean's evaluator panics at the black boxes it does not evaluate
  -- (`Text.lean`: non-ASCII `UPPER`/`LOWER`, regular expressions) and goes
  -- on with a placeholder; `runOn` refuses the answer of any mode that panicked (#70).
  -- The writer's kinds, which call a bare double literal's column a double
  -- where `Rel.kinds` calls it an integer (#96).
  let kinds := (Write.relKinds (Write.planSchemas plan) cat plan.root).map Write.WKind.toKind
  let rows := (if spec then plan.root.eval cat else plan.root.evalFast cat).map fun row =>
    let cells := row.zipIdx.map fun (v, i) => renderCellWith codes (kinds.getD i .other) v
    s!"({", ".intercalate cells})"
  IO.println s!"rows ({rows.length}):"
  for row in rows do
    IO.println s!"  {row}"
  return 0

/-- `--eval-choices`: the rows with the values every order of the ties
allows (`Rel.evalChoices`), as one JSON object: `{"rows": [...]}`, each
cell `{"v": c}`, `{"any": [c, …]}`, `{"concat": {"sep": s, "classes":
[[c, …], …]}}` or `{"collect": [[c, …], …]}` with `c` as `renderCell` writes
it; `{"rows": null}` where the data leaves a choice it does not list. -/
def evalChoices (plan : Plan) : IO UInt32 := do
  let cat := plan.catalog
  if let some (code, msg) := checkPlan plan then
    IO.eprintln msg; return code
  let kinds := (Write.relKinds (Write.planSchemas plan) cat plan.root).map Write.WKind.toKind
  let cellJson (k : Kind) : TieChoice → Lean.Json
    | .val v => Lean.Json.mkObj [("v", renderCell k v)]
    | .anyOf vs => Lean.Json.mkObj [("any", Lean.toJson (vs.map (renderCell k)))]
    | .concat sep cs => Lean.Json.mkObj [("concat", Lean.Json.mkObj
        [("sep", Lean.toJson sep), ("classes", Lean.toJson (cs.map (·.map (renderCell .str))))])]
    | .collect cs =>
      let ek := match k with | .list e => e | _ => .other
      Lean.Json.mkObj [("collect", Lean.toJson (cs.map (·.map (renderCell ek))))]
  let out := match plan.root.evalChoices cat with
    | some rows => Lean.Json.arr (rows.map fun row =>
        Lean.Json.arr (row.zipIdx.map fun (c, i) => cellJson (kinds.getD i .other) c).toArray).toArray
    | none => Lean.Json.null
  IO.println (Lean.Json.mkObj [("rows", out)]).compress
  return 0

/-- Print `root`, `plan`'s plan rewritten, as Substrait JSON. A window measure whose filter
the written plan cannot carry is refused, never written without it (ruling 353 N1): in every
mode that writes a plan (#4441 W29). -/
def printWritten (plan : Plan) (root : Rel) : IO UInt32 := do
  if !root.windowFiltersWritable then
    IO.eprintln "error: a window measure's filter cannot be written (ruling 353)"
    return 1
  IO.println (Write.writePlan (Write.planSchemas plan) plan.catalog root plan.names).compress
  return 0

/-- `--write`: a front end's plan in the written form (`Plan.written`; the plan `Rel.eval`
runs, as Substrait JSON). -/
def write (plan : Plan) : IO UInt32 :=
  match plan.written with
  | .ok p => printWritten p p.root
  | .error e => do IO.eprintln s!"error: {e}"; return 1

/-- `--write-sorts`: the plan with every sort key's NULL placement stated
(`Rel.writeSorts`) and nothing else rewritten: no arguments bound to columns
and no decimal gate (#27), so a plan a writer ran before is not refused
(ruling 289 O1). `sverify.engine.stated_plan` asks it for a plan whose keys
are not all stated. It reads the written form (`Parse.parsePlan`). -/
def writeSortsMode (plan : Plan) : IO UInt32 :=
  printWritten plan plan.root.writeSorts

/-- `--write-engine`: the plan an engine runs, for a plan in the written form
(`Parse.parsePlan`), in a request
`{"engine": E, "plan": P}`: `P` as the kind that `E` selects rewrites it
(`ExactKind.rewrite`), with the aggregate shims of `E`'s table
written (`Rel.aggShims`, `Rel.AllowedI.aggShims`) and every sort key's NULL
placement stated (`Rel.writeSorts`). `ExactKind.written` says that nothing is left to rewrite. An
engine that selects none and whose table opens none of `aggShimOptions` gets `--write-sorts`'s plan.
`sverify.engine.engine_plan` asks it for a plan that reads an aggregate on an engine's runner. -/
def writeEngine (es : List (EngineProfile × Option ExactKind)) (input : String) : IO UInt32 := do
  match (do
      let j ← Lean.Json.parse input
      let name ← j.getObjValAs? String "engine"
      let some e := es.find? (·.1.name == name) | throw s!"no engine {name}"
      let plan ← parsePlan (← j.getObjVal? "plan").compress .written
      return (plan, e) : Except String _) with
  | .error e => IO.eprintln s!"error: {e}"; return 1
  | .ok (plan, e, kind) =>
    let root := (kind.map (·.rewrite plan.root)).getD plan.root
    printWritten plan (root.enginePlan e.table plan.catalog)

/-- The options at which `u` may order the values of a sort key of `p`, or two lists it compares,
otherwise than the reference (`Epsilon.orderReads`). The core has one order under every table, so no
statement sees them: where there is one, nothing is proved of `p` under `u` (#3004, #5628, ruling
561). -/
def ordersOpen (u : ProfileTable) (p : Parse.Plan) : List Read :=
  (Epsilon.orderReads (Write.planSchemas p) p.catalog p.root).filter
    (!u.withinB Profile.reference.table ·)

-- Polars and Spark order a list's NULL element otherwise than the reference, and NaN and the zeros as
-- it does; DuckDB orders all three as it does, and Substrait leaves each open. No engine's own `<` of
-- two lists is the reference's.
#guard letI := Boxes.Ambient.none
  let openOf (os : List Read) (u : ProfileTable) : List String :=
    (os.filter (!u.withinB Profile.reference.table ·)).map (·.2.1)
  let open_ := openOf sortKeyOptions
  builtinEngines.map (fun e => (e.name, open_ e.table)) ==
      [("duckdb", []), ("polars", ["list_null_order"]), ("spark", ["list_null_order"])] &&
    open_ Profile.substrait.table == ["nan_order", "zero_sign", "list_null_order"] &&
    (Profile.substrait.table :: builtinEngines.map (·.table)).all fun u =>
      openOf listOrderOptions u == ["list_null_order"]

-- What the reset of `profileMeaning` rests on where an unmodelled read has the basis
-- "no double" (ruling 579, amendment B): each place that compares keys taints what they decide,
-- given one tainted column (`x`, column 1 of 3) and nothing else. No theorem says so, since the
-- model has no behaviour at an unmodelled option. A finer `Rel.taint` that breaks one of these
-- goes to the theory advisor before the guard changes.
#guard
  let S : TaintSources := ⟨fun _ => false, fun m => m.fn = .mode, fun _ => false, false⟩
  let cat : Catalog := fun _ => ⟨0, []⟩
  let count (i : Nat) (distinct : Bool) : Measure := { fn := .count, arg := .field i, distinct }
  let r : Rel :=
    .aggregate (.values 2 []) [.field 0] [{ fn := .mode, arg := .field 1 }, count 0 false]
  r.taint S cat = ⟨[false, true, false], false, false⟩ &&
  -- A group key taints the rows, and a clean one doesn't.
  (Rel.aggregate r [.field 1] [count 0 false]).taint S cat = ⟨[true, false], true, false⟩ &&
  (Rel.aggregate r [.field 0] [count 2 false]).taint S cat = ⟨[false, false], false, false⟩ &&
  -- A join's condition, and a semi join's.
  ((Rel.join r (.values 1 []) .inner (.bin .eq (.field 1) (.field 3))).taint S cat).rows &&
  ((Rel.semi r (.values 1 []) false (.bin .eq (.field 1) (.field 3))).taint S cat).rows &&
  -- A `DISTINCT`.
  ((Rel.distinct r).taint S cat).rows &&
  -- A `COUNT(DISTINCT)` of the column taints the measure.
  (Rel.aggregate r [] [count 1 true]).taint S cat = ⟨[true], false, false⟩ &&
  -- A window partitioned by it taints a function that reads only clean columns.
  (Rel.window r [1] [] [.lag 0 1 .null]).taint S cat = ⟨[false, true, false, true], false, false⟩

open Lean (Json toJson) in
/-- The report's verdict under an engine's own profile (#2545, rulings 308 to
310): the reference's postconditions and keys, proved under the engine's table
`u` where every option the transformation reads that `u` moves off the
reference has a basis (`Rel.allowed_of_basis`, `contract_sound_profile`). Each
option says its basis: `unreached: issue` (the issue analysis reports none),
`no double`, `non-empty`, `no list`, or `null` where none applies. The issue analysis reads
the plan with the request's row caps, which the data keeps (`DataMeets.caps`). An option
without a basis unproves the conditions that read a column it can move
(`Rel.taint`, ruling 384), which name it (`tainted_by`); the others keep their
proof (`contract_sound_profile_reset`). An option `AllowedP` does not model
(`ProfileTable.unmodelled`) has a basis only where doubles alone are in its scope and no site
that reads it may hold one (`Absorbers.unmodelledBasis`). A sort, or a comparison
of lists, leaves them unproved too, where the table leaves the reference's order of what is ordered
(`ordersOpen`). For a semantics a native run realizes, `raises` adds what the engine's own
values may raise, given the options that move them (`Epsilon.ownIssuesJson`, ruling 527). -/
def profileMeaning (R : ContractCheck.Request) (K : KnowledgeEnv) (ref : ContractCheck.Report)
    (u : ProfileTable) (name : String) (report : Json) (raises : List String → List (String × Json) := fun _ => []) :
    Json := Id.run do
  let some p := R.transform | return Json.null
  let T := p.root
  let os := T.untransferred u
  let a := T.absorbers R.cat K.cols K.facts (K.windows R.cat) R.tableKinds u os R.caps
  let reads := T.reads.eraseDups.filter fun q => !u.withinB Profile.reference.table q
  -- An option `AllowedI` does not read the table at says nothing of the engine, so it fails
  -- closed (ruling 289 N2), but where no value of the plan is in its scope (ruling 579 R4).
  let ok0 := reads.all fun (g, o, _) => (a.readBasis u g o).isSome
  -- Ruling 341: where the reference's verdict rests on assumed issues alone, which
  -- the job checks on the data (PROVED_WITH_CHECKS), the assumed absorber may leave
  -- the issue options unreached (`contract_sound_profile_assumed`).
  let assumed := !ok0 && R.assumedChecked K ref &&
    T.assumedAbsorbs R.cat K.cols K.facts (K.windows R.cat) K.keys os
  let basis (g : String) (o : String) : Option String := a.readBasisAssumed u assumed g o
  let orders := ordersOpen u p
  let ok := orders.isEmpty && reads.all fun (g, o, _) => (basis g o).isSome
  -- An option whose scope is every call, which the table opens (ruling 295 W), is any
  -- value at the group's every call: never absorbed, and labelled (ruling 315 P3).
  let anyValue := u.anyValueReads
  let rows := reads.map fun (g, o, ps) => Json.mkObj ([("group", toJson g), ("option", toJson o),
      ("preferences", toJson ps), (name, toJson (u.allows g o ps)),
      ("reference", toJson (Profile.reference.table.allows g o ps)),
      ("basis", match basis g o with | some b => toJson b | none => Json.null)] ++
      if anyValue.contains (g, o) then [("open_scope", toJson openScopeLabel)] else [])
  let rows := rows ++ orders.map fun (g, o, ps) => Json.mkObj [("group", toJson g),
    ("option", toJson o), ("preferences", toJson ps), (name, toJson (u.allows g o ps)),
    ("reference", toJson (Profile.reference.table.allows g o ps)), ("basis", Json.null),
    -- The plan's own values aren't this profile's, whatever is asked of them (ruling 575).
    ("orders", true)]
  -- Ruling 384: the options without a basis are reset to the reference's choices, and a
  -- condition reading only the columns they leave clean keeps its proof
  -- (`contract_sound_profile_reset`, `keys_sound_profile_reset`). An unmodelled read
  -- without a basis and a sort's order stay plan-wide (C1), as does a reset that is not
  -- total (C3).
  -- An unmodelled read's basis, "no double" (`Absorbers.unmodelledBasis`), is about the
  -- results the reference allows. An option of `X` may give the engine another value, a double
  -- for an integer average say, and where that value is a key the engine compares doubles
  -- after all. `Rel.taint` covers it: a tainted key of a group, a `DISTINCT` or a join taints
  -- the rows, so no condition is clean, and a tainted column under a window taints each of the
  -- window's values. A condition that stays clean reads nothing such a key decides. The
  -- `#guard`s on `Rel.taint` above pin those rules: a change that breaks one is a question for
  -- the theory advisor (ruling 579, amendment B), not a guard to update.
  let X₀ := (os.filter fun o => (a.basis o).isNone)
  let X := T.resetOptions R.cat u X₀
  let resets (basis : String → String → Option String) (X : List String) (S : TaintSources) : Bool :=
    orders.isEmpty &&
    !reads.any (fun (g, o, _) => u.unmodelled.contains (g, o) && (basis g o).isNone) &&
    T.resetTotal R.cat u X S
  let reset := !ok && resets basis X (.ofReset u X)
  let taint := T.taint (.ofReset u X) R.cat
  -- The taint of `X` is the union of its options' taints: each condition names those
  -- that reach it.
  let taints := X.map fun o => (o, T.taint (.ofReset u [o]) R.cat)
  let taintedBy (cols : List Nat) : List String :=
    (taints.filter fun (_, t) => !t.cleanFor cols).map (·.1)
  -- Ruling 631, amendment D: does a condition hold without the assumed absorber, so whatever the
  -- assumed issues do (`contract_sound_profile`, `keys_sound_profile` and their `_open`
  -- variants, none of which has `AssumedHold`)? The table says what the engine's own SQL gives
  -- at an overflow of a double (`float_overflow`), and not at a `SUM` past its type
  -- (`overflow`), where DuckDB gives a wider integer. Where the report lists one, each `SUM` is a
  -- source too, and nothing is claimed of the values it taints.
  let wraps := ref.issues.any (·.1 == .sumWraps)
  let X' := T.resetOptions R.cat u X₀ wraps
  let G := (TaintSources.ofReset u X').orSums wraps
  let taint' := T.taint G R.cat
  -- `clusters` is what `Rel.AllowedOpen` asks of the table at a tainted sort
  -- (`ProfileTable.sortedP_nil`); a loaded table may state nothing there.
  let reset' := (wraps || !ok0) && u.clusters && resets (a.readBasis u) X' G
  let without (cols : List Nat) : Bool :=
    (ok0 && !wraps && orders.isEmpty) || (reset' && taint'.cleanFor cols)
  let n := T.arity R.cat
  let postCols := R.posts.flatMap fun q => q.mapping.map fun j => (postExpr n q.exprs j).cols
  let mark (k : String) (closed : Bool) (cols : Nat → Json → List Nat) : Json :=
    match report.getObjValAs? (Array Json) k with
    | .ok xs => Json.arr (xs.zipIdx.map fun (x, i) =>
        let proved := (x.getObjValAs? Bool "proved").toOption.getD false && closed
        let c := cols i x
        let here := reset && taint.cleanFor c
        -- `allowed` is `proved` (`check_proved_allowed`), under the profile too.
        let v := toJson (proved && (ok || here))
        let x := (x.setObjVal! "proved" v).setObjVal! "allowed" v
        let x := x.setObjVal! "without_assumed" (toJson (proved && without c))
        if proved && !ok && !here && reset then x.setObjVal! "tainted_by" (toJson (taintedBy c))
        else x)
    | .error _ => Json.arr #[]
  -- Postconditions: `contract_sound_profile`; keys: `keys_sound_profile`, which needs
  -- every allowed result to be one of an order (`Rel.closedB`). With the assumed
  -- absorber, their siblings, on data that passes the assumed checks, which `without_assumed`
  -- tells apart.
  return Json.mkObj [("profile", toJson name), ("ok", toJson ok),
    ("with_checks", toJson (ok && !ok0)),
    ("ensures", mark "ensures" true fun i _ => postCols.getD i []),
    ("keys", mark "keys" T.closedB fun _ x => (x.getObjValAs? (List Nat) "cols").toOption.getD []),
    ("options", Json.arr rows.toArray)] |>.mergeObj (Json.mkObj (raises X))

open Lean (Json toJson) in
/-- A `--contract` report under the profile the request names (`"profile"`).
Under the reference it is the report as it is. Under Substrait, the
reference's proof carries over when the transfer check passes on the
transformation: Substrait allows only behaviours the reference allows at every
option it meets (`Rel.transfer_of_transferB`). Where it does not, no
postcondition or key is proved under Substrait, and `"transfer"` names the
options, those a sort or a comparison of lists orders by among them (`ordersOpen`). Under an engine of `es` (DuckDB, Polars, Spark, or one from outside)
the report keeps the reference's verdict, which the runs rest on until an
engine runs its own semantics natively (ruling 308, V1), and adds `"meaning"`:
the verdict under the engine's own profile (`profileMeaning`). Under a lifted
semantics (`ContractCheck.liftedSemantics`, DuckDB's) the label stays
`"reference"` (ruling 375 S4), while the listed issues are the lens's: an overflow to
`±∞` of a scalar operation is DuckDB's value there and no issue
(`Request.underReference`, ruling 451). A name the checker does not know gets the
reference's report alone. -/
def underProfile (es : List EngineProfile) (j : Json) (report : Json) (proved : Bool)
    (meaning : EngineProfile → Json → Json := fun _ _ => Json.null) :
    Except String (Json × Bool) := do
  let name := (j.getObjValAs? String "profile").toOption.getD "reference"
  unless name == "substrait" do
    let report := report.setObjVal! "profile" "reference"
    return (match engineNamed? es name with
      | some e => report.setObjVal! "meaning" (meaning e report)
      | none => report, proved)
  let tj ← j.getObjVal? "transform"
  let plan ← ContractCheck.parseJsonPlan tj
  let P := Profile.reference.table
  let S := Profile.substrait.table
  let failures := (plan.root.reads.eraseDups.filter fun p => !S.withinB P p) ++ ordersOpen S plan
  let report := report.setObjVal! "profile" "substrait"
  if failures.isEmpty then
    return (report.setObjVal! "transfer" (Json.mkObj [("from", "reference"), ("ok", true),
      ("failures", Json.arr #[])]), proved)
  let unprove (k : String) (r : Json) : Json :=
    match r.getObjValAs? (Array Json) k with
    | .ok xs => r.setObjVal! k (Json.arr (xs.map (·.setObjVal! "proved" false)))
    | .error _ => r
  let rows := failures.map fun (g, o, ps) => Json.mkObj [("group", toJson g), ("option", toJson o),
    ("preferences", toJson ps), ("substrait", toJson (S.allows g o ps)),
    ("reference", toJson (P.allows g o ps))]
  return (unprove "keys" (unprove "ensures" report) |>.setObjVal! "transfer"
    (Json.mkObj [("from", "reference"), ("ok", false), ("failures", Json.arr rows.toArray)]), false)

/-- A black box's laws, as `--black-boxes` and the report print them. -/
def lawsJson (ls : List BlackBox.Law) : Lean.Json :=
  Lean.Json.arr (ls.map fun
    | .nonNull => Lean.Json.arr #["non_null"]
    | .atLeast k => Lean.Json.arr #["at_least", Lean.toJson k]
    | .atMost k => Lean.Json.arr #["at_most", Lean.toJson k]).toArray

/-- The black boxes a request calls, once each: those of the transformation, then of its conditions,
whose proof rests on them as well (#6851). -/
def boxesCalled (R : ContractCheck.Request) : List String :=
  let calls := (R.transform.map (·.root.calls)).getD [] ++
    R.posts.flatMap (·.exprs.flatMap Expr.ctors) ++ R.requires.flatMap (·.root.calls)
  (calls.filterMap fun
    | .un (.bbox n) | .bin (.bbox2 n) | .agg (.bbox n) => some n
    | _ => none).eraseDups

/-- The black boxes a request calls (`boxesCalled`) with the laws their rows declare, the one
source of what each proof may assume of them (#1484): `[{"name", "laws"}]`, the laws as in
`blackBoxJson`. -/
def blackBoxesOf (R : ContractCheck.Request) : Lean.Json :=
  let lawsOf (n : String) : List BlackBox.Law :=
    match Boxes.Ambient.boxes.scalar? n, Boxes.Ambient.boxes.aggregate? n with
    | some f, _ => f.laws
    | none, some f => f.laws
    | none, none => []
  Lean.Json.arr ((boxesCalled R).map fun (n : String) => Lean.Json.mkObj
    [("name", Lean.Json.str n), ("laws", lawsJson (lawsOf n))]).toArray

/-- A black box whose function breaks its declared law: `non_null`, and it
gives NULL. The model keeps the sample there and the compiled checker panics
(`BlackBox.Scalar.call`), so `runOn` refuses the rows (#1484). Internal, for
`--law-break-selftest`. -/
def lawBreakRow : BlackBox.Scalar where
  name := "law_break_selftest"
  sql := "law_break_selftest({0})"
  args := [.str]
  result := .int
  laws := [.nonNull]
  sample := .int 0
  eval _ := .null

/-- What a `--contract` report says of the engines' doubles, computed over a list of engines: some of
it holds of all of them at once (`Epsilon.ordersProved`), so the list decides it. -/
structure EnginePass where
  epsilon : Lean.Json
  byEngine : Lean.Json
  rowsExact : Lean.Json
  robust : Lean.Json
  margins : Lean.Json
  engines : List (String × Lean.Json)
  source : List Lean.Json

/-- The pass over `es`: sverify's own engines and the loaded one `name`, if any. -/
def EnginePass.of (es : List EngineProfile) (name : Option String) (P : Epsilon.Parsed)
    (report : ContractCheck.Report) (claimsOf : String → EngineClaims) : EnginePass :=
  let es := P.ownDivision es
  -- Per double SUM or AVG output, the plan's #85 bound (`Epsilon.lean`).
  let epsilon := (Epsilon.epsilon es P).toOption.getD (Lean.Json.mkObj [])
  -- Per engine, whether filters, keys and sorts keep the same rows under ε.
  let rowsExact := (Epsilon.rowsExactByEngine es P).toOption.getD (Lean.Json.mkObj [])
  -- Per postcondition, whether it holds on every engine's doubles (#1045).
  let robust := (EngineRobust.robust es P).toOption.getD (Lean.Json.arr #[])
  { epsilon, rowsExact, robust
    -- The same bound carried through the arithmetic, per engine.
    byEngine := (Epsilon.epsilonByEngine es P).toOption.getD (Lean.Json.mkObj [])
    -- The margin checks of threshold filters on double sums (#929).
    margins := (Epsilon.marginChecksJson es P).toOption.getD (Lean.Json.arr #[])
    -- Per engine, the plan's class, evidence and what refuses it (#1166).
    engines := (Realize.enginesJson es P rowsExact report robust epsilon claimsOf).toOption.getD []
    -- A decision on a marked value (D52, ruling 104): an error issue.
    source := (EngineRobust.sourceIssues es P name).toOption.getD [] }

/-- `a` with `b`'s entry for the engine `e`. -/
def withEntry (e : String) (a b : Lean.Json) : Lean.Json :=
  match b.getObjVal? e with
  | .ok v => a.setObjVal! e v
  | .error _ => a

/-- The margin checks `a` with those of `b` that name the engine `e`: a check both have names it
beside the others, and one `b` has alone names it alone. -/
def withMargins (e : String) (a b : Lean.Json) : Lean.Json :=
  let list (j : Lean.Json) : List Lean.Json := (j.getArr?.toOption.getD #[]).toList
  let engines (c : Lean.Json) : Lean.Json := (c.getObjVal? "engines").toOption.getD (Lean.Json.mkObj [])
  let bare (c : Lean.Json) : Lean.Json := c.setObjVal! "engines" Lean.Json.null
  let mine := (list b).filter fun c => ((engines c).getObjVal? e).toOption.isSome
  let (old, new) := mine.partition fun c => (list a).any (bare · == bare c)
  let merged := (list a).map fun c => match old.find? (bare · == bare c) with
    | some m => c.setObjVal! "engines" (withEntry e (engines c) (engines m))
    | none => c
  Lean.Json.arr (merged ++ new.map fun c =>
    c.setObjVal! "engines" (withEntry e (Lean.Json.mkObj []) (engines c))).toArray

-- `e` and `f` each join the check the report has, and the one they alone need comes after the
-- report's own and names them alone.
#guard
  let check (plan : Nat) (es : List String) : Lean.Json := Lean.Json.mkObj
    [("plan", Lean.toJson plan), ("engines", Lean.Json.mkObj (es.map (·, Lean.Json.null)))]
  let pass (e : String) : Lean.Json :=
    Lean.Json.arr #[check 1 ["duckdb", e], check 2 ["duckdb", e], check 3 ["duckdb"]]
  withMargins "f" (withMargins "e" (Lean.Json.arr #[check 1 ["duckdb"], check 3 ["duckdb"]])
      (pass "e")) (pass "f") ==
    Lean.Json.arr #[check 1 ["duckdb", "e", "f"], check 3 ["duckdb"], check 2 ["e", "f"]]

/-- The entry `v` of an engine, refused for the problem `p`, also where it is met against the
postcondition (`"realized"`). -/
def refusedBy (p v : Lean.Json) : Lean.Json :=
  let one (v : Lean.Json) : Lean.Json :=
    v.setObjVal! "class" "refused" |>.setObjVal! "problems"
      (Lean.Json.arr (((v.getObjValAs? (Array Lean.Json) "problems").toOption.getD #[]).push p))
  match v.getObjVal? "realized" with
  | .ok r => (one v).setObjVal! "realized" (one r)
  | .error _ => one v

/-- What the report `wide` says of every engine and the pass `p`, with one engine more, does not: the
postconditions that no longer hold on every engine's doubles, by index, and the issues of `p` alone. -/
def EnginePass.lost (wide p : EnginePass) : Option Lean.Json :=
  let robust (q : EnginePass) : List Bool := (q.robust.getArr?.toOption.getD #[]).toList.map fun r =>
    (r.getObjValAs? Bool "robust").toOption.getD false
  let posts := ((robust wide).zip (robust p)).zipIdx.filterMap fun ((a, b), i) =>
    if a && !b then some i else none
  let issues := p.source.filter (!wide.source.contains ·)
  if posts.isEmpty && issues.isEmpty then none
  else some (Lean.Json.mkObj [("code", "report_not_met"), ("conditions", Lean.toJson posts),
    ("exprs", Lean.toJson (issues.filterMap fun j => (j.getObjValAs? String "expr").toOption))])

/-- The engines an answer speaks for: sverify's own, and `name` where that is a loaded one. No other
loaded engine is ever among them (F409, ruling 547). -/
def speaksFor (own loaded : List EngineProfile) (name : Option String) : List EngineProfile :=
  own ++ loaded.filter fun e => name == some e.name

/-- The passes of a report: `wide`, what it says as a whole, and `entries`, each engine's own answers.
sverify's own engines are judged without the loaded ones, so a manifest changes nothing said of them
(F409). A loaded engine is judged with them and itself, and refused where the report says something
that doesn't hold on it (`EnginePass.lost`). The report as a whole speaks for sverify's engines, and for
the loaded one its request names as `"profile"`. -/
def enginePasses (own loaded : List EngineProfile) (P : Epsilon.Parsed)
    (report : ContractCheck.Report) (claimsOf : String → EngineClaims) :
    EnginePass × EnginePass :=
  let pass (name : Option String) := EnginePass.of (speaksFor own loaded name) name P report claimsOf
  let base := pass none
  let passes := loaded.map fun e => (e.name, pass (some e.name))
  let wide := ((P.R.input.getObjValAs? String "profile").toOption.bind (passes.lookup ·)).getD base
  let engines (p : EnginePass) : Lean.Json := (p.engines.lookup "engines").getD (Lean.Json.mkObj [])
  let entries := passes.foldl (init := base) fun a (e, p) =>
    let entry := match (engines p).getObjVal? e, wide.lost p with
      | .ok v, some why => Lean.Json.mkObj [(e, refusedBy why v)]
      | _, _ => engines p
    { a with
      byEngine := withEntry e a.byEngine p.byEngine
      rowsExact := withEntry e a.rowsExact p.rowsExact
      margins := withMargins e a.margins p.margins
      engines := a.engines.map fun (k, v) => (k, if k == "engines" then withEntry e v entry else v) }
  (wide, entries)

/-- Why a request that calls `boxes` is refused under the semantics of the engine `name`, or none: one is a
loaded engine's own function, which no other engine has (ruling 682 R5). `owner?` gives a function's engine. -/
def foreignCall? (owner? : String → Option String) (name : String) (boxes : List String) : Option String :=
  boxes.findSome? fun n => (owner? n).bind fun e =>
    if e == name then none else some s!"{n} is {e}'s own function, and {name} has none of that name"

/-- `--contract`: try to prove a contract request's postconditions from its
preconditions (`SubstraitLean/ContractCheck.lean` has the input format) and
print a JSON report; exit 4 when one is not proved. The request is parsed once,
and every pass reads it parsed (`Epsilon.Parsed`, #2821). -/
def contract (entries : List EngineEntry) (loaded : List LoadedEngine) (input : String)
    (owner? : String → Option String) : IO UInt32 := do
  let own := entries.map (·.rows)
  let loadedRows := loaded.map (·.rows)
  let claims := entries.map (fun e => (e.name, e.engineClaims)) ++ loaded.map fun e => (e.rows.name, e.claims)
  match (do
      let j ← Lean.Json.parse input
      let R ← ContractCheck.parse j
      -- The plan's double constants are doubles' codes (`Rel.constsDblB`), which
      -- Spark's soundness reads (ruling 277 Q2); the parser builds them by
      -- `ofFloat`, so this never fires. M4's parser lemma replaces it (#2516).
      if let some T := R.transform then
        if !T.root.constsDblB then
          throw s!"internal error: a double constant that is not a double's code: {T.root.nonDblLit}"
      let name := (j.getObjValAs? String "profile").toOption.getD "reference"
      if (own ++ loadedRows).any (·.name == name) then
        if let some why := foreignCall? owner? name (boxesCalled R) then throw why
      return (j, R, ← R.check, ← R.runPlanJson entries loaded) : Except String _) with
  | .error e => IO.eprintln s!"error: {e}"; return 1
  | .ok (j, R, report, runPlan, runRoot) =>
    let P := Epsilon.Parsed.of R
    -- The description of the inputs, each table's knowledge computed once: `R.kenv`
    -- would compute every table's again at each read (#825, #2873).
    let K := ContractCheck.Request.memoKnowledge R.knowsTable R.know
    -- The profile it was checked under (`underProfile`), and the options
    -- the transformation meets (#444).
    let depends := (Epsilon.depends P).toOption.getD Lean.Json.null
    let (wide, each) := enginePasses own loadedRows P report fun e => (claims.lookup e).getD {}
    let robust := wide.robust
    -- Its as-of joins, for an engine's writer (#1447, #3824).
    let asofs := (Epsilon.asofChecksJson P).toOption.getD (Lean.Json.arr #[])
    -- The plan an engine runs, or the gate that keeps the plan as
    -- written (#1787, `SubstraitLean/RunPlan.lean`).
    let runPlan := runPlan ++ [("assumed_check", R.assumedCheckJson K)]
    -- The checks each engine may stop on at a limit of its own, judged beside the profiles it is
    -- judged with everywhere, and the marks of the two roots, as each engine that reads them keeps
    -- them (#5230, #6141).
    let kinds := entries.map (fun e => (e.name, e.lowered.bind (·.decision.map (·.kind)))) ++
      loaded.map fun e => (e.rows.name, e.kind)
    let engines := claims.map fun (e, c) =>
      (e, speaksFor own loadedRows (some e), c.marks.isSome, fun r =>
        (kinds.lookup e).join.elim [] (·.stops R.cat K.cols K.facts (K.windows R.cat) r))
    let planSchemas := (R.transform.map Write.planSchemas).getD { lookup := fun _ _ => .null }
    let uncheckedOn := Lean.Json.mkObj [
      ("plan", match R.transform with
        | some p => if report.unchecked == Lean.Json.null then Lean.Json.null else
            Epsilon.uncheckedOnJson engines planSchemas R.cat K.cols K.facts (K.windows R.cat)
              R.caps p.writtenRoot
        | none => Lean.Json.null),
      ("run", match runRoot with
        | some s =>
          Epsilon.uncheckedOnJson engines planSchemas R.cat K.cols K.facts (K.windows R.cat)
            R.caps s
        | none => Lean.Json.null)]
    let withRun := runPlan.foldl (fun b (k, v) => b.setObjVal! k v) report.json
    let source := wide.source
    let issues := ((withRun.getObjValAs? (Array Lean.Json) "issues").toOption.getD #[]) ++
      source.toArray
    let base := withRun |>.setObjVal! "issues" (Lean.Json.arr issues)
        |>.setObjVal! "depends" depends
        |>.setObjVal! "epsilon" wide.epsilon |>.setObjVal! "epsilon_by_engine" each.byEngine
        |>.setObjVal! "rows_exact" each.rowsExact |>.setObjVal! "robust" robust
        |>.setObjVal! "unchecked_on" uncheckedOn
        |>.setObjVal! "margin_checks" each.margins
        |>.setObjVal! "asof_checks" asofs
        -- Whether each generated table lowers the plan exactly (ruling 282 Q2).
        |>.setObjVal! "exact_lowering"
          ((R.transform.map fun T => T.root.exactLoweringJson entries loaded R.cat K.cols K.facts
            (K.windows R.cat)).getD Lean.Json.null)
        |>.setObjVal! "black_boxes" (blackBoxesOf R)
    -- Per engine, the plan's branch of D77 and why it stays on (ii) (#2987, ruling 342
    -- B3), only where the request asks (`"d77_branch": true`, the census): deciding it
    -- runs the approximate analysis again per engine, which a check doesn't need.
    -- A column the native run carries: robust (ruling 478 E3) and free of issues of its own
    -- (E4).
    let carried := (R.postFree K).zipWith (fun f b => f && b)
      ((robust.getArr?.toOption.getD #[]).toList.map fun o =>
        (o.getObjValAs? Bool "robust").toOption.getD false)
    let base := if (j.getObjValAs? Bool "d77_branch").toOption.getD false then
        base.setObjVal! "d77_branch"
          ((R.transform.map fun T => T.root.d77BranchJson entries loaded R.cat K.cols K.facts
            (K.windows R.cat) K.keys R.tableKinds carried).getD Lean.Json.null)
      else base
    -- The decision `Request.exactRoute` per engine, with the columns the run carries, only
    -- where the request asks (`"exact_route": true`; ruling 478 amendment F, M5).
    let base := if (j.getObjValAs? Bool "exact_route").toOption.getD false then
        base.setObjVal! "exact_route" (R.exactRouteJson entries loaded carried)
      else base
    -- The precondition entries the plan to run reads, only where the request
    -- names the entries to try (`"rewrite_reads"`, `Report.to_sql`, #3603).
    -- `"engines"` holds each engine's entry, and what stands beside it is the whole report's.
    let engines := wide.engines.map fun (k, v) =>
      (k, if k == "engines" then (each.engines.lookup k).getD v else v)
    let base := match (j.getObjValAs? (Array Lean.Json) "rewrite_reads").toOption with
      | some ds => base.setObjVal! "run_plan_reads"
          (Lean.toJson (R.rewriteReads (ds.toList.map ContractCheck.Request.PreEntry.ofJson?)))
      | none => base
    match underProfile (own ++ loadedRows) j (engines.foldl (fun r (k, v) => r.setObjVal! k v) base)
        (report.allProved && source.isEmpty) (fun e rep =>
          profileMeaning R K report e.table e.name rep fun X =>
            if e.ownVerdict then
              Epsilon.ownIssuesJson (speaksFor own loadedRows (some e.name)) e P X rep ++
                Epsilon.assumedMovedJson R K e.table X
            else []) with
    | .error e => IO.eprintln s!"error: {e}"; return 1
    | .ok (out, proved) =>
      IO.println out.compress
      return if proved then 0 else 4

/-- `--shard`: split a plan for evaluation on shards of some of its tables
(`SubstraitLean/ShardCheck.lean`), or say why it cannot be split (exit 5). -/
def shard (input : String) : IO UInt32 := do
  match Lean.Json.parse input with
  | .error e => IO.eprintln s!"error: {e}"; return 1
  | .ok j => match ShardCheck.check j with
    | .error e => IO.eprintln e; return 5
    | .ok out => IO.println out.compress; return 0

/-- `--confirm`: whether the checker confirms a proposal for a contract
request (`SubstraitLean/Confirm.lean`, #2245). -/
def confirm (input : String) : IO UInt32 := do
  match Lean.Json.parse input >>= ContractCheck.confirmJson with
  | .error e => IO.eprintln s!"error: {e}"; return 1
  | .ok out => IO.println out.compress; return 0

/-- `mode` on the plan the input parses to, in the form `form` (`Parse.parsePlan`). -/
def onPlan (mode : Plan → IO UInt32) (form : PlanForm) (input : String) : IO UInt32 :=
  match parsePlan input form with
  | .ok plan => mode plan
  | .error e => do IO.eprintln s!"error: {e}"; return 1

/-- Where a flag goes on `--help`'s page. -/
inductive Group | check | diagnostics | serve | tables
  deriving BEq

def Group.title : Group → String
  | .check => "Checking a plan"
  | .diagnostics => "Diagnostics"
  | .serve => "Serving"
  | .tables => "Tables and coverage"

/-- A flag of `substrait-check`: what it does (`run`) and its line on the
`--help` page, side by side, so the two can't drift. -/
structure Flag (α : Type) where
  flag : String
  group : Group
  /-- What it reads, as the help page writes it: `<plan.json>`, `< report.json`. -/
  arg : String := ""
  /-- The form of the plan it reads, or none where it reads no plan. It has no default: a command
  that didn't say would read a front end's plan by the written form's rules (ruling 568). -/
  takes : Option PlanForm
  help : String
  run : α

/-- The flag and its argument, the help page's left column. -/
def Flag.usage (f : Flag α) : String :=
  if f.flag.isEmpty then f.arg else if f.arg.isEmpty then f.flag else s!"{f.flag} {f.arg}"

/-- The flag's line of help, with the form of plan it takes. -/
def Flag.helpLine (f : Flag α) : String :=
  f.help ++ match f.takes with
    | some .frontEnd => " [a front end's plan]"
    | some .written => " [a written plan]"
    | some .either => " [either form of a plan]"
    | none => ""

/-- A mode that reads a plan of the form `takes`. -/
def planMode (flag : String) (group : Group) (takes : PlanForm) (help : String)
    (mode : Plan → IO UInt32) : Flag (String → IO UInt32) :=
  { flag, group, arg := "<plan.json>", takes := some takes, help, run := onPlan mode takes }

/-- What a checker's package knows for `--manifest`: the sources its claims were proved against
(`modelAt`), and its engines' manifests as this build prints them. A package that adds an engine to
`checkerMain` leaves it out until its own build prints one (#5017). -/
structure ManifestSource where
  model : Option Manifest.Model := none
  manifests : Manifest.Build → List Manifest := fun _ => []
  /-- The engines this process has loaded from manifests (`--load-manifests`). -/
  loaded : Loaded := {}

/-- What this build says of itself. -/
def ManifestSource.build (src : ManifestSource) : Manifest.Build :=
  { model := src.model, toolchain := some Lean.toolchain, generatedProofs := generatedChecked }

/-- The manifests, as this build prints them. -/
def ManifestSource.printed (src : ManifestSource) : List Manifest := src.manifests src.build

/-- `--check-manifest`: read an engine's manifest and check it as it is when loaded
(`Manifest.load`). Prints its engine, schema and seal, or why it is refused. For its author, stderr
says at which options a route to the engine will be refused because the manifest states no rerun
(ruling 517); the answer stays the same. -/
def checkManifest (src : ManifestSource) (text : String) : IO UInt32 := do
  match Manifest.load text src.model fun _ => src.printed with
  | .ok m =>
    for (o, groups) in (m.toRows.map (·.openMemberOptions)).getD [] do
      IO.eprintln s!"note: profile.reruns: nothing says that two runs give the same at {o} \
        ({", ".intercalate groups}). A plan that reads it there is refused on {m.header.engine} under a \
        postcondition that tells equal values apart, such as -0.0 from 0.0, and runs under zeros=\"canon\"."
    IO.println (Lean.Json.mkObj [("engine", Lean.toJson m.header.engine),
      ("schema", Lean.toJson m.header.schema), ("seal", Lean.toJson (Manifest.sealOf m.contents))]).compress
    return 0
  | .error e => IO.eprintln s!"error: manifest: {e}"; return 1

/-- `--lowering-table`: each engine's templates, families, renderings and asks under its name, those of
`entries` and the loaded ones', and `floor`, the templates of a flooring division on every engine. -/
def loweringTableJson (entries : List EngineEntry) (loaded : List Manifest := []) : Lean.Json :=
  let put (j : Lean.Json) (e : String) (table families : Lean.Json) (rs : List Rendering)
      (asks : List Manifest.Ask) : Lean.Json :=
    let j := j.setObjVal! e table |>.setObjVal! s!"{e}_families" families
      |>.setObjVal! s!"{e}_renderings" (Rendering.json rs)
    if asks.isEmpty then j else j.setObjVal! s!"{e}_asks" (Lean.toJson asks)
  let own := entries.foldl (fun j e => match e.lowered with
    | none => j
    | some l => put j e.name l.tableJson (Family.json l.families l.mark)
        l.renderings (l.asks.map Manifest.Ask.of)) (Lean.Json.mkObj [("floor", LoweringExport.floorJson)])
  loaded.foldl (fun j m => match m.lowering with
    | none => j
    | some l => put j m.header.engine l.tableJson (Family.json l.families) l.renderings l.asks) own

/-- The tables' keys, which no engine from outside may have as its name (`Loaded.taken?`). -/
def takenKeys (entries : List EngineEntry) : List String :=
  readKeys ++ match loweringTableJson entries with
    | .obj kvs => kvs.toList.map (·.1)
    | _ => []

/-- `--seal-manifest`: seal a manifest written by hand (`Manifest.sealWritten`). Stderr names the
functions that only its lowering refuses (`Manifest.unrefused`), for its author. -/
def sealManifest (entries : List EngineEntry) (src : ManifestSource) (text : String) : IO UInt32 := do
  match Manifest.sealWritten src.model (entries.map (·.name)) (takenKeys entries) text with
  | .ok m =>
    unless m.unrefused.isEmpty do
      IO.eprintln s!"note: functions.refused: does not name {", ".intercalate m.unrefused}, which the \
        lowering refuses. For each one: if {m.header.engine} can't run it, add it to functions.refused, so that \
        a plan which calls it is refused with your reason. If it can, take its entry out of lowering."
    IO.println m.print.compress
    return 0
  | .error e => IO.eprintln s!"error: manifest: {e}"; return 1

/-- The modes that read an input: from the file named after the flag, or as a
`--serve` request. The default check's flag is empty. -/
def modes (entries : List EngineEntry) (src : ManifestSource := {}) :
    List (Flag (String → IO UInt32)) :=
  let es := entries.map (·.rows) ++ src.loaded.rows
  [
  planMode "" .check .frontEnd "parse the plan, check it is well-formed, and evaluate it" (check · false),
  planMode "--eval-spec" .check .frontEnd "the same, evaluated with Rel.eval (the specification)"
    (check · true),
  planMode "--rows" .check .either "the well-formedness verdict and the rows only (#825)"
    (check · false false),
  planMode "--rows-codes" .diagnostics .either
    "--rows with each double as its integer code, every bit kept; for sverify's tests only"
    (check · false false true),
  planMode "--eval-choices" .check .either "the rows with every value the ties allow, as JSON"
    evalChoices,
  planMode "--write" .check .frontEnd "the plan Rel.eval runs, as Substrait JSON" write,
  planMode "--write-sorts" .check .written "the plan with every sort key's NULL placement stated"
    writeSortsMode,
  { flag := "--write-engine", group := .check, takes := some .written, arg := "<request.json>",
    help := "the plan an engine runs: its aggregate shims written, its sorts stated",
    run := writeEngine (entries.map (fun e => (e.rows, e.lowered.bind fun l => l.decision.map (·.kind))) ++
      src.loaded.engines.map fun e => (e.rows, e.kind)) },
  planMode "--delta" .check .either "the plan an engine runs to maintain this one incrementally" delta,
  planMode "--reads" .check .either "per table, the columns the output needs (#1329), as JSON" reads,
  planMode "--asof-sites" .check .either "the as-of joins a writer writes natively (#3824), as JSON"
    asofSites,
  { flag := "--contract", group := .check, takes := some .frontEnd, arg := "<contract.json>",
    help := "prove a contract's postconditions; a JSON report, exit 4 if one fails",
    run := (contract entries src.loaded.engines · src.loaded.owner?) },
  { flag := "--confirm", group := .check, takes := some .frontEnd, arg := "<request.json>",
    help := "confirm a proposal for a contract request: a rewrite script, replayed (#2245)",
    run := confirm },
  { flag := "--shard", group := .check, takes := some .either, arg := "<request.json>",
    help := "split a plan for evaluation on shards, or say why not (exit 5)", run := shard },
  planMode "--dependencies" .check .either "the options the plan meets and the transfer check (#444)"
    fun plan => do IO.println (plan.root.dependenciesJson es).compress; return 0,
  planMode "--outcomes" .diagnostics .either "per VALUES row, the portable profile's value or error (#242)"
    (outcomes Profile.reference),
  planMode "--raises" .diagnostics .either "the first error the portable semantics raises in the plan" raises,
  planMode "--assumed" .diagnostics .either "the first assumed issue the plan runs into (#2018)"
    (assumed false),
  planMode "--may-raise" .diagnostics .either
    "the first assumed issue an engine may raise on the plan's data (ruling 417); for sverify_dev's oracles only" (assumed true),
  { flag := "--check-manifest", group := .tables, takes := none, arg := "<manifest.json>",
    help := "whether an engine's manifest loads: whole, unchanged and with claims that hold (#5011)", run := checkManifest src },
  { flag := "--seal-manifest", group := .tables, takes := none, arg := "<manifest.json>",
    help := "a manifest written by hand, sealed; its rows are at most tested (#6885)", run := sealManifest entries src },
  { flag := "--law-break-selftest", group := .diagnostics, takes := none, arg := "<text>",
    help := "call a law-breaking black box, which must be refused (internal)",
    run := fun input => do IO.println (repr (lawBreakRow.call [.str input])); return 0 }] ++
  -- The same under each engine's own profile, for probing its functions.
  entries.map fun e => planMode s!"--outcomes-{e.name}" .diagnostics .either
    s!"--outcomes under {e.name}'s own profile" (outcomes e.engine.profile)

/-- `--transfer`, on a dependency report. -/
def transfer (es : List EngineProfile) (input : String) : IO UInt32 := do
  match Lean.Json.parse input >>= transferJson es with
  | .ok out => IO.println out.compress; return 0
  | .error e => IO.eprintln s!"error: {e}"; return 1

/-- The black boxes' table (#325) as JSON, which `tests/test_black_box.py`
compares with `sverify.black_box`. A row of a `loaded` engine's names that engine (ruling 682 A). -/
def blackBoxJson (loaded : Loaded := {}) : Lean.Json :=
  let _ : Boxes.Ambient := (Loaded.catalogue? loaded.manifests).getD inferInstance
  let obj (name : String) (kvs : List (String × Lean.Json)) : Lean.Json := Lean.Json.mkObj <|
    kvs ++ ((loaded.owner? name).map fun e => ("engine", Lean.Json.str e)).toList
  let ty (t : BlackBox.Ty) : Lean.Json := t.name
  let laws := lawsJson
  Lean.Json.arr ((Boxes.Ambient.boxes.scalars.map fun f => obj f.name [
      ("name", f.name), ("kind", "scalar"), ("anchor", Lean.toJson (Write.bbAnchor f.name)),
      ("sql", f.sql), ("args", Lean.Json.arr (f.args.map ty).toArray), ("result", ty f.result),
      ("strict", Lean.toJson f.strict), ("raises", Lean.toJson (f.raises == .sometimes)),
      ("laws", laws f.laws)]) ++
    (Boxes.Ambient.boxes.aggregates.map fun f => obj f.name [
      ("name", f.name), ("kind", "aggregate"), ("anchor", Lean.toJson (Write.bbAnchor f.name)),
      ("sql", f.sql),
      ("raises", Lean.toJson (f.raises == .sometimes)),
      ("args", Lean.Json.arr #[ty f.arg]), ("result", ty f.result),
      ("empty", Write.writeValue f.empty), ("laws", laws f.laws)])).toArray

/-- The commands `--serve` answers too, over the engines the process has loaded (#5012). As commands
of a process of their own they speak of the built-in engines alone. -/
def served (entries : List EngineEntry) (src : ManifestSource) : List (String × (String → IO UInt32)) :=
  let es := entries.map (·.rows) ++ src.loaded.rows
  let table (j : Unit → Lean.Json) : String → IO UInt32 := fun _ => do
    IO.println (j ()).compress; return 0
  -- An engine without a profile has functions and no tables.
  let bare := src.loaded.manifests.filter (·.toRows.isNone)
  [("--options", table fun _ => tablesJson es (bare.map fun m => (m.header.engine, m.functions))),
   ("--realizability", table fun _ => src.loaded.manifests.foldl (fun j m => match m.toRows with
      | some e => j.setObjVal! e.name
          (e.realizabilityJson (m.theorems.map (·.sound)) (m.theorems.map (·.side)))
      | none => j) (realizabilityJson entries)),
   ("--lowering-table", table fun _ => loweringTableJson entries src.loaded.manifests),
   ("--lift-table", table fun _ => liftTable src.loaded.manifests),
   ("--black-boxes", table fun _ => blackBoxJson src.loaded),
   ("--transfer", transfer es)]

/-- Why a request is refused for an engine it names whose manifest was refused, or none. -/
def refusedEngine? (src : ManifestSource) (input : String) : Option String := do
  guard !src.loaded.refused.isEmpty
  let j ← (Lean.Json.parse input).toOption
  let one (k : String) : List String := (j.getObjValAs? String k).toOption.toList
  let names := one "engine" ++ one "profile" ++ one "from" ++ one "to" ++
    ((j.getObjValAs? (List String) "engines").toOption.getD [])
  names.findSome? fun n => (src.loaded.refused.lookup n).map fun why => s!"{n}: {why}"

/-- One request of `--serve`: the mode flag (empty for the default check)
and the input text. It is answered over the black boxes that `Loaded.boxesOf?` gives. -/
def runModes (entries : List EngineEntry) (src : ManifestSource) (flag : String) (input : String) :
    IO UInt32 := do
  let _ : Boxes.Ambient := (src.loaded.boxesOf? input).getD inferInstance
  if ["--contract", "--confirm", "--write-engine", "--transfer"].contains flag then
    if let some why := refusedEngine? src input then
      IO.eprintln s!"error: {why}"; return 1
  match (modes entries src).find? (·.flag == flag), (served entries src).lookup flag with
  | some m, _ => m.run input
  | none, some run => run input
  | none, none => IO.eprintln s!"unknown mode {flag}"; return 1

/-- `act` with stdout and stderr captured. -/
def capture (act : IO UInt32) : IO (UInt32 × ByteArray × ByteArray) := do
  let out ← IO.mkRef ({} : IO.FS.Stream.Buffer)
  let err ← IO.mkRef ({} : IO.FS.Stream.Buffer)
  let code ← IO.withStdout (IO.FS.Stream.ofBuffer out) <|
    IO.withStderr (IO.FS.Stream.ofBuffer err) act
  return (code, (← out.get).data, (← err.get).data)

/-- One request, in any mode: its answer, unless Lean panicked while
computing it. A panic (`Text.lean`: non-ASCII `UPPER`/`LOWER`/`ILIKE`, regular
expressions Rust and RE2 read differently; the black boxes) prints `PANIC` to
stderr and goes on with a placeholder, which would be printed as a result. The
request is refused instead, in every mode (`--outcomes` included), with the
panic's message (#70, R6). -/
def runOn (entries : List EngineEntry) (src : ManifestSource) (flag : String) (input : String) :
    IO UInt32 := do
  let (code, out, err) ← capture (runModes entries src flag input)
  let some errText := String.fromUTF8? err
    | IO.eprintln "error: rows not evaluated: the checker's stderr is not UTF-8"
      return 1
  if let some msg := (errText.splitOn "\n").find? (·.startsWith "PANIC") then
    IO.eprintln s!"error: rows not evaluated: {(msg.splitOn ": ").drop 1 |> ": ".intercalate}"
    return 1
  (← IO.getStdout).write out
  (← IO.getStderr).write err
  return code

partial def readExactly (h : IO.FS.Stream) (n : Nat) (acc : ByteArray := .empty) : IO ByteArray := do
  if acc.size ≥ n then return acc
  let chunk ← h.read (n - acc.size).toUSize
  if chunk.isEmpty then throw (IO.userError "unexpected end of input")
  readExactly h n (acc ++ chunk)

/-- `--load-manifests`: the input is a JSON list of manifests' texts. Prints for each, in order, its
engine with its seal or why it is refused, and gives the engines the process answers for from then on.
A text that makes Lean panic is refused alone (`runOn` would refuse the request). -/
def loadManifests (entries : List EngineEntry) (src : ManifestSource) (input : String) :
    IO (UInt32 × Loaded) := do
  let texts ← match Lean.Json.parse input >>= Lean.fromJson? (α := List String) with
    | .ok ts => pure ts
    | .error e => IO.eprintln s!"error: --load-manifests: not a list of texts: {e}"; return (1, {})
  let builtin := entries.map (·.name)
  let keys := takenKeys entries
  let answers ← texts.mapM fun text => do
    let found ← IO.mkRef (none : Option Loaded.Answer)
    let (_, _, err) ← capture do
      found.set (some (← IO.lazyPure fun _ => Loaded.answer src.model builtin keys text))
      pure 0
    let panic := (((String.fromUTF8? err).getD "").splitOn "\n").find? (·.startsWith "PANIC")
    return match panic, ← found.get with
      | none, some a => a
      | why, _ => { engine := Loaded.engineOf text
                    result := .error s!"file: the checker can't read it: {why.getD "no answer"}" }
  let (answers, loaded) := Loaded.of builtin answers
  IO.println (Lean.Json.mkObj [("manifests", Lean.Json.arr (answers.map (·.json)).toArray)]).compress
  return (0, loaded)

/-- `substrait-check --serve`: answer requests on stdin until it closes.
A request is a line `<flag> <n>` (flag `-` for the default check) and then
`n` bytes of input; the reply is a line `<exit code> <m> <k>` and then `m`
bytes of stdout and `k` bytes of stderr. Saves a process start (most of it
Lean's module initialization) per plan.

`--load-manifests` comes first, if at all: the engines it loads are the process's from then on
(`loadManifests`). -/
partial def serve (entries : List EngineEntry) (src : ManifestSource) : IO UInt32 := do
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  let mut src := src
  let mut first := true
  repeat
    let line ← stdin.getLine
    if line.isEmpty then break
    match line.trimAscii.toString.splitOn " " with
    | [flag, n] =>
      let input ← readExactly stdin n.toNat!
      let flag := if flag == "-" then "" else flag
      let now := src
      let next ← IO.mkRef src
      let run := try
          if flag == "--load-manifests" then
            if first then
              let (code, loaded) ← loadManifests entries now (String.fromUTF8! input)
              next.set { now with loaded }
              pure code
            else
              IO.eprintln "error: --load-manifests: comes once, before any other request"
              pure 1
          else runOn entries now flag (String.fromUTF8! input)
        catch e => do IO.eprintln s!"error: {e}"; pure 1
      let (code, out, err) ← capture run
      src ← next.get
      first := false
      stdout.putStr s!"{code} {out.size} {err.size}\n"
      stdout.write out
      stdout.write err
      stdout.flush
    | _ => IO.eprintln s!"bad request {line}"; return 1
  return 0

/-- A command that prints `out` and exits 0. -/
def prints (flag : String) (group : Group) (help : String) (out : Unit → String) :
    Flag (Unit → IO UInt32) :=
  { flag, group, takes := none, help, run := fun _ => do IO.print (out ()); return 0 }

-- This repository's engines: their rows, and the theorems their entries name.
#check_engine_profiles builtinEntries

-- An entry's names must be theorems, and each must state its field's claim of the entry's engine.
/-- error: polars: exactRuns: Substrait.Profile.polars is no theorem -/
#guard_msgs in
#check_engine_profiles [{ polarsEntry with exactRuns := some ``Profile.polars }]
/-- error: polars: exactRuns: Substrait.ContractCheck.keys_polars_runs_exact does not state the field's claim of this engine -/
#guard_msgs in
#check_engine_profiles [{ polarsEntry with exactRuns := some ``ContractCheck.keys_polars_runs_exact }]
/-- error: polars: exactRuns: Substrait.ContractCheck.verified_spark_runs_exact does not state the field's claim of this engine -/
#guard_msgs in
#check_engine_profiles [{ polarsEntry with exactRuns := some ``ContractCheck.verified_spark_runs_exact }]
/-- error: polars: lowered.decision: Substrait.Rel.polars_sound_divided does not state the field's claim of this engine -/
#guard_msgs in
#check_engine_profiles [{ polarsEntry with
  lowered := some { polarsLowered with
    decision := some { Lowering.polarsChoice with claimName := ``Rel.polars_sound_divided } }
  lowers := Engine.polars_lowers, guardFree := none }]

-- An entry lowers as its engine does: Polars's lowering without its kind is not Polars's.
#guard_msgs (drop info) in
#check_failure ({ polarsEntry with
  lowered := some { polarsLowered with decision := none }, lowers := Engine.polars_lowers
  guardFree := none } : EngineEntry)
-- The theorem by which Polars's writer drops guards is none for Spark's.
#guard_msgs (drop info) in
#check_failure ({ sparkEntry with guardFree := polarsEntry.guardFree } : EngineEntry)

-- `ContractCheck.liftedSemantics`, which `Request.underReference` reads, is what each entry states.
/-- error: polars: ownVerdict: true, and ContractCheck.liftedSemantics doesn't list it -/
#guard_msgs in
#check_engine_profiles [{ polarsEntry with ownVerdict := true }]
/-- error: duckdb: ownVerdict: false, and ContractCheck.liftedSemantics lists it -/
#guard_msgs in
#check_engine_profiles [{ duckdbEntry with ownVerdict := false }]
#guard ContractCheck.liftedSemantics.all fun n => builtinEntries.any (·.name == n)

/-- `--manifest ENGINE`: the engine's manifest on one line. -/
def printManifest (src : ManifestSource) (engine : String) : IO UInt32 := do
  let ms := src.printed
  match ms.find? (·.header.engine == engine) with
  | some m => IO.println m.print.compress; return 0
  | none =>
    let names := ", ".intercalate (ms.map (·.header.engine))
    IO.eprintln s!"error: --manifest: no manifest for {engine}; this checker prints: {names}"
    return 2

/-- `--derive-manifest BASE NAME`: the manifest of an engine from outside that runs on BASE. -/
def deriveManifest (entries : List EngineEntry) (src : ManifestSource) (base name : String) : IO UInt32 := do
  match Manifest.derive entries src.printed src.build (takenKeys entries) base name with
  | .ok m => IO.println m.print.compress; return 0
  | .error e => IO.eprintln s!"error: manifest: {e}"; return 1

/-- `--model`: the sverify model this checker holds and the manifest schemas it reads, which sverify
compares a manifest's header with before it passes the file on. -/
def modelLine (src : ManifestSource) : String :=
  (Lean.Json.mkObj [("model", Lean.toJson src.model),
    ("schemas", Lean.toJson [Manifest.schema])]).compress ++ "\n"

/-- The commands that take no file. -/
def commands (entries : List EngineEntry) (src : ManifestSource := {}) : List (Flag (Unit → IO UInt32)) :=
  let es := entries.map (·.rows)
  [{ flag := "--serve", group := .serve, takes := none,
     help := "answer requests for the modes above on stdin, one process for many plans",
     run := fun _ => serve entries src },
   { flag := "--transfer", group := .serve, takes := none, arg := "< report.json",
     help := "the option-wise transfer check on a dependency report (#444)",
     run := fun _ => do transfer es (← (← IO.getStdin).readToEnd) },
   prints "--version" .serve "the protocol of what the checker prints and reads" fun _ =>
     s!"substrait-check protocol {protocol}\n",
   -- Without `check_generated`, the theorems over the generated entries rest on
   -- `sorryAx` (docs/trusted-base.md).
   prints "--build" .diagnostics "whether this build checked the generated entries' proofs"
     fun _ => s!"generated proofs {if generatedChecked then "checked" else "unchecked"}\n",
   prints "--model" .tables "this checker's sverify model and the manifest schemas it reads, as JSON (#5010)"
     fun _ => modelLine src,
   { flag := "--manifest", group := .tables, takes := none, arg := "ENGINE",
     help := "everything the checker holds for an engine, sealed, as JSON (#5010)",
     run := fun _ => do IO.eprintln "error: --manifest: name an engine"; return 2 },
   { flag := "--derive-manifest", group := .tables, takes := none, arg := "BASE NAME",
     help := "the same for an engine NAME from outside that runs on BASE (#6885)",
     run := fun _ => do IO.eprintln "error: --derive-manifest: name the base and the engine"; return 2 },
   prints "--lowering-table" .tables
     "each engine's lowering templates under its name, as JSON (#241, #271)" fun _ =>
     (loweringTableJson entries).compress ++ "\n",
   prints "--family-samples" .diagnostics
     "the lowerings' own entries at samples of a parameter; for sverify's tests only (#5013)" fun _ =>
     (Lean.Json.mkObj (entries.filterMap fun e => e.lowered.map fun l =>
       (e.name, Family.samplesJson l.families l.lowering))).compress ++ "\n",
   prints "--lowering-cache" .tables "a new LoweringCache.lean from this build's coverage (#242)"
     fun _ => loweringCacheSource,
   prints "--lift-table" .tables "what each engine's SQL functions lift to, as JSON (#268, #866)"
     fun _ => (liftTable []).pretty ++ "\n",
   prints "--lift-cache" .tables "a new LiftCache.lean from this build's tables (#268)" fun _ =>
     Lift.cacheSource,
   prints "--black-boxes" .tables "the black boxes and their laws, as JSON (#325)" fun _ =>
     (blackBoxJson {}).compress ++ "\n",
   prints "--rules" .tables "the rewrite rules and the gate's defaults, as JSON (#1787)" fun _ =>
     ContractCheck.rulesJson.compress ++ "\n",
   prints "--functions" .tables "the function tables, as JSON (#544)" fun _ =>
     Functions.tableJson.compress ++ "\n",
   prints "--issues" .tables "the issue kinds: constructor, text and rule id, as JSON (#3381)"
     fun _ => (Lean.Json.arr (Issue.all.map fun i => Lean.Json.mkObj [("ctor", Lean.toJson i.ctor),
       ("name", Lean.toJson i.name), ("rule", Lean.toJson i.rule)]).toArray).compress ++ "\n",
   prints "--options" .tables "the options, profiles' choices and observations, as JSON (#444)"
     fun _ => (tablesJson es).compress ++ "\n",
   prints "--realizability" .tables "per engine, the portable profile's obligations, as JSON (#444)"
     fun _ => (realizabilityJson entries).compress ++ "\n",
   prints "--profile-diff" .tables "where Substrait's choices and the portable profile's differ (#444)"
     fun _ => substraitDiffJson.compress ++ "\n"] ++
  -- How each engine's constructs are lowered, where its entry says.
  entries.filterMap fun e => e.lowered.bind fun (l : LoweredEntry) => if l.coverage.isEmpty then none else some <|
    prints s!"--lowering-coverage-{e.name}" .tables
      s!"how each construct is lowered to {e.name} (#241, #271), one per line" fun _ =>
      String.join ((l.coverage.map fun ((c, how, _) : String × String × Nat) => s!"{c}\t{Rendering.label l.renderings c how}") ++
        Rendering.exceptionLines l.renderings |>.map (· ++ "\n"))

/-- `--help`'s page, from the flags' own lines. -/
def helpPage (modes : List (Flag (String → IO UInt32))) (cmds : List (Flag (Unit → IO UInt32))) :
    String :=
  let rows := modes.map (fun f => (f.group, f.usage, f.helpLine)) ++
    cmds.map (fun f => (f.group, f.usage, f.helpLine))
  let width := rows.foldl (fun n (_, u, _) => max n u.length) "-h, --help".length
  let line := fun (u h : String) => s!"  {u.pushn ' ' (width - u.length)}  {h}"
  let group := fun (g : Group) =>
    s!"{g.title}:\n" ++ "\n".intercalate ((rows.filter (·.1 == g)).map fun (_, u, h) => line u h)
  "substrait-check: Sverify's Lean checker. It parses a Substrait JSON plan, checks\n" ++
  "it and evaluates it under the portable semantics, and answers sverify's requests.\n\n" ++
  "usage: substrait-check [MODE] <plan.json>\n" ++
  "       substrait-check COMMAND\n\n" ++
  "\n\n".intercalate ([Group.check, .diagnostics, .serve, .tables].map group) ++ "\n\n" ++
  line "-h, --help" "print this page" ++ "\n\n" ++
  "Example:\n  substrait-check --rows tests/fixtures/filter_project.json\n\n" ++
  "Exit codes: 0 ok, 1 parse error or unsupported plan, 2 ill-formed plan or usage error,\n" ++
  "3 not incrementally maintainable, 4 some postcondition not proved, 5 no split into shards.\n"

/-- A usage error: `msg` and a pointer to `--help` on stderr, exit 2. -/
def usageError (msg : String) : IO UInt32 := do
  IO.eprintln s!"substrait-check: {msg}\nRun substrait-check --help for the flags."
  return 2

/-- The checker over the engines `entries`: `substrait-check`'s `main` with
`builtinEntries`, or a package's own checker with its engine added. -/
def checkerMain (entries : List EngineEntry) (args : List String) (src : ManifestSource := {}) :
    IO UInt32 := do
  let ms := modes entries src
  let cs := commands entries src
  -- A mode on the file `path`, or one line naming it when it can't be read.
  let onFile := fun (flag path : String) => do
    match ← (IO.FS.readFile path).toBaseIO with
    | .ok input => runOn entries src flag input
    | .error e =>
      IO.eprintln s!"substrait-check: cannot read {path}: {(toString e).splitOn "\n" |>.headD ""}"
      return 2
  match args with
  | [] => IO.eprint (helpPage ms cs); return 2
  | ["--help"] | ["-h"] => IO.print (helpPage ms cs); return 0
  | ["--manifest", engine] => printManifest src engine
  | ["--derive-manifest", base, name] => deriveManifest entries src base name
  | [arg] =>
    if let some c := cs.find? (·.flag == arg) then return ← c.run ()
    if let some m := ms.find? (·.flag == arg) then
      return ← usageError s!"{arg} needs a file: {m.usage}"
    if arg.startsWith "-" then return ← usageError s!"unknown option {arg}"
    onFile "" arg
  | [flag, path] =>
    if ms.any (·.flag == flag) then return ← onFile flag path
    if cs.any (·.flag == flag) then return ← usageError s!"{flag} takes no file"
    usageError s!"unknown option {flag}"
  | _ => usageError s!"too many arguments: {" ".intercalate args}"

end Substrait.Checker
