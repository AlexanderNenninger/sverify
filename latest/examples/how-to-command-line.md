# Checking without running, and the command line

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

The examples run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
```


# Checking without running

[verify](../reference/verify.md#sverify.verify) checks a transform on input schemas without running it. A tool that reads a contract's proof, such as an editor, a CI step or dbt, uses [verify](../reference/verify.md#sverify.verify). It returns the report without raising and reads no data, so [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) is not checked on a bound table:

``` python
@sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.unit >= 0])
def unit_price(orders):
    return orders.select(orders.id, unit=orders.amount // orders.qty)


report = unit_price.verify(tables={"orders": {"id": "int64", "amount": "int64", "qty": "int64"}})
print(report.verdict == sv.Verdict.PROVED, [n.label for n in report.needs])
# False ['_.qty.isnull() | (_.qty != 0)']
print(report.ensures[0].message)
# NOT proved: it may be FALSE or NULL on some rows
print(report.route("duckdb").cls)
# refused
```

The report's parts come as data and as the lines `str(report)` prints:

- `Report.inputs` and `Report.output` give the schemas of the input tables and of the result, the columns [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) and `ensures` may name.
- The report's lines are [Postcondition.message](../reference/types.Postcondition.md#sverify.types.Postcondition.message) for each postcondition, [Issue.message](../reference/types.Issue.md#sverify.types.Issue.message) for each possible runtime error, [Issue.assumption](../reference/types.Issue.md#sverify.types.Issue.assumption) for each assumption and [Report.notes](../reference/Report.notes.md#sverify.Report.notes) for the notes.
- [Report.needs](../reference/Report.needs.md#sverify.Report.needs) gives the preconditions the proof needs, one [Needed](../reference/types.Needed.md#sverify.types.Needed) each. A [Needed](../reference/types.Needed.md#sverify.types.Needed) holds the table, column, comparison, bound and SQL, the runtime error it rules out, and the fixes in words ([text](../reference/types.Needed.md#sverify.types.Needed.text)). Its [condition](../reference/io.Fact.md#sverify.io.Fact.condition) is ready for `requires=`, in the transform's language: an Ibis deferred or a SQL string. The deferred lets NULL pass as the inferred bound does: `_.qty.isnull() | (_.qty != 0)`. [Issue.needs](../reference/types.Issue.md#sverify.types.Issue.needs) holds the same records for one runtime error, which [Issue.hint](../reference/types.Issue.md#sverify.types.Issue.hint) states in words.
- [Report.suggested_requires](../reference/Report.suggested_requires.md#sverify.Report.suggested_requires) is the whole `requires=` mapping: the stated preconditions and the inferred ones, ready to pass to [verify](../reference/verify.md#sverify.verify) again or to paste into the decorator.
- `Report.route(engine)` gives the route a run would take and the plan's class on the engine (exact, observed, shim or refused) without running it. After a run, `report.routes` records the route taken.
- `report.to_json()` writes the report as a versioned JSON document for CI jobs and tools, in the format of [`report.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/schemas/report.schema.json). The document holds the verdict, each postcondition with its reason and counterexample, the issues, the needs, the facts and the routes. Postconditions, issues and assumptions are findings in the shape of a SARIF result, with a `ruleId`, a `level` and a [message](../reference/types.Issue.md#sverify.types.Issue.message). `sv.Report.from_json(text)` reads it back into a [Report](../reference/Report.md#sverify.Report) with the same verdict ([stability](../semantics/stability.md)).

The counterexample search tries 200 inputs per unproved postcondition. The `SVERIFY_COUNTEREXAMPLES` environment variable sets that budget for `sv.verify`, a transform's call and `check`. Setting it to 0 skips the search, for a tool that only needs the verdicts ([test_check_api.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_check_api.py)).

The search skips a postcondition that only the order of ties leaves open. The checker proves such a postcondition where every window orders its rows totally, so its reason is `"ties"` ([Postcondition.ties](../reference/types.Postcondition.md#sverify.types.Postcondition.ties)). A key that breaks the ties proves it ([test_checker_speed.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_checker_speed.py)).

Sverify keeps the checker's answers on disk. The next [verify](../reference/verify.md#sverify.verify), `check` or [refresh](../reference/Node.refresh.md#sverify.Node.refresh) of an unchanged transform takes its proof from there, and an edit proves again only the transforms whose plans, conditions or inputs changed. An entry is keyed by what the checker reads (the plans, the conditions and the profile), sverify's version and a hash of the checker binary. A change to any of them proves again ([test_proof_cache.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_proof_cache.py)).

The cache is in `SVERIFY_CACHE_DIR`, else `$XDG_CACHE_HOME/sverify`, else `~/.cache/sverify`, and processes share it. `SVERIFY_CACHE_DIR` moves the cache, and `SVERIFY_CACHE=off` (or `0`, `false`, `no`) turns it off. The two variables are independent, and [off](../reference/types.RetentionReport.md#sverify.types.RetentionReport.off) wins when both are set.

Sverify takes a cache entry as the checker's answer, so whoever can write the cache decides the verdicts. It creates the cache's directories readable and writable by you alone, and removes the write permission of others from a cache directory you own. It skips a directory that another user owns, with a warning, and an entry that another user owns or that others may write ([\#3689](https://github.com/AlexanderNenninger/sverify/issues/3689)). Don't share the cache with, or restore it from, a writer you trust less than the checker, such as a directory other users write to.

Within a Python process or a command, one checker process answers every request. A request that a time budget or an interrupt stops ends that process, and the next request starts another.

<span id="the-command-line"></span>


# Command line

The [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) command checks, fixes and runs a pipeline's file from a shell, a CI job or an agent:

``` bash
# skip: runs on pipelines/orders.py, the reader's file
sverify check pipelines/orders.py            # prove every transform and node in the file
sverify check pipelines/orders.py:paid       # one node or transform
sverify check pipelines/*.py                 # several files, exiting with the worst code
sverify check pipelines/orders.py --full     # with each node's full report
sverify check pipelines/orders.py --diff     # the preconditions the proofs need, as a diff
sverify check pipelines/orders.py --fix      # write them into requires=, then check again
sverify check pipelines/orders.py --require-proved  # exit 1 where a postcondition is only checked on data
sverify check models/orders.sql --schema schemas.yaml   # one SQL query, no Python
sverify refresh pipelines/orders.py:paid     # run a node and report what changed
sverify explain may_be_false                 # what a [code] of check's output means
```

`check` imports the file, which runs its top-level code with the job's permissions; only [refresh()](../reference/Node.refresh.md#sverify.Node.refresh) refuses to run while a file is checked ([`_discover.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/cli/_discover.py)). Put anything that writes files or calls the network under `if __name__ == "__main__":`. A pull request from a fork is untrusted code under `pull_request_target`: for a fork, use `pull_request`, or check out only the base branch.

`check` proves every contracted transform the file applies, and a node's transform on the schemas of the node's sources. A proof that fails is reported where a call would raise, so one unproved node does not hide the next. A [refresh()](../reference/Node.refresh.md#sverify.Node.refresh) in the file belongs under `if __name__ == "__main__":`, since the refresh raises while sverify checks the file. A directory with a `dbt_project.yml` goes to `sverify-dbt check`.

Several targets are checked in turn, each with its own time budget, and the command exits with the worst of their codes. Among several targets, a `.py` file that defines no contracted transform is skipped (exit 0, with a note in the text). So a glob or a pre-commit hook can pass every module. Alone, such a file is a usage error (exit 2).

With `--format json` each target's document is one compact line, and one target is one line too, and with `--format sarif` the targets share one run. `--fix`, `--diff` and `--against-sink` take one target.

A `.sql` file holds one query, and a second statement is a usage error (exit 2). A comment may follow the final semicolon. The query must read at least one input table. `--schema FILE` gives the types of the tables it reads, as YAML or JSON in the shape `{table: {column: type}}`. Each type is written as the file's dialect names it (`BIGINT`, `VARCHAR NOT NULL`): in DuckDB's SQL `INT8` is BIGINT and `FLOAT` is REAL. Among several targets, `--schema`, `--dialect` and `--semantics` apply to the `.sql` ones, and a batch without a `.sql` target rejects them.

The verdict is the one [verify](../reference/verify.md#sverify.verify) gives with no contract: what the query computes and what it can raise, with the preconditions it needs. A table the schema file does not describe is a usage error. A construct the lift does not read is exit 3, by name. `--dialect` and `--semantics` take `sverify.sql`'s values and defaults (`sverify.sql` documents them). `--fix`, `--diff` and `--against-sink` read Python files only.

A [DeltaSource](../reference/io.DeltaSource.md#sverify.io.DeltaSource) or [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) opens its table to learn its schema. On a pull request, that means credentials and a network. To avoid that, declare the schema: `DeltaSource(uri, schema=pa.schema([...]))`. `check` then proves from the declared schema and opens nothing. Every refresh compares the table's schema with the declared one. It raises [SchemaError](../reference/errors.SchemaError.md#sverify.errors.SchemaError) where they differ, or where a column declared NOT NULL is nullable in the table.

The output starts with the contract in plain words, for a pull request's comment or a phone's screen: what the output guarantees, what each refresh checks on the data, and what is not proved, each finding with a code.

``` text
Contract of pipelines/orders.py
  The output guarantees:
    paid (p): amount > 10; no two rows share id
  Each refresh checks on the data:
    paid (p): orders: amount ≥ 0; orders: amount < 1000; orders: no two rows share id
  Not proved:
    doubled (d): needs _.amount < 2**62 on orders (else overflow in amount * 2)  [needs]

paid (p): proved
doubled (d): NOT proved: 1 precondition needed
```

`sverify explain <code>` says what a code means and how to fix it. `check --full` adds each node's full report, so the default output stays short in an agent's context. `check --diff` shows the preconditions the proofs need ([Report.needs](../reference/Report.needs.md#sverify.Report.needs)) as a diff of the decorators' `requires=`. `check --fix` writes them and checks the file again.

`check --against-sink` compares each stored node's contract with the one its sink last committed. It reads the record and no data. A committed promise the node no longer proves is a `contract_weakened` finding, and the check exits 1. Such a promise is a NOT NULL column the node no longer proves, a unique key it widened, or a CHECK whose text is gone and whose proof from the new contract fails.

A tightened bound, a smaller key or a reordered list of conditions is no drift. A changed plan or profile is a `plan_changed` note ([test_drift.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_drift.py)). The preconditions a contract added are not compared, since the sink's record does not store them.

`--format` chooses the output:

- [text](../reference/types.Needed.md#sverify.types.Needed.text), the default, as above.
- `json`: one document for tools, in the format of [`cli.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/schemas/cli.schema.json). It holds the exit code and its [status](../reference/Node.status.md#sverify.Node.status), and the `findings`, each with its code, level and line. For each node it holds the node's [status](../reference/Node.status.md#sverify.Node.status), the plain words ([summary](../reference/cli.summary.md#sverify.cli.summary)) and its report as [Report.to_json()](../reference/Report.to_json.md#sverify.Report.to_json) writes it.
- [github](../reference/cli.github.md#sverify.cli.github), for `check`: GitHub's [workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands). They annotate the transform's line on a pull request in any repository and in the mobile app.
- [junit](../reference/cli.junit.md#sverify.cli.junit): JUnit XML, one suite per file and a case per node or transform. A case fails on an error finding. [sverify.cli.junit](../reference/cli.junit.md#sverify.cli.junit) writes the same document for other tools.
- [sarif](../reference/cli.sarif.md#sverify.cli.sarif): a SARIF 2.1.0 log for code scanning (`github/codeql-action/upload-sarif`), one rule per code, with `explain`'s text. A transform's first [needs](../reference/Report.needs.md#sverify.Report.needs) result carries a fix: the edits `check --fix` makes to its `requires=`, as byte ranges of the file.


# In GitHub Actions

`distribution/github-action/` in this repository is a composite action. It runs one `sverify check --format sarif` on the targets with the default 30 s timeout, and uploads its SARIF run to code scanning. The findings then appear on the pull request's lines. The job's exit code is the greatest of the targets', since the codes grow with severity.

``` yaml
permissions:
  contents: read
  security-events: write
steps:
  - uses: actions/checkout@v4
  - uses: AlexanderNenninger/sverify/distribution/github-action@v0.13.0
    with:
      targets: pipelines/orders.py pipelines/revenue.py
      require-proved: "true"
```

[The check action](../ci/action-check.md) lists the inputs and outputs, the versions to pin and the permissions. A target that is a dbt project's directory is compiled and checked by [sverify-dbt](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/dbt/README.md), and the job summary lists the proved tests that `dbt build --exclude selector:sverify_proved` skips.

``` yaml
  - uses: AlexanderNenninger/sverify/distribution/github-action@v0.13.0
    with:
      targets: .
      dbt-adapter: dbt-duckdb
```

If the pull request comes from a fork, set `upload: "false"`: a fork's pull request has no token to upload with. The action imports the targets, which runs their top-level code, as `check` does ([The command line](#the-command-line)). For a fork, run it under `pull_request` and never under `pull_request_target`.

The codes are snake case (`may_be_false`). A report's [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) writes them so; an issue's [kind](../reference/types.Issue.md#sverify.types.Issue.kind) is prose ("division by zero"), and `explain` turns it into its code (`division_by_zero`). `explain` reads kebab case too.

With exit code 0, the JSON's [status](../reference/Node.status.md#sverify.Node.status) says what was proved:

- [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved): every contract is proved.
- [checked](../reference/types.Postcondition.md#sverify.types.Postcondition.checked): a postcondition isn't proved, and each refresh checks it on the data (`on_unproved="check"`).
- `unverified`, for [refresh](../reference/Node.refresh.md#sverify.Node.refresh): a node ran although its contract isn't proved (`on_unproved="warn"`). Its line of the text output says so too.
- `not_proved` or `unsupported`, for a dbt project: a test isn't proved, or sverify can't read a model, and [`--fail-on`](../dbt/how-to-dbt.md#exit-codes) lets it pass.
- `ok`: nothing was verified, as with `explain`.

Each entry of a refresh's `nodes` has its own [status](../reference/Node.status.md#sverify.Node.status). The exit codes ([sverify.cli.ExitCode](../reference/cli.ExitCode.md#sverify.cli.ExitCode)) run from the best to the worst, so the worst of several runs is their maximum:

| Code | Meaning |
|----|----|
| 0 | proved, or every postcondition it does not prove is checked on the data at each refresh; a refresh committed every row |
| 1 | not proved |
| 2 | usage error: a flag, a missing file, a node the file lacks |
| 3 | unsupported: a construct outside sverify's model ([sverify.errors.UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError)) |
| 4 | refused: no route takes a proved node to the engine |
| 5 | time or memory budget exceeded |
| 6 | a refresh committed with rows quarantined |
| 7 | a refresh held a node: a condition failed on the batch, or a run-time check fired, and the node committed nothing |
| 8 | error: the file raised outside a run-time check, I/O, a crash |

With 6 or 7, [refresh](../reference/Node.refresh.md#sverify.Node.refresh) prints [Refresh.alert()](../reference/types.Refresh.md#sverify.types.Refresh.alert) after the summary, and its JSON has `"outcome"` and `"alert"` ([bad rows](how-to-quarantine.md)). `--examples` adds the rows that broke a condition to both. These are rows of your data that otherwise stay out of CI artifacts and issues.

`--timeout` bounds proof, planning and checking. Its default is 30 s, or `SVERIFY_TIMEOUT`, and 0 turns it off. A dbt project has no default timeout: `sverify check` hands it to sverify-dbt, which sets a limit only when you pass `--timeout`.

A refresh moving data has no time limit. `--memory-limit` (or `SVERIFY_MEMORY_LIMIT`, such as `2GB`) bounds it. On DuckDB the limit is DuckDB's `memory_limit`, past which DuckDB spills to a temporary directory (`SVERIFY_TEMP_DIRECTORY`). On Spark it is the driver memory. Sverify sets no default of its own. When the limit is unset, each engine keeps its own: DuckDB 80 % of the machine's memory ([DuckDB's configuration](https://duckdb.org/docs/stable/configuration/overview)) and Spark's driver 1 GB ([Spark's configuration](https://spark.apache.org/docs/latest/configuration.html)).

The limit does not reach Polars, which has no memory cap to set ([issue \#783](https://github.com/AlexanderNenninger/sverify/issues/783)). With `--engine polars` the command says so. A proof has its own cap, `SVERIFY_CHECKER_MEMORY_MB` ([Environment variables](#environment-variables)), since its memory does not grow with the data.

Past any of these budgets the call raises [sverify.errors.MemoryLimitError](../reference/errors.MemoryLimitError.md#sverify.errors.MemoryLimitError), whose `.stage`, `.limit` and `.setting` say which budget. The node that ran out commits nothing, and the nodes refreshed before it keep their commits. The command stops with the budget's exit code (5) and reports what was proved before it ([test_memory_limits.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_memory_limits.py)).

`sverify.cli.discover(path)` does what `check` does for one Python file, from Python. It raises `UsageError` for a SQL file or a dbt project, and it has no multi-target form, `--require-proved` or output format.


# In pre-commit

The hook `sverify-check` ([.pre-commit-hooks.yaml](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/.pre-commit-hooks.yaml)) runs one `sverify check` on the pipeline files a commit changes. It fails with the worst exit code among them. The hook uses the sverify installed where pre-commit runs, so install sverify 0.10.0 or later there first (pre-commit 4.4 or later). Releases from 0.10.0 on carry the hook:

``` yaml
repos:
  - repo: https://github.com/AlexanderNenninger/sverify
    rev: v0.10.0
    hooks:
      - id: sverify-check
```

Its files are `pipelines/*.py` without the `_` helpers, as in the [pipelines template](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/templates/pipelines/README.md). For another layout, set `files`. For flags each check takes, set `args` (such as `[--timeout, "60"]`). A file that defines no contracted transform is skipped beside others. It exits 2 when it is the only one, as `check` does for one target. CI's [action](../reference/engines.Setting.md#sverify.engines.Setting.action) job runs the hook on a copy of the template.


# Environment variables

Each variable sets what a flag or a keyword sets. A flag or a keyword you give wins over the variable, and the variable wins over the default.

| Variable | Flag | Python | Default | Sets |
|----|----|----|----|----|
| `SVERIFY_CHECKER` |  |  | the checker an installed engine profile names, else the bundled one | the path to a `substrait-check` binary, such as your own `lake build`; a report's JSON records the checker's SHA-256 and which of the three it was (`checker.source`: `env`, the profile's distribution, or `bundled`) |
| `SVERIFY_CHECKER_MEMORY_MB` |  |  | 4096 | the memory, in MB, one checker request may take before the checker is stopped and the request raises [sverify.errors.MemoryLimitError](../reference/errors.MemoryLimitError.md#sverify.errors.MemoryLimitError) (Linux and macOS); 0 turns the cap off |
| `SVERIFY_COUNTEREXAMPLES` |  | `verify(counterexamples=)` | 200 | how many inputs are tried per unproved postcondition; 0 skips the search |
| `SVERIFY_TIMEOUT` | `--timeout` |  | 30 | seconds for proof, planning and checking; 0 turns it off |
| `SVERIFY_MEMORY_LIMIT` | `--memory-limit` |  | each engine's own | DuckDB's `memory_limit` and Spark's driver memory, such as `2GB`; not Polars |
| `SVERIFY_TEMP_DIRECTORY` |  |  | a directory under the system's temporary one | DuckDB's `temp_directory`, where it spills past the memory limit |
| `SVERIFY_STATE_LOCATION` |  |  | a directory under the system's temporary one | where Polars and Spark write an incremental view's state as Parquet parts, in a run directory per process: a directory (a relative one is taken in the working directory of the first write), or a URI (`s3://bucket/state`) that the driver and every executor read and write ([View state](../design/how-it-works.md#view-state)) |
| `SVERIFY_CACHE` |  |  | on | [off](../reference/types.RetentionReport.md#sverify.types.RetentionReport.off), `0`, `false` or `no` turns the proof cache off ([Checking without running](#checking-without-running)) |
| `SVERIFY_CACHE_DIR` |  |  | `$XDG_CACHE_HOME/sverify`, else `~/.cache/sverify` | where the proof cache lives |
| `SVERIFY_SECRETS` |  | `Resolver.from_config(path)` | the nearest `pyproject.toml` | the TOML file whose `[tool.sverify.secrets]` table configures named secrets ([Credentials](how-to-credentials.md)) |
| `SVERIFY_ALLOW_CLEARTEXT` |  |  | off | `1` or `true` lets a token go over `http://` to another host, for a network that is private itself: the secrets backend's token and the lineage API key ([Credentials](how-to-credentials.md)) |
| `SVERIFY_PREBUILT_CHECKER` |  |  |  | for contributors: an editable install links this checker and skips `lake build` |
