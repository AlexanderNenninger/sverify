"""The readers of a refused model are checked over the column types the project states for it
and its blocking tests, as over a source; their proved tests are skippable only over an
enforced contract on a table (#6497, ruling 640)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

import sverify_dbt

if TYPE_CHECKING:
    from pathlib import Path

    from sverify_dbt.result import CheckResult, ModelResult

V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
SRC = "source.farm.barn.crates"
#: A query that neither a front end nor DuckDB reads: it calls a function of the user's.
UNREAD = "select peel(crate_no) as crate_no, kg from crates"
TYPES: dict[str, Any] = {"crate_no": "bigint", "kg": "decimal(12,2)"}
CONTRACT = {"materialized": "table", "contract": {"enforced": True}}
NOTE = "which sverify could not read. The proofs assume the column types"


def _test(on: str, kind: str, column: str, **config: Any) -> dict[str, Any]:
    return {
        "resource_type": "test",
        "name": f"{kind}_{on}_{column}",
        "original_file_path": "m.yml",
        "attached_node": on,
        "column_name": column,
        "depends_on": {"nodes": [on], "macros": [f"macro.dbt.test_{kind}"]},
        "test_metadata": {"name": kind, "namespace": None, "kwargs": {}},
        "config": config,
    }


def _columns(types: dict[str, str | None]) -> dict[str, Any]:
    return {c: {"name": c, "data_type": t} for c, t in types.items()}


def _check(
    root: Path,
    *,
    yaml: dict[str, str | None] | None = None,
    catalog: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    unread: str = UNREAD,
    reader: str = "select crate_no, kg from {packed}",
    reader_config: dict[str, Any] | None = None,
    severity: str = "error",
    override: str | None = None,
    **node: Any,
) -> CheckResult:
    """The check of `packed`, a refused model with the column types `yaml` and `catalog`;
    `labels`, which reads it by the SQL `reader`; and `shipped`, which reads `labels`. Each
    has the test `not_null` of `crate_no`, and `packed`'s has the `severity`."""

    def model(name: str, sql: str, reads: str, config: dict[str, Any], **kw: Any) -> dict:
        return {
            "resource_type": "model",
            "name": name,
            "original_file_path": f"{name}.sql",
            "relation_name": name,
            "compiled_code": sql,
            "depends_on": {"nodes": [reads]},
            "config": {"materialized": "table"} | config,
            **kw,
        }

    ids = {n: f"model.farm.{n}" for n in ("packed", "labels", "shipped")}
    nodes = {
        ids["packed"]: model(
            "packed", unread, SRC, config or {}, columns=_columns(yaml or {}), **node
        ),
        ids["labels"]: model(
            "labels", reader.format(packed="packed"), ids["packed"], reader_config or {}
        ),
        ids["shipped"]: model("shipped", "select crate_no from labels", ids["labels"], {}),
        **{
            f"test.farm.{n}": _test(i, "not_null", "crate_no")
            for n, i in ids.items()
            if n != "packed"
        },
        "test.farm.packed": _test(ids["packed"], "not_null", "crate_no", severity=severity),
    }
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": "duckdb", "project_name": "farm"},
        "nodes": nodes,
        "sources": {
            SRC: {
                "resource_type": "source",
                "name": "crates",
                "source_name": "barn",
                "relation_name": "crates",
                "original_file_path": "s.yml",
                "columns": _columns(TYPES),
            }
        },
        "macros": {
            f"macro.farm.{name}": {"name": name, "package_name": "farm"}
            for name in ([f"materialization_{override}_default"] if override else [])
        },
    }
    target = root / "target"
    target.mkdir()
    (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if catalog is not None:
        listed = {c: {"name": c, "type": t, "index": i} for i, (c, t) in enumerate(catalog.items())}
        text = json.dumps({"nodes": {ids["packed"]: {"columns": listed}}, "sources": {}})
        (target / "catalog.json").write_text(text, encoding="utf-8")
    result = sverify_dbt.check(root, counterexamples=0)
    assert result["packed"].refused  # its own SQL is not read, whatever its readers get
    assert result._exit("refused") != 0
    return result


def _verdict(m: ModelResult) -> tuple[str, bool]:
    (test,) = m.tests
    return test.status, test.skippable


def _marked(m: ModelResult) -> bool:
    return any(NOTE in n for n in m.notes)


def test_a_contract_on_a_table_lets_the_readers_skip(tmp_path: Path) -> None:
    got = _check(tmp_path, yaml=TYPES, config=CONTRACT)
    for name in ("labels", "shipped"):
        assert _verdict(got[name]) == ("proved", True)
        assert not _marked(got[name])


@pytest.mark.parametrize("where", ["catalog", "yaml"])
def test_stated_types_give_verdicts_and_no_skip(tmp_path: Path, where: str) -> None:
    """The mark goes on to the reader's reader."""
    got = _check(tmp_path, yaml=TYPES) if where == "yaml" else _check(tmp_path, catalog=TYPES)
    for name in ("labels", "shipped"):
        assert _verdict(got[name]) == ("proved", False)
        (note,) = [n for n in got[name].notes if NOTE in n]
        assert "ref('packed')" in note and "enforced contract on ref('packed')" in note
        assert ("target/catalog.json" if where == "catalog" else "its YAML") in note
    assert "sverify_dbt_nothing_proved" in json.dumps(got.selector())


@pytest.mark.parametrize(
    ("config", "node", "ends"),
    [
        (CONTRACT | {"materialized": "view"}, {}, "An enforced contract on ref('packed'), mat"),
        (CONTRACT | {"materialized": "incremental"}, {}, "An enforced contract on ref('packed')"),
        (CONTRACT, {"override": "table"}, "_table_default` overrides its materialization"),
    ],
)
def test_only_a_plain_table_holds_its_contracts_types(
    tmp_path: Path, config: dict[str, Any], node: dict[str, Any], ends: str
) -> None:
    """The note says why a contract that is there does not remove the mark."""
    got = _check(tmp_path, yaml=TYPES, config=config, **node)
    assert _verdict(got["labels"]) == ("proved", False)
    (note,) = [n for n in got["labels"].notes if NOTE in n]
    assert ends in note


def test_a_python_models_contract_lets_no_reader_skip(tmp_path: Path) -> None:
    got = _check(tmp_path, yaml=TYPES, config=CONTRACT, language="python")
    assert _verdict(got["labels"]) == ("proved", False)
    assert any("the project has Python models" in n for n in got["labels"].notes)


def test_a_contract_in_between_ends_the_mark(tmp_path: Path) -> None:
    root = tmp_path
    got = _check(root, yaml=TYPES)
    assert _marked(got["shipped"])
    manifest = root / "target" / "manifest.json"
    data = json.loads(manifest.read_text())
    labels = data["nodes"]["model.farm.labels"]
    labels |= {"config": CONTRACT, "columns": _columns(TYPES)}
    manifest.write_text(json.dumps(data))
    got = sverify_dbt.check(root, counterexamples=0)
    assert got["labels"].contract == [] and _verdict(got["labels"]) == ("proved", False)
    assert _verdict(got["shipped"]) == ("proved", True) and not _marked(got["shipped"])


def test_a_catalog_older_than_the_model_moves_no_test_out_of_the_build(tmp_path: Path) -> None:
    """The table was whole numbers when dbt wrote the catalog, and the refused SQL gives
    fractions now: `cast(kg as bigint)` joins two groups that the proof keeps apart."""
    got = _check(
        tmp_path,
        catalog={"crate_no": "BIGINT", "kg": "BIGINT"},
        reader=(
            "select cast(kg as bigint) as crate_no from {packed} where kg is not null group by kg"
        ),
    )
    assert _verdict(got["labels"]) == ("proved", False) and _marked(got["labels"])


@pytest.mark.parametrize(("severity", "status"), [("error", "proved"), ("warn", "not_proved")])
def test_only_a_blocking_test_is_assumed(tmp_path: Path, severity: str, status: str) -> None:
    got = _check(tmp_path, yaml=TYPES, config=CONTRACT, severity=severity)
    assert got["labels"].tests[0].status == status


def test_an_ephemeral_model_gives_its_readers_nothing(tmp_path: Path) -> None:
    """dbt inlines it, so its reader has the SQL that is not read."""
    config = {"materialized": "ephemeral", "contract": {"enforced": True}}
    got = _check(tmp_path, yaml=TYPES, config=config, reader=UNREAD)
    assert got["labels"].refused and _verdict(got["labels"]) == ("not_checked", False)


@pytest.mark.parametrize(
    ("yaml", "catalog"),
    [
        ({}, None),
        ({"crate_no": "bigint", "kg": None}, None),
        # A catalog without a column of the YAML is older than the model.
        ({"crate_no": None, "kg": None}, {"crate_no": "BIGINT"}),
    ],
)
def test_without_stated_types_the_readers_name_where_it_starts(
    tmp_path: Path, yaml: dict[str, str | None], catalog: dict[str, str] | None
) -> None:
    got = _check(tmp_path, yaml=yaml, catalog=catalog)
    why = got["packed"].refused
    assert got["packed"].cause is None
    for name in ("labels", "shipped"):
        assert got[name].cause == "model.farm.packed"
        assert (got[name].refused or "").count(str(why)) == 1
    assert (got["labels"].refused or "").startswith(f"ref('packed') could not be read ({why}), ")
    assert (got["shipped"].refused or "").startswith(
        f"ref('labels') could not be read, as it depends on ref('packed') ({why}), "
    )
