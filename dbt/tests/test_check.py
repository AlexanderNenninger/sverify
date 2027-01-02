"""`check` on compiled dbt projects: the sample project and small ones."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
import sverify
import yaml

import sverify_dbt
from conftest import dbt
from sverify_dbt.check import _rewrite, _Unreadable
from sverify_dbt.cli import main
from sverify_dbt.mapping import _RUNS


@pytest.fixture(scope="module")
def result(shop: Path) -> sverify_dbt.CheckResult:
    return sverify_dbt.check(shop, counterexamples=50)


def statuses(m: sverify_dbt.ModelResult) -> dict[str, str]:
    return {t.label: t.status for t in m.tests}


def test_staging_tests_are_proved_from_source_tests(result: sverify_dbt.CheckResult) -> None:
    got = statuses(result["stg_orders"])
    for label in [
        "not_null(order_id)",
        "unique(order_id)",
        "not_null(customer_id)",
        "dbt_utils.accepted_range(amount)",
    ]:
        assert got[label] == "proved", label


def test_window_test_is_proved(result: sverify_dbt.CheckResult) -> None:
    got = statuses(result["customer_history"])
    assert got["dbt_utils.expression_is_true(valid_to > valid_from)"] == "proved"
    assert got["dbt_utils.unique_combination_of_columns(customer_id, valid_from)"] == "proved"


def test_a_point_in_time_join_keeps_the_key(result: sverify_dbt.CheckResult) -> None:
    """`customer_history`'s versions don't overlap (`mutually_exclusive_ranges`,
    its open end bounded by `valid_from < L`), so each order meets at most one
    version and `order_id` stays a key of the join (#814)."""
    assert statuses(result["orders_with_city"])["unique(order_id)"] == "proved"
    got = statuses(result["customer_history"])
    assert got["dbt_utils.expression_is_true(valid_from < timestamp '9999-12-31')"] == "proved"
    # On the model's own result the open end has no condition (ruling 103);
    # SCD 2 derives the ranges (#763).
    assert got["dbt_utils.mutually_exclusive_ranges"] == "not_checked"


def test_refused_models_say_why(result: sverify_dbt.CheckResult) -> None:
    assert "WITH RECURSIVE" in (result["org_depth"].refused or "")
    assert all(t.status == "not_checked" for t in result["org_depth"].tests)


def test_a_model_refused_before_it_is_read_keeps_its_tests(make_project) -> None:
    """A model DuckDB cannot plan is refused before its tests are read: they
    are listed as not checked, so the result's counts include them (#1487)."""
    root = make_project(
        {
            "models/bad.sql": "select no_such_function(1) as x",
            "models/schema.yml": """\
            version: 2
            models:
              - name: bad
                columns:
                  - name: x
                    data_tests: [unique, not_null]
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert "DuckDB cannot plan the compiled SQL" in (res["bad"].refused or "")
    assert statuses(res["bad"]) == {"unique(x)": "not_checked", "not_null(x)": "not_checked"}
    assert "2 test(s)" in res.summary()
    assert not res["bad"].deterministic  # no verdict, so no claim (#5976)
    refused = [i for i in res.to_dict()["items"] if i["refused"]]
    assert refused and not any(i["deterministic"] for i in refused)


def test_a_refused_model_is_not_deterministic(result: sverify_dbt.CheckResult) -> None:
    """A model with no verdict under dbt's engine profile is not shown as
    deterministic (#5976)."""
    assert not result["org_depth"].deterministic
    assert not sverify_dbt.ModelResult(
        name="m", unique_id="model.p.m", path="m.sql", ref="m"
    ).deterministic


def test_a_negative_counterexample_budget_is_an_error(shop: Path) -> None:
    """The budget is checked before any model, as `sv.verify` checks it (#5977)."""
    with pytest.raises(ValueError, match="counterexamples"):
        sverify_dbt.check(shop, counterexamples=-1)


def test_target_path_belongs_to_load(shop: Path) -> None:
    """A loaded `Project` has its target directory: a second one is refused
    instead of ignored (#5981)."""
    with pytest.raises(ValueError, match="target_path"):
        sverify_dbt.check(sverify_dbt.load(shop), target_path="staging")


def test_a_surrogate_key_is_never_null(result: sverify_dbt.CheckResult) -> None:
    """md5 is lifted (#725): the key is never NULL, and not shown unique,
    since md5 is not injective."""
    assert statuses(result["stg_order_items"]) == {
        "not_null(item_key)": "proved",
        "unique(item_key)": "not_proved",
    }
    [key] = [t for t in result["stg_order_items"].tests if t.label == "unique(item_key)"]
    assert key.reason == "not_a_key" and key.why is not None
    assert key.why.startswith("it is a hash: two values can have the same one")
    assert "unique_combination_of_columns test of order_id, product_id may" in key.why
    assert "Keep this one too" in key.why


@pytest.mark.parametrize(
    ("columns", "says"),
    [("id, kind", "A unique test of id may"), ("kind", "proves it unique")],
)
def test_a_hash_names_a_column_only_where_the_model_has_it(
    make_project, columns: str, says: str
) -> None:
    """The key's own name in the SQL doesn't matter: the plan shows the hash."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/p.sql": (
                "with a as (select *, md5(cast(id as varchar)) as h"
                " from {{ source('raw', 'payments') }})\n"
                f"select h as pay_key, {columns} from a\n"
            ),
            "models/_models.yml": """\
            version: 2
            models:
              - name: p
                columns:
                  - {name: pay_key, data_tests: [unique]}
            """,
        }
    )
    [t] = sverify_dbt.check(root)["p"].tests
    assert t.why is not None and says in t.why
    assert ("A unique test of" in t.why) == ("id" in columns.split(", "))


def test_revenue_of_non_negative_products_is_non_negative(
    result: sverify_dbt.CheckResult,
) -> None:
    """Rounding keeps the sign (#441): `sum(qty * price)` is at least 0 under
    the reference. DuckDB's own profile, whose verdict dbt's native run cites,
    leaves the sum's order open, which cannot change the sign: a reads gap,
    owed as absorber work (ruling 375 A2, ruling 376)."""
    m = result["customer_revenue_by_category"]
    assert statuses(m) == {"dbt_utils.accepted_range(books)": "not_proved"}
    assert m.tests[0].reason == "profile_open"


def test_the_suggested_source_test_proves_arr(result: sverify_dbt.CheckResult) -> None:
    """`mrr`'s max_value came from `sverify-dbt suggest` (PROOF-STATUS.md)."""
    m = result["subscription_arr"]
    assert m.needed == []
    assert statuses(m) == {"dbt_utils.accepted_range(arr)": "proved"}
    assert result.suggestions() == []


def test_suggest_says_which_models_were_read_and_which_refused(
    result: sverify_dbt.CheckResult,
) -> None:
    """Nine of the shop's ten models are read and need no test; `org_depth`
    is refused (#3344). "Nothing was read" is only for every model refused."""
    assert result.suggestions_yaml() == (
        "# sverify-dbt suggests no tests: 9 model(s) were read and need none, 1 refused.\n"
        "# Refused: org_depth; see the refusals of `check`.\n"
    )
    only_refused = dataclasses.replace(result, models=[result["org_depth"]])
    assert only_refused.suggestions_yaml() == (
        "# sverify-dbt suggests no tests: every model was refused, so nothing was read.\n"
        "# Refused: org_depth; see the refusals of `check`.\n"
    )


def test_contracts(result: sverify_dbt.CheckResult) -> None:
    m = result["customer_revenue_by_category"]
    assert m.contract == []
    # The key reads a GROUP BY column, never the sums whose order DuckDB
    # leaves open (ruling 384).
    assert [(c.label, c.status) for c in m.constraints] == [("primary_key(customer_id)", "proved")]
    assert result["stg_orders"].contract is None


def test_report_text(result: sverify_dbt.CheckResult) -> None:
    text = str(result)
    assert "proved before the model runs" in text
    assert "refused: sverify cannot check it: WITH RECURSIVE is not supported yet (#320)" in text
    assert text.endswith(result.summary())
    json.dumps(result.to_dict())


def test_selectors_keep_other_selectors(result: sverify_dbt.CheckResult, tmp_path: Path) -> None:
    path = tmp_path / "selectors.yml"
    path.write_text(
        yaml.safe_dump(
            {
                "selectors": [
                    {"name": "mine", "definition": {"method": "tag", "value": "x"}},
                    {"name": "sverify_proved", "definition": {"method": "fqn", "value": "old"}},
                ]
            }
        )
    )
    result.write_selectors(path)
    data = yaml.safe_load(path.read_text())
    assert [s["name"] for s in data["selectors"]] == ["mine", "sverify_proved"]
    union = data["selectors"][1]["definition"]["union"]
    values = {d["intersection"][1]["value"].rsplit(".", 1)[1] for d in union}
    assert values == {t.name for t in result.proved_tests}
    assert "not_null_stg_orders_order_id" in values


def test_the_actions_summary_reads_the_selector(
    result: sverify_dbt.CheckResult, tmp_path: Path
) -> None:
    """The GitHub action's job summary lists the tests of the selector written here."""
    import importlib.util

    script = Path(__file__).parents[2] / "distribution" / "github-action" / "dbt_summary.py"
    if not script.is_file():
        pytest.skip("outside the repository")
    spec = importlib.util.spec_from_file_location("dbt_summary", script)
    assert spec is not None and spec.loader is not None
    summary = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summary)
    path = result.write_selectors(tmp_path / "selectors.yml")
    union = yaml.safe_load(path.read_text())["selectors"][0]["definition"]["union"]
    assert summary.proved(str(path)) == [d["intersection"][1]["value"] for d in union]
    assert len(union) > 0


def test_dbt_excludes_the_proved_tests(shop: Path, result: sverify_dbt.CheckResult) -> None:
    """The selector selects the proved tests, by unique id, and nothing else (#3722)."""
    from conftest import dbt

    result.write_selectors(shop / "selectors.yml")
    assert _selected(shop) == {t.test for t in result.skippable}
    dbt(shop, "compile")  # the selectors file parses


def test_the_guides_sample_is_what_check_prints(shop: Path) -> None:
    """Each model's block in the dbt guide's sample output is a block of what
    `check` prints on `examples/shop` (#891, 1.7)."""
    guide = (Path(__file__).parents[2] / "docs" / "how-to-dbt.md").read_text()
    start = guide.index("The sample project")
    sample = guide[guide.index("```text\n", start) + 8 :].split("\n```")[0]
    printed = str(sverify_dbt.check(shop, counterexamples=0)).split("\n\n")
    for block in sample.split("\n\n"):
        assert block.strip() in [b.strip() for b in printed], block


def test_cli(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(shop), "--select", "stg_orders", "--counterexamples", "0"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("stg_orders (models/staging/stg_orders.sql)")
    assert "customer_history" not in out
    assert (
        main(
            [
                "check",
                str(shop),
                "--fail-on",
                "unproved",
                "--format",
                "json",
                "--counterexamples",
                "0",
            ]
        )
        == 1
    )
    data = json.loads(capsys.readouterr().out)
    assert {m["name"] for m in data["items"]} >= {"stg_orders", "org_depth"}
    # `sverify check <dbt dir> --format json` forwards `--format` (#891).
    again = [
        "check",
        str(shop),
        "--fail-on",
        "unproved",
        "--format",
        "json",
        "--counterexamples",
        "0",
    ]
    assert main(again) == 1
    assert json.loads(capsys.readouterr().out) == data
    # The contract gate (the default) passes: every constraint is proved.
    assert main(["check", str(shop), "--format", "text", "--counterexamples", "0"]) == 0
    assert "stg_orders (models/staging/stg_orders.sql)" in capsys.readouterr().out
    assert main(["check", str(shop / "nowhere")]) == 2


SOURCES = """\
version: 2
sources:
  - name: raw
    schema: main
    tables:
      - name: payments
        columns:
          - {name: id, data_type: bigint, data_tests: [not_null, unique]}
          - {name: cents, data_type: integer}
          - name: kind
            data_type: varchar
            data_tests:
              - accepted_values: {arguments: {values: [card, cash]}}
      - name: untyped
      - name: ledger
        columns:
          - {name: kind, data_type: varchar}
          - {name: amount, data_type: "decimal(10,2)"}
"""


def test_contract_mismatch_and_inputs_without_types(make_project) -> None:
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/totals.sql": (
                "select kind, sum(cents) as cents, count(*) as n\n"
                "from {{ source('raw', 'payments') }} group by kind\n"
            ),
            "models/latest.sql": "select * from {{ source('raw', 'untyped') }}\n",
            "models/downstream.sql": "select id from {{ ref('latest') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: totals
                config: {contract: {enforced: true}}
                columns:
                  - name: kind
                    data_type: varchar
                    constraints: [{type: not_null}]
                    data_tests: [unique]
                  - {name: cents, data_type: bigint}
                  - {name: n, data_type: bigint}
                  - {name: extra, data_type: date}
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=20)
    totals = res["totals"]
    problems = {i.column: i.problem for i in totals.contract or []}
    assert problems["cents"] == "declared bigint, but DuckDB gives HUGEINT"
    assert problems["extra"] == "declared, but the model has no such column"
    assert statuses(totals) == {"unique(kind)": "proved"}
    [nn] = totals.constraints
    assert nn.status == "not_proved" and nn.counterexample
    assert "no column types" in (res["latest"].refused or "")
    assert "no column types" in (res["downstream"].refused or "")
    assert main(["check", str(root), "--counterexamples", "0"]) == 1


def test_an_ephemeral_model_is_inlined_into_its_reader(make_project) -> None:
    """dbt inlines an ephemeral model into each reader as a CTE: the reader
    reads the ephemeral's inputs, which `check` finds two hops up (#891)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/stg.sql": (
                "{{ config(materialized='ephemeral') }}\n"
                "select id, cents from {{ source('raw', 'payments') }}\n"
            ),
            "models/totals.sql": (
                "select id, sum(cents) as cents from {{ ref('stg') }} group by id\n"
            ),
            "models/_models.yml": """\
            version: 2
            models:
              - name: totals
                columns:
                  - {name: id, data_tests: [unique]}
              - name: stg
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert res["totals"].refused is None, res["totals"].refused
    # A test on the ephemeral model is listed, not checked: dbt runs none on it.
    assert statuses(res["stg"]) == {"not_null(id)": "not_checked"}
    assert statuses(res["totals"]) == {"unique(id)": "proved"}
    assert res["stg"].refused is None
    assert any("inlines it into totals" in n for n in res["stg"].notes)


def test_a_decimal_sum_notes_the_type_sverify_and_duckdb_differ_on(make_project) -> None:
    """`Report.output` types a decimal `SUM` as the reference does, `DECIMAL(p + 10, s)`;
    dbt's own SQL builds DuckDB's `DECIMAL(38, s)`; the contract check keeps DuckDB's (#1484)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/sums.sql": (
                "select kind, sum(amount) as amount\n"
                "from {{ source('raw', 'ledger') }} group by kind\n"
            ),
            "models/_models.yml": """\
            version: 2
            models:
              - name: sums
                config: {contract: {enforced: true}}
                columns:
                  - {name: kind, data_type: varchar}
                  - {name: amount, data_type: "decimal(38,2)"}
        """,
        }
    )
    sums = sverify_dbt.check(root, counterexamples=0)["sums"]
    assert sums.contract == []
    assert any(
        "column amount: sverify's plan has type DECIMAL(20,2), and DuckDB's SQL gives DECIMAL(38,2)"
        in n
        for n in sums.notes
    )


def test_an_enforced_contracts_columns_are_in_declaration_order(make_project) -> None:
    """dbt creates a contracted table with the declared columns, in declaration order
    (`b, a`), though the SELECT gives `a, b`: a schema test and a reader by position see
    the table's order (#4526)."""
    root = make_project(
        {
            "models/m.sql": "select 1 as a, null::int as b\n",
            "models/n.sql": "select x from {{ ref('m') }} as t(x, y)\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: m
                config: {contract: {enforced: true}, materialized: table}
                columns:
                  - {name: b, data_type: integer}
                  - {name: a, data_type: integer}
        """,
        }
    )
    result = sverify_dbt.check(root, counterexamples=0)
    assert list(result["m"].types) == ["b", "a"]


def test_a_foreign_key_to_an_ephemeral_parent_is_listed_as_not_assumed(make_project) -> None:
    """dbt inlines an ephemeral model, so a `relationships` test to it has no table to
    refer to: the downstream model's report says the assumption is left out (#4530, Q47)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/parent.sql": (
                "{{ config(materialized='ephemeral') }}\n"
                "select id from {{ source('raw', 'payments') }}\n"
            ),
            "models/child.sql": "select id from {{ source('raw', 'payments') }}\n",
            "models/reader.sql": "select id from {{ ref('child') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: child
                columns:
                  - name: id
                    data_tests:
                      - relationships: {to: ref('parent'), field: id}
              - name: reader
                columns:
                  - {name: id, data_tests: [not_null]}
        """,
        }
    )
    reader = sverify_dbt.check(root, counterexamples=0)["reader"]
    assert any("is ephemeral" in n for n in reader.not_assumed)


def test_a_column_named_in_another_case_is_the_models_column(make_project) -> None:
    """DuckDB reads `ID` as the model's `id`, so the test is checked, not skipped as
    naming no column (#4530, Q45)."""
    root = make_project(
        {
            "models/m.sql": "select 1 as id\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: m
                columns:
                  - {name: ID, data_tests: [not_null]}
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)["m"]
    assert [(t.status, t.why) for t in res.tests] == [("proved", None)]


def test_model_tests_are_inputs_downstream(make_project) -> None:
    """A test on a model is a precondition of the models that read it, when
    it blocks `dbt build`; a warning is not. Only tests carry over: `b`
    knows `a.id` is a key because `a` tests it."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/a.sql": "select id, cents from {{ source('raw', 'payments') }}\n",
            "models/b.sql": "select id, cents from {{ ref('a') }} where cents is not null\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: a
                columns:
                  - name: id
                    data_tests: [unique, not_null]
                  - name: cents
                    data_tests:
                      - not_null:
                          config: {severity: warn}
              - name: b
                columns:
                  - name: id
                    data_tests: [unique, not_null]
                  - name: cents
                    data_tests: [not_null]
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["a"]) == {
        "unique(id)": "proved",
        "not_null(id)": "proved",
        "not_null(cents)": "not_proved",
    }
    assert statuses(res["b"]) == {
        "unique(id)": "proved",
        "not_null(id)": "proved",
        "not_null(cents)": "proved",
    }
    assert any("severity warn" in s for s in res["b"].not_assumed)


def test_a_test_with_a_threshold_is_proved_and_not_assumed(make_project) -> None:
    """A test that lets some rows fail (`error_if: "> 10"`) is proved by its
    strict condition, and when unproved it is no precondition downstream:
    rows may fail it while `dbt build` goes on (ruling 387)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/a.sql": "select id, cents from {{ source('raw', 'payments') }}\n",
            "models/b.sql": "select id, cents from {{ ref('a') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: a
                columns:
                  - name: id
                    data_tests:
                      - not_null:
                          config: {error_if: "> 10"}
                  - name: cents
                    data_tests:
                      - not_null:
                          config: {error_if: "> 10"}
              - name: b
                columns:
                  - name: cents
                    data_tests: [not_null]
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["a"]) == {"not_null(id)": "proved", "not_null(cents)": "not_proved"}
    assert statuses(res["b"]) == {"not_null(cents)": "not_proved"}
    assert any("not_null(cents)" in s and "not proved" in s for s in res["b"].not_assumed)


def test_a_test_on_the_whole_model_carries_its_kind(make_project) -> None:
    """A test sverify refuses as a check on the model as a whole is not
    checked, and its reason is the kind's code (#3197)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "macros/at_least_one.sql": """\
            {% test at_least_one(model, column_name) %}
            select 1 from (select count({{ column_name }}) as n from {{ model }}) t where n = 0
            {% endtest %}
            """,
            "models/a.sql": "select id from {{ source('raw', 'payments') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: a
                columns:
                  - name: id
                    data_tests: [at_least_one]
        """,
        }
    )
    [t] = sverify_dbt.check(root, counterexamples=0)["a"].tests
    assert (t.status, t.reason) == ("not_checked", "row_count_lower_bound")
    assert "sverify proves conditions on each row" in (t.why or "")


def _incremental(make_project, config: str):
    return sverify_dbt.check(
        make_project(
            {
                "models/_sources.yml": SOURCES,
                "models/p.sql": (
                    "{{ config(materialized='incremental'" + config + ") }}\n"
                    "select id, cents from {{ source('raw', 'payments') }}\n"
                    "{% if is_incremental() %}\n"
                    "where id > (select max(id) from {{ this }})\n"
                    "{% endif %}\n"
                ),
                "models/_models.yml": """\
                version: 2
                models:
                  - name: p
                    columns:
                      - name: id
                        data_tests: [unique, not_null]
            """,
            }
        ),
        counterexamples=0,
    )


@pytest.mark.parametrize(
    "config",
    [
        ", incremental_strategy='append'",
        ", unique_key='id', incremental_strategy='append'",
        ", unique_key='id'",
        ", unique_key='id', incremental_strategy='merge'",
        ", unique_key='id', incremental_strategy='delete+insert'",
        ", unique_key=['id', 'cents'], incremental_strategy='delete+insert'",
        ", unique_key='id', incremental_strategy='merge', merge_update_columns=['cents']",
        ", unique_key='id', incremental_strategy='merge', on_schema_change='append_new_columns'",
        ", unique_key='id', incremental_strategy='delete+insert', "
        "incremental_predicates=['id > 7']",
        ", unique_key='cents', incremental_strategy='merge'",
    ],
)
def test_an_incremental_models_tests_are_never_skippable(make_project, config: str) -> None:
    """An incremental run writes rows the full refresh's proof does not
    cover, whatever its strategy: a NULL in a `delete+insert` key matches no
    old row, `merge_update_columns` keeps old values beside new ones, and
    rows of an older model version stay (#3694). `dbt build` keeps the tests,
    which are still proved of the SELECT."""
    res = _incremental(make_project, config)
    assert statuses(res["p"]) == {"unique(id)": "proved", "not_null(id)": "proved"}
    assert [t.skippable for t in res["p"].tests] == [False, False]
    assert not res.skippable
    assert "dbt build may skip them" not in str(res)
    assert "proved of its SELECT, and dbt build still runs them" in str(res)


def test_a_warn_test_of_an_incremental_model_is_not_assumed_downstream(make_project) -> None:
    """A `unique` with severity warn on an `append` model is proved of the
    full refresh only, and `dbt build` goes on when it fails: the model
    downstream cannot assume it (#3693)."""
    res = sverify_dbt.check(
        make_project(
            {
                "models/_sources.yml": SOURCES,
                "models/inc_ids.sql": (
                    "{{ config(materialized='incremental', incremental_strategy='append') }}\n"
                    "select id from {{ source('raw', 'payments') }}\n"
                ),
                "models/downstream.sql": "select id from {{ ref('inc_ids') }}\n",
                "models/_models.yml": """\
                version: 2
                models:
                  - name: inc_ids
                    columns:
                      - name: id
                        data_tests:
                          - unique:
                              config: {severity: warn}
                  - name: downstream
                    columns:
                      - name: id
                        data_tests: [unique]
            """,
            }
        ),
        counterexamples=0,
    )
    assert statuses(res["inc_ids"]) == {"unique(id)": "proved"}
    assert statuses(res["downstream"]) == {"unique(id)": "not_proved"}
    assert any(
        "unique(id)" in s and "proved of its SELECT only" in s
        for s in res["downstream"].not_assumed
    )
    assert not res.skippable


def test_a_post_hook_keeps_the_models_tests_in_dbt_build(make_project) -> None:
    """A post-hook runs on the built table before dbt tests it, and may
    change it (#3701): the tests stay proved of the SELECT, are not
    skippable, and a warn test is no precondition downstream (#3693)."""
    res = sverify_dbt.check(
        make_project(
            {
                "models/_sources.yml": SOURCES,
                "models/m.sql": (
                    "{{ config(materialized='table', "
                    "post_hook='update {{ this }} set id = null where id = 1') }}\n"
                    "select id from {{ source('raw', 'payments') }}\n"
                ),
                "models/n.sql": "select id from {{ ref('m') }}\n",
                "models/_models.yml": """\
                version: 2
                models:
                  - name: m
                    columns:
                      - name: id
                        data_tests:
                          - not_null:
                              config: {severity: warn}
                  - name: n
                    columns:
                      - name: id
                        data_tests: [not_null]
            """,
            }
        ),
        counterexamples=0,
    )
    assert statuses(res["m"]) == {"not_null(id)": "proved"}
    assert [t.skippable for t in res["m"].tests] == [False]
    assert any("the project has hooks" in n for n in res["m"].notes)
    assert "model.tiny.m: post-hook `update" in str(res)
    assert statuses(res["n"]) == {"not_null(id)": "not_proved"}
    assert not res.skippable


@pytest.mark.parametrize(
    ("sql", "column"),
    [
        # A CTE named like the input: the ref must read the input (#3697).
        (
            "with payments as (select cents from {{ source('raw', 'payments') }} "
            "where cents is not null)\n"
            "select a.cents from {{ source('raw', 'payments') }} a "
            "left join payments p on a.cents = p.cents\n",
            "cents",
        ),
        # A column alias list renames the input's columns by position (#3698):
        # `id` is the source's `cents`.
        ("select id from {{ source('raw', 'payments') }} as p(cents, id)\n", "id"),
    ],
)
def test_the_checked_sql_reads_what_dbt_reads(make_project, sql: str, column: str) -> None:
    """Rewriting a ref into its input name keeps what the query reads: the
    column is the source's `cents`, which no test keeps from being NULL."""
    res = sverify_dbt.check(
        make_project(
            {
                "models/_sources.yml": SOURCES,
                "models/m.sql": sql,
                "models/_models.yml": """\
                version: 2
                models:
                  - name: m
                    columns:
                      - name: COLUMN
                        data_tests: [not_null]
            """.replace("COLUMN", column),
            }
        ),
        counterexamples=0,
    )
    assert res["m"].refused is None
    assert statuses(res["m"]) == {f"not_null({column})": "not_proved"}


def test_no_manifest(tmp_path: Path) -> None:
    """An adapter no profile reads: `test_adapters.py`."""
    with pytest.raises(sverify_dbt.ProjectError, match="dbt compile"):
        sverify_dbt.check(tmp_path / "nowhere")


def test_needs_become_suggested_source_tests(make_project, capsys) -> None:
    root = make_project(
        {
            "models/_sources.yml": """\
            version: 2
            sources:
              - name: raw
                schema: main
                tables:
                  - name: subs
                    columns:
                      - name: mrr
                        data_type: bigint
                        data_tests:
                          - not_null
        """,
            "models/arr.sql": "select mrr * 12 as arr from {{ source('raw', 'subs') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: arr
                columns:
                  - name: arr
                    data_tests: [not_null]
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    m = res["arr"]
    assert [(n.on, n.column) for n in m.needed] == [
        ("source('raw', 'subs')", "mrr"),
        ("source('raw', 'subs')", "mrr"),
    ]
    assert "mrr * 12" in (m.needed[0].why or "")
    assert statuses(m) == {"not_null(arr)": "not_proved"}
    # `arr` is never NULL by the source's own test; the model may still overflow (#701).
    assert (m.tests[0].why or "").startswith("it holds, but the model may fail")
    assert "on source('raw', 'subs'), column mrr: dbt_utils.accepted_range" in str(res)
    [a, b] = res.suggestions()
    assert (a.relation.name, a.column) == ("subs", "mrr")
    text = res.suggestions_yaml()
    data = yaml.safe_load(text)
    [source] = data["sources"]
    [table] = source["tables"]
    [col] = table["columns"]
    assert (source["name"], table["name"], col["name"]) == ("raw", "subs", "mrr")
    ranges = [t["dbt_utils.accepted_range"]["arguments"] for t in col["data_tests"]]
    assert {k for r in ranges for k in r} == {"min_value", "max_value", "inclusive"}
    assert "# arr: overflow in `mrr * 12` otherwise" in text
    assert main(["suggest", str(root)]) == 0
    assert capsys.readouterr().out == text


@pytest.mark.parametrize(
    ("option", "file"), [(["--output", "tests.yml"], "tests.yml"), (["-o"], "FILE")]
)
def test_suggest_output_is_removed_and_says_what_to_write(option, file, tmp_path, capsys):
    """#6063: the shell writes the file. The error comes before the project is read."""
    with pytest.raises(SystemExit) as stop:
        main(["suggest", str(tmp_path), *option])
    assert stop.value.code == 2
    assert f"--output is removed: end the command with `> {file}`" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["suggest", "--help"])
    assert "--output" not in capsys.readouterr().out


def test_a_seed_takes_its_types_from_the_catalog_of_the_loaded_table(make_project):
    """The dbt default: a seed states no types. Once `dbt seed` has loaded it,
    `dbt docs generate` records the table's real types; before, the refusal
    says what to run (#1586). The CSV is not sniffed: DuckDB reads `1` as
    BIGINT where dbt-duckdb loads INTEGER."""
    from conftest import dbt

    root = make_project(
        {
            "seeds/raw_orders.csv": "id,cents\n1,100\n2,250\n",
            "models/stg.sql": "select id, cents from {{ ref('raw_orders') }}\n",
        }
    )
    why = sverify_dbt.check(root, counterexamples=0)["stg"].refused
    assert why is not None
    assert why.startswith("ref('raw_orders') has no column types") and "`dbt seed`" in why
    dbt(root, "seed")
    dbt(root, "docs", "generate")
    assert sverify_dbt.check(root, counterexamples=0)["stg"].refused is None


def test_a_missing_column_type_message_parses(make_project):
    res = sverify_dbt.check(
        make_project(
            {
                "models/_sources.yml": (
                    "version: 2\nsources:\n  - name: raw\n    schema: main\n"
                    "    tables:\n      - name: payments\n"
                ),
                "models/p.sql": "select 1 as id from {{ source('raw', 'payments') }}\n",
            }
        ),
        counterexamples=0,
    )
    why = res["p"].refused
    assert why is not None and why.startswith("source('raw', 'payments') has no column types")


def test_an_incremental_model_compiled_after_its_run_asks_for_full_refresh(make_project):
    """After `dbt run`, a plain compile renders the `{{ this }}` branch (#1586)."""
    from conftest import dbt

    root = make_project(
        {
            "seeds/raw.csv": "id\n1\n2\n",
            "models/p.sql": (
                "{{ config(materialized='incremental') }}\n"
                "select id from {{ ref('raw') }}\n"
                "{% if is_incremental() %}\n"
                "where id > (select max(id) from {{ this }})\n"
                "{% endif %}\n"
            ),
        }
    )
    dbt(root, "seed")
    dbt(root, "run")
    dbt(root, "docs", "generate")
    dbt(root, "compile")
    why = sverify_dbt.check(root, counterexamples=0)["p"].refused
    assert why and "dbt compile --full-refresh" in why and "{{ this }}" in why
    dbt(root, "compile", "--full-refresh")
    assert sverify_dbt.check(root, counterexamples=0)["p"].refused is None


def test_selectors_need_a_check_of_the_whole_project(shop: Path, tmp_path: Path) -> None:
    """A selector written from `--select` would drop every other model's proved
    tests, so `dbt build` would run them again (#891, 1.6)."""
    partial = sverify_dbt.check(shop, select=["stg_orders"], counterexamples=0)
    with pytest.raises(ValueError, match="whole project"):
        partial.write_selectors(tmp_path / "selectors.yml")
    with pytest.raises(SystemExit) as e:
        main(["check", str(shop), "--select", "stg_orders", "--selectors"])
    assert e.value.code == 2
    full = sverify_dbt.check(shop, counterexamples=0)
    assert full.write_selectors(tmp_path / "selectors.yml").is_file()


def test_an_unreadable_condition_is_dropped_and_the_rest_proved() -> None:
    """#699: `verify` names the condition it cannot read; sverify-dbt drops it
    and proves the others, in one retry per bad condition (no dbt needed)."""
    from types import SimpleNamespace
    from typing import Any, cast

    from sverify_dbt.adapters import engine
    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult, TestResult

    bad, good = (
        TestResult(test=None, name=None, label="bad", kind="test"),
        TestResult(test=None, name=None, label="good", kind="test"),
    )
    res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="m")
    res.sql = "SELECT x FROM t"
    ensures = [(bad, ["zz > 1"]), (good, ["x IS NOT NULL"])]
    report = _Checker._verify(
        cast(
            Any,
            SimpleNamespace(
                counterexamples=0,
                engine=engine("duckdb"),
                _drop=_Checker._drop,
                _isolate=_Checker._isolate,
            ),
        ),
        res,
        {"t": {"x": "BIGINT NOT NULL"}},
        {},
        ensures,
    )
    assert bad.status == "not_checked" and "cannot read" in (bad.why or "")
    assert good.status == "pending" and report is not None
    assert [r.condition for r in report.ensures] == ["x IS NOT NULL"]


def test_an_inputs_condition_stays_when_a_test_of_the_same_text_is_unreadable() -> None:
    """#4935 (ruling 495, A4): `x > 0` on the input reads, the model's test
    `x > 0` does not (the model renames `x`). Only the test is dropped; the
    input's condition stays assumed."""
    from types import SimpleNamespace
    from typing import Any, cast

    from sverify_dbt.adapters import engine
    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult, TestResult

    bad, good = (
        TestResult(test=None, name=None, label="x > 0", kind="test"),
        TestResult(test=None, name=None, label="y not null", kind="test"),
    )
    res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="m")
    res.sql = "SELECT x AS y FROM t"
    requires = {"t": ["x > 0"]}
    report = _Checker._verify(
        cast(
            Any,
            SimpleNamespace(
                counterexamples=0,
                engine=engine("duckdb"),
                _drop=_Checker._drop,
                _isolate=_Checker._isolate,
            ),
        ),
        res,
        {"t": {"x": "BIGINT"}},
        requires,
        [(bad, ["x > 0"]), (good, ["y IS NOT NULL"])],
    )
    assert bad.status == "not_checked" and "cannot read" in (bad.why or "")
    assert requires == {"t": ["x > 0"]} and res.not_assumed == []
    assert report is not None and [r.condition for r in report.ensures] == ["y IS NOT NULL"]


def test_a_refusal_after_planning_is_isolated_to_its_test() -> None:
    """A refusal `ConditionError` does not name (the checker's) skips only the
    test whose conditions fail; the others are proved."""
    from sverify.errors import UnsupportedError

    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult, TestResult

    bad, good = (
        TestResult(test=None, name=None, label="bad", kind="test"),
        TestResult(test=None, name=None, label="good", kind="test"),
    )
    res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="m")

    def go(req: dict, ens: list) -> str:
        if "boom" in ens:
            raise UnsupportedError("the checker refuses boom")
        return "report"

    out = _Checker._isolate(
        go, res, {"t": []}, [(bad, ["boom"]), (good, ["ok"])], UnsupportedError("x")
    )
    assert out == "report" and bad.status == "not_checked" and good.status == "pending"


def test_a_source_read_from_files_takes_the_files_types(make_project, tmp_path: Path) -> None:
    """dbt-duckdb reads a source with `meta.external_location` from files; its
    columns are typed as DuckDB reads the file, from the project's directory
    (#3171, the shape of nba-monte-carlo's sources). A missing file and a URL
    are refusals that say so."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "games.csv").write_text("id,pts\n1,100\n2,98\n")
    root = make_project(
        {
            "models/_sources.yml": """\
            version: 2
            sources:
              - name: files
                meta: {external_location: "../data/{identifier}.csv"}
                tables:
                  - name: games
                  - name: missing
              - name: remote
                meta: {external_location: "s3://bucket/{identifier}.parquet"}
                tables:
                  - name: scores
            """,
            "models/games.sql": "select id, pts from {{ source('files', 'games') }} "
            "where id is not null\n",
            "models/missing.sql": "select * from {{ source('files', 'missing') }}\n",
            "models/scores.sql": "select * from {{ source('remote', 'scores') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: games
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert res["games"].refused is None
    assert statuses(res["games"]) == {"not_null(id)": "proved"}
    assert any("reads from '../data/games.csv'" in n for n in res["games"].notes)
    assert "whose columns DuckDB cannot read" in (res["missing"].refused or "")
    assert "a URL sverify-dbt does not open" in (res["scores"].refused or "")


def test_current_timestamp_points_to_run_started_at(make_project) -> None:
    """A clock function sverify refuses (ruling 385) points to dbt's
    `run_started_at`, which compiles to a literal the lift reads; `random()`
    keeps sverify's own hint. `transaction_timestamp()` stays refused where
    the lift reads CURRENT_TIMESTAMP from the run's context (#1098)."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/now.sql": (
                "select id, transaction_timestamp() as t from {{ source('raw', 'payments') }}\n"
            ),
            "models/dice.sql": ("select id, random() as r from {{ source('raw', 'payments') }}\n"),
            "models/started.sql": (
                "select id, '{{ run_started_at }}'::timestamptz as t "
                "from {{ source('raw', 'payments') }}\n"
            ),
            "models/_models.yml": """\
            version: 2
            models:
              - name: now
                columns:
                  - {name: id, data_tests: [not_null]}
              - name: started
                columns:
                  - {name: id, data_tests: [not_null]}
              - name: started_date
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
            "models/started_date.sql": (
                "select id, '{{ run_started_at.date() }}'::date as d "
                "from {{ source('raw', 'payments') }}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    why = res["now"].refused or ""
    assert "gives another value on every run" in why and "run_started_at" in why
    assert "pass the value in" not in why
    assert res["started"].refused is None
    assert "'::timestamptz as t" in (res["started"].sql or "")
    assert statuses(res["started"]) == {"not_null(id)": "proved"}
    assert statuses(res["started_date"]) == {"not_null(id)": "proved"}
    assert "run_started_at.date()" in why
    dice = res["dice"].refused or ""
    assert "pass the value in" in dice and "run_started_at" not in dice


def test_a_source_read_by_its_relation_name_is_an_input(make_project) -> None:
    """A package macro may read a source by its relation name, without
    `source()` (Fivetran's `union_data`, #3170): the source's tests still hold
    of the table read, so they prove the model's. A name no relation of the
    manifest has stays refused."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/by_name.sql": "select id from {{ target.database }}.main.payments\n",
            "models/unknown.sql": "select * from {{ target.database }}.main.glue__payments\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: by_name
                columns:
                  - {name: id, data_tests: [not_null, unique]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["by_name"]) == {"not_null(id)": "proved", "unique(id)": "proved"}
    assert "no ref or source" in (res["unknown"].refused or "")


def test_a_seed_loaded_as_a_sources_table_is_not_a_second_input(make_project) -> None:
    """Fivetran's integration tests load each source's table as a seed of the
    same name. A model reading the source, by `source()` or by name, has the
    source as its input, never also the untyped seed (#3170). A snapshot read
    by name stays refused: dbt may refresh it after the model runs."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "seeds/payments.csv": "id,cents,kind\n1,100,card\n",
            "models/by_source.sql": "select id from {{ source('raw', 'payments') }}\n",
            "models/by_name.sql": "select id from {{ target.database }}.main.payments\n",
            "snapshots/snap.sql": (
                "{% snapshot snap %}{{ config(target_schema='main', unique_key='id', "
                "strategy='check', check_cols='all') }} select 1 as id {% endsnapshot %}\n"
            ),
            "models/reads_snapshot.sql": "select id from {{ target.database }}.main.snap\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: by_source
                columns:
                  - {name: id, data_tests: [not_null]}
              - name: by_name
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["by_source"]) == {"not_null(id)": "proved"}
    assert statuses(res["by_name"]) == {"not_null(id)": "proved"}
    # The seed's load and the source's tests have no order (#6511).
    for name in ("by_source", "by_name"):
        assert [t.skippable for t in res[name].tests] == [False]
        assert "(written by ref('payments'))" in str(res[name])
    assert "no ref or source" in (res["reads_snapshot"].refused or "")


def test_a_snapshot_without_a_catalog_is_not_read_by_its_yaml_columns(make_project) -> None:
    """dbt adds its own columns to a snapshot, so one `id` in the YAML is not its table:
    a `select *` of it is refused, naming `dbt docs generate` (#4527)."""
    root = make_project(
        {
            "snapshots/snap.sql": (
                "{% snapshot snap %}{{ config(target_schema='main', unique_key='id', "
                "strategy='check', check_cols='all') }} select 1 as id {% endsnapshot %}\n"
            ),
            "models/n.sql": "select count(*) as n from {{ ref('snap') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: n
                columns:
                  - {name: n, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert "is a snapshot" in (res["n"].refused or "")


def test_a_quoted_column_is_read_unquoted(make_project) -> None:
    """dbt names a `quote: true` column `"org_cd"` in its tests; sverify-dbt
    reads it as DuckDB does, and the source's tests prove the model's (#3159,
    the shape of cagov's department_of_finance sources)."""
    root = make_project(
        {
            "models/_sources.yml": """\
            version: 2
            sources:
              - name: dof
                schema: main
                tables:
                  - name: budgets
                    columns:
                      - name: org_cd
                        data_type: varchar
                        quote: true
                        data_tests: [not_null, unique]
            """,
            "models/stg_budgets.sql": "select org_cd from {{ source('dof', 'budgets') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: stg_budgets
                columns:
                  - name: org_cd
                    quote: true
                    data_tests: [not_null, unique]
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["stg_budgets"]) == {
        "not_null(org_cd)": "proved",
        "unique(org_cd)": "proved",
    }


def test_an_input_condition_sverify_rejects_is_left_out() -> None:
    """A condition `verify` rejects as written (a ValueError, such as a
    column it does not know) leaves out that input test only; the model is
    still checked (#3159)."""
    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult, TestResult

    good = TestResult(test=None, name=None, label="good", kind="test")
    res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="m")

    def go(req: dict, ens: list) -> str:
        if "bad" in req.get("t", []):
            raise ValueError("unique() names unknown columns: ['\"x\"']")
        return "report"

    requires = {"t": ["bad", "ok"]}
    out = _Checker._isolate(go, res, requires, [(good, ["fine"])], ValueError("first"))
    assert out == "report" and requires == {"t": ["ok"]}
    assert good.status == "pending"
    assert res.not_assumed == [
        "t: bad: sverify cannot read it (unique() names unknown columns: ['\"x\"'])"
    ]


def test_a_manifest_of_another_schema_version_warns(tmp_path: Path) -> None:
    """sverify-dbt reads manifest v12; an older one reads, with a warning (#891, 1.8)."""
    import json

    from sverify_dbt.manifest import ProjectError, load

    (tmp_path / "target").mkdir()
    meta = {"dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v11.json"}
    (tmp_path / "target" / "manifest.json").write_text(json.dumps({"metadata": meta}))
    with pytest.warns(UserWarning, match="schema v12.*v11"), pytest.raises(ProjectError):
        load(tmp_path)  # the adapter check follows


def test_sverify_dbt_and_sverify_are_one_version() -> None:
    assert sverify_dbt.__version__ == sverify.__version__


def test_a_sverify_of_another_version_stops_the_import(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import importlib.metadata

    real = importlib.metadata.version
    monkeypatch.setattr(
        importlib.metadata, "version", lambda n: "0.0.1" if n == "sverify-dbt" else real(n)
    )
    with pytest.raises(ImportError, match="needs sverify"):
        importlib.reload(sverify_dbt)
    monkeypatch.undo()
    importlib.reload(sverify_dbt)


def test_suggest_names_the_source_test_for_a_null_that_comes_through_an_expression(
    make_project,
) -> None:
    """`fct.not_null(order_day)` fails on `ordered_at = NULL`; sverify itself
    suggests nothing, so sverify-dbt tries `not_null` on the inputs (#1994)."""
    root = make_project(
        {
            "models/_sources.yml": """\
            version: 2
            sources:
              - name: raw
                schema: main
                tables:
                  - name: orders
                    columns:
                      - {name: id, data_type: bigint, data_tests: [not_null]}
                      - {name: ordered_at, data_type: timestamp}
                      - {name: note, data_type: varchar}
        """,
            "models/fct.sql": (
                "select id, cast(ordered_at as date) as order_day, note\n"
                "from {{ source('raw', 'orders') }}\n"
            ),
            "models/_models.yml": """\
            version: 2
            models:
              - name: fct
                columns:
                  - name: order_day
                    data_tests: [not_null]
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["fct"]) == {"not_null(order_day)": "not_proved"}
    [s] = res.suggestions()
    assert (s.relation.name, s.column, s.test) == ("orders", "ordered_at", "not_null")
    assert "fct: proves not_null(order_day)" in s.why


def test_an_avg_range_is_checked_by_dbt(shop: Path, tmp_path: Path) -> None:
    """DuckDB's `AVG` of three 0.1s is 0.10000000000000002: a range test on
    it holds under the reference and not under DuckDB's own profile, whose
    verdict dbt's native run cites, so dbt runs it (ruling 375 D1)."""
    import shutil
    import textwrap

    from conftest import PROFILE, dbt

    root = tmp_path / "avg"
    files = {
        "dbt_project.yml": "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\n",
        "profiles.yml": PROFILE.format(path=root / "tiny.duckdb"),
        "packages.yml": (shop / "packages.yml").read_text(),
        "package-lock.yml": (shop / "package-lock.yml").read_text(),
        "models/_sources.yml": """\
        version: 2
        sources:
          - name: raw
            schema: main
            tables:
              - name: readings
                columns:
                  - {name: g, data_type: integer, data_tests: [not_null]}
                  - name: x
                    data_type: double
                    data_tests:
                      - not_null
                      - dbt_utils.accepted_range: {arguments: {min_value: 0, max_value: 0.1}}
        """,
        "models/means.sql": (
            "select g, avg(x) as a from {{ source('raw', 'readings') }} group by g\n"
        ),
        "models/_models.yml": """\
        version: 2
        models:
          - name: means
            columns:
              - name: a
                data_tests:
                  - dbt_utils.accepted_range: {arguments: {max_value: 0.1}}
        """,
    }
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(textwrap.dedent(text))
    shutil.copytree(shop / "dbt_packages", root / "dbt_packages")
    dbt(root, "compile")
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["means"]) == {"dbt_utils.accepted_range(a)": "not_proved"}
    assert res["means"].tests[0].reason == "profile_open"
    # DuckDB's order of additions is open, so two runs may give two means (#5203).
    assert not res["means"].deterministic
    assert res.skippable == []


def test_a_model_that_reads_its_input_three_times_costs_nothing_per_level(make_project) -> None:
    """DuckDB inlines a view into every query that reads it, so models that read a
    model several times, 12 levels deep, bind to 3**12 scans if the scratch database
    holds them as views (#3169: tuva's chunks went past 10 GB). It holds empty tables."""
    files = {
        "models/_sources.yml": SOURCES,
        "models/m0.sql": "select kind from {{ source('raw', 'payments') }}\n",
    }
    for k in range(1, 13):
        ref = "{{ ref('m" + str(k - 1) + "') }}"
        files[f"models/m{k}.sql"] = " union all ".join([f"select kind from {ref}"] * 3) + "\n"
    root = make_project(files)
    from sverify_dbt.check import _Checker
    from sverify_dbt.manifest import load

    checker = _Checker(load(root, "target"), 0)
    checker.run(None)
    kinds = {
        k
        for (k,) in checker.engine.con.execute(  # type: ignore[attr-defined]
            "select table_type from information_schema.tables"
        ).fetchall()
    }
    assert kinds == {"BASE TABLE"}
    assert checker.results["model.tiny.m12"].refused is None


def test_a_test_dbt_runs_another_macro_or_jinja_for_is_not_checked(make_project) -> None:
    """A project's own `test_not_null` overrides dbt's, and checks more
    (#3700); an `accepted_values` list written as Jinja stays unrendered in
    the manifest (#3699). Neither is proved."""
    root = make_project(
        {
            "dbt_project.yml": (
                "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\n"
                "vars: {statuses: [paid]}\n"
            ),
            "macros/not_null.sql": """\
            {% test not_null(model, column_name) %}
            select * from {{ model }}
            where {{ column_name }} is null or {{ column_name }} = 'a'
            {% endtest %}
            """,
            # Dispatch looks in the root project first.
            "macros/unique.sql": """\
            {% macro default__test_unique(model, column_name) %}
            select 1 from {{ model }} where {{ column_name }} = 'b'
            {% endmacro %}
            """,
            "models/m.sql": "select 'a' as status, 'b' as other\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: m
                columns:
                  - name: status
                    data_tests: [not_null]
                  - name: other
                    data_tests:
                      - unique
                      - accepted_values:
                          arguments: {values: "{{ var('statuses') }}"}
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)["m"]
    why = {t.label: (t.status, t.why or "") for t in res.tests}
    assert why["not_null(status)"] == (
        "not_checked",
        "dbt runs macro.tiny.test_not_null for it, not a test sverify-dbt reads; " + _RUNS,
    )
    assert why["unique(other)"] == (
        "not_checked",
        "dbt runs macro.tiny.default__test_unique for it, not a test sverify-dbt reads; " + _RUNS,
    )
    status, reason = why["accepted_values(other)"]
    assert status == "not_checked" and "is Jinja" in reason


def test_a_seed_typed_on_some_columns_asks_for_the_catalog(make_project) -> None:
    """A seed whose `column_types` names some of its columns is not a table
    of those columns only: its CSV has more, so it is refused with what to
    run, as an untyped seed is (#3720). Typed on every column, it is read."""
    from conftest import dbt

    files = {
        "seeds/customers.csv": "id,zip,name\n1,02134,ann\n",
        "models/names.sql": "select id, name from {{ ref('customers') }}\n",
        "seeds/_seeds.yml": """\
        version: 2
        seeds:
          - name: customers
            config: {column_types: {zip: varchar}}
        """,
    }
    root = make_project(files)
    why = sverify_dbt.check(root, counterexamples=0)["names"].refused or ""
    assert why.startswith("ref('customers') has no column type for id, name"), why
    assert "`dbt seed`" in why
    dbt(root, "seed")
    dbt(root, "docs", "generate")
    assert sverify_dbt.check(root, counterexamples=0)["names"].refused is None

    files["seeds/_seeds.yml"] = files["seeds/_seeds.yml"].replace(
        "{zip: varchar}", "{id: integer, zip: varchar, name: varchar}"
    )
    (root / "target" / "catalog.json").unlink()
    root = make_project(files)
    assert sverify_dbt.check(root, counterexamples=0)["names"].refused is None


def test_each_version_of_a_model_is_an_input_of_its_own(make_project) -> None:
    """The versions of a versioned model share its name: each is its own
    input table, and the report names the version (#3721)."""
    root = make_project(
        {
            "models/dim_v1.sql": "select 1 as id\n",
            "models/dim_v2.sql": "select 1 as id, 'x' as name\n",
            "models/a.sql": "select id from {{ ref('dim', v=1) }}\n",
            "models/b.sql": "select id, name from {{ ref('dim', v=2) }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: dim
                latest_version: 2
                versions: [{v: 1}, {v: 2}]
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert res["a"].refused is None
    assert res["b"].refused is None  # it reads v2's `name`
    assert sorted(m.ref for m in res.models if m.name == "dim") == [
        "ref('dim', v=1)",
        "ref('dim', v=2)",
    ]


def test_the_selector_selects_the_proved_tests_only(make_project) -> None:
    """The selector names each proved test by its package and path, among
    tests only: a model in a directory of the test's name is not excluded
    from `dbt build`, nor is a test whose path starts with the proved one's
    (#3722)."""
    root = make_project(
        {
            "models/stg.sql": "select 1 as id\n",
            "models/not_null_stg_id/inner.sql": "select 2 as id\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: stg
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert [t.name for t in res.skippable] == ["not_null_stg_id"]
    res.write_selectors(root / "selectors.yml")
    assert _selected(root) == {t.test for t in res.skippable}


def _with_package(make_project, tmp_path: Path) -> Path:
    """A project with a local package `pkg`, installed by `dbt deps`."""
    import textwrap

    from conftest import PROFILE, dbt

    pkg = tmp_path / "pkg"
    files = {
        "dbt_project.yml": "name: pkg\nversion: '1.0'\nconfig-version: 2\n",
        "seeds/t.csv": "id,extra\n1,2\n",
        "seeds/_s.yml": """\
        version: 2
        seeds:
          - name: t
            columns:
              - {name: id, data_type: integer}
        """,
        "models/m.sql": "select 1 as id\n",
    }
    for path, text in files.items():
        (pkg / path).parent.mkdir(parents=True, exist_ok=True)
        (pkg / path).write_text(textwrap.dedent(text))
    # `make_project` compiles, which needs the package installed: install first.
    root = tmp_path / "tiny"
    root.mkdir()
    (root / "packages.yml").write_text(f"packages:\n  - local: {pkg}\n")
    (root / "dbt_project.yml").write_text(
        "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\n"
    )
    (root / "profiles.yml").write_text(PROFILE.format(path=root / "tiny.duckdb"))
    dbt(root, "deps")
    return make_project(
        {
            "seeds/t.csv": "x,y\n1,2\n",
            "seeds/_s.yml": "version: 2\nseeds:\n  - {name: t, config: {alias: t_root}}\n",
            "models/root.sql": "select * from {{ ref('pkg', 't') }}\n",
        }
    )


def test_a_packaged_seed_is_read_from_its_own_package(make_project, tmp_path: Path) -> None:
    """A dependency's seed is typed from its own CSV, not the root project's
    file of the same path (#4528)."""
    from sverify_dbt.manifest import load

    project = load(_with_package(make_project, tmp_path))
    seed = project.relations["seed.pkg.t"]
    assert seed.header == ["id", "extra"]
    assert seed.path == "dbt_packages/pkg/seeds/t.csv"
    assert seed.declared_types() is None  # `extra` has no type


def test_a_packaged_model_names_its_file_in_the_package(make_project, tmp_path: Path) -> None:
    """A finding on a dependency's model names the file under the project root (#4528)."""
    from sverify_dbt.manifest import load

    project = load(_with_package(make_project, tmp_path))
    m = project.relations["model.pkg.m"]
    assert m.path == "dbt_packages/pkg/models/m.sql"


def test_the_selector_leaves_out_a_fqn_an_unproved_test_shares(make_project) -> None:
    """Two tests named `quality` of different models have one fqn: the
    selector does not name it when only one is proved (#4519)."""
    root = make_project(
        {
            "models/a.sql": "select 1 as id\n",
            "models/b.sql": "select null::int as id\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: a
                columns:
                  - {name: id, data_tests: [{not_null: {name: quality}}]}
              - name: b
                columns:
                  - {name: id, data_tests: [{not_null: {name: quality}}]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert len(res.skippable) == 1
    res.write_selectors(root / "selectors.yml")
    assert _selected(root) <= {t.test for t in res.skippable}


def test_a_fqn_selects_across_packages_as_dbt_does() -> None:
    """dbt's `fqn` method also matches a value without the package, so
    `p.quality` selects another package's `p.quality` test too (#4519)."""
    from sverify_dbt.result import _fqn_selects

    assert _fqn_selects("p.quality", ["p", "quality"])
    assert _fqn_selects("p.quality", ["other", "p", "quality"])
    assert _fqn_selects("p.q", ["other", "p", "q", "extra"])
    assert not _fqn_selects("p.q", ["p", "quality"])


@pytest.mark.parametrize("on_model", [False, True], ids=["column", "model"])
@pytest.mark.parametrize("kind", ["not_null", "primary_key"])
def test_dbt_on_duckdb_stops_on_a_null_under_a_contract(
    make_project, kind: str, on_model: bool
) -> None:
    """What `DuckDBEngine.contract_stops_null` states. dbt leaves a `not_null` on the model out
    of the DDL, so that one builds the table with the NULL (#6490)."""
    from sverify_dbt.adapters import DuckDBEngine

    assert kind in DuckDBEngine.contract_stops_null
    column: dict[str, Any] = {"name": "id", "data_type": "integer"}
    held: dict[str, Any] = {
        "name": "held",
        "config": {"materialized": "table", "contract": {"enforced": True}},
        "columns": [column],
    }
    if on_model:
        held["constraints"] = [{"type": kind, "columns": ["id"]}]
    else:
        column["constraints"] = [{"type": kind}]
    for sql, built in (("select 1 as id", True), ("select null::integer as id", False)):
        root = make_project(
            {
                "models/held.sql": sql,
                "models/held.yml": json.dumps({"version": 2, "models": [held]}),
            }
        )
        if built or (on_model and kind == "not_null"):
            dbt(root, "run")
        else:
            with pytest.raises(RuntimeError, match="dbt run failed"):
                dbt(root, "run")


def _selected(root: Path) -> set[str]:
    """The unique ids of the nodes `selector:sverify_proved` selects."""
    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    res = runner.invoke(
        [
            "ls",
            "--project-dir",
            str(root),
            "--profiles-dir",
            str(root),
            "--select",
            "selector:sverify_proved",
            "--output",
            "json",
            "--output-keys",
            "unique_id",
            "--quiet",
        ]
    )
    assert res.success, res.exception
    return {json.loads(line)["unique_id"] for line in res.result}


def test_a_test_of_several_models_is_listed_and_counted(make_project) -> None:
    """A singular test that reads two models is on neither: it is listed
    once, for the project, as not checked, and counts in the summary and
    the `unproved` gate (#3723)."""
    root = make_project(
        {
            "models/x.sql": "select 1 as id\n",
            "models/y.sql": "select 1 as id\n",
            "tests/reconcile.sql": (
                "select x.id from {{ ref('x') }} x left join {{ ref('y') }} y "
                "on x.id = y.id where y.id is null\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert [(t.name, t.status) for t in res.project_tests] == [("reconcile", "not_checked")]
    assert res.summary().endswith("1 test(s): 0 proved, 0 not proved, 1 not checked")
    assert "  reconcile: a singular test: sverify-dbt reads generic tests only" in str(res)
    assert main(["check", str(root), "--fail-on", "unproved", "--counterexamples", "0"]) == 1
    assert main(["check", str(root), "--counterexamples", "0"]) == 0


def test_a_verdict_under_another_profile_is_open() -> None:
    """A test is proved only from the verdict on its adapter's engine (F375):
    a `meaning` under another profile, or none, proves nothing (#3696)."""
    from types import SimpleNamespace
    from typing import Any, cast

    from sverify.types import ConditionMeaning

    from sverify_dbt.check import _Checker

    me = cast(Any, SimpleNamespace(engine=SimpleNamespace(semantics="spark", title="Spark")))
    me._profile_open = lambda r: _Checker._profile_open(me, r)

    def report(meaning: Any) -> Any:
        return SimpleNamespace(semantics="portable", meaning=meaning)

    def why(meaning: Any, row: Any = None) -> str | None:
        return _Checker._engine_open(me, report(meaning), [SimpleNamespace(meaning=row)])

    spark = SimpleNamespace(semantics="spark", open=())
    opened = SimpleNamespace(semantics="spark", open=("sum_order", "zero_sign"))
    assert why(spark) is None
    for meaning in (None, SimpleNamespace(semantics="polars", open=())):
        assert "no verdict under Spark's own profile" in (why(meaning) or "")
    # With an option open, the condition's own verdict decides (F685); without one, none is proved.
    assert why(opened, ConditionMeaning(True)) is None
    assert "(zero_sign)" in (why(opened, ConditionMeaning(False, ("zero_sign",))) or "")
    for row in (ConditionMeaning(False), None):
        assert "(sum_order, zero_sign)" in (why(opened, row) or "")
    # What `deterministic` asks too: only a verdict under this profile with nothing open (#5203).
    opens = [_Checker._profile_open(me, report(m)) for m in (spark, None, opened)]
    assert opens == [(), None, ("sum_order", "zero_sign")]
    me.engine.semantics = "duckdb"
    duckdb = SimpleNamespace(semantics="duckdb", meaning=None)
    assert _Checker._engine_open(me, duckdb, [SimpleNamespace(meaning=None)]) is None


def test_a_model_is_deterministic_only_by_a_verdict_under_its_engines_profile() -> None:
    """The portable flag alone says nothing of a native run: no verdict under the adapter's
    engine, or one that leaves an option open, makes the field false (#5203)."""
    from types import SimpleNamespace
    from typing import Any, cast

    from sverify_dbt.check import _Checker
    from sverify_dbt.result import ModelResult

    me = cast(Any, _Checker.__new__(_Checker))
    me.engine = SimpleNamespace(semantics="spark", title="Spark")

    def deterministic(meaning: Any, portable: bool = True) -> bool:
        report = SimpleNamespace(
            semantics="spark",
            meaning=meaning,
            deterministic=portable,
            ensures=[],
            needs=[],
            errors=[],
            assumed=[],
        )
        res = ModelResult(name="m", unique_id="model.p.m", path=None, ref="ref('m')")
        me._read(report, cast(Any, SimpleNamespace(contract=False)), res, [])
        return res.deterministic

    closed = SimpleNamespace(semantics="spark", open=())
    assert deterministic(closed) and not deterministic(closed, portable=False)
    for meaning in (
        None,
        SimpleNamespace(semantics="polars", open=()),
        SimpleNamespace(semantics="spark", open=("sum_order",)),
    ):
        assert not deterministic(meaning)


def test_a_python_model_is_refused_and_its_tests_left_to_dbt(make_project) -> None:
    """#3581: sverify reads SQL models only. A Python model is refused with
    its reason, dbt still runs its tests, and a SQL model reading it has no
    input to start from: it is refused for it."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/scores.py": (
                "def model(dbt, session):\n"
                "    dbt.config(materialized='table')\n"
                "    return dbt.source('raw', 'payments').df()\n"
            ),
            "models/after.sql": "select id from {{ ref('scores') }}\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: scores
                columns:
                  - {name: id, data_tests: [not_null]}
              - name: after
                columns:
                  - {name: id, data_tests: [not_null]}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert res["scores"].refused == (
        "a python model: sverify reads SQL models only; dbt still runs its tests"
    )
    assert statuses(res["scores"]) == {"not_null(id)": "not_checked"}
    assert (res["after"].refused or "").startswith(
        "ref('scores') could not be read (a python model: sverify reads SQL models only; "
        "dbt still runs its tests), and the project does not state its column types."
    )
    assert res["after"].cause == res["scores"].unique_id
    assert statuses(res["after"]) == {"not_null(id)": "not_checked"}


@pytest.mark.parametrize(
    ("construct", "clock"),
    [("function current_time", True), ("function now", True), ("function dateadd", False)],
)
def test_only_a_clock_refusal_points_to_run_started_at(construct, clock) -> None:
    """A refusal of another function whose name holds a clock's word keeps
    its own hint (`UnsupportedError.reads_clock`, #3681)."""
    from sverify.errors import UnsupportedError

    from sverify_dbt import adapters
    from sverify_dbt.check import _refusal

    e = UnsupportedError(
        f"{construct} is not supported; its own hint",
        construct=construct,
        hint="its own hint",
        why=f"{construct} is not supported",
    )
    got = _refusal(e, adapters.engine("duckdb"))
    assert ("run_started_at" in got) is clock and ("its own hint" in got) is not clock


def test_a_refusal_is_worded_from_its_fields_not_its_message() -> None:
    """sverify-dbt words a refusal from `why` and `hint` (#4945): a message
    that says something else is never read."""
    from sverify.errors import UnsupportedError

    from sverify_dbt import adapters
    from sverify_dbt.check import _refusal

    e = UnsupportedError(
        "function f is not supported yet; message words", why="the reason", hint="the exit"
    )
    assert _refusal(e, adapters.engine("duckdb")) == "sverify cannot check it: the reason; the exit"


#: A seed `ids` (typed, its `id` tested not_null) and a model `m` reading it,
#: its `not_null(id)` proved from the seed's: the project of #3801's tests.
_HOOKED = {
    "seeds/ids.csv": "id\n1\n2\n",
    "seeds/_seeds.yml": """\
    version: 2
    seeds:
      - name: ids
        config: {full_refresh: true, column_types: {id: bigint}}
        columns:
          - {name: id, data_tests: [not_null]}
    """,
    "models/m.sql": "select id from {{ ref('ids') }}\n",
    "models/other.sql": "select 1 as one\n",
    "models/_models.yml": """\
    version: 2
    models:
      - name: m
        columns:
          - {name: id, data_tests: [not_null]}
    """,
}


@pytest.mark.parametrize(
    ("files", "hooked"),
    [
        # The model's own pre-hook, which runs after the seed's tests (#3801).
        (
            {
                "models/m.sql": "{{ config(pre_hook=\"update {{ ref('ids') }} set id = null\") }}\n"
                "select id from {{ ref('ids') }}\n"
            },
            "model.tiny.m",
        ),
        # A hook on a model m does not read, or on its input: either may run
        # between the seed's tests and m.
        (
            {"models/other.sql": "{{ config(post_hook='select 1') }}\nselect 1 as one\n"},
            "model.tiny.other",
        ),
        ({"dbt_project.yml": "seeds:\n  tiny:\n    +post-hook: select 1\n"}, "seed.tiny.ids"),
    ],
)
def test_a_hook_anywhere_keeps_the_proved_tests_in_dbt_build(
    make_project, files: dict[str, str], hooked: str
) -> None:
    """dbt runs a node's hooks between the tests of its inputs and the next
    node, so any hook may change a relation after its tests ran (ruling 437):
    the tests stay proved, none is skippable, and the report names the hook."""
    if "dbt_project.yml" in files:
        files = {
            "dbt_project.yml": "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\n"
            + files["dbt_project.yml"]
        }
    res = sverify_dbt.check(make_project(_HOOKED | files), counterexamples=0)
    assert statuses(res["m"]) == {"not_null(id)": "proved"}
    assert not res.skippable
    assert any("hook" in n for n in res["m"].notes)
    assert [h["node"] for h in res.to_dict()["hooks"]] == [hooked]
    assert f"{hooked}: " in str(res)


#: `m` as in `_HOOKED`, with `top` over it and `leaf` over that, each with a `not_null` test.
_CHAIN = _HOOKED | {
    "models/top.sql": "select id from {{ ref('m') }}\n",
    "models/leaf.sql": "select id from {{ ref('top') }}\n",
    "models/_chain.yml": """\
    version: 2
    models:
      - {name: top, columns: [{name: id, data_tests: [not_null]}]}
      - {name: leaf, columns: [{name: id, data_tests: [not_null]}]}
    """,
}
_HOOK = "{{ config(post_hook='select 1') }}\n"


@pytest.mark.parametrize(
    ("files", "kept"),
    [
        # dbt runs `leaf` after the tests of all it reads, through `top` too (#4036).
        ({"models/leaf.sql": _HOOK + _CHAIN["models/leaf.sql"]}, ["m", "top"]),
        ({"models/top.sql": _HOOK + _CHAIN["models/top.sql"]}, ["m"]),
        ({"models/m.sql": _HOOK + _CHAIN["models/m.sql"]}, []),
        # A model beside the chain may run before or after any of its tests.
        ({"models/other.sql": _HOOK + "select 1 as one\n"}, []),
        ({"models/other.sql": _HOOK + "select id from {{ ref('ids') }}\n"}, []),
        # Each hook counts.
        (
            {
                "models/leaf.sql": _HOOK + _CHAIN["models/leaf.sql"],
                "models/other.sql": _HOOK + "select id from {{ ref('m') }}\n",
            },
            ["m"],
        ),
        # A Python model counts as a hook.
        (
            {
                "models/leaf.py": "def model(dbt, session):\n    return dbt.ref('top')\n",
                "models/leaf.sql": None,
            },
            ["m", "top"],
        ),
    ],
    ids=["leaf", "middle", "own", "unrelated", "sibling", "two", "python"],
)
def test_a_hook_keeps_no_test_that_runs_before_it(
    make_project, files: dict[str, str | None], kept: list[str]
) -> None:
    project = {k: v for k, v in (_CHAIN | files).items() if v is not None}
    res = sverify_dbt.check(make_project(project), counterexamples=0)
    assert sorted(str(t.name) for t in res.skippable) == [f"not_null_{name}_id" for name in kept]
    for name in ("m", "top"):
        assert any("runs later and doesn't count" in n for n in res[name].notes) is (
            name not in kept
        )


def test_a_tests_own_hook_runs_before_no_other_test(make_project) -> None:
    """dbt orders no test after another one, not even a test of a model further down."""
    root = make_project(_CHAIN)
    path = root / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    [node] = [n for n in manifest["nodes"].values() if n["name"] == "not_null_leaf_id"]
    node["config"]["post-hook"] = [{"sql": "select 1"}]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    res = sverify_dbt.check(root, counterexamples=0)
    assert not res.skippable
    assert [h["node"] for h in res.to_dict()["hooks"]] == [node["unique_id"]]


def test_an_empty_hook_or_on_run_start_keeps_skipping(make_project) -> None:
    """An `on-run-start` hook runs before every node, the input's tests
    among them, and an empty hook runs nothing: neither counts."""
    project = (
        "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\non-run-start: [select 1]\n"
    )
    res = sverify_dbt.check(
        make_project(
            _HOOKED
            | {
                "dbt_project.yml": project,
                "models/other.sql": "{{ config(post_hook='') }}\nselect 1 as one\n",
            }
        ),
        counterexamples=0,
    )
    assert [t.label for t in res.skippable] == ["not_null(id)"]
    assert res.to_dict()["hooks"] == []


def test_a_pre_hook_breaks_a_test_proved_of_the_select(make_project) -> None:
    """#3801 on dbt-duckdb: the seed's test passes, then m's pre-hook nulls
    its rows, and m's `not_null(id)`, proved from the seed's, fails in
    `dbt build`. It must not be skippable."""
    root = make_project(
        _HOOKED
        | {
            "models/m.sql": "{{ config(pre_hook=\"update {{ ref('ids') }} set id = null\") }}\n"
            "select id from {{ ref('ids') }}\n"
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["m"]) == {"not_null(id)": "proved"}
    assert not res.skippable
    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.unique_id.split(".")[-2]: str(r.status) for r in run.result.results}
    assert status["not_null_ids_id"] == "pass" and status["not_null_m_id"] == "fail"


def test_a_project_wide_hook_is_listed_once_and_no_operation(make_project) -> None:
    """A `+post-hook` on every model, as grants are often set, is one line of
    the report; the `on-run-start` operation, which may inherit it, runs no
    hook of its config and is not listed."""
    project = (
        "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\n"
        "on-run-start: [select 1]\nmodels:\n  +post-hook: select 2\n"
    )
    res = sverify_dbt.check(make_project(_HOOKED | {"dbt_project.yml": project}), counterexamples=0)
    assert not res.skippable
    assert sorted(h["node"] for h in res.to_dict()["hooks"]) == ["model.tiny.m", "model.tiny.other"]
    assert "    2 nodes, such as model.tiny." in str(res)


def test_a_bare_function_call_in_a_test_argument_is_rendered_by_dbt(make_project) -> None:
    """dbt renders `var("ok")` in a test's arguments without braces, so the
    test reads `paid`, not the text (#4525): it is not proved as written."""
    root = make_project(
        {
            "dbt_project.yml": (
                "name: tiny\nversion: '1.0'\nconfig-version: 2\nprofile: tiny\nvars: {ok: paid}\n"
            ),
            "models/m.sql": "select 'var(\"ok\")' as c\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: m
                columns:
                  - name: c
                    data_tests:
                      - accepted_values:
                          arguments: {values: ['var("ok")']}
            """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)["m"]
    (found,) = res.tests
    assert found.status == "not_checked" and "is Jinja" in (found.why or "")


def _contracted(
    name: str, materialized: str, select: str, columns: str, tests: str = ""
) -> dict[str, str]:
    """A model with an enforced contract: `columns` and `tests` are YAML lines."""
    fail = ", on_schema_change='fail'" if materialized == "incremental" else ""
    return {
        f"models/{name}.sql": f"{{{{ config(materialized='{materialized}'{fail}) }}}}\n{select}\n",
        f"models/_{name}.yml": (
            "version: 2\nmodels:\n"
            f"  - name: {name}\n    config: {{contract: {{enforced: true}}}}\n"
            f"    columns:\n{columns}{tests}"
        ),
    }


@pytest.mark.parametrize(
    ("materialized", "proved"),
    [("table", "proved"), ("view", "proved"), ("incremental", "not_proved")],
)
def test_a_contract_constraint_proved_of_the_select_is_a_guarantee_of_the_built_table_only(
    make_project, materialized: str, proved: str
) -> None:
    """An incremental run appends to the table it built before, whose rows the
    SELECT's proof does not cover, and whose DDL may lack a constraint added
    since (#4518, Q8). A table or a view is its SELECT."""
    root = make_project(
        {
            **_contracted(
                "m",
                materialized,
                "select 1 as id",
                "      - name: id\n        data_type: integer\n"
                "        constraints: [{type: not_null}]\n",
            ),
            "models/child.sql": "select id from {{ ref('m') }}\n",
            "models/_child.yml": (
                "version: 2\nmodels:\n  - name: child\n    columns:\n"
                "      - {name: id, data_tests: [not_null]}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["child"]) == {"not_null(id)": proved}


def test_a_view_contracts_unproved_not_null_is_no_key_for_downstream_uniqueness(
    make_project,
) -> None:
    """A view enforces no constraint: `cents` may hold NULLs, which dbt's
    `unique` lets repeat, so the child cannot read it as a strict key (#4518,
    Q9). The contract of a table enforces its `not_null`."""
    child = {
        "models/child.sql": "select cents from {{ ref('m') }}\n",
        "models/_child.yml": (
            "version: 2\nmodels:\n  - name: child\n    columns:\n"
            "      - {name: cents, data_tests: [unique]}\n"
        ),
    }
    cols = (
        "      - name: cents\n        data_type: integer\n"
        "        constraints: [{type: not_null}]\n        data_tests: [unique]\n"
    )
    got = {}
    for materialized in ("view", "table"):
        root = make_project(
            {
                "models/_sources.yml": SOURCES,
                **_contracted(
                    "m", materialized, "select cents from {{ source('raw', 'payments') }}", cols
                ),
                **child,
            }
        )
        got[materialized] = statuses(sverify_dbt.check(root, counterexamples=0)["child"])
    assert got == {"view": {"unique(cents)": "not_proved"}, "table": {"unique(cents)": "proved"}}


def _expectations(*tests: str) -> dict[str, str]:
    """A dbt_expectations package whose generic tests, named `tests`, select no
    row: what the package's tests are to dbt, which reads their arguments."""
    macros = "".join(
        f"{{% test {t}(model, column_list=none, value=none) %}}\n"
        "select 1 where false\n{% endtest %}\n"
        for t in tests
    )
    return {
        "packages.yml": "packages:\n  - local: dbt_packages/dbt_expectations\n",
        "dbt_packages/dbt_expectations/dbt_project.yml": (
            "name: dbt_expectations\nversion: '0.10.0'\nconfig-version: 2\n"
        ),
        "dbt_packages/dbt_expectations/macros/t.sql": macros,
    }


def test_an_enforced_table_has_the_contracts_column_order(make_project) -> None:
    """dbt creates a contracted table with the contract's columns in the
    contract's order and inserts by name, so its position does not follow the
    SELECT (#4526, Q21)."""
    root = make_project(
        {
            **_expectations("expect_table_columns_to_match_ordered_list"),
            **_contracted(
                "m",
                "table",
                "select 1 as a, null::int as b",
                "      - {name: b, data_type: integer}\n      - {name: a, data_type: integer}\n",
                "    data_tests:\n"
                "      - dbt_expectations.expect_table_columns_to_match_ordered_list:\n"
                "          column_list: [a, b]\n"
                "      - dbt_expectations.expect_table_columns_to_match_ordered_list:\n"
                "          column_list: [b, a]\n",
            ),
            "models/child.sql": "select x from {{ ref('m') }} as t(x, y)\n",
            "models/_child.yml": (
                "version: 2\nmodels:\n  - name: child\n    columns:\n"
                "      - {name: x, data_tests: [not_null]}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert [(t.label, t.status) for t in res["m"].tests] == [
        ("dbt_expectations.expect_table_columns_to_match_ordered_list", "not_proved"),
        ("dbt_expectations.expect_table_columns_to_match_ordered_list", "proved"),
    ]
    assert statuses(res["child"]) == {"not_null(x)": "not_proved"}


@pytest.mark.parametrize(
    ("materialized", "as_select", "as_contract", "child"),
    [("view", "proved", "not_proved", "proved"), ("table", "not_proved", "proved", "not_proved")],
)
def test_an_enforced_view_keeps_its_selects_column_order(
    make_project, materialized: str, as_select: str, as_contract: str, child: str
) -> None:
    """dbt checks a contracted view's column names and types only: the view has the
    SELECT's order, `a, b`, though the contract lists `b, a`; a table has the
    contract's (#4526). The child reads by position, so its `x` is `a`, whose
    `not_null` test carries over, under the view, and `b` under the table."""
    root = make_project(
        {
            **_expectations("expect_table_columns_to_match_ordered_list"),
            **_contracted(
                "m",
                materialized,
                "select 1 as a, null::int as b",
                "      - {name: b, data_type: integer}\n"
                "      - {name: a, data_type: integer, data_tests: [not_null]}\n",
                "    data_tests:\n"
                "      - dbt_expectations.expect_table_columns_to_match_ordered_list:\n"
                "          column_list: [a, b]\n"
                "      - dbt_expectations.expect_table_columns_to_match_ordered_list:\n"
                "          column_list: [b, a]\n",
            ),
            "models/child.sql": "select x from {{ ref('m') }} as t(x, y)\n",
            "models/_child.yml": (
                "version: 2\nmodels:\n  - name: child\n    columns:\n"
                "      - {name: x, data_tests: [not_null]}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    ordered = [
        t.status
        for t in res["m"].tests
        if t.label == "dbt_expectations.expect_table_columns_to_match_ordered_list"
    ]
    assert ordered == [as_select, as_contract]
    assert statuses(res["child"]) == {"not_null(x)": child}


@pytest.mark.parametrize("field", ["id", "ID", '"ID"'])
def test_a_foreign_key_names_the_parents_column_in_any_case(make_project, field: str) -> None:
    """DuckDB reads `ID` and `"ID"` as the parent's `id`, so the foreign key a reader
    assumes is kept, not dropped as naming an unknown column (#4530, Q46)."""
    root = make_project(
        {
            "models/parent.sql": "select 1 as id\n",
            "models/child.sql": "select 1 as id\n",
            "models/reader.sql": (
                "select c.id from {{ ref('child') }} c join {{ ref('parent') }} p on c.id = p.id\n"
            ),
            "models/_models.yml": f"""\
            version: 2
            models:
              - name: child
                columns:
                  - name: ID
                    data_tests:
                      - relationships: {{to: ref('parent'), field: '{field}'}}
        """,
        }
    )
    assert sverify_dbt.check(root, counterexamples=0)["reader"].not_assumed == []


#: A project's own `table` materialization, which may build anything.
_OVERRIDDEN_TABLE = (
    "{% materialization table, adapter='duckdb' %}\n"
    "  {{ return({'relations': []}) }}\n"
    "{% endmaterialization %}\n"
)


def test_an_overridden_table_materialization_enforces_no_constraint(make_project) -> None:
    """The project's `table` materialization may not create the contract's DDL,
    so its `not_null` makes no strict key for a reader's `unique`."""
    cols = (
        "      - name: cents\n        data_type: integer\n"
        "        constraints: [{type: not_null}]\n        data_tests: [unique]\n"
    )
    root = make_project(
        {
            "macros/table.sql": _OVERRIDDEN_TABLE,
            "models/_sources.yml": SOURCES,
            **_contracted("m", "table", "select cents from {{ source('raw', 'payments') }}", cols),
            "models/child.sql": "select cents from {{ ref('m') }}\n",
            "models/_child.yml": (
                "version: 2\nmodels:\n  - name: child\n    columns:\n"
                "      - {name: cents, data_tests: [unique]}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["child"]) == {"unique(cents)": "not_proved"}


def test_an_overridden_table_materialization_leaves_the_column_order_unknown(make_project) -> None:
    """Where the contract's column order is not the SELECT's, which one the
    project's `table` materialization builds is unknown: the model is refused."""
    root = make_project(
        {
            "macros/table.sql": _OVERRIDDEN_TABLE,
            **_contracted(
                "m",
                "table",
                "select 1 as a, 2 as b",
                "      - {name: b, data_type: integer}\n      - {name: a, data_type: integer}\n",
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert "is overridden by" in (res["m"].refused or "")


def test_an_unchecked_test_is_never_skippable(make_project) -> None:
    """Only a proved test that nothing blocks is skippable, in the object and in
    its JSON, so a reader filtering on the flag cannot omit a test dbt must run
    (#4940)."""
    from sverify_dbt.result import TestResult

    t = TestResult(test="test.p.id", name="id", label="not_null(id)", kind="test")
    assert not t.skippable  # pending
    t.skip("missing column")
    assert t.status == "not_checked" and not t.skippable
    t.status = "proved"
    assert t.skippable
    t.must_run = True
    assert not t.skippable

    root = make_project(
        {
            "models/m.sql": "select 1 as id\n",
            "models/_models.yml": (
                "version: 2\nmodels:\n  - name: m\n    columns:\n"
                "      - {name: id, data_tests: [not_null, accepted_values: {values: [1]}]}\n"
                "      - {name: ghost, data_tests: [not_null]}\n"
            ),
        }
    )
    got = sverify_dbt.check(root, counterexamples=0).to_dict()["items"][0]["tests"]
    flags = {x["label"]: (x["status"], x["skippable"]) for x in got}
    assert flags["not_null(ghost)"] == ("not_checked", False)
    assert all(skip == (status == "proved") for status, skip in flags.values())
    assert all("must_run" not in x for x in got)


def test_a_snapshots_yaml_does_not_list_the_columns_dbt_adds(make_project) -> None:
    """dbt adds `dbt_scd_id`, `dbt_updated_at`, `dbt_valid_from` and
    `dbt_valid_to` (under configurable names) to a snapshot, so its YAML is
    never its whole schema: a reader without catalog.json is refused, never
    given the YAML's one column (#4527, Q22)."""
    root = make_project(
        {
            **_expectations("expect_table_column_count_to_equal"),
            "snapshots/snap.sql": (
                "{% snapshot snap %}{{ config(target_schema='main', unique_key='id', "
                "strategy='check', check_cols='all') }} select 1 as id {% endsnapshot %}\n"
            ),
            "snapshots/_snap.yml": (
                "version: 2\nsnapshots:\n  - name: snap\n    columns:\n"
                "      - {name: id, data_type: integer}\n"
            ),
            "models/child.sql": "select * from {{ ref('snap') }}\n",
            "models/_child.yml": (
                "version: 2\nmodels:\n  - name: child\n    data_tests:\n"
                "      - dbt_expectations.expect_table_column_count_to_equal: {value: 1}\n"
            ),
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert "dbt_scd_id" in (res["child"].refused or "")
    assert statuses(res["child"]) == {
        "dbt_expectations.expect_table_column_count_to_equal": "not_checked"
    }


def _rewritten(sql: str, inputs: dict[str, str]) -> str:
    return _rewrite(sql, inputs, dialect="duckdb")


def test_an_unqualified_read_is_no_qualified_input() -> None:
    """A bare `t` reads the default schema's table, which no relation of the
    model is: a unique suffix match must not bind it to `raw.t` (#4521)."""
    inputs = {'"wh"."raw"."t"': "raw__t"}
    with pytest.raises(_Unreadable, match="no ref or source"):
        _rewritten('select b.id from "wh"."raw"."t" a cross join t b', inputs)


def test_a_cte_is_read_whatever_the_case_of_its_name() -> None:
    """DuckDB reads `t` as the CTE `T`; the input `t` must not replace it
    (#4522)."""
    sql = _rewritten(
        'with T as (select id from "wh"."raw"."t") select id from t', {'"wh"."raw"."t"': "t"}
    )
    assert sql == 'with "T__cte" as (select id from "t") select id from "T__cte" AS t'


def test_a_key_names_its_columns_in_any_case(make_project) -> None:
    """DuckDB reads `ID` as the model's `id`, so a `unique` on it is proved, and
    the reader downstream gets the key it assumes (#4530, Q45)."""
    root = make_project(
        {
            "models/m.sql": "select 1 as id, 2 as x\n",
            "models/reader.sql": "select id, count(*) as n from {{ ref('m') }} group by id\n",
            "models/_models.yml": """\
            version: 2
            models:
              - name: m
                columns:
                  - {name: ID, data_tests: [unique]}
              - name: reader
                columns:
                  - {name: id, data_tests: [unique]}
        """,
        }
    )
    res = sverify_dbt.check(root, counterexamples=0)
    assert statuses(res["m"]) == {"unique(ID)": "proved"}
    assert statuses(res["reader"]) == {"unique(id)": "proved"}


def test_a_suggestion_with_a_multiline_reason_stays_a_comment(make_project) -> None:
    """A newline in a reason must not end its YAML comment (#4530, Q73)."""
    from sverify_dbt.manifest import load
    from sverify_dbt.result import Suggestion, suggestions_yaml

    proj = load(make_project({"models/m.sql": "select 1 as id\n"}))
    rel = next(r for r in proj.relations.values() if r.name == "m")
    s = Suggestion(
        relation=rel,
        column="id",
        test="accepted_range: {min_value: 0}",
        why=["first line\nsecond: line\n  - x"],
    )
    for own in (None, set()):  # pasteable, and a comment that says where it would go
        data = yaml.safe_load(suggestions_yaml([s], own))
        assert data is None or isinstance(data, dict)


@pytest.mark.parametrize(
    ("hint", "kept"),
    [
        ("write this step in Ibis", ""),
        ("compute it in Ibis", ""),
        ("tracked in #1 (u); until then, write this step in Ibis", "tracked in #1 (u)"),
        ("cast it to a NUMBER, or compute it in Ibis", "cast it to a NUMBER"),
        ("use INTERVAL 7 DAY or INTERVAL 3 MONTH, or write it in Ibis",)
        + ("use INTERVAL 7 DAY or INTERVAL 3 MONTH",),
        ("write the step in Ibis, or compute it from other aggregates",)
        + ("compute it from other aggregates",),
        ("cast a string constant, or cast the column in Ibis", "cast a string constant"),
        ("leave the column out", "leave the column out"),
    ],
)
def test_no_refusal_of_a_model_points_to_ibis(hint: str, kept: str) -> None:
    from sverify.errors import UnsupportedError

    from sverify_dbt import adapters
    from sverify_dbt.check import _refusal

    got = _refusal(UnsupportedError("x", hint=hint, why="why"), adapters.engine("duckdb"))
    assert got == "sverify cannot check it: why" + (f"; {kept}" if kept else "")


def test_every_reason_of_a_refusal_on_duckdb(make_project) -> None:
    """#6915: DuckDB plans the SQL, so it is the check that refuses it."""
    root = make_project(
        {
            "models/_sources.yml": SOURCES,
            "models/m.sql": (
                "select damerau_levenshtein(kind, 'y') as a, jaccard(kind, 'x') as b"
                " from {{ source('raw', 'ledger') }}\n"
            ),
        }
    )
    m = sverify_dbt.check(root, counterexamples=0)["m"]
    assert len(m.blockers) == 2 and m.refused == m.blockers[0]
