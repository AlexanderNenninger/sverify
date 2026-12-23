"""Lineage and run events in OpenLineage, emitted and read.

OpenLineage is the standard for lineage events: Airflow, Spark and dbt emit
it, and Marquez, DataHub, OpenMetadata and the cloud catalogs read it.
Sverify emits a run per refreshed node and reads what upstream jobs emitted.

    from sverify import openlineage

    node.refresh(lineage=openlineage.Lineage("http://localhost:5000"))  # Marquez
    node.refresh(lineage=openlineage.Lineage("events.jsonl"))           # a file
    node.refresh(lineage=openlineage.Lineage())   # openlineage.yml, OPENLINEAGE_*

    upstream = openlineage.read("events.jsonl").dataset(orders)
    upstream.schema, upstream.version, upstream.producer
    @sv.transform(requires={"orders": upstream.requires})

Emitting is off unless a refresh gets `lineage=` (or the command line
`--lineage`): without it sverify sends nothing and opens no connection.

* Each refreshed node is a job (`namespace`, the node's name) and each
  refresh of it a run: START, then COMPLETE, or FAIL with the error (a node
  held by a failed precondition, or an exception), or ABORT for the nodes an
  earlier failure kept from running.
* Inputs are the node's sources and the stored nodes it reads, at their
  versions, with `schema`, `dataSource`, `version` and, for the
  preconditions checked on their rows, `dataQualityAssertions`. The output
  is the node's sink, with `schema`, `dataSource`, `version`,
  `columnLineage` from the plan, `outputStatistics` and the custom facet
  `sverify_contract` (`FACET_SCHEMA_URL`, format `FACET_FORMAT`): the contract, each
  postcondition's status, the route and class, quarantined rows, and the
  verified plan exported to Substrait, from which a downstream job proves
  the contract again. The run carries the standard `test` facet as well, one
  test per postcondition: proved passes, checked follows the run, and
  neither is skipped.
* `read` reads events from a JSON lines file (the file transport's), a
  list of events, or a Marquez server (`marquez`). An upstream dataset's
  `requires` holds the postconditions of its `sverify_contract` facet that
  sverify proves again from the exported plan (`sv.Report.from_substrait`); every
  other claim, and every other tool's `dataQualityAssertions`, is checked
  evidence (`assertions`), never proof.

`SPEC_VERSION` is the OpenLineage spec the events follow (the spec of the
pinned `openlineage-python`, `CLIENT_VERSION`), which the tests validate
them against. `Lineage()` without a target needs that client:
`pip install 'sverify[openlineage]'`; the file, console and HTTP targets
need nothing.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import uuid
import warnings
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sverify._meta import VERSION
from sverify._unsupported import SverifyWarning
from sverify.io._common import public_uri
from sverify.io._secrets import Secret, refuse_cleartext

if TYPE_CHECKING:
    import ibis

    from sverify.nodes import Node, StageRefresh
    from sverify.report import Condition, Report

__all__ = [
    "Assertion",
    "Events",
    "Lineage",
    "LineageWarning",
    "Query",
    "Upstream",
    "marquez",
    "read",
]

#: The OpenLineage spec the events follow, as its `$id` names it.
SPEC_VERSION = "2-0-2"
#: The `openlineage-python` release `sverify[openlineage]` installs and the
#: tests run against.
CLIENT_VERSION = "1.55.0"
#: The version of the `sverify_contract` facet's format. Format 2 (1.0)
#: names `equivalence` `lenses` (`Report.lenses`), and format 3 a route's
#: `kind` `taken`, as the report JSON does (#2345).
FACET_FORMAT = 3
#: The `_schemaURL` of the `sverify_contract` facet: its JSON schema's `$id`
#: (`sverify/schemas/openlineage-contract-facet.schema.json`).
FACET_SCHEMA_URL = (
    "https://alexandernenninger.github.io/substrait-lean/schemas/"
    f"openlineage-contract-facet/{FACET_FORMAT}.json"
)
_SPEC = f"https://openlineage.io/spec/{SPEC_VERSION}/OpenLineage.json"
_FACETS = "https://openlineage.io/spec/facets"
_FACET_URLS = {
    "schema": f"{_FACETS}/1-2-0/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet",
    "dataSource": f"{_FACETS}/1-0-1/DatasourceDatasetFacet.json#/$defs/DatasourceDatasetFacet",
    "version": f"{_FACETS}/1-0-1/DatasetVersionDatasetFacet.json#/$defs/DatasetVersionDatasetFacet",
    "columnLineage": f"{_FACETS}/1-2-0/ColumnLineageDatasetFacet.json"
    "#/$defs/ColumnLineageDatasetFacet",
    "dataQualityAssertions": f"{_FACETS}/1-1-0/DataQualityAssertionsDatasetFacet.json"
    "#/$defs/DataQualityAssertionsDatasetFacet",
    "outputStatistics": f"{_FACETS}/1-0-2/OutputStatisticsOutputDatasetFacet.json"
    "#/$defs/OutputStatisticsOutputDatasetFacet",
    "errorMessage": f"{_FACETS}/1-0-1/ErrorMessageRunFacet.json#/$defs/ErrorMessageRunFacet",
    "jobType": f"{_FACETS}/2-0-4/JobTypeJobFacet.json#/$defs/JobTypeJobFacet",
    "processing_engine": f"{_FACETS}/1-1-1/ProcessingEngineRunFacet.json"
    "#/$defs/ProcessingEngineRunFacet",
    "test": f"{_FACETS}/1-0-1/TestRunFacet.json#/$defs/TestRunFacet",
}
_FACET = "sverify_contract"


class LineageWarning(SverifyWarning):
    """An event could not be sent (the server is down, the file is not
    writable): the refresh goes on, and the warning says why."""


def _producer() -> str:
    return f"https://github.com/AlexanderNenninger/sverify/tree/v{VERSION}/python"


def _facet(kind: str, **fields: Any) -> dict[str, Any]:
    return {"_producer": _producer(), "_schemaURL": _FACET_URLS[kind], **fields}


# -- datasets -------------------------------------------------------------------


def dataset_id(obj: Any) -> tuple[str, str]:
    """The OpenLineage namespace and name of a source or sink, by the
    naming conventions: a table in object storage is
    `("s3://bucket", "path")`, a local one `("file", "/abs/path")`, an
    Iceberg table `("iceberg://<catalog>", "<identifier>")`, and anything
    else `("sverify", <name>)`."""
    identifier = getattr(obj, "identifier", None)
    catalog = getattr(obj, "catalog", None)
    if identifier is not None and catalog is not None:
        ident = identifier if isinstance(identifier, str) else ".".join(identifier)
        return f"iceberg://{getattr(catalog, 'name', 'catalog')}", ident
    uri = getattr(obj, "uri", None) or getattr(obj, "location", None)
    name = str(getattr(obj, "name", "unknown"))
    if not uri or uri == name:
        return "sverify", name
    uri = public_uri(str(uri))
    parsed = urllib.parse.urlsplit(uri)
    if parsed.scheme in ("", "file") or len(parsed.scheme) == 1:  # a path, or C:\
        path = parsed.path if parsed.scheme == "file" else uri
        return "file", str(Path(path).expanduser().resolve())
    return f"{parsed.scheme}://{parsed.netloc}", parsed.path.lstrip("/")


def _leaf_object(leaf: Node) -> Any:
    from sverify.nodes import _Source, _Stored

    if isinstance(leaf, _Source):
        return leaf.source
    if isinstance(leaf, _Stored):
        return leaf.sink
    return leaf


def _schema_facet(schema: Any) -> dict[str, Any]:
    from ibis.backends.sql.datatypes import DuckDBType

    fields = [
        {"name": n, "type": DuckDBType.to_string(t), "ordinal_position": i}
        for i, (n, t) in enumerate(schema.items(), start=1)
    ]
    return _facet("schema", fields=fields)


def _source_facet(ns: str, name: str) -> dict[str, Any]:
    uri = name if ns == "file" else f"{ns}/{name}" if "://" in ns else f"{ns}:{name}"
    return _facet("dataSource", name=ns, uri=uri)


# -- column lineage from the plan -------------------------------------------------

_RANK = {"IDENTITY": 0, "TRANSFORMATION": 1, "AGGREGATION": 2}


def _fields(value: Any, reductions: list[Any] | None = None) -> list[Any]:
    """The `Field`s a value reads, without descending into relations, nor
    into a window's partition and order (which pick the rows, `INDIRECT`).
    The reductions it meets go to `reductions`."""
    import ibis.expr.operations as ops

    out: list[Any] = []
    seen: set[int] = set()
    stack = [value]
    while stack:
        v = stack.pop()
        if id(v) in seen:
            continue
        seen.add(id(v))
        if isinstance(v, ops.Field):
            out.append(v)
            continue
        if isinstance(v, ops.Relation):
            continue
        if isinstance(v, ops.Reduction) and reductions is not None:
            reductions.append(v)
        if isinstance(v, ops.WindowFunction):
            stack.append(v.func)
            continue
        for a in getattr(v, "__args__", ()):
            if isinstance(a, ops.Node):
                stack.append(a)
            elif isinstance(a, tuple | list):
                stack += [x for x in a if isinstance(x, ops.Node)]
            elif isinstance(a, Mapping):
                stack += [x for x in a.values() if isinstance(x, ops.Node)]
    return out


class _Tracer:
    """Which base table columns each column of a relation is computed
    from, and how: `IDENTITY` (copied), `TRANSFORMATION` or `AGGREGATION`."""

    def __init__(self) -> None:
        self.memo: dict[tuple[int, str], dict[tuple[str, str], str]] = {}

    def value(self, v: Any, how: str) -> dict[tuple[str, str], str]:
        out: dict[tuple[str, str], str] = {}
        reductions: list[Any] = []
        fields = _fields(v, reductions)
        if reductions:
            how = "AGGREGATION"
        for f in fields:
            for k, sub in self.column(f.rel, f.name).items():
                s = max(sub, how, key=_RANK.__getitem__)
                if k not in out or _RANK[s] > _RANK[out[k]]:
                    out[k] = s
        return out

    def column(self, rel: Any, name: str) -> dict[tuple[str, str], str]:
        import ibis.expr.operations as ops

        key = (id(rel), name)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = {}
        out: dict[tuple[str, str], str] = {}
        if isinstance(rel, ops.PhysicalTable):
            out = {(rel.name, name): "IDENTITY"}
        elif isinstance(rel, ops.Project | ops.JoinChain) and name in rel.values:
            v = rel.values[name]
            out = self.value(v, "IDENTITY" if isinstance(v, ops.Field) else "TRANSFORMATION")
        elif isinstance(rel, ops.Aggregate):
            if name in rel.groups:
                v = rel.groups[name]
                out = self.value(v, "IDENTITY" if isinstance(v, ops.Field) else "TRANSFORMATION")
            elif name in rel.metrics:
                out = self.value(rel.metrics[name], "AGGREGATION")
        elif isinstance(rel, ops.Set):
            out = dict(self.column(rel.left, name))
            for k, s in self.column(rel.right, name).items():
                if k not in out or _RANK[s] > _RANK[out[k]]:
                    out[k] = s
        elif (parent := getattr(rel, "parent", None)) is not None:
            out = self.column(parent, name)
        self.memo[key] = out
        return out

    def dataset(self, root: Any) -> dict[tuple[str, str], set[str]]:
        """The base columns that decide which rows there are: filters,
        join keys, groups, sort keys and window partitions."""
        import ibis.expr.operations as ops

        out: dict[tuple[str, str], set[str]] = {}

        def add(values: Iterable[Any], sub: str) -> None:
            for v in values:
                for k in self.value(v, "IDENTITY"):
                    out.setdefault(k, set()).add(sub)

        for rel in root.find(ops.Relation):
            if isinstance(rel, ops.Filter):
                add(rel.predicates, "FILTER")
            elif isinstance(rel, ops.JoinChain):
                for link in rel.rest:
                    add(link.predicates, "JOIN")
            elif isinstance(rel, ops.Aggregate):
                add(rel.groups.values(), "GROUP_BY")
            elif isinstance(rel, ops.Sort):
                add(rel.keys, "SORT")
        for w in root.find(ops.WindowFunction):
            add([*w.group_by, *w.order_by], "WINDOW")
        return out


def column_lineage(expr: Any, datasets: Mapping[str, tuple[str, str]]) -> dict[str, Any] | None:
    """The `columnLineage` facet of an Ibis table expression whose base
    tables are named as in `datasets` (table name to namespace and name),
    or None if no column reads one."""
    op = expr.op()
    tracer = _Tracer()

    def field(k: tuple[str, str], kind: str, subs: Iterable[str]) -> dict[str, Any] | None:
        if k[0] not in datasets:
            return None
        ns, name = datasets[k[0]]
        return {
            "namespace": ns,
            "name": name,
            "field": k[1],
            "transformations": [{"type": kind, "subtype": s} for s in sorted(subs)],
        }

    fields: dict[str, Any] = {}
    for col in expr.schema().names:
        ins = [field(k, "DIRECT", [s]) for k, s in sorted(tracer.column(op, col).items())]
        ins = [x for x in ins if x is not None]
        if ins:
            fields[col] = {"inputFields": ins}
    whole = [field(k, "INDIRECT", s) for k, s in sorted(tracer.dataset(op).items())]
    whole = [x for x in whole if x is not None]
    if not fields and not whole:
        return None
    facet = _facet("columnLineage", fields=fields)
    if whole:
        facet["dataset"] = whole
    return facet


# -- the sverify_contract facet --------------------------------------------------


def contract_facet(
    node: Node, entry: StageRefresh | None = None, *, plan: bool = True
) -> dict[str, Any] | None:
    """The `sverify_contract` facet of a node with a contract, after the
    refresh `entry`; None for a node without one. With `plan`, it carries
    the verified plan exported to Substrait, so a downstream job can prove
    the contract again."""
    from sverify.conditions import MaxRows, Unique
    from sverify.incremental import plan_digest
    from sverify.io._common import condition_sql
    from sverify.report import Report, proved_not_null

    report = node.report
    if report is None:
        return None
    schema = node.schema
    ensures = []
    for c in report.ensures:
        status = "proved" if Report._holds(c) else "checked" if c.checked else "not_proved"
        e: dict[str, Any] = {"label": c.label, "status": status}
        cond = c.condition
        if isinstance(cond, Unique):
            e["unique"] = list(cond.cols)
        elif isinstance(cond, MaxRows):
            e["max_rows"] = cond.n
        elif cond is not None:
            try:
                sql = condition_sql(cond, schema)
            except Exception:  # noqa: BLE001 - not a row condition sverify writes as SQL
                sql = None
            if sql is not None:
                e["sql"] = sql
        ensures.append(e)
    facet: dict[str, Any] = {
        "_producer": _producer(),
        "_schemaURL": FACET_SCHEMA_URL,
        "format": FACET_FORMAT,
        "sverify": VERSION,
        "node": node.name,
        "plan": plan_digest(node.internal_plan, semantics=report.semantics),
        "proved": report._proved,
        "verdict": report.verdict,
        "semantics": report.semantics,
        "lenses": str(report.lenses),
        "requires": {t: list(labs) for t, labs in report.requires.items()},
        "ensures": ensures,
        "not_null": proved_not_null(report),
    }
    if report.sql_front_ends:
        # Who decided what the node's SQL means (`Report.sql_front_ends`).
        facet["sql_front_ends"] = [dataclasses.asdict(r) for r in report.sql_front_ends]
    if plan:
        export = _export(report)
        if export is not None:
            facet["substrait"] = export
    return facet if entry is None else _with_refresh(facet, entry)


#: How each postcondition's status reads as a `test` facet's description.
_HOW = {
    "proved": "proved by sverify for every input that meets the preconditions",
    "checked": "checked by sverify on the run's rows",
    "not_proved": "neither proved nor checked by sverify",
}


def _test_facet(contract: Mapping[str, Any], ok: bool) -> dict[str, Any] | None:
    """The standard `test` run facet of a contract facet's postconditions, one
    test each, for a run that completed (`ok`) or was held: a proved one
    passes, a checked one passes or fails with the run, and one neither
    proved nor checked is skipped. None for a contract without
    postconditions."""
    tests = []
    for e in contract["ensures"]:
        status = e["status"]
        t: dict[str, Any] = {
            "name": e["label"],
            "status": "pass"
            if status == "proved"
            else ("pass" if ok else "fail")
            if status == "checked"
            else "skip",
            "severity": "error",
            "description": _HOW[status],
        }
        if "unique" in e:
            t["type"] = "unique"
            t["params"] = {"columns": e["unique"]}
        elif "max_rows" in e:
            t["type"] = "row_count"
            t["expected"] = f"<= {e['max_rows']}"
        elif "sql" in e:
            t["type"] = "custom_sql"
            t["content"], t["contentType"] = e["sql"], "sql"
        tests.append(t)
    return _facet("test", tests=tests) if tests else None


def _with_refresh(facet: Mapping[str, Any], entry: StageRefresh) -> dict[str, Any]:
    """`facet` with what the refresh `entry` did: route, outcome,
    quarantined rows."""
    out = dict(facet)
    if entry.route is not None:
        r = entry.route
        out["route"] = {"engine": r.engine, "taken": r.taken, "class": r.cls}
    out["outcome"] = entry.outcome
    out["quarantined"] = entry.quarantined
    if entry.held is not None:
        out["held"] = entry.held
    return out


def _export(report: Report) -> dict[str, Any] | None:
    try:
        return json.loads(report.to_substrait(format="json"))
    except Exception:  # noqa: BLE001 - a plan sverify cannot export: the facet is then evidence only
        return None


# -- emitting --------------------------------------------------------------------


class _File:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def emit(self, event: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, sort_keys=True) + "\n")


class _Console:
    def emit(self, event: Mapping[str, Any]) -> None:
        print(json.dumps(event, sort_keys=True), file=sys.stdout, flush=True)


class _Http:
    def __init__(self, url: str, api_key: str | Secret | None, timeout: float):
        self.url = url.rstrip("/") + "/api/v1/lineage"
        self.api_key = api_key
        self.timeout = timeout

    def emit(self, event: Mapping[str, Any]) -> None:
        headers = {"Content-Type": "application/json"}
        key = self.api_key.value() if isinstance(self.api_key, Secret) else self.api_key
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(  # noqa: S310 - the URL is the user's
            self.url, data=json.dumps(event).encode(), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            resp.read()


class _Client:
    """The OpenLineage client's transport, configured by `openlineage.yml`
    or the `OPENLINEAGE_*` variables."""

    def __init__(self) -> None:
        try:
            from openlineage.client import OpenLineageClient
        except ImportError as e:
            raise ImportError(
                "Lineage() without a target reads the OpenLineage client's configuration: "
                "pip install 'sverify[openlineage]', or give a file, 'console' or a URL"
            ) from e
        self.transport = OpenLineageClient().transport

    def emit(self, event: Mapping[str, Any]) -> None:
        if self.transport is not None:
            self.transport.emit(dict(event))  # type: ignore[arg-type]


class Lineage:
    """Where a refresh sends its OpenLineage events: `node.refresh(lineage=
    Lineage(...))`.

    Args:
        target: Where events go. None (the default) uses the OpenLineage
            client's own configuration (`openlineage.yml`, `OPENLINEAGE_URL`,
            `OPENLINEAGE__TRANSPORT__*`), which needs
            `sverify[openlineage]`; `"console"` prints one JSON line per
            event; an `http://` or `https://` URL posts to its
            `/api/v1/lineage` (Marquez, DataHub's OpenLineage endpoint); any
            other string or path appends JSON lines to that file. An object
            with an `emit(event: dict)` method (an OpenLineage client
            transport) is used as it is.
        namespace: The jobs' namespace. Default: `OPENLINEAGE_NAMESPACE`,
            else "default", the client's default.
        api_key: The bearer token for an HTTP target, by name or reference
            (`sverify.io.Secret`, such as `"env:LINEAGE_TOKEN"`), read at
            each event; a plain string is the token itself. It goes over
            `https://`, or over `http://` to this machine only: plain
            `http://` to another host is refused, unless
            `SVERIFY_ALLOW_CLEARTEXT=1` says the network is private. Default:
            `OPENLINEAGE_API_KEY`.
        timeout: Seconds an HTTP target may take per event. Default 5.
        plan: Whether the `sverify_contract` facet carries the verified plan
            exported to Substrait, which a downstream job needs to prove the
            contract again. Default True.
        trace: Whether the FAIL event of a refresh that raised carries the
            Python stack trace, with the paths and source lines of your
            machine. Default False: the message names the exception's type,
            and gives its text only for sverify's own errors, since another
            library's text may name a bucket, an endpoint or a catalog
            URI.

    `OPENLINEAGE_DISABLED=true` turns every target off. A target that fails
    warns (`LineageWarning`) and the refresh goes on.

    Attributes:
        target: Where events go, as given.
        namespace: The jobs' namespace.
        disabled: Whether `OPENLINEAGE_DISABLED` turned every target off.
    """

    def __init__(
        self,
        target: Any = None,
        *,
        namespace: str | None = None,
        api_key: str | Secret | None = None,
        timeout: float = 5.0,
        plan: bool = True,
        trace: bool = False,
    ):
        self.namespace = namespace or os.environ.get("OPENLINEAGE_NAMESPACE") or "default"
        self.plan, self.trace = plan, trace
        self.disabled = os.environ.get("OPENLINEAGE_DISABLED", "").lower() in ("1", "true")
        self.target = target
        # Per node: the parts of its events that only change with its plan
        # (the contract, the Substrait export, the column lineage), built
        # on its first refresh and kept for the next ones.
        self._static: dict[int, tuple[Any, Any, dict[str, Any]]] = {}
        if self.disabled:
            self._transport: Any = None
        elif target is None:
            self._transport = _Client()
        elif hasattr(target, "emit"):
            self._transport = target
        elif target == "console":
            self._transport = _Console()
        elif str(target).startswith(("http://", "https://")):
            key = api_key or os.environ.get("OPENLINEAGE_API_KEY")
            if key:
                refuse_cleartext(str(target), "the API key", "Lineage")
            self._transport = _Http(str(target), key, timeout)
        else:
            self._transport = _File(target)

    def __repr__(self) -> str:
        target = public_uri(self.target) if isinstance(self.target, str) else self.target
        return f"Lineage({target!r}, namespace={self.namespace!r})"

    def emit(self, event: Mapping[str, Any]) -> None:
        """Send one event; a failure warns (`LineageWarning`)."""
        if self._transport is None:
            return
        try:
            self._transport.emit(event)
        except Exception as e:  # noqa: BLE001 - lineage never fails a refresh
            warnings.warn(
                f"OpenLineage event for {event.get('job', {}).get('name')} not sent: {e}",
                LineageWarning,
                stacklevel=2,
            )

    def _plan_parts(self, n: Node, datasets: Mapping[str, tuple[str, str]]) -> dict[str, Any]:
        """The contract facet (without the refresh's fields) and the column
        lineage of `n`, built once per node and report."""
        report = n.report
        hit = self._static.get(id(n))
        if hit is not None and hit[0] is n and hit[1] is report:
            return hit[2]
        parts = {
            "contract": contract_facet(n, None, plan=self.plan),
            "columnLineage": column_lineage(n._query()._expr, datasets),
        }
        self._static[id(n)] = (n, report, parts)
        return parts

    def _runs(self, order: Sequence[Node]) -> _Runs:
        return _Runs(self, order)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class _Runs:
    """The runs of one refresh, one per node, as `Group.refresh` goes."""

    def __init__(self, lineage: Lineage, order: Sequence[Node]):
        self.lineage = lineage
        self.order = list(order)
        self.ids = {id(n): str(uuid.uuid4()) for n in self.order}
        self.started: set[int] = set()
        self.ended: set[int] = set()

    def _job(self, n: Node) -> dict[str, Any]:
        return {
            "namespace": self.lineage.namespace,
            "name": n.name,
            "facets": {
                "jobType": _facet(
                    "jobType", processingType="BATCH", integration="SVERIFY", jobType="NODE"
                )
            },
        }

    def _event(self, kind: str, n: Node, run_facets: Mapping[str, Any] | None = None) -> dict:
        facets = {
            "processing_engine": _facet(
                "processing_engine",
                name="sverify",
                version=VERSION,
                openlineageAdapterVersion=VERSION,
            ),
            **(run_facets or {}),
        }
        return {
            "eventType": kind,
            "eventTime": _now(),
            "producer": _producer(),
            "schemaURL": f"{_SPEC}#/$defs/RunEvent",
            "run": {"runId": self.ids[id(n)], "facets": facets},
            "job": self._job(n),
        }

    def _datasets(self, n: Node) -> tuple[list[tuple[Node, str, str]], tuple[str, str] | None]:
        from sverify.nodes import _Stored

        leaves = [(leaf, *dataset_id(_leaf_object(leaf))) for leaf in n._leaves()]
        out = dataset_id(n.sink) if isinstance(n, _Stored) else None
        return leaves, out

    def start(self, n: Node) -> None:
        """Emit the START of `n`'s run; a failure to build it warns."""
        self.started.add(id(n))
        self._guard(self._start, n)

    def complete(self, n: Node, entry: StageRefresh) -> None:
        """Emit the end of `n`'s run: COMPLETE, or FAIL if it was held."""
        self.ended.add(id(n))
        self._guard(self._complete, n, entry)

    @staticmethod
    def _guard(f: Any, *args: Any) -> None:
        try:
            f(*args)
        except Exception as e:  # noqa: BLE001 - lineage never fails a refresh
            warnings.warn(f"OpenLineage event not built: {e!r}", LineageWarning, stacklevel=3)

    def _start(self, n: Node) -> None:
        leaves, out = self._datasets(n)
        event = self._event("START", n)
        event["inputs"] = [{"namespace": ns, "name": name} for _, ns, name in leaves]
        event["outputs"] = [] if out is None else [{"namespace": out[0], "name": out[1]}]
        self.lineage.emit(event)

    def _complete(self, n: Node, entry: StageRefresh) -> None:
        leaves, out = self._datasets(n)
        versions = n._stage.view.versions if n._stage is not None else {}
        checked_pre = list(entry.preconditions) + (
            list(entry.report.preconditions) if entry.report is not None else []
        )
        ok = entry.held is None
        inputs = []
        for leaf, ns, name in leaves:
            facets: dict[str, Any] = {
                "schema": _schema_facet(leaf.schema),
                "dataSource": _source_facet(ns, name),
            }
            if leaf.name in versions:
                facets["version"] = _facet("version", datasetVersion=str(versions[leaf.name]))
            d: dict[str, Any] = {"namespace": ns, "name": name, "facets": facets}
            asserts = [
                {"assertion": p.condition, "success": ok, "column": None}
                for p in checked_pre
                if p.table == leaf.name
            ]
            if asserts:
                d["inputFacets"] = {
                    "dataQualityAssertions": _facet(
                        "dataQualityAssertions",
                        assertions=[{k: v for k, v in a.items() if v is not None} for a in asserts],
                    )
                }
            inputs.append(d)
        outputs = []
        run_facets: dict[str, Any] = {}
        if out is not None:
            facets = {
                "schema": _schema_facet(n.schema),
                "dataSource": _source_facet(*out),
            }
            w = entry.write
            if w is not None and w.version is not None:
                facets["version"] = _facet("version", datasetVersion=str(w.version))
            datasets = {leaf.name: (ns, name) for leaf, ns, name in leaves}
            parts = self.lineage._plan_parts(n, datasets)
            lineage = parts["columnLineage"]
            if lineage is not None:
                facets["columnLineage"] = lineage
            post = list(entry.postconditions) + (
                list(entry.report.postconditions) if entry.report is not None else []
            )
            if post:
                facets["dataQualityAssertions"] = _facet(
                    "dataQualityAssertions",
                    assertions=[{"assertion": p.condition, "success": ok} for p in post],
                )
            if parts["contract"] is not None:
                facets[_FACET] = _with_refresh(parts["contract"], entry)
                tests = _test_facet(parts["contract"], entry.held is None)
                if tests is not None:
                    run_facets["test"] = tests
            d = {"namespace": out[0], "name": out[1], "facets": facets}
            if w is not None and w.mode != "skipped":
                d["outputFacets"] = {
                    "outputStatistics": _facet("outputStatistics", rowCount=w.inserts)
                }
            outputs.append(d)
        if entry.held is not None:
            run_facets["errorMessage"] = self._error(f"held: {entry.held}")
            event = self._event("FAIL", n, run_facets)
        else:
            event = self._event("COMPLETE", n, run_facets)
        event["inputs"], event["outputs"] = inputs, outputs
        self.lineage.emit(event)

    @staticmethod
    def _error(message: str, trace: str | None = None) -> dict[str, Any]:
        f = _facet("errorMessage", message=message, programmingLanguage="python")
        if trace:
            f["stackTrace"] = trace
        return f

    def fail(self, error: BaseException) -> None:
        """Close every run the refresh left open: FAIL for the node that
        raised (and for every node if nothing ran), ABORT for the rest."""
        import traceback

        from sverify._unsupported import SverifyError

        message = type(error).__name__
        if isinstance(error, SverifyError):
            message += f": {error}"
        trace = "".join(traceback.format_exception(error)) if self.lineage.trace else None
        nothing_ran = not self.started
        for n in self.order:
            if id(n) in self.ended:
                continue
            if id(n) not in self.started:
                self.start(n)
                self.ended.add(id(n))
                if not nothing_ran:
                    self.lineage.emit(self._event("ABORT", n))
                    continue
            self.lineage.emit(self._event("FAIL", n, {"errorMessage": self._error(message, trace)}))
            self.ended.add(id(n))


def runs(lineage: Any, order: Sequence[Node]) -> _Runs | None:
    """The runs of a refresh with `lineage=`, or None when it is off
    (`Group.refresh`)."""
    if lineage is None or lineage is False:
        return None
    if not isinstance(lineage, Lineage):
        lineage = Lineage(None if lineage is True else lineage)
    return lineage._runs(order)


# -- reading ---------------------------------------------------------------------


@dataclass(frozen=True)
class Assertion:
    """A check another job ran on a dataset: checked evidence, never proof.

    Attributes:
        assertion: What was checked (`not_null`, a condition's text, ...).
        success: Whether it passed.
        column: The column it is on, or None for the whole dataset.
        producer: The `producer` of the event that reported it.
        job: The job that ran it, as `namespace/name`.
    """

    assertion: str
    success: bool
    column: str | None
    producer: str
    job: str


@dataclass
class Upstream:
    """A dataset as upstream jobs' events describe it (`Events.dataset`).

    Attributes:
        namespace: The dataset's namespace.
        name: The dataset's name.
        fields: The `schema` facet's fields, as the events have them.
        version: The `version` facet's `datasetVersion`, if any.
        producer: The job of the last run that wrote it (`namespace/name`),
            its run id and the `producer` URI.
        contract: Its `sverify_contract` facet, if a sverify job wrote it.
    """

    namespace: str
    name: str
    fields: list[dict[str, Any]] = field(default_factory=list)
    version: str | None = None
    producer: dict[str, str] = field(default_factory=dict)
    contract: dict[str, Any] | None = None
    _assertions: list[Assertion] = field(default_factory=list, repr=False)
    _requires: list[Condition] | None = field(default=None, repr=False)
    _report: Report | None = field(default=None, repr=False)
    _why: str | None = field(default=None, repr=False)

    def _named_types(self) -> Any:
        """The `schema` facet for a query over the dataset
        (`sverify.profiles.dialect_tables`): the type names as written, or
        `schema` where a warehouse holds the dataset, whose names they are."""
        if self.namespace.partition("://")[0].lower() in _WAREHOUSES:
            return self.schema
        types = {f["name"]: f.get("type") for f in self.fields}
        return {c: t if isinstance(t, str) else _ibis_type(t) for c, t in types.items()}

    @property
    def schema(self) -> ibis.Schema:
        """The `schema` facet as an Ibis schema. A warehouse's dataset, by its
        namespace's scheme (`bigquery`, `snowflake://…`, `postgres://…`), has
        its type names read as the warehouse's Ibis backend reads them, so
        BigQuery's `INTEGER` is int64 (#3127); any other dataset's are read as
        Spark's, DuckDB's or Ibis's. A type none of them reads is `unknown`."""
        import ibis

        scheme = self.namespace.partition("://")[0].lower()
        mapper = _WAREHOUSES.get(scheme)
        return ibis.schema({f["name"]: _ibis_type(f.get("type"), mapper) for f in self.fields})

    @property
    def assertions(self) -> list[Assertion]:
        """Checks other jobs ran on the dataset (`dataQualityAssertions`), and
        the claims of a `sverify_contract` facet that sverify did not prove
        again: checked evidence, never proof. Reading it proves the facet's
        plan again, as `requires` does (#3134)."""
        self._verify()
        return list(self._assertions)

    @property
    def verified(self) -> bool:
        """Whether sverify proved the `sverify_contract` facet's contract
        again: the facet carries its plan exported to Substrait, and the
        checker proves the plan's postconditions (`sv.Report.from_substrait`).
        The facet's `plan` digest names the plan as the sink's contract record
        has it, which the export does not reproduce, so `requires` proves each
        claim of the export itself."""
        self._verify()
        return self._report is not None and self._report._proved

    @property
    def why(self) -> str | None:
        """Why the facet's contract counts as evidence only, or None if it
        is verified (or there is no facet)."""
        self._verify()
        return self._why

    @property
    def requires(self) -> list[Condition]:
        """The postconditions of the `sverify_contract` facet that sverify
        proves again, as conditions for a downstream transform's
        `requires`: SQL conditions, `sv.unique` and `sv.max_rows`. The
        checker proves each of the exported plan as the facet writes it, a
        SQL condition over `schema`; one it does not prove is an assertion
        (#3127). Empty when the facet is absent or not verified."""
        self._verify()
        return list(self._requires or [])

    def _verify(self) -> None:
        if self._requires is not None:
            return
        self._requires = []
        c = self.contract
        if c is None:
            return
        export = c.get("substrait")
        if export is None:
            self._why = "the facet carries no plan to prove again"
            self._claims(c)
            return
        from sverify.conditions import max_rows, unique
        from sverify.report import Report
        from sverify.substrait_export import assumable

        try:
            report = Report.from_substrait(export)
        except Exception as e:  # noqa: BLE001 - an export the checker rejects is evidence only
            self._why = f"the checker rejects the exported plan: {e}"
            self._claims(c)
            return
        self._report = report
        if not report._proved:
            self._why = f"the checker does not prove the exported plan: {report._summary}"
            self._claims(c)
            return
        # A claim becomes a precondition only where the checker proves it of
        # the exported plan, as the export states it or, for SQL, as the facet
        # writes it over the dataset's schema: never by its label (#3127).
        claimed = [e for e in c.get("ensures", []) if e.get("status") == "proved"]
        sql = [e["sql"] for e in claimed if isinstance(e.get("sql"), str)]
        try:
            proved = assumable(export, report, self.schema, sql)
        except Exception:  # noqa: BLE001 - claims the checker cannot read are evidence only
            proved = []
        unverified = [e for e in c.get("ensures", []) if e not in claimed]
        for e in claimed:
            cond: Any = (
                unique(*e["unique"])
                if isinstance(e.get("unique"), list)
                else max_rows(int(e["max_rows"]))
                if isinstance(e.get("max_rows"), int)
                else e.get("sql")
            )
            if cond is not None and cond in proved:
                self._requires.append(cond)
            else:
                unverified.append(e)
        self._claims({**c, "ensures": unverified, "not_null": []})

    def _claims(self, c: Mapping[str, Any]) -> None:
        job = self.producer.get("job", "")
        prod = self.producer.get("producer", "")
        for e in c.get("ensures", []):
            self._assertions.append(
                Assertion(
                    f"sverify_contract: {e.get('label')} ({e.get('status')})",
                    e.get("status") in ("proved", "checked"),
                    None,
                    prod,
                    job,
                )
            )
        for col in c.get("not_null", []):
            self._assertions.append(
                Assertion("sverify_contract: not_null (proved)", True, col, prod, job)
            )


#: The Spark type names DuckDB reads otherwise. DuckDB's parse reads Spark's
#: other names (`long`, `int`, `short`, `byte`, `float`, `string`, ...) as Spark
#: means them (`test_a_schema_facets_type_names`).
_SPARK_TYPES = {"timestamp": "timestamp('UTC')", "timestamp_ntz": "timestamp"}


#: The Ibis type mapper of each warehouse, by the scheme of its datasets'
#: namespaces in OpenLineage's naming conventions.
_WAREHOUSES = {
    "bigquery": "BigQueryType",
    "snowflake": "SnowflakeType",
    "postgres": "PostgresType",
    "mysql": "MySQLType",
    "trino": "TrinoType",
    "sqlserver": "MSSQLType",
    "oracle": "OracleType",
    "clickhouse": "ClickHouseType",
}


def _ibis_type(t: Any, mapper: str | None = None) -> Any:
    """A `schema` facet's type name as an Ibis type: as the Ibis type mapper
    `mapper` (`_WAREHOUSES`) reads it, or else Spark's names first, then
    DuckDB's, then Ibis's, also inside Spark's `array<…>`, `map<…>` and
    `struct<…>` (#2448); a name none of them reads is `unknown`."""
    import ibis.expr.datatypes as dt

    if not isinstance(t, str):
        return dt.unknown
    return _warehouse_type(t.strip(), mapper) if mapper else _parse_type(t.strip())


@functools.lru_cache(maxsize=1024)
def _warehouse_type(t: str, mapper: str) -> Any:
    import ibis.backends.sql.datatypes as types
    import ibis.expr.datatypes as dt

    try:
        got = getattr(types, mapper).from_string(t)
    except Exception:  # noqa: BLE001 - SQLGlot and Ibis raise several kinds
        return dt.unknown
    if mapper == "SnowflakeType" and got.is_integer():
        # Snowflake's integers are all NUMBER(38, 0), and NUMBER(p, 0) holds
        # p digits; Ibis reads them as int64 or narrower, which is unsound for
        # a bound (#3165).
        import sqlglot

        read = sqlglot.exp.DataType.build(t, dialect="snowflake")
        digits = read.expressions[0].this.this if read.is_type("decimal") else None
        return dt.Decimal(int(digits) if digits else 38, 0)
    return got


_NESTED = re.compile(r"(array|map|struct)\s*<(.*)>", re.IGNORECASE | re.DOTALL)


@functools.lru_cache(maxsize=1024)
def _parse_type(t: str) -> Any:
    """`_ibis_type` of a string; the names facets repeat are read once (a bounded
    cache, for a reader of many foreign facets)."""
    import ibis.expr.datatypes as dt

    if m := _NESTED.fullmatch(t):
        try:
            return _nested(m[1].lower(), _split(m[2], ","))
        except ValueError:
            return dt.unknown  # DuckDB's parse would read Spark's names as its own
    return _scalar(t)


def _nested(kind: str, parts: list[str]) -> Any:
    """Spark's `array<t>`, `map<k,v>` or `struct<name:t,…>`; a `ValueError`
    where a part is malformed or names no type."""
    import ibis.expr.datatypes as dt

    def read(part: str) -> Any:
        got = _parse_type(part.strip())
        if got.is_unknown():
            raise ValueError(part)
        return got

    if kind == "array" and len(parts) == 1:
        return dt.Array(value_type=read(parts[0]))
    if kind == "map" and len(parts) == 2:
        return dt.Map(key_type=read(parts[0]), value_type=read(parts[1]))
    if kind == "struct" and all(parts):
        fields = [_split(p, ":") for p in parts]
        if all(len(f) >= 2 and f[0].strip() for f in fields):
            return dt.Struct.from_tuples(
                (f[0].strip().strip("`"), read(":".join(f[1:]))) for f in fields
            )
    raise ValueError(kind)


def _split(text: str, sep: str) -> list[str]:
    """`text` split at each `sep` outside `<…>` and `(…)`."""
    parts, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += (c in "<(") - (c in ">)")
        if c == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return [*parts, text[start:]]


def _scalar(t: str) -> Any:
    import ibis.expr.datatypes as dt
    from ibis.backends.sql.datatypes import DuckDBType

    if t.lower() in _SPARK_TYPES:
        return dt.dtype(_SPARK_TYPES[t.lower()])
    try:
        return DuckDBType.from_string(t)
    except Exception:  # noqa: BLE001
        pass
    try:
        return dt.dtype(t.lower())
    except Exception:  # noqa: BLE001
        return dt.unknown


@dataclass(frozen=True)
class Query:
    """A SQL query a job ran, with the datasets it read (`Events.queries`).

    Attributes:
        job: The job that owns the datasets, as `namespace/name`: a dbt model,
            or an Airflow task.
        run: Its run id.
        sql: The statement the `sql` facet carries.
        select: The query in it: the statement itself, or the select a
            `create table as` or `create view as` wraps.
        dialect: The facet's `dialect`, else the scheme of its input
            datasets' namespace (`duckdb://shop.duckdb` is `duckdb`); None
            where neither names one.
        inputs: The input datasets the query reads, with their `schema`
            facets.
        output: The dataset the job wrote, or None.

    `sverify.verify` takes a `Query` as it takes a SQL string: the inputs'
    `schema` facets are its tables, and the dialect picks the lift.
    """

    job: str
    run: str
    sql: str
    select: str
    dialect: str | None
    inputs: list[Upstream]
    output: Upstream | None

    def _for_verify(self) -> tuple[str, str, dict[str, ibis.Table]]:
        """What `sverify.verify` proves of the query: its SQL, its dialect
        and its input tables, the `schema` facets by dataset name, each type
        read as the dialect names it, or as `Upstream.schema` reads it where
        the dialect has no such name.

        Raises:
            UnsupportedError: No installed package lifts the query's dialect
                (the message names it and the dialects that are), the events
                name no dialect, or an input has no `schema` facet.
        """
        from sverify._unsupported import UnsupportedError
        from sverify.profiles import _dialect_tables, sql_front_ends

        known = sorted(sql_front_ends())
        if self.dialect not in known:
            shown = "names no dialect" if self.dialect is None else f"is {self.dialect!r} SQL"
            raise UnsupportedError(
                f"{self.job}'s query {shown}; sverify lifts {', '.join(map(repr, known))}",
                construct=f"dialect {self.dialect}",
            )
        schemas = {}
        for up in self.inputs:
            if not up.fields:
                raise UnsupportedError(
                    f"{self.job} reads {up.name}, which the events give no schema facet "
                    "(dbt-ol writes it where `dbt docs generate` made catalog.json)",
                    construct="schema facet",
                )
            schemas[up.name] = up._named_types()
        tables = _dialect_tables(self.dialect, schemas, lambda _, t: _ibis_type(t))
        return self.select, self.dialect, tables


def _select(sql: str, dialect: str | None) -> tuple[str, list[str]] | None:
    """The query in a statement, and the tables it reads (as named, CTEs
    left out), or None for a statement that holds none (`BEGIN`, `alter view`,
    `COPY`) or that SQLGlot cannot read."""
    import sqlglot as sg
    import sqlglot.expressions as sge
    from sqlglot.dialects.dialect import Dialect

    if not re.search(r"\b(select|with)\b", sql, re.IGNORECASE):
        return None  # `BEGIN`, `COPY`, `alter view`: no parse, no warning
    try:
        read = Dialect.get_or_raise(dialect)
    except ValueError:  # a dialect SQLGlot does not name: its default reads it
        read = Dialect.get_or_raise(None)
    try:
        tree = sg.parse_one(sql, read=read)
    except sg.errors.SqlglotError:
        return None
    body = tree.expression if isinstance(tree, sge.Create) else tree
    body = _bare(body)
    if not isinstance(body, sge.Query):
        return None
    ctes = {c.alias_or_name.lower() for c in body.find_all(sge.CTE)}
    names = []
    for t in body.find_all(sge.Table):
        parts = [p.name for p in (t.args.get("catalog"), t.args.get("db"), t.this) if p]
        if parts and (len(parts) > 1 or parts[0].lower() not in ctes):
            names.append(".".join(parts))
    return (sql if body is tree else _body(sql, body, read)), names


def _bare(body: Any) -> Any:
    """`body` without the parentheses around it. Only bare ones come off: the
    lift refuses a clause after them, which it could no longer see (#5332)."""
    import sqlglot.expressions as sge

    while isinstance(body, sge.Subquery) and not any(
        v for k, v in body.args.items() if k != "this"
    ):
        body = body.this
    return body


def _body(sql: str, body: Any, read: Any) -> str:
    """The query `body` of a statement `sql`, such as a `CREATE TABLE … AS`, as
    written: the lift's checks look for what SQLGlot's tree no longer shows
    (#5295). It is the text from the first token on that parses as `body`; where
    none does, the statement, which the lift refuses."""
    import sqlglot as sg
    from sqlglot.tokens import TokenType

    starts = (TokenType.SELECT, TokenType.WITH, TokenType.FROM, TokenType.L_PAREN)
    tokens = read.tokenize(sql)
    end = tokens[-1].start if tokens[-1].token_type == TokenType.SEMICOLON else len(sql)
    for token in tokens:
        if token.token_type not in starts:
            continue
        text = sql[token.start : end].strip()
        try:
            found = sg.parse_one(text, read=read)
        except sg.errors.SqlglotError:
            continue
        if _bare(found) == body:
            return text
    return sql


def _reads(table: str, dataset: str) -> bool:
    """Whether a query's name for a table is the dataset's: equal, or a
    suffix of it from a dot (`main.orders` of `shop.main.orders`), ignoring case."""
    t, d = table.lower(), dataset.lower()
    return d == t or d.endswith("." + t)


class Events:
    """OpenLineage events, as `read` gives them.

    Attributes:
        events: The run events, in the order read.
    """

    def __init__(self, events: Iterable[Mapping[str, Any]]):
        self.events = [dict(e) for e in events]

    def __len__(self) -> int:
        return len(self.events)

    def queries(self) -> list[Query]:
        """The SQL queries jobs ran that read a dataset: each `sql` facet
        whose statement holds a select over one of its job's input datasets.
        dbt-ol puts the facet on child jobs of the model's job and the
        datasets on the model's, so a facet takes the datasets of its own
        run or of its parent's run. Only the latest COMPLETE run of a job
        counts: the statements of an older run, and of a newer run that only
        started or failed, are left out, as are statements that hold no
        query (`BEGIN`, `COPY`, `alter view`) and queries that read none of
        the inputs (a catalog lookup).

        Returns:
            The `Query`s, in the order read, each once.
        """

        def key(job: Mapping[str, Any], run: Any) -> tuple[Any, Any, Any]:
            return job.get("namespace"), job.get("name"), run

        # Each job's latest COMPLETE run owns the datasets; an older run's
        # statements, and a newer run that only started or failed, own none.
        # With its place in the events: what is known of its inputs then.
        latest = {}
        for i, e in enumerate(self.events):
            if e.get("eventType") == "COMPLETE" and (e.get("inputs") or e.get("outputs")):
                job = e.get("job") or {}
                latest[(job.get("namespace"), job.get("name"))] = i
        owners = {
            key(e.get("job") or {}, (e.get("run") or {}).get("runId")): (i, e)
            for i in latest.values()
            for e in [self.events[i]]
        }
        found: list[Query] = []
        seen = set()
        for e in self.events:
            job = e.get("job") or {}
            facet = (job.get("facets") or {}).get("sql") or {}
            sql = facet.get("query")
            if not isinstance(sql, str):
                continue
            run = (e.get("run") or {}).get("runId")
            parent = ((e.get("run") or {}).get("facets") or {}).get("parent") or {}
            owned = owners.get(key(job, run)) or owners.get(
                key(parent.get("job") or {}, (parent.get("run") or {}).get("runId"))
            )
            if owned is None or (key(job, run), sql) in seen:
                continue
            at, owner = owned
            seen.add((key(job, run), sql))
            dialect = facet.get("dialect")
            ins = owner.get("inputs") or []
            if dialect is None and ins:
                dialect = str(ins[0].get("namespace", "")).partition("://")[0].lower() or None
            read = _select(sql, dialect)
            if read is None:
                continue
            select, names = read
            inputs = [self._read_at(at, d) for d in ins if any(_reads(n, d["name"]) for n in names)]
            if not inputs:
                continue
            outs = owner.get("outputs") or []
            owner_job = owner.get("job") or {}
            found.append(
                Query(
                    f"{owner_job.get('namespace')}/{owner_job.get('name')}",
                    str((owner.get("run") or {}).get("runId", "")),
                    sql,
                    select,
                    dialect,
                    inputs,
                    self.dataset(outs[0]["namespace"], outs[0]["name"]) if outs else None,
                )
            )
        return found

    def _read_at(self, at: int, d: Mapping[str, Any]) -> Upstream:
        """The input `d` of the run whose event is `at` (#4269): what `dataset`
        says of it from the events up to that one, with the schema the run
        itself declares for it, where it declares one. A query is verified
        against the schema its own run read, never a later run's."""
        up = _upstream(self.events[: at + 1], d["namespace"], d["name"])
        own = (d.get("facets") or {}).get("schema")
        if own is not None:
            up.fields = list(own.get("fields") or [])
        return up

    def dataset(self, dataset: Any, name: str | None = None) -> Upstream:
        """What the events say of a dataset: the last COMPLETE run that
        wrote it, and every check any run made of it.

        Args:
            dataset: A source or sink (`DeltaSource`, `IcebergSink`, ...),
                named as `refresh` names it, or a namespace with `name`.
            name: The dataset's name, with a namespace for `dataset`.

        Returns:
            An `Upstream`; empty where no event names the dataset.
        """
        ns, nm = (dataset, name) if name is not None else dataset_id(dataset)
        return _upstream(self.events, ns, nm)


def _upstream(events: Sequence[Mapping[str, Any]], ns: Any, nm: str) -> Upstream:
    """`Events.dataset` over `events`."""
    up = Upstream(ns, nm)
    for e in events:
        job = e.get("job") or {}
        job_name = f"{job.get('namespace')}/{job.get('name')}"
        producer = str(e.get("producer", ""))
        for kind in ("inputs", "outputs"):
            for d in e.get(kind) or []:
                if d.get("namespace") != ns or d.get("name") != nm:
                    continue
                facets = d.get("facets") or {}
                for facet in (facets, d.get("inputFacets") or {}):
                    dq = facet.get("dataQualityAssertions") or {}
                    for a in dq.get("assertions") or []:
                        up._assertions.append(
                            Assertion(
                                str(a.get("assertion")),
                                a.get("success") is True,
                                a.get("column"),
                                producer,
                                job_name,
                            )
                        )
                if kind != "outputs" or e.get("eventType") != "COMPLETE":
                    if "schema" in facets and not up.fields:
                        up.fields = list(facets["schema"].get("fields") or [])
                    continue
                if "schema" in facets:
                    up.fields = list(facets["schema"].get("fields") or [])
                if "version" in facets:
                    up.version = facets["version"].get("datasetVersion")
                up.producer = {
                    "job": job_name,
                    "run": str((e.get("run") or {}).get("runId", "")),
                    "producer": producer,
                }
                up.contract = facets.get(_FACET)
    return up


def read(
    source: str | Path | Iterable[Mapping[str, Any]],
    *,
    api_key: str | Secret | None = None,
    timeout: float = 10.0,
) -> Events:
    """Read OpenLineage events: a JSON lines file (one event per line, as
    the file transport and `Lineage(path)` write them), a JSON file holding
    one event or a list, the events themselves, or the events a Marquez
    server (or another with Marquez's API) has received, from its URL.

    Args:
        source: The file, an `http://` or `https://` URL, or the events as
            dicts.
        api_key: With a URL, the bearer token, or a `sverify.io.Secret`
            naming it. Default: `OPENLINEAGE_API_KEY`.
        timeout: With a URL, seconds per request. Default 10.

    Returns:
        The `Events`; for a URL, the newest 10000 events, oldest first (a
        `LineageWarning` where more exist).
    """
    if isinstance(source, str) and source.startswith(("http://", "https://")):
        return _marquez_events(source, _api_key(api_key), timeout)
    if isinstance(source, str | Path):
        text = Path(source).read_text(encoding="utf-8")
        if text.lstrip().startswith(("[", "{")):
            # One JSON document: a list, or one event over any number of lines.
            try:
                whole = json.loads(text)
            except ValueError:
                whole = None  # JSON lines, read below
            if isinstance(whole, list):
                return Events(whole)
            if isinstance(whole, dict):
                return Events([whole])
        events = []
        # Lines end at `\n` only: a string may hold U+2028, which
        # `str.splitlines` also breaks at (#4354, T29).
        for line in text.split("\n"):
            if line.strip():
                events.append(json.loads(line))
        return Events(events)
    return Events(source)


def _api_key(api_key: str | Secret | None) -> str | None:
    key = api_key.value() if isinstance(api_key, Secret) else api_key
    return key or os.environ.get("OPENLINEAGE_API_KEY")


def _marquez_get(url: str, path: str, key: str | None, timeout: float) -> Any:
    req = urllib.request.Request(url.rstrip("/") + path)  # noqa: S310
    if key:
        refuse_cleartext(url, "the API key", "openlineage.read")
        req.add_header("Authorization", f"Bearer {key}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read())


def marquez(
    url: str,
    namespace: str,
    name: str,
    *,
    api_key: str | Secret | None = None,
    timeout: float = 10.0,
) -> Upstream:
    """A dataset as a Marquez server (or another server with Marquez's
    API) has it: its fields, its facets as of its current version, and the
    run that wrote that version.

    Args:
        url: The server, such as `http://localhost:5000`.
        namespace: The dataset's namespace.
        name: The dataset's name.
        api_key: The bearer token, or a `sverify.io.Secret` naming it.
            Default: `OPENLINEAGE_API_KEY`.
        timeout: Seconds per request. Default 10.

    Returns:
        An `Upstream`, verified on demand like one from events.
    """
    key = _api_key(api_key)

    def get(path: str) -> Any:
        return _marquez_get(url, path, key, timeout)

    q = urllib.parse.quote
    base = f"/api/v1/namespaces/{q(namespace, safe='')}/datasets/{q(name, safe='')}"
    data = get(base)
    facets = data.get("facets") or {}
    up = Upstream(namespace, name)
    up.fields = [
        {"name": f["name"], "type": f.get("type")} for f in data.get("fields") or []
    ] or list((facets.get("schema") or {}).get("fields") or [])
    up.version = (facets.get("version") or {}).get("datasetVersion")
    up.contract = facets.get(_FACET)
    try:
        versions = get(base + "/versions?limit=1").get("versions") or []
    except Exception:  # noqa: BLE001 - the producer is a courtesy
        versions = []
    if versions:
        run = versions[0].get("createdByRun") or {}
        job = run.get("jobVersion") or {}
        up.producer = {
            "job": f"{job.get('namespace')}/{job.get('name')}",
            "run": str(run.get("id", "")),
            "producer": str(facets.get(_FACET, {}).get("_producer", "")),
        }
    for a in (facets.get("dataQualityAssertions") or {}).get("assertions") or []:
        up._assertions.append(
            Assertion(
                str(a.get("assertion")),
                a.get("success") is True,
                a.get("column"),
                "",
                up.producer.get("job", ""),
            )
        )
    return up


#: The most events `read` takes from a Marquez server.
_MARQUEZ_CAP = 10_000


def _marquez_events(url: str, key: str | None, timeout: float) -> Events:
    """The newest events Marquez's `/api/v1/events/lineage` lists, oldest
    first as a file has them. It reads newest first, so a busy server's current
    runs come before its old ones; at the cap it warns."""
    events: list[Mapping[str, Any]] = []
    while len(events) < _MARQUEZ_CAP:
        path = f"/api/v1/events/lineage?sortDirection=desc&limit=100&offset={len(events)}"
        page = _marquez_get(url, path, key, timeout).get("events")
        if not page:
            break
        events += page
    else:
        warnings.warn(
            f"{url}: read its newest {_MARQUEZ_CAP} events and stopped; older runs are missing",
            LineageWarning,
            stacklevel=3,
        )
    return Events(events[::-1])
