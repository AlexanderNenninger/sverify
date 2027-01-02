"""What Spark's store does to a session and to the files of a state, without a session."""

from typing import Any

import pyarrow as pa
import pytest

from sverify import _parts
from sverify._weighted import WEIGHT
from sverify_spark.engine import setting
from sverify_spark.store import SparkBackend

KEY = "spark.sql.shuffle.partitions"


class Conf(dict):
    """A session's settings, as `spark.conf` gives them."""

    set = dict.__setitem__
    unset = dict.__delitem__


class Session:
    def __init__(self, **conf: str):
        self.conf: Any = Conf(conf)


@pytest.mark.parametrize("own", [None, "7"])
@pytest.mark.parametrize("first_out", [0, 1])
def test_overlapping_blocks_put_the_session_s_own_setting_back(own, first_out):
    """#5847: the block that began second took the first one's value for the session's, and
    left it there when it ended last."""
    spark: Any = Session(**({} if own is None else {KEY: own}))
    blocks = [setting(spark, KEY, "10"), setting(spark, KEY, "20")]
    for block in blocks:
        block.__enter__()
    assert spark.conf[KEY] == "20"
    blocks.pop(first_out).__exit__(None, None, None)
    # The block that still runs keeps its own value.
    assert spark.conf[KEY] == ("20" if first_out == 0 else "10")
    blocks.pop().__exit__(None, None, None)
    assert spark.conf.get(KEY) == own
    with pytest.raises(OSError, match="lost"), setting(spark, KEY, "30"):
        raise OSError("lost")
    assert spark.conf.get(KEY) == own


def test_a_setting_that_spark_refuses_leaves_the_session_as_it_was():
    spark: Any = Session(**{KEY: "7"})

    def refuse(key: str, value: str) -> None:
        raise ValueError(value)

    spark.conf.set = refuse
    with pytest.raises(ValueError, match="ten"), setting(spark, KEY, "ten"):
        pass
    del spark.conf.set
    with setting(spark, KEY, "10"):
        assert spark.conf[KEY] == "10"
    assert spark.conf[KEY] == "7"


def test_a_failed_write_to_a_uri_raises_its_own_error_without_a_jvm(monkeypatch):
    """#5827: a Spark Connect session has no `_jvm`, and the clean-up's error replaced the
    write's."""

    class Connect(Session):
        def __getattr__(self, name: str) -> Any:
            raise AttributeError(f"[JVM_ATTRIBUTE_NOT_SUPPORTED] {name}")

    class Failing(SparkBackend):
        def write(self, *_: Any, **__: Any) -> int:
            raise OSError("no space left")

    monkeypatch.setenv("SVERIFY_STATE_LOCATION", "s3://bucket/state")
    monkeypatch.setattr(_parts, "_DIR", None)
    schema = pa.schema([(WEIGHT, pa.int64())])
    with pytest.raises(OSError, match="no space left"):
        _parts.write_part(Failing(Connect()), None, schema)
