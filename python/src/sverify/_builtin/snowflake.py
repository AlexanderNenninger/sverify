"""Snowflake's SQL dialect (`sverify.sql.snowflake`), a writer-only record.
A package that brings Snowflake's profile registers a record of its own,
which replaces this one whole (`sverify.profiles.plugins`).
"""

from __future__ import annotations

import re
from typing import Any

from sverify._unsupported import RANGE_GUARD, SNOWFLAKE_OUT_OF_TREE
from sverify.profiles import ProfilePlugin


def _dialect() -> Any:
    from sverify.sql.snowflake import SNOWFLAKE

    return SNOWFLAKE


#: Snowflake's error for `raise_`'s guard, a failed cast that quotes the
#: string (`sverify.sql.snowflake`), within the first line of its text: the
#: guard writes `sverify: <message>: <value>`. The value is data, so only the
#: message is kept.
_FIRED = re.compile(r"\A[^\n]{0,120}?\bvalue 'sverify: (?P<message>[^:\n']+): ")


def _fired_check(error: BaseException) -> str | None:
    m = _FIRED.match(str(error))
    return m["message"] if m else None


PLUGIN = ProfilePlugin(
    "snowflake",
    title="Snowflake",
    dialect=_dialect,
    refuses={
        "sverify_raise": (
            "Snowflake's SQL of the date guards grows past what it runs: a date from "
            "columns writes 208 MB of nested CASEs",
            SNOWFLAKE_OUT_OF_TREE,
        )
    },
    guards=(RANGE_GUARD,),
    fired_check=_fired_check,
)
