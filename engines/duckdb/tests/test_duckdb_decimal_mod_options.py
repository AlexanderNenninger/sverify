"""SQL writes a decimal remainder as the truncated one, a zero divisor an error
(`DecOp("mod")`): a plan that asks for `division_type` FLOOR or
`on_division_by_zero` NULL is refused, not written as the default (#4357)."""

import json

import ibis
import pytest

from sverify.ibis_substrait import to_substrait
from sverify.sql import Unsupported
from sverify.sql.core._base import to_sql
from sverify_duckdb.dialect import DUCKDB

T = ibis.table({"a": "decimal(2, 0)", "b": "decimal(2, 0)"}, name="t")


def _plan(options: list[dict]) -> str:
    plan = to_substrait(T.select(r=T.a % T.b))

    def walk(o: object) -> None:
        if isinstance(o, dict):
            if "scalarFunction" in o:
                o["scalarFunction"]["options"] = options
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(plan)
    return json.dumps(plan)


def test_the_default_options_write_the_truncated_remainder() -> None:
    assert "%" in to_sql(_plan([]), DUCKDB)


@pytest.mark.parametrize(
    "option",
    [
        {"name": "division_type", "preference": ["FLOOR"]},
        {"name": "on_division_by_zero", "preference": ["NULL"]},
    ],
)
def test_an_option_the_remainder_lacks_is_refused(option: dict) -> None:
    with pytest.raises(Unsupported, match="DECIMAL"):
        to_sql(_plan([option]), DUCKDB)
