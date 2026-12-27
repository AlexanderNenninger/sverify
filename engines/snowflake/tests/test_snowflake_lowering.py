"""The templates of Snowflake's generated lowering, as its checker exports them
(`--lowering-table`, #2979)."""

from __future__ import annotations

import json
import subprocess

import pytest

import sverify_snowflake
from sverify.sql.lowering import render_template

CHECKER = sverify_snowflake.checker()
pytestmark = pytest.mark.skipif(CHECKER is None, reason="no Snowflake checker built")


@pytest.fixture(scope="module")
def table() -> dict:
    out = subprocess.run([str(CHECKER), "--lowering-table"], capture_output=True, check=True)
    return json.loads(out.stdout)


def test_the_checker_exports_each_engines_templates(table: dict) -> None:
    """Snowflake's stand beside those of sverify's own engines."""
    names = {e["fn"]: e["arity"] for e in table["snowflake"]}
    assert names == {
        "neg": 1, "add": 2, "sub": 2, "mul": 2,
        "fadd": 2, "fsub": 2, "fmul": 2, "fdiv": 2, "fdivIeee": 2,
    }  # fmt: skip
    assert {"on", "polars", "spark", "snowflake_families", "snowflake_renderings"} <= set(table)


def test_an_integer_template_writes_the_range_check_alone(table: dict) -> None:
    """It names the sum three times, as `SnowflakeDialect.checked` does, so a nested sum
    grows no faster."""
    add = next(e["template"] for e in table["snowflake"] if e["fn"] == "add")
    sql = render_template(add, ["a", "b"], lambda m, x: "fail", repr, str)
    lo, hi = -(2**63), 2**63 - 1
    # The spelling is the renderer's; what counts is the check and its three sums.
    assert sql.count("a") - sql.count("fail") == 3, sql
    assert str(lo) in sql and str(hi) in sql and "IS NOT NULL" not in sql, sql
