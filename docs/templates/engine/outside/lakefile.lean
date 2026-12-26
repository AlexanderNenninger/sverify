import Lake
open Lake DSL

/-! An engine from outside, as a package of its own: it requires substrait-lean
by git, holds its engine's module (`DummyEngine.lean`, the template
`SubstraitCheckExamples/DummyEngine.lean` copied), and builds a checker over
`builtinEntries ++ [its entry]`. The `Outside engine` workflow
(`.github/workflows/outside-engine.yml`) builds this file with the revision
set to the commit under test. -/

package «dummy-engine»

/-- substrait-lean at a commit; pin a commit or tag. Its generated lowering
and lift entries are taken as proved, as in a plain `lake build` of
substrait-lean; ``with NameMap.empty.insert `check_generated "true"`` checks
their proofs too, as its CI does, at the cost of most of a cold build. -/
require «substrait-lean» from git
  "https://github.com/AlexanderNenninger/sverify" @ "main"

lean_lib DummyEngine

/-- A dialect's engine over DuckDB's (`ToyEngine.lean`, the template's
`SubstraitCheckExamples/ToyEngine.lean` copied). -/
lean_lib ToyEngine

/-- The checker: `substrait-check` with the engine added. -/
@[default_target]
lean_exe «dummy-check» where
  root := `Main

/-- `lake run manifest ENGINE`: the manifest the built checker prints for an
engine of this package (`dummy`, `toysql`), on stdout, for the plugin's Python
half to ship. Run `lake build` first. -/
script manifest (args) do
  let exe := (← getWorkspace).root.binDir / "dummy-check"
  let out ← IO.Process.output { cmd := exe.toString, args := #["--manifest"] ++ args.toArray }
  IO.print out.stdout
  IO.eprint out.stderr
  return out.exitCode
