"""Nodes: contracted transforms composed over sources, stored with `.write`
and kept up to date with `refresh`.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
public names (`Node`, `group`) are re-exported by `sverify`.

    orders = DeltaSource("s3://lake/orders")
    p = orders.pipe(paid).write(DeltaSink("s3://lake/paid"))
    r = p.pipe(revenue).write(DeltaSink("s3://lake/revenue"))
    r.refresh(engine="polars")

Piping a source or a node into a step (`Node.pipe`: a contracted transform,
`sverify.sql(query)` or a plain function) builds a node, as does calling a
contracted transform (`sverify.transform`) on it: `orders.pipe(paid)` is
`paid(orders)`. Its contract is checked then, on placeholder tables with the
sources' schemas: its postconditions are proved, and a precondition on
another node's result must follow from what that node guarantees
(`CompositionError`). Preconditions on sources are checked on the data when
the node is refreshed, and then on every batch.

A node's *stage* is what one incremental view (`sverify.incremental`)
maintains: the transforms from the node up to the sources or stored nodes it
reads, fused into one plan. Only `.write` ends a stage. The stored node's
table is then a source of the stages that read it, through its change feed,
and what they may assume about it is what its own stage proved: the
preconditions on that stage's sources were checked there, and the sink
records the guarantees with the table. `refresh` brings the stages a node
needs up to date, upstream first, each once per call, and writes every
stored node once; `group` does that for several nodes against the same
source versions.
"""

from __future__ import annotations

import contextlib
import copy
import functools
import json
import logging
import re
import warnings
import weakref
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa

from sverify import _engine_settings, _engines, _hooks, _quarantine, _stages, _store
from sverify._checker import need_profile
from sverify._cursor import UNRECORDED
from sverify._fired import fired_check
from sverify._meta import fresh
from sverify._quarantine import Held, Quarantined, QuarantineReport
from sverify._retention import (
    READ_BACK,
    READERS,
    SPLIT,
    UNCOMPARED,
    RetentionReport,
    SinkKept,
    before_retention,
    by_time_bucket,
    could_drop,
    may_have_dropped,
    may_have_expired,
    whole,
)
from sverify._scan import leafwise
from sverify._threads import alone
from sverify._unsupported import CheckFired, SverifyWarning, noting_lost
from sverify._weighted import arrow_of, negated, positive, rows_of, total, weighted
from sverify.conditions import (
    ROWS_SHOWN,
    ArrivesWithin,
    AuditError,
    Discharged,
    PreconditionError,
    TableCondition,
    label,
)
from sverify.contracts import _fused, _lookup, _register, audited
from sverify.engine import (
    RefusedAtRun,
    connect,
    ibis_schema,
    plain_schema,
    plan_json_over,
    read_tables,
    written_plan,
)
from sverify.incremental import (
    _UNCHECKABLE,
    BatchRefresh,
    IncrementalView,
    Pipeline,
    ResumeRefused,
    Stored,
    StoredRowsBreak,
    VersionedSource,
    _as_arrow,
    _checked_text,
    _files_gone,
    changes_of,
    fitted,
    forgets,
    joined_report,
    known_changes,
    plan_digest,
    put_back,
)
from sverify.io._credentials import CredentialUse
from sverify.io._credentials import uses as credential_uses
from sverify.observation import PLAN_BOUND, Lenses
from sverify.steps import Step, as_transform

if TYPE_CHECKING:
    import pandas
    import polars

    from sverify.contracts import ContractedTransform, Provenance
    from sverify.io._common import Contract, SinkWrite
    from sverify.io._sink import Sink
    from sverify.report import Condition, Report
    from sverify.routes import Evidence, Route, RouteKind

#: One INFO line per node and per commit of a refresh, for a job's task log.
_log = logging.getLogger("sverify")


class Node:
    """The result of a contracted transform over sources or other nodes.

        r = orders.pipe(paid).pipe(revenue)              # one fused plan
        r = orders.pipe(paid).write(sink).pipe(revenue)  # paid is stored, revenue reads it
        r.refresh(engine="polars")
        r.to_pandas()

    Built by piping a source (`sverify.io`) or a node into a step (`pipe`),
    or by calling a transform (`sverify.transform`) on it, which is the same:
    `orders.pipe(paid)` is `paid(orders)`. Its contract is checked then. `write(sink)`
    stores the node and returns the stored node, which downstream transforms
    read as a versioned source. `refresh` brings the node and every node it
    reads up to date; the results come from the last refresh, through
    `to_arrow`, `to_polars`, `to_pandas` and `table` (an Ibis table).

    The node keeps its state while the process runs; a stored node's table
    is its durable state, so a restarted job resumes from it.

    Attributes:
        name: The node's name: the transform's, or for a stored node the
            sink's `name`. It names the node in `Refresh` and `Status`, and
            a stored node's table in the plans that read it.

    Examples:
        Two contracted transforms over an in-memory source, first fused into
        one plan, then with the first one stored in a Delta table:

        ```python
        import tempfile

        import pyarrow as pa
        import sverify as sv
        from ibis import _
        from sverify.io import Changes, DeltaSink, StaticSource

        orders = StaticSource(
            pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}),
            name="orders",
        )

        @sv.transform(
            requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
            ensures=[_.amount > 10, _.amount < 1_000_000_000, sv.unique("id")],
        )
        def paid(orders):
            return orders.filter(orders.amount > 10)

        @sv.transform(
            requires={"t": [_.amount > 10, _.amount < 1_000_000_000]},
            ensures=[_.doubled > 20],
        )
        def doubled(t):
            return t.select(t.id, doubled=t.amount * 2)

        r = orders.pipe(paid).pipe(doubled)  # one fused plan, proved here
        r.refresh()  # computed on DuckDB
        r.to_arrow().to_pylist()  # [{'id': 1, 'doubled': 60}]

        lake = tempfile.mkdtemp()
        p = orders.pipe(paid).write(DeltaSink(f"{lake}/paid"))  # stored: a source
        r = p.pipe(doubled).write(DeltaSink(f"{lake}/doubled"))
        r.refresh()  # paid first, then doubled; each written once

        orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))
        r.refresh(engine="polars")  # updated from the changes alone
        r.to_arrow().to_pylist()  # [{'id': 3, 'doubled': 100}]
        r.to_polars(); r.to_pandas(); r.table  # the same rows, other forms
        ```
    """

    def __init__(self, name: str, expr: ir.Table, inputs: Sequence[Node]):
        self.name = name
        self._expr = expr
        self._inputs = list(inputs)
        self._stage: _Stage | None = None
        self._again: str | None = None
        """Why the stage was dropped, to start over (`_drop`)."""
        self._plan: tuple[ir.Table, str] | None = None
        """The plan of an expression (`_computes`)."""
        self._now: tuple[ir.Table, dict[str, ibis.Schema]] | None = None
        """What the last refresh computed, and the schema of each table it read, once one
        isn't the schema that the node was built over; None before that."""

    def __repr__(self) -> str:
        cols = ", ".join(f"{n}: {t}" for n, t in self.schema.items())
        return f"<{type(self).__name__.strip('_')} {self.name} ({cols})>"

    @property
    def schema(self) -> ibis.Schema:
        """The node's columns and their types, known when the node is built.
        A refresh updates them after a source's schema changed."""
        return (self._expr if self._now is None else self._now[0]).schema()

    @property
    def internal_plan(self) -> str:
        """The Substrait plan (JSON) of the node's stage, as Lean checked and
        wrote it: what every engine runs. It uses sverify's own extension
        URNs, so only sverify reads it (`sverify.engines.plan.to_sql`, `run`,
        `delta_plans`); `Report.to_substrait()` is the portable plan.
        Where every operator of it has a delta rule,
        `sverify.engines.plan.delta_plans(plan)` are the plans that maintain it
        from changes. For any other plan, such as one with an aggregate or a
        semi join, it raises `NotIncrementalError`: sverify maintains the node
        from a state per group or key, or recomputes it.

        The stage reads the sources and stored nodes upstream under their
        names, so a stored node's plan is that of the node it stores."""
        expr = self._computes()
        if self._plan is None or self._plan[0] is not expr:
            # The clock as a read of the context, as the verifier reads it (#4502 Z27).
            self._plan = expr, written_plan(plan_json_over({}, expr))
        return self._plan[1]

    def _digest(self, semantics: str) -> str:
        """The digest of `internal_plan` for a document about the node, made without opening
        a table. The node's sink records the same one, unless a source is partitioned by a
        column `file` (`known_changes`); `same_plan` accepts both."""
        plan, known = self.internal_plan, known_changes(self._query()._expr, ())
        return plan_digest(plan, changes_of(plan, known), semantics)

    @property
    def report(self) -> Report | None:
        """The `Report` of the contract that made the node's result: the
        last transform's proof over its inputs, where a contracted node
        upstream is a placeholder table under that transform's name, assumed
        to meet what it guarantees. None for a source, or a node of a
        transform without a contract."""
        return _proof(self)

    def to_substrait(
        self,
        format: Literal["json", "binary"] = "json",
        *,
        shims: Literal["apply", "annotate", "refuse"] = "apply",
    ) -> str | bytes:
        """The node's verified plan for any conforming Substrait consumer,
        with its contract as metadata: `Report.to_substrait` of `report`.

        The plan is the last transform's: it reads a contracted node
        upstream as a table under that transform's name, and the contract's
        `requires` on it are what that node guarantees. Export each node of a
        pipeline for the whole of it. `internal_plan` is the fused stage in
        sverify's internal form.

        Args:
            format: `"json"` (protobuf JSON, a string) or `"binary"` (the
                serialized `substrait.Plan`).
            shims: What to do at a spec gap the proof depends on (see
                `Report.to_substrait`).

        Returns:
            The plan, as protobuf JSON or bytes.

        Raises:
            sverify.errors.ExportError: The node has no contract (a source,
                or a plain function's node), its report is not proved, or
                the plan has no conforming Substrait form that keeps the
                proof.
        """
        from sverify.substrait_export import ExportError

        report = self.report
        if report is None:
            raise ExportError(
                f"node {self.name!r} has no contract to export: it is a source or the "
                "result of a transform without one; wrap the step in sv.transform"
            )
        return report.to_substrait(format, shims=shims)

    def to_sql(self, dialect: Any = None) -> str:
        """The node's stage as SQL, in `dialect`: what `refresh` runs for a
        full recompute, with the checks inside the query, and the meaning the
        proof gives it. Windows of a `deterministic` report need no
        row-order tiebreak (`Report.to_sql`).

        The SQL reads the sources and stored nodes upstream by their names
        (`internal_plan`). A node whose contract is not proved is refused, as
        `refresh` refuses it; a node without a contract (a source, or a
        plain function's result) has no proof to check. The SQL starts with a
        comment for each threshold on a sum of doubles and each assumption
        (`Report.assumed`) that a refresh checks on the data, whichever step of
        the stage has it, as in `Report.to_sql`.

        Args:
            dialect: `"duckdb"`, `"snowflake"` or `"spark"`, or a `Dialect`
                (`sverify.sql.dialect_of`). Default: the default engine's
                (DuckDB's where it is installed).

        Returns:
            One SQL query.

        Raises:
            ValueError: `dialect` is unknown.
            sverify.errors.UnverifiedRunError: The node's contract is not
                proved.
            sverify.errors.RouteError: No route takes the plan to the
                dialect's engine.
            sverify.errors.UnsupportedError: The dialect cannot express the plan.

        Examples:
            ```python
            node = orders.pipe(paid)
            print(node.to_sql("snowflake"))
            ```
        """
        from sverify.engine import write_sql

        report = self.report
        if report is None:
            return write_sql(self.internal_plan, dialect)
        # The last transform's report takes the doubles an earlier step computes for exact
        # ones, so the thresholds on them are the whole stage's to name, as a refresh checks
        # them (`IncrementalView._margins`).
        checks = report._margin_checks
        # A step's report assumes what its own query needs, and nothing of the steps before it.
        tables = read_tables(json.loads(self.internal_plan))

        def called(t: str, p: Provenance) -> str:
            name = p.inputs.get(t, t)
            return name if name in tables else f"{name}, which this query computes"

        assumed = [
            a for p in _chain(self) for a in p.report._assumptions(functools.partial(called, p=p))
        ]
        expr = self._query()._expr
        if (prov := _lookup(expr.op())) is not None and prov.doubles_before:
            checks = joined_report(expr, prov.external, report.semantics)._margin_checks
        # As the report writes its own plan (#4501).
        return report._written(
            self.internal_plan, dialect, stated=False, checks=checks, assumed=assumed
        )

    def pipe(self, step: Step, /, **inputs: Any) -> Node:
        """Apply `step` to this node, left to right: `orders.pipe(paid)` is
        `paid(orders)`, and a job reads in the order its data flows.

        The chained node fills the step's first table parameter, and the
        step's other inputs come by keyword. The contract is checked as when
        the transform is called: `orders.pipe(paid)` builds the same node,
        and the same plan, as `paid(orders)`.

        Args:
            step: What to apply: a contracted transform (`sverify.transform`);
                a SQL step, `sverify.sql(query)`, whose inputs are the tables
                the query reads; or a plain function from Ibis tables to an
                Ibis table, which is a transform with no contract.
            **inputs: The step's other inputs, by parameter name: sources,
                nodes, or plain values. For a SQL step, the keywords are
                table names in the query, and the chained node is the one
                table left over.

        Returns:
            The node `step` builds.

        Raises:
            TypeError: `step` is not a step, or an input is missing, given
                twice (as the chained node and by keyword) or unknown; the
                message names the step's parameters. For a SQL step, a table
                of the query has no input, the chained node is left unused,
                or `name` (the step's `as_`) is not the table left over.
            sverify.errors.CompositionError: A precondition on another
                node's result does not follow from what that node guarantees.
            sverify.errors.VerificationError: A postcondition could not be
                proved.

        Examples:
            With `orders`, `paid` and `doubled` from the `Node` example, and
            a lookup table of customers:

            ```python
            customers = StaticSource(
                pa.table({"customer": ["ada", "cy"], "region": ["eu", "us"]}),
                name="customers",
            )

            r = orders.pipe(paid).pipe(doubled)  # the same node as doubled(paid(orders))
            regional = orders.pipe(paid).pipe(  # SQL, with the chained node as orders
                sv.sql(
                    "SELECT o.id, c.region FROM orders o "
                    "JOIN customers c ON o.customer = c.customer"
                ),
                customers=customers,
            )
            big = orders.pipe(lambda t: t.filter(t.amount > 20))  # no contract
            sv.group(r, regional, big).refresh()
            regional.to_arrow().to_pylist()  # [{'id': 3, 'region': 'us'}]
            ```
        """
        transform = as_transform(step)
        args, kwargs = transform._pipe_args(self, inputs)
        return derive(transform, args, kwargs)

    def write(self, sink: Sink, *, quarantine: Sink | Literal[False] | None = None) -> Node:
        """Store this node in `sink` (`sverify.io.DeltaSink`, `IcebergSink`),
        as a cache in the middle of a job or as its output. Each refresh
        writes it once, upstream first, exactly once per state. Returns the
        stored node, which transforms read as a versioned source.

        Nothing is written until a refresh. Downstream transforms may assume
        about the stored node what this node's stage proved: the
        preconditions on its sources are checked there, not again by the
        stages that read it. Without a `write`, transforms fuse into one plan
        and the intermediate rows are never stored.

        Args:
            sink: Where to store the node, such as `DeltaSink(uri)` or
                `IcebergSink(catalog, identifier)`. A sink stores one node.
            quarantine: Where the rows this node's stage sets aside go
                (`on_violation="quarantine"`): a `DeltaSink` or
                `IcebergSink` whose table holds them, False for no
                quarantine table (`Node.quarantined` still returns them), or
                None (the default): a
                table next to the sink's, its URI or identifier with
                `_quarantine` appended. Written only when a precondition
                sets rows aside. A table there that sverify didn't write
                for this node is never replaced: the refresh raises
                `ValueError`.

        Returns:
            The stored node, named by the sink's `name`. Refreshing it (or
            any node that reads it) writes the sink.

        Raises:
            ValueError: `sink` already stores a node.

        Examples:
            With `orders`, `paid` and `doubled` from the `Node` example, in
            a new directory:

            ```python
            lake = tempfile.mkdtemp()
            p = orders.pipe(paid).write(DeltaSink(f"{lake}/paid"))
            r = p.pipe(doubled).write(DeltaSink(f"{lake}/doubled"))
            [w.mode for w in r.refresh().writes]  # ['created', 'created']
            ```
        """
        return _Stored(self, sink, quarantine)

    def refresh(
        self,
        *,
        engine: Any = None,
        audit: bool = False,
        route: RouteKind | Literal["auto"] = "auto",
        unverified: bool = False,
        reproducible: Lenses | None = None,
        lineage: Any = None,
    ) -> Refresh:
        """Bring this node and every node it reads up to date, and write the
        stored ones. `engine` runs the plans: `"duckdb"` (in memory, the
        default), `"polars"`, `"spark"` or a Spark session. With
        `audit`, every batch is compared with recomputation before it is
        applied (`AuditError`).

        A stored node's sink commits each state once, by its epoch, so a
        rerun must reproduce its rows up to the sink's `reproducible` (by
        default rows and list elements as multisets, one zero and one NaN,
        doubles within the plan's bound and other values exact,
        `sverify.observation.PLAN_BOUND`): a node whose result is
        not determined up to row order, or whose engine varies between runs
        more than that, is refused before anything runs.
        Each node with a contract is refused unless its report is proved,
        or `unverified=True` (`Report.run`), or its transform says
        `on_unproved="warn"`; its proof is taken to `engine`
        by a route (`sverify.routes.choose`), or the refresh is
        refused. `StageRefresh.route` records it. A node fused into a later
        stage, one that is not written, is held to the same rule: storing it
        or not changes no refusal. Where that stage is stored, a rerun must
        reproduce the fused node's values exactly, as the stage's proof reads
        them as one fixed table; writing the node to a sink of its own fixes
        them.

        Each node is refreshed once per call, upstream first, against each
        source's latest version when the call starts, and every stored node
        is written once. The first refresh computes a node in full, or
        resumes a stored node from its table; later ones apply the changes to
        the sources with the delta plans Lean derives, or recompute and diff
        a node that has none (`status` says which).

        Threads may refresh nodes at the same time. Refreshes that share a node, or a
        source that keeps its last read (`sverify.io.Source`), wait for each other.
        A source's own function may call `refresh()` too, but gets a
        `ConcurrentWriteError` while another thread refreshes one of the same nodes or
        sources: refresh the inner node before or after the outer one.

        Args:
            engine: What runs the plans: `"duckdb"`, `"polars"`, `"spark"`
                or a Spark session. It may differ
                from one refresh to the next. Default None: the engine
                `SVERIFY_ENGINE` names, or else the only one installed (as
                `Report.run`'s None is its connection's).
            audit: Whether to compare every batch with recomputation before
                applying it. A restarted job's first audited refresh also
                compares the rows its sink stored, except those in final
                time buckets, and says so. Default False.
            route: `"auto"` (the default) chooses a route for each node
                with a contract; `"native"`, `"translated"` or `"transfer"`
                takes that one or refuses.
            unverified: Refresh nodes whose contract is not proved anyway;
                their route is `"unverified"`, with what was not proved, and
                an `UnverifiedRunWarning` says so. Default False: such a
                node refuses the refresh, unless its transform says
                `on_unproved="warn"`.
            reproducible: What a rerun must reproduce for every node
                (`sv.equivalent(...)`), beside each sink's own: a stored
                node meets both, and the refusal names the one it misses.
                Default None: a stored node needs its sink's, another node
                nothing.
            lineage: Where to send OpenLineage run events, one run per node
                (`sverify.openlineage.Lineage`): a `Lineage`, or what
                `Lineage(...)` takes (a file, `"console"`, a URL), or True
                for the OpenLineage client's own configuration. Default
                None: no events, and no connection.

        Returns:
            A `Refresh`: what was done to each node, upstream first.
            `print` it for the full report, or log `summary()` for one line
            per node.

        Raises:
            sverify.errors.PreconditionError: A precondition on a source does
                not hold on its rows (checked in full on the first refresh,
                then on each batch).
            sverify.errors.SchemaError: A source's schema changed in a way the
                contract, proved against the old schema, cannot follow.
            sverify.errors.AuditError: With `audit`, a batch disagrees with
                recomputation; nothing was applied.
            sverify.errors.UnverifiedRunError: A node's contract is not
                proved (a `VerificationError` and a `RouteError`); nothing
                was refreshed.
            sverify.errors.RouteError: A stored node's result is not
                determined up to row order, or no route takes a node's proof
                to `engine`; nothing was refreshed.
            sverify.errors.ConcurrentWriteError: Another writer committed
                to a sink during this refresh, at both of its tries, or
                another plan's state; the node's state moved on and
                the sink kept the other writer's rows. The next refresh
                replaces them with the node's state, or skips if the sink
                holds it already.
                Also where another job, at both tries, brought a stored node
                to other versions of a source than another node here reads:
                no node that reads it was written.
            sverify.errors.PostconditionError: Rows the node would write
                break a constraint the sink's table promises; nothing was
                committed.
            ValueError: A sink's table is out of step with the node, such as
                a delete of a row the table does not hold; nothing was
                committed.

        Examples:
            With `r` from the `Node` example:

            ```python
            result = r.refresh(engine="polars")
            print(result)  # one entry per node, upstream first
            r.to_arrow().to_pylist()  # [{'id': 3, 'doubled': 100}]
            ```
        """

        return group(self).refresh(
            engine=engine,
            audit=audit,
            route=route,
            unverified=unverified,
            reproducible=reproducible,
            lineage=lineage,
        )

    def status(self) -> Status:
        """Where the node stands: the source versions of its state, where it
        is stored, and whether it is recomputed rather than maintained.

        Returns:
            A `Status` with one `NodeStatus`, for this node.
        """
        return group(self).status()

    def _view(self) -> IncrementalView:
        if self._stage is None:
            raise RuntimeError(f"{self.name} has no state yet: call refresh() first")
        if self._stage.pipe.torn:
            raise RuntimeError(f"{self.name}: the last refresh stopped part-way: call it again")
        return self._stage.view

    @property
    def table(self) -> ir.Table:
        """The node's state as an Ibis table, to query further.

        Its integer columns have the types of the node's report. A float column has the
        type that the engine holds: a `FLOAT` is a `float64` here on Polars and Spark, and a
        `float32` in `to_arrow`.

        Raises:
            RuntimeError: The node has not been refreshed yet.
        """
        view = self._view()
        engine = view.con.schema(view.name)
        # Stated, not cast: a proof over the table would have to see through a cast, and a
        # run checks that the values are in the stated range (D46, ruling 660 D).
        types = ibis_schema(pa.schema(_retyped(view, engine, floats=False)))
        if not types:
            return view.table
        op = view.table.op()
        assert isinstance(op, ops.DatabaseTable)
        stated = op.copy(schema=ibis.schema({**op.schema, **types}))
        # Another table to `provenance`, which goes by identity: without the node's contract it
        # would be read as the engine's own table, replaced by one of other types.
        if (contract := _lookup(op)) is not None:
            _register(stated, contract)
        return stated.to_expr()

    @property
    def versions(self) -> dict[str, int]:
        """The version of every source the node's state reflects, by name,
        such as `{"paid": 3}`. A stage reads the sources and stored nodes
        directly upstream, so these are their versions.

        Raises:
            RuntimeError: The node has not been refreshed yet.
        """
        return self._view().versions

    def to_arrow(self) -> pa.Table:
        """The node's state as an Arrow table.

        An integer or float column has the type that the node's report gives, on every
        engine, as in a table that the node's sink creates. A table that was there before
        keeps its columns' types, which can be wider.

        Returns:
            The node's rows as of the last refresh.

        Raises:
            RuntimeError: The node has not been refreshed yet.
            ValueError: The engine gave a value that the report's type doesn't hold.
        """
        view = self._view()
        rows = view.con._arrow[view.name]
        for f in _retyped(view, rows.schema):
            i, was = rows.schema.get_field_index(f.name), rows.schema.field(f.name).type
            try:
                column = fitted(rows.select([i]), pa.schema([f]))
            except ValueError as e:  # Arrow's own too
                raise ValueError(
                    f"{self.name}: column {f.name!r} is {f.type} in the node's report, and the "
                    f"engine gave a value as {was} that doesn't fit ({_first_line(e)})"
                ) from e
            rows = rows.set_column(i, f, column.column(0))
        return rows

    def quarantined(self, source: str | None = None) -> pa.Table:
        """The rows of the node's sources set aside by `on_violation=
        "quarantine"`, as of the last refresh: each copy once, with
        the source's columns and `_conditions` (the labels of the
        preconditions it breaks), `_reason` and `_source_version` (the
        version that set it aside).

        Args:
            source: The source whose rows to return. Default None: the only
                source with rows set aside, or an empty table.

        Raises:
            RuntimeError: The node has not been refreshed yet.
            ValueError: `source` is None and several sources have rows set
                aside.
        """
        held = self._view().pipeline.quarantined
        if source is None:
            names = [t for t, q in held.items() if q.entries]
            if len(names) > 1:
                raise ValueError(f"rows of {names} are set aside: name the source")
            source = names[0] if names else None
        if source is None:
            return pa.table({})
        q = held.get(source)
        if q is None:
            schema = self._view().con.schema(source)
            q = Quarantined(schema)
        return q.table()

    def to_polars(self) -> polars.DataFrame:
        """The node's state as a Polars DataFrame (needs `polars`).

        Returns:
            The node's rows as of the last refresh.

        Raises:
            RuntimeError: The node has not been refreshed yet.
            ValueError: The engine gave a value that the report's type doesn't hold.
        """
        import polars as pl

        out = pl.from_arrow(self.to_arrow())
        assert isinstance(out, pl.DataFrame)
        return out

    def to_pandas(self) -> pandas.DataFrame:
        """The node's state as a pandas DataFrame (needs `pandas`).

        Returns:
            The node's rows as of the last refresh.

        Raises:
            RuntimeError: The node has not been refreshed yet.
            ValueError: The engine gave a value that the report's type doesn't hold.
        """
        return self.to_arrow().to_pandas()

    # -- the node's stage ---------------------------------------------------

    def _query(self) -> Node:
        """The node whose expression this node's stage computes."""
        return self

    def _computes(self) -> ir.Table:
        """The expression this node's stage computes: over the schemas that the
        node was built over, or that the last refresh read (#5932)."""
        return self._query()._expr if self._now is None else self._now[0]

    def _reads(self, leaf: Node) -> ibis.Schema:
        """The schema this node's stage reads `leaf` with."""
        return leaf._expr.schema() if self._now is None else self._now[1][leaf.name]

    def _follow(self, stage: _Stage, leaves: Sequence[Node]) -> None:
        """Take over the schemas that `stage` read, once one has other columns or
        types than the node was built over."""

        def types(schema: ibis.Schema) -> dict[str, Any]:
            return {c: t.copy(nullable=True) for c, t in schema.items()}

        read = {n.name: ibis_schema(stage.pipe.con.schema(n.name)) for n in leaves}
        if self._now is None and all(
            types(read[n.name]) == types(n._expr.schema()) for n in leaves
        ):
            return
        query = stage.view.query
        assert not isinstance(query, str)
        self._now = query, read

    def _leaves(self) -> list[Node]:
        """The sources and stored nodes this node's stage reads."""
        out: list[Node] = []

        def walk(n: Node) -> None:
            if isinstance(n, _Source | _Stored):
                if not any(n is o for o in out):
                    out.append(n)
                return
            for i in n._inputs:
                walk(i)

        walk(self._query())
        return out

    def _stage_credentials(self) -> list[CredentialUse]:
        """The credentials this node's own stage uses: its sources' and the
        stored nodes' it reads, and its sink's."""
        out: list[CredentialUse] = []
        for leaf in self._leaves():
            if isinstance(leaf, _Source):
                out += credential_uses(leaf.source, "read")
            elif isinstance(leaf, _Stored):
                out += credential_uses(leaf.sink, "read")
        if isinstance(self, _Stored):
            out += credential_uses(self.sink, "write")
            if self.quarantine_table is not None and self._may_quarantine():
                out += credential_uses(self.quarantine_table, "write")
        return out

    def _may_quarantine(self) -> bool:
        """Whether a precondition of this node's stage sets rows aside
        (`on_violation="quarantine"`, the transform's or its source's), so
        that a refresh may write the quarantine table (#1997); True where the
        contract cannot be read."""
        from sverify.contracts import view_contract

        sources = {
            leaf.name: getattr(leaf.source, "on_violation", None)
            for leaf in self._leaves()
            if isinstance(leaf, _Source)
        }
        try:
            vc = view_contract(self._query()._expr)
        except Exception:  # noqa: BLE001 - listed, as a refresh may write it
            return True
        for t, conds in vc.requires.items():
            for c in conds:
                stated = vc.policies.get(t, {}).get(label(c), {None})
                if _quarantine.resolve(stated, sources.get(t)) == "quarantine":
                    return True
        return False

    def credentials(self) -> list[CredentialUse]:
        """The credentials a refresh of this node uses, by name, never a
        value: for each table it reads or writes, which credential, for
        reading or writing, and whether the table lies inside what the
        credential may touch where that is known (`Storage(reads=,
        writes=)`). Upstream stored nodes' stages first.

        Returns:
            One `sverify.io.CredentialUse` per table and credential.

        Examples:
            ```python
            for use in node.credentials():
                print(use)   # reads orders (s3://lake/orders) with lake
            ```
        """
        order: list[Node] = []

        def visit(n: Node) -> None:
            if any(n is o for o in order):
                return
            for leaf in n._leaves():
                if isinstance(leaf, _Stored):
                    visit(leaf)
            order.append(n)

        visit(self)
        out: list[CredentialUse] = []
        for n in order:
            out += [u for u in n._stage_credentials() if u not in out]
        return out

    def _refresh(
        self, pins: dict[int, int], engine: Any, audit: bool, route: Route | None = None
    ) -> StageRefresh:
        leaves = self._leaves()
        for leaf in leaves:
            if isinstance(leaf, _Stored) and id(leaf) not in pins:
                # Its stage was refreshed earlier in this call.
                pins[id(leaf)] = leaf._version_to_read(beside_sources=False)
        versions = {leaf.name: pins[id(leaf)] for leaf in leaves}
        sink = self.sink if isinstance(self, _Stored) else None
        target = self.quarantine_table if isinstance(self, _Stored) else None
        out = StageRefresh(
            self.name, None, route=route, status=_status(self, route), transform=_made_by(self)
        )
        out.credentials = self._stage_credentials()
        if self._stage is not None and self._stage.read != (now := _views_read(leaves)):
            # A stored node it reads started over from its sink during the job.
            above = _unproved_above(self, leaves)
            was = self._stage.above
            if [(t, *map(label, cs)) for t, (cs, _) in above.items()] != [
                (t, *map(label, cs)) for t, (cs, _) in was.items()
            ]:
                _drop(self, "a stored node it reads started again")
            else:
                self._stage.read = now
        first = self._stage is None
        before = {} if self._stage is None else dict(self._stage.view.versions)
        start = functools.partial(self._start, out, leaves, versions, engine, sink, target, audit)
        try:
            if self._stage is None:
                start()
                assert self._stage is not None
            else:
                self._stage.use(engine)
            if self._stage.first is not None:
                out.report, self._stage.first = self._stage.first, None
            elif not first or self._stage.view.versions != versions:
                view = self._stage.view
                compares = bool(view._lost_from or view._by_row_from)
                try:
                    out.report = self._stage.refresh(versions, audit)
                except Exception as e:
                    # It resumed, and only now reads the recorded version.
                    pipe = self._stage.pipe
                    if sink is None or not compares or not _lost_version(e, pipe, leaves, sink):
                        raise
                    start(gone=e)
            view = self._stage.view
            self._follow(self._stage, leaves)
            lines = [out.started]
            if not first or (out.started or "").startswith("resumed"):
                for name, src in self._stage.pipe.sources.items():
                    if (line := getattr(src, "_gone_line", None)) is not None:
                        lines.append(line(before.get(name), versions[name]))
            lines.append(view.differs)
            out.started = "; ".join(s for s in lines if s) or None
            view.differs = None
        except Held as h:
            out.held, out.held_error = _held_text(h, self._stage), h.error
            if self._stage is None:
                return out
        except Exception as e:
            if (check := fired_check(e)) is None:
                raise
            # A run-time check fired: the node holds, as for a failed condition
            # (ruling 258). The next refresh starts over from the sink's state. A sink
            # that alone may hold rows gives none, so there the stage goes on: it
            # is at the versions before the run, or torn (`_drop_torn`).
            broken = next((c.broken for c in (e, e.__cause__) if isinstance(c, CheckFired)), "")
            out.held = _fired_text(check, self._stage, broken)
            out.held_error = e
            if not (isinstance(self, _Stored) and _only_copy(self)):
                self._stage = None
            return out
        stage = self._stage
        stage.owed |= out.held is None
        if out.report is not None:
            out.quarantine += out.report.quarantine
        held = stage.pipe.quarantined
        out.quarantined = sum(q.total for q in held.values())
        asides = target is not None and bool(held or stage.pipe.seed)
        if target is not None and asides:
            # Without a rule that sets rows aside, those of an earlier one leave the table.
            out.quarantine_table = target.location if held else None
            for q in out.quarantine:
                q.table = target.location
        if not stage.owed:
            return out  # held: only what an earlier refresh failed to write is written (#5926)
        if target is not None and asides:
            _write_quarantine(self, stage, target, stage.pipe.aside_since_sink())
        if sink is not None:
            out.write = sink._commit()
            _log.info("%s: committed %s", self.name, _write_text(out.write))
        stage.pipe.aside_stored()
        if target is not None and stage.aside_held is not None:
            _write_quarantine(self, stage, target, held)
        # Durable now: a rebuild starts from these versions, so the sources
        # can drop the changes before them (`Pipeline.release`).
        stage.pipe.release()
        # After the write: a sink keeps the buckets the state drops.
        out.retention = self._stage.pipe.retire()
        stage.owed = False
        return out

    def _start(
        self,
        out: StageRefresh,
        leaves: Sequence[Node],
        versions: dict[str, int],
        engine: Any,
        sink: Sink | None,
        target: Sink | None,
        audit: bool,
        gone: Exception | None = None,
    ) -> None:
        """Build the node's stage (`_Stage.build`), and say in `out` how."""
        with audited(audit):
            stage = _Stage.build(self, leaves, versions, engine, sink, target, audit, gone)
        self._stage = stage
        stage.restarts = _restarts(leaves)
        for src in stage.pipe.sources.values():
            if hasattr(src, "_resumed"):
                src._resumed(self)
        out.started = "; ".join(
            [
                stage.view.resumed or "computed",
                *(
                    f"{', '.join(map(label, cs))} on {t}: checked on its stored rows and on each "
                    f"batch. It was proved from {needs}, {_UNCHECKABLE}"
                    for t, (cs, needs) in stage.above.items()
                ),
            ]
        )
        if self._again is not None:
            out.started += f"; started over, as {self._again}"
            self._again = None
        out.record_changes = {f: list(v) for f, v in stage.view.record_changes.items()}
        out.preconditions = list(stage.pipe.preconditions)
        out.postconditions = list(stage.view.postconditions)
        out.quarantine = list(stage.pipe.quarantine)


def _retyped(view: IncrementalView, engine: pa.Schema, floats: bool = True) -> list[pa.Field]:
    """The columns of a node's state, of the schema `engine`, that its report gives another
    type, with that type: the one that a new sink stores (`sink_types`, ruling 660 C).
    Without `floats`, a float in it keeps the engine's type."""
    from sverify.io._sink import reported, sink_types

    def pick(was: pa.DataType, given: pa.DataType) -> pa.DataType:
        return given if floats or pa.types.is_integer(given) else was

    given = sink_types(None, engine, reported(view))
    both = zip(given, engine, strict=True)
    fields = [(f.with_type(leafwise(pick, e.type, f.type)), e) for f, e in both]
    return [f for f, e in fields if f.type != e.type]


class _Source(Node):
    """A source as a node: the leaf of a stage."""

    def __init__(self, source: VersionedSource):
        schema = ibis_schema(plain_schema(source.schema()))
        super().__init__(source.name, ibis.table(schema, name=source.name), [])
        self.source = source


class _Derived(Node):
    """A contracted transform's result."""

    def __init__(self, transform: ContractedTransform, expr: ir.Table, inputs: Sequence[Node]):
        super().__init__(transform.name, expr, inputs)
        self.transform = transform


def _of_history(prov: Provenance, sink: Sink) -> dict[str, list[Condition]]:
    """What a stage reading `sink` may assume of the tables its node read.
    A sink that keeps the final buckets its node drops holds rows the
    sources may have expired since, so a precondition about a whole table
    (`max_rows`, `unique`) need not hold of the rows it keeps, and a stage
    reading it proves nothing from one (ruling 468, U6). That is so of
    every table the proof assumed something of, a contracted input's
    placeholder too. A node can drop buckets only where a base table's
    precondition is `arrives_within`, which `external` holds however deep
    it is stated. A row-wise precondition held of every row when it
    arrived."""
    assumptions = prov.assumptions
    if not getattr(sink, "keeps_retired", False) or not any(
        isinstance(c, ArrivesWithin) for cs in prov.external.values() for c in cs
    ):
        return assumptions
    return {
        t: [c for c in cs if not isinstance(c, TableCondition) or isinstance(c, ArrivesWithin)]
        for t, cs in assumptions.items()
    }


class _Stored(Node):
    """A node stored in a sink; downstream, a source whose contract is what
    the stored node's stage proved."""

    def __init__(self, upstream: Node, sink: Sink, quarantine: Sink | Literal[False] | None = None):
        if getattr(sink, "_node", None) is not None:
            raise ValueError(f"sink {sink.name!r} already stores a node")
        expr = ibis.table(upstream.schema, name=sink.name)
        prov = _lookup(upstream._expr.op())
        if prov is not None:
            # Its sources' preconditions, and its runtime-checked
            # postconditions, are checked by its own stage, not by the
            # stages reading it.
            _register(
                expr.op(),
                replace(
                    prov,
                    assumptions=_of_history(prov, sink),
                    external={},
                    checked=[],
                    policies={},
                ),
            )
        super().__init__(sink.name, expr, [upstream])
        sink._node = self  # type: ignore[attr-defined]
        self.upstream, self.sink = upstream, sink
        self._reader: VersionedSource = sink._source()
        self._wrote: SinkWrite | None = None
        """What its last refresh wrote or found; None where it was held."""
        if quarantine is True:
            raise TypeError(
                "quarantine= takes a sink, None (a table next to the sink's) or False "
                "(no quarantine table)"
            )
        self._quarantine_beside = quarantine is None
        if quarantine is None:
            default = getattr(sink, "_quarantine_default", None)
            quarantine = default() if default is not None else None
        self.quarantine_table: Sink | None = (
            quarantine if not isinstance(quarantine, bool) else None
        )
        """Where the rows the stage sets aside are written, if anywhere."""
        aside = self.quarantine_table
        if (
            aside is not None
            and aside.location == sink.location
            and getattr(aside, "catalog", None) is getattr(sink, "catalog", None)
        ):
            raise ValueError(f"quarantine= and the sink are one table, {sink.location}")

    def _query(self) -> Node:
        return self.upstream

    def _version_to_read(self, *, beside_sources: bool) -> int:
        """The version of the table that a node reads after this one's refresh."""
        if self._wrote is None:
            return self._reader.latest()
        return self.sink._version_to_read(self._reader, self._wrote.contract, beside_sources)


def _set_aside(
    node: Node,
    sink: Sink,
    leaves: Sequence[Node],
    record: Stored | Contract,
    versions: Mapping[str, int],
) -> str | None:
    """Why the state `sink` recorded is of other tables than the sources of `node`
    are now, so that nothing resumes from it or is compared at its versions;
    None where it may be. A record doesn't name a table that the transform took
    and its query didn't read, so only one that the query reads now may not be
    missing (#6227)."""
    reads = set(node._query()._expr.op().find(lambda op: True))
    read = {leaf.name for leaf in leaves if leaf._expr.op() in reads}
    if not read <= set(record.sources) <= set(versions):
        return f"it was stored from {', '.join(sorted(record.sources))}"
    for t, was in record.sources.items():
        if was > (n := versions[t]):
            return f"it was stored from {t}@v{was}, and {t} is at v{n}"
    return _recreated(sink, leaves, record)


def _renumbered(sink: Sink, leaves: Sequence[Node], stored: Stored) -> Stored:
    """`stored` under the numbers its sources have now: two nodes of one job,
    refreshed apart, can record one read of a source under two versions
    (#5384, ruling 534)."""
    if (record := sink._record()) is None:
        return stored
    numbers = dict(stored.sources)
    for leaf in leaves:
        restored = getattr(getattr(leaf, "source", None), "_restored_as", None)
        if restored is None or leaf.name not in numbers:
            continue
        if (n := restored(record.cursors.get(leaf.name, UNRECORDED))) is not None:
            numbers[leaf.name] = n
    return replace(stored, sources=numbers)


def _at_record(
    node: Node,
    leaves: Sequence[Node],
    engine: Any,
    sink: Sink,
    stored: Stored,
    target: Sink | None,
    versions: Mapping[str, int],
) -> tuple[_Stage, list[Node]] | None:
    """The stage of `node` resumed from what `sink` recorded, with each source at
    the record's state, as if the node had a source object of its own, and its
    leaves. One that the record doesn't name stays at its version of `versions`.
    None where it can't: a source can't be restored there, a table no longer has
    the version, or the plan leaves a value open. Where what the node computes
    changed, it is computed there."""
    from sverify.io._source import Source

    if (record := sink._record()) is None:
        return None
    own: list[Node] = []
    for leaf in leaves:
        src = leaf.source if isinstance(leaf, _Source) else None
        if isinstance(src, Source) and leaf.name in stored.sources:
            # The node's sources are read on by others: a copy goes back.
            name = leaf.name
            cursor = record.cursors.get(name, UNRECORDED)
            at = src._at(stored.sources[name], cursor, record.digests.get(name))
            if at is None:
                return None
            leaf = copy.copy(leaf)
            leaf.source = at  # type: ignore[attr-defined]
        own.append(leaf)
    with _reading_the_record(node, own, stored):
        at_record = {**versions, **stored.sources}
        stage = _Stage._load(node, own, at_record, engine, stored, target=target)
        view = stage.view
        if view.computed_for is not None:
            return stage, own
        if (view.resumed or "").startswith("resumed") and view._incomparable() is None:
            return stage, own
    return None


class _VersionGone(Exception):
    """A table no longer gives the version that a sink recorded."""


@contextlib.contextmanager
def _reading_the_record(node: Node, own: Sequence[Node], stored: Stored) -> Iterator[None]:
    """Work on what `node` stored and its sources up to the recorded cursor. A
    table without the recorded version ends the block with nothing. Any other
    failure, such as the engine out of memory, goes to the user: going on would
    write over the rows that this is to compare. An error about the data, also
    the new data of a first batch, says all there is to say."""
    from sverify.report import PostconditionError

    try:
        yield
    except (SinkKept, Held, AuditError, PreconditionError, PostconditionError):
        raise
    except Exception as e:
        if _version_gone(own, stored):
            raise _VersionGone from e
        if fired_check(e) is not None:
            raise  # the data breaks a condition, whichever way it is read
        e.add_note(
            f"sverify was reading the rows {node.name} stored at {stored.location} with its "
            "sources up to the recorded cursor, to go on from there after a restart. Nothing "
            "was written. A source object of its own for this node avoids that, and refreshing "
            "the job's nodes together (sv.group) does from now on"
        )
        raise


class _AtRecord(NamedTuple):
    """How a sink's stored rows compare with the view at the sink's own record."""

    rows: pa.Table
    """The rows by which they differ (`IncrementalView._difference`). Where what the
    node computes changed, only the stored ones that the view lacks, as the change
    may add others."""
    changed: str | None
    """What changed of what the node computes, if anything did."""
    put_back: str
    """What the message adds where files that a source read are gone."""
    lacks: str
    """The rows of the sources there that the job's read lacks. The view agrees
    with them, and computed from the job's read it would lose them (#5605)."""


def _differing_at_record(
    node: Node,
    leaves: Sequence[Node],
    engine: Any,
    sink: Sink,
    stored: Stored,
    target: Sink | None,
    versions: Mapping[str, int],
) -> _AtRecord | None:
    """The state that `sink` recorded, compared with the view of `node` on the
    record's state of each source. None where it can't be (`_at_record`). Raises
    `SinkKept` where the two agree and later rows may need files that are gone."""
    from sverify.io._source import Source

    try:
        if (at := _at_record(node, leaves, engine, sink, stored, target, versions)) is None:
            return None
        stage, own = at
        with _reading_the_record(node, own, stored):
            if stage.view.computed_for is not None:
                if (missing := stage.view._missing(stored.table)) is None:
                    return None
                rows = negated(weighted(missing, 1))
            else:
                rows = stage.view._all_differing()  # maybe the first to read a table's files
            lacks = []
            for a, b in zip(own, leaves, strict=True):
                at_record, read = (getattr(leaf, "source", None) for leaf in (a, b))
                if a is not b and isinstance(at_record, Source) and isinstance(read, Source):
                    lacks.append(at_record._lacked_by(read))
            changed = stage.view.computed_for
            put = put_back(stage.pipe.sources.values()) if rows.num_rows else ""
    except _VersionGone:
        return None
    if not rows.num_rows:
        own_source = "give this node a source object of its own, or "
        stage.view._refuse_recompute("" if changed else own_source)
    return _AtRecord(rows, changed, put, "; ".join(filter(None, lacks)))


def _caught_up(
    node: Node,
    leaves: Sequence[Node],
    versions: dict[str, int],
    engine: Any,
    sink: Sink,
    stored: Stored,
    target: Sink | None,
    audit: bool,
) -> _Stage | str:
    """The stage of `node` resumed from its own record and brought to `versions`,
    or why it can't be: the job's source is at another node's read (#5358,
    ruling 538). It starts on copies of its sources at the record. Its first
    batch is the difference to what the job has read, and from then on it reads
    the job's sources, as if it had never been behind.

    The two tables are read at two times, and a row that left the source in
    between comes back as if it were new. So the stored rows that the batch
    touches are compared first, a projection's row by row (`_refuse_lost`)."""
    from sverify.io._source import Source

    shared = {
        leaf.name: leaf.source
        for leaf in leaves
        if isinstance(leaf, _Source)
        and isinstance(leaf.source, Source)
        and leaf.name in stored.sources
    }
    # Tables with a history serve any version: none is at another node's read.
    if not shared or before_retention(stored) or _upstream_may_hold_more(leaves):
        return ""
    try:
        at = _at_record(node, leaves, engine, sink, stored, target, versions)
        if at is None or at[0].view.computed_for is not None:
            return ""
        stage, own = at
        stage.view._lost_from, stage.view.by_row = stored.location, True
        _carry_expired(stage.view, sink, stored)
        sink._attach(stage.view, stored)
        for name, src in shared.items():
            if unread := stage.pipe.sources[name]._unread(src):  # type: ignore[attr-defined]
                raise SinkKept._of_gone_files(
                    f"{node.name}: {unread}, which is gone. This node hasn't read it, and "
                    "would count it as read from now on. Nothing was written. Put it back, and run "
                    "the job again. If it can't come back, give this node a source object of its "
                    "own: it then goes on from its own record, without the file"
                )
        with _reading_the_record(node, own, stored):
            if audit and (line := stage.view._compare_resumed()):
                stage.view.resumed = f"{stage.view.resumed}; {line}"
            for name, src in shared.items():
                if (why := stage.pipe.sources[name]._catch_up(src)) is not None:  # type: ignore[attr-defined]
                    return why
            stage.first = stage.refresh(versions, audit)
    except SinkKept as e:
        if e._final:
            raise
        return ""
    except _VersionGone:
        return ""
    except PreconditionError as e:
        if not isinstance(e.condition, ArrivesWithin) or e.rows is None:
            raise
        raise PreconditionError(
            f"{e}. {node.name} was going on from its record in {stored.location}, and a row that "
            "the source has dropped since the job read it looks new there, and so late (#6494). "
            "Restart the job: it reads the source again, and refuses a row only if the source "
            "still has it",
            source=e.source,
            condition=e.condition,
            rows=e.rows,
        ) from e
    stage.pipe.sources.update(shared)
    return stage


#: What an engine or a store says of a read that may work the next time.
_PASSING = re.compile(
    r"out of memory|memory limit|time[ds]?[ -]?out|connect|HTTP (429|5\d\d)|slow ?down|throttl",
    re.IGNORECASE,
)


def _version_gone(leaves: Sequence[Node], stored: Stored) -> str | None:
    """The first table among `leaves` that no longer gives the version `stored`
    names, such as one that was vacuumed: each is read. A read that fails for
    want of memory or a connection says nothing of that, and raises."""
    for leaf in leaves:
        if leaf.name not in stored.sources:
            continue
        src = leaf.source if isinstance(leaf, _Source) else leaf._reader  # type: ignore[attr-defined]
        try:
            _as_arrow(noting_lost({}, src.snapshot, stored.sources[leaf.name]).table)
        except Exception as e:
            lost = isinstance(e, OSError) and not isinstance(e, FileNotFoundError)
            if lost or isinstance(e, MemoryError) or _PASSING.search(str(e)):
                raise
            return leaf.name  # each table format and engine has errors of its own
    return None


def _read_apart(sink: Sink, leaves: Sequence[Node], stored: Stored | Contract) -> str | None:
    """A restored source that had read something else at the version of the
    state `sink` stored than the sink recorded: another job numbered that read,
    or another node of this one, refreshed apart. So the stored state is none
    of this source's (#4315, #5368). None without one, and for a version that
    the source no longer keeps, whose read fails by itself."""
    committed = sink._record()
    if committed is None:
        return None
    for leaf in leaves:
        source, name = leaf.source if isinstance(leaf, _Source) else None, leaf.name
        otherwise = getattr(source, "_read_otherwise", None)
        # A source the state was not stored from has no read of it to compare.
        if (
            otherwise is not None
            and name in stored.sources
            and otherwise(
                stored.sources[name],
                committed.cursors.get(name, UNRECORDED),
                committed.digests.get(name),
            )
        ):
            return name
    return None


def _recreated(sink: Sink, leaves: Sequence[Node], stored: Stored | Contract) -> str | None:
    """Why a source of the state `sink` stored is another table now: at
    the stored version, its table id is not the one the sink recorded (it
    was dropped and created again, #516, or its column names moved). Then the
    stored state is not a state of the sources, and the node is computed
    again. None where every source is the table it was."""
    from sverify._lineage import RECREATED, table_changed
    from sverify.io._common import _TableSource

    ids = stored.table_ids
    if ids is None:
        committed = sink._record()
        ids = committed.table_ids if committed is not None else None
    why = None
    for leaf in leaves:
        src = leaf.source if isinstance(leaf, _Source) else leaf._reader  # type: ignore[attr-defined]
        if not ids or leaf.name not in ids or not isinstance(src, _TableSource):
            continue
        src._know(ids[leaf.name], getattr(stored, "_fields", {}).get(leaf.name, {}))
        was, now = ids[leaf.name], src._table_id(stored.sources[leaf.name], live=True)
        change = table_changed(was, now)
        if change == RECREATED:
            return change
        if change is not None:
            why = change
        else:  # the version is read as the state's process read it (#5732)
            assert now is not None
            src._seen(stored.sources[leaf.name], now.removesuffix(f" where {src._given}"))
    return why


def _foreign_record(view: IncrementalView, sink: Sink) -> tuple[Stored | None, bool]:
    """Whether another writer changed the rows of a sink that gave no state before `view`
    was loaded (#4595), and the last record there, whose rows aren't read, as they are no
    longer the record's. A table with rows and no record is another writer's too. Any sverify
    commit counts, as in `_stored`: a sink that was given another name or `app_id` finds
    none of its own (`Sink.contract`), over the same table.

    A state that is there by now is another sverify job's: it raises `ConcurrentWriteError`,
    and the refresh reads the sink and the sources again (ruling 643). The state is asked
    for last, so a commit between the two reads is never taken for another writer's."""
    from sverify.io._sink import _TableSink

    if not isinstance(sink, _TableSink) or sink._open() is None:
        return None, False
    source: Any = sink.source()
    record = source.contract()
    if record is None and source.snapshot().table.num_rows == 0:
        return None, False
    if (now := sink._stored()) is not None:
        raise sink._overtaken(view, now)
    return None if record is None else Stored.of(
        sink.location, sink.location, record, pa.table({})
    ), True


def _first_line(e: Exception) -> str:
    """The type of `e` and the first line it says, with each URI as sverify
    records one: no userinfo or query."""
    from sverify.io._common import public_uri

    line = (str(e).strip().splitlines() or [""])[0]
    line = re.sub(r"\S+://\S+", lambda m: public_uri(m.group()), line)
    return type(e).__name__ + (f": {line}" if line else "")


def _carry_expired(view: IncrementalView, sink: Sink, stored: Stored) -> None:
    """`view` resumed from `stored`, and carries on the record's final buckets and its count
    of expired rows."""
    view._take_retention(stored, stored.location)
    if stored.retention is not None:
        return
    # A record of 0.11 or earlier: its rows show some final buckets.
    view.expired_rows = None if _may_hold_final(sink, stored) else 0
    spec = view.retention
    if spec is not None and sink.keeps_retired:
        from sverify.io._sink import _certainly_final

        certain = _certainly_final(view, stored)
        if certain is not None:
            final = spec.start(certain).isoformat()
            view._floor_watermark({"column": spec.column, "final_through": final})


def _refuse_expired(view: IncrementalView, sink: Sink, stored: Stored, why: str) -> None:
    """Refuse `view`, computed again at the versions `stored` records, where
    the sources expired rows of its final buckets (ruling 464, amendment B):
    the recompute can't bring them back, and it would replace those buckets in
    the sink with what is left. With no expiry the recompute is complete."""
    record = stored.retention
    if record is None:
        if not may_have_dropped(view, sink, stored):
            return
        holds = (
            "has a record that predates the field naming its final buckets, so the sources "
            "may have expired rows of some"
        )
    else:
        expired = record.get("expired")
        if expired == 0:
            return
        count = "may have expired some" if expired is None else f"expired {expired}"
        through = record["final_through"]
        holds = (
            f"holds final buckets of {record['column']}"
            + ("" if through is None else f" through {through}")
            + f", and the sources {count} of their rows"
        )
    upgrade = why.startswith(("sverify changed", "the engine changed"))
    raise SinkKept(
        f"{view.name}: the sink {stored.location} {holds}. The job would compute the view "
        f"again ({why}), and replace those buckets with what the sources still hold. Write "
        "the node to a new sink and keep this one as the record"
        + (", or stay on the earlier version" if upgrade else "")
        + "."
    )


def _hides_dropped(view: IncrementalView, sink: Sink, stored: Stored) -> bool:
    """Whether `sink` may hold final buckets that nothing tells of: a record
    of 0.11 or earlier doesn't name them, and the `arrives_within` that had
    them dropped is no longer declared (ruling 518, amendment G)."""
    if not _may_hold_final(sink, stored) or view.lateness_on is not None:
        return False
    return could_drop(view.query, {t: view.con.schema(t) for t in view.tables})


def _rewritten(view: IncrementalView, stored: Stored) -> bool:
    """Whether the plan `stored` records is none of this one's earlier forms:
    its user changed the query, or sverify reads it in another form than the
    release that wrote it (ruling 525, R4). Or it is written in SQL and groups
    by a time bucket: SQL can give the very plan that the Ibis query before it
    had, and `could_drop` doesn't see into it."""
    from sverify.ibis_substrait.relations import SQLModel

    if view._unseen(stored) is None:
        return True
    in_sql = isinstance(view.query, str) or bool(view.query.op().find(SQLModel))
    return in_sql and by_time_bucket(view.plan)


def _may_hold_final(sink: Sink, stored: Stored) -> bool:
    """Whether `sink` keeps retired rows and its record doesn't say which
    final buckets it holds."""
    return sink.keeps_retired and before_retention(stored)


def _named_anew(view: IncrementalView, record: Contract | None) -> bool:
    """Whether every source `record` names starts over with each process, such
    as a table in memory: its digest is in the record. Each restart may find
    other rows there, so a node over those alone is replaced without a word.
    Not so where `view` reads a stored node: its sources may last."""
    from sverify.io._sink import _Kept

    if record is None or any(isinstance(s, _Kept) for s in view.pipeline.sources.values()):
        return False
    return set(record.sources) <= set(record.digests)


def _compared(view: IncrementalView, stored: Stored, missing: pa.Table | None) -> str:
    """How the stored rows compare with the result, for the refresh report."""
    before, after = stored.table.num_rows, total(arrow_of(view.state))
    if missing is None:
        return f"{before} row(s) before, {after} after, in other columns, so not compared"
    return (
        f"{before} row(s) before, {missing.num_rows} of them not in the result (no longer "
        f"returned, or computed differently now), {after} after"
    )


def _hidden_loss(
    view: IncrementalView, sink: Sink, stored: Stored, leaves: Sequence[Node], moved: bool
) -> str | None:
    """How stored rows can be the only copy although no source of this node
    forgets any, in the words of a message; None where nothing says so:

    * the record is of other tables than the sources now (`moved`), and a
      stored node upstream may have lost what it came from
      (`_upstream_may_hold_more`), as one does that moved to a new sink, or
      0.11 or an earlier release wrote it (ruling 518, amendment H);
    * an earlier version of the node dropped final buckets into the sink, and
      the source expired their rows since (`_hides_dropped`, or a query
      rewritten since, `_regrouped`, #5250)."""
    if moved:
        record = sink._record()
        cursors = record is not None and bool(record.cursors)
        old = before_retention(stored) and (sink.keeps_retired or cursors)
        if old or _upstream_may_hold_more(leaves):
            return (
                "the old table may hold rows that the source no longer has, such as final "
                "time buckets"
            )
    elif _hides_dropped(view, sink, stored) or _regrouped(view, sink, stored):
        return (
            "an earlier version of the node may have had an `arrives_within` and dropped final "
            "time buckets, whose rows the source has deleted since, and the sink has the only copy"
        )
    return None


def _regrouped(view: IncrementalView, sink: Sink, stored: Stored) -> bool:
    """Whether the query was rewritten over a record of 0.11 or earlier, which
    doesn't say which final buckets it holds."""
    return _may_hold_final(sink, stored) and _rewritten(view, stored)


def _why_only_copy(
    view: IncrementalView, sink: Sink, stored: Stored | None, leaves: Sequence[Node], moved: bool
) -> list[str]:
    """Why the sink may have the only copy of rows that a recompute lacks, in
    the words of a message; empty where every source still has what it gave.
    `stored` is None for a table without a record."""
    ways = []
    if names := ", ".join(view._forgetful()):
        ways.append(
            f"{names} no longer returns rows that they came from, and the sink has the only copy"
        )
    if stored is None:
        # Nothing says which buckets of the table are final. A record does, and counts their
        # expired rows: `_refuse_expired` has read it.
        if sink.keeps_retired and view.lateness_on is not None:
            ways.append(
                "they are in final time buckets, whose rows the source has deleted since, and the "
                "sink has the only copy"
            )
    elif hidden := _hidden_loss(view, sink, stored, leaves, moved):
        ways.append(hidden)
    return ways


def _may_replace(
    node: Node,
    leaves: Sequence[Node],
    engine: Any,
    sink: Sink,
    stored: Stored | None,
    target: Sink | None,
    view: IncrementalView,
    why: str,
    *,
    moved: bool = False,
    foreign: bool = False,
    unread: str | None = None,
) -> None:
    """Whether `view`, computed again (`why`), may replace the rows of `sink`:
    raise `SinkKept` where it may not. Every recompute over a sink asks here,
    and one rule decides, whoever caused it (rulings 566 and 573):

    * Where the sink may have the only copy of some rows (`_why_only_copy`), each
      stored row has to be in the result. One that isn't, or rows that can't be
      compared, stop the refresh. After a change of the query sverify can't
      tell a row that the source lost from one that the change leaves out.
    * Elsewhere the rows are replaced.

    The rows are compared with the view on the sources as of the record, where
    they can be, so that newer data stops nothing (rulings 535 and 541): a view
    computed again for a change of the plan is there already
    (`IncrementalView.computed_for`), and for `moved` there is no such state, as
    the record is of other tables (`_set_aside`). Final buckets that the record
    names are refused before that (ruling 464).

    With `foreign`, another writer changed the sink's rows since the record, or
    the record is gone, and `stored` is None. It is None too for a sink that
    can't be read back, which is rebuilt at each restart, with a warning (ruling
    566, amendment A3). Whether the record of such a sink allows that is asked at
    the write (`_retention.refuse_unread_final`), which a running job reaches too,
    and which a restart at the recorded state never does (ruling 573, amendment E).
    `unread` is a table that no longer gives the version the record names, so that
    its changes since can't be read."""
    from sverify.io._sink import _refuse_over_final

    names = ", ".join(view._forgetful())
    if not sink._reads_back():
        _refuse_uncounted(view, sink)
        _warn_unread(view, sink, why, names, moved)
        return
    at_record = view.computed_for is not None
    if stored is not None and at_record:
        _refuse_expired(view, sink, stored, why)
    elif stored is not None:
        _refuse_over_final(view, sink, stored, why, foreign=foreign)
    if view.context is not None:  # computed again on every run
        return
    if stored is not None and not at_record and not foreign and _named_anew(view, sink._record()):
        return
    ways = _why_only_copy(view, sink, stored, leaves, moved)
    if foreign and not ways:
        return
    source: Any = sink.source() if foreign else None
    before = source.snapshot().table if stored is None or foreign else stored.table

    apart: pa.Table | None = None  # by how much the two differ at the record
    if stored is not None and names and not at_record and not moved:
        found = None
        with contextlib.suppress(_VersionGone):
            recorded = _as_recorded(source, stored) if foreign else stored
            if foreign or not before_retention(stored):
                held = view.pipeline.versions
                found = _differing_at_record(node, leaves, engine, sink, recorded, target, held)
        if found is not None:
            apart = found.rows
            if found.changed:
                why = f"{why}; {found.changed}"
            if not apart.num_rows and not found.lacks:
                if foreign:
                    return
                if not _upstream_may_hold_more(leaves):
                    view.resumed = f"computed: {why} (stored at {stored.location})"
                    return
            elif not foreign:
                _refuse_at_record(view, sink, stored, why, found, names)

    missing = view._missing(before)
    lost = before if missing is None else missing
    if ways and lost.num_rows:
        raise _kept(
            view, sink, stored, why, lost, ways, apart, moved=moved, foreign=foreign, unread=unread
        )
    view._refuse_recompute()  # nothing is missing yet, but a later batch may need removed files
    if foreign or not (names or moved):
        return
    assert stored is not None
    says = _compared(view, stored, missing)
    if names:
        says = f"rebuilt from what {names} returns now: {says}"
    if at_record:
        view.resumed = f"{view.resumed}; {says}"
        return
    other = set(view.versions) != set(stored.sources)
    now = f", where it now reads {', '.join(sorted(view.versions))}" if other else ""
    view.resumed = f"computed: {why}{now}; {says}"
    if lost.num_rows:
        warnings.warn(
            f"{view.name}: the sink {stored.location} is computed again ({why}{now}): {says}. "
            f"To keep the old rows, write the node to a new sink. {READERS}",
            SverifyWarning,
            stacklevel=2,
        )


def _lost_version(e: Exception, pipe: Pipeline, leaves: Sequence[Node], sink: Sink) -> bool:
    """Whether `e` came of a source that no longer has the version `sink`
    recorded, and not of the data or of a read that may work the next time. A table
    that was created again may have another version of that number: then `pipe` holds
    files of the old one."""
    from sverify.report import PostconditionError

    data = (SinkKept, Held, AuditError, PreconditionError, PostconditionError)
    if isinstance(e, data) or fired_check(e) is not None:
        return False
    if any(_files_gone(pipe.con.get(t)) for t in pipe.sources):
        return True
    try:
        stored = sink._stored()
        return stored is not None and _version_gone(leaves, stored) is not None
    except Exception:  # noqa: BLE001 - it tells nothing, and `e` is the error to show
        return False


def _as_recorded(source: Any, last: Stored) -> Stored:
    """`last` with the rows the table had at that commit."""
    try:
        return replace(last, table=source._recorded_rows()[1])
    except Exception as e:  # its files were vacuumed: what is there now decides
        raise _VersionGone from e


def _refuse_uncounted(view: IncrementalView, sink: Sink) -> None:
    """Refuse a guarantee about the output as a whole that rests on a precondition about
    a whole source, where `sink` keeps final buckets that the source expired and can't be
    read back: nothing can check it on them (ruling 639, R5)."""
    record = sink.contract()
    past = None if record is None or not sink.keeps_retired else record.retention
    if past is None:
        return
    fell, needs = view._fallen(past, view.guarantees)
    if not fell:
        return
    raise SinkKept(
        f"{view.name}: {', '.join(map(label, fell))} was proved from {needs}, which "
        f"doesn't bound the final buckets that the sink {sink.location} keeps, and it can't be "
        "checked on them, as the sink can't be read back. Nothing was written. Remove "
        f"the guarantee from `ensures`, write the node to a new sink, or {READ_BACK}"
    )


def _warn_unread(view: IncrementalView, sink: Sink, why: str, names: str, moved: bool) -> None:
    """Say that `sink`, which can't be read back, is computed again."""
    if _named_anew(view, sink.contract()) or not (names or moved):
        return
    alone = why == UNCOMPARED
    view.resumed = f"computed: {why}" + ("" if alone else f"; {UNCOMPARED}")
    lost = f" Rows that {names} no longer returns are lost from it." if names else ""
    warnings.warn(
        f"{view.name}: the sink {sink.location} is computed again from what its sources hold "
        f"now, and a write replaces all its rows, as {'it is at each restart' if alone else why}; {
            UNCOMPARED
        }.{lost} To keep the old rows, write the node to a new sink",
        SverifyWarning,
        stacklevel=2,
    )


def _refuse_at_record(
    view: IncrementalView, sink: Sink, stored: Stored, why: str, found: _AtRecord, names: str
) -> None:
    """Refuse the recompute where the stored rows differ from the view on the
    record's own sources, or agree with it on rows that the job's read lacks."""
    if not found.rows.num_rows:
        raise SinkKept(
            f"{view.name}: the job can't resume from the sink {stored.location} "
            f"({why}), and {found.lacks}, so the node would lose what the "
            "sink has of them. Nothing was written. Such a row was away when the job read the "
            "source for another node, and is back. Run the job again: a restart reads the source "
            "again. Give this node a source object of its own, and it reads by itself; refreshing "
            "a job's nodes together keeps them at one read"
        )
    lost = rows_of(positive(negated(found.rows)))
    lost = lost if lost.num_rows else rows_of(positive(found.rows))
    raise _kept(
        view,
        sink,
        stored,
        why,
        lost,
        [f"{names} no longer returns rows that they came from, and the sink has the only copy"],
        found.rows,
        files=found.put_back,
        changed=found.changed is not None,
    )


def _kept(
    view: IncrementalView,
    sink: Sink,
    stored: Stored | None,
    why: str,
    missing: pa.Table,
    gone: Sequence[str],
    apart: pa.Table | None,
    *,
    files: str = "",
    changed: bool = False,
    moved: bool = False,
    foreign: bool = False,
    unread: str | None = None,
) -> SinkKept:
    """The refusal to replace a sink whose rows `missing` the recompute lacks:
    what may have happened to them, and the two ways on. `changed` says
    that what the node computes did, where the job is at another read too. `unread`
    is as for `_may_replace`: no change of the user's, so it is said first (#6197)."""
    where = sink.location if stored is None else stored.location
    ways = list(gone)
    advice = ""
    if foreign:
        source: Any = sink.source()
        because = (
            "the table has no record of sverify's"
            if stored is None
            else f"{sink._changed} in the sink {where} after sverify's last commit (the newest: "
            f"{source._last_change()})"
        )
        ways += ["another writer added or changed them", "newer data changed a group"]
    else:
        because = f"the job can't resume from it ({why})"
        if changed or view.computed_for is not None:
            ways.append("the node leaves them out, or computes them differently, since that change")
            if stored is not None and "sverify changed" in why:
                ways.append(
                    f"a fix since sverify {stored.sverify or '0.10 or earlier'} corrects them, "
                    "which the upgrading page lists"
                )
        elif moved:
            ways.append("data that arrived since changed them")
        elif stored is not None and unread is not None and unread not in view._forgetful():
            because = (
                f"the changes of {unread} since version {stored.sources[unread]} can't be read: "
                "the files of that version, which the job had read, are gone, as after a vacuum"
            )
            ways.append(f"rows of {unread} changed since, and the result has only the new ones")
            advice = (
                f"To avoid this, keep the old versions of {unread} for longer than the job ever "
                "goes without a refresh. "
            )
        else:
            ways.append("rows below the cursor, or the sink, were changed")
            advice = (
                "Give this node a source object of its own, and it resumes from its own record; "
                "refreshing a job's nodes together keeps them at one read. "
            )
    if not view.deterministic:
        ways.append(
            "the plan leaves a value open, such as a sum of doubles or a tie, and the result has "
            "another of its values"
        )
    files = files or put_back(view.pipeline.sources.values())
    rounded = "" if apart is None else view.rounded_apart(apart)
    said = f"either {'; or '.join(ways)}" if len(ways) > 1 else ways[0]
    return SinkKept(
        f"{view.name}: the sink {where} holds {missing.num_rows} row(s) that the node's result "
        f"doesn't have (`rows` of this error has some), and {because}. Nothing was written."
        f"{files} {said[0].upper()}{said[1:]}. {advice}Write the node to a new sink to compute it "
        "from what is left, and keep this one as the record. Or, to do that at the same place, "
        "move the old table away and refresh again; delete it only once you have compared the two, "
        f"as its history goes with it.{rounded} {READERS}",
        missing.slice(0, ROWS_SHOWN),
    )


def _views_read(leaves: Sequence[Node]) -> dict[str, str]:
    """By stored node of the job among `leaves`, which view computes it now."""
    return {
        leaf.name: leaf._stage.view._token
        for leaf in leaves
        if isinstance(leaf, _Stored) and leaf._stage is not None
    }


def _unproved_above(node: Node, leaves: Sequence[Node]) -> dict[str, tuple[list[Condition], str]]:
    """By stored node of the job that `node` reads, the conditions about its whole table
    that the proof of `node` took from the stored node's proof, and that aren't proved of
    the rows its sink holds since the job started again, with what they were proved from
    (ruling 628, amendment B). They are checked on the table, as a source's are."""
    stored = {
        leaf.name: leaf._stage.view
        for leaf in leaves
        if isinstance(leaf, _Stored) and leaf._stage is not None
    }
    wide: dict[str, dict[str, Condition]] = {}
    for p in _chain(node):
        for name, t in p.inputs.items():
            if t in stored:
                own = {label(g) for g in stored[t].guarantees}  # its own stage checks them
                found = {label(c): c for c in p.assumptions.get(name, ()) if whole(c)}
                wide.setdefault(t, {}).update({k: c for k, c in found.items() if k not in own})
    fallen = {
        t: stored[t]._fallen(stored[t].past_retention, list(cs.values()))
        for t, cs in wide.items()
        if cs
    }
    return {t: f for t, f in fallen.items() if f[0]}


class _Stage:
    """One incremental view and the pipeline around it: the state of a node."""

    def __init__(self, pipe: Pipeline, view: IncrementalView):
        self.pipe, self.view = pipe, view
        self.first: BatchRefresh | None = None
        """The batch it caught up with when it was built (`_caught_up`)."""
        self.restarts: dict[str, int] = {}
        """`_restarts` of its sources when it was built."""
        self.above: dict[str, tuple[list[Condition], str]] = {}
        """`_unproved_above` when it was built."""
        self.read: dict[str, str] = {}
        """`_views_read` when `above` was found."""
        self.aside: tuple[pa.Table, dict[str, Any]] | None = None
        """The node's quarantine table and its record, as last read or written."""
        self.aside_held: dict[str, Quarantined] | None = None
        """The rows that this stage last wrote there, or found there."""
        self.owed = False
        """Whether a refresh brought the stage to a state that isn't all written yet."""

    @staticmethod
    def build(
        node: Node,
        leaves: Sequence[Node],
        versions: dict[str, int],
        engine: Any,
        sink: Sink | None,
        target: Sink | None = None,
        audit: bool = False,
        gone: Exception | None = None,
    ) -> _Stage:
        """The stage at `versions`, or resumed from what `sink` stored (at
        its versions; the caller refreshes it to `versions`). `target` holds
        the rows an earlier run set aside. With `audit`, a resumed state is
        compared with its recomputation (`AuditError`) before anything else.
        `gone` is why an earlier attempt could not go on from the record.
        Where the node is computed again, `_may_replace` decides."""
        from sverify.io._source import Source

        found = sink._stored() if sink is not None else None
        if found is not None and sink is not None:
            found = replace(found, keeps_retired=sink.keeps_retired)
        stored = None if found is None or sink is None else _renumbered(sink, leaves, found)
        why: str | None = None
        moved = foreign = False
        unread = sink.contract() if sink is not None and not sink._reads_back() else None
        if sink is not None and (record := stored or unread) is not None:
            why = _set_aside(node, sink, leaves, record, versions)
            moved = why is not None
            if not moved and (t := _read_apart(sink, leaves, record)) is not None:
                why = f"it was stored from another read of {t}, by another job or an earlier run"
        if stored is not None and why is None and gone is None:
            try:
                at_record = {**versions, **stored.sources}
                stage = _Stage._load(node, leaves, at_record, engine, stored, target=target)
            except StoredRowsBreak as e:
                try:  # the sources may have corrected them since (#6763, ruling 676)
                    return _Stage.build(node, leaves, versions, engine, sink, target, audit, gone=e)
                except SinkKept:  # the sink may have the only copy of them
                    raise e from None
            except (ResumeRefused, AuditError):
                raise
            except Exception as e:  # noqa: BLE001 - e.g. the stored versions were vacuumed
                # A row of then may break a rule of now, and be corrected since (#5963).
                gone = e
            else:
                assert sink is not None
                if (again := stage.view.computed_for) is None:
                    _carry_expired(stage.view, sink, stored)
                else:
                    _may_replace(node, leaves, engine, sink, stored, target, stage.view, again)
                    # A bucket that the record names is final, whatever the bound is now (#6666).
                    stage.view._take_retention(stored, stored.location)
                sink._attach(stage.view, found)
                if audit and (line := stage.view._compare_resumed()):
                    stage.view.resumed = f"{stage.view.resumed}; {line}"
                return stage
        lost = None
        if stored is not None and why is None and gone is not None:
            # Computed again, and the report says why (#3750).
            with contextlib.suppress(Exception):  # a read that failed names no table
                lost = _version_gone(leaves, stored)
            says = _first_line(gone)
            if lost in {
                t.name for t in leaves if not isinstance(getattr(t, "source", None), Source)
            }:
                # A table: the engine's error is about the failed read. A source says it itself.
                says = f"{lost} no longer keeps v{stored.sources[lost]}, which the sink recorded"
            why = f"could not resume from {stored.location}: {says}"
            if isinstance(gone, StoredRowsBreak):
                why = f"its stored rows break {label(gone.broken)}, which their record doesn't have"
        # Its own record would bring rows back that break a guarantee.
        own = not moved and not isinstance(gone, StoredRowsBreak)
        if found is not None and sink is not None and why is not None and own:
            caught = _caught_up(node, leaves, versions, engine, sink, found, target, audit)
            if isinstance(caught, _Stage):
                caught.view.resumed = f"{caught.view.resumed}, and caught up from its own record"
                return caught
            why = f"{why}; {caught}" if caught else why
        stage = _Stage._load(node, leaves, versions, engine, None, target=target)
        if isinstance(gone, StoredRowsBreak):
            from sverify.report import violations

            view = stage.view
            if any(violations(view.table, c, view.check_engine) for c in gone.guarantees):
                raise gone  # a source says of its rows what doesn't hold of them
        if sink is None:
            return stage
        if found is None:
            if unread is not None:
                why = why or UNCOMPARED
            else:
                found, foreign = _foreign_record(stage.view, sink)
                if foreign:
                    why, moved = "another writer changed the table", False
        if why is not None:
            if why != UNCOMPARED:  # `_warn_unread` says that, with its warning
                stage.view.resumed = f"computed: {why}"
            _may_replace(
                node,
                leaves,
                engine,
                sink,
                found,
                target,
                stage.view,
                why,
                moved=moved,
                foreign=foreign,
                unread=lost,
            )
        sink._attach(stage.view, base=found or unread)
        return stage

    @staticmethod
    def _load(
        node: Node,
        leaves: Sequence[Node],
        versions: dict[str, int],
        engine: Any,
        resume: Stored | None,
        implied: dict[str, str] | None = None,
        *,
        target: Sink | None = None,
    ) -> _Stage:
        """The stage, with each source in `implied` reading only the rows
        that pass its predicate. Without `implied`, the predicates the
        view implies on its sources are found (`_implied`), and the stage
        is built again with them."""
        from sverify.io._common import _TableSource

        con = connect(_store.holds_tables(engine))
        pipe = Pipeline(con)
        mapping, looser = {}, False
        for leaf in leaves:
            src = leaf.source if isinstance(leaf, _Source) else leaf._reader  # type: ignore[attr-defined]
            if implied and leaf.name in implied and isinstance(src, _TableSource):
                src = src._restricted(implied[leaf.name])
            table = pipe.source(leaf.name, src, version=versions[leaf.name])
            mapping[leaf._expr.op()] = table.op()
            was, now = leaf._expr.schema(), table.schema()
            looser |= any(now[c].nullable and not t.nullable for c, t in was.items() if c in now)
        query = node._query()._expr
        root = query.op()
        bound: ir.Table = (mapping[root] if root in mapping else root.replace(mapping)).to_expr()  # type: ignore[attr-defined]
        above = _unproved_above(node, leaves)
        if (prov := _lookup(root)) is not None:
            external = {t: [*prov.external.get(t, ()), *cs] for t, (cs, _) in above.items()}
            _register(bound.op(), replace(prov, external={**prov.external, **external}))
        aside = _seed(pipe, node, target, resume)
        name = node.name
        view_name = fresh(name, versions)
        # The view runs on the node's engine from its first state, so its state
        # is kept in that engine's store (#1881): Spark is no local engine, so
        # `con` is DuckDB's.
        view = pipe.view(view_name, bound, resume=resume, engine=engine, looser=looser)
        report = node.report
        view.tie_free = report is not None and report._proved and report._tie_free
        prunable = {
            t
            for t, src in pipe.sources.items()
            if isinstance(src, _TableSource) and not _reads_whole(pipe, t)
        }
        if implied is None and prunable:
            found = {t: p for t, p in _implied(pipe, bound).items() if t in prunable}
            if found:
                return _Stage._load(node, leaves, versions, engine, resume, found, target=target)
        pipe.seal()  # the rows of an Arrow-fed source move into the store at the first load
        stage = _Stage(pipe, view)
        stage.above, stage.read = above, _views_read(leaves)
        stage.aside = aside
        stage.use(engine)
        return stage

    def use(self, engine: Any) -> None:
        if engine in _engines.LOCAL:
            self.pipe.con.engine = engine
        self.view.engine = engine

    def refresh(self, versions: dict[str, int], audit: bool) -> BatchRefresh:
        return self.pipe.refresh(until=versions, audit=audit, retire=False)


# Facts that hold at every version of a source: its own filter. A restriction on
# what a source reads holds only while what implied it holds (ruling 562). A CHECK
# constraint can be dropped or loosened while a job runs, and file statistics change
# with each version, so a predicate implied from either could be wrong at the next
# refresh (#5710).
_STABLE_FACTS = ("source filter",)


def _reads_whole(pipe: Pipeline, t: str) -> bool:
    """Whether `t` has a precondition that its rows must be read to decide: any that the facts
    of every version (`_stable`) don't prove, or one that sets rows aside. A predicate the view
    implies would hide rows from it (#4296), and rests on it: `Rel.need_eval` assumes that every
    row meets every precondition, so two tables could hide each other's bad rows (#5898). A
    NOT NULL of the schema proves none: it can be dropped, and the NULLs that follow it would
    be hidden."""
    from sverify.conditions import TableCondition
    from sverify.contracts import _prove_from

    conds = pipe.requires.get(t, [])
    if pipe._quarantining(t) or any(isinstance(c, TableCondition) for c in conds):
        return True
    if not conds:
        return False
    facts = _stable(pipe, t)
    schema = {c: d.copy(nullable=True) for c, d in pipe.con.table(t).schema().items()}
    return not facts or not all(_prove_from(ibis.table(schema, name=t), facts, conds))


def _stable(pipe: Pipeline, t: str) -> list[str]:
    """The conditions that every version of source `t` meets (`_STABLE_FACTS`)."""
    from sverify.contracts import table_facts

    facts = table_facts(pipe.con.table(t)) or []
    return [f.condition for f in facts if f.source in _STABLE_FACTS]


def _implied(pipe: Pipeline, query: ir.Table) -> dict[str, str]:
    """The predicate `query` implies on each source table (#81, Lean's
    `Rel.need_eval`): the view's result is the same on the rows that pass
    it. Derived from the preconditions, which every refresh establishes,
    and the facts that hold at every version (`_STABLE_FACTS`)."""
    from sverify.contracts import verify

    requires: dict[str, list[Any]] = {}
    for t in pipe.sources:
        conds: list[Any] = [
            c for c in pipe.requires.get(t, []) if not isinstance(c, TableCondition)
        ]
        requires[t] = [*conds, *_stable(pipe, t)]
    try:
        report = verify(query, requires=requires, ensures=[], counterexamples=0, on_inferred="off")
    except Exception:  # noqa: BLE001 - a plan the checker cannot read implies nothing
        return {}
    return report._implied


#: What stands behind a refreshed node's rows, from the best to the worst.
ProofStatus = Literal["proved", "checked", "unverified"]


@dataclass
class StageRefresh:
    """What one refresh did to one node: how its state started (on the first
    refresh), what the batch was, and what its sink wrote. `str()` shows
    them in that order; `summary()` gives one line, unless the refresh did
    something `notable`."""

    node: str
    """The node's name."""
    report: BatchRefresh | None
    """The batch: the source versions it went from and to, the changes,
    how they were applied and the preconditions checked on them. None on a
    first refresh that computed or resumed the state at the latest
    versions."""
    started: str | None = None
    """"computed", or "resumed from <table>@v<n>", on the first refresh."""
    record_changes: dict[str, list[str | None]] = field(default_factory=dict)
    """On a first refresh that resumed: what the record names differently from
    this run, by field (`engine`, `engine_version`, `sverify`, `package`), as
    `[recorded, now]`. A changed engine or engine version is also in `started`."""
    write: SinkWrite | None = None
    """What the node's sink committed in this refresh, or None without a
    sink."""
    preconditions: list[Discharged] = field(default_factory=list)
    """On the first refresh: how each precondition on the sources was
    established on the full tables (later batches: `report.preconditions`)."""
    retention: list[RetentionReport] = field(default_factory=list)
    """For a node over a source with `arrives_within`: its open time
    buckets, those dropped from its state after the write, and the bound."""
    postconditions: list[Discharged] = field(default_factory=list)
    """On the first refresh: the postconditions the node's transform did not
    prove and checks on its output (`on_unproved="check"`), checked on the
    full result (later batches: `report.postconditions`)."""
    route: Route | None = None
    """With `refresh(route=...)`: how the node's proof reached the engine,
    with its class; None without a route or a contract. Where nodes are
    fused into the node's plan, the class is the worst over their proofs,
    each step against the values it reads: no bound on the result against
    the portable value of the whole pipeline."""
    status: ProofStatus | None = None
    """What stands behind the node's rows: `"proved"`, the contracts of its
    stage; `"checked"`, what isn't proved is checked on the data
    (`on_unproved="check"`); or `"unverified"`, the refresh ran anyway
    (`on_unproved="warn"` or `refresh(unverified=True)`). None for a node
    that waits for another. Where the node's state stands is
    `Node.status()`."""
    transform: str | None = None
    """For a stored node, the transform that made it, where its name differs
    from the node's (the sink's): the entry is headed `daily_revenue →
    daily:`."""

    @property
    def heading(self) -> str:
        """How the entry is headed: the node, after the transform that made
        it where the names differ."""
        return self.node if self.transform is None else f"{self.transform} → {self.node}"

    quarantine: list[QuarantineReport] = field(default_factory=list)
    """For each source with rows set aside (`on_violation="quarantine"`):
    what this refresh set aside, released and deleted."""
    quarantined: int = 0
    """The rows of the node's sources quarantined after the refresh, in all."""
    quarantine_table: str | None = None
    """Where they are stored, if the node writes them to a table."""
    held: str | None = None
    """Why the node did not take the batch (`on_violation="hold"`, or
    a condition no row rule covers), or "waiting for <node>" when a stored
    node it reads has no state yet; None if it took it."""
    held_error: Exception | None = None
    """The `PreconditionError` that held it, with `.rows`; or, for a run-time
    check that fired, the engine's error."""
    credentials: list[CredentialUse] = field(default_factory=list)
    """The credentials the node's stage used, by name, for reading its
    sources and writing its sink; never a value."""

    @property
    def outcome(self) -> str:
        """ "held" if the node did not take the batch, "quarantined" if rows
        of its sources are set aside, else "ok"."""
        if self.held is not None:
            return "held"
        return "quarantined" if self.quarantined else "ok"

    @property
    def notable(self) -> list[str]:
        """Why this entry deserves more than one line, or []: the first
        refresh (how the state started and how the preconditions were
        established on the full tables), a source whose change could not be
        applied incrementally, a schema change, or a sink that replaced its
        table's rows."""
        out = [self.started] if self.started else []
        if self.held is not None:
            out.append(f"held: {self.held}")
        out += [str(q) for q in self.quarantine if q.quarantined or q.released]
        if self.report is not None:
            out += self.report.notable
        if self.write is not None and self.write.mode == "overwrite":
            out.append("the sink overwrote its table")
        out += [f"retention off: {r.off}" for r in self.retention if r.off is not None]
        return out + self._unchecked()

    def _unchecked(self) -> list[str]:
        """What a summary says of rows an earlier release stored, which this
        one keeps as they are (`RetentionReport.unchecked_since`)."""
        return [r._unchecked for r in self.retention if r._unchecked is not None]

    def _unverified(self) -> list[str]:
        """What leads a summary where nothing stands behind the rows (#5971)."""
        return ["unverified"] if self.status == "unverified" else []

    def summary(self) -> str:
        """One line, for the log of a job that refreshes often, in one format
        for every refresh (#1997): "paid: changes from orders v3→v4 (change
        feed), requires checked on 2 row(s), merge v5: +2 −0", and for a
        first refresh "paid: computed, requires checked on data, created v1:
        +2 −0". What is `notable` comes first, in short; `str()` is the
        full entry."""
        if self.report is None:
            return self._first_summary()
        notes = [n for n in self.notable if n != self.started]
        sources = self.report.sources
        spans = ", ".join(s.span().replace("@", " ") for s in sources)
        if all(s.mode == "unchanged" for s in sources):
            parts = [f"{spans} unchanged"]
        else:
            modes = {s.mode for s in sources}
            how = [m.replace("_", " ") for m in ("change_feed", "snapshot_diff") if m in modes]
            parts = [f"changes from {spans}" + (f" ({', '.join(how)})" if how else "")]
        parts += _requires_text(
            self.report.preconditions, f"{sum(s.inserts for s in sources)} row(s)"
        )
        parts += [f"{n} touched group(s) recomputed" for n in self.report.touched.values()]
        parts += [f"{n} row(s) in touched frames recomputed" for n in self.report.framed.values()]
        parts += [f"recomputed and diffed ({why})" for why in self.report.diffed.values()]
        parts += [_checked_text(what) for what in self.report.assumed.values()]
        if self.quarantined:
            parts.append(f"{self.quarantined} row(s) quarantined")
        if self.report.postconditions:
            # On the rows the batch inserts into the node (keys on its state).
            parts.append(f"{len(self.report.postconditions)} ensures checked on data")
        parts += [
            f"{r.column}: {r.open}/{r.bound} bucket(s) open, {r.retired} retired"
            for r in self.retention
            if r.off is None
        ]
        if (w := self.write) is not None:
            parts.append(_write_text(w))
        return f"{self.heading}: " + ", ".join([*self._unverified(), *notes, *parts])

    def _first_summary(self) -> str:
        """`summary` of a refresh that built the node's state: how it started,
        how its preconditions were established, what it quarantined or held,
        and what it wrote."""
        parts = [self.started or "computed"]
        if self.held is not None:
            parts.append(f"held: {self.held}")
        parts += _requires_text(self.preconditions, "data")
        if self.quarantined:
            parts.append(f"{self.quarantined} row(s) quarantined")
        if self.postconditions:
            parts.append(f"{len(self.postconditions)} ensures checked on data")
        if (w := self.write) is not None:
            parts.append(_write_text(w))
            if w.mode == "overwrite":
                parts.append("the sink overwrote its table")
        return f"{self.heading}: " + ", ".join(self._unverified() + parts + self._unchecked())

    def to_dict(self, *, examples: bool = False) -> dict[str, Any]:
        """The entry as JSON values (`Refresh.to_json`)."""
        report = self.report
        return {
            "node": self.node,
            "outcome": self.outcome,
            "status": self.status,
            "started": self.started,
            "record_changes": self.record_changes,
            "held": self.held,
            "sources": [
                {
                    "table": s.table,
                    "from": s.start,
                    "to": s.end,
                    "mode": s.mode.replace(" ", "_"),
                    "inserts": s.inserts,
                    "deletes": s.deletes,
                }
                for s in (report.sources if report is not None else [])
            ],
            "quarantined": self.quarantined,
            "quarantine_table": self.quarantine_table,
            "quarantine": [q.to_dict(examples=examples) for q in self.quarantine],
            "write": None
            if self.write is None
            else {
                "mode": self.write.mode,
                "version": self.write.version,
                "inserts": self.write.inserts,
                "deletes": self.write.deletes,
                "cause": self.write.cause,
            },
            "credentials": [c.to_dict() for c in self.credentials],
        }

    def __str__(self) -> str:
        lines = [f"{self.heading}:"]
        if self.started:
            lines.append(f"  {self.started}")
        if self.held is not None:
            lines.append(f"  held: {self.held}")
        lines += [f"  requires {p}" for p in self.preconditions]
        lines += [f"  ensures {p}" for p in self.postconditions]
        if self.route is not None:
            lines.append(f"  route on {self.route.engine}: {self.route}")
        if self.report is not None:
            lines += [f"  {line}" for line in str(self.report).splitlines()]
        if self.report is None:
            lines += [f"  quarantine: {q}" for q in self.quarantine]
        if self.write is not None:
            lines.append(f"  wrote {self.write}")
        lines += [f"  {r}" for r in self.retention]
        return "\n".join(lines)


def _refreshed(e: BaseException) -> Refresh | None:
    """The nodes a refresh that raised `e` refreshed before it, if any wrote
    or were held: they stay written (`Group.refresh`)."""
    return getattr(e, "_sverify_refreshed", None)


def _both_tries(first: list[StageRefresh], again: list[StageRefresh]) -> list[StageRefresh]:
    """The entries of a refresh that ran twice: the second try's, but the first's
    where only that one wrote."""

    def wrote(e: StageRefresh) -> bool:
        return e.write is not None and e.write.mode != "skipped"

    both = [a if wrote(a) and not wrote(b) else b for a, b in zip(first, again, strict=False)]
    return both + first[len(again) :] + again[len(first) :]


def _keep_refreshed(e: BaseException, done: list[StageRefresh]) -> None:
    if done:
        with contextlib.suppress(AttributeError):  # an exception that takes none
            e._sverify_refreshed = Refresh(list(done))  # type: ignore[attr-defined]


@dataclass
class Refresh:
    """What a refresh did, node by node, upstream first: returned by
    `Node.refresh` and `Group.refresh`. `str()` shows each node's entry;
    `summary()` one line per node, for a job that refreshes often;
    `refresh["paid"]` is the entry of the node named "paid".

    Attributes:
        nodes: One `StageRefresh` per node refreshed: the nodes asked for and
            the stored nodes they read, each once, upstream first.
    """

    nodes: list[StageRefresh]

    def __getitem__(self, name: str) -> StageRefresh:
        found = [s for s in self.nodes if s.node == name]
        if len(found) > 1:
            # Nodes of one transform that no sink names share its name (#4502 Z46).
            raise KeyError(
                f"{name!r} names {len(found)} nodes of this refresh: read them in `nodes`, "
                "or name each stored node's sink"
            )
        if not found:
            raise KeyError(name)
        return found[0]

    @property
    def writes(self) -> list[SinkWrite]:
        """What each stored node's sink wrote (`sverify.io.SinkWrite`),
        upstream first."""
        return [s.write for s in self.nodes if s.write is not None]

    @property
    def notable(self) -> bool:
        """Whether any node's entry has something `StageRefresh.notable`."""
        return any(s.notable for s in self.nodes)

    def summary(self) -> str:
        """One line per node (`StageRefresh.summary`), upstream first, in one
        format whatever the refresh did; what is notable (its first refresh,
        a recompute, a schema change, an overwrite) leads the node's line.
        `str()` gives each node's full entry.

        Returns:
            The summary, such as "paid: changes from orders v3→v4 (change
            feed), requires checked on 2 row(s), merge v5: +2 −0".
        """
        return "\n".join(s.summary() for s in self.nodes)

    @property
    def outcome(self) -> str:
        """How the refresh ended, for a job's exit code: "held" if a node
        did not take its batch (`on_violation="hold"`), "quarantined"
        if rows of some node's sources are set aside
        (`on_violation="quarantine"`), else "ok". A refresh that fails
        raises instead."""
        outcomes = {s.outcome for s in self.nodes}
        return next((o for o in ("held", "quarantined") if o in outcomes), "ok")

    def alert(self, *, rows: bool = False) -> str | None:
        """A short Markdown text for whoever is on call, when the outcome is
        not "ok": per node, what broke, how many rows, where the rows are,
        and what to do. None when there is nothing to say.

        A scheduled job posts it, for example as a GitHub issue.

        Args:
            rows: Whether the text shows a few of the rows that broke a
                condition (rows of the user's data) as Markdown tables.
                Default False: counts, labels and where the rows are, so the
                text can go where more people read it than read the data.
                The rows stay on `PreconditionError.rows` and
                `QuarantineReport.examples`.
        """
        parts = []
        for s in self.nodes:
            if s.outcome == "ok":
                continue
            lines = [f"### {s.node}"]
            if s.held is not None:
                lines.append(f"Held: {s.held}.")
                held = getattr(s.held_error, "rows", None)
                if rows and held is not None and held.num_rows:
                    lines.append(_markdown_rows(held))
                if s.held_error is not None and fired_check(s.held_error) is not None:
                    lines.append(
                        "State what the check needs on the node's inputs in `requires=` "
                        "(`sverify check --fix` suggests it where it can; a bound such as "
                        "`_.value < …` removes an overflow check), or fix the data upstream."
                    )
                else:
                    lines.append("Fix the rows upstream: the next refresh reads the batch again.")
            for q in s.quarantine:
                if not (q.quarantined or q.released or q.deleted):
                    continue
                lines.append(f"{q}.")
                if rows and q.examples is not None and q.examples.num_rows:
                    lines.append(_markdown_rows(q.examples))
            if s.quarantined:
                where = s.quarantine_table or "memory (`node.quarantined()`)"
                lines.append(
                    f"{s.quarantined} row(s) are quarantined in {where}. The rest went "
                    "through, and the node's contract holds on them. A fix upstream (an "
                    "update or delete of the rows) releases them at the next refresh."
                )
            parts.append("\n\n".join(lines))
        return "\n\n".join(parts) or None

    def to_dict(self, *, examples: bool = False) -> dict[str, Any]:
        """The refresh as JSON values: its format, `outcome` and one entry
        per node (`StageRefresh.to_dict`).

        Args:
            examples: Whether each quarantine entry's `examples` carries up
                to ten of the rows it set aside (rows of the user's data).
                Default False: `examples` is an empty list, so the document
                can go to a CI artifact or an issue.
        """
        return {
            "$schema": REFRESH_SCHEMA,
            "format": REFRESH_FORMAT,
            "outcome": self.outcome,
            "nodes": [s.to_dict(examples=examples) for s in self.nodes],
        }

    def to_json(self, *, examples: bool = False) -> str:
        """`to_dict` as JSON, for a CLI or a scheduled job."""
        return json.dumps(self.to_dict(examples=examples), default=str)

    def __str__(self) -> str:
        return "\n".join(str(s) for s in self.nodes)


REFRESH_FORMAT = 2
"""The version of `Refresh.to_json`'s format. Format 1, before 1.0, named a
write's `inserts` and `deletes` `inserted` and `deleted` (#2345)."""
REFRESH_SCHEMA = "https://alexandernenninger.github.io/substrait-lean/schemas/refresh/2.json"
"""The `$schema` of `Refresh.to_json`'s documents: its schema's `$id`."""


def _markdown_rows(table: pa.Table, limit: int = 5) -> str:
    """Up to `limit` rows of `table` as a Markdown table."""
    names = table.column_names
    rows = table.slice(0, limit).to_pylist()
    head = "| " + " | ".join(names) + " |\n|" + "---|" * len(names)
    body = "\n".join("| " + " | ".join(str(r[c]) for c in names) + " |" for r in rows)
    return head + "\n" + body


@dataclass
class NodeStatus:
    """Where one node stands; see `Node.status`. `str()` gives one line,
    such as "doubled: paid@v3; stored in lake/doubled"."""

    node: str
    """The node's name."""
    versions: dict[str, int] | None
    """The version of every source the node's state reflects (as
    `Node.versions`), or None if it has not been refreshed in this process."""
    stored: str | None = None
    """The table the node is stored in (a Delta URI or an Iceberg
    identifier), or None if it is not stored."""
    recomputed: str | None = None
    """Why the node is recomputed on every refresh instead of maintained,
    or None if it is maintained from changes (or not refreshed yet)."""
    touched: str | None = None
    """Why the node has no delta rules, when it is maintained by
    recomputing only the groups each batch touches (an aggregate, or a
    window's partitions or frames)."""
    framed: bool = False
    """The node recomputes window rows near the change, by their frames
    (touched frames)."""
    mode: str | None = None
    """How a batch changes the node: "delta rules", "state per group",
    "touched groups", "touched frames" or "recompute and diff"; None if it
    has not been refreshed in this process. `recomputed` or `touched` say
    why where it is not "delta rules" or "state per group"."""

    def __str__(self) -> str:
        if self.versions is None:
            text = f"{self.node}: not refreshed yet"
        else:
            text = f"{self.node}: " + ", ".join(f"{t}@v{n}" for t, n in self.versions.items())
        if self.stored:
            text += f"; stored in {self.stored}"
        if self.mode:
            text += f"; mode: {self.mode}"
        if self.recomputed:
            text += f"; recomputed ({self.recomputed})"
        if self.touched and self.framed:
            text += f"; touched frames recomputed (no delta rules: {self.touched})"
        elif self.touched:
            text += f"; touched groups recomputed (no delta rules: {self.touched})"
        return text


@dataclass
class Status:
    """Where each node of a group stands: returned by `Node.status` and
    `Group.status`. `str()` gives one line per node.

    Attributes:
        nodes: One `NodeStatus` per node, in the order they were given.
    """

    nodes: list[NodeStatus] = field(default_factory=list)

    def __str__(self) -> str:
        return "\n".join(str(s) for s in self.nodes)


class Group:
    """Nodes refreshed together; see `group`.

    Attributes:
        nodes: The nodes, in the order given.
    """

    def __init__(self, nodes: Sequence[Node]):
        bad = [n for n in nodes if not isinstance(n, Node) or isinstance(n, _Source)]
        if bad or not nodes:
            raise TypeError(f"group takes nodes (results of transforms), got {bad or 'none'}")
        self.nodes = list(nodes)

    def _order(self) -> list[Node]:
        """Every node to refresh: the members and the stored nodes they read,
        each once, upstream first."""
        order: list[Node] = []

        def visit(n: Node) -> None:
            if any(n is o for o in order):
                return
            for leaf in n._leaves():
                if isinstance(leaf, _Stored):
                    visit(leaf)
            order.append(n)

        for n in self.nodes:
            visit(n)
        return order

    def refresh(
        self,
        *,
        engine: Any = None,
        audit: bool = False,
        route: RouteKind | Literal["auto"] = "auto",
        unverified: bool = False,
        reproducible: Lenses | None = None,
        lineage: Any = None,
    ) -> Refresh:
        """Refresh every node against the same source versions (each
        source's latest when the refresh starts), sharing the stored nodes
        they read: each is refreshed and written once. See `Node.refresh`.

        Args:
            engine: What runs the plans: `"duckdb"`, `"polars"`, `"spark"`
                or a Spark session. Default None: the engine
                `SVERIFY_ENGINE` names, or else the only one installed.
            audit: Whether to compare every batch with recomputation before
                applying it. Default False.
            route: How each node's proof reaches `engine`; see
                `Node.refresh`.
            unverified: Refresh nodes whose contract is not proved anyway;
                see `Node.refresh`.
            reproducible: What a rerun must reproduce; see `Node.refresh`.
            lineage: Where to send OpenLineage run events; see
                `Node.refresh`.

        Returns:
            A `Refresh` with an entry for every node refreshed: the nodes and
            the stored nodes they read, each once, upstream first.

        Raises:
            sverify.errors.PreconditionError: A precondition on a source does
                not hold on its rows.
            sverify.errors.SchemaError: A source's schema changed in a way a
                contract cannot follow.
            sverify.errors.AuditError: With `audit`, a batch disagrees with
                recomputation; nothing was applied.
            sverify.errors.UnverifiedRunError: A node's contract is not
                proved; nothing was refreshed.
            sverify.errors.RouteError: A stored node is not determined up to
                row order, or no route takes a node's proof to `engine`;
                nothing was refreshed.
            sverify.errors.ConcurrentWriteError: Another writer committed
                to a sink during this refresh, at both of its tries, or
                another plan's state; the node's state moved on and
                the sink kept the other writer's rows. The next refresh
                replaces them with the node's state, or skips if the sink
                holds it already.
                Also where another job, at both tries, brought a stored node
                to other versions of a source than another node here reads:
                no node that reads it was written.
            sverify.errors.PostconditionError: Rows the node would write
                break a constraint the sink's table promises; nothing was
                committed.
            ValueError: A sink's table is out of step with the node, such as
                a delete of a row the table does not hold; nothing was
                committed.
        """
        from sverify._hooks import is_collecting

        if is_collecting():
            raise RuntimeError(
                "refresh() ran while sverify checked this file without running it "
                "(sverify check, sverify.cli.discover): run it under "
                '`if __name__ == "__main__":`, or with `sverify refresh <file>:<node>`'
            )
        if engine is None:
            engine = _engines.default()
        # The sources are asked for their versions before a pipeline is made.
        with _store.running_on(engine):
            order = self._order()
            # A `Source` keeps its last read, so nodes that share one take turns too (#6249).
            return alone(
                [*order, *_own_sources(order)],
                lambda: self._refresh_on(
                    order, engine, audit, route, reproducible, unverified, lineage
                ),
                _inside_another,
            )

    def _refresh_on(
        self,
        order: Sequence[Node],
        engine: Any,
        audit: bool,
        route: RouteKind | Literal["auto"],
        reproducible: Lenses | None,
        unverified: bool,
        lineage: Any,
    ) -> Refresh:
        """`refresh` on `engine`, which the running call names (`running_on`)."""
        from sverify._hooks import PLANNED
        from sverify.io._common import ConcurrentWriteError

        # OpenLineage run events (#792): off unless `lineage` is given.
        runs = None
        if lineage is not None and lineage is not False:
            runs = _hooks.lineage().runs(lineage, order)
        done: list[StageRefresh] = []
        asked: list[Any] = []
        try:
            chosen = _routes(order, engine, route, reproducible, unverified)
            if (planned := PLANNED.get()) is not None:
                planned()
            asked = _own_sources(order)
            for src in asked:
                src._at_cursors = {}  # one `restore` for each cursor, whoever asks
            _drop_torn(order)
            for n in order:
                if isinstance(n, _Stored) and n._stage is None:
                    _continue_versions(n)
            try:
                self._refresh_nodes(order, engine, audit, chosen, runs, done)
            except ConcurrentWriteError as e:
                # Another job committed after this one had read the sink: read the
                # sink and then the sources again, once (ruling 567).
                if e._final:
                    raise
                _log.info("%s; trying once more", e)
                first, done = done, []
                try:
                    self._refresh_nodes(order, engine, audit, chosen, runs, done)
                finally:
                    done = _both_tries(first, done)
            return Refresh(done)
        except BaseException as e:
            if runs is not None:
                runs.fail(e)
            if (oom := _store.memory_limit_error(e, "refresh", engine)) is not None:
                _keep_refreshed(oom, done)
                raise oom from e
            _keep_refreshed(e, done)
            raise
        finally:
            for src in asked:
                src._at_cursors = None

    def _refresh_nodes(
        self,
        order: Sequence[Node],
        engine: Any,
        audit: bool,
        chosen: Mapping[int, Route],
        runs: Any,
        done: list[StageRefresh],
    ) -> None:
        """Note each sink's record, read the sources, then refresh each node of `order`; its
        entry goes to `done`."""
        for n in order:
            if isinstance(n, _Stored):
                n.sink._note()
        pins = _pins(order)
        if _start_over(order):
            for n in order:
                if isinstance(n, _Stored) and n._stage is None:
                    _continue_versions(n)
            pins = _pins(order)
        waiting: dict[int, str] = {}
        for n in order:
            blocked = [leaf.name for leaf in n._leaves() if id(leaf) in waiting]
            if blocked:
                # A stored node it reads has no state yet: it was held.
                entry = StageRefresh(n.name, None, held=f"waiting for {', '.join(blocked)}")
                waiting[id(n)] = n.name
                done.append(entry)
                if _log.isEnabledFor(logging.INFO):
                    _log.info("%s", entry.summary())
                if runs is not None:
                    runs.start(n)
                    runs.complete(n, entry)
                continue
            if runs is not None:
                runs.start(n)
            try:
                entry = n._refresh(pins, engine, audit, chosen.get(id(n)))
            except RefusedAtRun as e:
                before = [d.node for d in done if d.write and d.write.mode != "skipped"]
                written = f". Written before it in this refresh: {', '.join(before)}"
                raise RefusedAtRun(
                    f"{n.name}: {e.why}. Nothing of it was written{written if before else ''}"
                ) from e
            _repin(pins, order)
            if runs is not None:
                runs.complete(n, entry)
            if entry.held is not None and n._stage is None:
                waiting[id(n)] = n.name
            done.append(entry)
            if _log.isEnabledFor(logging.INFO):
                _log.info("%s", entry.summary())
            if isinstance(n, _Stored):
                n._wrote = entry.write
                if entry.write and _read_beside_its_sources(n, order):
                    pins[id(n)] = n._version_to_read(beside_sources=True)

    def status(self) -> Status:
        """Where each node stands (`Node.status`).

        Returns:
            A `Status` with one `NodeStatus` per node of the group (not the
            stored nodes they read, unless they are in the group).
        """
        out = Status()
        for n in self.nodes:
            stage = n._stage
            if stage is not None and stage.pipe.torn:
                stage = None  # it holds the state of no version
            stored = None
            if isinstance(n, _Stored):
                stored = getattr(n.sink, "location", n.name)
            out.nodes.append(
                NodeStatus(
                    n.name,
                    None if stage is None else stage.view.versions,
                    stored,
                    None if stage is None else _recomputed(stage.view),
                    None if stage is None or stage.view.touched is None else stage.view.fallback,
                    stage is not None and stage.view.strategy == "touched frames",
                    None if stage is None else stage.view.strategy,
                )
            )
        return out


def _requires_text(pre: Sequence[Discharged], on: str) -> list[str]:
    """How a summary says its preconditions were established: checked on
    `on`, with how many were proved from the trusted metadata."""
    meta = sum(p.trusted for p in pre)
    if meta < len(pre):
        return [f"requires checked on {on}" + (f" ({meta} proved from metadata)" if meta else "")]
    return ["requires proved from metadata"] if pre else []


def _write_text(w: SinkWrite) -> str:
    """A commit in the summary's words: "merge v5: +2 −0", or "already
    committed" where the sink held the state."""
    if w.mode == "skipped":
        return "already committed"
    at = "" if w.version is None else f" v{w.version}"
    return f"{w.mode.replace('_', ' ')}{at}: +{w.inserts} −{w.deletes}"


def _held_text(h: Held, stage: _Stage | None) -> str:
    """Why a stage holds, and where it stays."""
    at = (
        "it has no state yet"
        if stage is None
        else "it stays at " + ", ".join(f"{t}@v{n}" for t, n in stage.view.versions.items())
    )
    return f"{h.error} ({h.policy}); nothing was committed, {at}"


def _fired_text(check: str, stage: _Stage | None, broken: str = "") -> str:
    """Why a stage holds when a run-time check fired (and the assumed
    preconditions the batch breaks, where sverify's own check fired), and
    where it stays."""
    at = (
        "it has no state yet"
        if stage is None
        else "it stays at " + ", ".join(f"{t}@v{n}" for t, n in stage.view.versions.items())
    )
    why = f"; the batch breaks an assumed precondition, {broken}" if broken else ""
    return f"a run-time check fired: {check}{why}; nothing was committed, {at}"


def _write_quarantine(
    node: Node, stage: _Stage, target: Sink, held: Mapping[str, Quarantined]
) -> None:
    """Write the rows `held` to `target`, unless it has them under the record of the
    node's state, by its epoch. The rows are compared as well: other conditions, or
    another writer, may have left others under the same record (#4314)."""
    name = node.name
    versions = {**stage.view.versions, **stage.pipe.ahead}
    record = _quarantine.record(name, sum(versions.values()), versions)
    before, at = stage.aside or (None, None)
    if held == stage.aside_held and (at == record or not stage.pipe.quarantined):
        return  # the second: emptied, and nothing sets rows aside
    rows = _quarantine.table_rows(name, held)
    if before is not None and at == record and _quarantine.same_rows(before, rows):
        stage.aside_held = dict(held)
        return
    sink = node.sink if isinstance(node, _Stored) else None
    if sink is not None and sink._unread_plan(stage.view, sink.contract()) is not None:
        return  # another job's by now: `_commit` raises, or this job's commit came before it
    if (why := _not_ours(node, target)) is not None:
        raise ValueError(
            f"{name}: the quarantine table can't go to {target.location}, which holds another "
            f"table: {why}. Nothing was written, there or to the sink. Name a table of the "
            "node's own with `.write(sink, quarantine=...)`, pass `quarantine=False` to keep the "
            "rows in memory, or move that table away"
        )
    target._write_quarantine(rows, record)
    stage.aside, stage.aside_held = (rows, record), dict(held)


def _not_ours(node: Node, target: Sink) -> str | None:
    """Why `target` isn't the quarantine table of `node` (`_quarantine.not_ours`)."""
    found = target._found_quarantine()
    beside = isinstance(node, _Stored) and node._quarantine_beside
    return None if found is None else _quarantine.not_ours(found, node.name, beside)


def _seed(
    pipe: Pipeline, node: Node, target: Sink | None, resume: Stored | None
) -> tuple[pa.Table, dict[str, Any]] | None:
    """Rows an earlier run set aside, read back from `target`, so that the
    first load keeps when and at which version they were set aside, and the rows
    themselves where the source no longer returns them (ruling 625)."""
    read = target._read_quarantine() if target is not None else None
    if target is None or read is None or _not_ours(node, target) is not None:
        return None  # another node's: the write refuses to replace it
    rows, record = read
    at = record.get("sources", {})
    for r in rows.to_pylist():
        src = r["source"]
        if src not in pipe.sources:
            continue
        q = pipe.seed.setdefault(src, Quarantined(pipe.con.schema(src)))
        row = _quarantine.decode_row(r["row"])
        state, now = at.get(src, r["source_version"]), pipe.versions[src]
        fresh = 0
        if resume is not None and state > now:
            # Written before the sink, and the job stopped between the two.
            if r["conditions"] and r["source_version"] > now:
                fresh = r["copies"]  # set aside by the batch that the sink lacks
            pipe.ahead[src] = now = state
        gone = r["reason"] == _quarantine.DELETED and not r["conditions"]
        deleted = r["copies"] if gone else 0
        if deleted and state <= now and src not in pipe.ahead:
            continue  # this job's state is past the delete
        # A job that stopped may have counted further than this one.
        version = min(r["source_version"], state, now)
        e = _quarantine.Entry(
            row, r["copies"], r["conditions"], r["reason"], version, r["quarantined_at"]
        )
        e.let_go, e.deleted, e.fresh = 0 if e.conditions else e.copies, deleted, fresh
        k = _quarantine._key(row)
        if (other := q.entries.get(k)) is not None:  # some copies are let go, or fresh
            why = e if e.conditions and (other.fresh or not other.conditions) else other
            e = replace(
                why,
                copies=e.copies + other.copies,
                let_go=e.let_go + other.let_go,
                deleted=e.deleted + other.deleted,
                fresh=e.fresh + other.fresh,
            )
        q.entries[k] = e
    return read


def _recomputed(view: IncrementalView) -> str | None:
    """Why a view is recomputed and diffed on every batch, or None."""
    if not view.recomputed:
        return None
    return view.cause


def _inside_another() -> Exception:
    """Why a refresh inside another one doesn't wait for another thread (ruling 624)."""
    from sverify.io._common import ConcurrentWriteError

    e = ConcurrentWriteError(
        "refresh() was called inside another refresh, for a node or a source that "
        "another thread is refreshing. Waiting for it here could last forever. "
        "Refresh the inner node before or after the outer one"
    )
    e._final = True  # or the outer refresh runs the source's function again
    return e


def _own_sources(order: Sequence[Node]) -> list[Any]:
    """The `sverify.io.Source`s that the nodes of `order` read."""
    from sverify.io._source import Source

    found = {
        id(leaf.source): leaf.source
        for n in order
        for leaf in n._leaves()
        if isinstance(leaf, _Source) and isinstance(leaf.source, Source)
    }
    return list(found.values())


def _pins(order: Sequence[Node]) -> dict[int, int]:
    """The latest version of each source the nodes of `order` read. A source is
    read once, so that all of them are computed from the same read."""
    pins: dict[int, int] = {}
    read: dict[int, int] = {}
    for n in order:
        for leaf in n._leaves():
            if isinstance(leaf, _Source) and id(leaf) not in pins:
                source = leaf.source
                if id(source) not in read:
                    read[id(source)] = source.latest()
                pins[id(leaf)] = read[id(source)]
    return pins


def _read_beside_its_sources(stored: Node, order: Sequence[Node]) -> bool:
    """Whether a node of `order` reads `stored`, and one that `stored` isn't
    computed from reads a source of it by another way: the two need one state."""

    @functools.cache
    def reads(n: Node) -> tuple[set[int], set[int]]:
        """The sources that `n` is computed from but through `stored`, and the nodes."""
        sources, nodes = set[int](), {id(n)}
        for leaf in n._leaves():
            if isinstance(leaf, _Source):
                sources.add(id(leaf.source))
            elif leaf is not stored:
                more = reads(leaf)
                sources, nodes = sources | more[0], nodes | more[1]
        return sources, nodes

    own, above = reads(stored)
    others = [n for n in order if id(n) not in above]
    return any(stored in n._leaves() for n in others) and any(own & reads(n)[0] for n in others)


def _repin(pins: dict[int, int], order: Sequence[Node]) -> None:
    """Follow a source that a node's commit numbered anew (`_align`: another
    job recorded the same contents at a higher version, or others at this one).
    The rows are the same, and it serves its latest number alone. A stored node
    may be one that others read from memory (`_Kept`)."""
    for n in order:
        for leaf in n._leaves():
            src = leaf.source if isinstance(leaf, _Source) else leaf._reader  # type: ignore[attr-defined]
            number = getattr(src, "_number", None)
            if id(leaf) in pins and number is not None:
                pins[id(leaf)] = number() or pins[id(leaf)]


def _restarts(leaves: Sequence[Node]) -> dict[str, int]:
    """How often each source with a cursor among `leaves` started over."""
    return {
        leaf.name: n
        for leaf in leaves
        if isinstance(leaf, _Source) and (n := getattr(leaf.source, "_restarts", None)) is not None
    }


def _may_hold_more(node: Node) -> bool:
    """Whether the sink of `node` may hold rows that can't be computed again:
    the node drops final buckets, or did, or a source of it forgets rows, or
    a stored node it reads may hold more in the same way (ruling 525, R2)."""
    leaves = node._leaves()
    if node._stage is not None:
        view = node._stage.view
        if view._retires() or view.past_retention is not None:
            return True
    return _inputs_may_lack(leaves)


def _inputs_may_lack(leaves: Sequence[Node]) -> bool:
    """Whether `leaves` may no longer give rows that a node was computed from: a
    source forgets rows, or `_upstream_may_hold_more`."""
    if any(isinstance(leaf, _Source) and forgets(leaf.source) for leaf in leaves):
        return True
    return _upstream_may_hold_more(leaves)


def _upstream_may_hold_more(leaves: Sequence[Node]) -> bool:
    """Whether a stored node of this job among `leaves`, or one it reads, may
    hold or have held rows that can't be computed again: its record names final
    buckets, or `_may_hold_more`. A table of another job is a source."""
    for leaf in leaves:
        if isinstance(leaf, _Stored):
            record = leaf.sink._record()
            if (record is not None and record.retention is not None) or _may_hold_more(leaf):
                return True
    return False


def _only_copy(node: _Stored) -> bool:
    """Whether the sink of `node` may hold rows that nothing can give back:
    it keeps retired rows, can't be read back, and the sources may have lost
    them (`_may_hold_more`). Computed again, the node would replace them."""
    sink = node.sink
    return sink.keeps_retired and not sink._reads_back() and _may_hold_more(node)


def _start_over(order: Sequence[Node]) -> bool:
    """Drop the state of every node of `order` that must start over, as a new
    process would, and say whether there is one (#4315, ruling 526).

    Two jobs number their reads of a source with a cursor (`from_files`,
    `from_query`) independently: at one version, either may have read rows the
    other hasn't. Where another job wrote a node's sink from another read, the
    source starts over, and with it every node built on what it had read. Each
    resumes from its own sink, whose record has the cursor to read on from, so
    no row that either job read is lost.

    A node also starts over where another job's commit is in its sink and final
    buckets keep it from replacing the rows (`Sink._final_elsewhere`, #5864).

    Raises:
        ConcurrentWriteError: The sink keeps retired rows and can't be read
            back, so nothing can start from it, and a replacement would drop
            those that the sources no longer have (`_may_hold_more`).
    """
    from sverify.io._common import ConcurrentWriteError
    from sverify.io._source import Source

    again: set[int] = set()
    for n in order:
        if not isinstance(n, _Stored) or n._stage is None:
            continue
        view, sink = n._stage.view, n.sink
        final = sink.keeps_retired and sink._final_elsewhere(view, sink._newest(view))
        sources = [
            leaf.source
            for leaf in n._leaves()
            if isinstance(leaf, _Source) and isinstance(leaf.source, Source)
        ]
        if not final and not (sources and sink._other_job(view)):
            continue
        if _only_copy(n):
            names = ", ".join(sorted(s.name for s in sources))
            raise ConcurrentWriteError(
                f"{n.name}: another job wrote the sink {sink.location}"
                + ("" if final else f", from another read of {names}")
                + ". Nothing was written: the sink "
                "keeps retired rows that the sources may no longer have, and can't be read back, "
                "so this job can't go on from it. Let one job alone write such a sink, or "
                "implement source() and set writes_atomically = True on its class"
            )
        if final:
            again.add(id(n))
        for src in sources:
            src._start_over()
    dropped = False
    for n in order:
        # A run of other nodes may have started a source over, too.
        if n._stage is None:
            continue
        if id(n) in again or n._stage.restarts != _restarts(n._leaves()):
            written = "its sink" if id(n) in again else "a sink of its source"
            _drop(n, f"another job wrote {written}")
            dropped = True
    return dropped


def _drop(node: Node, why: str) -> None:
    """Drop the state of `node`, which starts over as in a new process."""
    node._again = why
    node._stage = None  # last: stopped before it, the node is dropped again


def _loses_rows(node: _Stored, view: IncrementalView) -> bool:
    """Whether `node`, computed again as a restarted job would, may lose rows that
    its sink alone has. Of the sink's final buckets its record says whether the
    sources had expired rows; the write asks the same (`refuse_unread_final`)."""
    sink = node.sink
    if not sink.keeps_retired or sink._reads_back() or (record := sink.contract()) is None:
        return False
    return may_have_expired(view, sink, record) or _inputs_may_lack(node._leaves())


def _drop_torn(order: Sequence[Node]) -> None:
    """Drop the state of every node of `order` that a step left part-way done
    (`Pipeline.torn`, #6089): it resumes from its sink, or is computed again.

    Raises:
        SinkKept: The sink may have the only copy of some rows (`_loses_rows`).
    """
    for n in order:
        if n._stage is None or not n._stage.pipe.torn:
            continue
        if isinstance(n, _Stored) and _loses_rows(n, n._stage.view):
            record, restart = n.sink.contract(), ""
            # Else a restarted job may replace rows that a source forgot (#6429).
            if record is not None and may_have_expired(n._stage.view, n.sink, record):
                restart = (
                    " If no source has a new version since the sink's last commit (a vacuum or a "
                    f"compaction makes one too), restart the job: {n.name} goes on from there. A "
                    "node that reads it raises if the job doesn't have every final bucket."
                )
            raise SinkKept(
                f"{n.name}: an earlier refresh stopped part-way, so the job no longer knows what "
                f"the sink {n.sink.location} holds. Nothing was written: the sink keeps retired "
                "rows that the sources may no longer have, and can't be read back, so the node "
                f"would replace them.{restart} To compute it from what is left, write the node to "
                "a new sink and keep this one as the record, or implement source() and set "
                "writes_atomically = True on its class"
            )
        _drop(n, "the last refresh stopped part-way")


def _continue_versions(node: _Stored) -> None:
    """The sources of a stored node's stage whose versions restart with the
    process (`sverify.io.Source`) start at the versions and cursors its
    sink recorded, if they can restore their table there; else they number
    their versions above, so that its epochs keep growing and it writes
    exactly once. A source that cannot restore restores by the content
    digest the sink recorded (#889). Each keeps what came after that version
    until the node has resumed, whatever other nodes commit first (#5356)."""
    from sverify.io._common import UNRECORDED, refuse_removed_flight

    resumes: dict[str, Any] = {}
    for leaf in node._leaves():
        src = leaf.source if isinstance(leaf, _Source) else leaf._reader  # type: ignore[attr-defined]
        if hasattr(src, "_resume_after"):
            resumes[leaf.name] = src
    contract = None
    if resumes:
        own = node.sink.contract()
        node.sink._seen = {} if own is None else own.cursors
        contract = node.sink._record(own)
    if contract is None:
        return
    cursors = getattr(contract, "cursors", {})
    digests = getattr(contract, "digests", {})
    for name, src in resumes.items():
        if (version := contract.sources.get(name)) is None:
            continue
        fingerprint = getattr(src, "_fingerprint", None)
        refuse_removed_flight(
            node.sink.location, contract, name, fingerprint() if fingerprint else None
        )
        cursor = cursors.get(name, UNRECORDED)
        src._resume_after(version, cursor, digest=digests.get(name))
        if hasattr(src, "_awaits"):  # not a stored node held in memory (`_Kept`)
            # At the version it will resume from, whatever its record's number.
            restored = src._restored_as(cursor)
            src._awaits(node, version if restored is None else restored)


def _proof(node: Node) -> Report | None:
    """The report of the contract that made the node's result, if any."""
    prov = _lookup(node._query()._expr.op())
    return None if prov is None else prov.report


def _chain(node: Node) -> list[Provenance]:
    """The provenances whose reports a refresh of `node` checks: its own,
    then those of the contracted nodes fused into its stage, transitively
    (`Provenance.upstream`; ruling 492 A1). A stored node it reads is a stage
    of its own, with its own chain."""
    prov = _lookup(node._query()._expr.op())
    return [] if prov is None else _fused(prov)


def _route(
    prov: Provenance,
    name: str,
    engine: Any,
    route: RouteKind | Literal["auto"],
    needed: Lenses | None,
    unverified: bool,
) -> Route:
    """The route of one report of a stage to `engine`: refused unless proved,
    or with `unverified`, or `on_unproved="warn"` on its transform (#690);
    then the engine's version range (D70) and a route that takes the proof
    to the engine. `name` names it in the refusal and the warning."""
    from sverify import routes
    from sverify.report import UnverifiedRunError

    report = prov.report
    e = routes.engine_name(engine)
    need_profile(e)
    warns = not unverified and getattr(prov.transform, "on_unproved", None) == "warn"
    verified = routes.verified(report)
    # "warn" accepts a contract that isn't proved, not an engine that no route reaches.
    if (unverified and routes.no_route(report, e)) or ((unverified or warns) and not verified):
        routes.refuse_unreproducible(report, e, needed, f"{name}: ", checks_margins=True)
        chosen = routes.unverified(report, engine)
        why = " (on_unproved='warn')" if warns else ""
        warnings.warn(
            f"refreshing {name} on {e} unverified{why}: {chosen.why}",
            routes.UnverifiedRunWarning,
            stacklevel=6,
        )
        return chosen
    try:
        chosen = routes.choose(
            report, engine, route, reproducible=needed, version=routes.run_version(engine)
        )
    except routes.EngineVersionError as err:
        if not unverified:
            raise
        # A proved plan on a version outside the range (D70), as `Report.run`.
        routes.refuse_unreproducible(report, e, needed, f"{name}: ", checks_margins=True)
        chosen = routes.unverified(report, engine, str(err))
        warnings.warn(
            f"refreshing {name} on {e} unverified: {chosen.why}",
            routes.UnverifiedRunWarning,
            stacklevel=6,
        )
        return chosen
    if chosen.refused:
        ways = "refresh(unverified=True)"
        if not verified:
            ways += ", or on_unproved='warn' on the transform,"
        why = chosen.why.replace("run(..., unverified=True) runs", f"{ways} runs")
        refused = replace(chosen, why=f"{name}: {why}")
        if not verified:
            raise UnverifiedRunError(report, refused)
        raise routes.RouteError(refused)
    return chosen


def _status(n: Node, route: Route | None) -> ProofStatus:
    """`StageRefresh.status`: the worst over the reports of `n`'s stage. The
    reports are enough. Every node that refreshes has one, a plain function's
    too, and a stage that reads a condition an earlier step didn't prove
    (`Provenance.unproved_links`) is refused by `view_contract`."""
    standing = {prov.report._standing for prov in _chain(n)}
    if route is None or route.taken == "unverified" or "not_proved" in standing:
        return "unverified"
    return "checked" if "checked" in standing else "proved"


@_stages.staged("plan")
def _routes(
    order: Sequence[Node],
    engine: Any,
    route: RouteKind | Literal["auto"],
    reproducible: Lenses | None = None,
    unverified: bool = False,
) -> dict[int, Route]:
    """Each node's route to `engine` (by `id`), checked before anything runs.

    Every report of a node's stage is checked: its own, and those of the
    contracted nodes fused into it (`_chain`, ruling 492), so storing a node
    or not changes no refusal. A report that is not proved, or whose
    engine's version is outside its profile's range (D70), is refused, or,
    with `unverified`, runs by the route `"unverified"` with a warning. What
    a rerun must reproduce (D20): a stored node's sink commits each epoch
    once, so it needs the sink's `reproducible` (rows as a multiset, doubles
    within the plan's bound, by default), and `reproducible` too where the
    refresh states one (ruling 499); another node needs `reproducible`, or
    nothing. Where
    a stage needs anything, a report fused into it must be reproduced
    exactly, its rows as the stage asks: the stage's proof reads it as one
    fixed table (ruling 492 B3). The engine's run-to-run variation must
    refine it, on every route.

    The stage's route is its own report's; where a fused report runs
    unverified, the stage runs by `"unverified"` with that report's reason.
    Its class is the worst over the chain's reports, and its evidence and
    rerun evidence are "proved" only where every report's is (amendment B).
    The record is about each step: each equals what the portable semantics
    allows on the values it reads, up to the lenses. It is no bound on the
    stage's result against the portable value of the whole pipeline."""
    out: dict[int, Route] = {}
    with _engine_settings.read_once():
        for n in order:
            if (chosen := _stage_route(n, engine, route, reproducible, unverified)) is not None:
                out[id(n)] = chosen
    return out


def _stage_route(
    n: Node,
    engine: Any,
    route: RouteKind | Literal["auto"],
    reproducible: Lenses | None,
    unverified: bool,
) -> Route | None:
    """The route of `n`'s stage (`_routes`): its own report's, with its
    fused reports'; None for a stage with no contract."""
    chain = _chain(n)
    if not chain:
        return None
    from sverify import routes

    stage = _display(n)
    asks = _asks(n, reproducible)
    tested = False
    if not any(where for where, _ in asks):
        needed = asks[0][1] if asks else None
        own = _route(chain[0], stage, engine, route, needed, unverified)
    else:
        # Each requirement under its own name, then the route with neither:
        # a refusal for another reason (not proved, the engine's version)
        # names no requirement (ruling 499).
        e = routes.engine_name(engine)
        for where, ask in asks:
            with _on_sink(where):
                got = routes.refuse_unreproducible(
                    chain[0].report,
                    e,
                    ask,
                    f"{stage}{where}: ",
                    checks_margins=True,  # the refresh does: `_check_margins`
                )
            tested = got == "tested" or tested
        own = replace(
            _route(chain[0], stage, engine, route, None, unverified),
            reproducible=asks[0][1],  # the sink's, or the finer one
            rerun_evidence="tested" if tested else "proved",
        )
    # A fused report is reproduced exactly, its rows as the stage asks: the
    # stage's proof reads it as one fixed table (ruling 492 B3). The row
    # orders are a chain, so the finer of the requirements' meets both.
    exact = None
    for _, ask in asks:
        rows = Lenses(rows=ask.rows)
        exact = rows if exact is None or rows.refines(exact) else exact
    fused: list[tuple[str, Route]] = []
    for prov in chain[1:]:
        name = f"{prov.transform.name} (fused into {stage})"
        r = _route(prov, name, engine, route, None, unverified)
        if exact is not None:
            tested = _reproduced(prov, name, engine, exact) != "proved" or tested
        if r.taken == "unverified" and own.taken != "unverified":
            own = replace(r, why=f"{name}: {r.why}")
        fused.append((name, r))
    # The stage's rerun evidence is "proved" only where its whole chain's is (B6).
    if tested and own.rerun_evidence == "proved":
        own = replace(own, rerun_evidence="tested")
    if own.cls is None or not fused:
        return own
    from sverify import routes

    e = routes.engine_name(engine)
    return _with_chain(own, fused, [routes.verdict(p.report, e) for p in chain])


_SINK_ASKS = ", as its sink's reproducible asks"


def _asks(n: Node, reproducible: Lenses | None) -> list[tuple[str, Lenses]]:
    """What a rerun of `n`'s stage must reproduce, each with who asks it
    (ruling 499): a stored node meets its sink's `reproducible` and the
    refresh's, both; another node the refresh's. Where one refines the
    other the finer one alone is checked. Who asks is named (non-empty)
    only where the refresh states a value beside a sink's."""
    sink = getattr(n.sink, "reproducible", PLAN_BOUND) if isinstance(n, _Stored) else None
    if sink is None or reproducible is None:
        ask = sink if reproducible is None else reproducible
        return [] if ask is None else [("", ask)]
    both = [(_SINK_ASKS, sink), (", as refresh(reproducible=...) asks", reproducible)]
    if sink.refines(reproducible):
        return both[:1]
    return both[1:] if reproducible.refines(sink) else both


@contextlib.contextmanager
def _on_sink(where: str) -> Iterator[None]:
    """A refusal under a sink's `reproducible` says that the value goes on
    the sink (ruling 499 A4)."""
    from sverify import routes

    try:
        yield
    except routes.RouteError as err:
        if where != _SINK_ASKS:
            raise
        r = err.route
        raise routes.RouteError(
            replace(
                r, why=f"{r.why}; state it on the sink, whose reproducible= a refresh only adds to"
            )
        ) from None


def _with_chain(
    own: Route,
    fused: Sequence[tuple[str, Route]],
    verdicts: Sequence[Mapping[str, Any] | None],
) -> Route:
    """The stage's route `own` with its fused reports' routes (ruling 492
    amendments B and C): the worst class over the chain; `bound_proved`
    where every report with a bound has it proved; the shims, facts and
    warnings each once. The evidence is the checker's rule over the chain's
    `verdicts`, as for one plan (`_evidence`). Where a fused report has lenses, the coarsest
    lenses over the chain and no bound: a fused report's bound is its own
    plan's, and the steps after it read that value (D3)."""
    from sverify.routes import CLASSES

    routes = [own, *(r for _, r in fused if r.cls is not None)]
    notes = [w for r in routes for w in r.warnings]
    for name, r in fused:
        if r.taken is not None and r.taken != own.taken:
            notes.append(f"{name} takes the route {r.taken}")
        if r.lenses is not None and r.lenses.floats != "exact":
            notes.append(
                f"{name} is within its own plan's bound of the portable value; "
                "the steps after it read that value"
            )
    shims = dict(zip(own.shims, own.shim_texts, strict=False))
    for r in routes[1:]:
        for shim, text in zip(r.shims, r.shim_texts, strict=False):
            shims.setdefault(shim, text)
    proved = [r.bound_proved for r in routes if r.bound_proved is not None]
    out = replace(
        own,
        cls=max((r.cls for r in routes if r.cls), key=CLASSES.index),
        evidence=own.evidence and _evidence([own, *(r for _, r in fused)], verdicts),
        bound_proved=all(proved) if proved else None,
        shims=tuple(shims),
        shim_texts=tuple(shims.values()),
        engine_facts=tuple(dict.fromkeys(f for r in routes for f in r.engine_facts)),
        kept_checks=tuple(dict.fromkeys(c for r in routes for c in r.kept_checks)),
        warnings=tuple(dict.fromkeys(notes)),
    )
    observed = [r.lenses for r in routes if r.lenses is not None]
    if any(r.lenses is not None for _, r in fused):
        lenses = observed[0]
        for other in observed[1:]:
            lenses = _coarsest(lenses, other)
        out = replace(out, lenses=replace(lenses, bound=None))
    return out


def _evidence(routes: Sequence[Route], verdicts: Sequence[Mapping[str, Any] | None]) -> Evidence:
    """The evidence of a stage's chain, as the checker gives one plan's
    (`engineJson` in `SubstraitLean/Realize.lean`, ruling 492 E3): "proved"
    where every report's route is; a report without a verdict on the engine is "tested"."""
    known = all(v is not None for v in verdicts)
    return "proved" if known and all(r.evidence == "proved" for r in routes) else "tested"


def _coarsest(a: Lenses, b: Lenses) -> Lenses:
    """The coarsest of two lenses, component by component: what either
    ignores. Doubles: the coarser tolerance where one refines the other,
    else the plan's bound."""
    from sverify.observation import _COMPONENTS, Within

    fields: dict[str, Any] = {}
    for name, levels in _COMPONENTS:
        x, y = getattr(a, name), getattr(b, name)
        if name != "floats":
            fields[name] = max(x, y, key=levels.index)
        elif x == y or y == "exact":
            fields[name] = x
        elif x == "exact":
            fields[name] = y
        elif isinstance(x, Within) and isinstance(y, Within) and (x.refines(y) or y.refines(x)):
            fields[name] = y if x.refines(y) else x
        else:
            fields[name] = "plan"
    return Lenses(**fields)


def _reproduced(prov: Provenance, name: str, engine: Any, exact: Lenses) -> Evidence:
    """The rerun evidence of a report fused into a stored stage, which a
    rerun on `engine` must reproduce exactly (`exact`, ruling 492 B3), as
    the checker decides it (`routes.reproducibility`); else a `RouteError`
    that says what varies and how to fix it (B5)."""
    from sverify import routes

    e = routes.engine_name(engine)
    got = routes._rerun(prov.report, e, exact)
    if isinstance(got, str):
        varies = [got]
    else:
        varies = [_varies(p) for p in got.get("problems", ())]
        if not varies:
            return "proved" if got.get("evidence") == "proved" else "tested"
    t = prov.transform.name
    why = (
        f"{name}: a rerun must give the same {t}, exactly, as the stage reads it as one fixed "
        f"table, and on {e} {'; '.join(varies)}; write {t} to a sink of its own "
        f"(`.write(sink)`), whose table fixes its values. {SPLIT}"
    )
    raise routes.RouteError(
        routes.Route(
            e,
            None,
            prov.report.semantics,
            why,
            prov.report.deterministic,
            cls="refused",
            reproducible=exact,
        )
    )


def _varies(p: Mapping[str, Any]) -> str:
    """What varies between two runs, from a problem of the checker's rerun
    check (`Realize.rerunCheck`), without the lenses that would accept it:
    a fused node's are fixed."""
    from sverify import observation, routes

    code = p.get("code")
    if code == "not_determined":
        return "its result is not determined up to row order"
    if code == "class_picks":
        return "the zero or NaN its plan picks varies with the engine's order"
    if code == "threshold":
        return "it decides rows, their order or a rounding on a double the engine rounds"
    where = routes._where(p.get("group"), p.get("option", ""))
    if code == "rerun_missed":
        return f"two runs agree on {where} only up to {observation.from_json(p['observed'])}"
    if code == "rerun_open":
        return f"a rerun may give another kind of value at {where} (NULL or NaN against a number)"
    if code == "rerun_unknown":
        return f"nothing states what two runs give at {where}"
    if code in ("unbounded", "not_met"):
        return f"{p['column']} varies between runs at {where}"
    return f"{where}: {code}"


def _made_by(n: Node) -> str | None:
    """The transform that made a stored node, where its name differs from
    the node's."""
    if isinstance(n, _Stored):
        made_by = getattr(n._query(), "name", None)
        if made_by and made_by != n.name:
            return made_by
    return None


def _display(n: Node) -> str:
    """How a refusal names a node: by the transform that made it, and, for
    a stored node, where it is stored."""
    if isinstance(n, _Stored):
        made = n._query()
        made_by = getattr(made, "name", None)
        if made_by and made_by != n.name:
            return f"{made_by} (stored as {n.name})"
    return n.name


def group(*nodes: Node) -> Group:
    """Several nodes to refresh together, against the same source versions:
    `sv.group(a, b).refresh()`. A stored node they share is refreshed and
    written once; `.status()` reports on each. If another job brings such a
    node to other versions in the meantime, the refresh reads the sources
    again and tries once more, then raises `ConcurrentWriteError`.

    Args:
        *nodes: The nodes to refresh together: results of transforms, stored
            or not (not sources).

    Returns:
        A `Group`, with `refresh` and `status`.

    Raises:
        TypeError: No nodes are given, or one is not a node (a source, or an
            Ibis table).

    Examples:
        Two outputs that read the same stored node, with `p` and `r` from
        the `Node` example:

        ```python
        @sv.transform()
        def customers(t):
            return t.select(t.customer)

        g = sv.group(r, p.pipe(customers))  # fan-out: p is piped twice
        result = g.refresh()  # paid is refreshed and written once
        [s.node for s in result.nodes]  # ['paid', 'doubled', 'customers']
        print(g.status())  # one line per node
        ```
    """
    return Group(nodes)


# -- building nodes ------------------------------------------------------------


def is_source(value: Any) -> bool:
    """A versioned table (`sverify.io`) rather than an Ibis table or a node."""
    return not isinstance(value, ir.Table | Node) and all(
        callable(getattr(value, m, None)) for m in ("snapshot", "changes", "latest", "schema")
    )


def wants_node(args: Sequence[Any], kwargs: dict[str, Any]) -> bool:
    """A transform called on these arguments builds a node."""
    return any(isinstance(v, Node) or is_source(v) for v in [*args, *kwargs.values()])


_SOURCE_NODES: weakref.WeakValueDictionary[int, _Source] = weakref.WeakValueDictionary()
"""Each source's node, by the source's `id`: the node holds its source, so
the `id` names that source for as long as the entry lives. Nothing is
written on the source, which may be immutable (#4938)."""


def _source_node(source: VersionedSource) -> _Source:
    """The node of a source: one per source while a node reads it, so that
    every transform reading it reads the same table."""
    node = _SOURCE_NODES.get(id(source))
    if node is None:
        node = _SOURCE_NODES[id(source)] = _Source(source)
    return node


def derive(transform: ContractedTransform, args: Sequence[Any], kwargs: dict[str, Any]) -> Node:
    """`transform` applied to sources and nodes: the contract is checked on
    their placeholder tables, and the result is a node."""
    inputs: list[Node] = []

    def lift(v: Any) -> Any:
        if isinstance(v, ir.Table):
            raise TypeError(
                f"{transform.name} mixes a node or source with an Ibis table: "
                "read the table through a source, e.g. sverify.io.StaticSource(table, name=...)"
            )
        if not isinstance(v, Node) and not is_source(v):
            return v
        node = v if isinstance(v, Node) else _source_node(v)
        if isinstance(node, _Derived) and (prov := _lookup(node._expr.op())) and prov.checked:
            raise ValueError(
                f"{node.name} checks {', '.join(label(c) for c in prov.checked)} on its "
                f"output at refresh (on_unproved='check'), which {transform.name} would "
                "fuse away: store it first, with .write(sink)"
            )
        inputs.append(node)
        return node._expr

    lifted_args = [lift(a) for a in args]
    lifted_kwargs = {k: lift(v) for k, v in kwargs.items()}
    tables: dict[str, Node] = {}
    for node in inputs:
        for leaf in [node] if isinstance(node, _Source | _Stored) else node._leaves():
            other = tables.setdefault(leaf.name, leaf)
            if other is not leaf:
                raise ValueError(
                    f"{transform.name} reads two tables named {leaf.name!r}: "
                    "give one of the sources or sinks another name (name=...)"
                )
    expr, _ = transform._build(lifted_args, lifted_kwargs, node=True)
    return _Derived(transform, expr, inputs)


_hooks.register_nodes(
    _hooks.NodeHooks(
        is_node=lambda v: isinstance(v, Node) or is_source(v),
        source_node=_source_node,
        derive=derive,
    )
)
