"""Bare `.sql` files through `sverify check` (#1362), and OpenLineage events
through `sverify.openlineage.read`, from public projects.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Part A runs `sverify check FILE --schema SCHEMA --format json` in-process
(`sverify.cli.main`) over `python/tests/sql_files/`: the jaffle_shop models
(dbt-labs/jaffle_shop, Apache-2.0) compiled to plain SQL and one left as
Jinja, hand-written cases for comments, several statements and other
dialects' syntax, and catalogue queries (TPC-H compiled from their Ibis,
TPC-DS as written), which stay in `catalogue/` and are not copied. Each
entry records the exit code, the verdict, what is proved, checked and not
proved, the output's types, or the refusal and what it waits on.

Part B reads the OpenLineage events in `python/tests/openlineage_events/`
(OpenLineage/OpenLineage 1.55.0, Apache-2.0: the spec's facet examples and
the dbt, Spark and Flink integrations' test events), one event per warehouse
of type names the integrations write (`OWN_EVENTS`), and the events a
sverify refresh emits, as written and with a facet edited (`TAMPERED`). For
each dataset it records the schema read and each type the reader maps
wrongly, the version, the producer, the assertions, the facets it ignores,
and `requires` with whether the facets support it.

An entry with `bug` records an outcome that is wrong, and the issue to file;
the test pins it, so a fix shows as a changed ledger.

`python -m sverify_dev.sql_files_lineage` prints the totals; `--write`
rewrites the ledger `python/tests/sql_files_lineage.json` and `--check` exits
1 if it is stale; `tests/test_sql_files_lineage.py` compares a fresh run with
it.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import functools
import io
import json
import re
import tempfile
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sverify_dev.generated import write_or_check

ROOT = Path(__file__).resolve().parents[3]
SQL_DIR = ROOT / "python" / "tests" / "sql_files"
OL_DIR = ROOT / "python" / "tests" / "openlineage_events"
LEDGER = ROOT / "python" / "tests" / "sql_files_lineage.json"

# -- Part A: bare .sql files -----------------------------------------------------


@dataclass(frozen=True)
class SqlCase:
    """One `sverify check` run: a file under `SQL_DIR` (or `catalogue:<id>`),
    its schema file, the flags, and, for a wrong outcome, why and the issue
    to file (`bug`) with DuckDB statements that show it (`witness`)."""

    file: str
    schema: str
    dialect: str | None = None
    semantics: str | None = None
    bug: str | None = None
    witness: tuple[str, ...] = ()
    note: str | None = None

    @property
    def flags(self) -> list[str]:
        out = []
        for flag, value in (("--dialect", self.dialect), ("--semantics", self.semantics)):
            if value:
                out += [flag, value]
        return out

    @property
    def key(self) -> str:
        return " ".join([self.file, *self.flags])


SQL_CASES: tuple[SqlCase, ...] = (
    *(
        SqlCase(f"jaffle_shop/{m}.sql", "jaffle_shop/schemas.yaml")
        for m in ("stg_customers", "stg_orders", "stg_payments", "orders")
    ),
    SqlCase(
        "jaffle_shop/customers.sql",
        "jaffle_shop/schemas.yaml",
        note=(
            "the domain error is a SUM of doubles that may meet +inf and -inf; the text "
            "names it by the plan's field `$3`, not by `sum(amount)`"
        ),
    ),
    SqlCase("jaffle_shop/stg_payments_jinja.sql", "jaffle_shop/schemas.yaml"),
    SqlCase("cases/header_contract.sql", "cases/schemas.yaml", note="comments carry no contract"),
    *(
        SqlCase(f"cases/{c}.sql", "cases/schemas.yaml")
        for c in (
            "trailing_semicolon",
            "no_table",
            "two_statements",
            "cte_window",
            "qualify",
            "select_exclude",
            "group_by_all",
            "date_functions",
            "in_subquery",
            "divide_by_zero",
            "snowflake_iff",
            "postgres_cast_ilike",
        )
    ),
    SqlCase("cases/divide_by_zero.sql", "cases/schemas.yaml", semantics="duckdb"),
    SqlCase("cases/spark_double_quotes.sql", "cases/schemas.yaml", dialect="spark"),
    SqlCase("cases/spark_double_quotes.sql", "cases/schemas.yaml"),
    SqlCase("cases/spark_backticks.sql", "cases/schemas.yaml", dialect="spark"),
    SqlCase(
        "cases/int8_column.sql",
        "cases/type_names.yaml",
        witness=("INSERT INTO t VALUES (0, 10000000000000, 0)",),
    ),
    SqlCase(
        "cases/int_column.sql",
        "cases/type_names.yaml",
        witness=("INSERT INTO t VALUES (2147483647, 0, 0)",),
    ),
    SqlCase("cases/float_column.sql", "cases/type_names.yaml"),
    *(
        SqlCase(f"catalogue:{q}", "catalogue/schemas.toml")
        for q in ("tpch-q01", "tpch-q03", "tpch-q06", "tpcds-q27", "tpcds-q36")
    ),
)

#: Why sverify refuses by design, by a phrase of a refusal that has no issue.
DESIGNS: tuple[tuple[str, str], ...] = (
    ("one query per file", "a .sql target is one query (#1362)"),
    ("reads no table", "a .sql target is a query over the schema's tables (#3133)"),
    ("cannot parse the SQL", "the file is not SQL of the dialect: compile it first"),
    ("unknown function", "another dialect's function, which DuckDB lacks"),
)


def waits_on(error: dict[str, Any], reason: str) -> dict[str, Any]:
    """What the refusal `error` (with its first line `reason`) waits on: its
    issue, or its design reason."""
    if "issue" in error:
        return {"issue": error["issue"]}
    return next(({"design": why} for phrase, why in DESIGNS if phrase in reason), {})


def _catalogue(qid: str, tmp: Path) -> tuple[Path, Path]:
    """The catalogue query `qid` as a .sql file (an Ibis query compiled to
    DuckDB's SQL) and its tables' schemas as a JSON file, in `tmp`."""
    import ibis

    from sverify_dev import catalogue

    (q,) = [q for q in catalogue.load_queries() if q.id == qid]
    schemas = catalogue.load_schemas()
    built = catalogue.build(q, schemas, "native")
    sql = built if isinstance(built, str) else ibis.to_sql(built, dialect="duckdb")
    path, schema = tmp / f"{qid}.sql", tmp / f"{qid}.schema.json"
    path.write_text(str(sql))
    schema.write_text(json.dumps(schemas["datasets"][q.dataset]["tables"]))
    return path, schema


def _first_line(text: str) -> str:
    return (text.strip().splitlines() or [""])[0][:300]


def check(case: SqlCase) -> dict[str, Any]:
    """`sverify check` of one case, in-process, as a ledger entry."""
    from sverify.cli import main

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        if case.file.startswith("catalogue:"):
            path, schema = _catalogue(case.file.split(":", 1)[1], tmp)
        else:
            path, schema = SQL_DIR / case.file, SQL_DIR / case.schema
        argv = ["check", str(path), "--schema", str(schema), "--format", "json", *case.flags]
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
            warnings.catch_warnings(),
        ):
            warnings.simplefilter("ignore")
            code = main(argv)
        doc = json.loads(out.getvalue())
        text = json.dumps(doc).replace(str(path.parent) + "/", "")
        doc = json.loads(text)
    entry: dict[str, Any] = {"exit": code, "status": doc["status"]}
    if doc.get("error"):
        reason = _first_line(doc["error"]["message"])
        entry["refused"] = {"code": doc["error"]["code"], "reason": reason}
        if not case.bug:
            entry["refused"].update(waits_on(doc["error"], reason))
    for item in doc.get("items", []):
        r = item["report"]
        entry["verdict"] = r["verdict"]
        entry["semantics"] = r["semantics"]
        entry["summary"] = {k: v for k, v in item["summary"].items() if v}
        entry["output"] = r["output"]
    if case.note:
        entry["note"] = case.note
    if case.bug:
        entry["bug"] = case.bug
    if case.witness:
        entry["duckdb"] = _witness(case)
    return entry


def _witness(case: SqlCase) -> str:
    """What DuckDB gives for the case's query after its witness statements:
    the error's first line, or the rows."""
    import duckdb
    import yaml

    con = duckdb.connect()
    for table, cols in yaml.safe_load((SQL_DIR / case.schema).read_text()).items():
        con.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols.items())})")
    for stmt in case.witness:
        con.execute(stmt)
    try:
        return f"rows: {con.execute((SQL_DIR / case.file).read_text()).fetchall()}"
    except duckdb.Error as e:
        return f"raises: {_first_line(str(e))}"


def _outcome(e: dict[str, Any]) -> str:
    if "bug" in e:
        return "wrong"
    if "refused" in e:
        return f"refused ({e['refused']['code']})"
    return e["verdict"]


# -- Part B: OpenLineage events -------------------------------------------------

#: The facets `Events.dataset` reads; any other is ignored.
READ_FACETS = frozenset({"schema", "version", "dataQualityAssertions", "sverify_contract"})

#: The system each event file's schema types come from.
SYSTEM: dict[str, str] = {
    "dbt-catalog-bigquery.json": "bigquery",
    "dbt-fail-bigquery.json": "bigquery",
    "dbt-run-bigquery.json": "bigquery",
    "dbt-test-bigquery.json": "bigquery",
    "dbt-run-snowflake.json": "snowflake",
    "dbt-spark-thrift.json": "spark",
    "flink-failed.json": "flink",
    "flink-iceberg.json": "flink",
    "flink-kafka.json": "flink",
    "spark-cli-simple-complete.json": "spark",
    "spark-ctas-column-lineage.json": "spark",
    "spark-delta-save-as-table.json": "spark",
    "spark-serde-event.json": "spark",
}

#: What each system's type names mean, from its own documentation, as Ibis
#: types, with a timestamp's scale written only where it is not 6; `None`
#: where the name alone does not say (an array without its element type).
#: Postgres's `numeric` has no fixed precision, which no Ibis decimal states.
#: A name not listed is not judged.
MEANS: dict[str, dict[str, str | None]] = {
    "spark": {
        "long": "int64",
        "integer": "int32",
        "string": "string",
        "double": "float64",
        "date": "date",
        "array": None,
    },
    "flink": {"INTEGER": "int32", "string": "string", "long": "int64"},
    "bigquery": {
        "INT64": "int64",
        "INTEGER": "int64",
        "FLOAT": "float64",
        "FLOAT64": "float64",
        "NUMERIC": "decimal(38, 9)",
        "STRING": "string",
        "TIMESTAMP": "timestamp('UTC')",
        "DATETIME": "timestamp",
    },
    "snowflake": {
        # Without its digits, as a catalog writes a column of any scale (ruling 577).
        "NUMBER": None,
        "NUMBER(38,0)": "decimal(38, 0)",
        "FLOAT": "float64",
        "VARCHAR": "string",
        # Snowflake's timestamps default to nanoseconds, a scale of 9 (#3165).
        "TIMESTAMP_NTZ": "timestamp(9)",
        "TIMESTAMP_LTZ": "timestamp('UTC', 9)",
    },
    "postgres": {
        "int8": "int64",
        "integer": "int32",
        "numeric": "decimal of any precision",
        "timestamp": "timestamp",
        "timestamptz": "timestamp('UTC')",
        "real": "float32",
        "text": "string",
    },
}

#: Type names as dbt's adapters and the warehouses' catalogs write them in a
#: `schema` facet, one COMPLETE event per warehouse (hand-written; the
#: vendored events above carry few typed fields). The namespaces follow
#: OpenLineage's naming conventions.
OWN_EVENTS: dict[str, tuple[str, str, list[str]]] = {
    "own:bigquery-types": (
        "bigquery",
        "bigquery",
        ["INT64", "INTEGER", "FLOAT", "FLOAT64", "NUMERIC", "TIMESTAMP", "DATETIME"],
    ),
    "own:snowflake-types": (
        "snowflake",
        "snowflake://acme.eu-west-1.aws",
        ["NUMBER", "NUMBER(38,0)", "FLOAT", "VARCHAR", "TIMESTAMP_NTZ", "TIMESTAMP_LTZ"],
    ),
    "own:postgres-types": (
        "postgres",
        "postgres://db:5432",
        ["int8", "integer", "numeric", "timestamp", "timestamptz", "real", "text"],
    ),
}

_PRODUCER = "https://github.com/OpenLineage/OpenLineage/tree/1.55.0/integration/dbt"


def _event(ns: str, name: str, facets: dict[str, Any]) -> dict[str, Any]:
    """One COMPLETE event writing `ns/name` with `facets`."""
    return {
        "eventType": "COMPLETE",
        "eventTime": "2026-12-09T00:00:00Z",
        "producer": _PRODUCER,
        "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
        "run": {"runId": "0190a1b2-0000-7000-8000-000000000000"},
        "job": {"namespace": "corpus", "name": name},
        "inputs": [],
        "outputs": [{"namespace": ns, "name": name, "facets": facets}],
    }


def _own(key: str) -> list[dict[str, Any]]:
    _, ns, types = OWN_EVENTS[key]
    fields = [{"name": f"c{i}", "type": t} for i, t in enumerate(types)]
    return [_event(ns, key.split(":", 1)[1], {"schema": {"fields": fields}})]


#: A static `DatasetEvent` (spec 2-0-2): a dataset's schema and version
#: stated with no run, as a catalog emits it.
DATASET_EVENT = "own:dataset-event"


def _dataset_event() -> list[dict[str, Any]]:
    return [
        {
            "eventTime": "2026-12-09T00:00:00Z",
            "producer": _PRODUCER,
            "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/DatasetEvent",
            "dataset": {
                "namespace": "postgres://db:5432",
                "name": "shop.public.orders",
                "facets": {
                    "schema": {"fields": [{"name": "id", "type": "int8"}]},
                    "version": {"datasetVersion": "7"},
                },
            },
        }
    ]


def _system(key: str) -> str | None:
    return OWN_EVENTS[key][0] if key in OWN_EVENTS else SYSTEM.get(key)


def _source(key: str) -> Any:
    """What `read` takes for an item: a vendored file, a spec facet on a
    dataset of one event, or the events themselves."""
    if key in OWN_EVENTS:
        return _own(key)
    if key == DATASET_EVENT:
        return _dataset_event()
    if key in TAMPERED:
        return TAMPERED[key](sverify_events())
    path = OL_DIR / key
    if key.startswith("spec-"):
        return [_event("spec", key.removesuffix(".json"), json.loads(path.read_text()))]
    return path


@functools.cache
def sverify_events() -> tuple[str, ...]:
    """The events a sverify refresh emits for a node with a proved contract
    (`paid`: orders over ten, keyed by id), one JSON document per event."""
    import pyarrow as pa
    from ibis import _

    import sverify as sv
    from sverify import openlineage as ol
    from sverify.io import DeltaSink, StaticSource

    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 1000, sv.key("id")]},
        ensures=[_.amount > 10, _.amount < 1000, sv.key("id")],
    )
    def paid(orders: Any) -> Any:
        return orders.filter(orders.amount > 10)

    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "events.jsonl"
        orders = StaticSource(pa.table({"id": [1, 2, 3], "amount": [30, 5, 50]}), name="orders")
        sink = DeltaSink(str(Path(d) / "paid"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            orders.pipe(paid).write(sink).refresh(lineage=ol.Lineage(log, namespace="upstream"))
        return tuple(log.read_text().splitlines())


def _edited(edit: Callable[[dict[str, Any]], None]) -> Callable[[tuple[str, ...]], list[dict]]:
    """The sverify events with `edit` applied to the last event's
    `sverify_contract` facet."""

    def apply(lines: tuple[str, ...]) -> list[dict]:
        events = [json.loads(line) for line in lines]
        edit(events[-1]["outputs"][0]["facets"]["sverify_contract"])
        return events

    return apply


def _ensure(facet: dict[str, Any], label: str) -> dict[str, Any]:
    return next(e for e in facet["ensures"] if e["label"] == label)


#: A sverify refresh's events, as written and with its facet edited the way
#: another producer, or a hand, could; with `bug` where `requires` then
#: states a condition the re-proved plan does not.
TAMPERED: dict[str, Callable[[tuple[str, ...]], list[dict]]] = {
    "sverify:as-written": _edited(lambda f: None),
    "sverify:sql-swapped": _edited(
        lambda f: _ensure(f, "(_.amount > 10)").update(sql="amount > 500")
    ),
    "sverify:unique-swapped": _edited(lambda f: _ensure(f, "unique(id)").update(unique=["amount"])),
    "sverify:plan-digest-changed": _edited(lambda f: f.update(plan="0" * 64)),
    "sverify:claim-added": _edited(
        lambda f: f["ensures"].append(
            {"label": "(_.amount > 500)", "status": "proved", "sql": "amount > 500"}
        )
    ),
    "sverify:no-plan": _edited(lambda f: f.pop("substrait")),
}

_REQUIRES_BUG = (
    "wrong: requires takes the facet's `{field}` as written once the entry's label "
    "is among the labels the checker proves of the facet's plan; the condition "
    "itself is never compared with the proved one, so `requires` states {what}, "
    "which nothing proved (issue to file: Upstream.requires reads sql and unique "
    "from the facet, unchecked against the re-proved plan)"
)
BUGS: dict[str, str] = {
    "sverify:sql-swapped": _REQUIRES_BUG.format(field="sql", what="amount > 500"),
    "sverify:unique-swapped": _REQUIRES_BUG.format(field="unique", what="unique(amount)"),
    "sverify:plan-digest-changed": (
        "wrong: `verified` says the export is the plan the facet names, and the "
        "facet's `plan` digest is never compared with the export (issue to file, "
        "with sql-swapped)"
    ),
}


def _datasets(events: list[dict[str, Any]]) -> Iterator[tuple[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for e in events:
        for kind in ("inputs", "outputs"):
            for d in e.get(kind) or []:
                seen.setdefault((str(d.get("namespace")), str(d.get("name"))), None)
    return iter(seen)


def _ignored(events: list[dict[str, Any]], ns: str, name: str) -> list[str]:
    """The dataset facets the events carry that `dataset` does not read."""
    found: set[str] = set()
    for e in events:
        for kind in ("inputs", "outputs"):
            for d in e.get(kind) or []:
                if (d.get("namespace"), d.get("name")) == (ns, name):
                    for key in ("facets", "inputFacets", "outputFacets"):
                        found |= set(d.get(key) or {})
    return sorted(found - READ_FACETS)


def _types(fields: list[dict[str, Any]], schema: Any, system: str | None) -> dict[str, Any]:
    """Each field's type as written and as read, with the ones read as
    another type (`wrong`) and the ones read as `unknown` (`unread`)."""
    means = MEANS.get(system or "", {})
    read, wrong, unread = {}, {}, []
    for f in fields:
        name, written = f["name"], f.get("type")
        got = schema[name]
        read[name] = f"{written} -> {'unknown' if got.is_unknown() else got}"
        want = means.get(written) if isinstance(written, str) else None
        if want is None:
            continue
        if got.is_unknown():
            unread.append(name)
        elif re.sub(r"\(6\)|, 6(?=\))", "", str(got)) != want:
            wrong[name] = f"{written} means {want} on {system}, read as {got}"
    out: dict[str, Any] = {"types": read}
    if wrong:
        out["wrong"] = wrong
    if unread:
        out["unread"] = unread
    return out


def _assertion(a: Any) -> str:
    on = f" on {a.column}" if a.column else ""
    return f"{a.assertion}{on}: {'passed' if a.success else 'failed'}"


def ol_entry(key: str, genuine: list[str] | None = None) -> dict[str, Any]:
    """What `read` gives for one item, per dataset. `genuine` is what
    `requires` gives for the events as sverify wrote them: a condition
    beyond it is one the facets do not support (`unsupported`)."""
    from sverify import openlineage as ol

    events = ol.read(_source(key))
    datasets: dict[str, Any] = {}
    for ns, name in _datasets(events.events):
        up = events.dataset(ns, name)
        d: dict[str, Any] = {}
        if up.fields:
            d.update(_types(up.fields, up.schema, _system(key)))
        if up.version is not None:
            d["version"] = up.version
        if up.producer:
            d["producer"] = up.producer["job"]
        if up.contract is not None:
            d["verified"] = up.verified
            if up.why:
                d["why"] = _first_line(up.why)
            d["requires"] = [_condition(c) for c in up.requires]
            if genuine is not None and (extra := sorted(set(d["requires"]) - set(genuine))):
                d["unsupported"] = extra
        if up.assertions:
            d["assertions"] = [_assertion(a) for a in up.assertions]
        if ignored := _ignored(events.events, ns, name):
            d["ignored"] = ignored
        datasets[f"{ns}/{name}"] = d
    kinds = collections.Counter(str(e.get("eventType")) for e in events.events)
    entry: dict[str, Any] = {"events": dict(sorted(kinds.items())), "datasets": datasets}
    if key in NOTES:
        entry["note"] = NOTES[key]
    if key in BUGS:
        entry["bug"] = BUGS[key]
    return entry


#: What an item shows that its entry's fields don't say.
NOTES: dict[str, str] = {
    DATASET_EVENT: (
        "gap: read keeps the event and dataset() finds nothing in it: a DatasetEvent "
        "states its dataset under `dataset`, not `inputs` or `outputs`"
    ),
    "dbt-spark-thrift.json": (
        "each test's assertion is listed twice, from its START and its COMPLETE event"
    ),
    "dbt-test-bigquery.json": (
        "failed assertions stay evidence (`success: false`), never requires; the "
        "assertions are listed whatever run, event type or dataset version they came from"
    ),
}


def _condition(c: Any) -> str:
    from sverify.conditions import label

    return c if isinstance(c, str) else label(c)


OL_ITEMS: tuple[str, ...] = (
    *sorted(p.name for p in OL_DIR.glob("*.json")),
    *OWN_EVENTS,
    DATASET_EVENT,
    *TAMPERED,
)


def lineage_entries() -> dict[str, Any]:
    """`ol_entry` of every item, the tampered ones against the requires of
    the events as written."""
    genuine = next(
        d["requires"]
        for d in ol_entry("sverify:as-written")["datasets"].values()
        if "requires" in d
    )
    return {k: _norm(ol_entry(k, genuine if k in TAMPERED else None)) for k in OL_ITEMS}


# -- the ledger -----------------------------------------------------------------


def _norm(entry: dict[str, Any]) -> dict[str, Any]:
    """`entry` with the Delta table's temporary path masked, so the ledger
    stays the same across runs."""
    text = json.dumps(entry)
    text = re.sub(r"/(private/)?(var|tmp)/[^\"]*?/paid", "TMP/paid", text)
    return json.loads(text)


def summary(sql: dict[str, Any], lineage: dict[str, Any]) -> dict[str, int]:
    """The ledger's counts."""
    counts: collections.Counter[str] = collections.Counter()
    for e in sql.values():
        counts[f"sql {_outcome(e)}"] += 1
    for e in lineage.values():
        counts["lineage items"] += 1
        counts["lineage wrong"] += "bug" in e
        for d in e["datasets"].values():
            counts["lineage datasets"] += 1
            counts["lineage types read"] += len(d.get("types", {}))
            counts["lineage types wrong"] += len(d.get("wrong", {}))
            counts["lineage types unread"] += len(d.get("unread", []))
            counts["lineage assertions"] += len(d.get("assertions", []))
            counts["lineage requires"] += len(d.get("requires", []))
            counts["lineage requires unsupported"] += len(d.get("unsupported", []))
    return dict(sorted(counts.items()))


def ledger() -> dict[str, Any]:
    sql = {c.key: check(c) for c in SQL_CASES}
    lineage = lineage_entries()
    return {
        "sources": {
            "jaffle_shop": "https://github.com/dbt-labs/jaffle_shop/tree/"
            "fd7bfacae4f497ff044a6a0275268676bf1b64c3 (Apache-2.0)",
            "openlineage": "https://github.com/OpenLineage/OpenLineage/tree/1.55.0 (Apache-2.0)",
        },
        "summary": summary(sql, lineage),
        "sql": sql,
        "lineage": lineage,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="rewrite the ledger")
    mode.add_argument("--check", action="store_true", help="exit 1 if the ledger is stale")
    args = ap.parse_args(argv)
    fresh = ledger()
    print(json.dumps(fresh["summary"], indent=1))
    if args.write or args.check:
        return write_or_check(LEDGER, fresh, check=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
