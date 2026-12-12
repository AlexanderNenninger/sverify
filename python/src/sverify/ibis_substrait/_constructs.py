"""The name a user calls an Ibis operation by, for `UnsupportedError.construct` (#700).

An Ibis operation class is named for what it computes (`ArrayCollect`); the user
writes `collect`. A refusal of an operation not listed here names its class, in
snake case (`function sample` for `Sample`).
"""

import re
from typing import Any

#: Ibis operation classes, by the method the user calls: aggregates, windows, and the
#: scalar ones a refusal names.
OP_METHODS = {
    "All": "all",
    "Any": "any",
    "ApproxCountDistinct": "approx_nunique",
    "ApproxMedian": "approx_median",
    "Arbitrary": "arbitrary",
    "ArgMax": "argmax",
    "ArgMin": "argmin",
    "ArrayCollect": "collect",
    "BitAnd": "bit_and",
    "BitOr": "bit_or",
    "BitXor": "bit_xor",
    "Ceil": "ceil",
    "Correlation": "corr",
    "DateFromYMD": "date",
    "DateNow": "today",
    "ExtractAuthority": "authority",
    "ExtractFile": "file",
    "ExtractFragment": "fragment",
    "ExtractHost": "host",
    "ExtractPath": "path",
    "ExtractProtocol": "protocol",
    "ExtractQuery": "query",
    "ExtractUserInfo": "userinfo",
    "Hash": "hash",
    "Count": "count",
    "CountDistinct": "nunique",
    "CountDistinctStar": "nunique",
    "CountStar": "count",
    "Covariance": "cov",
    "CumeDist": "cume_dist",
    "DenseRank": "dense_rank",
    "First": "first",
    "Floor": "floor",
    "GroupConcat": "group_concat",
    "Lag": "lag",
    "Last": "last",
    "Lead": "lead",
    "Max": "max",
    "Mean": "mean",
    "Median": "median",
    "Min": "min",
    "Mode": "mode",
    "MultiQuantile": "quantile",
    "NTile": "ntile",
    "NthValue": "nth",
    "PercentRank": "percent_rank",
    "Quantile": "quantile",
    "RandomScalar": "random",
    "RandomUUID": "uuid",
    "MinRank": "rank",
    "Round": "round",
    "RowID": "rowid",
    "RowNumber": "row_number",
    "ScalarParameter": "param",
    "StandardDev": "std",
    "StringToDate": "to_date",
    "StringToTimestamp": "to_timestamp",
    "Sum": "sum",
    "TimeFromHMS": "time",
    "TimestampFromYMDHMS": "timestamp",
    "TimestampNow": "now",
    "Variance": "var",
}


#: Where a class name's words meet: `ExtractHost`, `StringSQLILike`.
_WORD = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

#: The operations the user calls as a function of `ibis` (`ibis.now()`), not as a
#: method of a column or a table.
IBIS_FUNCTIONS = frozenset(
    {"DateNow", "RandomScalar", "RandomUUID", "ScalarParameter", "TimestampNow"}
)


def class_construct(name: str) -> str:
    """`function <method>` for the Ibis operation class `name`: the method the user
    calls where `OP_METHODS` lists it, else the class name in snake case."""
    method = OP_METHODS.get(name) or _WORD.sub("_", name).lower()
    return f"function {method}"


def op_construct(op: Any) -> str:
    """`class_construct` of an operation."""
    return class_construct(type(op).__name__)


def op_label(name: str) -> str:
    """What a refusal calls the Ibis operation class `name`: the call the user writes
    (`ibis.now()`, `host()`) where `OP_METHODS` lists it, else the class name."""
    method = OP_METHODS.get(name)
    if method is None:
        return name
    return f"ibis.{method}()" if name in IBIS_FUNCTIONS else f"{method}()"
