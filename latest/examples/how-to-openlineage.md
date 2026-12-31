# OpenLineage

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

A refresh emits an OpenLineage run per node, and `sverify.openlineage` reads what upstream jobs emitted. [OpenLineage](https://openlineage.io) is the standard for lineage and run events. Airflow, Spark and dbt emit it, and Marquez, DataHub, OpenMetadata and the cloud catalogs read it. The events follow spec 2-0-2, the spec of `openlineage-python` 1.55.0. The tests validate every event and facet against it ([tests/standards/](https://github.com/AlexanderNenninger/sverify/tree/v0.13.2/python/tests/standards/openlineage-1.55.0), [test_openlineage.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_openlineage.py)).

``` python
import tempfile

import pyarrow as pa
import sverify as sv
from ibis import _
from sverify import openlineage
from sverify.io import DeltaSink, StaticSource

lake = tempfile.mkdtemp()
shop_orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")

@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1000, sv.key("id")]},
    ensures=[_.amount > 10, _.amount < 1000, sv.key("id")],
)
def paid_orders(orders):
    return orders.filter(orders.amount > 10)

paid_sink = DeltaSink(f"{lake}/paid")
stored = shop_orders.pipe(paid_orders).write(paid_sink)
stored.refresh(lineage=openlineage.Lineage("events.jsonl", namespace="shop"))
```


# Choosing a target

The target is a file (JSON lines), `"console"`, a URL such as `"http://marquez:5000"`, or `True` for the OpenLineage client's configuration (`openlineage.yml`, `OPENLINEAGE_*`). With `sverify refresh --format json`, or another machine format, console events go to stderr, so stdout holds the refresh's document alone.

``` bash
# skip: needs a Marquez service
sverify refresh pipelines/orders.py:paid --lineage http://marquez:5000
```

Sverify sends nothing and opens no connection unless a refresh gets `lineage=` (`--lineage` on the command line). Three environment variables change what it sends:

- `OPENLINEAGE_DISABLED=true` turns lineage off again.
- `OPENLINEAGE_NAMESPACE` sets the jobs' namespace.
- `OPENLINEAGE_API_KEY` sets a bearer token (`api_key=` takes a [Secret](../reference/io.Secret.md#sverify.io.Secret)).

A target that fails warns with [openlineage.LineageWarning](../reference/openlineage.LineageWarning.md#sverify.openlineage.LineageWarning), and the refresh goes on.

The file, console and HTTP targets need nothing more. `lineage=True` reads the OpenLineage client's configuration (any of its transports, Kafka included) and needs `pip install 'sverify[openlineage]'`.


# Events

Each node is a job named after the node, and each refresh of it is a run. A run sends START, then one of these:

- COMPLETE;
- FAIL with the error, for a node held by a failed precondition or one that raised an exception;
- ABORT, for the nodes an earlier failure kept from running.

The run's inputs are the node's sources and the stored nodes it reads, at their versions. Each input carries the [schema](../reference/Node.schema.md#sverify.Node.schema), `dataSource` and [version](../reference/types.Reading.md#sverify.types.Reading.version) facets, and the preconditions checked on its rows as `dataQualityAssertions`.

The run's output is the node's sink. It carries [schema](../reference/Node.schema.md#sverify.Node.schema), `dataSource`, [version](../reference/types.Reading.md#sverify.types.Reading.version) and `outputStatistics`, the postconditions checked on the data as `dataQualityAssertions`, and two more facets:

- `columnLineage`, from the plan the checker proved: each output column with the input columns it is copied (`IDENTITY`), computed (`TRANSFORMATION`) or aggregated (`AGGREGATION`) from, and the columns that pick the rows (`FILTER`, `JOIN`, `GROUP_BY`, `SORT`, `WINDOW`).
- `sverify_contract`, a custom facet. It holds the node, the sha256 of its plan, each postcondition with its status ([proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), [checked](../reference/types.Postcondition.md#sverify.types.Postcondition.checked), `not_proved`), the preconditions, the route and class, the outcome, quarantined rows, and the proved plan exported to Substrait ([Exporting to Substrait](how-to-export.md#exporting-to-substrait)). `Lineage(plan=False)` leaves the plan out. The facet has a JSON schema, format 3 ([openlineage-contract-facet.schema.json](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/src/sverify/schemas/openlineage-contract-facet.schema.json)), served on the docs site at `https://alexandernenninger.github.io/sverify/schemas/openlineage-contract-facet/<format>.json`.

A COMPLETE run, and the FAIL run of a held node, also carry OpenLineage's standard `test` facet ([TestRunFacet](https://openlineage.io/docs/spec/facets/run-facets/test_run)), the shape dbt's integration uses for its tests. The facet holds one test per postcondition, named by its label. A proved postcondition passes. One checked on the data passes or fails with the run, and one neither proved nor checked is skipped. A key is a [unique](../reference/unique.md#sverify.unique) test and a row bound a [row_count](../reference/engines.Store.md#sverify.engines.Store.row_count) test. A row condition is a `custom_sql` test whose content is its SQL.

A refresh that raises sends FAIL with the exception's type and no `test` facet. It adds the exception's text only for sverify's own errors ([sverify.errors.SverifyError](../reference/errors.SverifyError.md#sverify.errors.SverifyError)), since another library's message may name a bucket, an endpoint or a catalog URI. `Lineage(trace=True)` adds the Python stack trace.

Datasets are named by OpenLineage's conventions:

- A Delta table in object storage is `s3://bucket` and its path.
- A local Delta table is `file` and its absolute path.
- An Iceberg table is `iceberg://<catalog>` and its identifier.
- Other sources are [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) and their name.


# Reading upstream lineage

`openlineage.read(path)` reads events from a JSON lines file (or a list of events). `openlineage.marquez(url, namespace, name)` reads a dataset from Marquez's API. `dataset(source)` gives what upstream jobs said of a source:

- [schema](../reference/Node.schema.md#sverify.Node.schema), as an Ibis schema.
- [version](../reference/types.Reading.md#sverify.types.Reading.version).
- `producer`, the job that wrote it.
- [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires): the postconditions of its `sverify_contract` facet that sverify proves again, for a downstream transform's [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires). The facet counts as proved only where it carries its exported plan and the checker proves that plan's postconditions (`sv.Report.from_substrait`). The facet writes each claim as a SQL condition over the dataset's [schema](../reference/Node.schema.md#sverify.Node.schema), and a claim becomes a precondition only where the checker proves it of that plan. A contract so chains across pipelines, repositories and teams, and each link is proved where it is used.
- [assertions](../reference/openlineage.Upstream.md#sverify.openlineage.Upstream.assertions): everything else, as checked evidence. These are other tools' `dataQualityAssertions` (a dbt test, a Great Expectations suite) and the claims of a facet sverify could not prove again ([why](../reference/types.Route.md#sverify.types.Route.why) says why).

Sverify reads a warehouse dataset's types as that warehouse names them, and knows the warehouse by the dataset's namespace. `INTEGER` is 64 bits in BigQuery (`bigquery`) and 32 in Postgres (`postgres://…`). In Snowflake (`snowflake://…`) it is a decimal of 38 digits, like every Snowflake integer, and `NUMBER(p, 0)` is a decimal of `p` digits (#3165). A Snowflake `NUMBER` without precision and scale is `unknown`, since the column may have any scale.

``` python
# Another pipeline, in another repository, reads what `shop` wrote.
upstream = openlineage.read("events.jsonl").dataset(paid_sink)

@sv.transform(requires={"paid": upstream.requires}, ensures=[_.doubled > 20])
def doubled_paid(paid):
    return paid.select(paid.id, doubled=paid.amount * 2)

print(upstream.verified, doubled_paid.verify(tables={"paid": upstream.schema}).verdict)
# True proved
```


# Verifying the SQL of other jobs

Sverify verifies the SQL another job ran, read from that job's OpenLineage events. A scheduler that emits these events already says which SQL ran and what it read. [Events.queries()](../reference/openlineage.Events.md#sverify.openlineage.Events.queries) returns each query a job ran over its input datasets. A query is the [sql](../reference/types.Needed.md#sverify.types.Needed.sql) job facet (the query and its [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect)) with the inputs' [schema](../reference/Node.schema.md#sverify.Node.schema) facets.

[sverify.verify](../reference/verify.md#sverify.verify) takes a [Query](../reference/openlineage.Query.md#sverify.openlineage.Query) as it takes a SQL string. The schema facets are the tables, and [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), `ensures` and `counterexamples` work as they do for a SQL string.

A Snowflake event may name a column's type without its precision and scale (`NUMBER`), as dbt's catalog does. Sverify refuses a query that uses such a column. Pass the query's text to `sv.sql(…, dialect="snowflake")` with the full types instead.

``` python
import sverify as sv
from sverify import openlineage

events = openlineage.read(
    [
        {
            "eventType": "COMPLETE",
            "job": {
                "namespace": "airflow",
                "name": "shop.big_orders",
                "facets": {
                    "sql": {
                        "query": "SELECT id, amount FROM public.orders WHERE amount > 10",
                        "dialect": "duckdb",
                    }
                },
            },
            "run": {"runId": "3f1c1f5e-0f6e-4d6e-9d0e-1b3a4c5d6e7f"},
            "inputs": [
                {
                    "namespace": "duckdb://shop.duckdb",
                    "name": "public.orders",
                    "facets": {
                        "schema": {
                            "fields": [
                                {"name": "id", "type": "INTEGER"},
                                {"name": "amount", "type": "INTEGER"},
                            ]
                        }
                    },
                }
            ],
            "outputs": [{"namespace": "duckdb://shop.duckdb", "name": "public.big_orders"}],
        }
    ]
)
(query,) = events.queries()
print(query.job, sv.verify(query).verdict)
# airflow/shop.big_orders proved
```

The facet's [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) picks the SQL front-end. Without one, the scheme of the input datasets' namespace picks it. A dialect no installed package lifts is refused by name, as is an input without a [schema](../reference/Node.schema.md#sverify.Node.schema) facet. dbt-ol writes that facet where `dbt docs generate` made `catalog.json`.

dbt-ol puts the facet on child jobs of the model's job. For those, [queries()](../reference/openlineage.Events.md#sverify.openlineage.Events.queries) takes the datasets of the parent run, and the select inside the `create table as` or `create view as` that the query wraps. A statement with no select over an input (`BEGIN`, `alter view`, a catalog lookup) is not a query. Spark's events do not reliably carry SQL, so Spark jobs are not read.


## Checking a scheduler's queries

Sverify runs no server. The scheduler emits the events, and a step in the scheduler's own pipeline or in CI checks them:

1.  Point the scheduler's transport at a file or at Marquez. dbt-ol and Airflow's OpenLineage provider take the transports of [the client](https://openlineage.io/docs/client/python/configuration), a `file` transport or `http` to Marquez, or both with the `composite` transport.
2.  After a run, read the events with `openlineage.read("events.jsonl")` or `openlineage.read("http://marquez:5000")`. The second lists the events the server received.
3.  Verify each query, and fail the step on a verdict that is not proved or on a refusal that matters:

``` python
# skip: needs a scheduler's events
for q in openlineage.read("events.jsonl").queries():
    report = sv.verify(q)
    print(q.job, report.verdict)
```

[The recorded events of a dbt-duckdb project](https://github.com/AlexanderNenninger/sverify/tree/v0.13.2/python/tests/openlineage_events/dbt_duckdb_project) and [the tests that verify them](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_openlineage.py) show the shape: two models and two tests, each a query that proves.


# Using Marquez and DataHub

The tests validate every emitted event and facet against OpenLineage's published JSON schemas and check a refresh's events against Marquez: the job, its input and output datasets, the completed run and the contract facet. `python/scripts/ci/marquez.sh start` runs Marquez 0.51.1 and its Postgres in containers, with the API on port 5000. Then `SVERIFY_MARQUEZ_URL=http://localhost:5000 pytest tests/test_openlineage.py -k marquez` runs the check. CI runs it on main and in the merge queue.

DataHub takes OpenLineage events at `/openapi/openlineage/api/v1/lineage` on its GMS, so its target is the GMS's URL with that prefix, such as `Lineage("https://datahub.example.com/openapi/openlineage", api_key=token)` with a personal access token. Sverify sends the token over `https://`, or over `http://` to this machine; inside a private network, `SVERIFY_ALLOW_CLEARTEXT=1` lets it go over `http://` to another host ([Environment variables](how-to-command-line.md#environment-variables)).
