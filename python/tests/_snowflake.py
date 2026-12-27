"""Snowflake's dialect for sverify's own tests, from `sverify-snowflake`
(`engines/snowflake/`, #3872). `sverify[all]` does not bring that package (its
wheel carries a checker of its own), so the wheel tests run without it. That
checker states which functions Snowflake runs (#5011), and sverify's own doesn't:
a test that writes Snowflake SQL takes `SNOWFLAKE` from here and skips without
the package or its checker. The Snowflake workflow has both and runs them.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from sverify import _checker, _plugins

try:
    from sverify_snowflake.dialect import SNOWFLAKE

    _checker.engine_entry(_plugins.plugins()["snowflake"])
except (ImportError, FileNotFoundError):  # `EngineMissingError` is an `ImportError`
    SNOWFLAKE = cast(Any, None)

#: The mark of a test that writes Snowflake SQL.
needs_snowflake = pytest.mark.skipif(
    SNOWFLAKE is None, reason="no sverify-snowflake with its checker"
)


def snowflake_param() -> Any:
    """`SNOWFLAKE` as a parameter, skipped where the package is missing."""
    return pytest.param(SNOWFLAKE, marks=needs_snowflake)
