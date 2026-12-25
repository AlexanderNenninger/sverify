import SubstraitLean.Manifests

/-!
# Which model a manifest's claims were made against

A library of its own, since Lake builds it again whenever a Lean source changes (`leanSources` in
the lakefile), also where only a comment did and no other module is built again (#5592).
-/

namespace Substrait

/-- The sources of sverify's model and of its engines, by module (`model_sources%`). -/
def modelSources : String := model_sources%

/-- Which model a manifest's claims were made against, for the sverify at `version`: the SHA-256 of
`modelSources`. -/
def modelAt (version : String) : Manifest.Model :=
  { hash := Digest.sha256 modelSources, sverify := version }

end Substrait
