"""The test suite's backends and CI's `test` jobs: one table, read by the
suite's marks (`_suite.py`) and by CI's routing (`python/scripts/ci/changes.py`,
which loads this file by its path). Standard library only, since CI's routing
runs on the runner's own Python.
"""

#: CI's `test` jobs: the backends each runs, one after another (`poe
#: test-<backend>`), and the shards it splits into (`SVERIFY_SHARD`).
#: `test_ci_changes.py` checks each backend has its poe task.
CI_TESTS: tuple[tuple[str, int], ...] = (
    ("core", 3),
    ("duckdb", 1),
    ("polars", 1),
    ("snowflake", 1),
    ("spark", 4),
)

#: Every backend, each also a pytest mark.
BACKENDS: tuple[str, ...] = tuple(b for job, _ in CI_TESTS for b in job.split())
