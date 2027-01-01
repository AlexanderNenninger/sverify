# #4928 engine manifests: the schema, version 1

Design note of the theory advisor, 2026-12-22, amended on 2026-12-23 (last
section, which wins where the two differ). Final for #5009. It rests on
rulings F494 and U-2026-12-22-manifest-decisions. It names the plugin record
`ProfilePlugin`, as it was read; #5004 renames it `EnginePlugin`.

Every point that was the maintainer's is decided and marked DECIDED below;
the rest is the advisor's design and waits on no one. The note fixes what the
schema must hold and why. Left to the PRs, by design: the key names inside a
section and the canonical form's details (#5010), the decision kinds' names
(#5015), the sealing command's name (#5017). The key names follow the Lean
structures and the existing printers, and the PR that adds the printer and
reader (#5010) settles them.

Read at origin/main db5300787: `tablesJson`
(`SubstraitLean/EngineTables.lean:124`), `profileRowsJson`
(`engines/Sverify/Engines/Tables.lean:360`), `LoweringExport.lean` (the
header, `Rendering`, `tableJson`), `realizabilityJson`
(`SubstraitLean/Obligations.lean:407`), `EngineEntry`, `EngineProfile`,
`ObsRow`, `ProfileTable`; the lift rows from a research report
(`liftTableJson`, `LiftSection.lean`), not read by the advisor. Not
read: `Choice.json`, `Obs.sparseJson`, `exprJson`, `RerunTable`,
`ShimCost`.

## What a manifest is

One JSON file for one engine: everything the checker needs to answer for
that engine, and every claim the engine's package makes, each with its
evidence. The checker is its only reader. Python reads the header.

## Encoding rule

A manifest section is the Lean structure, field for field: one key per
field, enumerations by the names the printers already use. It is not the
derived view `--options` prints.

- Why: `profileRowsJson` joins the table with the observation rows and
  loses a row's class (`refines` with a shim prints as `"shim"`), and
  `sameLibm`, `elemUlps`, `reruns`, `ProfileTable.facts` and `shimText` are
  printed nowhere. A derived view cannot be read back.
- `--options`, `--realizability`, `--lowering-table` and `--lift-table`
  stay as they are and are computed from the loaded manifests. Their
  output for the built-in engines does not change.
- Acceptance (#5010): for each built-in engine, print, read, compare
  equal as Lean values; and the four views unchanged byte for byte.

## Sections

### `header`

| Key | Holds | Checked |
|---|---|---|
| `schema` | the manifest schema's version, an integer | by Python at load and by the checker: another version is refused, naming both |
| `engine` | the engine's name | equals the record's `engine` |
| `versions` | the engine versions the facts were probed at (`table.version :: alsoProbed`) | against the run's engine version, as today (D70) |
| `model` | the sverify model the claims were produced against (below) | a `proved` row under another model is refused, naming both |
| `toolchain` | the Lean toolchain of the build that printed it, or null | recorded |
| `generated_proofs` | whether that build checked the generated entries (`--build`) | false caps evidence at `tested` |
| `axioms` | the axioms the listed theorems rest on | anything outside `trustedAxioms`, the three standard ones and `FloatCode.exp_fin`, caps evidence at `tested` |
| `source` | the plugin's source commit the build ran on, and whether its tree was clean; null for a manifest written by hand | recorded; part of the seal |
| `seal` | the seal (below) | recomputed at load; a report cites it |

The model's identity: the point the lane was asked to bring back, answered
here.

- It is a hash over the Lean sources of substrait-lean that a plugin's
  theorems can depend on, taken as `checker_sources%` takes the blob ids
  today (`SubstraitCheck.lean:39`), restricted to substrait-lean's own
  packages. Both sides compute it the same way: the bundled checker for
  itself, a plugin's build for the substrait-lean it requires.
- Messages name the sverify version beside the hash, since a person reads
  the version.
- It is strict on purpose: any change to those sources changes it. A
  manifest with proved rows is printed again for each sverify release. A
  manifest with no proved row of its own is not tied to the model, only to
  `schema`.
- The same hash closes the gap for a checker named by `$SVERIFY_CHECKER`:
  it states its sources and sverify warns where they are not its own.

### `table`

`ProfileTable`: `name`, `choices` (group or null, option, choice), `facts`
(option, fact ids), `version`.

- An option the table does not state is unstated. The checker refuses a
  plan that reads it under this engine, with a refusal that names the
  option. It never falls back to the core's or the portable profile's
  choice.
- An option, group or behaviour the checker does not know is refused at
  load, by name.

### `rows`

`ObsTable`: per group and option, the `ObsRow` with every field: `cls`,
`q`, `shim`, `shimText`, `evidence`, `rerun`, `rerunEvidence`, `engine`,
`precondition`, `note`.

- Evidence is `proved` (a theorem, fact ids), `tested` or `probed` (fact
  ids, the issue that tracks its proof), or none. It stays per row. There
  is no kind field for the manifest as a whole.
- A `proved` row's theorem is in the manifest's own `theorems`, or in the
  list the checker ships (its own theorems and `floatBoundsTheorems`).

### `profile`

The rest of `EngineProfile`: `shims` (name, cost), `executes`, `missing`
(function, fact ids), `sameLibm`, `recheckRoute`, `elemUlps`, `reruns`;
and `unmodelled`, which the checker recomputes and compares, since a build
proves it today (`EngineEntry.modelled`).

### `lowering`

Per function of the model, one of:

| Form | Holds | From |
|---|---|---|
| native | nothing beside the flags | `UnEntry.native` |
| template | the template as `exprJson` writes it | `tableJson` |
| cases, for a function with a parameter | per case the values it holds for and a form of this table, whose template may have holes (the amendment on #5013) | `Family` |
| rendering | the writer hook's name, its facts and its test | `Rendering` (ruling 314 R3) |
| refused | the reason and what tracks it | `missing`, `Dialect.refusals`, `ProfilePlugin.refuses` |

with the flags the checker's per-plan fields read: `exact`, `onDbl`,
whether the template is the native call.

- A rendering is the form for a shim a template cannot hold: Python writes
  it, the manifest names the hook, and a test ties the two (Amendment B1).
  The structure exists; the manifest carries it.
- DECIDED by the maintainer on 2026-12-22: the rendering is the escape
  hatch for a function the hole-and-range form cannot express. The manifest marks it as written by the plugin's Python writer,
  and such a function is not checked from the manifest alone: its evidence
  is the rendering's facts and test, never a row's theorem.
- A function with no entry is unstated: a plan that calls it is refused on
  this engine.
- `decisions`: the names of the decision kinds the engine selects
  (#5015), empty where it selects none.

### `lift`

For an engine with a SQL dialect: per semantics (the engine's own, and the
portable reading), the rows `liftTableJson` prints (construct, argument and
result types, template or aggregate or refusal), each with its evidence,
which the rows lack today.

- `own` and `portable` are a table each, of scalar and aggregate rows.
  `--lift-table` names them after the engine: `duckdb`, `duckdb-portable`.
- A row's evidence is the name of its generated entry, whose type holds the
  proof. A manifest with `generated_proofs: false` gives it as tested.
- `refines` names the theorem that a portable row gives the engine's value
  wherever it gives one.
- `ownVerdict`: whether a verdict under the engine's own semantics stands
  for the engine's own run (ruling 375). The engine states it, since no
  table decides it (ruling 451): Spark has a table for its own meaning and no
  such run. The reader refuses it where a row of `own` is neither proved nor
  refused. `ContractCheck.liftedSemantics` is the engines that state it.

### `functions`

Which functions the engine runs that not every engine runs, as scalar,
aggregate and window functions, and the raising guards it runs, by the
start of their message. Python reads them through `_checker.engine_entry`.

DECIDED by the maintainer on 2026-12-22: an engine with no profile ships a
small manifest for this. Such a manifest has `header`, `functions` and the
`refused` entries of `lowering`, and leaves out `table`, `rows`, `profile`,
`lift`, `settings` and `theorems`. The checker gives its engine the
verdict an engine without a profile gets today (`"profile": false`).

### `settings`

The engine settings the facts hold under: name, expected values, refuse or
warn, what it affects, the options it changes. Python reads them through
`_checker.engine_entry`.

### `theorems`

`sound` and `side` (today `EngineEntry.soundName`, `sideName`), the
guard-free and marks theorems (#3574), and every theorem a row or entry
names. Empty for a manifest with no proof of its own.

## The seal

DECIDED by the maintainer on 2026-12-22 (relayed by the coordinator, for
#5009): the Lean build seals the manifest it prints, and the checker
refuses at load a manifest whose seal does not match.

- The seal is a SHA-256 over the manifest's contents in a canonical form
  (keys sorted, no insignificant whitespace, the `seal` key left out)
  together with the build's identity: `toolchain`, `model`, `source`,
  `generated_proofs`. Those four are header fields, so the seal covers them
  as contents; they are named here because the refusal names them.
- At load the checker recomputes it. On a mismatch it refuses the manifest
  and names what differs: a build-identity field it can check against
  itself (`model`, and `schema`), or the hash.
- A manifest written by hand has no build to seal it. A command of sverify
  seals it (`source` null, `toolchain` null), and refuses to seal one with
  a `proved` row whose theorem is outside the list the checker ships. So a
  hand edit that turns `tested` into `proved` cannot be resealed by that
  route, and an unsealed edit is refused at load.
- The aim: nothing enters by accident. A hand edit, a half-merged file, a
  truncated file, sections from two builds, or a manifest left over from
  another model or toolchain is refused, by name.
- It is no signature. The hash has no key: whoever can write the file can
  recompute it. A deliberate forger is out of its scope; signing comes
  after 1.0 with #5025 (proof receipts).

## Load

1. Python refuses a file it cannot read, and one whose engine, as the
   checker's answer names it, is not the record's. It parses no header.
2. The checker reads every installed manifest when its `--serve` process
   starts, before the first request. For each: decode, compare `schema`, recompute the
   seal, compare `model`, run `rowsWf`, `leCore`, `consistent`, `evidenced`,
   `elemBounded`, recompute `unmodelled`, check every theorem name.
3. A manifest that fails is refused whole, by name, with the check that
   failed. The other engines keep working, as an entry point that fails to
   load does today.

## Two manifests naming one engine

DECIDED by the maintainer on 2026-12-22 (relayed by the coordinator): an error, not a replacement. Both are refused, by name, and
any use of that engine's name raises `PluginConflictError`, as two records
for one engine do today (`profiles.py`, `_Registry`). A package from
outside cannot replace a tier-1 engine's manifest: F409 says a plugin's
declarations constrain only its own engine.

## Proved rows of an installed plugin

DECIDED by the maintainer on 2026-12-22 (relayed by the coordinator): in
1.0 a report names, per engine, the manifest's package and seal beside
the evidence, and proved rows are accepted with that. A policy that accepts
proved rows only from named publishers is after 1.0.

## The trusted link

For an engine from a manifest, the checker computes from loaded data what
a compiled `Lowering p` and `EngineEntry` give today. Three things are
trusted where one term was type-checked:

- that the file is what the build printed. The seal backs this against
  accidents and not against forgery; the package's build provenance and a
  rebuild that reproduces the seal back it further;
- that the printer and the reader are inverse (backed by the round trip of
  #5010, a test, not a theorem);
- that the model the proofs are about is this checker's (backed by
  `model`).

`docs/trusted-base.md` gains a row for each, and says of the seal:

- what it covers: that the file read is, byte for byte in canonical form,
  the file a build with the stated toolchain, model, source commit and
  generated-proofs setting printed, or the file sverify's own command
  sealed with no proof of its own in it;
- what it does not cover: that such a build ran, that its proofs were
  checked, that the source commit is what the package's author published,
  or that nobody recomputed the hash on purpose. Those rest on the
  publisher, as a plugin's checker binary does today, until #5025. A theorem that the reader
inverts the printer would remove the second; it is not planned for 1.0.

## Not in v1

- A shim binary, decision code in a manifest, `.olean` files.
- A template language beyond a hole of the form `p + c` or `c - p` (the
  amendment on #5013). A rendering takes that place.
- A publisher policy.

## After 1.0, by the maintainer's answer of 2026-12-22

- Marking in a report which constructs of a lifted query came from
  generated rows and which from hand rules.
- The publisher policy.

## Amendment, 2026-12-23: answers on #5010's printed format

On the printed format that #5010 proposes. Read on origin/main
b0d0b1db5: `EngineProfile`, `EngineEntry`, `Digest.sha256`. Nothing run.

- `recheckRoute` is gone from `EngineProfile` and has no key. `exactRuns`
  is new and is printed as `profile.exact_runs`.
- The schema number: a build prints `schema: 0` until the format has every
  section of this note and no `lowering_pending`; the PR that completes it
  prints 1. A version names one format. A checker that loads manifests
  before that loads a version-0 manifest only for its own built-in engines.
- `functions` and `settings` are stated in Lean from #5012 on, each as a
  structure of its own that `EngineEntry` holds, so that the small manifest
  of an engine with no profile decodes without an entry. Python adds
  nothing to a manifest after the build: the build seals what it prints.
- A refused lowering entry may have `reason: null` in version 0. In
  version 1 it has a reason. `missing`'s facts stay in `profile.missing`;
  the reader checks the relation between the two (the lane states it).
- `exact_runs: true` grants, so version 1 holds no bare true: it carries a
  theorem's name checked against `theorems`, or the reader refuses it, and
  the sealing command refuses it in a hand-written manifest.
- Open for the freeze, not ruled: `same_libm: true` grants a bit-exact
  bound and the structure holds no fact id for it.
- Keys are always present inside a section; a whole section may be absent
  (the small manifest), and absence is the stated absence, never a default.
- `rows` and `reruns` are not both a source of one fact: print the rows as
  stated, or guard that `withReruns` is idempotent on the built-in engines.
- The seal is over the parsed value in canonical form (keys in Lean's
  `String` order, no whitespace, integers only, fractions as strings),
  never over the file's bytes. The checker's writer is the definition.

## Amendment, 2026-12-23: the key names, and functions with a parameter (#5010, #5013)

- The keys below the header are the Lean fields' own names (`exactRuns`,
  `sameLibm`, `shimText`), since the encoding is derived from the types. A
  renamed field is a change of format, and a test pins the key set.
- A function with a parameter of infinitely many values is a family of
  cases (`Family`). A case holds for a range with inclusive ends, open
  above or not, for no value given, or for every value. The cases of a
  family share no value, and a value in no case is refused.
- A hole is `p + c` or `c - p` for the parameter `p` and an integer
  constant `c`. It stands for an integer literal or a function's integer
  parameter, and never in a text or a name. Where a natural number is
  needed the hole is one over its whole case. The reader checks both.
  Anything past this form is a rendering.
- `substring` on Polars has a hole for its length. A decimal cast has one
  case for each scale from 0 to 38, so no power of ten needs a hole.
- Lean proves for each built-in engine that a case, filled in, is the entry
  its lowering uses (`Lowering.polars_families`).
- A function in `profile.missing` is refused in the lowering, with a reason
  that names its facts, and the reader refuses a file that says otherwise.

## Amendment, 2026-12-24: what a file sealed by hand can't state (#3574, #5014)

- `profile.exactRuns` holds the name of the theorem that covers the engine's exact
  run, or null, in place of a bare true. The build checks the name for the entries it
  prints.
- A manifest sealed by hand can state neither `exactRuns` nor `lift.ownVerdict`: each
  rests on a theorem, and only a build can check one.

## Amendment, 2026-12-24: `lowering.decisions` (#5015)

- `lowering.decisions` lists the exactness kinds the engine selects, each with its name
  (`kind`) and the theorem that the engine meets the kind's claim (`claim`). At most one,
  until a theorem composes two.
- The claim is what the entries' `exact` flags can't show. For `decimal_avg_divided_first`
  it is that the decimal product is the reference's within 2¹²⁶ - 1 and at `NULL`. A build
  checks that the named theorem states it.
- The reader refuses a kind it does not know and a kind whose needs the lowering's own
  entries don't meet. Until the amendment of 2026-12-27 it also refused any decision in a
  manifest the checker doesn't print itself.

## Amendment, 2026-12-24: the checks at load (#5011)

- A refusal is `<key>: <reason>`: the place in the file, and the first problem found. The
  order is the JSON, the schema, the keys, the seal, the model, the sections, then the claims.
- The model binds a manifest that names a theorem: it must state the checker's own. One that
  names none loads whatever build printed it.
- `theorems` holds `guardFree`, `marks` and `cited` beside `sound` and `side`. `cited` lists every
  theorem the manifest names. A name must be in it or among those sverify's own manifests
  name. A manifest without proofs has no `theorems` section.
- An option the table leaves out refuses a plan that reads it, on that engine, with the
  problem `option_unstated`. It is not refused at load.

## Amendment, 2026-12-24: `--load-manifests` (#5012)

- `--serve` takes the installed manifests in one request, once and before any other: a JSON
  list of the files' texts. The answer has one entry for each, in order, `{engine, seal}` or
  `{engine, refused}`, with exit 0 also where all are refused.
- Two texts for one engine are both refused. A text for an engine of sverify's own is
  refused, and the built-in engine stays. A text over 4 MB is refused before it is parsed.
- A refused engine is missing from every answer, and a request that names it is refused with
  the same reason.
- A loaded engine has tables and no Lean model. `exact_lowering`, `exact_route` and `d77_branch` are read
  from its manifest's `lowering` and rows (#5020): a yes is the yes of the entry the manifest was printed
  from (`Request.exactRoute_of_printed`, `LoweringTable.exactOnV_of`). A function that the manifest refuses or
  doesn't state is a no. A plan that only a kind in `decisions` accepts is a yes where the manifest's proofs count
  (the amendment of 2026-12-27 on #5482). Without a `lowering` section every answer is no. The `reasons` and `native_lost` beside the
  branch explain it and aren't among the answers: a loaded engine may get fewer reasons than its compiled entry.
- Its proved rows count as tested, and its theorems grant nothing, where its build did not check
  the generated proofs, or they rest on an axiom outside sverify's trusted base
  (`trustedAxioms`). While the schema is 0 that holds of every manifest from outside, since the
  header lists the axioms of the soundness theorem alone. The load answer says so with
  `"preview": "schema 0"`. This replaces the line of 2026-12-23 that a version-0 manifest is
  loaded only for the checker's own engines.
- `--options`, `--realizability`, `--lowering-table`, `--lift-table` and `--transfer` are answered in
  `--serve` too, over the loaded engines. As commands they speak of sverify's own.
- An engine's name is lower-case letters, digits and `_`, from a letter on. A name the served
  tables use for a key of their own (`floor`, `group`, `polars_families`, any name ending in
  `_families`, `_renderings` or `_asks`) is refused.
- A report's answers speak for sverify's engines, and for a loaded engine as well where the
  request's profile is that engine. No loaded engine changes what is said of the others (ruling
  547). Each loaded engine is judged with sverify's and itself. Where the report says something
  that doesn't hold on it (a postcondition on every engine's doubles, a decision on a marked
  value), it is refused that plan, with the problem `report_not_met`.

## Amendment, 2026-12-24: Python's side of the load (#5012)

- An engine from outside is usable in a Python process once the load's answer holds
  its seal. No cached answer stands in for the load, and a report prints that seal,
  never the one the file states.
- Python starts a new process when the installed files change, so the checker takes
  no manifest back.
- An answer of the checker depends on the manifests it loaded, so Python's memos and
  its cache on disk are keyed on the files' contents too. The stated seal is no key:
  a hand edit leaves it as it was.
- A file that ends the process is refused: Python tries each alone, once. A file that
  is another engine's than its record says is refused and not left loaded.
- That the checker keeps its own entry where a file names a built-in engine doesn't
  lift the registry's rule: two records of one engine block its name
  (`PluginConflictError`), also where one is sverify's own.
- Python warns at the first use of an engine whose answer has `"preview"`.

## Amendment, 2026-12-25: schema 1 (#5649)

- The schema is 1. The answer to `--load-manifests` has no `preview`. A file of schema 0 is refused with
  both versions named, and is printed again.
- `header.axioms` covers every theorem the manifest names, computed by the build (`with_axioms%`), or is
  null where the build did not say. For a theorem of `float-bounds`, which the checker's build doesn't
  see, it takes `floatBoundsAxioms`, and `float-bounds`'s own build checks that list.
- The proofs of a manifest from outside count where its build checked the generated proofs and `axioms`
  lies within `trustedAxioms`. Otherwise they count as tests, and its theorems grant nothing.
- A name that is neither in `theorems.cited` nor one of sverify's refuses the file.
- `functions` is there in every manifest: `extra` and `window` (names in a plan), `guards` (the start of a
  message) and `refused` (name, reason). Sverify's Python checks the names.
- `settings` goes with the profile: `name`, `expected`, `action`, `affects`, `options`.
- `profile.context` is `{"perStatement": <fact>}`, `{"refused": <fact>}` or null. With null, a plan that
  reads the clock is refused on the engine.
- `profile.sameLibm` names the facts that say so, or is null.
- `header.version_range` is null, or the lowest version the profile holds at and the first above it. It
  holds every probed version.
- `lowering.asks` lists what a rendering asks of an engine's function: function, option, behaviour. The
  function is one the lowering runs, and reads the option.
- Every refused entry of the lowering has a reason.
- `lift.ownVerdict: true` is refused in a manifest that the checker doesn't print itself.
- `lowering` is there only where the build has the proof that the engine lowers by it: the entry's `lowers`
  field, which is `Engine.LowersAs`. An engine that runs on another takes over its lowering with
  `EngineEntry.runsOn`, which asks for the proof that the two lower alike. An entry without a lowering prints a
  manifest without the section, and a manifest has a table or a lowering.
- `profile.exactKeys` names the theorem that covers the keys of an exact run, or is null. It is cited and
  checked as `exactRuns` is, and refused where `exactRuns` is null.
- `--options` gives as `exact_runs` the names of both theorems, `posts` and `keys`, or null, and gives the functions, settings, clock and version range of every engine, a loaded one's too.
- Left out: the words of a route's line (`translation`), `floor_division`, `refuse_plan`, which is code, and
  `built_for`, which speaks of the Python package. A publisher's policy, signing (#5025) and a theorem that
  the reader inverts the printer are left out too.
- Left out too: the pairs of a window function and a kind of frame that a plugin refuses in
  `EnginePlugin.refuses` ([#5669](https://github.com/AlexanderNenninger/sverify/issues/5669)). `functions.refused`
  holds plain names, so the pairs stay in Python's record.

## Amendment, 2026-12-25: a cited theorem is about its engine (#5020)

- `theorems.guardFree` and `theorems.marks` name theorems whose claim of the engine the entry holds a proof of
  (`Engine.GuardFree`, `Profile.MarksUnchecked`). For `profile.exactRuns`, `profile.exactKeys` and a
  decision's theorem, the build compares the theorem's statement with the claim (`EngineEntry.checkClaims`).
- A build can't print a manifest without that check: `with_axioms%` takes the entries and makes their manifests.
- Two things are taken as written: that the functions `marks` speaks of are those the writer writes, and that the
  file came from such a build (#5025).

## Amendment, 2026-12-27: a loaded engine's theorems are passed on (#5020, ruling 584)

- A loaded engine's `guard_free_theorem` and `marks_theorem` are its manifest's `theorems.guardFree` and
  `theorems.marks`, so its runs may leave out the checks that a compiled engine's may. `unchecked_on` lists it
  where its manifest names a marks theorem. A manifest whose proofs don't count (`Manifest.capped`) names neither.
- `guard_free_theorem` is passed on also where `lowering.decisions` selects a kind. A run leaves out its guards only
  where `exact_lowering` is a yes, and the theorem speaks of the plan that runs: the checker writes the kind's rewrite.
- A manifest that names `theorems.guardFree` and has no `lowering` is refused: the theorem is about the lowering.
- The package says that its code can leave the checks out: `Profile.guard_free_theorem` names the theorem of the
  writer without guards, and a runner that takes marks declares the keyword `unchecked`. Without them a run keeps
  every check.
- The functions that rest on a named exception of the writer (`renderings`) are named for a loaded engine too. Since
  #6363 they lower no plan's evidence.

## Amendment, 2026-12-27: a loaded engine may select a kind (#5482, ruling 585)

- A manifest from outside may have `lowering.decisions`. The reader still refuses two kinds, an unknown one and one
  whose needs the entries don't meet. It also refuses one whose functions `functions.extra` doesn't list: for
  `decimal_avg_divided_first`, `sverify_decimal_avg`.
- The checker applies the kind's rewrite, so the plan `--write-engine` writes for the engine holds
  `sverify_decimal_avg(SUM, COUNT)` for each decimal `AVG`. That needs no trust, since the rewrite gives the same rows
  for every engine (`ExactKind.same`), so it doesn't depend on whether the manifest's proofs count.
- A yes that only the kind gives rests on its claim, so it counts where the manifest's theorems do
  (`Manifest.granted`, which `Manifest.capped` reads too). Elsewhere the engine runs the same plan with its guards.
- `--lowering-table` has a row for the function, with `"written": true` and its template. The template is an expression
  of the model, and the engine's writer renders each call in it by the engine's own entry. A writer without a form of
  it raises `WriterUnsupported`: sverify's SQL writers do.
- `lowering.decisions` keeps its shape, and `PLUGIN_API` stays 20.

## Amendment, 2027-01-01: schema 2 (#6904, ruling 688)

- The schema is 2. A file of schema 1 is refused with both versions named, and is printed or sealed again.
- A row of `functions.refused` is an object: `name`, `reason`, `ids` (facts) and `issue` (sverify's). Every
  key is there, null where nothing is given. With neither `ids` nor `issue` the function is refused for good.
- `functions.refused` names every function that the engine refuses, and the rows of `table` may refuse more.
  `lowering` states what is proved of a function. An engine may run one that its lowering refuses:
  Polars runs `%` of doubles and `LIKE`. `sverify manifest seal` names the functions that only the lowering
  refuses, and seals the file. Its author adds each one to `functions.refused` if the engine can't run it, or
  takes its entry out of `lowering` if it can. A function in `functions.extra` isn't named. This replaces what the sections above say of a refused entry of `lowering` in
  an engine without a profile.
- `black_boxes` is a new section, absent in an engine without functions of its own: `scalars` and
  `aggregates`. A scalar row has `name`, `sql`, `args`, `result`, `strict`, `raises` (`never` or `sometimes`),
  `laws`, `sample` and `evidence`. An aggregate has `arg` in place of `args`, `empty`, and no `strict`. The
  evidence shows that the row is a function of its arguments (ruling 682).
- The checker reads the rows as black boxes beside its own (`Manifest.BlackBoxes.read`). It refuses a
  manifest with a row that it can't use, and names the function and the key:
  - `name` is the engine's name, an underscore and the function (`mydb_soundex`). It isn't the name of a
    function that sverify knows, and `functions` doesn't list it.
  - `args` has one or two types. A type is `int`, `double`, `str`, `bool`, `date`, `timestamp`, `ints`,
    `doubles` or `strs`. An argument may be `any` or `atom` too.
  - `sql` has each argument as `{0}` or `{1}`, or is empty if the call can't be written from the arguments.
  - `laws` are `["non_null"]`, `["at_least", k]` and `["at_most", k]`. A bound needs a result that is a number,
    a date or a timestamp. `sample` is a value of the result's type that keeps the laws.
  - A bound, `sample` and `empty` are written alike. A `double` is a whole number or a fraction as a string,
    such as `"1/2"`, and means the nearest double. A `date` counts days since 1970-01-01, and a `timestamp`
    microseconds since 1970-01-01 00:00.
  - `evidence` is `tested` or `probed` and names facts. No theorem is about a function that sverify has no
    definition of.
- A verdict holds for every function that fits the row, and the checker computes none. Under another engine's
  semantics a plan that calls the function is refused. Two manifests that state one name are both refused.
