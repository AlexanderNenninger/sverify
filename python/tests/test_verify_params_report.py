"""What `verify(params=)` reports and refuses (#4502 Z25, Z26)."""

import ibis
import ibis.expr.datatypes as dt
import pytest
from ibis import _

import sverify as sv

T = ibis.table({"a": "int64"}, name="t")


def test_an_unread_parameter_is_not_reported() -> None:
    p, unread = ibis.param(dt.int64), ibis.param(dt.int64)
    report = sv.verify(T.filter(T.a > p), params={unread: 5, p: 1}, counterexamples=0)
    text = str(report)
    assert "param1 (int64) = 1" in text
    assert "= 5" not in text


def test_a_parameter_only_a_condition_reads_is_reported() -> None:
    p, q = ibis.param(dt.int64), ibis.param(dt.int64)
    report = sv.verify(T.filter(T.a > q), requires={q: [_ > p]}, params={p: 1}, counterexamples=0)
    assert "param1 (int64) = 1" in str(report)


def test_a_postcondition_on_a_parameter_does_not_suggest_binding_alone() -> None:
    p = ibis.param(dt.int64)
    with pytest.raises(ValueError, match="params= binds the query only"):
        sv.verify(T.filter(T.a > p), ensures=[_.a > p])
