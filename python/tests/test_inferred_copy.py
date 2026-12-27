"""An inferred precondition can be copied and pickled (#5620).

`Inferred` is a `str` whose `__new__` takes the SQL and its text, so `copy` and
`pickle` rebuilt it with neither. It reaches users through `Issue.suggested_requires`.
"""

import copy
import pickle

import ibis
import pytest

import sverify as sv
from sverify.conditions import Inferred


def _inferred() -> Inferred:
    cond = Inferred('"a" IS NULL OR "a" < 5', "(_.a < 5)")
    cond.column = "a"
    cond.fact = "plain"
    return cond


def _same(a: Inferred, b: Inferred) -> None:
    assert type(b) is Inferred
    assert (str(a), a.text, a.column, a.fact) == (str(b), b.text, b.column, b.fact)


@pytest.mark.parametrize(
    "clone",
    [copy.copy, copy.deepcopy, lambda c: pickle.loads(pickle.dumps(c))],
    ids=["copy", "deepcopy", "pickle"],
)
def test_an_inferred_condition_is_rebuilt_whole(clone):
    cond = _inferred()
    _same(cond, clone(cond))


def _report():
    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    return sv.verify(t.select(x=t.a + t.b))


@pytest.mark.parametrize(
    "clone",
    [copy.copy, copy.deepcopy, lambda c: pickle.loads(pickle.dumps(c))],
    ids=["copy", "deepcopy", "pickle"],
)
def test_the_issues_of_a_report_are_rebuilt_with_their_hints(clone):
    report = _report()  # its hints have not been read
    issues = clone(report.issues)
    assert issues
    for new, old in zip(issues, report.issues, strict=True):
        assert new.hint == old.hint
        assert new.suggested_requires.keys() == old.suggested_requires.keys()
        for table, conds in old.suggested_requires.items():
            assert [str(c) for c in new.suggested_requires[table]] == [str(c) for c in conds]
