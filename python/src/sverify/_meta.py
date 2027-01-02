"""What this sverify is: its installed version and the checker protocol it
speaks (#730: below the checker and the reports that record them).

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

import re
from collections.abc import Iterable
from importlib.metadata import PackageNotFoundError, version

try:
    VERSION: str = version("sverify")
except PackageNotFoundError:  # a source tree without an install
    VERSION = "0+unknown"

#: The checker protocol this sverify speaks: `protocol` in `SubstraitCheck.lean`,
#: bumped with it whenever a mode's output changes shape, sverify starts reading
#: a new key or row of it, the plans the checker writes change (#3843), or a
#: proof is corrected so that a verdict changes (#4990).
PROTOCOL = 37

#: The plugin interface revision: what `EnginePlugin` takes and what an engine
#: package imports from sverify. A plugin states the revision it is built for
#: (`EnginePlugin.built_for`), and the loader takes it where it lies between
#: `PLUGIN_API_OLDEST` and this (#5001). Bump it with every change a plugin
#: could see (ruling 416). A new member is additive only if a plugin without
#: it behaves as before, nothing is claimed for it, and its default is the
#: conservative reading. A member whose absence would weaken a check, or a
#: change to what an existing member means, bumps it. The changes between two
#: releases share one bump.
#: 19: `Runner.run_version`, without which a run on an engine whose version
#: only a connection tells skipped D70's check (#4992), and
#: `EnginePlugin.built_for` (#5001). `Runner.refuse_plan` is additive: a
#: runtime without it is refused nothing at the route, as before (#4359).
#: 20: `ProfilePlugin.default` is gone; `SVERIFY_ENGINE` names the default
#: engine (#5003). The record is `EnginePlugin`, keyword-only, registered
#: under `sverify.engines`, where its types are public (#5004).
#: `Dialect.refusals` moved into `EnginePlugin.refuses`, and
#: `Profile.refuse` is `refuse_plan` (#5005). `Runtime` is split into `Runner`
#: and `Store`, and `fired_check` is the runner's (#5006). `Store` also has
#: `memory_limit_error` and `in_place`, asked of the engine a run or a view is
#: on, and `content_digest` and `filter_rows`, asked only of DuckDB's store
#: (`_store.sql_store`): the core did all four in DuckDB itself (#3396).
#: A window frame in a key of `refuses` is additive: no plugin had one (#5669).
#: `Store.where_refusal` is additive, asked only of DuckDB's store: a store
#: without it refuses every `where` of a source, the conservative reading (#5740).
#: `Dialect.canon_key` is additive: a dialect without it writes its sort and
#: partition keys as before (#6160).
#: `Store.refuse_plan` is additive: a store without it refuses no plan, as
#: before, and a view it should have refused stops at a refresh and stores
#: nothing wrong (#6045).
#: `Store.refuse_uncompared` is additive: a store without it refuses no column
#: at the first refresh, as before, and one that its engine can't compare stops
#: a later refresh and stores nothing wrong (#6663).
#: `EnginePlugin.functions`, `window_functions` and `guards`, and `Profile.settings`,
#: `context_fact` and `context_refused`, are gone: the engine's checker or
#: manifest states them (`EngineEntry` in Lean, #5011).
#: 21: `Runner.read_settings` answers for every setting the profile assumes. A setting
#: without a value counts as a differing one, and an engine with settings and no reader is
#: refused (ruling 687).
#: 22: what the manifest states, Python states no more (#6904, ruling 688): `Profile.checker`,
#: `versions`, `version_range` and `floor_division` are gone, and `EnginePlugin.refuses`
#: takes only window frames. `Runner.refuse_plan` is asked beside a dialect's. The optional
#: fields of `Profile`, `SQLFrontEnd` and `Lifted` are keyword-only.
PLUGIN_API = 22

#: The oldest revision a plugin may be built for. It goes up only where
#: something a plugin relied on is removed or changes meaning, which a 1.x
#: release does one minor release after deprecating it (F423), with a note in
#: `docs/upgrading.md`. 19 was the first revision with `built_for`, 20 drops
#: `ProfilePlugin.default` (#5003) and renames the record (#5004), and 22 takes the
#: manifest's facts out of the record (#6904).
PLUGIN_API_OLDEST = 22

#: The column of a weighted table that holds each row's copies (int64),
#: negative for a change that deletes them (`sverify._weighted`): part of the
#: plugin interface (`sverify.engines.parts.WEIGHT`).
WEIGHT = "__weight"


def release(v: str) -> tuple[int, int, int] | None:
    """A version's (major, minor, patch): `(2, 0, 1)` for "2.0.1", "v2.0.1"
    or "py-2.0.1rc1"; None where it has no major and minor. A pre-release
    reads as its release, so "2.0.0rc1" is in range and warns as unprobed."""
    m = re.match(r"(?:py-|v)?(\d+)\.(\d+)(?:\.(\d+))?", v)
    return None if m is None else (int(m[1]), int(m[2]), int(m[3] or 0))


def fresh(base: str, taken: Iterable[str]) -> str:
    """`base`, or `base` with a number added: a name for a temporary column that
    none of `taken`, the user's columns beside it, has (#4322). Names are compared
    without case, as DuckDB and Spark do."""
    names = {n.lower() for n in taken}
    name, i = base, 1
    while name.lower() in names:
        name, i = f"{base}_{i}", i + 1
    return name
