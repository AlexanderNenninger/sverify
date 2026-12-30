"""The parts store, the base of an engine's store that keeps a pipeline's
state as Parquet files it writes and reads itself (Polars's, Spark's). Outside
the 1.x promise (`docs/stability.md`).

An engine subclasses `Backend` with its frames and `PartsStore` with its
store, mixing in `PartsRows` for row matches on its frames; `PartsState`
is the state it holds, made of `Part`s, and `Lazy` a frame not computed yet,
as a merge plan's input; `part_files` lists a part's files. `WEIGHT` is
the column of a weighted table that holds each row's copies, `fresh` names a
helper column apart from the user's, and a merge plan reads the two tables it
adds up as `MERGE_A` and `MERGE_B`. `probed_footer_type` says whether a Parquet
footer's bounds may skip row groups for a type, and `double_of` gives a type
with each FLOAT in it a DOUBLE, to tell where a cast rounds, which a writer
reports as `misfit` says. `holding` runs a function with a
lock held that a Ctrl-C can't leave behind. `sverify._parts` has the design.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from sverify._meta import WEIGHT, fresh
from sverify._plugins import MERGE_A, MERGE_B, probed_footer_type
from sverify._scan import double_of, misfit
from sverify._threads import holding
from sverify._to_schema import to_schema

if TYPE_CHECKING:
    from sverify._parts import (
        Backend,
        Lazy,
        Part,
        PartsRows,
        PartsState,
        PartsStore,
        part_files,
    )

# The store itself, imported on first use (PEP 562): an engine that keeps its
# state otherwise (DuckDB's) takes only the column names from here.
_LAZY = frozenset(
    {"Backend", "Lazy", "Part", "PartsRows", "PartsState", "PartsStore", "part_files"}
)


def __getattr__(name: str) -> Any:
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module("sverify._parts"), name)
    globals()[name] = value
    return value


__all__ = [
    "MERGE_A",
    "MERGE_B",
    "WEIGHT",
    "Backend",
    "Lazy",
    "Part",
    "PartsRows",
    "PartsState",
    "PartsStore",
    "double_of",
    "fresh",
    "holding",
    "misfit",
    "part_files",
    "probed_footer_type",
    "to_schema",
]
