"""The suite's default engine (`_default_engine.py`): a test gets one only for a
call that names none, so sverify asking for one inside a call fails (#5003)."""

from __future__ import annotations

import pytest

import sverify as sv
from sverify import _engines, _store
from sverify.engine import Connection

pytest.importorskip("sverify_duckdb")
pytest.importorskip("sverify_polars")
pytestmark = pytest.mark.skipif(
    len(_engines.LOCAL) < 2, reason="one engine is the default of its own"
)
REFUSED = "several engines run plans here"


def test_a_call_without_an_engine_gets_duckdb() -> None:
    assert sv.connect().engine == "duckdb"


def test_a_request_inside_a_call_that_names_one_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bugs of #5073: a call that names its engine, or that needs none,
    asked for the default further in."""

    def asks(self: Connection) -> str:
        return _engines.default()

    monkeypatch.setattr(Connection, "_in_ibis", asks)
    with pytest.raises(ValueError, match=REFUSED):
        sv.connect("duckdb")


def test_engineless_work_under_an_engine_asks_for_none() -> None:
    with _store.running_on("polars"):
        assert _store.engineless()[0] == "polars"
    with pytest.raises(ValueError, match=REFUSED):
        _store.engineless()


def test_the_variable_a_test_sets_is_sverify_s_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_engines.ENGINE_VARIABLE, "polars")
    assert sv.connect().engine == "polars"
