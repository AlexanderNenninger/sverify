"""Snowflake's dialect for sverify's own tests, from `sverify-snowflake`
(`engines/snowflake/`, #3872). `sverify[all]` does not bring that package (its
wheel carries a checker of its own), so the wheel tests run without it: a test
that writes Snowflake SQL takes `SNOWFLAKE` from here and skips there.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

try:
    from sverify_snowflake.dialect import SNOWFLAKE
except ImportError:
    SNOWFLAKE = cast(Any, None)

#: The mark of a test that writes Snowflake SQL.
needs_snowflake = pytest.mark.skipif(SNOWFLAKE is None, reason="sverify-snowflake is not installed")


def snowflake_param() -> Any:
    """`SNOWFLAKE` as a parameter, skipped where the package is missing."""
    return pytest.param(SNOWFLAKE, marks=needs_snowflake)
