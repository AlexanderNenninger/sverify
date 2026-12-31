# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "deltalake",
#     "ibis-framework==12.0.0",
#     "marimo",
#     "sverify[duckdb,delta,polars,testing]",
# ]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="compact", app_title="6. Running it in production")


@app.cell(hide_code=True)
def _():
    import json
    import os
    import subprocess
    import sys
    import tempfile
    import textwrap
    from datetime import datetime, timedelta
    from pathlib import Path

    import marimo as mo
    import pyarrow as pa
    import sverify as sv

    # DuckDB and Polars are both installed here: DuckDB runs what names no engine.
    os.environ.setdefault("SVERIFY_ENGINE", "duckdb")

    return (
        Path,
        datetime,
        json,
        mo,
        os,
        pa,
        subprocess,
        sv,
        sys,
        tempfile,
        textwrap,
        timedelta,
    )


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 5. [Pipelines and engines](?file=05_pipelines_and_engines.py)
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # 6. Running it in production

    Say your payments rollup now runs every hour from a scheduler, while
    you sleep. Whatever breaks, breaks at 3 a.m.: a change merged on Friday
    divides by a quantity that can be zero, a batch arrives two hours late
    and rewrites an hour finance has already closed, or a credential ends up
    in a log. The rule itself is proved. What's left is the work around it.

    Check the pipeline's file before it merges, then test it in CI. Name
    its credentials without holding them, and tell the next team what it
    guarantees through OpenLineage. Last, bound the state an hourly rollup
    keeps, so a late batch is refused before it lands.

    ## 1. Check the file before it merges

    A pipeline is defined in a file. The `sverify` command imports the file, so
    its module-level code runs, and proves each node the file builds and
    each transform that declares its input `schemas=`. A CI job or a
    pre-commit hook can then stop a change before it merges. This file
    computes each payment's price per unit:
    """)
    return


@app.cell
def _(Path, tempfile, textwrap):
    project = Path(tempfile.mkdtemp())
    (project / "payments.py").write_text(
        textwrap.dedent("""
            import pyarrow as pa
            import sverify as sv
            from ibis import _
            from sverify.io import StaticSource

            payments = StaticSource(
                pa.table({"id": [1, 2, 3], "cents": [250, 250, 900], "qty": [1, 2, 3]}),
                name="payments",
            )

            @sv.transform(
                requires={"payments": [_.cents >= 0, sv.key("id")]},
                ensures=[sv.key("id")],
            )
            def unit_prices(payments):
                return payments.select(payments.id, unit_cents=payments.cents // payments.qty)

            unit = payments.pipe(unit_prices)
        """)
    )
    return (project,)


@app.cell
def _(project, subprocess, sys):
    def sverify(*args):
        """Run the `sverify` command in the project, and print what it prints."""
        _run = subprocess.run(
            [sys.executable, "-m", "sverify.cli", *args],
            cwd=project,
            capture_output=True,
            text=True,
        )
        print(f"$ sverify {' '.join(args)}\n{_run.stdout}{_run.stderr}exit code {_run.returncode}")
        return _run.returncode

    assert sverify("check", "payments.py", "--diff") == 1
    return (sverify,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The key is proved, and the check found what the author missed. A
    payment with `qty = 0` raises a division by zero, at 3 a.m., on the
    first such row. `--diff` shows the precondition that rules it out, as a
    change to the decorator. `--fix` writes it. The exit code is 1 while
    something is not proved, so the job fails until it is. A postcondition
    that the pipeline checks on the data (`on_unproved="check"`) exits 0
    unless you pass `--require-proved`, the flag for a proof-only gate:
    """)
    return


@app.cell
def _(project, sverify):
    # The fix goes into a copy: payments.py stays as the author wrote it, so
    # the diff above holds however often it runs.
    fixed = project / "payments_fixed.py"
    fixed.write_text((project / "payments.py").read_text())
    assert sverify("check", fixed.name, "--fix") == 0
    return (fixed,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Now every refresh checks `qty ≠ 0` on the data before it runs.

    The command has an exit code per outcome: 3 for a construct outside
    sverify's model, 4 for a refusal and 5 for a time budget, which
    `SVERIFY_TIMEOUT` sets. `--format github` annotates the pull request's
    lines, and `--format sarif` feeds code scanning
    ([the command line](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-command-line.md#the-command-line)).

    ## 2. A test for CI

    A proof says the output meets the contract for every input that meets
    the preconditions. A test says the output is the one you meant on a few
    rows you chose. `sverify.testing.assert_contract` does both. It asserts
    the node's contract is proved and runs the node on your rows. Then it
    checks both sides of the contract on those rows and compares the
    output. Installing sverify registers its pytest plugin, so a test file
    in your suite needs only this:
    """)
    return


@app.cell
def _(fixed, project, sys):
    import importlib.util

    from sverify.testing import assert_contract

    _spec = importlib.util.spec_from_file_location("payments_fixed", fixed)
    pipeline = importlib.util.module_from_spec(_spec)
    sys.modules["payments_fixed"] = pipeline
    _spec.loader.exec_module(pipeline)

    def test_unit_prices():
        assert_contract(
            pipeline.unit,
            data={"payments": [{"id": 1, "cents": 900, "qty": 4}]},
            expected=[{"id": 1, "unit_cents": 225}],
        )

    test_unit_prices()
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `assert_engines_agree(node, data)` runs the same rows on each local
    engine you have installed. `cases(node)` draws inputs that meet the preconditions, for
    Hypothesis
    ([testing with pytest](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-production.md#testing-with-pytest)).

    ## 3. Credentials by name

    A pipeline reads its lake with a token. The file names where the token
    is stored, and sverify reads the value only when it opens a table. The
    token can be in:

    - an environment variable, `env:NAME`;
    - a mounted secret, `file:`;
    - OpenBao, `bao:`;
    - each cloud's secret manager.

    A name in the project's `pyproject.toml` maps to one of those. The file
    says `"lake"`, and the deployment decides where the token comes from.
    Reports, logs, errors and exports print the name:
    """)
    return


@app.cell
def _(os):
    from sverify.io import Secret

    os.environ["LAKE_TOKEN"] = "a-value-no-report-shows"
    lake_token = Secret("env:LAKE_TOKEN")
    assert lake_token.value() == os.environ["LAKE_TOKEN"]
    lake_token
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `node.credentials()` lists the names a node uses before it runs.
    `sverify check` warns when a sink lies outside what its credential may
    write
    ([credentials](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-credentials.md#credentials)).

    ## 4. Tell the next team what it gets

    Finance's job reads your totals. The job needs to know which version of
    the totals it read, and what holds of that version. OpenLineage is the
    standard for that. Airflow, Spark and dbt emit its events, and Marquez,
    DataHub and the cloud catalogs read them. A refresh with `lineage=`
    emits a run per node. Each run of a stored node includes its contract
    and the columns each output column comes from, where the plan exports
    to Substrait. A node that isn't stored has no output to include them in.

    The payments are a Delta table with its change feed, and the node totals
    each merchant's payments:
    """)
    return


@app.cell
def _(datetime, pa, tempfile, timedelta):
    from deltalake import write_deltalake

    lake = tempfile.mkdtemp()
    START = datetime(2026, 11, 3)

    def payments_at(rows):
        """A batch of payments: (merchant, minutes after START, cents)."""
        return pa.table(
            {
                "merchant": [m for m, _, _ in rows],
                "ts": [START + timedelta(minutes=t) for _, t, _ in rows],
                "cents": [c for _, _, c in rows],
            }
        )

    write_deltalake(
        f"{lake}/payments",
        payments_at([("m1", 20 * k, 100 * k) for k in range(12)]),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    return lake, payments_at, write_deltalake


@app.cell
def _(lake, sv):
    from ibis import _
    from sverify import openlineage
    from sverify.io import DeltaSink, DeltaSource

    @sv.transform(
        requires={"payments": [_.cents >= 0, _.cents < 10**9, sv.max_rows(10**9)]},
        ensures=[_.total >= 0, sv.unique("merchant")],
    )
    def merchant_totals(payments):
        return payments.group_by("merchant").aggregate(total=payments.cents.sum())

    totals = DeltaSource(f"{lake}/payments").pipe(merchant_totals)
    totals = totals.write(DeltaSink(f"{lake}/totals"))
    events = f"{lake}/events.jsonl"
    print(totals.refresh(lineage=openlineage.Lineage(events, namespace="payments")))
    return DeltaSink, DeltaSource, events, openlineage


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The events went to a file here. A URL sends them to Marquez or DataHub.
    The run's output has the `sverify_contract` facet, which holds each
    postcondition with its status and the proved plan, exported to
    Substrait. Finance's pipeline reads the events and takes the
    postconditions as its `requires`. Sverify proves them again from the
    plan before it trusts them:
    """)
    return


@app.cell
def _(DeltaSource, Path, events, json, lake, openlineage):
    _complete = json.loads(Path(events).read_text().splitlines()[-1])
    _facet = _complete["outputs"][0]["facets"]["sverify_contract"]
    # Finance's pipeline, which reads the totals' table.
    upstream = openlineage.read(events).dataset(DeltaSource(f"{lake}/totals"))
    assert upstream.verified
    {
        "event": _complete["eventType"],
        "postconditions": {c["label"]: c["status"] for c in _facet["ensures"]},
        "finance's requires": [str(c) for c in upstream.requires],
    }
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ## 5. Late rows and bounded state

    Finance also wants totals per hour. An hourly rollup keeps a row per
    merchant and hour, so its state grows with every hour it has seen.
    `sv.arrives_within("ts", "PT1H")` in `requires` says that no row arrives
    more than an hour behind the latest one. The refresh's `retention` line
    shows the effect of that promise. The watermark is the latest `ts` seen
    before the batch, minus an hour. An hour that ends at or before the watermark
    is final: no later batch changes it (`Retention.final_stable`). The node
    drops it from its state and keeps it in the sink:
    """)
    return


@app.cell
def _(DeltaSink, DeltaSource, datetime, lake, sv):
    from ibis import _ as _c

    @sv.transform(
        requires={
            "payments": [
                sv.arrives_within("ts", "PT1H"),
                _c.ts >= datetime(2000, 1, 1),
                _c.ts < datetime(2100, 1, 1),
                _c.cents >= 0,
                _c.cents < 10**9,
            ]
        },
        ensures=[_c.total >= 0, sv.unique("merchant", "hour")],
    )
    def hourly(payments):
        _hour = payments.ts.truncate("h").name("hour")
        return payments.group_by(["merchant", _hour]).aggregate(total=payments.cents.sum())

    rollup = DeltaSource(f"{lake}/payments").pipe(hourly).write(DeltaSink(f"{lake}/hourly"))
    print(rollup.refresh())
    return (rollup,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Sverify checks the promise on every batch. Append a payment from 00:05,
    which comes in after 03:40:
    """)
    return


@app.cell
def _(lake, mo, payments_at, rollup, sv, write_deltalake):
    write_deltalake(f"{lake}/payments", payments_at([("m1", 5, 700)]), mode="append")
    try:
        rollup.refresh()
    except sv.errors.PreconditionError as _e:
        _late = _e
    mo.callout(mo.md(f"PreconditionError: {_late}"), kind="danger")
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    Nothing was applied, so the closed hour finance reported on stays as it
    was. The message names the number of late rows, the watermark and the
    promise they broke, and `rows` on the exception holds up to ten of those
    rows. In the morning, whoever is on call decides whether the source or
    the promise is wrong.

    ## What you got

    You can now check a pipeline's file in CI and let `--fix` write the
    preconditions a proof needs. You can test a node on rows you chose and
    keep credentials out of every file and log. The next team gets a
    contract it proves again. A promise, checked on every batch, bounds a
    rollup's state.

    The next chapter, [Engines](?file=07_engines.py), runs one proved plan
    on DuckDB, Polars and Spark and shows what an engine's refusal tells
    you. The
    [guide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/tasks.md)
    covers every feature in more detail.
    [How it works](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-it-works.md)
    describes the checker, the producers and engines, and what is proved
    and what is trusted.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 5. [Pipelines and engines](?file=05_pipelines_and_engines.py) · 7. [Engines](?file=07_engines.py) →
    """)
    return


if __name__ == "__main__":
    app.run()
