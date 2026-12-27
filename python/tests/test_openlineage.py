"""OpenLineage (#792): run events from `refresh`, valid against the spec of
the pinned client (`tests/standards/openlineage-1.55.0/`), with column
lineage from the plan and the `sverify_contract` facet; and events read
back, where only a facet sverify proves again becomes `requires`."""

from __future__ import annotations

import dataclasses
import json
import os
import textwrap
import time
import urllib.error
import urllib.request
import uuid
import warnings
from collections.abc import Callable
from pathlib import Path

import ibis
import pyarrow as pa
import pytest
from deltalake import write_deltalake
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import openlineage as ol
from sverify.cli import main
from sverify.conditions import MaxRows, Unique
from sverify.errors import PreconditionError, UnsupportedError
from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource

# The wheel's tests install only what the Wheels workflow lists.
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

HERE = Path(__file__).parent
SPEC = HERE / "standards" / f"openlineage-{ol.CLIENT_VERSION}"
FACET = HERE.parent / "src" / "sverify" / "schemas" / "openlineage-contract-facet.schema.json"


@needs_repo
def test_the_client_version_is_the_extras_floor():
    """`CLIENT_VERSION` is in no output; the `openlineage` extra's pin, which
    a user reads from the installed metadata, carries it."""
    import tomllib

    extras = tomllib.loads((ROOT / "python" / "pyproject.toml").read_text())
    pin = extras["project"]["optional-dependencies"]["openlineage"]
    assert f"openlineage-python>={ol.CLIENT_VERSION}," in pin[0]


def _registry() -> referencing.Registry:
    docs = [json.loads((SPEC / "OpenLineage.json").read_text())]
    docs += [json.loads(p.read_text()) for p in sorted((SPEC / "facets").glob("*.json"))]
    docs.append(json.loads(FACET.read_text()))
    resources = ((d["$id"], referencing.Resource.from_contents(d)) for d in docs)
    return referencing.Registry().with_resources(resources)


REGISTRY = _registry()


def _check(instance: dict, ref: str) -> None:
    jsonschema.Draft202012Validator({"$ref": ref}, registry=REGISTRY).validate(instance)


def valid(event: dict) -> dict:
    """`event` against the spec's RunEvent, and each facet against its own
    schema (`_schemaURL`), the `sverify_contract` facet included."""
    assert ol.SPEC_VERSION in event["schemaURL"]
    _check(event, f"https://openlineage.io/spec/{ol.SPEC_VERSION}/OpenLineage.json#/$defs/RunEvent")
    facets = [*event["run"].get("facets", {}).values(), *event["job"].get("facets", {}).values()]
    for d in event.get("inputs", []) + event.get("outputs", []):
        for key in ("facets", "inputFacets", "outputFacets"):
            facets += d.get(key, {}).values()
    for f in facets:
        url = f["_schemaURL"]
        _check(f, url if "#" in url else url)
    return event


def orders(name: str = "orders") -> StaticSource:
    return StaticSource(
        pa.table({"id": [1, 2, 3], "cust": [10, 20, 10], "amount": [30, 5, 50]}), name=name
    )


def customers() -> StaticSource:
    return StaticSource(pa.table({"id": [10, 20], "region": ["eu", "us"]}), name="customers")


REQUIRES = [_.amount >= 0, _.amount < 1000, sv.key("id"), _.cust.notnull()]


@sv.transform(requires={"orders": REQUIRES}, ensures=[_.amount > 10, _.amount < 1000, sv.key("id")])
def paid(orders):
    """Paid orders over ten."""
    return orders.filter(orders.amount > 10)


@sv.transform(
    requires={
        "orders": REQUIRES,
        "customers": [sv.key("id"), _.region.notnull()],
    },
    ensures=[sv.key("region"), _.total >= 0],
)
def revenue(orders, customers):
    j = orders.join(customers, orders.cust == customers.id)
    return j.group_by("region").agg(total=j.amount.sum())


def events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENLINEAGE_URL", "http://127.0.0.1:9")  # nothing listens
    n = orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    with warnings.catch_warnings():
        # A failed emit is what this test is about; the engine-version warning of an unprobed
        # DuckDB (#2045) is not.
        warnings.simplefilter("error", ol.LineageWarning)
        n.refresh()


def test_refresh_emits_start_and_complete(tmp_path):
    log = tmp_path / "events.jsonl"
    lake = tmp_path / "lake"
    p = orders().pipe(paid).write(DeltaSink(str(lake / "paid")))
    (write,) = p.refresh(lineage=ol.Lineage(log, namespace="shop")).writes
    start, done = events(log)
    for e in (start, done):
        valid(e)
    assert [start["eventType"], done["eventType"]] == ["START", "COMPLETE"]
    assert start["run"]["runId"] == done["run"]["runId"]
    assert done["job"]["namespace"] == "shop" and done["job"]["name"] == "paid"
    (src,) = done["inputs"]
    assert (src["namespace"], src["name"]) == ("sverify", "orders")
    assert src["facets"]["version"]["datasetVersion"] == str(p.versions["orders"])
    asserts = src["inputFacets"]["dataQualityAssertions"]["assertions"]
    assert {a["assertion"] for a in asserts} >= {"(_.amount >= 0)", "unique(id)"}
    assert all(a["success"] for a in asserts)
    (out,) = done["outputs"]
    assert (out["namespace"], out["name"]) == ("file", str((lake / "paid").resolve()))
    facets = out["facets"]
    assert [f["name"] for f in facets["schema"]["fields"]] == ["id", "cust", "amount"]
    assert facets["version"]["datasetVersion"] == str(write.version)
    assert out["outputFacets"]["outputStatistics"]["rowCount"] == 2
    c = facets["sverify_contract"]
    assert c["format"] == 3 and c["node"] == "paid" and c["proved"] is True
    assert c["_schemaURL"] == ol.FACET_SCHEMA_URL
    assert {e["label"]: e["status"] for e in c["ensures"]} == {
        "(_.amount > 10)": "proved",
        "(_.amount < 1000)": "proved",
        "unique(id)": "proved",
        '"id" IS NOT NULL': "proved",
    }
    assert c["route"]["engine"] == "duckdb" and c["outcome"] == "ok" and c["quarantined"] == 0
    assert "substrait" in c
    # The standard `test` run facet: one test per postcondition, all proved.
    tests = {t["name"]: t for t in done["run"]["facets"]["test"]["tests"]}
    assert {k: t["status"] for k, t in tests.items()} == dict.fromkeys(
        ["(_.amount > 10)", "(_.amount < 1000)", "unique(id)", '"id" IS NOT NULL'], "pass"
    )
    assert tests["unique(id)"]["type"] == "unique"
    assert tests["unique(id)"]["params"] == {"columns": ["id"]}
    assert tests["(_.amount > 10)"]["contentType"] == "sql"
    assert "test" not in start["run"]["facets"]
    # Column lineage: each column is its input's, the filter reads amount.
    cl = facets["columnLineage"]
    assert cl["fields"]["amount"]["inputFields"] == [
        {
            "namespace": "sverify",
            "name": "orders",
            "field": "amount",
            "transformations": [{"type": "DIRECT", "subtype": "IDENTITY"}],
        }
    ]
    assert [(d["field"], d["transformations"]) for d in cl["dataset"]] == [
        ("amount", [{"type": "INDIRECT", "subtype": "FILTER"}])
    ]


def test_the_test_facet_reads_each_status():
    """Proved passes, checked follows the run, neither is skipped; a row
    bound is a `row_count` test."""
    contract = {
        "ensures": [
            {"label": "a", "status": "proved", "max_rows": 1},
            {"label": "b", "status": "checked", "sql": "x > 0"},
            {"label": "c", "status": "not_proved"},
        ]
    }
    for ok, checked in ((True, "pass"), (False, "fail")):
        facet = ol._test_facet(contract, ok)
        assert facet is not None
        _check(facet, facet["_schemaURL"])
        assert [t["status"] for t in facet["tests"]] == ["pass", checked, "skip"]
    a = ol._test_facet(contract, True)["tests"][0]  # type: ignore[index]
    assert (a["type"], a["expected"]) == ("row_count", "<= 1")
    assert ol._test_facet({"ensures": []}, True) is None


def test_column_lineage_of_a_join_and_an_aggregate(tmp_path):
    log = tmp_path / "events.jsonl"
    r = revenue(orders(), customers()).write(DeltaSink(str(tmp_path / "revenue")))
    r.refresh(lineage=ol.Lineage(log))
    done = valid(events(log)[-1])
    cl = done["outputs"][0]["facets"]["columnLineage"]

    def ins(col: str) -> list[tuple]:
        return [
            (f["name"], f["field"], [t["subtype"] for t in f["transformations"]])
            for f in cl["fields"][col]["inputFields"]
        ]

    assert ins("region") == [("customers", "region", ["IDENTITY"])]
    assert ins("total") == [("orders", "amount", ["AGGREGATION"])]
    whole = {
        (d["name"], d["field"]): [t["subtype"] for t in d["transformations"]] for d in cl["dataset"]
    }
    assert whole == {
        ("customers", "id"): ["JOIN"],
        ("customers", "region"): ["GROUP_BY"],
        ("orders", "cust"): ["JOIN"],
    }
    assert {d["name"] for d in done["inputs"]} == {"orders", "customers"}


def test_column_lineage_of_sorts_and_windows():
    import ibis

    t = ibis.table({"k": "string", "ts": "int64", "v": "int64"}, name="t")
    w = ibis.window(group_by=t.k, order_by=t.ts)
    expr = t.select(t.k, run=t.v.sum().over(w)).order_by("k")
    facet = ol.column_lineage(expr, {"t": ("ns", "t")})
    assert facet is not None
    assert [f["field"] for f in facet["fields"]["run"]["inputFields"]] == ["v"]
    whole = {d["field"]: [t["subtype"] for t in d["transformations"]] for d in facet["dataset"]}
    assert whole == {"k": ["SORT", "WINDOW"], "ts": ["WINDOW"]}


def test_a_failure_fails_the_run_and_aborts_the_rest(tmp_path):
    log = tmp_path / "events.jsonl"
    bad = StaticSource(pa.table({"id": [1, 1], "cust": [1, 1], "amount": [30, 40]}), name="orders")
    p = bad.pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    with pytest.raises(PreconditionError):
        p.refresh(lineage=ol.Lineage(log))
    start, fail = (valid(e) for e in events(log))
    assert [start["eventType"], fail["eventType"]] == ["START", "FAIL"]
    assert "PreconditionError" in fail["run"]["facets"]["errorMessage"]["message"]


def test_a_library_error_sends_its_type_and_the_trace_only_when_asked(tmp_path, monkeypatch):
    """Another library's error text can name a bucket, an endpoint or a
    catalog URI, and a trace the paths of the machine: neither reaches the
    lineage server unless `trace=True` (#887)."""
    leak = "s3://svfake-user:svfake-password@bucket/raw"

    def broken(self, change):
        raise RuntimeError(f"cannot reach {leak}")

    monkeypatch.setattr(DeltaSink, "write", broken)
    for trace in (False, True):
        log = tmp_path / f"events-{trace}.jsonl"
        p = orders().pipe(paid).write(DeltaSink(str(tmp_path / f"paid-{trace}")))
        with pytest.raises(RuntimeError):
            p.refresh(lineage=ol.Lineage(log, trace=trace))
        (fail,) = (valid(e) for e in events(log) if e["eventType"] == "FAIL")
        facet = fail["run"]["facets"]["errorMessage"]
        assert facet["message"] == "RuntimeError"
        assert ("stackTrace" in facet) is trace
        assert (leak in log.read_text()) is trace


def test_recorded_uris_carry_no_userinfo():
    """A URI with credentials in it is recorded without them (#887)."""
    sink = DeltaSink("s3://AKIAFAKE:svfake-secret@bucket/marts/paid?versionId=1#x")
    assert sink.location == "s3://bucket/marts/paid"
    assert sink.name == "paid"
    assert ol.dataset_id(sink) == ("s3://bucket", "marts/paid")
    lineage = ol.Lineage("https://svfake:svfake-secret@marquez.example/api?key=svfake-key")
    assert "svfake" not in repr(lineage) and "marquez.example/api" in repr(lineage)


def test_the_plan_parts_are_built_once_per_node(tmp_path, monkeypatch):
    """The contract, its Substrait export and the column lineage change only
    with the plan: later refreshes reuse them."""
    calls = []
    export = ol._export
    monkeypatch.setattr(ol, "_export", lambda r: calls.append(r) or export(r))
    src = orders()
    p = src.pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    log = tmp_path / "events.jsonl"
    lineage = ol.Lineage(log)
    p.refresh(lineage=lineage)
    src.apply(Changes(inserts=[(4, 10, 70)]))
    p.refresh(lineage=lineage)
    assert len(calls) == 1
    first, second = (e for e in events(log) if e["eventType"] == "COMPLETE")
    c1, c2 = (e["outputs"][0]["facets"]["sverify_contract"] for e in (first, second))
    assert c1["substrait"] == c2["substrait"] and c1["ensures"] == c2["ensures"]


@pytest.mark.parametrize("when", ["between refreshes", "before the first", "then computed again"])
def test_a_schema_change_reaches_the_node_and_its_lineage(tmp_path, when):
    """#5932: a node kept the columns and the plan it was built with after its
    source's schema changed, and its lineage events gave them."""
    path, log = str(tmp_path / "t"), tmp_path / "events.jsonl"
    write_deltalake(path, pa.table({"g": [1], "note": ["x"], "n": pa.array([2], pa.int32())}))
    node = DeltaSource(path, name="t").pipe(lambda t: t.filter(t.g > 0))
    read = node.write(DeltaSink(str(tmp_path / "out")))
    after = read.pipe(lambda out: out.select("n")).write(DeltaSink(str(tmp_path / "after")))
    old = ibis.schema({"g": "int64", "note": "string", "n": "int32"})
    lineage = ol.Lineage(log)
    if when != "before the first":
        after.refresh(lineage=lineage)
    assert read.schema == old and after.schema == ibis.schema({"n": "int32"})
    plans = read.internal_plan, after.internal_plan
    wide = pa.table({"g": [1, 2], "n": [2, 2**40]})
    write_deltalake(path, wide, mode="overwrite", schema_mode="overwrite")
    after.refresh(lineage=lineage)
    assert read.to_arrow().schema.names == ["g", "n"]
    if when == "then computed again":  # as after a check that fired
        read._stage = after._stage = None
    assert read.schema.to_pyarrow().equals(wide.schema)
    assert after.schema.to_pyarrow().equals(wide.select(["n"]).schema)
    assert read.internal_plan != plans[0] and after.internal_plan != plans[1]

    def columns(dataset: dict) -> list[tuple[str, str]]:
        return [(f["name"], f["type"]) for f in dataset["facets"]["schema"]["fields"]]

    done = [e for e in events(log) if e["eventType"] == "COMPLETE"]
    was = [("g", "BIGINT"), ("note", "TEXT"), ("n", "INT")]
    now = [("g", "BIGINT"), ("n", "BIGINT")]
    for k, cols in enumerate([now] if when == "before the first" else [was, now]):
        first, second = done[2 * k : 2 * k + 2]
        assert columns(first["inputs"][0]) == columns(first["outputs"][0]) == cols
        assert columns(second["inputs"][0]) == cols
        assert columns(second["outputs"][0]) == cols[-1:]
        fields = first["outputs"][0]["facets"]["columnLineage"]["fields"]
        assert set(fields) == {name for name, _type in cols}


def test_a_dead_target_warns_and_the_refresh_goes_on(tmp_path):
    p = orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    with pytest.warns(ol.LineageWarning, match="not sent"):
        result = p.refresh(lineage=ol.Lineage("http://127.0.0.1:9", timeout=0.5))
    assert result.writes[0].mode == "created"


def test_disabled_by_the_standard_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENLINEAGE_DISABLED", "true")
    log = tmp_path / "events.jsonl"
    orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid"))).refresh(lineage=log)
    assert not log.exists()


def test_console_target(tmp_path, capsys):
    orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid"))).refresh(lineage="console")
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [e["eventType"] for e in lines] == ["START", "COMPLETE"]


def test_the_client_transport(tmp_path, monkeypatch):
    pytest.importorskip("openlineage.client")
    monkeypatch.delenv("OPENLINEAGE_URL", raising=False)
    monkeypatch.setenv("OPENLINEAGE__TRANSPORT__TYPE", "file")
    monkeypatch.setenv("OPENLINEAGE__TRANSPORT__LOG_FILE_PATH", str(tmp_path / "ol.jsonl"))
    monkeypatch.setenv("OPENLINEAGE__TRANSPORT__APPEND", "true")
    orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid"))).refresh(lineage=True)
    got = [valid(e) for e in events(tmp_path / "ol.jsonl")]
    assert [e["eventType"] for e in got] == ["START", "COMPLETE"]


# -- reading ----------------------------------------------------------------------


def _upstream(tmp_path: Path) -> tuple[Path, DeltaSink]:
    log = tmp_path / "events.jsonl"
    sink = DeltaSink(str(tmp_path / "paid"))
    orders().pipe(paid).write(sink).refresh(lineage=ol.Lineage(log, namespace="upstream"))
    return log, sink


def _written(log: Path) -> str:
    return events(log)[-1]["outputs"][0]["facets"]["version"]["datasetVersion"]


def test_a_verified_facet_becomes_requires(tmp_path):
    log, sink = _upstream(tmp_path)
    up = ol.read(log).dataset(sink)
    assert up.producer["job"] == "upstream/paid"
    assert [f["name"] for f in up.fields] == ["id", "cust", "amount"]
    assert str(up.schema["amount"]) == "int64" and up.version == _written(log)
    assert up.verified and up.why is None
    reqs = up.requires
    assert "amount > 10" in reqs
    assert any(isinstance(c, Unique) and c.cols == ("id",) for c in reqs)

    # A downstream pipeline, in another repository, assumes what upstream
    # proved and proves its own contract from it.
    @sv.transform(requires={"paid": reqs}, ensures=[_.doubled > 20, sv.unique("id")])
    def doubled(paid):
        return paid.select(paid.id, doubled=paid.amount * 2)

    assert doubled.verify(tables={"paid": up.schema}).verdict == sv.Verdict.PROVED


def test_an_unverifiable_facet_is_evidence(tmp_path):
    log, sink = _upstream(tmp_path)
    lines = events(log)
    facet = lines[-1]["outputs"][0]["facets"]["sverify_contract"]
    # No plan: nothing to prove again.
    del facet["substrait"]
    up = ol.read(lines).dataset(sink)
    assert not up.verified and up.requires == []
    assert "no plan" in (up.why or "")
    assert any("(_.amount > 10)" in a.assertion for a in up.assertions)
    # A claim the plan does not prove stays evidence too.
    lines = events(log)
    facet = lines[-1]["outputs"][0]["facets"]["sverify_contract"]
    facet["ensures"].append({"label": "amount > 500", "status": "proved", "sql": "amount > 500"})
    up = ol.read(lines).dataset(sink)
    assert up.verified and "amount > 500" not in up.requires
    assert any("amount > 500" in a.assertion for a in up.assertions)


def test_read_other_tools_events():
    """A dbt run's events, in the shape openlineage-dbt emits them (a model run,
    then its tests): the schema and the assertions are read, and the
    assertions are evidence, never `requires`."""
    up = ol.read(HERE / "standards" / "dbt-run-events.jsonl").dataset(
        "postgres://warehouse:5432", "analytics.public.orders"
    )
    assert up.producer["job"] == "dbt-prod/analytics.orders"
    assert str(up.schema["order_id"]) == "int32" and str(up.schema["status"]) == "string"
    assert up.contract is None and up.requires == [] and not up.verified
    assert {(a.assertion, a.column, a.success) for a in up.assertions} == {
        ("not_null", "order_id", True),
        ("unique", "order_id", True),
        ("accepted_values", "status", False),
    }


def test_max_rows_in_the_facet(tmp_path):
    @sv.transform(requires={"orders": [*REQUIRES, sv.max_rows(100)]}, ensures=[sv.max_rows(100)])
    def capped(orders):
        return orders.filter(orders.amount > 10)

    log = tmp_path / "events.jsonl"
    sink = DeltaSink(str(tmp_path / "capped"))
    orders().pipe(capped).write(sink).refresh(lineage=log)
    up = ol.read(log).dataset(sink)
    assert any(isinstance(c, MaxRows) and c.n == 100 for c in up.requires)


def test_cli_refresh_lineage(tmp_path):
    path = tmp_path / "pipe.py"
    lake = tmp_path / "lake"
    path.write_text(
        textwrap.dedent(
            f"""
            import pyarrow as pa
            import sverify as sv
            from ibis import _
            from sverify.io import DeltaSink, StaticSource

            orders = StaticSource(pa.table({{"id": [1, 2], "amount": [30, 5]}}), name="orders")

            @sv.transform(
                requires={{"orders": [_.amount >= 0, _.amount < 1000, sv.key("id")]}},
                ensures=[_.amount > 10, sv.key("id")],
            )
            def paid(orders):
                return orders.filter(orders.amount > 10)

            p = orders.pipe(paid).write(DeltaSink({str(lake / "paid")!r}))
            """
        )
    )
    log = tmp_path / "events.jsonl"
    assert main(["refresh", f"{path}:p", "--lineage", str(log)]) == 0
    assert [valid(e)["eventType"] for e in events(log)] == ["START", "COMPLETE"]


MARQUEZ = os.environ.get("SVERIFY_MARQUEZ_URL")


def _marquez_get(path: str):
    assert MARQUEZ is not None
    with urllib.request.urlopen(MARQUEZ.rstrip("/") + path, timeout=10) as resp:  # noqa: S310
        return json.loads(resp.read())


@pytest.mark.skipif(
    not MARQUEZ and not os.environ.get("SVERIFY_MARQUEZ_REQUIRED"),
    reason="needs a Marquez server: SVERIFY_MARQUEZ_URL (scripts/ci/marquez.sh starts one)",
)
def test_marquez_round_trip(tmp_path):
    """A refresh posts its events to Marquez, and a downstream job reads the
    dataset back from Marquez's API, with a verified contract."""
    # CI's `marquez` job sets SVERIFY_MARQUEZ_REQUIRED: a missing server fails.
    assert MARQUEZ, "SVERIFY_MARQUEZ_URL is not set"
    namespace = f"sverify-test-{uuid.uuid4().hex[:8]}"
    sink = DeltaSink(str(tmp_path / "paid"))
    with warnings.catch_warnings():
        warnings.simplefilter("error", ol.LineageWarning)
        orders().pipe(paid).write(sink).refresh(lineage=ol.Lineage(MARQUEZ, namespace=namespace))
    ns, name = ol.dataset_id(sink)
    up = None
    for _attempt in range(50):  # Marquez writes the event asynchronously
        try:
            up = ol.marquez(MARQUEZ, ns, name)
        except urllib.error.HTTPError:
            time.sleep(0.2)
            continue
        if up.contract is not None:
            break
        time.sleep(0.2)
    assert up is not None and up.contract is not None
    assert [f["name"] for f in up.fields] == ["id", "cust", "amount"]
    assert up.producer["job"] == f"{namespace}/paid"
    assert up.verified and "amount > 10" in up.requires

    # The lineage graph Marquez shows: the job, its input and output datasets,
    # and the run that completed.
    job = None
    for _attempt in range(50):
        try:
            job = _marquez_get(f"/api/v1/namespaces/{namespace}/jobs/paid")
        except urllib.error.HTTPError:
            job = None
        if job and job.get("outputs") and (job.get("latestRun") or {}).get("state") == "COMPLETED":
            break
        time.sleep(0.2)
    assert job is not None
    assert [d["name"] for d in job["outputs"]] == [name]
    assert [d["name"] for d in job["inputs"]] == [ol.dataset_id(orders())[1]]
    assert job["latestRun"]["state"] == "COMPLETED"
    assert job["latestRun"]["id"] == up.producer["run"]


# -- reading files, types and names (#750) ------------------------------------------


def _event(version: str = "3") -> dict:
    return {
        "eventType": "COMPLETE",
        "producer": "https://example/producer",
        "job": {"namespace": "n", "name": "j"},
        "run": {"runId": "r1"},
        "outputs": [
            {
                "namespace": "file",
                "name": "/lake/t",
                "facets": {
                    "schema": {"fields": [{"name": "a", "type": "long"}]},
                    "version": {"datasetVersion": version},
                },
            }
        ],
    }


def test_read_takes_json_lines_a_list_or_one_event(tmp_path):
    one, two = _event("1"), _event("2")
    files = {
        "lines.jsonl": json.dumps(one) + "\n\n" + json.dumps(two) + "\n",
        "list.json": json.dumps([one, two], indent=2),
        "one_line.json": json.dumps(two),
        # #2447: one event over several lines, as `jq .` writes it.
        "indented.json": json.dumps(two, indent=2),
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text)
        got = ol.read(tmp_path / name)
        assert got.dataset("file", "/lake/t").version == "2", name
        assert len(got) == (1 if name in ("one_line.json", "indented.json") else 2), name
    assert len(ol.read([one, two])) == 2
    (tmp_path / "bad.json").write_text("{not json\n")
    with pytest.raises(json.JSONDecodeError):
        ol.read(tmp_path / "bad.json")


@pytest.mark.parametrize(
    ("statement", "query"),
    [
        ("CREATE TABLE d AS SELECT x FROM t", "SELECT x FROM t"),
        ("create or replace view d as (select 1__2 from t)", "(select 1__2 from t)"),
        (
            "CREATE TABLE d(a) AS WITH q AS (SELECT x FROM t) SELECT x FROM q",
            "WITH q AS (SELECT x FROM t) SELECT x FROM q",
        ),
        ("CREATE TABLE d AS FROM t SELECT x -- all", "FROM t SELECT x -- all"),
    ],
)
def test_the_query_of_a_statement_is_its_text(statement, query):
    """#5295: the lift's checks read the text, so it is no text of SQLGlot's."""
    assert ol._select(statement, "duckdb") == (query, ["t"])


def test_a_query_in_pipe_syntax_is_refused():
    """#5276: also of a `CREATE TABLE AS`, whose query goes on as written."""
    pipe = "FROM t |> SELECT x |> LIMIT 1 |> WHERE x > 1"
    for sql in (pipe, f"CREATE TABLE d AS {pipe}"):
        found = ol._select(sql, "spark")
        assert found is not None and "|>" in found[0]
        with pytest.raises(UnsupportedError, match="pipe syntax"):
            sv.verify(sv.sql(found[0], dialect="spark", tables={"t": ibis.table({"x": "int64"})}))


@pytest.mark.parametrize("clause", ["ORDER BY x LIMIT 1", "OFFSET 2", "LIMIT 0"])
@pytest.mark.parametrize("statement", ["{}", "CREATE TABLE d AS ({})"])
def test_a_clause_after_a_statements_parentheses_reaches_the_lift(statement, clause):
    """#5332: the parentheses came off with the clause after them, and the query
    without it was proved."""
    found = ol._select(statement.format(f"(SELECT x FROM t) {clause}"), "duckdb")
    assert found is not None and clause.split()[0] in found[0] and found[1] == ["t"]
    with pytest.raises(UnsupportedError, match="after a query in parentheses"):
        sv.verify(found[0], tables={"t": {"x": "BIGINT"}}, on_inferred="ignore")
    bare = ol._select(statement.format("((SELECT x FROM t))"), "duckdb")
    assert bare is not None and sv.verify(
        bare[0], tables={"t": {"x": "BIGINT"}}, on_inferred="ignore"
    )


@pytest.mark.parametrize(
    ("name", "ibis_type"),
    [
        ("long", "int64"),
        ("INTEGER", "int32"),
        ("int", "int32"),
        ("short", "int16"),
        ("byte", "int8"),
        ("string", "string"),
        ("boolean", "boolean"),
        ("date", "date"),
        ("binary", "binary"),
        ("float", "float32"),
        ("double", "float64"),
        ("timestamp", "timestamp('UTC')"),
        ("timestamp_ntz", "timestamp"),
        ("VARCHAR", "string"),
        ("DECIMAL(10,2)", "decimal(10, 2)"),
        ("array<string>", "array<string>"),
        # Spark's names inside Spark's nested types (#2448).
        ("array<int>", "array<int32>"),
        ("struct<a:int>", "struct<a: int32>"),
        ("struct<a:int,b:array<long>>", "struct<a: int32, b: array<int64>>"),
        ("map<string,int>", "map<string, int32>"),
        ("MAP<STRING, MAP<INT, FLOAT>>", "map<string, map<int32, float32>>"),
        (
            "array<struct<ts:timestamp,d:decimal(10,2)>>",
            "array<struct<ts: timestamp('UTC'), d: decimal(10, 2)>>",
        ),
        ("struct<`my col`:short>", "struct<my col: int16>"),
        # Ibis's and DuckDB's nested names read as before.
        ("struct<a: int64>", "struct<a: int64>"),
        ("STRUCT(a INTEGER)", "struct<a: int32>"),
        ("INTEGER[]", "array<int32>"),
        # A malformed nested type is unknown, never DuckDB's reading of Spark's names.
        ("struct<a:int,>", "unknown"),
        ("map<string>", "unknown"),
        ("array<no such>", "unknown"),
        ("no such type", "unknown"),
        (None, "unknown"),
        (3, "unknown"),
    ],
)
def test_a_schema_facets_type_names(name, ibis_type):
    """Spark's names first, then DuckDB's, then Ibis's, also inside Spark's
    nested types; anything else is unknown."""
    got = ol._ibis_type(name)
    assert got.is_unknown() if ibis_type == "unknown" else str(got) == ibis_type


def test_a_spark_jobs_nested_columns_keep_their_widths(tmp_path):
    """#2448: a Spark job's struct, array and map columns read back with the
    field types the job wrote, `int` as 32 bits inside them too."""
    event = _event()
    event["outputs"][0]["facets"]["schema"]["fields"] = [
        {"name": "s", "type": "struct<id:int,tags:array<string>>"},
        {"name": "m", "type": "map<string,int>"},
        {"name": "xs", "type": "array<short>"},
    ]
    path = tmp_path / "spark.json"
    path.write_text(json.dumps(event), encoding="utf-8")
    schema = ol.read(path).dataset("file", "/lake/t").schema
    assert {n: str(t) for n, t in schema.items()} == {
        "s": "struct<id: int32, tags: array<string>>",
        "m": "map<string, int32>",
        "xs": "array<int16>",
    }


def test_dataset_names_follow_the_naming_conventions(tmp_path, monkeypatch):
    class Iceberg:
        def __init__(self, identifier, catalog):
            self.identifier, self.catalog = identifier, catalog

    catalog = type("Catalog", (), {"name": "lake"})()
    assert ol.dataset_id(Iceberg(("db", "t"), catalog)) == ("iceberg://lake", "db.t")
    assert ol.dataset_id(Iceberg("db.t", object())) == ("iceberg://catalog", "db.t")
    monkeypatch.chdir(tmp_path)
    local = type("Local", (), {"uri": "data/t", "name": "t"})()
    assert ol.dataset_id(local) == ("file", str((tmp_path / "data" / "t").resolve()))
    file_uri = type("F", (), {"uri": f"file://{tmp_path}/t", "name": "t"})()
    assert ol.dataset_id(file_uri) == ("file", str((tmp_path / "t").resolve()))
    gcs = type("G", (), {"location": "gs://bucket/a/b", "name": "b"})()
    assert ol.dataset_id(gcs) == ("gs://bucket", "a/b")
    assert ol.dataset_id(type("N", (), {"name": "orders"})()) == ("sverify", "orders")


# -- an HTTP target and a Marquez API, served here -----------------------------------


class _Marquez:
    """What a Marquez server answers, and what it was sent."""

    def __init__(self, dataset: dict, versions: dict | None):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        self.got: list[tuple[str, str, str | None, dict | None]] = []
        self.answer: Callable[[str], dict] | None = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 - the parent's name
                pass

            def _send(self, code, body):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def do_GET(self):
                outer.got.append(("GET", self.path, self.headers.get("Authorization"), None))
                if outer.answer is not None:
                    return self._send(200, outer.answer(self.path))
                if self.path.endswith("/versions?limit=1"):
                    if versions is None:
                        return self._send(500, {})
                    return self._send(200, versions)
                return self._send(200, dataset)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.got.append(("POST", self.path, self.headers.get("Authorization"), body))
                return self._send(201, {})

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        # `shutdown` waits for the loop's next poll: 0.5 s at the default.
        Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def marquez_server():
    servers = []

    def start(dataset=None, versions=None):
        s = _Marquez(dataset or {}, versions)
        servers.append(s)
        return s

    yield start
    for s in servers:
        s.close()


def test_an_http_target_posts_each_event_with_its_bearer_token(
    tmp_path, monkeypatch, marquez_server
):
    from sverify.io import Secret

    server = marquez_server()
    monkeypatch.setenv("SV_TEST_LINEAGE_TOKEN", "sv-test-token")
    p = orders().pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    p.refresh(lineage=ol.Lineage(server.url + "/", api_key=Secret("env:SV_TEST_LINEAGE_TOKEN")))
    assert [(m, path, auth) for m, path, auth, _ in server.got] == [
        ("POST", "/api/v1/lineage", "Bearer sv-test-token")
    ] * 2
    assert [b["eventType"] for *_, b in server.got] == ["START", "COMPLETE"]
    # OPENLINEAGE_API_KEY when no key is given, and no header without either.
    monkeypatch.setenv("OPENLINEAGE_API_KEY", "sv-test-env-token")
    ol.Lineage(server.url).emit({"job": {"name": "x"}})
    monkeypatch.delenv("OPENLINEAGE_API_KEY")
    ol.Lineage(server.url).emit({"job": {"name": "x"}})
    assert [auth for _, _, auth, _ in server.got[2:]] == ["Bearer sv-test-env-token", None]


def test_marquez_reads_a_dataset_its_version_and_its_writer(marquez_server, monkeypatch):
    dataset = {
        "fields": [{"name": "id", "type": "BIGINT"}, {"name": "amount"}],
        "facets": {
            "version": {"datasetVersion": "7"},
            "sverify_contract": {"_producer": "https://example/sverify", "ensures": []},
            "dataQualityAssertions": {
                "assertions": [{"assertion": "not_null", "success": True, "column": "id"}]
            },
        },
    }
    versions = {
        "versions": [
            {
                "createdByRun": {
                    "id": "run-7",
                    "jobVersion": {"namespace": "upstream", "name": "paid"},
                }
            }
        ]
    }
    server = marquez_server(dataset, versions)
    monkeypatch.setenv("OPENLINEAGE_API_KEY", "sv-test-token")
    up = ol.marquez(server.url, "s3://bucket", "marts/paid")
    # The namespace and name are one path segment each.
    assert server.got[0][1] == "/api/v1/namespaces/s3%3A%2F%2Fbucket/datasets/marts%2Fpaid"
    assert server.got[0][2] == "Bearer sv-test-token"
    assert up.fields == [{"name": "id", "type": "BIGINT"}, {"name": "amount", "type": None}]
    assert str(up.schema["amount"]) == "unknown" and up.version == "7"
    assert up.producer == {
        "job": "upstream/paid",
        "run": "run-7",
        "producer": "https://example/sverify",
    }
    assert [(a.assertion, a.column, a.job) for a in up.assertions] == [
        ("not_null", "id", "upstream/paid")
    ]
    # No plan in the facet: evidence only.
    assert not up.verified and "no plan" in (up.why or "")


def test_marquez_without_versions_or_fields(marquez_server):
    """The producer is a courtesy: a versions endpoint that fails leaves it
    empty. Without `fields`, the schema facet's fields are read."""
    dataset = {"facets": {"schema": {"fields": [{"name": "a", "type": "long"}]}}}
    server = marquez_server(dataset, None)
    up = ol.marquez(server.url, "n", "t", api_key="sv-test-token")
    assert up.producer == {} and up.contract is None and up.version is None
    assert str(up.schema["a"]) == "int64"
    assert server.got[0][2] == "Bearer sv-test-token"


def test_a_facet_whose_plan_the_checker_rejects_is_evidence(tmp_path):
    log, sink = _upstream(tmp_path)
    lines = events(log)
    facet = lines[-1]["outputs"][0]["facets"]["sverify_contract"]
    facet["substrait"] = {"relations": "not a plan"}
    up = ol.read(lines).dataset(sink)
    assert not up.verified and up.requires == []
    assert (up.why or "").startswith("the checker rejects the exported plan")
    assert any("(_.amount > 10)" in a.assertion for a in up.assertions)
    # A not_null claim is evidence too.
    assert any(a.assertion.endswith("not_null (proved)") for a in up.assertions)


def test_runs_are_off_without_lineage(tmp_path):
    assert ol.runs(None, []) is None and ol.runs(False, []) is None
    log = tmp_path / "events.jsonl"
    r = ol.runs(str(log), [])
    assert r is not None and isinstance(r.lineage._transport, ol._File)


def _edited(log: Path, edit) -> ol.Upstream:
    lines = events(log)
    edit(lines[-1]["outputs"][0]["facets"]["sverify_contract"])
    out = lines[-1]["outputs"][0]
    return ol.read(lines).dataset(out["namespace"], out["name"])


def test_an_edited_claim_is_evidence_not_requires(tmp_path):
    """A facet's claim becomes `requires` only where the checker proves it of
    the exported plan, whatever its label (#3127)."""
    log, _ = _upstream(tmp_path)

    def swap_sql(facet):
        e = next(e for e in facet["ensures"] if e.get("sql") == "amount > 10")
        e["sql"] = "amount > 500"

    up = _edited(log, swap_sql)
    assert up.verified and "amount > 500" not in up.requires and "amount < 1000" in up.requires
    assert any("amount > 10" in a.assertion for a in up.assertions)

    def swap_unique(facet):
        e = next(e for e in facet["ensures"] if "unique" in e)
        e["unique"] = ["cust"]

    up = _edited(log, swap_unique)
    assert not any(isinstance(c, Unique) for c in up.requires) and "amount > 10" in up.requires


def test_assertions_hold_the_unproved_claims_before_requires_is_read(tmp_path):
    """`assertions` settles the facet itself: a claim the checker does not
    prove is there on the first read, not only after `requires` (#3134)."""
    log, _ = _upstream(tmp_path)

    def add_claim(facet):
        facet["ensures"].append(
            {"label": "(_.amount > 500)", "status": "proved", "sql": "amount > 500"}
        )

    up = _edited(log, add_claim)
    assert any("(_.amount > 500)" in a.assertion for a in up.assertions)
    assert "amount > 500" not in up.requires


def test_a_warehouse_reads_its_own_type_names():
    """A dataset's types are read by the warehouse its namespace names (#3127):
    BigQuery's INTEGER and FLOAT are 64 bits, Postgres's INTEGER is 32, and
    elsewhere they are read as Spark and DuckDB read them."""

    def schema(ns: str) -> dict[str, str]:
        fields = [{"name": "i", "type": "INTEGER"}, {"name": "f", "type": "FLOAT"}]
        event = {
            "eventType": "COMPLETE",
            "job": {"namespace": "j", "name": "j"},
            "outputs": [{"namespace": ns, "name": "t", "facets": {"schema": {"fields": fields}}}],
        }
        up = ol.read([event]).dataset(ns, "t")
        return {k: str(v) for k, v in up.schema.items()}

    assert schema("bigquery") == {"i": "int64", "f": "float64"}
    assert schema("postgres://db:5432") == {"i": "int32", "f": "float64"}
    assert schema("s3://lake") == {"i": "int32", "f": "float32"}


def test_snowflake_integers_are_38_digit_decimals():
    """Every Snowflake integer type is NUMBER(38, 0), and NUMBER(p, 0) holds p
    digits: read as decimals, never as int64, so no bound is proved that a
    value past int64 breaks (#3165). TIMESTAMP_LTZ keeps its zone."""
    names = ["NUMBER", "NUMBER(18,0)", "INTEGER", "BIGINT", "NUMBER(10,2)", "TIMESTAMP_LTZ"]
    fields = [{"name": f"c{i}", "type": t} for i, t in enumerate(names)]
    event = {
        "eventType": "COMPLETE",
        "job": {"namespace": "j", "name": "j"},
        "outputs": [
            {"namespace": "snowflake://acct", "name": "t", "facets": {"schema": {"fields": fields}}}
        ],
    }
    up = ol.read([event]).dataset("snowflake://acct", "t")
    assert [str(v) for v in up.schema.values()] == [
        "decimal(38, 0)",
        "decimal(18, 0)",
        "decimal(38, 0)",
        "decimal(38, 0)",
        "decimal(10, 2)",
        "timestamp('UTC', 9)",
    ]


# -- the SQL of other tools' jobs (#3330) --------------------------------------------

DBT_DUCKDB = HERE / "openlineage_events" / "dbt_duckdb_project" / "events.jsonl"


@needs_repo
def test_a_dbt_duckdb_runs_models_and_tests_are_queries_and_prove():
    """dbt-ol puts each statement's `sql` facet on a child job of the model's
    job. The models' selects and the tests' selects are queries; `BEGIN`, the
    `alter view` and the catalog lookups are not."""
    queries = ol.read(DBT_DUCKDB).queries()
    assert [q.job.removeprefix("dbt/model.shop.").removeprefix("dbt/test.shop.") for q in queries][
        :2
    ] == ["big_orders", "spend"]
    assert len(queries) == 4
    big, spend = queries[:2]
    assert big.dialect == "duckdb"
    assert [u.name for u in big.inputs] == ["shop.main.orders"]
    assert big.output is not None and big.output.name == "shop.main.big_orders"
    # The view's `create view ... as (select ...)` is read for the select.
    assert "select id, customer, amount from" in big.select
    assert sv.verify(big).verdict == "proved"
    assert sv.verify(spend).verdict in ("proved", "proved_with_checks")


@needs_repo
def test_a_dialect_sverify_does_not_lift_is_refused_by_name():
    (query,) = ol.read(HERE / "openlineage_events" / "dbt-run-snowflake.json").queries()
    with pytest.raises(UnsupportedError, match="'bigquery' SQL; sverify lifts"):
        sv.verify(dataclasses.replace(query, dialect="bigquery"))


@needs_repo
def test_a_snowflake_query_of_an_event_is_refused_by_name():
    """With sverify-snowflake installed too, whose front-end reads the dialect elsewhere: a
    facet may leave out a `NUMBER`'s scale (#3262)."""
    (query,) = ol.read(HERE / "openlineage_events" / "dbt-run-snowflake.json").queries()
    assert query.dialect == "snowflake"
    with pytest.raises(UnsupportedError, match=r"'snowflake' SQL.* \(#3262\); sverify lifts") as e:
        sv.verify(query)
    assert "'snowflake'" not in str(e.value).partition("sverify lifts")[2]


@needs_repo
def test_an_input_without_a_schema_facet_is_refused_by_name():
    events = ol.read(DBT_DUCKDB).events
    for e in events:
        for d in e.get("inputs", []) + e.get("outputs", []):
            d["facets"].pop("schema", None)
    big = ol.Events(events).queries()[0]
    with pytest.raises(UnsupportedError, match="shop.main.orders, which the events give no schema"):
        sv.verify(big)


def _task(dialect: str | None, namespace: str = "duckdb://warehouse") -> dict:
    """One COMPLETE event of an Airflow SQL task: the `sql` facet and the
    datasets on the same job."""
    sql = {"query": "INSERT INTO t SELECT id, amount * 2 AS d FROM public.orders WHERE id > 0"}
    return {
        "eventType": "COMPLETE",
        "job": {
            "namespace": "airflow",
            "name": "dag.task",
            "facets": {"sql": sql | {"dialect": dialect} if dialect else sql},
        },
        "run": {"runId": "r1"},
        "inputs": [
            {
                "namespace": namespace,
                "name": "public.orders",
                "facets": {
                    "schema": {
                        "fields": [
                            {"name": "id", "type": "BIGINT"},
                            {"name": "amount", "type": "INTEGER"},
                        ]
                    }
                },
            }
        ],
        "outputs": [{"namespace": namespace, "name": "public.t"}],
    }


def test_a_task_that_carries_its_sql_and_datasets_is_a_query():
    """Airflow's SQL operators: no child job, and the dialect from the
    namespace's scheme where the facet names none. An INSERT holds no select
    sverify reads."""
    event = _task(None)
    event["job"]["facets"]["sql"]["query"] = "SELECT id, amount * 2 AS d FROM public.orders"
    (query,) = ol.Events([event]).queries()
    assert query.dialect == "duckdb" and query.job == "airflow/dag.task"
    assert [u.name for u in query.inputs] == ["public.orders"]
    assert ol.Events([_task("duckdb")]).queries() == []


def test_events_that_name_no_dialect_are_refused():
    event = _task(None, namespace="")
    event["job"]["facets"]["sql"]["query"] = "SELECT id FROM public.orders"
    (query,) = ol.Events([event]).queries()
    assert query.dialect is None
    with pytest.raises(UnsupportedError, match="names no dialect"):
        sv.verify(query)


def test_read_takes_a_marquez_url_and_returns_its_events_as_a_file_has_them(marquez_server):
    """`read` of a URL pages through `/api/v1/events/lineage`, newest first,
    and returns the events oldest first."""
    ev = lambda j, t: {"eventType": t, "job": {"namespace": "n", "name": j}}  # noqa: E731
    newest_first = [ev("b", "COMPLETE"), ev("b", "START"), ev("a", "COMPLETE"), ev("a", "START")]
    pages = {0: newest_first[:3], 3: newest_first[3:], 4: []}
    server = marquez_server()
    server.answer = lambda path: {"events": pages[int(path.rpartition("offset=")[2])]}
    got = ol.read(server.url, api_key="sv-test-token")
    assert got.events == newest_first[::-1]
    assert [p for _, p, *_ in server.got] == [
        f"/api/v1/events/lineage?sortDirection=desc&limit=100&offset={n}" for n in (0, 3, 4)
    ]
    assert server.got[0][2] == "Bearer sv-test-token"


def test_read_of_a_marquez_url_warns_at_its_cap(marquez_server, monkeypatch):
    monkeypatch.setattr(ol, "_MARQUEZ_CAP", 2)
    page = [{"job": {"namespace": "n", "name": "x"}}, {"job": {"namespace": "n", "name": "y"}}]
    server = marquez_server()
    server.answer = lambda path: {"events": page}
    with pytest.warns(ol.LineageWarning, match="newest 2 events"):
        got = ol.read(server.url)
    assert len(got) == 2


def test_a_task_that_the_events_give_null_facets_is_read():
    """Events may carry `null` for what they leave out: `run.facets` as well as
    a dataset's or a job's."""
    event = _task("duckdb")
    event["job"]["facets"]["sql"]["query"] = "SELECT id FROM public.orders"
    event["run"]["facets"] = None
    event["inputs"][0]["facets"]["schema"]["fields"][0]["fields"] = None
    (query,) = ol.Events(
        [event, {**event, "job": {"name": "j", "facets": None}, "run": None}]
    ).queries()
    assert query.job == "airflow/dag.task"
    assert sv.verify(query).verdict == "proved"


def test_a_query_brings_its_own_tables():
    event = _task("duckdb")
    event["job"]["facets"]["sql"]["query"] = "SELECT id FROM public.orders"
    (query,) = ol.Events([event]).queries()
    with pytest.raises(TypeError, match="brings its own tables"):
        sv.verify(query, tables={"public.orders": query.inputs[0].schema})


def _model_run(run: str, query: str, state: str = "COMPLETE") -> list[dict]:
    """A dbt model's run: its job's events with the datasets, and a child job
    with the `sql` facet."""
    schema = {"schema": {"fields": [{"name": "id", "type": "INTEGER"}]}}
    datasets = {
        "inputs": [{"namespace": "duckdb://w", "name": "main.orders", "facets": schema}],
        "outputs": [{"namespace": "duckdb://w", "name": "main.big"}],
    }
    parent = {"job": {"namespace": "dbt", "name": "model.big"}, "run": {"runId": run}}
    child = {
        "eventType": "COMPLETE",
        "job": {"namespace": "dbt", "name": "model.big.sql.1", "facets": {"sql": {"query": query}}},
        "run": {"runId": run + "-sql", "facets": {"parent": parent}},
    }
    return [
        {"eventType": "START", "job": parent["job"], "run": {"runId": run}, **datasets},
        child,
        {"eventType": state, "job": parent["job"], "run": {"runId": run}, **datasets},
    ]


def test_a_newer_run_that_started_or_failed_leaves_the_last_completed_runs_query():
    done = _model_run("r1", "SELECT id FROM main.orders WHERE id > 1")
    for state in ("START", "FAIL"):
        newer = _model_run("r2", "SELECT id FROM main.orders WHERE id > 2", state)
        (query,) = ol.Events(done + newer).queries()
        assert query.run == "r1" and "id > 1" in query.sql


def test_only_the_latest_completed_run_of_a_job_gives_queries():
    old = _model_run("r1", "SELECT id FROM main.orders WHERE id > 1")
    new = _model_run("r2", "SELECT id FROM main.orders WHERE id > 2")
    (query,) = ol.Events(old + new).queries()
    assert query.run == "r2" and "id > 2" in query.sql
    assert sv.verify(query).verdict == "proved"


def _run_of(run: str, id_type: str | None) -> dict:
    """`_task`'s statement, `SELECT id FROM public.orders`, in run `run`, its
    input declaring `id` as `id_type` (no schema facet for None)."""
    event = _task("duckdb")
    event["run"] = {"runId": run}
    event["job"]["facets"]["sql"]["query"] = "SELECT id FROM public.orders"
    (orders,) = event["inputs"]
    if id_type is None:
        del orders["facets"]
    else:
        orders["facets"]["schema"]["fields"] = [{"name": "id", "type": id_type}]
    return event


def test_a_query_is_verified_against_its_own_runs_schema():
    """#4269: the latest run declared `id` VARCHAR, so its query reads that,
    not the BIGINT an earlier run declared."""
    (query,) = ol.Events([_run_of("r1", "BIGINT"), _run_of("r2", "VARCHAR")]).queries()
    assert query.run == "r2"
    assert query.inputs[0].fields == [{"name": "id", "type": "VARCHAR"}]


def test_a_run_without_a_schema_reads_what_was_known_before_it():
    """#4269: a run that declares no schema reads the dataset as the events up
    to it have it, not as a later writer left it."""
    later = {
        "eventType": "COMPLETE",
        "job": {"namespace": "airflow", "name": "writer"},
        "run": {"runId": "w"},
        "outputs": [
            {
                "namespace": "duckdb://warehouse",
                "name": "public.orders",
                "facets": {"schema": {"fields": [{"name": "id", "type": "VARCHAR"}]}},
            }
        ],
    }
    events = ol.Events([_run_of("r1", "BIGINT"), _run_of("r2", None), later])
    (query,) = events.queries()
    assert query.run == "r2"
    assert query.inputs[0].fields == [{"name": "id", "type": "BIGINT"}]
    now = events.dataset("duckdb://warehouse", "public.orders")
    assert now.fields == [{"name": "id", "type": "VARCHAR"}]


@pytest.mark.parametrize(
    "url, refused",
    [
        ("http://marquez.example.test:5000", True),
        ("https://marquez.example.test:5000", False),
        ("http://127.0.0.1:5000", False),
    ],
)
def test_an_api_key_goes_over_http_to_this_machine_only(monkeypatch, url, refused):
    """A bearer token over `http://` to another host crosses the network in
    clear: refused when the target is built or read (#3708)."""
    from sverify.errors import SecretError
    from sverify.openlineage import Lineage, read

    monkeypatch.delenv("SVERIFY_ALLOW_CLEARTEXT", raising=False)
    monkeypatch.delenv("OPENLINEAGE_API_KEY", raising=False)
    monkeypatch.delenv("OPENLINEAGE_DISABLED", raising=False)
    assert Lineage(url).target == url  # no key, no refusal
    if not refused:
        assert Lineage(url, api_key="sv-test-key").target == url
        return
    with pytest.raises(SecretError, match="SVERIFY_ALLOW_CLEARTEXT"):
        Lineage(url, api_key="sv-test-key")
    with pytest.raises(SecretError, match="SVERIFY_ALLOW_CLEARTEXT"):
        read(url, api_key="sv-test-key")
    monkeypatch.setenv("OPENLINEAGE_API_KEY", "sv-test-key")
    with pytest.raises(SecretError, match="SVERIFY_ALLOW_CLEARTEXT"):
        Lineage(url)
    monkeypatch.setenv("SVERIFY_ALLOW_CLEARTEXT", "1")
    assert Lineage(url, api_key="sv-test-key").target == url


def test_a_success_that_is_not_true_is_no_pass(tmp_path):
    """Only a JSON `true` is a passed assertion: `"false"`, a string, is not
    (#4354, T21). Events in JSON Lines split at newlines only, so a U+2028
    inside a string stays in its event (T29)."""
    asserts = [{"assertion": "a\u2028b", "success": "false"}, {"assertion": "c", "success": True}]
    facets = {"dataQualityAssertions": {"assertions": asserts}}
    event = {
        "eventType": "COMPLETE",
        "producer": "https://example/tool",
        "job": {"namespace": "jobs", "name": "paid"},
        "outputs": [{"namespace": "s3://b", "name": "paid", "facets": facets}],
    }
    path = tmp_path / "events.jsonl"
    text = "\n".join(json.dumps(event, ensure_ascii=False) for _ in range(2))
    path.write_text(text, encoding="utf-8")
    got = {a.assertion: a.success for a in ol.read(path).dataset("s3://b", "paid").assertions}
    assert got == {"a\u2028b": False, "c": True}


def test_two_inputs_of_one_name_in_two_namespaces_are_refused():
    """The query names a table by its name alone, so two datasets of that name
    would overwrite each other's schema (#5975)."""
    from sverify._unsupported import UnsupportedError

    a = ol.Upstream("duckdb://a", "orders", [{"name": "id", "type": "BIGINT"}])
    b = ol.Upstream("duckdb://b", "orders", [{"name": "id", "type": "INTEGER"}])
    sql = "SELECT id FROM orders"
    for inputs in ([a, b], [b, a]):
        query = ol.Query("job", "run", sql, sql, "duckdb", inputs, None)
        with pytest.raises(UnsupportedError, match="duckdb://a.*duckdb://b|duckdb://b.*duckdb://a"):
            query._for_verify()


@pytest.mark.parametrize("fmt", [ol.FACET_FORMAT + 1, "3", None])
def test_a_contract_facet_of_a_newer_format_is_refused(fmt):
    """A reader refuses a facet format newer than it knows, and says to upgrade
    (docs/stability.md, #6008)."""
    event = _event()
    event["outputs"][0]["facets"]["sverify_contract"] = {"format": fmt}
    with pytest.raises(ValueError, match="upgrade sverify"):
        ol.read([event]).dataset("file", "/lake/t")
    older = _event()
    older["outputs"][0]["facets"]["sverify_contract"] = {"format": ol.FACET_FORMAT}
    assert ol.read([older]).dataset("file", "/lake/t").contract is not None
