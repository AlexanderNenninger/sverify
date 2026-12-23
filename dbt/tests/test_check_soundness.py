"""What the check must not call proved: findings of #4530 about what the
manifest leaves out (macros a project overrides, stale seed types, relations
read by name, gates over items the check never read)."""

from __future__ import annotations

from pathlib import Path

import pytest

import sverify_dbt
from sverify_dbt.check import _rewrite, _Unreadable
from sverify_dbt.manifest import Relation, load

SOURCES = """\
version: 2
sources:
  - name: raw
    schema: main
    tables:
      - name: payments
        columns:
          - {name: id, data_type: bigint, data_tests: [not_null]}
          - {name: cents, data_type: integer}
"""

MODEL = """\
version: 2
models:
  - name: p
    columns:
      - {name: id, data_tests: [not_null]}
"""


def _project(make_project, macros: str = "", sql: str = "") -> Path:
    files = {
        "models/_sources.yml": SOURCES,
        "models/_models.yml": MODEL,
        "models/p.sql": sql or "select id from {{ source('raw', 'payments') }}\n",
    }
    if macros:
        files["macros/override.sql"] = macros
    return make_project(files)


def _status(res: sverify_dbt.CheckResult) -> tuple[str, bool]:
    [t] = res["p"].tests
    return t.status, t.skippable


def test_the_project_without_overrides_is_proved_and_skippable(make_project) -> None:
    """The baseline of the tests below: the same model, no macro."""
    root = _project(make_project)
    assert _status(sverify_dbt.check(root, counterexamples=0)) == ("proved", True)


@pytest.mark.parametrize(
    "macro",
    [
        # Q18: the filter dbt puts on the relation a test reads.
        "{% macro get_where_subquery(relation) %}{{ return(relation) }}{% endmacro %}",
        # Q19: the SQL that counts the failures.
        "{% macro default__get_test_sql(main_sql, fail_calc, warn_if, error_if, limit) %}"
        "select 0 as failures, false as should_warn, false as should_error{% endmacro %}",
    ],
)
def test_a_macro_that_builds_every_tests_sql_leaves_the_test_unread(make_project, macro) -> None:
    """A root-project override of what dbt runs for each generic test makes
    the manifest's `not_null` mean something else: it is neither proved (and
    left out of `dbt build`) nor assumed downstream (#4530)."""
    root = _project(make_project, macro)
    assert sverify_dbt.manifest.load(root).tests  # a manifest read, not skipped
    res = sverify_dbt.check(root, counterexamples=0)
    assert _status(res)[0] == "not_checked"
    assert not res.skippable


def test_an_overridden_materialization_keeps_the_tests_in_dbt_build(make_project) -> None:
    """Q20: a project's `materialization_view_duckdb` may write rows the SELECT
    does not give, so a test proved of the SELECT stays in `dbt build`."""
    root = _project(
        make_project,
        "{% materialization view, adapter='duckdb' %}{% do return({'relations': []}) %}"
        "{% endmaterialization %}",
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert _status(res) == ("proved", False)
    assert "materialization `view` is overridden" in str(res)


def test_a_source_read_by_name_keeps_the_models_tests_in_dbt_build(make_project) -> None:
    """Q7: no edge of dbt's graph leads from the source's tests to a model
    that reads the source by its relation name, so `dbt build --select +model`
    does not run them: the model's tests, proved from them, are not left out."""
    root = _project(make_project, sql="select id from {{ target.database }}.main.payments\n")
    res = sverify_dbt.check(root, counterexamples=0)
    assert _status(res) == ("proved", False)
    assert "by relation name" in str(res)


def test_a_seed_catalog_of_other_columns_types_nothing() -> None:
    """Q24: `catalog.json` is of an earlier `dbt seed`, and the CSV has other
    columns now."""
    stale = Relation("seed.p.s", "seed", "s", "s", {}, catalog={"old": "integer"}, header=["new"])
    assert stale.declared_types() is None
    fresh = Relation("seed.p.s", "seed", "s", "s", {}, catalog={"NEW": "integer"}, header=["new"])
    assert fresh.declared_types() == {"NEW": "integer"}  # a warehouse's case is no staleness


def test_a_column_type_that_differs_in_case_from_the_csv_is_not_applied(make_project) -> None:
    """Q51: dbt matches a seed's `column_types` by exact name, so `ID` types
    nothing of a column `id`, and its type stays the one dbt infers."""
    root = make_project(
        {
            "seeds/raw.csv": "id,x\n1,2\n",
            "seeds/_seeds.yml": "version: 2\nseeds:\n  - name: raw\n    config:\n"
            "      column_types: {ID: varchar, x: integer}\n",
            "models/p.sql": "select id, x from {{ ref('raw') }}\n",
        }
    )
    [seed] = (r for r in load(root).relations.values() if r.resource_type == "seed")
    assert seed.declared_types() is None
    assert seed.untyped() == ["id"]


def test_inputs_that_differ_only_in_case_are_refused() -> None:
    """Q38: two files `A.csv` and `a.csv` are two relations, not one input."""
    sql = "select * from '../data/A.csv' a join '../data/a.csv' b"
    with pytest.raises(_Unreadable, match="differ only in letter case"):
        _rewrite(sql, {"'../data/A.csv'": "src_a", "'../data/a.csv'": "src_b"}, dialect="duckdb")


@pytest.mark.parametrize(
    ("column", "refused"),
    [
        ("timestamp '2024-01-10' + interval '1 day ago' as id", "ago"),  # SG-8
        ("date_diff(unit, timestamp '2024-01-10', timestamp '2024-01-12') as id", "unit must be"),
        ("date_trunc(unit, timestamp '2024-01-10') as id", "unit must be"),
        ("1__2", "underscore"),  # SG-4
        ("date_bin(interval '1 day', timestamp '2024-01-10') as id", "date_bin"),
        ("sum(cents) export_state", "EXPORT_STATE"),  # SG-9
    ],
)
def test_a_text_the_lift_refuses_is_refused_in_a_model(make_project, column, refused) -> None:
    """#5295: SQLGlot's tree no longer shows what each of these says, so the
    lift reads it in the text, which the rewrite to the inputs' names keeps. The
    first was proved to be after 2024-01-10, where DuckDB gives the day before."""
    root = _project(
        make_project,
        sql=f"select {column} from (select 'day' as unit, cents from "
        "{{ source('raw', 'payments') }}) q",
    )
    [model] = sverify_dbt.check(root, counterexamples=0).models
    assert refused in (model.refused or "")


def test_a_model_of_two_statements_runs_neither(make_project, tmp_path) -> None:
    """DuckDB runs what follows the first `;` where sverify-dbt describes the
    model's columns, so the model is refused before that."""
    out = tmp_path / "written.csv"
    sql = "select cents as id from {{ source('raw', 'payments') }}"
    root = _project(make_project, sql=f"{sql}; copy (select 42 as x) to '{out}'")
    [model] = sverify_dbt.check(root, counterexamples=0).models
    assert "not one SELECT query" in (model.refused or "")
    assert not out.exists()


def test_a_model_of_another_statement_is_refused(make_project) -> None:
    root = _project(
        make_project, sql="pivot {{ source('raw', 'payments') }} on cents using sum(cents)"
    )
    [model] = sverify_dbt.check(root, counterexamples=0).models
    assert "not a SELECT query" in (model.refused or "")


def test_the_empty_selector_selects_tests_only(make_project) -> None:
    """Q29: dbt's `fqn` method matches any node, so a model named like the
    placeholder would be left out of `dbt build`."""
    root = _project(make_project, sql="select cents as id from {{ source('raw', 'payments') }}")
    sel = sverify_dbt.check(root, counterexamples=0).selector()
    assert {"method": "resource_type", "value": "test"} in sel["definition"]["intersection"]


def test_a_check_reads_the_tests_as_the_project_holds_them(make_project) -> None:
    """Q55: a test removed from a loaded project is no longer assumed."""
    root = _project(make_project)
    proj = load(root)
    first = sverify_dbt.check(proj, counterexamples=0)
    assert _status(first) == ("proved", True)
    for uid in [
        u
        for u, t in proj.tests.items()
        if t.on in proj.relations and not proj.relations[t.on].is_model
    ]:
        del proj.tests[uid]
    [t] = sverify_dbt.check(proj, counterexamples=0)["p"].tests
    assert t.status == "not_proved"


def test_an_ephemeral_models_contract_is_a_refused_contract(make_project) -> None:
    """Q36: dbt builds no relation for it, and a gate on contracts must not
    read it as met."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/e.sql": "{{ config(materialized='ephemeral') }}\n"
            "select id from {{ source('raw', 'payments') }}\n",
            "models/_models.yml": "version: 2\nmodels:\n  - name: e\n    config:\n"
            "      contract: {enforced: true}\n    columns:\n"
            "      - {name: id, data_type: bigint, constraints: [{type: not_null}]}\n",
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert [m.name for m in res.refused_contracts] == ["e"]


def test_a_singular_test_that_reads_no_model_is_listed(make_project) -> None:
    """Q37: it read only a source, so no model was shown with it."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/p.sql": "select id from {{ source('raw', 'payments') }}\n",
            "tests/no_payments.sql": "select id from {{ source('raw', 'payments') }} where false\n",
            "tests/nothing.sql": "select 1 where 1 = 0\n",
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert sorted(str(t.name) for t in res.project_tests) == ["no_payments", "nothing"]
    assert not sverify_dbt.check(root, counterexamples=0, select=["p"]).project_tests


def test_a_condition_whose_types_do_not_compare_skips_its_test() -> None:
    """Q48: the checker's `TypeError` skips the test, not the whole check."""
    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult, TestResult

    bad = TestResult(test=None, name=None, label="bad", kind="test")
    res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="m")

    # The message of a real mismatched foreign key, so rewording it in conditions.py
    # fails here and not as a crash in a refused model.
    import ibis
    import sverify as sv

    fk = sv.references("a", to=("u", "b"))
    schemas = {"t": ibis.schema({"a": "int64"}), "u": ibis.schema({"b": "date"})}

    def go(req: dict, ens: list) -> str:
        if "boom" in ens:
            fk.check_types("t", schemas)
        return "report"

    out = _Checker._isolate(go, res, {"t": []}, [(bad, ["boom"])], TypeError("x"))
    assert out == "report" and bad.status == "not_checked"
    assert "do not compare" in (bad.why or "")


def test_a_schema_test_with_a_malformed_argument_skips_its_test(
    make_project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q50: a table-level test whose argument is no index or count (dbt-expectations'
    `column_index: "x"`) raises when it runs; that must not end the project's check."""
    from sverify_dbt import mapping
    from sverify_dbt.mapping import Mapped

    def bad(cols: list[str]) -> str | None:
        raise ValueError("column_index 'x' is no integer")

    monkeypatch.setattr(mapping, "test_conditions", lambda *a, **k: Mapped([], schema=bad))
    res = sverify_dbt.check(_project(make_project), counterexamples=0)
    [t] = res["p"].tests
    assert t.status == "not_checked" and "no integer" in (t.why or "")


_DOUBLES = """\
version: 2
sources:
  - name: raw
    schema: main
    tables:
      - name: readings
        columns:
          - {name: g, data_type: bigint, data_tests: [not_null]}
          - name: x
            data_type: double
            data_tests:
              - dbt_utils.accepted_range: {min_value: 0, max_value: 1000000}
"""

_GROUPS = """\
version: 2
models:
  - name: m
    columns:
      - {name: g, data_tests: [not_null]}
"""


@pytest.mark.parametrize(
    "tail",
    [
        "group by g having sum(x) > 0.5",
        "group by g having sum(x) * 2 > 1.0",
        "group by g having sum(x) > avg(x)",
        "group by g having avg(x) > 0.5",
        "group by g having s between 0.5 and 7.0",
        "group by g order by s, g limit 5",
        "group by g",
    ],
)
def test_a_test_over_a_double_sum_whose_rows_depend_on_it_is_never_proved(
    make_project, tail
) -> None:
    """A filter, an order or a limit on a double sum keeps the same rows on an
    engine only where no sum lies within its rounding bound of a threshold,
    which `Report.run` checks on the data and dbt does not. sverify-dbt
    verifies under its engine's own semantics, which leaves the sum's order
    open, so the test is `not_proved` (`profile_open`) and `dbt build` runs
    it, whatever the values' bounds and the row cap (#5215). The plain
    `group by g` is proved and skippable: the setup proves what it can."""
    root = make_project(
        {
            "models/_sources.yml": _DOUBLES,
            "models/_models.yml": _GROUPS,
            # A `dbt_utils` that compiles: only the manifest's test reads.
            "packages.yml": "packages:\n  - local: dbt_packages/dbt_utils\n",
            "dbt_packages/dbt_utils/dbt_project.yml": (
                "name: dbt_utils\nversion: '1.3.0'\nconfig-version: 2\n"
            ),
            "dbt_packages/dbt_utils/macros/t.sql": (
                "{% test accepted_range(model, column_name, min_value=none, max_value=none) %}\n"
                "select 1 where false\n{% endtest %}\n"
            ),
            "models/m.sql": (
                "select g, sum(x) as s from "
                "(select g, x from {{ source('raw', 'readings') }} limit 100) "
                f"{tail}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    [t] = res["m"].tests
    if tail == "group by g":
        assert (t.status, t.skippable) == ("proved", True)
    else:
        assert (t.status, t.reason, t.skippable) == ("not_proved", "profile_open", False)
        assert not res.proved_tests and not res.skippable


def _model_test(make_project, sql: str, test: str) -> tuple[sverify_dbt.CheckResult, Path]:
    """The project with the model `sql` and one test of its column `n`."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/_models.yml": "version: 2\nmodels:\n  - name: p\n    columns:\n"
            f"      - {{name: n, data_tests: [{test}]}}\n",
            "models/p.sql": sql,
        }
    )
    return sverify_dbt.check(root, counterexamples=0), root


def test_a_join_on_a_limited_query_does_not_prove_not_null(make_project) -> None:
    """#5329: the `limit` after the parentheses was dropped, so every row found
    its partner and a `not_null` was proved that `dbt build` fails."""
    source = "{{ source('raw', 'payments') }}"
    res, _ = _model_test(
        make_project,
        f"select r.id as n from {source} l left join ((select id from {source}) limit 1) r"
        " on l.id = r.id",
        "not_null",
    )
    [model] = res.models
    assert "after a query in parentheses" in (model.refused or "")
    assert all(t.status != "proved" for t in model.tests)


def test_a_deduplication_by_qualify_in_a_cte_proves_unique(make_project) -> None:
    """#5335: dbt's usual deduplication keeps its filter, so its key is unique;
    without it the model was read with every row."""
    source = "{{ source('raw', 'payments') }}"
    cte = f"with x as (select cents as n, id from {source} qualify row_number() over"
    keyed, _ = _model_test(
        make_project, f"{cte} (partition by cents order by id) = 1) select n from x", "unique"
    )
    other, _ = _model_test(
        make_project, f"{cte} (partition by id order by cents) = 1) select n from x", "unique"
    )
    assert [t.status for t in keyed.models[0].tests] == ["proved"]
    assert [t.status for t in other.models[0].tests] != ["proved"]
