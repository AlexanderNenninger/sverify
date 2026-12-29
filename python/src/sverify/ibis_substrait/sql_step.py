"""The relation of a `sverify.sql` step, which the pruning (`prune`) and the
relation rules (`relations`) both read.

Part of the Ibis producer (`sverify.ibis_substrait`).
"""

from __future__ import annotations

from typing import Optional

import ibis.expr.operations as ops
from ibis.common.collections import FrozenOrderedDict
from ibis.common.typing import VarTuple
from ibis.expr.schema import Schema


class SQLModel(ops.Relation):
    """A SQL query over named input relations (`sverify.sql`): the query reads
    each input by its name in `names`. The SQLGlot lift (`sverify.sql_lift`)
    plans it, as DuckDB's SQL (`dialect`, None meaning DuckDB), with the
    `semantics` profile (None meaning `"portable"`, #411)."""

    query: str
    inputs: VarTuple[ops.Relation]
    names: VarTuple[str]
    schema: Schema
    dialect: Optional[str] = None  # noqa: UP045 - Ibis's annotations need Optional
    semantics: Optional[str] = None  # noqa: UP045
    values = FrozenOrderedDict()
