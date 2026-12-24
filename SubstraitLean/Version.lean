/-!
# sverify's version

The version this checker is built at, beside the hash of its sources in a manifest's header
(`Manifest.Model`): a person reads the version, and the checker compares the hash.
`python/scripts/release/set_version.py` writes the line with every other version. Only the
checker's `Main.lean` imports this module, so a version bump rebuilds nothing else.
-/

namespace Substrait

def sverifyVersion : String := "0.13.0.dev0"

end Substrait
