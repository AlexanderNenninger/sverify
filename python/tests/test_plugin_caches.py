"""What sverify keeps of an installed engine is asked again once its record, its
manifest or its installation changes (`sverify._checker.installed_at`). A lifted plan
that outlived its front-end was verified and run in place of the new one's."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify import _checker, _context, _plugins, engine, engines, routes
from sverify._checker import per_install
from sverify.contracts import _told
from sverify.engines import PLUGIN_API, EnginePlugin, Profile, SQLFrontEnd
from sverify.ibis_substrait import relations
from sverify.plan_json import field_ref
from sverify.sql import lowering
from sverify.sql.core import Dialect, _base
from sverify.sql_lift import lift, toolkit
from test_load_manifests import _copy, _named, _sealed, _write, log  # noqa: F401

T = ibis.table({"a": "int64"}, name="t")

#: The dialect that the records below read and no installed engine does. SQLGlot knows it, as it
#: must a dialect that isn't named after its engine (`_plugins._unknown_name`).
READ = "sqlite"


def _or_null(column: Any, low: int, high: int) -> Any:
    return column.isnull() | column.between(low, high)


def _reads_its_title(query: str, schemas: Any, semantics: str) -> Any:
    """DuckDB's lift, with the word K of the query read as the record's title says."""
    from sverify_duckdb.sql import lift_duckdb

    k = _plugins.sql_front_end(READ)[0].title
    return lift_duckdb(query.replace("K", k), schemas, "portable")


def _toy(title: str, name: str = "toy", **parts: Any) -> EnginePlugin:
    front = SQLFrontEnd(READ, _reads_its_title)
    return EnginePlugin(engine=name, title=title, sql=front, built_for=PLUGIN_API, **parts)


@pytest.mark.parametrize("second", ["toy", "toy2"])
def test_a_query_is_verified_and_run_as_the_record_now_installed_reads_it(second: str) -> None:
    """Two records share the lift function, the dialect, the query and the schema: a
    changed record of one engine, or another engine's."""
    con = sv.connect()
    con.put("t", pa.table({"a": [1, None]}))

    def rows() -> tuple[str, list[Any]]:
        query = sv.sql("SELECT a + K AS b FROM t", dialect=READ, tables={"t": con.table("t")})  # type: ignore[call-overload]
        report = sv.verify(
            query, requires=[_or_null(ibis._.a, 0, 100)], ensures=[_or_null(ibis._.b, 0, 1000)]
        )
        return report.verdict, report.run(con)["b"].to_pylist()

    with engines.installed(_toy("1")):
        assert rows() == ("proved", [2, None])
    with engines.installed(_toy("20", second)):
        assert rows() == ("proved", [21, None])


def test_a_corrected_template_of_the_manifest_is_the_one_verified_and_run(tmp_path: Path) -> None:
    """The lift's rows come from the manifest: a wrong one, then the file corrected (#6831)."""
    from sverify_duckdb.sql import DUCKDB_SQL

    surface = replace(DUCKDB_SQL, generated={"portable": "mydb-portable"})
    right = _copy("duckdb", "mydb")
    right["lowering"]["decisions"] = []
    wrong = json.loads(json.dumps(right))
    wrong["header"]["generated_proofs"] = False
    rows = {r["construct"]: r for r in wrong["lift"]["portable"]["scalars"]}
    rows["DOUBLE / DOUBLE"].update(form=rows["DOUBLE * DOUBLE"]["form"], proved=None)
    path = tmp_path / "mydb.json"
    _write(path, _sealed(wrong))
    front = SQLFrontEnd(READ, lambda q, s, sem: lift(q, s, sem, surface=surface))
    record = EnginePlugin(
        engine="mydb", profile=Profile(manifest=path), sql=front, built_for=PLUGIN_API
    )
    con = sv.connect()
    con.put("t", pa.table({"x": [6.0, None], "y": [2.0, 1.0]}))

    def rows_of() -> list[Any]:
        query = sv.sql("SELECT x / y AS z FROM t", dialect=READ, tables={"t": con.table("t")})  # type: ignore[call-overload]
        report = sv.verify(query, requires=[_or_null(ibis._[c], 1, 9) for c in ("x", "y")])
        assert report.verdict == "proved"
        return report.run(con)["z"].to_pylist()

    with engines.installed(record):
        assert rows_of() == [12.0, None]
        _write(path, _sealed(right))
        assert rows_of() == [3.0, None]


def test_a_lift_need_not_be_hashable() -> None:
    class Lift:
        __hash__ = None  # type: ignore[assignment]

        def __call__(self, query: str, schemas: Any, semantics: str) -> str:
            return query

    front = SQLFrontEnd("toy", Lift())  # type: ignore[arg-type]
    with engines.installed(EnginePlugin(engine="toy", sql=front, built_for=PLUGIN_API)):
        assert relations._lift("SELECT 1", {}, "portable", "toy") == "SELECT 1"


def _from_the_manifest(query: str, schemas: Any, semantics: str) -> Any:
    """What the manifest says now, in place of a lifted plan."""
    profile = _plugins.sql_front_end("mydb")[0].profile
    assert profile is not None and profile.manifest is not None
    return json.loads(Path(profile.manifest).read_text("utf-8"))["k"]


def test_an_edited_manifest_is_read_again(log: Path, tmp_path: Path) -> None:  # noqa: F811
    path = tmp_path / "mydb.json"
    front = SQLFrontEnd("mydb", _from_the_manifest)
    record = EnginePlugin(
        engine="mydb", profile=Profile(manifest=path), sql=front, built_for=PLUGIN_API
    )
    _write(path, _named("mydb", k="first"))
    with engines.installed(record):
        assert relations._lift("SELECT 1", {}, "mydb", "mydb") == "first"
        _write(path, _named("mydb", k="the second"))
        assert relations._lift("SELECT 1", {}, "mydb", "mydb") == "the second"


def test_a_memo_is_kept_until_something_installed_changes(log: Path, tmp_path: Path) -> None:  # noqa: F811
    calls: list[int] = []

    @per_install(maxsize=4)
    def ask(x: int) -> int:
        calls.append(x)
        return x

    def asked() -> int:
        calls.clear()
        ask(1)
        ask(1)
        return len(calls)

    path = tmp_path / "mydb.json"
    _write(path, _named("mydb"))
    record = EnginePlugin(engine="mydb", profile=Profile(manifest=path), built_for=PLUGIN_API)
    assert (asked(), asked()) == (1, 0)
    with engines.installed(record):
        assert (asked(), asked()) == (1, 0)
        _write(path, _named("mydb", more="text"))  # its stated seal stays
        assert (asked(), asked()) == (1, 0)
    assert (asked(), asked()) == (1, 0)
    with engines.installed(record):  # the same record again is another installation
        assert (asked(), asked()) == (1, 0)


CALL = {"windowFunction": {"functionReference": 1, "arguments": []}}
PLAN = {
    "extensions": [{"extensionFunction": {"functionAnchor": 1, "name": "nth_value"}}],
    "relations": [{"rel": {"project": {"expressions": [CALL]}}}],
}


def test_a_record_s_refusals_are_its_own() -> None:
    """The route's question for a reason that changes, then for a frame that the
    record no longer refuses."""
    asked = []
    refusals: tuple[dict[Any, tuple[str, str]], ...] = (
        {("nth_value", "RANGE"): ("not yet", "wait")},
        {("nth_value", "RANGE"): ("never", "leave it")},
        {},
    )
    for refuses in refusals:
        record = EnginePlugin(
            engine="mine", dialect=lambda: Dialect("mine"), refuses=refuses, built_for=PLUGIN_API
        )
        with engines.installed(record):
            asked.append(engine._ask_functions("mine", json.dumps(PLAN)) or "")
    assert [("not yet" in a, "never" in a) for a in asked] == [
        (True, False),
        (False, True),
        (False, False),
    ]


def _tables(monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    """Lean's tables as one manifest or another gives them."""
    shim = None if state == "new" else "guard"
    row = {"group": "agg.var", "option": "stat_algo", "row": {"shim": shim}}
    monkeypatch.setattr(_checker, "observations", lambda: {"mydb": [row]})
    arg = {"value": field_ref(0)}
    times = 2 if state == "new" else 1
    template = {"scalarFunction": {"functionReference": 0, "arguments": [arg] * times}}

    class Table:
        scalars = {"mydb": {"F": {"template": template}}}  # noqa: RUF012
        functions = ("f",)

    monkeypatch.setattr(toolkit, "lift_table", lambda: Table)
    choices = {} if state == "new" else {"mydb": [], "reference": []}
    monkeypatch.setattr(engine, "options_table", lambda: {"choices": choices})
    monkeypatch.setattr(lowering, "rewrites", lambda e: False)

    class Lifted:
        context = state

    monkeypatch.setattr(_context, "lift_sql", lambda *a: Lifted)
    monkeypatch.setattr("sverify_duckdb.dialect.entry", lambda *a: state)
    options = ("overflow", "on_division_by_zero", "min_mod_neg_one")
    spark = [{"group": None, "option": o, "choice": {"behaviours": [state]}} for o in options]
    monkeypatch.setattr(routes, "_options_json", lambda: {"choices": {"spark": spark}})
    monkeypatch.setattr(_base, "_write", lambda *a: state)


def _spark(name: str) -> object:
    got = getattr(pytest.importorskip("sverify_spark.sql"), name)()
    return (got.native if name == "spark_sql" else got).overflow


#: Each is asked with the state of the tables, which only the last one uses: it holds
#: what `_prove_from` puts there.
CACHES: dict[str, Callable[[str], object]] = {
    "the variance's NaN guard": lambda _: _base.var_guard_free("mydb"),
    "the arguments a template repeats": lambda _: toolkit._shareable("mydb", "F"),
    "the aggregate shims": lambda _: engine._shims_open("mydb"),
    "the context's types": lambda _: _context._types("mydb", "mydb"),
    "the written SQL": lambda _: _base.to_sql(PLAN, Dialect("mydb")),
    "DuckDB's decimal cast": lambda _: import_module("sverify_duckdb.dialect")._dtrunc_entry(),
    "Spark's profile": lambda _: _spark("spark_profile"),
    "Spark's surface": lambda _: _spark("spark_sql"),
    "what facts prove": lambda state: _told()[0].setdefault(("t",), (state == "new",)),
}


@pytest.mark.parametrize("ask", CACHES.values(), ids=CACHES)
def test_a_table_s_answer_follows_the_installed_engines(
    monkeypatch: pytest.MonkeyPatch, ask: Callable[[str], object]
) -> None:
    record = EnginePlugin(engine="mydb", built_for=PLUGIN_API)
    with engines.installed(record):
        _tables(monkeypatch, "old")
        old = ask("old")
        _tables(monkeypatch, "new")
        assert ask("new") == old  # nothing installed has changed, so it is kept
    with engines.installed(replace(record, title="MyDB")):
        assert ask("new") != old
