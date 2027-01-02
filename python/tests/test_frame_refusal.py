"""An engine refuses a window function over one frame alone, by a pair in
`EnginePlugin.refuses` (#5669)."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import ibis
import pytest

from sverify import _checker, _plugins, _support
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import Unsupported, dialect_of
from sverify.sql.core import to_sql

T = ibis.table({"g": "int64", "o": "int64", "x": "int64"}, name="t")
_FRAMES: dict[str, dict[str, Any]] = {
    "ROWS": {"rows": (None, 0)},
    "RANGE": {"range": (None, 0)},
    "ROWS offset": {"rows": (-2, 0)},
    "RANGE offset": {"range": (-2, 0)},
}


def _plan(frame: str, fn: str = "nth_value") -> dict:
    x = {"nth_value": T.x.nth(1), "sum": T.x.sum(), "lag": T.x.lag()}[fn]
    over = {} if fn == "lag" else _FRAMES[frame]
    w = ibis.window(group_by="g", order_by="o", **over)
    return json.loads(to_substrait_json(T.select("g", y=x.over(w))))


def _refuse(monkeypatch: pytest.MonkeyPatch, refuses: dict) -> None:
    """Install `acme`, DuckDB with the refusals `refuses`: the checker states of it what it
    states of DuckDB."""
    found = _plugins.plugins()
    acme = dataclasses.replace(
        found["duckdb"],
        engine="acme",
        refuses=refuses,
        dialect=lambda: dialect_of("duckdb"),
    )
    assert _plugins._unknown_name(acme) is None  # noqa: SLF001
    monkeypatch.setattr(_plugins, "plugins", lambda: {**found, "acme": acme})
    asked = _checker.engine_entry
    monkeypatch.setattr(
        _checker, "engine_entry", lambda p: asked(found["duckdb"] if p is acme else p)
    )


@pytest.mark.parametrize(
    ("key", "refused"),
    [
        ("ROWS", {"ROWS", "ROWS offset"}),
        ("RANGE", {"RANGE", "RANGE offset"}),
        ("ROWS offset", {"ROWS offset"}),
        ("RANGE offset", {"RANGE offset"}),
    ],
)
def test_a_pair_refuses_its_frames_alone(
    monkeypatch: pytest.MonkeyPatch, key: str, refused: set[str]
) -> None:
    _refuse(monkeypatch, {("nth_value", key): ("no such frame", "")})
    for frame in _FRAMES:
        _support.check(_plan(frame, "sum"), "acme")
        _support.check(_plan(frame), "duckdb")
        if frame in refused:
            with pytest.raises(ValueError, match="nth_value over the frame"):
                _support.check(_plan(frame), "acme")
        else:
            _support.check(_plan(frame), "acme")


def test_the_refusal_names_the_function_and_the_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    """`to_sql` refuses as the check does, before it writes."""
    _refuse(monkeypatch, {("nth_value", "RANGE offset"): ("ACME-7", "see acme#7")})
    acme = type(dialect_of("duckdb"))("acme")
    with pytest.raises(Unsupported) as e:
        to_sql(json.dumps(_plan("RANGE offset")), acme)
    why = "nth_value over the frame RANGE BETWEEN 2 PRECEDING AND CURRENT ROW on acme: ACME-7"
    hint = "run it with engine='duckdb' (see acme#7)"
    assert (str(e.value), e.value.why, e.value.hint) == (f"{why}; {hint}", why, hint)
    assert "NTH_VALUE" in to_sql(json.dumps(_plan("ROWS offset")), acme)


def test_a_refusal_for_good_waits_where_the_route_asks_later(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _refuse(monkeypatch, {("nth_value", "RANGE offset"): ("no such frame", "")})
    _support.check(_plan("RANGE offset"), "acme", for_good=False)
    with pytest.raises(ValueError, match="no such frame; rewrite this step$"):
        _support.check(_plan("RANGE offset"), "acme")


def test_the_plain_refusal_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    _refuse(monkeypatch, {("nth_value", "RANGE"): ("no such frame", "")})
    asked = _checker.engine_entry
    plain = _checker.RefusedFunction("nth_value", "no NTH_VALUE", (), None)
    monkeypatch.setattr(
        _checker,
        "engine_entry",
        lambda p: dataclasses.replace(asked(p), refused={"nth_value": plain}),
    )
    with pytest.raises(ValueError, match="no NTH_VALUE; rewrite this step$"):
        _support.check(_plan("RANGE offset"), "acme")
