# Engine profiles

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

Sverify proves a plan under the portable profile, and an engine runs the plan. This note sums up how the two relate: the design, and what the Lean theorems prove today. The evidence for each engine is in [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines). [Core, profiles and engines](core-and-profiles.md) describes the layers: the core, its profiles and the engines that run them. [Which plans run on an engine](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#which-plans-run-on-an-engine) gives the classes of an engine's functions and which plans each engine runs.


# Portable profile

[verify](../reference/verify.md#sverify.verify) proves facts about `Rel.eval`, the core evaluated under the portable profile ([Terminology](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology)). The portable profile models no engine, DuckDB included. [The portable semantics](../semantics/portable-semantics.md) holds its principles, its decided defaults and every row of its behaviour, with its status on [main](../reference/cli.main.md#sverify.cli.main).

An engine runs a plan correctly when, on every input, it gives a result the portable semantics allows or raises only where the portable semantics may raise ([engine correctness](../semantics/portable-semantics.md#allowed-results)). Resource errors, such as running out of memory, are excluded. Today the Lean theorems prove partial correctness: the engine gives `Rel.eval`'s rows or an error (`Rel.duckdb_shim_sound`, below). For a plan proved to never raise, the two agree (`Rel.duckdb_sound`).

The portable semantics also makes a size hypothesis. Integers have their declared widths, and so do lengths, positions and ranks. The portable semantics assumes the bounds of [Overrides](../semantics/portable-semantics.md#overrides) on strings, lists, windows and aggregates, which every engine's memory guarantees. The hypothesis is trusted and stated where it is used:

- `Text.sizeCap` caps `CHARACTER_LENGTH`, `strpos`, `levenshtein` and `ascii` at `2³²`, a cap no real string reaches.
- `Text.listCap` caps [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality) and `list_position` at `2⁶²`, a cap no list reaches.
- `Rel.Small` is a hypothesis of `Rel.mayIssues_sound`, `Rel.guardFree_sound` and `Rel.duckdb_sound`.

With the hypothesis, and with input columns bounded by their types, the range analysis proves that `ROW_NUMBER() - 1`, Ibis's `find` (`strpos - 1`) and `index` (`list_position - 1`), and sverify's floor division do not overflow. Arithmetic the plan does on its own values (`amount * 2`) needs a precondition, which sverify infers.


# What an engine profile holds

An engine profile states what the engine computes, from its facts. It is a sibling of the portable profile, and neither refines the other ([Terminology](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology)). Two profiles state the portable profile's value in places: `Profile.polars` on Polars's error side ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical), [Polars as a profile](#polars-as-a-profile)), and `Profile.duckdb` on decimals, where it states the SQL sverify writes (ruling 185, [Decimals](#decimals)). The engine's row of [the realizability table](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#the-realizability-table) records where it differs from the portable semantics:

- the options the engine implements natively, and those that need a shim;
- its settings, such as DuckDB's `error_on_division_by_zero`;
- the widths of its accumulators;
- its frontend quirks.

The translation compensates for those differences. The translation writes each function in a form the engine evaluates to the portable profile's result, or refuses the function where no shim exists. Where the portable semantics raises (overflow, NaN creation, a domain error), a plan proved to never raise needs no shim. It needs only the guard of a precondition checked on the data ([What strictness buys](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#what-strictness-buys)). `Rel.duckdb_sound`, below, proves this for DuckDB.

DuckDB is the first engine characterized this way. [`engines/duckdb/facts/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines/duckdb/facts) judges DuckDB's own sqllogictests and the fuzzer's findings against Substrait's definitions and options. Neither ISO SQL nor DuckDB is the standard there ([how facts are judged](https://github.com/AlexanderNenninger/sverify/blob/main/engines/README.md)). Polars and Spark followed, each with its profile and shims in Lean ([Polars as a profile](#polars-as-a-profile), [Spark as a profile](#spark-as-a-profile)). Each profile is trusted to match its engine, and tested against it.


# Engines

[Engines](../semantics/stability.md#engines) says which engines sverify supports and which are in the 1.x promise. The [realizability table](../ledgers/realizability.md) gives each engine's class on every option, its shims and the theorem that its run is sound. DuckDB, Polars and Spark each have a profile, and their runs are proved sound under a side condition: on a plan and catalog that meet it, the run gives a result the portable semantics allows (`Engine.Sound`, in [Sound.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/Sound.lean); `Engine.duckdb_sound` under `Engine.NoRaiseSide`, `Engine.polars_sound`, `Engine.spark_sound`). Partial correctness, without a side condition, is `Rel.duckdb_shim_sound` for DuckDB ([Portable profile](#portable-profile)), `Rel.polars_sound_or_raises` for Polars and `Rel.spark_sound_or_raises` for Spark.

Sverify reads SQL strings through SQLGlot and its own lift (`sverify.sql_lift`). DuckDB's SQL goes through `sv.sql(query, semantics="duckdb" | "portable")`. The lift's two profiles are generated Lean modules, `engines/duckdb/Sverify/DuckDB/Lift/Duckdb` and `Reference`. The second is read under `semantics="portable"` and lifts to Lean's portable profile. DuckDB is the default oracle.

<span id="profiles-and-shims-in-lean-185-first-slice"></span>


# Profiles and shims in Lean

`core/Sverify/Core/Profile.lean` states the scalar part:

- An engine evaluation gives an `Outcome`, a value or an error.
- A [Profile](../reference/engines.Profile.md#sverify.engines.Profile) gives each function's outcome. `Expr.evalP` evaluates under one, strictly and left to right: a `CASE` takes one branch, and a lambda runs on every element.
- `Profile.reference` raises exactly where `Safety.lean` reports an error. Evaluating under it is `eval`, raising the first error [issues](../reference/types.Route.md#sverify.types.Route.issues) reports (`Expr.evalP_reference`). So the portable semantics is one profile among others.
- `Profile.duckdb s` states what DuckDB 2.0 computes under the settings `s`, as probed (`python -m sverify_dev.probe`, `engines/duckdb/replay/probes.json`, FACTS R15). Lean states DuckDB's own values where the probes found a difference (`duckBin`, `duckUn`). Where they found none, or a function was not probed, DuckDB is trusted to compute the portable profile's value. With `ieee_floating_point_ops` on (the default), DuckDB differs in these ways:
  - operations on doubles that have no value give NaN (`∞ - ∞`, `0 · ∞`, `∞ / ∞`, `sqrt(-1)`);
  - a logarithm of 0 is `-∞`, and a double divided by zero is `±∞`;
  - `atan2(0, 0)` is 0;
  - `MIN % -1` raises;
  - `<<` raises where bits are shifted out, and `>>` gives 0 for shifts outside 0 to 63.

  Integers divided by zero follow `error_on_division_by_zero` (on by default since 2.0). `duckBin` and `duckUn` hold the differences, and the settings are `DuckDBSettings`.


## Generated shims

The shims are generated. A shim rewrites an expression into one that DuckDB evaluates to the portable profile's outcome. Its guards are two functions of the model:

- `UnFn.raise` is always an error (`Issue.raised`), DuckDB's [error()](../reference/types.Issue.md#sverify.types.Issue.error);
- `UnFn.isNum` is written `x IS NOT NULL`.

So a shimmed plan is an ordinary plan, written and run like any other.

`generate_lowering` (`engines/Sverify/Engines/LoweringSearch.lean`) is a metaprogram that `poe regen-lowering` runs. It works per construct: each constructor of `UnFn` and `BinFn`, with the signature and options as its parameters. For each construct it first tries to prove the engine's function equal to the portable profile's. Where that fails, it searches for a guarded template, `CASE WHEN g THEN error() ELSE f(x, y) END`, or a constant in place of [error()](../reference/types.Issue.md#sverify.types.Issue.error). The guard `g` is built from NULL tests and comparisons with constants.

The search tests each candidate on sample arguments under both profiles. A tactic proves the first candidate that passes for all arguments, and the search adds it as a declaration, so the kernel checks it. A construct with no entry shows as [missing](../reference/engines.Store.md#sverify.engines.Store.missing) in the coverage report (`substrait-check --lowering-coverage-duckdb`), recorded in the golden test `tests/lowering/duckdb.expected`.

`overflow` = `SATURATE` is `UnFn.fit`, which DuckDB has no function for. It gets a `CASE` clamping to the width's bounds, which the search finds among `CASE` chains over constants the portable semantics gives. Two kinds of construct are beyond the search and have hand-written schemas (`LoweringSearch.duckdbSchemas`):

- `SILENT`'s wrap-around, `((x + 2^(w-1)) % 2^w + 2^w) % 2^w - 2^(w-1)` in 128-bit arithmetic;
- the guards for DuckDB's IEEE operations, which copy the portable profile's error conditions atom for atom: `nanCase` for `+ - * / % ^` of doubles (with the zero divisor for `/` and `%`), `FMath.inDomain` for the elementary functions, `0` for `MIN % -1`, and a range check for `>>`.

The kernel still proves each schema for each width, and the coverage report marks it as such. `<<` multiplies by `2ʸ` from `Lowering.pow2Chain`, proved once by induction, and wraps around as `SILENT` does. The proofs first generalize the special codes (`±∞`, NaN, `±1`) to variables with their order, so that nothing evaluates their 600-digit values.

The search does not run in a build. `poe regen-lowering` (`python/scripts/lean/RegenLowering.lean`, with `RegenLoweringPolars.lean` and `RegenLoweringSpark.lean` for the other engines) runs it and writes each entry it found, with its proof, to the engine's `LoweringOn` directory. DuckDB's, `engines/duckdb/Sverify/DuckDB/LoweringOn`, has one module per area ([Native](../reference/engines.Native.md#sverify.engines.Native), `Integers`, `Doubles`, `Math`, `Bits`) and a `Table`, and `lake build` checks them in parallel.

The table is for DuckDB's default settings, with `error_on_division_by_zero` and `ieee_floating_point_ops` on. Sverify runs DuckDB with these settings only, its SQL for DuckDB assumes them, and `Lowering.duckdb` exists for `Profile.duckdb {}` alone. A plan meant to run under other settings has no proved lowering. Tables for other settings are tracked in [issue \#241](https://github.com/AlexanderNenninger/sverify/issues/241).

CI checks every entry's proof. A local `lake build` takes them as proved unless run as `lake -R -Kcheck_generated=true build` (`engines/Sverify/Engines/Generated.lean`). A committed table that no longer fits fails the build. A proof stops checking when `Profile.duckdb` changes, and the table's `match` is not exhaustive when a function is added. `engines/duckdb/Sverify/DuckDB/LoweringCache.lean` records each construct's template, and the regeneration tries that template first.

`substrait-check --lowering-table` exports the templates. `sverify.sql.lowering`, a small interpreter in the trusted path, writes them as DuckDB SQL. The DuckDB printer asks it first ([Dialect.lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered)), so the guards in DuckDB's SQL are the proved ones.

`round(x, d)`, a decimal cast by its scale and [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) by its length have an entry for each value of the parameter. The table states them as cases, each for a range of values, whose template may have holes: the parameter plus a constant, or a constant minus the parameter ([`Families.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/Families.lean)). `sverify.sql.lowering.entry` picks the case and fills the holes, and Lean proves that the result is the entry the lowering uses.

`engines/Sverify/Engines/Lowering.lean` proves once that lowering with any such table is correct. Under the engine's profile, the lowered expression has the portable profile's outcome, the same value or an error (`Lowering.lower_correct`). `Lowering.lowerRel_sound` states the same for plans, by `Rel.evalI_mapExprs`.

A template's guards are its outer chain of `CASE WHEN c THEN error(m)`, where `m` is the portable semantics issue's name. A writer may drop the guards of issues a plan never meets (`Lowering.lowerWith`). Suppose each dropped guard always evaluates and fires only at its own issue (`Lowering.GuardsFor`). Then the run is `Rel.eval`'s or raises, on every catalog (`Lowering.lowerRelWith_sound`). `Lowering.lowerRelWith_mayIssues_sound` takes the issues to drop from `Rel.mayIssues`, as `Rel.guardFree_sound` does. The kept guards need no new proof, since the template with all its guards has the portable profile's outcome.

DuckDB's generated guards are proved exact (`duckdbOn.guardsFor_none`, in `engines/duckdb/Sverify/DuckDB/LoweringOn/Guards.lean`). So `Rel.duckdb_guardFree_sound` covers DuckDB's SQL without guards. That SQL is the writer's `guards=False`, which only [Report.run](../reference/Report.run.md#sverify.Report.run) passes.

The search is the same for every engine. An engine's hand-written schemas are an argument of `generate_lowering`; DuckDB's are in `engines/duckdb/Sverify/DuckDB/LoweringSchemas.lean`. Equality saturation (lean-egg) was set aside when the generator was built ([\#241](https://github.com/AlexanderNenninger/sverify/issues/241), 2026-11-02): it proves equalities and finds no terms, it is deprecated, and it needs Lean 4.30 and Rust.


## Generated lift

The lift is generated too: it is the lowering search run backwards. `engines/duckdb/Sverify/DuckDB/SQL.lean` states what DuckDB's SQL functions mean under `semantics="duckdb"` and `"portable"` (`DuckFn`, at one signature each). There, `/` of integers divides as doubles, `%` of doubles is C's `fmod`, and `log` is base 10. With DuckDB's semantics, `±∞` and NaN appear where DuckDB gives them. Like a profile, this spec is trusted and tested against the engine (the DuckDB replay).

`generate_lift` (`engines/duckdb/Sverify/DuckDB/LiftSearch.lean`) searches Substrait calls: a function, its arguments as they are or cast, and every assignment of the options the parser accepts. It also searches calls under one or two guards with constants. It reads each candidate with the parser itself and tests it on samples. It proves the first that agrees, for every argument of the function's types.

`substrait-check --lift-table` prints the table as JSON for `sverify.sql_lift` to read (golden: `tests/lowering/lift.expected`). A DuckDB function without an entry fails the build, unless the spec refuses it with a reason (`DuckFn.refused`).

The search keeps a cache, `engines/duckdb/Sverify/DuckDB/LiftCache.lean` (`substrait-check --lift-cache`). The cache holds the templates the search found and why a function's first candidate failed. The search tries a cached template first. A cache entry is only a hint: the parser still reads it, and the search still proves it. An entry the search does not reach can be seeded by hand (`source = "seeded: …"`).

A build does not run this search either. `poe regen-lift` (`python/scripts/lean/RegenLift.lean`) writes each entry with its proof to `engines/duckdb/Sverify/DuckDB/Lift/Duckdb` and `Reference`. Each has one module per area (`Arith`, `Math`, `Compare`, `Casts`, `Aggregates`) and a `Table`, and `lake build` checks them in parallel. An entry that no longer fits fails there. The parser is `partial`, so its reading of an entry is computed when the entries are generated, and no theorem covers that reading.


## What is proved for DuckDB

A plan that [verify](../reference/verify.md#sverify.verify) proves error-free from its contract needs no shim. DuckDB raises on two functions where the portable semantics gives a value, `MIN % -1` and `<<`. The SQL printer writes these, and a double cast to an integer, through their entries in DuckDB's lowering, with or without guards. `Profile.duckdbWritten` is DuckDB's functions as the printer writes them: `Profile.duckdb`'s, with those three through their lowering entries. The generator proves the entries exact (`Lowering.duckdb_allExact`), so `Profile.duckdbWritten`, with IEEE operations on, agrees with the portable semantics wherever the portable semantics does not raise (`Profile.duckdbWritten_faithful`), and the printer is trusted only as for every lowered template. Guard elimination (`Rel.guardFree_sound`) then gives `Rel.duckdb_sound`. On every catalog that meets the preconditions, the plan evaluated with DuckDB's functions gives `Rel.eval`'s rows.

Partial correctness covers a plan that may raise, such as one with an overflow check or a division. Every lowered expression, run with DuckDB's functions, gives the portable profile's value on every row where it does not raise (`Lowering.duckdb_exact`). `Rel.duckdb_shim_sound` lifts this to plans (`Lowering.lowerRel`): unless an expression raises on a row it is evaluated on, DuckDB gives `Rel.eval`'s rows. So DuckDB returns the rows a contract is proved about, or an error, and no other rows. The theorem needs neither a contract nor guard elimination, so it covers left joins and windows too (`looseSub`).

An engine may evaluate an expression on fewer rows than the model, as a hash join or a pushed-down filter does. That skips evaluations without changing a value, and falls under the engine's own correctness. The catalogue's `verified_sql` rests on this theorem, and on `Rel.duckdb_sound` for a `guard_free` plan, the stronger fact that nothing raises ([Proved SQL on DuckDB](https://github.com/AlexanderNenninger/sverify/blob/main/catalogue/README.md#proved-sql-on-duckdb-229)).

These theorems trust two things. `Profile.duckdb` matches DuckDB, tested on edge cases (`tests/test_probe.py`). The SQL printer prints the shimmed plan faithfully, `isNum` as `IS NOT NULL` included. The lift's spec, the parser's reading of a lift entry and the writer's interpreter of the lowering (`sverify.sql.lowering`) are trusted too, as the sections above say; [the trusted base](trusted-base.md) lists every trusted part.


## An engine's manifest

`substrait-check --manifest ENGINE` prints everything the checker holds for a built-in engine as one line of JSON: its choice table and rows with their evidence, its shims, what reruns give, how each function is lowered, and the theorems its soundness rests on. `substrait-check --check-manifest FILE` reads such a file back, and says why where it refuses one. `Manifest` ([`Manifest.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/Manifest.lean)) is the format: each section is a Lean structure, with one key per field.

The header names the engine and its versions, the schema, the build, the axioms that the manifest's theorems rest on, and the sverify whose sources the claims were proved against (`substrait-check --model` prints the checker's own). `functions` and [settings](../reference/types.Route.md#sverify.types.Route.settings) say which functions the engine runs that not every engine runs, and which session settings its facts hold under. Its seal is the SHA-256 of the contents. It finds a file that was edited, cut short or merged by hand, and it is no signature: whoever writes the file can compute it.

Sverify's own checker can load the manifest of an engine from outside, which its plugin names ([Profile.manifest](../reference/engines.Profile.md#sverify.engines.Profile.manifest)). It loads every installed manifest when it starts, whichever engine it is asked about, in about 60 ms each ([\#5631](https://github.com/AlexanderNenninger/sverify/pull/5631)). Where it refuses the file, any use of the engine raises [PluginConflictError](../reference/errors.PluginConflictError.md#sverify.errors.PluginConflictError) with the reason, and the other engines keep working. The checker does not run the proofs again. It counts them as tests where the build that printed the file left generated proofs unchecked, where an axiom they rest on is outside sverify's [trusted base](trusted-base.md), or where the header lists no axioms. Every route on such an engine says `tested`, and the report says why. That the build ran and that the file is what it printed is trusted.

An engine that runs its plans on DuckDB, Polars or Spark gets its manifest from the installed sverify, without a Lean build:

``` bash
sverify manifest derive duckdb mydb -o mydb.json
```

The file is DuckDB's manifest under the name `mydb`: DuckDB's versions, table, rows, functions and lowering. It leaves out what sverify claims of DuckDB alone, such as exact runs and a run with fewer checks. An engine that runs on another states and reports that engine's versions, since the facts were probed there; an engine with versions of its own probes its facts at them and doesn't derive.

A report names the seal of each manifest it was made with. Once an engine's manifest has changed, a report made before no longer runs on that engine, and [Report.route](../reference/Report.route.md#sverify.Report.route) says so with both seals: verify the plan again. The portable verdict and the other engines' routes stand.

A report's answers speak for sverify's engines, and for a loaded engine as well where the request's profile is that engine. A loaded engine that doesn't meet what the report says is refused the plan.

A manifest that cites a theorem, such as one with a [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) row, holds for the sverify it was built against. Another release's checker refuses it, so it is printed again for each sverify release. One that cites no theorem isn't tied to a release, though a later one refuses it where it no longer knows a name in it, or models an option that the file lists as unmodelled.

<span id="a-manifest-written-by-hand"></span>


### A manifest written by hand

An engine that runs on none of sverify's own can state what it runs without Lean. This is a whole manifest, of an engine that has MD5 and no `REVERSE`:

``` json
{
  "header": {
    "schema": 2,
    "engine": "mydb",
    "versions": ["3.1.0", "3.1.2"],
    "version_range": null,
    "generated_proofs": false
  },
  "functions": {
    "extra": ["md5"],
    "window": [],
    "guards": [],
    "refused": [
      {"name": "reverse", "reason": "MyDB has no REVERSE", "ids": null, "issue": null}
    ]
  },
  "lowering": {
    "un": [],
    "bin": [],
    "families": [],
    "renderings": [],
    "asks": [],
    "decisions": []
  }
}
```

[versions](../reference/Node.versions.md#sverify.Node.versions) are the releases you tested the engine at. `extra` and `window` name the functions it runs that not every engine runs, in a row and over a window. Sverify takes every other function of a portable plan as one that the engine runs, unless [refused](../reference/types.Route.md#sverify.types.Route.refused) names it with the reason a user reads. The names are those a plan uses ([sverify.engines.plan.function_names](../reference/engines.plan.function_names.md#sverify.engines.plan.function_names)). `ids` are the facts that show the refusal and [issue](../reference/types.Needed.md#sverify.types.Needed.issue) is the number of sverify's issue that tracks it. Both are null for a function that is refused for good, and then sverify says that your package refuses it and tells the user to rewrite the step. A link to your own tracker can go in [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason), which is shown as you wrote it. `lowering` states how each function is written for the engine and which of them it computes exactly. Left empty, it claims neither. Refusing a function there says only that nothing is proved of it. A plan that calls it is refused only if [refused](../reference/types.Route.md#sverify.types.Route.refused) names it as well. Every key is required, also where its list is empty. Seal the file in place, and name it in [Profile.manifest](../reference/engines.Profile.md#sverify.engines.Profile.manifest):

``` bash
# skip: seals the file above, as `test_load_manifests.py` does
sverify manifest seal mydb.json -o mydb.json
```

The command refuses a file that the checker couldn't read, and names the key. It also names the functions that only `lowering` refuses. Such a manifest gives verified plans a route to the engine, as tested, but for a plan whose rows depend on a double that it computes. Nothing in the file says how the engine rounds.

For those plans, and for `verify(semantics="mydb")`, the manifest also states the sections [table](../reference/Node.table.md#sverify.Node.table), [rows](../reference/io.Fact.md#sverify.io.Fact.rows), [profile](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.profile) and [settings](../reference/types.Route.md#sverify.types.Route.settings), always together. Derive one from the engine closest to yours to see their form, and replace each claim by what you tested on your engine. A row's evidence is then `{"tested": {"ids": ["mydb-null-concat"], "issue": 1}}`: the facts that show it, and the issue that tracks its proof. No build speaks for the file, so the command refuses every claim that names a theorem. Leave out [theorems](../reference/types.Route.md#sverify.types.Route.theorems) and [lift](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd.lift), which always name one.


# Polars and Spark as profiles

Each profile refines the loose core of [the core semantics](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md), option by option.

<span id="the-polars-example"></span>


## Where Polars differs from the portable semantics

Polars 2.2.0's characterization ([Polars's facts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/README.md)) lists where Polars differs from the portable semantics. The differences fall into three kinds.

On the error side, 15 differences need no shim for a proved plan. The portable semantics raises on each, so a proved plan never reaches Polars's behaviour:

- integer `overflow` of `+ - ×`, negate and `**` (wraps, [int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-arith.json)), `abs(MIN)` ([int-abs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-abs.json)), `MIN / -1` and `sum` of `i32`, `i64` ([int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-int.json));
- integer division and modulus by zero (`NULL`, int-divide, [int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json));
- doubles: `nan_creation` ([double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json)), division by zero ([double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json)), `x % 0` ([double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json)), `on_domain_error`, `on_log_zero` ([math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json)), `atan2(0, 0)` ([atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json)), `±∞` in `sum`, `avg`, `variance`, `std_dev` ([nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json));
- `date_range`, past 9999 and PL-2's panic ([date-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-date-range.json)), and `substring_range` ([substring-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring-range.json)).

On the value side, 30 differences are shimmed. Some are a written argument with no run-time cost:

- `round(mode='half_away_from_zero')`;
- `nulls_last`;
- `nan_max`;
- `strip_chars(' ')`;
- `explode`'s NULL argument;
- the set operations' NULL arguments;
- the quantile's `method`.

The others are shims with a cost:

- truncating division and modulus of negative integers (`//` floors, int-divide, int-modulus), and the sign of a double modulus (double-modulus);
- an empty `SUM` (0, [sum-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-float-streaming.json)), `avg` of integers ([avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-avg-int.json)), `CORR` of one pair or with a side of equal values ([corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-2.json), [corr-degenerate-ungrouped](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-degenerate-ungrouped.json)), [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode)'s list ([mode](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-mode.json)), the rank of NULL ([rank](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-rank.json));
- `zero_sign` and `nan_kind` (`canon`, or `observed` up to `canon`), and `round` to negative digits ([round-digits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round-digits.json));
- decimal result types and `decimal_rescale` ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json), [decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json)), the `i64` against `fp64` comparison, `sum`'s widening of `i8`, `i16`, and the implicit casts ([implicit-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-implicit-casts.json)) and literal types ([literal-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-literal-types.json));
- 0-based positions of [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `strpos` and `list_extract`, `strpos`'s NULL, a regex's NULL without a match, `reverse` by graphemes, and `list_null_order`.

Some options stay open, native or `observed`:

- `tie_pick` and `tie_order`: Polars picks deterministically, which the portable semantics allows;
- `sum_order` and `stat_algo`: `observed` within `ε`;
- `log10` and `log2`, an ulp off ([log-base](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-log-base.json)).

Some functions are refused. The shifts, [ntile](../reference/sql.Dialect.md#sverify.sql.Dialect.ntile), `percent_rank`, `cume_dist` and seven string functions have no Polars expression. `<`, `min` and `max` of lists raise in Polars where the portable semantics does not, and the portable profile's raise set does not cover that raise.

[verify](../reference/verify.md#sverify.verify) under `semantics="polars"` refuses [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg): over no values Polars's own `str.join` gives an empty string, where the portable semantics gives NULL. A run on Polars under the portable semantics keeps its guard and gives NULL.

So 15 of Polars's differences cost a proved plan nothing, the written arguments cost nothing at run time, and each run-time shim implements a value the portable semantics chose.

`engines/polars/Sverify/Polars/Shims.lean` proves each shim of `engines/polars/src/sverify_polars/shims.py` once, as `Polars.<name>`. The proofs are against a model of Polars's own functions, taken from its facts; that model is the trusted part, as `Profile.duckdb` is for DuckDB. The proofs cover:

- the value shims:
  - `sum_empty_null`: NULL for no values;
  - `avg_int_declared`: the portable profile's truncated mean, which its clamp leaves (`Shim.avg_trunc`, shared with Spark's `int_avg_decimal`);
  - `round_half_away`: `roundMag`;
  - `null_order`: the key order `sortLe`;
  - `tie_order`: `List.mergeSort`, which any stable sort of a total preorder is;
- the guards `int_overflows`, `div_overflows`, `zero_divisor`, `sum_leaves_i64`, `sum_makes_nan`, `makes_infinite` and `agg_makes_infinite`. On the values the portable semantics computes, each flags exactly the rows or groups where the portable profile's issue is, so a guard refuses exactly the batches the precondition rules out. Polars sums a double `SUM` in its own order (`sum_order`), so on Polars `agg_makes_infinite` flags the groups whose own sum overflows. These differ from the portable profile's only at the edge, where one order's rounding overflows and another's does not.

`engines/polars/Sverify/Polars/Engine.lean` proves the error side. `Polars.impl` is Polars's functions: `Profile.polars`'s values, and Polars's own where the profile raises (a wrapped integer, `NULL` for a zero divisor, NaN). A plan that [verify](../reference/verify.md#sverify.verify) proves free of issues, up to the assumed ones whose guards stay, runs on Polars as `Rel.eval` once lowered by Polars's table (`Rel.polars_sound`), when its expressions lower to exact entries: a product of decimals only where it is proved to fit (`Decimal128.productSafe`).

Integer `//` and `%`, `round` and `ceil` have no shims of their own. The translation writes them from the generated lowering table (`sverify_polars/lowering.py`), and `Lowering.polars_exact` proves that table's templates exact under `Profile.polars` (#271). The Polars rows of `--options` name these theorems as their evidence. The `clustered` row and the rows these theorems do not cover stay tested.

<span id="the-engines-own-report"></span>


## A verdict under the engine's profile

`verify(semantics="polars")` and `semantics="spark"` give the verdict on the plan's meaning under the engine's profile as `Report.meaning` ([\#2545](https://github.com/AlexanderNenninger/sverify/issues/2545)). Under `semantics="duckdb"` that verdict is the report's own, since the run on DuckDB is native. There, a postcondition is unproved, with the reason `profile_open`, when the portable semantics proves it and DuckDB's profile leaves it open or sets it to another value ([\#3086](https://github.com/AlexanderNenninger/sverify/issues/3086), [\#3175](https://github.com/AlexanderNenninger/sverify/issues/3175)). The proof under the portable semantics carries over when every option the plan reads is of one of two kinds:

- transferred: the engine's table allows only what the portable semantics allows there (`transferB`);
- unreached: the engine's value at the option never matters for this plan. The basis says why:
  - `unreached: issue`: the issue analysis reports no issue, so no call is in an issue option's scope (`overflow`, `on_domain_error`, `on_log_zero`, `date_range`, `float_overflow`, `nan_creation`). It reads the row caps in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) (`sv.max_rows`), so a capped `SUM` of bounded values, grouped or over a window, leaves `overflow` unreached;
  - `no double`: nothing in the plan that reads `zero_sign`, `nan_order` or `nan_equality` meets a double. No comparison, `MIN`, `MAX`, key or sort that reads the option has an operand or a result that may be one (`Rel.doubleSite`), so a column of doubles that the plan only carries or never uses doesn't matter;
  - `non-empty`: each aggregate has grouping keys, or a window frame that holds its own row, a NOT NULL argument and no `FILTER`, so `empty_group_aggregates` never applies;
  - `no list`: no list or struct occurs, or no `MIN`, `MAX` or other call that reads `list_null_order` takes a value that may be one (`Rel.listSite`), so the option never applies there. A sort by a list, or a comparison of two, has no basis.

Assumed issues alone can make the portable verdict PROVED_WITH_CHECKS, as a `SUM` that may leave 64 bits or an overflow to `±∞` does. The job checks those issues on the data before it uses the result. On data that passes the checks, a plan without choices (`Rel.detPlan`) also leaves the issue options unreached. The basis then reads `unreached: issue (assumed, checked on the data)`, and [Meaning.verdict](../reference/types.Meaning.md#sverify.types.Meaning.verdict) is PROVED_WITH_CHECKS too (`contract_sound_profile_assumed`, [ProfileReportAssumed.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/ProfileReportAssumed.lean)).

Where every option the plan reads has a basis, every result the engine's table allows is one the portable semantics allows (`Rel.allowed_of_basis` and `contract_sound_profile`, [ProfileReportCases.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/ProfileReportCases.lean)). An option with no basis leaves the postconditions it can reach unproved under the profile, and `Report.meaning.open` names it. An option whose scope is every call (`sum_order`, `stat_algo`, `decimal_rescale`, `rounding`) has no basis.

`Report.meaning` ([sverify.types.Meaning](../reference/types.Meaning.md#sverify.types.Meaning)) has four fields:

- [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics), the engine whose profile it is;
- [verdict](../reference/Report.verdict.md#sverify.Report.verdict), a [Verdict](../reference/Verdict.md#sverify.Verdict): proved or proved with checks where every option has a basis and every postcondition holds under the profile, else unproved. A run cites [Report.verdict](../reference/Report.verdict.md#sverify.Report.verdict), which one open option leaves proved where no postcondition reads what it can move;
- [bases](../reference/types.Meaning.md#sverify.types.Meaning.bases), the basis of each option where the engine's table allows more;
- [open](../reference/types.Meaning.md#sverify.types.Meaning.open), the options with no basis.

Each condition on a row and each [unique](../reference/unique.md#sverify.unique) in `Report.ensures` has its own verdict under the profile as [Postcondition.meaning](../reference/types.Postcondition.md#sverify.types.Postcondition.meaning) ([sverify.types.ConditionMeaning](../reference/types.ConditionMeaning.md#sverify.types.ConditionMeaning)): whether it is proved, which open options reach it, and whether it holds without what the report assumes.

The report's JSON keeps it as [meaning](../reference/cli.ExitCode.md#sverify.cli.ExitCode.meaning), so a report read back routes as the live one ([\#4949](https://github.com/AlexanderNenninger/sverify/issues/4949)).

The report's details show it in one line beside the portable verdict. For a double `SUM` the line reads `under polars's own profile: not proved: sum_order, nan_creation, float_overflow allow more`.

The profile's verdict carries over the portable one. So a verdict of not proved with no option open repeats a portable failure. For example, `ensures=[_.odd >= 0]` of `x % 2` under `semantics="spark"` gives `under spark's own profile: not proved`, because the portable profile's `%` truncates. The report's counterexample, `x = -1`, is the portable profile's.

The engine's table may also leave an option open at a function group, with no basis, and the engine's model then allows any value at every call of the group. The checker's `--realizability` lists these pairs per engine as `any_value`. For such a call, the line adds that the call is proved for the lowered run, which takes the portable profile's translation, and is any value under the engine's own profile. Polars's `x / 3.0` at `rounding` is one such call.

Until the engine runs its own semantics natively, the rest of the report and every run rest on the portable route. A plan proved under the engine's profile and not on the portable route says so in the report's details.


## Polars as a profile

`Profile.polars` ([Polars/Profile.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/Sverify/Polars/Profile.lean)) is the profile `semantics="polars"` verifies under, and the one `--contract` takes with `"profile": "polars"`. It is an evaluable [Profile](../reference/engines.Profile.md#sverify.engines.Profile), as `Profile.duckdb` is. It takes Polars's own value at `division_type`, `decimal_rescale` and `float_overflow`. On the error side it raises, as the portable semantics does, where Polars wraps, gives NULL or gives NaN ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)). What Polars computes there is recorded in its choice table, `Profile.polars.table` ([Polars/Tables.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/Sverify/Polars/Tables.lean)), and `Polars.impl` is those functions, which its run is proved against. `verify(semantics="polars")` reports two verdicts ([\#2545](https://github.com/AlexanderNenninger/sverify/issues/2545)):

- `Report.meaning` is the verdict on the plan's meaning under Polars's profile.
- The rest of the report is the portable route's verdict. The plan runs on Polars by that route, which is the translated route.

The verdict under the profile is the portable profile's proof carried over ([A verdict under the engine's profile](#a-verdict-under-the-engines-profile)).

| Option | `Profile.polars` | Polars 2.2.0 | Why |
|----|----|----|----|
| `division_type` (integer `//`, `%`) | `FLOOR` | `FLOOR` ([int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json)) | Polars's own value, so a native route would need no shim |
| `float_overflow` | `INFINITY`, with no precondition | `INFINITY` ([double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json)) | as under DuckDB's profile |
| `overflow` (integers) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `SILENT` ([int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-arith.json)) | the portable profile's value ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)): a plan proved under the profile never wraps, so Polars's wrap needs no shim |
| `on_division_by_zero` (integers) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NULL` ([int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json)) | the portable profile's value ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)), as for `overflow` |
| `nan_creation`, `on_domain_error` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` ([double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json), [math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json)) | the portable profile's value ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)), as for `overflow` |
| `decimal_rescale` (a double to a decimal) | `TIE_TO_EVEN` on the product `x · 10ˢ` (`Polars.ftodEvenT`) | the same ([decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json)) | Polars's own value; the translation writes the portable profile's half away from zero (`double_to_decimal`), and the lowering refuses the cast (ruling 278) |
| `decimal_rescale` (a decimal to a smaller scale) | `TIE_TO_EVEN` (`Polars.droundEvenT`) | the same ([decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json)) | Polars's own value; the translation writes the portable profile's half away from zero (`decimal_round_half_away`), and so does the lowering, from Polars's truncation (`Polars.droundEntry`, ruling 278's addendum, [\#2566](https://github.com/AlexanderNenninger/sverify/issues/2566)) |
| every other option | the portable profile's | the table above | the translation keeps its written arguments and shims there |

A plan states the choice. Under `semantics="polars"`, the Ibis producer writes integer `//` and `%` as `divide` and `modulus` with `division_type: FLOOR`. The parser reads them as `Expr.floorDivOf` and `Expr.floorModOf`, templates in the portable profile's truncating operations. On 64-bit operands `Expr.floorDivOf` overflows only at `MIN // -1`, where the portable semantics raises, and `Expr.floorModOf` cannot overflow. `Write` writes them back as the calls, so the checker needs no profile of its own: it checks the plan the parser reads, and the report says `"profile": "polars"`. Lean proves:

- On 64-bit integers, the templates are Polars's `//` and `%` (`Profile.polars_idiv`, `Profile.polars_imod`). Polars's operators are `Polars.floorDiv` and `Polars.floorMod`, the trusted model in `Polars/Profile.lean`. A zero divisor raises (`Profile.polars_zero_divisor`).
- Evaluating an expression under `Profile.polars` is evaluating its elaboration under the portable semantics, with each `//` and `%` replaced by its template (`Polars.elaborate_eq`). So a contract proved of the parsed plan holds of the plan under `Profile.polars`.
- `Allowed_polars ⊆ Allowed_core`, from the choices table (`Rel.allowed_polars_core`).

A `native` route would run a plan proved under `Profile.polars` with Polars's own `//` and `%` for the stated calls, and the translation's shims elsewhere. Neither Polars nor Spark runs its own semantics natively yet ([A verdict under the engine's profile](#a-verdict-under-the-engines-profile)). So a `semantics="polars"` request reports its verdict under the profile as `Report.meaning`, and the rest of its report and its run take the translated route, which computes the stated `FLOOR`.

The SQL writer computes a stated `FLOOR` on every dialect from the truncating operations, as `Expr.floorDivOf` and `Expr.floorModOf` do, so the translated route writes the plan for DuckDB, Spark and Snowflake too. The `transfer` route, which would run the plan under DuckDB's own profile, is refused: DuckDB's choices are not within Polars's at `division_type`. The re-check route also targets the profile. `--contract` with `"profile": "polars"` proves the portable semantics plan again, with its unstated `//` and `%` as the portable profile's `TRUNCATE`, which the translation shims.

Two things are tested and trusted. First, Polars computes `Polars.floorDiv` and `Polars.floorMod`; `engines/polars/tests/test_polars_profile.py` runs them against Python's floor division on random 64-bit values. Second, the translation writes the stated calls as Polars's operators.


## Spark as a profile

`Profile.spark` ([Spark/Profile.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/Sverify/Spark/Profile.lean)) is what Spark computes, from its facts. It is the portable profile's functions with Spark's own values where they differ (`sparkBin`, `sparkUn`), built as DuckDB's profile is. `Engine.spark` runs them where they do not raise. Each value of Spark's own is in the scope of an option Spark's table allows (`Profile.spark_withinOk`). That choices table, `Profile.spark.table` ([EngineTables.lean](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/EngineTables.lean)), records Spark 4.3.0 under `SPARK_CONF` from its [facts](https://github.com/AlexanderNenninger/sverify/tree/main/engines/spark/facts). `SPARK_CONF` sets ANSI mode on, `TIMESTAMP_NTZ` and UTC, among [Spark's settings](#spark). Option by option:

| Option | `Profile.spark` | Spark 4.3.0, ANSI | Why |
|----|----|----|----|
| `float_overflow` | `INFINITY`, with no precondition | `INFINITY` ([double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json)) | as under DuckDB's and Polars's profiles |
| `overflow`, `on_division_by_zero` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) ([int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-arith.json), [int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json)) | native: ANSI raises where the portable semantics raises |
| `nan_creation`, `on_domain_error` | `NAN`, NULL for a logarithm of `x ≤ 0` | the same ([math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json)) | the portable semantics raises there, so a proved plan never reaches them |
| `avg_int_result` | the portable profile's | `FP64` ([avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-avg-int.json)) | shim `int_avg_decimal`, proved as `Shim.avg_trunc` |
| `null_order` | the portable profile's | first for an ascending key ([null-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-null-order.json)) | shim `null_order`, a written argument |
| `decimal_rescale` (a double to a decimal) | unstated (`Spark.doubleToDecimal`, ruling 414) | the double's shortest decimal text, half up ([double-to-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-to-decimal.json)) | loose: no tie mode of the product. The generated lowering has no entry for the cast (ruling 278), so `Engine.spark_sound` doesn't cover a plan with it; the writer writes it as `round(x · 10ˢ)` ([decimal_cast](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_cast), below) |
| every other option | the portable profile's | the table | native, or the writer's shims |

Spark runs the plan its generated lowering writes (`Lowering.spark`), so a plan the portable semantics proves runs on Spark (`Engine.spark_sound`). Spark does not run its own semantics natively yet, so a `"profile": "spark"` request gets the portable profile's report, labelled `"reference"`, and the verdict under Spark's profile as its `"meaning"` ([A verdict under the engine's profile](#a-verdict-under-the-engines-profile)).

The lowering handles three of Spark's own values:

- `power(±1, ±∞)` is NaN on Spark (`pow_one_inf`, [D40](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d40-power1--is-cs-pow)). The lowering refuses double `power` (`Lowering.spark_refuses`).
- `floor` and `ceil` of NaN are `0` on Spark ([float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int)). The lowering passes NaN through `floor` and `ceil` (`Spark.ffloorEntry`).
- `atan2` reads `-0.0` as `0.0`, so `atan2(-0.0, 1)` is `+0.0` (`round_zero_sign`). The lowering refuses double `atan2`.

A `native` route would run a plan proved under the profile on Spark, and `transfer` on DuckDB where DuckDB's choices are within Spark's at every option the proof depends on. Lean proves the following, the shims in [Spark/Shims.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/Sverify/Spark/Shims.lean) and the rest in the files linked at each item:

- `Spark.partial_sums_fit`, with `Shim.sum_empty_null`. A `BIGINT` `SUM` on Spark raises as soon as a partial sum leaves 64 bits, which depends on the order of the rows ([sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-int.json)). The writer sums exact `DECIMAL(38,0)` values. No partial sum of fewer than 2⁶³ 64-bit values leaves 38 digits, in any order. The size hypothesis gives that bound for every aggregate (`Spark.partial_sums_fit_small`).
- `Shim.avg_trunc`, `Shim.null_order`: the other shims give the portable profile's value, by the lemmas Polars's shims share ([Shims.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/Sverify/Engines/Shims.lean)).
- `Rel.spark_sound` and `Rel.spark_sound_or_raises` ([Spark/Engine.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/Sverify/Spark/Engine.lean)). Spark under ANSI, running the plan its generated lowering writes (`Lowering.spark`), gives `Rel.eval`'s rows on a catalog of doubles. This holds for a plan whose only issues are assumed ones and whose expressions lower to exact entries (on Spark, every entry but IEEE division), as `Rel.polars_sound` holds for Polars, and for any plan, every guard kept, where Spark does not raise (ruling 277). Spark's own values on the error side (NaN, a `date_add` wrapped past 2³¹ days, SP-2) are where the portable semantics raises. The NaN values are rows of `Profile.spark.table`, and the wrap is `sparkBin`'s `date_add` arm, within the table, which allows `COMPUTE` at `date_range`.
- `Spark.decimal_negate_sub`. Spark's `-x` and [abs](../reference/types.Within.md#sverify.types.Within.abs) round a decimal past 34 significant digits ([SP-1](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/SP-1.json)). There the writer negates as `0 - x`, which is exact where its type keeps the scale (up to 37 digits, or 38 at scale 6 or less). The writer refuses a `DECIMAL(38, s)` with `s > 6`.
- `Rel.allowed_spark_core`: `Allowed_spark ⊆ Allowed_core` ([Spark/Tables.lean](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/Sverify/Spark/Tables.lean)).

Decimals run on Spark at the portable profile's types, which are Spark's own up to 38 digits. Past 38 digits Spark cuts the scale to no less than 6 ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json)), so a sum or product whose type would pass 38 digits at a scale above 6 is refused.

Spark's own cast from a double to a decimal reads the double's shortest text: `CAST(1.005D AS DECIMAL(10,2))` is 1.01 there and 1.00 in the portable semantics. The writer therefore writes a double to a decimal as `round(x · 10ˢ)` in doubles, through `BIGINT` ([decimal_cast](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_cast)), and refuses a target past 18 digits. This cast has no entry in the generated lowering (ruling 278), so it is tested, and no theorem covers it. Division by an integer, which an `AVG` of decimals is, is refused too, since Spark's decimal quotient first rounds at a scale of its own.

A run on Spark reads the session's settings (`sverify._engine_settings`). Two groups of settings refuse runs:

- ANSI mode, `timestampType`, the session time zone, `caseSensitive`, `escapedStringLiterals` and `variable.substitute` refuse every run when they differ from `SPARK_CONF`, and so does `optimizer.excludedRules` unless its list holds `InferFiltersFromConstraints` (spark-exec-evaluation-order).
- `legacy.statisticalAggregate`, `decimalOperations.allowPrecisionLoss` and `legacy.percentileDiscCalculation` refuse the plans whose options they change.

A plan with a time of day (TIME) needs `spark.sql.timeType.enabled`, which `SPARK_CONF` sets and Spark 4.3 leaves off. On a session without it, the run is refused before it starts, with the line that turns it on (`spark.conf.set("spark.sql.timeType.enabled", "true")`, spark-time-type). A plan without a time of day never reads it.

A run on an unprobed Spark 4.3 patch warns, and a run on another minor is refused ([D70](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)). The version the session reports decides. The model's agreement with Spark is tested and trusted (`engines/spark/tests/test_spark_profile.py`, `engines/spark/tests/test_sql_spark.py`).


# Engine profiles from outside

A package can add an engine without changing sverify. It registers an [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) under the entry-point group `sverify.engines`, and sverify finds engines in that group and nowhere else. Sverify's own engines register there too: DuckDB, Polars, Spark and Snowflake from their engine packages in `engines/`, the distributions `sverify-duckdb`, `sverify-polars`, `sverify-spark` and `sverify-snowflake`, and Substrait's profile from `sverify._builtin`. Each package is installed by its extra, such as `sverify[duckdb]`. `tests/test_engines_table.py` checks that with the entry points gone, sverify names no engine.

A plugin brings the parts its engine has, and each part has its place in the design above:

- a [Profile](../reference/engines.Profile.md#sverify.engines.Profile) is an engine profile, a sibling of the others: what the engine runs and computes, as its [manifest](#an-engines-manifest) states it;
- a [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd) reads the engine's SQL into a plan, so it belongs to the [trusted base](trusted-base.md);
- a [Runner](../reference/engines.Runner.md#sverify.engines.Runner) runs plans on the engine;
- a [Store](../reference/engines.Store.md#sverify.engines.Store) keeps an incremental pipeline's state there;
- a dialect writes verified plans as the engine's SQL.

An installed plugin works as sverify's own engines do (`tests/test_profile_plugins.py`, `tests/test_engines_table.py`):

- sverify's checker, or the one `$SVERIFY_CHECKER` names, loads the manifest its profile names;
- `verify(semantics=<engine>)` checks under its profile;
- `sverify.routes.choose` routes plans to the engine with their class;
- a runner and a dialect give the engine [connect](../reference/connect.md#sverify.connect), [run](../reference/Report.run.md#sverify.Report.run) and [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql), and a store gives it incremental refreshes.

A plugin whose profile names no manifest can read SQL, and its plans are verified under the portable semantics, but no route reaches its engine. A manifest without a [table](../reference/Node.table.md#sverify.Node.table) gives it one and claims nothing about the engine's values. Nothing says how the engine rounds, so sverify refuses to run a plan there whose rows depend on a double that the plan computes, such as `WHERE x * 0.1 > 1`, or whose postcondition reads one ([F456](https://github.com/AlexanderNenninger/sverify/blob/main/docs/ledger.md#f456)). Stored doubles may decide rows: `WHERE x > 3` runs. To run such plans too, state a table of the engine's choices in the manifest ([A manifest written by hand](#a-manifest-written-by-hand)). The [API reference](../reference/)'s Plugin API section states each field, and [Build an engine plugin](build-an-engine-plugin.md) builds a plugin with a front-end, a runner and a profile.


## A profile's Lean side

The checker takes its engines as a list of `EngineEntry`s (`engines/Sverify/Engines/Entry.lean`). An entry's fields fall in four groups:

- The proof: [engine](../reference/io.Stored.md#sverify.io.Stored.engine), the `Engine`; [side](../reference/errors.ConditionFailure.md#sverify.errors.ConditionFailure.side), the side condition its run is sound under; and `sound`, the proof of `Engine.Sound` for them, as a term. Each holds for every black-box catalogue (`Boxes.Ambient`).
- The names the checker reports: `soundName`, the theorem `sound` is, and `sideName`, the named predicate [side](../reference/errors.ConditionFailure.md#sverify.errors.ConditionFailure.side) is (`--realizability`'s `"theorem"` and `"side"`). `engine_entry%` writes both from the theorem it is given, so they can't disagree with the proof.
- The honesty check: `unmodelled` lists the relational options at which the engine's table says more than the model reads, each pending a fact or a shim. Its proof `modelled`, by `decide +kernel`, holds only where the list is the table's own: it fails on an option the table adds and on one a fact or shim settles, so the list is kept current and only shrinks.
- The reported tables, which `EngineEntry.rows` derives once, read at `Boxes.Ambient.none`: [shims](../reference/types.Route.md#sverify.types.Route.shims), each shim with its cost; `executes`, where the engine runs (`"streaming"`, `"batch"`); `alsoProbed`, later versions the profile holds at; [missing](../reference/engines.Store.md#sverify.engines.Store.missing), functions the engine has no expression for; and `reruns`, what two runs give at options without an observation row. Where neither a row nor `reruns` says, the checker refuses a rerun with `rerun_unknown`. `ownVerdict` (whether a verdict under the engine's own semantics stands for its own run; `false` unless your package runs the SQL as written), `sameLibm`, `exactRuns` and `elemUlps` (the facts that the engine's doubles call the reference's `libm`, the theorem that covers its run of a plan on its exact route end to end, and its elementary functions' bounds in ulps, none negative) have no default on purpose: `engine_entry%` writes `false`, none and empty lists, so an entry that states nothing claims no bound. Without `sameLibm`, `elemUlps` must bound every elementary function of one argument except `sqrt`, which is correctly rounded. An `exp` bounded by more than 2 ulps gives a plan that calls it no bound. Count the portable profile's share of the `exp` entry as 1: the proof needs at most one ulp on each side, and the entry holds only the sum. `elemUlps` may leave out `logb`, `pow` and `atan2`, and a plan that calls one then has no bound.

An entry's [lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered) (`LoweredEntry`) holds how the engine's plans are lowered: the lowering, its cases of a function with a parameter, and the kind of exactness decision it selects, if any (`ExactKind`). An engine that selects `ExactKind.decimalAvg` gets each decimal `AVG` as `sverify_decimal_avg(SUM, COUNT)` in the plan it runs. It lists that name in `functions.extra`, and its writer renders the template that `--lowering-table` gives for it, each call by the engine's own entry.

The checker's per-plan answers read [lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered). Without it each is the cautious one: no plan is lowered exactly, none takes the exact route, and every check is written.

An entry with [lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered) proves that the cases of a function with a parameter are the lowering's (`familiesOf`), and in its field `lowers` that its engine lowers every plan by it, after the rewrite of the kind it selects (`Engine.LowersAs`). The engine's manifest prints that lowering, and an entry without one gives a manifest without one. `EngineEntry.runsOn` gives an engine that runs on another the other's lowering, for a proof that the two lower alike.

Every theorem an entry names is about its engine. A row or a claim about reruns is proved only by a theorem that sverify lists for its option (`rowTheorems`, `loweringTheorems`). `#check_engine_profiles` and the load of a manifest refuse any other, so a row that rests on a theorem of the engine's own counts as tested. The load also refuses a theorem about one engine, such as `Rel.spark_sound` or `Spark.partial_sums_fit`, for an engine with another lowering. `guardFree` and `marks`, by which the engine's writer leaves out checks, hold their proofs: `cited% t` writes the proof `t` and the name of the theorem it applies (`Engine.GuardFree`, `Profile.MarksUnchecked`). The claim of `guardFree` is about the entry's lowering, so an entry that states [lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered) over `engine_entry%` states `guardFree` too, `none` where its writer keeps every guard. `exactRuns`, `exactKeys` and a decision's theorem are names, and `#check_engine_profiles` refuses one that is no theorem, or whose statement isn't the field's claim of the entry (`EngineEntry.checkClaims`). `with_axioms%`, which a checker that prints manifests is built with, runs the same check. What `marks` takes as written is that the profile it names is what the writer writes.

`engine_entry% thm` builds an entry from the theorem `thm` alone, reading the engine and the side condition off its type. It refuses a theorem that does not state `Engine.Sound`, and a side condition that is no named predicate. Every engine is sound under the side condition `False`, so the checker prints the side an entry states. `#check_engine_profiles` also fails on an entry whose theorem rests on a `sorry` other than a generated proof the build left unchecked, or on an axiom outside sverify's [trusted base](trusted-base.md): Lean's three standard axioms and `FloatCode.exp_fin`. Where it lets a generated `sorry` through, `--build` reports the build unchecked.

`builtinEntries` holds DuckDB's, Polars's and Spark's entries. A checker computes every engine-wide fact over its own entries' tables (each entry's `EngineEntry.rows`): `substrait-check` over the built-in engines, a checker that a package builds over those and its own engine. These facts include `Epsilon.statsProvedOn`, `EngineRobust.signKeptOn`, and the `--options` and `--realizability` tables.

Toy SQL, the engine of [Build an engine plugin](build-an-engine-plugin.md), is the smallest example of a Lean side, in [`ToyEngine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/SubstraitCheckExamples/ToyEngine.lean). An engine that runs on one of sverify's own needs none: `sverify manifest derive` [writes the same manifest](#an-engines-manifest).

``` lean
-- docs/templates/engine/SubstraitCheckExamples/ToyEngine.lean
section
variable [Boxes.Ambient]

/-- toysql: DuckDB's engine under its own name. Its versions are DuckDB's, which its facts were
probed at. -/
def Engine.toy : Engine :=
  { Engine.duckdb {} rfl with
    name := "toysql",
    table := { Profile.duckdb.table {} with name := "toysql" },
    within := (Engine.duckdb {} rfl).within }

/-- Its run is DuckDB's, sound where the lowered plan does not raise. -/
theorem Engine.toy_sound : Engine.toy.Sound Engine.toy.NoRaiseSide :=
  fun hl hs => Engine.duckdb_sound hl hs

end

/-- toysql's registry entry, with DuckDB's rows (`duckdbRows`), and lowered as DuckDB is. No run
of Toy SQL's own SQL was compared with DuckDB's profile, so its own verdict stands for none. -/
def toysql : EngineEntry :=
  EngineEntry.runsOn { (engine_entry% Engine.toy_sound).withRows duckdbRows with
    ownVerdict := false } duckdbEntry fun _ => rfl

#check_engine_profiles [toysql]
```

It has three layers:

- `Engine.toy` is an `Engine`: the engine's name, its profile and table of options, its lowering [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) from a plan to the plan it runs, and its functions `impl`, with the proof [within](../reference/within.md#sverify.within) that those functions stay within the table. Toy SQL's takes all of them from DuckDB's.
- `Engine.toy_sound` states `Engine.Sound`: wherever the engine lowers a plan `r` to `r'` and the side condition holds of `r`, the rows `r'` computes with the engine's functions (`impl`) are a result the reference allows for `r`. The model evaluates `r'` with `impl`, built from the engine's facts, and does not run the engine. The side condition is part of the claim; Toy SQL's is `Engine.NoRaiseSide`, that the lowered plan does not raise.
- `engine_entry% Engine.toy_sound` writes the checker's entry from that theorem, as above, with DuckDB's rows, but for the claim that a verdict under its own semantics stands for its own run. `runsOn` takes over DuckDB's lowering, since Toy SQL's [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) is DuckDB's. `#check_engine_profiles` checks the entry's rows.

The package's Lean side requires this repository and proves its engine sound. It writes its entry with `engine_entry%` from that theorem and checks the entry with `#check_engine_profiles`.

`#check_engine_profiles` fails the build unless every theorem the entry's rows name exists and the rows are well-formed, within the core, consistent and evidenced. The package then builds a program of its own, `Substrait.Checker.checkerMain (builtinEntries ++ [its entry])`, a superset of `substrait-check`, which prints the engine's [manifest](#an-engines-manifest) (`lake run manifest ENGINE`). The package ships that file, its [Profile](../reference/engines.Profile.md#sverify.engines.Profile) names it, and sverify's own checker loads it. Start from [`SubstraitCheckExamples/DummyEngine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean), an engine with a profile, a lowering and a proof of its own.

[`templates/engine/outside/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/templates/engine/outside) is that package, without the template's modules (`DummyEngine.lean`, `ToyEngine.lean`), which it copies in. It holds a [`lakefile.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/outside/lakefile.lean) and its [`Main.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/outside/Main.lean). The lakefile requires substrait-lean by git and builds the checker `dummy-check` over `builtinEntries ++ [dummy, toysql]`. A package pins the requirement to a commit or tag; the template says [main](../reference/cli.main.md#sverify.cli.main):

``` lean
require «substrait-lean» from git
  "https://github.com/AlexanderNenninger/sverify" @ "main"
```

The build takes substrait-lean's generated entries as proved, as substrait-lean's plain `lake build` does (`engines/Sverify/Engines/Generated.lean`). Adding `` with NameMap.empty.insert `check_generated "true" `` checks their proofs too, as substrait-lean's CI does, and makes a cold build several times as long. Print a manifest you release from such a build: the checker counts the proofs of any other as tests. Inside the root package every module is in scope, so only a build outside it shows that an engine from outside resolves.

The [Outside engine workflow](https://github.com/AlexanderNenninger/sverify/blob/main/.github/workflows/outside-engine.yml) builds this package outside the workspace, with the requirement set to the commit under test, then runs `dummy-check`'s table modes and a fixture plan, prints both manifests, which sverify's own checker reads back, and checks that `sverify manifest derive` states the same for Toy SQL. It runs on pushes to [main](../reference/cli.main.md#sverify.cli.main) that change a Lean input, weekly and by hand.


## An engine that runs on another engine

The package [`templates/engine/toysql/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/templates/engine/toysql) is an engine from outside, from its SQL to a run. Toy SQL is the dialect that [Build an engine plugin](build-an-engine-plugin.md) reads, and its engine runs plans on DuckDB:

- its front-end reads Toy SQL under `semantics="toysql"` or `"portable"`;
- its [Profile](../reference/engines.Profile.md#sverify.engines.Profile) names the manifest that `sverify manifest derive duckdb toysql` writes: DuckDB's table, lowering, functions and versions, since an engine that runs on another reports that engine's versions ([What is proved for DuckDB](#what-is-proved-for-duckdb));
- its runner is DuckDB's, behind a token, and its store is DuckDB's.

Its tests verify a Toy SQL query under `semantics="toysql"` and run it on the engine.

<span id="the-translations-today"></span>


# Translations

Each engine reaches the portable semantics through a translation, a function from a plan to something the engine runs. Lean theorems prove the shims a translation applies. They also prove that the shimmed plan refines the portable semantics under the engine's profile (the theorems in [Engines](#engines)). The code that writes the shimmed plan for the engine, described below, is trusted and tested against `Rel.eval`.

Each engine's scalar functions come from its generated lowering table. Lean theorems prove the table's templates against the engine's profile (#2422, \#2520):

- `Lowering.duckdb_exact` for DuckDB;
- `Lowering.polars_exact` for Polars;
- `Lowering.spark_exact_except` for Spark, every entry but IEEE division.

The code that writes a template (`sverify/sql/lowering.py`, `sverify_polars/lowering.py`) stays trusted, as does the code that writes the relational operators. Branch (i) of [D77](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d77-what-an-engine-runs-and-what-its-soundness-states) evaluates those operators with each engine's own relational choices, decided on request ([Stated limits](trusted-base.md#stated-limits)). Each engine's translation:

| engine | translation | where |
|----|----|----|
| Polars | `sverify_polars.engine` (LazyFrame) | Python |
| DuckDB, Snowflake, Spark | [sverify.sql.to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) with a [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect) | Python |

A translation compensates for its engine where it can: an exact `SUM` through `DECIMAL(38,0)`, [canonical](../reference/types.Lenses.md#sverify.types.Lenses.canonical) doubles, explicit `NULLS FIRST/LAST`, guards that raise. Where it cannot, it refuses the plan ([UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError)). Each translation is tested to raise wherever it would differ: the tests compare it with `Rel.eval` (`lean_rows`) or another engine's rows, or expect a raised error. Guard elimination (`analysis/Sverify/Analysis/Guards.lean`) is the part already proved in Lean.


## Polars

Polars runs Lean's own serialisation of the checked plan, the plan as `substrait-check --write` writes it back out from the parsed `Rel` ([sverify.engines.plan.written_plan](../reference/engines.plan.written_plan.md#sverify.engines.plan.written_plan)). It also runs the delta plans of `--delta`, which use the same writer. `sverify_polars/engine.py` translates only that small, canonical form to a `LazyFrame`, and raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) on anything else. The translator does not go through Ibis's Polars backend, which would compile a different plan. It pins the semantics and takes no Polars defaults:

- Filters and join conditions keep a row only when the condition is TRUE. `and`/`or` are Polars's `&` and `|`, which are Kleene's ([`polars-kleene`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-kleene.json)). Equi-join keys never match on NULL. Semi joins keep the left rows with a TRUE match, and anti joins those without, so an anti join keeps a row whose key is NULL. Lean writes an outer join as a left join plus the unmatched right rows (an anti join), padded with NULLs.
- Rows come out in `Rel.eval`'s order. Joins are left-major, with a left join's padded row in its place, and windows emit their sorted order. Sorts are stable, so ties keep their input order, and `DISTINCT` keeps the first of each set of equal rows in place. `FetchRel` therefore takes the same rows as Lean, and the tests compare Polars with Lean row for row.
- Doubles compare, join, partition and sort with one zero and one NaN (`-inf < … < 0.0 < … < inf < NaN`), as the portable semantics reads the float codes. Sorts place NULLs as each key says. `DISTINCT` compares rows as `Value`s: NULLs are equal, and so are -0.0 and 0.0, and all NaNs.
- Aggregates (`aggregateEval`): one row per group, in order of first occurrence (or exactly one without `GROUP BY`), grouping as `DISTINCT` compares. Each measure skips NULLs and the rows its `FILTER` drops; `DISTINCT` measures keep the first of equal values. Integer `SUM` is exact and raises `IntegerOverflow` outside 64 bits. `SUM` and `AVG` of doubles are the exact sum and mean rounded once, whatever the order of the rows ([correctly rounded sums](../semantics/portable-semantics.md#aggregates-of-doubles)).
- Strings are sequences of Unicode scalar values: `character_length`, `strpos` and [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) count characters, and [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with a start below 1 keeps only the positions that exist. `LIKE` escapes with a backslash, and a trailing one stands for itself. `UPPER`, `LOWER` and regular expressions are black boxes in Lean; Polars computes regular expressions with Rust's `regex` crate ([polars-regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-regex.json)).
- [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) follow `core/Sverify/Core/Time.lean`: parts within a day are integer arithmetic on the microseconds, the calendar comes from chrono, and [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) is NULL outside the years chrono represents.
- Integers are unbounded in Lean. Polars computes on 128 bits, and a result outside 64 bits raises `IntegerOverflow`. Integer division and remainder truncate toward zero, as `Int.tdiv` and `Int.tmod` do (Polars's own operators floor).
- Runtime errors are the [Issue](../reference/types.Issue.md#sverify.types.Issue)s of `analysis/Sverify/Analysis/Safety.lean`: division by zero, `MIN / -1`, bad `POWER`s, out-of-range casts, regular expressions that do not compile, and calendar functions outside the portable profile's timestamps (0001-01-01 to 9999-12-31). Each expression carries a per-row flag for each one, masked by `CASE` as `Expr.issues` masks it. An operator raises the matching error when a flag is set on a row it evaluates. Polars runs filters where the plan puts them, so a filter guards the projections above it. `Rel.loose` models an engine that merges filters.
- Doubles divide by a reciprocal: Polars divides a column by a one-row divisor by multiplying with its reciprocal, which rounds differently ([polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json), [PL-3](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/PL-3.json)). sverify writes every divisor at the dividend's length, so that Polars divides exactly ([polars-exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exact-division.json)), also by a subnormal divisor, and a quotient adds no bound of its own. Under `semantics="polars"` the bound counts only a divisor Polars holds at the frame's height by itself (a grouping key, arithmetic over one, any divisor over at most one row: `Rel.polarsHeld`) as exact; every other division takes the reciprocal's bound, since `%` and `//` there mean Polars's own. A table's column is not one: a caller's frame or a partition can hold it as one value.

`engines/polars/tests/test_polars.py` runs every golden fixture (among them sorts, `DISTINCT`, semi, anti and outer joins, and the string and time functions), the window and rewrite queries of the other suites, and every delta plan of the example pipelines on both engines. It checks Polars against DuckDB as bags and against Lean's `Rel.eval` in order. Its targeted tests cover NULL join keys, three-valued filters, NULL and NaN order in windows, overflow, and each runtime error and its guards. The incremental-view tests run on both engines.

`python/tests/test_backends.py` runs every Ibis operation the coverage harness verifies on random tables, on Polars and DuckDB, against DuckDB running Ibis's own SQL. It also generates each operation's Snowflake SQL and runs its Spark SQL on a local Spark session. `test_text.py` and `test_time.py` run their edge cases on Polars, DuckDB and Spark.

The writer has known gaps. It gives virtual tables placeholder `i64` column types and writes `FetchRel`'s deprecated `offset`/`count`, and doubles in a virtual table come out as their integer codes. The translator refuses `lt` on strings and booleans; the model compares strings by code point ([portable semantics](../semantics/portable-semantics.md#strings)).


## DuckDB, through generated SQL

`engine="duckdb"` runs plans on [DuckDB](https://duckdb.org) as SQL that `sverify.sql.to_sql(plan, DUCKDB)` generates from them. Sverify does not use DuckDB's Substrait extension. Like Polars, DuckDB runs Lean's written plans over the tables of `con`, which are copied into a fresh in-process database for each run.

The SQL generator (`python/src/sverify/sql/`) reads Substrait JSON as `Parse.lean` does. It accepts exactly the plans `substrait-check` accepts, raises [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) on everything else, and writes SQL whose result is `Rel.eval`. The query spells out every semantic choice and leaves none to the engine:

- subqueries name their columns `c0, c1, …`;
- integers are `BIGINT`, and overflow raises;
- division and remainder truncate; on division by zero, `MIN / -1`, a bad `POWER` or `CAST(double AS BIGINT)`, the portable semantics raises (`Expr.issues` reports it, and `eval`'s value there is NULL), and so does the SQL;
- doubles have one zero and one NaN (`-inf < … < 0.0 < … < inf < NaN`) in comparisons, joins, partitions and sorts, and the SQL turns −0.0 into 0.0 wherever it could arise;
- every `ORDER BY` key says `NULLS FIRST`/`LAST`;
- filters keep only TRUE rows; semi and anti joins are `[NOT] EXISTS` over the rows where the condition is TRUE;
- `DISTINCT` groups by the same keys as a window partition, so equal means equal as `Value`s;
- aggregates group by the same keys as `DISTINCT`; a `DISTINCT` measure counts the first row of each value, integer `SUM` raises outside 64 bits, and a `SUM` or `AVG` of doubles is the engine's own, within the plan's bound of the portable profile's correctly rounded sum ([correctly rounded sums](../semantics/portable-semantics.md#aggregates-of-doubles));
- strings: lengths and positions count characters, a negative [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) start counts from the end unless the plan asks for `LEFT_OF_BEGINNING` (either way the start is normalized before it reaches the engine), and `LIKE` names its escape character;
- [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) use the engine's calendar functions where they agree with `core/Sverify/Core/Time.lean` (ISO weeks, `dow` from Sunday, milliseconds within the minute), and the SQL raises where the portable profile's calendar truncation fails;
- where the observation's [rows](../reference/io.Fact.md#sverify.io.Fact.rows) is `"sequence"`, an ordinal column carries Lean's list order below a `FETCH`, a window or a sort, so `LIMIT` and ties pick Lean's rows and a sorted result comes out in Lean's order. Under the default `rows="multiset"`, ties are open as `Rel.Allowed` leaves them. The sort's keys order the rows, and only a plan's last sort orders its result. A window node with two or more functions that read the order of tied rows numbers its rows once (`ROW_NUMBER` over the keys) and orders by that number, so the functions share one arrangement. `first`, `last`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) sort by their own keys.

Engine differences go through the hooks of a [Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect) (`sverify/sql/core/_base.py`). DuckDB's is `sverify_duckdb/dialect.py`.

`python/tests/test_sql.py` checks the generator. Every golden fixture and every delta plan of the incremental fixtures and example pipelines runs on DuckDB with random tables, and the results must agree with Lean's `Rel.eval` (row for row, in Lean's order, when `FETCH` or a window makes order matter). Its targeted tests cover engine traps: NULL join keys, three-valued logic, NULL ordering in windows, refused integer division, overflow, and NaN and signed zeros. The file keeps snapshots of the generated SQL in `python/tests/sql_snapshots/`. The incremental, window, rewrite and ASOF differential tests run on DuckDB too.


## Snowflake

Sverify itself holds no Snowflake writer or profile. The `sverify-snowflake` package in [`engines/snowflake/`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/snowflake/README.md) (`sverify[snowflake]`) brings the SQL writer, the profile (`semantics="snowflake"`), a [manifest](#an-engines-manifest) that names the theorems its Lean build proved, and a runner on a Snowflake connection. Its evidence is private. The checks in this section run the package's writer on an emulator, [fakesnow](https://github.com/tekumara/fakesnow).

`to_sql(plan, SNOWFLAKE)` (from `sverify_snowflake.dialect`, in `sverify[snowflake]`) writes checked plans and Lean delta plans as Snowflake SQL. Where Snowflake's documented behaviour differs from Lean, the SQL matches Lean:

- integers are `NUMBER(38,0)` and are checked against the 64-bit range; division and remainder truncate (through `MOD`, as `/` rounds to six decimals), and `CAST(double AS BIGINT)` truncates and raises out of range;
- timestamps are `TIMESTAMP_NTZ(6)`; weeks, days of the week and truncation to a week use the ISO functions, independent of the session's `WEEK_START`;
- backslashes and control characters in strings are escaped;
- every identifier is quoted, so create tables and columns with quoted lower-case names.

Where Snowflake can't match, the plan is refused ([UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError)), or the query raises when it would answer differently:

- [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) (`LISTAGG`) is refused, by [verify](../reference/verify.md#sverify.verify) under `semantics="snowflake"` too: over no values Snowflake gives an empty string, where Lean gives NULL.
- Snowflake tables have no row order, so the writer refuses Lean's list order ([row_ordinal](../reference/sql.Dialect.md#sverify.sql.Dialect.row_ordinal)), which `rows="sequence"` asks for.
- Under `rows="sequence"`, a window over ties is refused, unless a report whose [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) is True has it written with its sort keys alone ([Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql)). A `FETCH` stays refused.
- A `SUM` or `AVG` of doubles runs natively, within the plan's bound of the portable profile's correctly rounded sum ([correctly rounded sums](../semantics/portable-semantics.md#aggregates-of-doubles)). Over a moving window frame, the writer adds the frame's values anew ([window_float_sum](../reference/sql.Dialect.md#sverify.sql.Dialect.window_float_sum)).
- Interval-valued expressions (`ts1 - ts0`) are refused: Snowflake has no interval type.

Time columns must be `TIMESTAMP_NTZ`, and string columns must have no collation.

`python/tests/test_sql_snowflake.py` snapshots the SQL for every fixture and delta plan, and parses it with sqlglot's Snowflake parser. It runs that SQL on [fakesnow](https://github.com/tekumara/fakesnow) against Lean's `Rel.eval`, along with sorts, `DISTINCT`, aggregates, semi, anti and outer joins and string functions. fakesnow emulates Snowflake on DuckDB, so these tests check the SQL and say nothing about Snowflake's behaviour. The same checks run on a real account when `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, a credential (`SNOWFLAKE_PASSWORD`, `SNOWFLAKE_AUTHENTICATOR` or `SNOWFLAKE_PRIVATE_KEY_FILE`) and `SNOWFLAKE_WAREHOUSE`/`DATABASE`/`SCHEMA` are set.


## Spark

`to_sql(plan, SPARK)` (from `sverify_spark.dialect`) writes checked plans and Lean delta plans as Spark SQL, for Spark 4 and Databricks SQL. With the `spark` extra, `sverify.engines.run(con, node.internal_plan, "spark")` runs a node's plan over a connection's tables on a local session, or on a session passed as the engine. The session needs the settings of `SPARK_CONF`:

- ANSI mode (`spark.sql.ansi.enabled`), without which an overflow wraps around and a bad cast gives NULL;
- a pinned time zone;
- NTZ timestamps;
- case-sensitive names;
- backslash escapes in string literals;
- for a time of day, `spark.sql.timeType.enabled`;
- `InferFiltersFromConstraints` in `spark.sql.optimizer.excludedRules`, without which a proved join can overflow on a row it drops.

The SQL matches Lean where Spark differs:

- integers are `BIGINT`; division is `div` (`/` gives a double) and remainder `%`, both truncating; a `SUM` adds `DECIMAL(38,0)` values, since Spark raises when a partial sum overflows even if the total fits;
- doubles divided by zero raise, as the portable semantics does (`on_division_by_zero` = ERROR); under ANSI, IEEE division (`on_division_by_zero` = `IEEE`) raises at a zero divisor of either sign too, where IEEE gives ±inf or NaN ([spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), ruling 161); `CAST(double AS BIGINT)` is range-checked first (Spark saturates at 2⁶³); `FLOOR` and `CEIL` (which return `BIGINT`) keep NaN, ±inf and large values;
- timestamps are `TIMESTAMP_NTZ` and intervals `INTERVAL DAY TO SECOND`; [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) returns a time-zone timestamp, so truncation is computed on `TIMESTAMP_NTZ` and `DATE` values;
- backslashes and control characters in strings are escaped, and every identifier is quoted with backticks.

Spark refuses `rows="sequence"`, as Snowflake does, since its tables have no row order. It also refuses `POWER` of doubles, which is Java's `StrictMath.pow`: its rounding is not the model's `pow`, and `power(±1, ±∞)` is NaN there, where C's gives 1.

String columns must use the default `UTF8_BINARY` collation (code point order).

`engines/spark/tests/test_sql_spark.py` snapshots the SQL and parses it with sqlglot's Spark parser. On a local Spark session, it runs the Snowflake suite's queries, the hooks, and [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part)/[date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) at the calendar's edges against `Rel.eval`. `test_backends.py` runs every coverage case there. The session needs a JVM (Java 17 or 21: `JAVA_HOME` or `java` on `PATH`); without one, the Spark tests are skipped. `poe test-spark` runs them.

<span id="decimals-27"></span>


## Decimals

The portable semantics computes a `DECIMAL(p, s)` as its unscaled integer, exactly, and raises where a result needs more than `p` digits. `substrait-check --write` writes decimal plans back as Substrait's own typed calls and casts, and refuses any it cannot (a plan whose written form does not parse back to the same `Rel`).

Of the SQL dialects, DuckDB and Spark run decimal plans ([Dialect.decimals](../reference/sql.Dialect.md#sverify.sql.Dialect.decimals)), and Snowflake refuses them. [Spark as a profile](#spark-as-a-profile) covers Spark's decimals. Polars runs decimal plans too ([Decimals on Polars](#decimals-on-polars)). DuckDB computes `+`, `-` and `×` exactly, and rounds half away from zero when a cast drops decimal places, as the portable semantics does. Its translation compensates where DuckDB differs:

| Portable | DuckDB by itself | Translation |
|----|----|----|
| a result has the plan's `DECIMAL(p, s)` | its own result types | `CAST(… AS DECIMAL(p, s))` around each operation |
| `×` is exact up to 38 digits | `DECIMAL(15, 2) × DECIMAL(15, 2)` is a `DECIMAL(18, 4)`, which overflows | the left operand is cast to `DECIMAL(38, s)` first |
| decimal → integer truncates toward zero | rounds half away from zero | `CAST(TRUNC(x) AS BIGINT)` |
| decimal → double is correctly rounded | at 2.0.0 its own cast can round twice (2.0.1 does not) | `CAST(CAST(x AS VARCHAR) AS DOUBLE)` |
| `SUM` has ten more digits | `DECIMAL(38, s)` | cast to `DECIMAL(p + 10, s)` |
| `AVG` is a `DECIMAL(p + 4, s + 4)`, rounded half away from zero | a `DOUBLE` | `SUM` and `COUNT` divided in `HUGEINT`, rounded half away from zero, cast back to the decimal |

On decimals `Profile.duckdb` states the values of the SQL these compensations write (ruling 185, [\#1985](https://github.com/AlexanderNenninger/sverify/issues/1985)). The compensations are tested against `Rel.eval` (`tests/test_ibis_decimal.py`), and no theorem covers them.


### Decimals on Polars

Polars computes every `+`, `-`, `×` and `/` of decimals as a `Decimal(38, max(s₁, s₂))`, rounds half to even, and averages to a `Float64` ([polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json), [polars-decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json)). `sverify_polars.expr` keeps each value in the plan's `Decimal(p, s)` and computes the rest on the unscaled values (`to_physical`, an `Int128`):

| Portable | Polars by itself | Translation |
|----|----|----|
| a result of more than `p` digits raises | raises past 38 digits | checks `p` (`fit_decimal`) |
| `×` is exact at scale `s₁ + s₂` | rounds to `max(s₁, s₂)`, half to even | the product of the unscaled values, where it fits `p` digits |
| a smaller scale rounds half away from zero | half to even | `decimal_round_half_away` (`Polars.decimal_round_half_away`) |
| `AVG` is a `DECIMAL(p + 4, s + 4)`, half away from zero | a `Float64` | `SUM` and `COUNT`, divided by `decimal_div_half_away` (`Polars.decimal_div_half_away`) |
| `SUM` of no values is NULL | 0 | `sum_empty_null` |
| a double becomes `x · 10ˢ`, rounded once, then half away from zero | the same product, half to even | `round_half_away` on the product; a scale over 22, where Polars's `10ˢ` is inexact, is refused |
| decimal → double is correctly rounded, → integer truncates, comparisons are exact | the same | native |

`engines/polars/tests/test_polars_decimal.py` runs each operation's written plan on Polars and on DuckDB against `Rel.eval`, and the 40 proved catalogue queries with decimal columns run on Polars (`catalogue/status.json`).


### `MIN` and `MAX` of doubles on Polars

The portable semantics orders doubles by their codes: NaN above `+∞`, one zero. On the streaming engine, Polars's `min` and `max` differ in aggregates and over windows. They skip NaN unless every value is NaN ([polars-min-max-nan](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-nan.json)), and they keep whichever zero `f64::min` picks ([polars-min-max-zero](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-zero.json)):

| Portable | Polars by itself | Translation |
|----|----|----|
| `MIN` is NaN only when every value is NaN | the same | native, up to one zero (`Polars.min_ignore_nan`) |
| `MAX` of a group with a NaN is NaN | skips NaN | `max_nan_greatest`: NaN where the group holds one (`Polars.max_nan_greatest`) |
| `MIN` and `MAX` of `0.0` and `-0.0` are a zero | `-0.0` for `min` on macOS arm64, a member of the class | native (D47 rule 1, as amended) |
| no values give NULL | the same | native |

`engines/polars/tests/test_polars_shims.py` runs grouped, global, filtered, `DISTINCT` and windowed `MIN` and `MAX` of these cases on Polars, DuckDB and `Rel.eval`.
