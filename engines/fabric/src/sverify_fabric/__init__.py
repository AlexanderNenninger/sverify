"""The Fabric Warehouse for sverify (#3016): T-SQL read as the Warehouse
computes it (`sverify_fabric.sql`), registered as the `ProfilePlugin`
`PLUGIN` under the entry-point group `sverify.profiles`, with the dialect
`tsql`.

The Warehouse has no Lean profile, runner or writer: sverify reads its SQL
and verifies the plan under the portable semantics (ruling F370, C4).
"""

from __future__ import annotations

from importlib.metadata import version as _version

from sverify import profiles as _profiles

# An engine built from main beside PyPI's sverify of the same version number
# fails deep inside sverify with a TypeError (#1585): check the interface first.
if getattr(_profiles, "PLUGIN_API", None) != 18:
    raise ImportError(
        f"{__name__.replace('_', '-')} {_version(__name__.replace('_', '-'))} "
        f"needs a sverify of its own build, found sverify {_version('sverify')}: "
        "install both from the same release (`pip install -U sverify sverify-fabric`)"
    )

from sverify.profiles import ProfilePlugin, SQLFrontEnd
from sverify_fabric.sql import ASSUMES, MSSQLType, lift_tsql

PLUGIN = ProfilePlugin(
    "fabric",
    title="Fabric Warehouse",
    sql=SQLFrontEnd("tsql", lift_tsql, assumes=ASSUMES, types=MSSQLType),
)
