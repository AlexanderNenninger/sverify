# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "dbt-duckdb",
#     "marimo",
#     "sverify[duckdb]",
#     "sverify-dbt",
# ]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# sverify-dbt = { path = "../../dbt", editable = true }
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="compact", app_title="8. Your dbt project")


@app.cell(hide_code=True)
def _():
    import tempfile
    import textwrap
    from pathlib import Path

    import marimo as mo
    import sverify_dbt
    from dbt.cli.main import dbtRunner

    return Path, dbtRunner, mo, sverify_dbt, tempfile, textwrap


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 7. [Engines](?file=07_engines.py)
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # 8. Your dbt project

    Say your analytics team runs `dbt build` every hour, and the project has
    grown to hundreds of tests. Each one is a query against the warehouse,
    on every build, and most of them have never failed. A few of them will
    fail the day an upstream table changes, and the dashboard will show
    the gap before anyone reads the log.

    Write a small dbt project, compile it, and have sverify-dbt prove which
    tests hold on every run, before the models run. Then read what
    sverify-dbt can't prove, fix the model, and list the tests `dbt build`
    can skip.

    ## 1. A project with tests

    The project reads a source table, `orders`. Its tests say what you know
    of the data: the keys are never NULL, the order id is unique, and a
    status is one of three. Two models read it, and each tests its own result.
    `stg_orders` drops the returned orders, and `orders_by_customer` totals
    each customer's orders:
    """)
    return


@app.cell
def _(Path, dbtRunner, tempfile, textwrap):
    project = Path(tempfile.mkdtemp()) / "shop"
    STAGING = textwrap.dedent("""\
        select order_id, customer_id, amount
        from {{ source('app', 'orders') }}
        where status <> 'returned'
        """)
    MODEL = textwrap.dedent("""\
        select customer_id, count(*) as orders, sum(amount) as revenue
        from {{ ref('stg_orders') }}
        group by customer_id
        """)
    SOURCES = textwrap.dedent("""\
        version: 2
        sources:
          - name: app
            schema: main
            tables:
              - name: orders
                columns:
                  - name: order_id
                    data_type: bigint
                    data_tests: [not_null, unique]
                  - name: customer_id
                    data_type: bigint
                    data_tests: [not_null]
                  - name: status
                    data_type: varchar
                    data_tests:
                      - accepted_values:
                          arguments: {values: [placed, shipped, returned]}
                  - name: amount
                    data_type: bigint
        """)
    MODELS = textwrap.dedent("""\
        version: 2
        models:
          - name: stg_orders
            columns:
              - name: order_id
                data_tests: [not_null, unique]
              - name: customer_id
                data_tests: [not_null]
          - name: orders_by_customer
            columns:
              - name: customer_id
                data_tests: [not_null, unique]
              - name: orders
                data_tests: [not_null]
              - name: revenue
                data_tests: [not_null]
        """)
    FILES = {
        "dbt_project.yml": "name: shop\nversion: '1.0'\nconfig-version: 2\nprofile: shop\n",
        "profiles.yml": (
            f"shop:\n  target: dev\n  outputs:\n"
            f"    dev: {{type: duckdb, path: '{project}/shop.duckdb', threads: 1}}\n"
        ),
        "models/sources.yml": SOURCES,
        "models/models.yml": MODELS,
        "models/stg_orders.sql": STAGING,
        "models/orders_by_customer.sql": MODEL,
    }

    def compile_project(files):
        """Write the project's files, and `dbt compile` them."""
        for _name, _text in files.items():
            (project / _name).parent.mkdir(parents=True, exist_ok=True)
            (project / _name).write_text(_text)
        _res = dbtRunner().invoke(
            ["compile", "--project-dir", str(project), "--profiles-dir", str(project), "--quiet"]
        )
        assert _res.success, _res.exception

    return FILES, MODEL, compile_project, project


@app.cell(hide_code=True)
def _(FILES, mo):
    mo.md(f"""
    The models' tests, `models/models.yml`:

    ```yaml
    {FILES["models/models.yml"].replace(chr(10), chr(10) + "    ")}
    ```

    The source's tests, `models/sources.yml`, say what you know of `orders`. Its
    columns have `data_type`s, which sverify-dbt reads where `dbt docs generate`
    has written no catalogue.

    ## 2. Check it before the models run

    `dbt compile` writes each model's SQL. `sverify_dbt.check(project)`
    reads that SQL and proves it against the tests on the tables each model
    reads:
    """)
    return


@app.cell
def _(FILES, compile_project, project, sverify_dbt):
    compile_project(FILES)
    result = sverify_dbt.check(project)
    print(result)
    return (result,)


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The three tests of `stg_orders` are proved. Each follows from the source's
    test, since a filter adds no row. They hold on every run whose inputs pass
    their tests, so `dbt build` may leave them out.

    Three tests of `orders_by_customer` are proved too. `customer_id` is the
    grouping key, so `unique` holds whatever the data is. `not_null` follows
    from the test on `stg_orders`. `orders` is a count, never NULL. But
    `dbt build` still runs these three, and the note says why: the proof assumes
    that `sum(amount)` fits a 64-bit integer. DuckDB's `SUM` returns a `HUGEINT`
    past that and doesn't raise, and dbt doesn't check it.

    `not_null(revenue)` is not proved. The report says why with a
    counterexample: a customer whose only order has no amount. A `SUM` of
    NULLs is NULL, and the source never promised an amount.

    ## 3. Fix the model, and prove it again

    There are two ways out: a `not_null` test on `amount` in `stg_orders`,
    or a model that never returns NULL. Take the second:
    """)
    return


@app.cell
def _(FILES, MODEL, compile_project, project, sverify_dbt):
    FIXED = {
        **FILES,
        "models/orders_by_customer.sql": MODEL.replace("sum(amount)", "coalesce(sum(amount), 0)"),
    }
    compile_project(FIXED)
    fixed = sverify_dbt.check(project)
    print(fixed)
    return FIXED, fixed


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    All four tests of `orders_by_customer` are proved now, as long as the
    sum fits 64 bits. dbt keeps running them until tests rule the overflow
    out: a range on `amount` (`dbt_utils.accepted_range`) and a cap on the
    number of rows (`dbt_expectations.expect_table_row_count_to_be_between`).

    ## 4. Leave the proved tests out of the build

    `write_selectors` adds a dbt selector, `sverify_proved`. The selector
    goes into the project's `selectors.yml`. The command line does the same
    with `sverify-dbt check . --selectors`:
    """)
    return


@app.cell
def _(fixed, project):
    fixed.write_selectors(project / "selectors.yml")
    print((project / "selectors.yml").read_text())
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    `dbt build --exclude selector:sverify_proved` runs the models and every
    other test: the ones sverify-dbt couldn't prove, and those whose proof
    assumes something. The tests the build leaves out can't fail
    while the tests upstream pass, because `dbt build` skips the models downstream
    of a failing test.

    ## 5. What it refuses

    Sverify-dbt refuses a model it can't read, with the reason and what to do.
    Add two models it can't read: one reads a table by its name, and one is
    a recursive query:
    """)
    return


@app.cell
def _(FIXED, compile_project, project, sverify_dbt):
    compile_project(
        {
            **FIXED,
            "models/stale_orders.sql": "select * from raw_orders where status = 'placed'\n",
            "models/chain.sql": (
                "with recursive n(i) as (select 1 union all select i + 1 from n where i < 3)\n"
                "select i from n\n"
            ),
        }
    )
    print(sverify_dbt.check(project, select=["stale_orders", "chain"]))
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    The first refusal names its exit: read the table with `{{ ref() }}` or
    `{{ source() }}`, so that sverify-dbt knows which tests describe the
    table. The second names the construct, `WITH RECURSIVE`, and the issue
    that tracks it. A refused model proves nothing, so `dbt build` still
    runs every test on it. The project's other models are checked as before.

    You can now prove a dbt project's tests before its models run, and read
    what sverify-dbt couldn't prove and why. You can fix a model until its
    tests hold, and let `dbt build` skip the tests that can't fail. That is the
    end of the tour. [What sverify-dbt
    reads](https://github.com/AlexanderNenninger/sverify/blob/main/docs/dbt-reference.md)
    lists the tests it reads. The
    [guide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/tasks.md)
    covers every feature in more detail.
    """)
    return


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    ← 7. [Engines](?file=07_engines.py)
    """)
    return


if __name__ == "__main__":
    app.run()
