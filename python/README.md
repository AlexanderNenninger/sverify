# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify

> Sverify is a working prototype. Its proofs, its checker and its Python
> code still need a human audit before anyone relies on their results.
>
> [How this project is built](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/how-this-is-built.md)
> says who writes it and what you can check yourself.

Sverify proves a data pipeline's contracts before it runs, keeps the
result up to date from Delta and Iceberg changes, and runs the checked plan on
DuckDB, Polars and Spark
([what a proved run covers](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/trusted-base.md#what-a-proved-engine-run-covers)).

It finds the bugs that tests on sample data miss:

- A duplicate that arrives late, or a payment that is reversed, in an incremental job ([the tour's first notebook](https://molab.marimo.io/github/AlexanderNenninger/sverify/blob/published/notebooks/01_duplicate_payments.py)).
- Ties and NaN readings that change a window's result, and SQL that only runs alike on some engines ([the tour's second notebook](https://molab.marimo.io/github/AlexanderNenninger/sverify/blob/published/notebooks/02_sensor_alerts.py)).
- A dbt test on a point-in-time join to a type-2 dimension, proved as a contract, and the promises a left join's NULL padding breaks ([the tour's third notebook](https://molab.marimo.io/github/AlexanderNenninger/sverify/blob/published/notebooks/03_orders_mart.py), [what a left join keeps](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/proved-theorems.md#contracts)).
- Division by zero, integer overflow and bad casts ([the runtime-error theorems](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/proved-theorems.md#runtime-errors)).

[How sverify compares](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/comparison.md) with dbt tests, Great Expectations, Soda, pandera and data contracts says what it does not do.

## In thirty lines

```python
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(  # in memory; DeltaSource and IcebergSource work the same way
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)


# The upper bound on amount keeps `amount * 2` within 64 bits. Leave it out and
# the report names the bound to declare.
@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
    ensures=[_.doubled >= 22, _.doubled.notnull(), sv.unique("id")],
)
def big_orders(orders):
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)


big = orders.pipe(big_orders)  # proved here, before any data runs
big.refresh()  # computed, on DuckDB by default
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))
big.refresh(engine="polars", route="auto")  # updated from the changes alone, on Polars
assert big.to_arrow().to_pylist() == [{"id": 3, "doubled": 100}]
print(big_orders.report)
# proved
# The output guarantees:
#   doubled ≥ 22
#   doubled is never NULL
#   no two rows share id
# ...
```

`print(big_orders.report.details())` adds the evidence for each engine, and `sverify check` prints the same contract.
Sverify refuses a postcondition that does not follow before anything runs. The refusal gives the ranges the checker derived and, where one exists, the precondition to declare
([Contracts](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/how-to-contracts.md)).

## Install

```bash
# skip: installs software on the reader's machine
pip install 'sverify[duckdb]'      # or: uv add 'sverify[duckdb]'; verifies and runs plans on DuckDB, the default engine
pip install sverify                # verifies only, runs nothing
pip install 'sverify[all]'         # with every engine in the 1.x promise and both table formats
```

Linux and macOS (Python 3.12 and later); Windows through WSL2.
[Install](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/how-to-install.md) says what each extra adds, which platforms have wheels, and how to try a nightly build.

In CI, `sverify check pipelines/orders.py` proves every transform and node in the file that the file applies or declares input schemas for, and lists the others as not checked.
It exits 0 when all are proved (or their unproved postconditions are checked on the data), 1 when one is not, and 3 when a construct is outside sverify's model.
`--format sarif` writes a report for GitHub's code scanning ([the command line](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/how-to-command-line.md#the-command-line)).

## Go on from here

- [Getting started](https://alexandernenninger.github.io/sverify/examples/examples.html), ten steps from a first contract to Substrait's own semantics, and [the tour](https://github.com/AlexanderNenninger/sverify/tree/v0.12.2/docs/notebooks), eight guides that run locally with `uvx marimo edit --sandbox docs/notebooks`.
- [The how-to pages](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/tasks.md), one task each, and [what sverify proves](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/what-sverify-proves.md).
- [The site](https://alexandernenninger.github.io/sverify/): the API reference of the released version, the [ledgers](https://alexandernenninger.github.io/sverify/ledgers/) of upstream bugs and engine facts, and [skills](https://alexandernenninger.github.io/sverify/skills.html) for coding agents.
- [Status](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/docs/stability.md#status) and the [repository](https://github.com/AlexanderNenninger/sverify), to work on sverify.

## License

Sverify is licensed under the [Mozilla Public License 2.0](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/LICENSE) (MPL-2.0), file by file: your own code stays yours, and a modified version of sverify's own files stays under the MPL with its source shared.
`python/src/sverify/ibis_substrait/` is derived from [ibis-substrait](https://github.com/ibis-project/ibis-substrait) and stays under the [Apache License 2.0](https://github.com/AlexanderNenninger/sverify/blob/v0.12.2/python/src/sverify/ibis_substrait/LICENSE).
