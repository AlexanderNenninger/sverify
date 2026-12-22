"""#1205: the `raise` sites of a refusal that name no exit do not grow.

`sverify_dev.exits` finds each refusal in `src/sverify` and says whether its
message names an exit (an issue, a link, what to write or run), only hints at
what is accepted, or names nothing. `exits_baseline.json` holds the count of
the last kind per file; it only goes down. A new refusal with no exit, or an
old one that loses its exit, fails here; one that gains an exit asks for the
baseline to be lowered:

    python -m sverify_dev.exits --write-baseline
"""

import json

import pytest

from _repo import needs_repo

pytestmark = needs_repo

exits = pytest.importorskip("sverify_dev.exits")


def test_no_new_refusal_without_an_exit():
    base = json.loads(exits.BASELINE.read_text())
    now = exits.unnamed_by_file()
    risen = {f: (base.get(f, 0), n) for f, n in now.items() if n > base.get(f, 0)}
    assert not risen, (
        "a refusal that names no exit (and no hint) is new, as (baseline, now) per file: "
        f"{risen}. Say what the user can do (an issue, an argument, a rewrite); "
        "`python -m sverify_dev.exits --sites` lists them."
    )


def test_baseline_is_lowered_with_the_count():
    base = json.loads(exits.BASELINE.read_text())
    now = exits.unnamed_by_file()
    assert now == base, (
        f"refusals without an exit: {sum(now.values())} now, {sum(base.values())} in the "
        "baseline; lower it with `python -m sverify_dev.exits --write-baseline`"
    )


def test_every_real_site_of_an_own_exit_class_carries_an_action():
    """The classifier counts `SqlUnsupported` and `WriterUnsupported` as naming
    an exit: build each real site's message (its text and its hint) with the
    class and check the result."""
    from sverify.plan_json import ProducerUnsupported, SqlUnsupported
    from sverify.sql.core._base import WriterUnsupported

    classes = {
        "SqlUnsupported": SqlUnsupported,
        "WriterUnsupported": WriterUnsupported,
        "ProducerUnsupported": ProducerUnsupported,
    }
    bad = []
    for s in exits.sites():
        cls = classes.get(s.cls)
        if cls is None:
            continue
        kwargs = {"hint": s.hint} if s.hint else {}
        text = str(cls(s.message, **kwargs))
        if not exits.EXIT.search(text):
            bad.append(f"{s.file}:{s.line}: {text}")
    assert not bad, "\n".join(bad)


def test_each_refusal_class_keeps_its_hint_as_a_field() -> None:
    """#3891: `hint`, which ends the message, is also `UnsupportedError.hint`,
    for the writer's refusals as for the lift's and the producer's; a real
    writer site (a date out of range) carries it too."""
    from sverify.errors import UnsupportedError
    from sverify.plan_json import ProducerUnsupported, SqlUnsupported
    from sverify.sql.core import _base

    for cls in (SqlUnsupported, ProducerUnsupported, _base.WriterUnsupported):
        e = cls("x is not supported", hint="write y")
        assert isinstance(e, UnsupportedError)
        assert e.hint == "write y", cls
        assert str(e).endswith("; write y"), cls
        assert e.why == "x is not supported", cls
        # A site without a hint gives the class's general exit, a field too (#4945).
        general = cls("x is not supported")
        assert general.hint and general.why == "x is not supported", cls
        assert str(general) == f"{general.why}; {general.hint}", cls
    with pytest.raises(_base.WriterUnsupported) as e:
        _base._date_text(10**9)
    assert e.value.hint == _base.RANGE_HINT
    assert str(e.value).endswith(_base.RANGE_HINT)


def test_the_exits_of_data_and_composition_refusals_are_pinned() -> None:
    """#1056, #1057: the text a user acts on."""
    import inspect

    from sverify import _unsupported
    from sverify.cli import _main
    from sverify.contracts import CompositionError

    assert 'on_violation="quarantine"' in _unsupported.ROWS_ASIDE
    assert 'on_violation="hold"' in _unsupported.ROWS_HELD
    assert "SVERIFY_TIMEOUT" in inspect.getsource(_main)
    assert "on_unproved=" in inspect.getsource(CompositionError.__init__)
