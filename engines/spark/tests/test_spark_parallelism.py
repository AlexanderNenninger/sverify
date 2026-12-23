"""The number of tasks a Spark session's state is split for."""

from types import SimpleNamespace

import pytest

from sverify_spark import scan
from sverify_spark.store import SparkBackend


@pytest.mark.parametrize(("setting", "tasks"), [("8", 8), ("auto", 200)])
def test_a_connect_sessions_shuffle_partitions_stand_in(monkeypatch, setting, tasks) -> None:
    """Spark Connect has no `sparkContext` (#4321), and Databricks sets
    `auto`, where Spark's default stands in."""
    monkeypatch.setattr(scan, "is_connect", lambda spark: True)
    backend = SparkBackend.__new__(SparkBackend)
    backend.spark = SimpleNamespace(conf=SimpleNamespace(get=lambda key: setting))
    assert backend.parallelism() == tasks
