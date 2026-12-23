"""The Fabric Warehouse for sverify (#3016): T-SQL read as the Warehouse
computes it (`sverify_fabric.sql`), registered as the `ProfilePlugin`
`PLUGIN` under the entry-point group `sverify.profiles`, with the dialect
`tsql`.

The Warehouse has no Lean profile, runner or writer: sverify reads its SQL
and verifies the plan under the portable semantics (ruling F370, C4).
"""

from __future__ import annotations

from sverify.profiles import ProfilePlugin, SQLFrontEnd
from sverify_fabric.sql import ASSUMES, MSSQLType, lift_tsql

PLUGIN = ProfilePlugin(
    "fabric",
    title="Fabric Warehouse",
    sql=SQLFrontEnd("tsql", lift_tsql, assumes=ASSUMES, types=MSSQLType),
    built_for=20,
)
