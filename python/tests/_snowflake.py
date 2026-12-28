"""Snowflake's dialect for sverify's own tests, from `sverify-snowflake`
(`engines/snowflake/`, #3872). `sverify[all]` does not bring that package (its
wheel carries a checker of its own), so the wheel tests run without it: a test
that writes Snowflake SQL takes `SNOWFLAKE` from here and skips there. It runs
under the `snowflake` backend, whose CI job has the package and its checker and
sets `SVERIFY_REQUIRE_SNOWFLAKE`: a missing one fails that job.
"""

from __future__ import annotations

import os
from typing import Any, cast

import pytest

try:
    from sverify_snowflake.dialect import SNOWFLAKE
except ImportError:
    SNOWFLAKE = cast(Any, None)

if os.environ.get("SVERIFY_REQUIRE_SNOWFLAKE"):
    import sverify_snowflake

    path = sverify_snowflake.checker()
    if path is None or not path.is_file():
        raise RuntimeError("SVERIFY_REQUIRE_SNOWFLAKE is set and there is no Snowflake checker")

_MARKS = (
    pytest.mark.skipif(SNOWFLAKE is None, reason="sverify-snowflake is not installed"),
    pytest.mark.backend("snowflake"),
)


def needs_snowflake(test: Any) -> Any:
    """The decorator of a test that writes Snowflake SQL."""
    for mark in _MARKS:
        test = mark(test)
    return test


def snowflake_param(value: Any = SNOWFLAKE) -> Any:
    """`value` as the parameter of a test's Snowflake case."""
    return pytest.param(value, marks=_MARKS)
