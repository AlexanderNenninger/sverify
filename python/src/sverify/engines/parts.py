"""The parts store, the base of an engine's runtime that keeps a pipeline's
state as Parquet files it writes and reads itself (Polars's, Spark's). Outside
the 1.x promise, like `sverify.profiles` (`docs/stability.md`).

An engine subclasses `Backend` with its frames and `PartsStore` with its
runtime, mixing in `PartsRows` for row matches on its frames; `PartsState`
is the state it holds, made of `Part`s, and `Lazy` a frame not computed yet,
as a merge plan's input; `free_name` names a helper column apart from the
user's, and `part_glob` matches a part's files. `sverify._parts` has the design.
"""

from __future__ import annotations

from sverify._parts import (
    Backend,
    Lazy,
    Part,
    PartsRows,
    PartsState,
    PartsStore,
    part_glob,
)
from sverify._user_text import free_name

__all__ = [
    "Backend",
    "Lazy",
    "Part",
    "PartsRows",
    "PartsState",
    "PartsStore",
    "free_name",
    "part_glob",
]
