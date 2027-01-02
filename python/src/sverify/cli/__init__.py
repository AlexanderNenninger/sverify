"""The `sverify` command: check, fix and run a pipeline's file from a shell,
a CI job or an agent.

    sverify check pipelines/orders.py            # prove every transform and node
    sverify check pipelines/orders.py:paid       # one node (or transform)
    sverify check pipelines/orders.py --full     # with each node's full report
    sverify check pipelines/orders.py --fix      # write needed preconditions into requires=
    sverify check pipelines/orders.py --diff     # show what --fix would write
    sverify check models/orders.sql --schema schemas.yaml   # one SQL query
    sverify check path/to/dbt_project            # a dbt project, through sverify-dbt
    sverify refresh pipelines/orders.py:paid     # run a node, report what changed
    sverify explain may_be_false                 # what a [code] of check's output means
    sverify manifest derive duckdb mydb          # write the manifest of an engine on DuckDB
    sverify manifest seal mydb.json              # seal one that you wrote by hand

`check` imports the file, so its top-level code runs: every contracted
transform it applies is proved, a node's on its sources' schemas, and a proof that fails
is reported instead of raised. A `refresh()` in the file must sit under
`if __name__ == "__main__":`; while sverify checks, it raises. The output
starts with the contract in plain words: what the output guarantees, what
each refresh checks on the data, and what is not proved, each finding with
a code that `explain` expands.

Every command but `contract export` and `manifest` takes `--format`: `text` (the default) or
`json`, one compact document per line (one line for one target), in the format of
`sverify/schemas/cli.schema.json` that embeds each node's `Report.to_json()`; `check` also writes
`github` (workflow commands that annotate a pull request's lines) and `sarif`
(SARIF 2.1.0, for code scanning) and `junit` (JUnit XML). `github`, `sarif`
and `junit` are also functions here, for a tool that builds its own findings.
`--timeout` (default 30 s, `SVERIFY_TIMEOUT`;
0 turns it off; a dbt project has no default) bounds proof, planning and
checking, never a refresh moving data; `--memory-limit`
(`SVERIFY_MEMORY_LIMIT`, such as `2GB`) is DuckDB's
`memory_limit`, past which it spills to a temporary directory
(`SVERIFY_TEMP_DIRECTORY`). A breach of either stops the call before the
sink of the node being refreshed commits; in a group, the nodes before it
stay committed.

Exit codes (`ExitCode`), from the best to the worst, so that the worst of
several runs is their `max`: 0 proved, or unproved postconditions checked
on the data without `--require-proved` (a refresh committed every row), 1 not
proved, 2 usage error, 3 unsupported, 4 refused (no route to the engine), 5
time or memory budget exceeded, 6 a refresh committed with rows quarantined,
7 a refresh held a node (a condition failed, or a run-time check fired), 8
error. A `refresh` that exits 6 or 7 prints
`Refresh.alert()`'s text after the summary; its JSON's `status` says
`"quarantined"` or `"held"`, with
`"outcome"` and `"alert"`. Rows of your data, the quarantine's
`examples` and the alert's tables, appear only with `--examples`.

* `main` runs the command with given arguments and returns its exit code.
* `discover` imports a file the way `check` does and returns a `Discovery`:
  each application of a contracted transform as a `Checked`, with its
  `sverify.Report`.
* `summary` is the plain-language contract of a report, as `check` prints it.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING

from sverify.cli._common import ExitCode
from sverify.cli._discover import Checked, Discovery, load
from sverify.cli._formats import github, junit, sarif
from sverify.cli._limits import budget
from sverify.cli._main import main

if TYPE_CHECKING:
    from sverify.report import Report


def summary(report: Report, sources: Collection[str] | None = None) -> dict[str, list[str]]:
    """The plain-language contract of a report, as `check` prints it: its
    `guarantees`, what each run `checks` on the data, and what is `not_proved`.
    With `sources`, the checks cover those tables only."""
    return report._plain_contract(sources)


def discover(path: str | Path) -> Discovery:
    """Import the Python file at `path` and prove every contracted
    transform it applies, as `sverify check` does.

    A transform applied to sources or nodes is proved on their schemas; one
    that is not proved, or whose precondition does not follow from the
    transform feeding it, is recorded instead of raising. A `refresh()`
    that runs at import raises (put it under `if __name__ == "__main__":`).

    Args:
        path: The file.

    Returns:
        A `Discovery`: the applications (`checked`), with their reports and
        the file's variables that hold their nodes; the transforms it
        never applies (`unchecked`); and what stopped the import, if
        anything (`error`).

    Raises:
        FileNotFoundError: There is no file at `path`.
        UsageError: `path` is not a `.py` file; `discover` reads no SQL
            file or dbt project.
    """
    return load(path, everywhere=False)


__all__ = [
    "Checked",
    "Discovery",
    "ExitCode",
    "budget",
    "discover",
    "github",
    "junit",
    "main",
    "sarif",
    "summary",
]
