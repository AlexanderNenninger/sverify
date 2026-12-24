"""`to_sql` writes the same text for one plan in every process (#5460).

A set iterated in the writer numbers a window's bound columns in an order that
depends on Python's hash seed. The SQL means the same, but generated SQL is
kept in a repository, compared by dbt and keyed in caches by its text.
"""

import os
import subprocess
import sys
import textwrap

import pytest

SCRIPT = textwrap.dedent(
    """
    import ibis
    import sverify as sv
    from sverify.sql import to_sql

    t = ibis.table({"id": "int64", "x": "float64", "k": "int64"}, name="t")
    rolling = ibis.window(order_by=t.id, preceding=2, following=0)
    plans = [
        t.mutate(m=t.x.mean().over(rolling)),
        t.mutate(
            m=t.x.mean().over(rolling), s=t.x.sum().over(rolling), n=t.x.count().over(rolling)
        ),
        t.mutate(
            m=t.x.mean().over(ibis.window(group_by=t.k, order_by=t.id)),
            r=ibis.row_number().over(order_by=t.id),
        ),
    ]
    for plan in plans:
        internal = sv.verify(plan, on_inferred="ignore").internal_plan
        for dialect in ("duckdb", "spark"):
            print(to_sql(internal, dialect))
    """
)


def _text(seed: int) -> str:
    env = {**os.environ, "PYTHONHASHSEED": str(seed), "SVERIFY_CACHE": "off"}
    return subprocess.run(
        [sys.executable, "-c", SCRIPT],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    ).stdout


@pytest.mark.parametrize("seeds", [(1, 2), (3, 4)])
def test_a_plans_sql_does_not_depend_on_the_hash_seed(seeds):
    first, second = (_text(s) for s in seeds)
    assert first == second
