"""SQL strings bound to an Ibis backend, and the Ibis producer's refusal fields.

#3577: `Table.sql` and `Backend.sql` hold the backend's own SQL (Ibis
transpiles a `dialect=` query into it), so the producer reads them in the
dialect of the backend's engine, under the semantics the plan is written for,
and refuses a backend whose engine has no SQL front-end, or semantics its
front-end does not read. Tables bound to no
backend keep `SQL_DIALECT`, as `sverify.sql` does.

#3580: the producer's refusals fill `issue`, `construct` and `hint`, name the
call the user writes, and end with one exit.
"""

from __future__ import annotations

from typing import Any

import ibis
import ibis.expr.operations as ops
import pytest

from sverify import _plugins
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import relations, to_substrait
from sverify.plan_json import ProducerUnsupported

T = ibis.table({"a": "int64"}, name="t")


class _Backend:
    """What the producer reads of an Ibis backend: its name and its tables' schemas."""

    def __init__(self, name: str) -> None:
        self.name = name
        if name == "duckdb":  # sverify reads a DuckDB table's declared types
            duckdb = pytest.importorskip("duckdb")
            self.con = duckdb.connect()
            self.con.execute("CREATE TABLE t (a BIGINT)")

    def get_schema(self, table: str) -> ibis.Schema:
        return T.schema()


def _bound(name: str, backend: Any) -> ops.DatabaseTable:
    schema = T.schema()
    return ops.DatabaseTable(name=name, schema=schema, source=backend, namespace=ops.Namespace())


def _view(parent: Any, query: str) -> ibis.Table:
    """`parent.alias("v").sql(query)`, built as Ibis builds it, without a live backend."""
    aliased = ops.AliasedRelation(parent=parent, name="v")
    schema = relations.sql_view_schema(aliased, query)
    return ops.SQLStringView(parent=aliased, query=query, schema=schema).to_expr()


@pytest.fixture
def lifts(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The (semantics, dialect) of each lift of a SQL string."""
    seen: list[tuple[str, str]] = []
    real = relations._lift

    def spy(query: str, tables: Any, semantics: str = "portable", dialect: str = "duckdb") -> Any:
        seen.append((semantics, dialect))
        return real(query, tables, semantics, dialect)

    monkeypatch.setattr(relations, "_lift", spy)
    return seen


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
def test_a_view_on_duckdb_is_read_as_duckdb_under_the_plans_semantics(lifts, semantics) -> None:
    view = _view(_bound("t", _Backend("duckdb")), "SELECT a + 1 AS b FROM v")
    lifts.clear()
    to_substrait(view, semantics)
    assert lifts == [(semantics, "duckdb")]


def test_a_transpiled_view_is_read_as_the_text_ibis_stores(monkeypatch) -> None:
    """`Table.sql(query, dialect="postgres")` stores SQLGlot's transpilation
    into the backend's SQL, and only that (SG-2): the producer reads the
    stored text, the SQL the backend runs, in the backend's dialect."""
    import sqlglot as sg

    (stored,) = sg.transpile("SELECT a::TEXT AS b FROM v", read="postgres", write="duckdb")
    seen: list[tuple[str, ...]] = []
    real = relations._lift

    def spy(query: str, tables: Any, *read: str) -> Any:
        seen.append((query, *read))
        return real(query, tables, *read)

    monkeypatch.setattr(relations, "_lift", spy)
    to_substrait(_view(_bound("t", _Backend("duckdb")), stored), "duckdb")
    # The view's schema, built outside a plan, then its plan.
    assert seen == [(stored, "portable", "duckdb"), (stored, "duckdb", "duckdb")]


def test_a_query_result_is_read_in_its_backends_dialect(lifts) -> None:
    expr = ops.SQLQueryResult("SELECT a FROM t", T.schema(), _Backend("duckdb")).to_expr()
    to_substrait(expr, "duckdb")
    assert lifts == [("duckdb", "duckdb")]


def test_a_backend_is_matched_by_a_module_its_engine_runs_on() -> None:
    _spark()
    assert relations._backend_sql([_Backend("pyspark")]) == ("portable", "spark")


def _spark() -> None:
    if "spark" not in _plugins.sql_front_ends():
        pytest.skip("sverify-spark is not installed")


@pytest.mark.parametrize(
    ("backend", "semantics"),
    [("duckdb", "spark"), ("duckdb", "polars"), ("pyspark", "duckdb")],
)
def test_another_engines_semantics_is_refused(backend, semantics) -> None:
    """A front-end reads its SQL under `"portable"` or its own engine's
    semantics; under another engine's the producer refuses the step."""
    _spark()
    expr = ops.SQLQueryResult("SELECT a FROM t", T.schema(), _Backend(backend)).to_expr()
    with pytest.raises(ProducerUnsupported, match=f"not '{semantics}'; verify under") as e:
        to_substrait(expr, semantics)
    assert e.value.construct == "function sql"


def test_unbound_tables_under_another_engines_semantics_are_refused() -> None:
    _spark()
    with pytest.raises(ProducerUnsupported, match="bound to no backend is duckdb SQL"):
        to_substrait(_view(T.op(), "SELECT a FROM v"), "spark")


def test_unbound_tables_keep_sverifys_sql_dialect(lifts) -> None:
    to_substrait(_view(T.op(), "SELECT a FROM v"))
    assert lifts[-1] == ("portable", _plugins.SQL_DIALECT)


@pytest.mark.parametrize("backend", ["polars", "sqlite"])
def test_a_backend_with_no_sql_front_end_is_refused(backend) -> None:
    expr = ops.SQLQueryResult("SELECT a FROM t", T.schema(), _Backend(backend)).to_expr()
    with pytest.raises(UnsupportedError, match=f"Ibis backend {backend} is not supported") as e:
        to_substrait(expr)
    assert e.value.construct == "function sql"
    assert str(e.value).count(";") == 1  # one exit


def test_tables_of_two_backends_are_refused() -> None:
    a, b = _bound("t", _Backend("duckdb")), _bound("u", _Backend("pyspark"))
    joined = a.to_expr().cross_join(b.to_expr().rename(c="a")).op()
    with pytest.raises(UnsupportedError, match="two Ibis backends") as e:
        _view(joined, "SELECT a FROM v")
    assert e.value.construct == "function sql"


def test_an_unmapped_operation_names_issue_60() -> None:
    expr = T.sample(0.5)
    with pytest.raises(ProducerUnsupported) as e:
        to_substrait(expr)
    assert e.value.issue == 60 and e.value.construct == "function sample"
    assert "rewrite it with" not in str(e.value)


def test_a_refusal_with_a_reason_names_the_users_call_and_one_exit() -> None:
    w = ibis.table({"u": "string"}, name="w")
    expr = w.select(h=w.u.host())
    with pytest.raises(ProducerUnsupported) as e:
        to_substrait(expr)
    msg = str(e.value)
    assert msg.startswith("host() is not supported; URL parts are not modelled")
    assert "rewrite it with" not in msg and "ExtractHost" not in msg
    assert e.value.construct == "function host"
    assert e.value.hint == "URL parts are not modelled; extract them with re_extract"


def test_the_ibis_functions_are_labelled_as_the_user_calls_them() -> None:
    expr = T.select(r=ibis.random())
    with pytest.raises(ProducerUnsupported, match=r"^ibis\.random\(\) is not supported"):
        to_substrait(expr)


@pytest.mark.parametrize("name", ["duckdb", "pyspark"])
def test_strings_side_by_side_are_refused(name: str) -> None:
    """#6937: SQLGlot joins them in every dialect, DuckDB only across a line break."""
    with pytest.raises(UnsupportedError, match="side by side"):
        _view(_bound("t", _Backend(name)), "SELECT a FROM v WHERE 'ab' = 'a' 'b'")
