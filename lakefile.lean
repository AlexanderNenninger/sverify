import Lake
open Lake DSL

/-- `lake -R -Kcheck_generated=true build` checks the proofs of the generated
lowering and lift entries; a plain `lake build` takes them as proved, which
saves most of a cold build (`engines/Sverify/Engines/Generated.lean`). CI, the Wheels
workflow, `poe qa` and the wheel's build hook set it, so every PR and every
release checks every entry. `-R` is needed whenever the value changes: Lake
keeps the configuration of the last `-R`. -/
def checkGenerated : Bool := get_config? check_generated == some "true"

package «substrait-lean»

require «sverify-core» from "core"
require «sverify-analysis» from "analysis"
require «sverify-frontend» from "frontend"
require «sverify-engines» from "engines"
require «sverify-substrait» from "engines/substrait"
/-- The engine packages with generated modules (DuckDB's lowering and lift,
Polars's lowering, Spark's lowering and lift) read `check_generated` from the
options they are required with. -/
require «sverify-polars» from "engines/polars" with
  NameMap.empty.insert `check_generated (if checkGenerated then "true" else "false")
require «sverify-spark» from "engines/spark" with
  NameMap.empty.insert `check_generated (if checkGenerated then "true" else "false")
require «sverify-duckdb» from "engines/duckdb" with
  NameMap.empty.insert `check_generated (if checkGenerated then "true" else "false")

/-- The files whose hashes `model_sources%` and `checker_sources%` read while they compile: each
package's sources and lakefile, this package's, and the toolchain and the manifest. What needs this
target is built again when one of them changes (#5592); Lake knows no other way that a module
reads a file. -/
target leanSources pkg : Unit := do
  let dirs := #["core", "analysis", "frontend", "engines", "engines/substrait", "engines/duckdb",
    "engines/polars", "engines/spark"]
  let mut jobs : Array (Job Unit) := #[]
  for dir in dirs.map (· ++ "/Sverify") ++ #["SubstraitLean"] do
    jobs := jobs.push ((← inputDir (pkg.dir / dir) false (·.extension == some "lean")).map fun _ => ())
  for file in (dirs.map (· ++ "/lakefile.toml") ++ dirs.map (· ++ "/lakefile.lean")) ++
      #["lakefile.lean", "Main.lean", "SubstraitCheck.lean", "SubstraitModel.lean", "lean-toolchain",
        "lake-manifest.json"] do
    if ← (pkg.dir / file).pathExists then
      jobs := jobs.push ((← inputBinFile (pkg.dir / file)).map fun _ => ())
  return Job.mixArray jobs

@[default_target]
lean_lib SubstraitLean

/-- The hash of the model's sources, built again whenever a source changes. -/
lean_lib SubstraitModel where
  needs := #[leanSources]

/- Across packages a library claims every module under its root's prefix,
which is why each package has a root of its own (`Sverify.Core`,
`Sverify.Analysis`, `Sverify.Frontend`, `Sverify.Engines`, `Sverify.DuckDB`,
`Sverify.Polars`, `Sverify.Spark`, `Sverify.Substrait`) and none is rooted at `Sverify` alone. The
generated modules (the lowerings and the lifts) are their engines' packages', each of which
applies `check_generated` to them. -/

/-- The checker's modes as a library, `Substrait.Checker.checkerMain`, so a
package with an engine of its own can build a checker over
`builtinEntries ++ [its entry]`. -/
lean_lib SubstraitCheck

/-- An engine profile added from outside, as another package adds one: a
test, built by `lake build`, not part of `substrait-check`. -/
@[default_target]
lean_lib SubstraitCheckExamples where
  srcDir := "docs/templates/engine"
  globs := #[.submodules `SubstraitCheckExamples]

@[default_target]
lean_exe «substrait-check» where
  root := `Main
  needs := #[leanSources]
