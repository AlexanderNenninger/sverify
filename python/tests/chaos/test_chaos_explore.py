"""Hypothesis picks where and when refreshes fail, and what happens between them.

In the first test, a run is a few rounds: the sources change some number of times, then a
refresh runs with at most one fault armed, at any point the world reaches,
before or after its `nth` call (so the second or third sink, or a later
plan). Failed refreshes are left as they are. At the end, a refresh with no
fault must bring every sink up to date, in this process and in a restarted
one (`_world.check`).

In the others, a run is any order of events (`_events`): failed and repeated
refreshes, restarts, a second job, a source that changes, expires rows or is
created again, another writer. The stored tables are checked after each refresh.
Runs with the events of an open issue (`_events.OPEN`) may fail, so that a run
finds new ones.

`SVERIFY_CHAOS_EXAMPLES` sets the budget (default 200; `poe test-chaos` runs
2000): that many runs of the first test, and a quarter for each setting of the
other. `SVERIFY_CHAOS_SEED` repeats a run. A run ends by printing how many scripts
failed as an open issue does, and how the refreshes after each kind of event ended.
CI runs the tests marked `in_ci`: a few fixed orders, and those of the issues that
`_events` lists.
"""

from __future__ import annotations

import os
import secrets
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, note, seed, settings
from hypothesis import strategies as st

import _events
from _events import (
    FIXED,
    HELD,
    OPEN,
    SAVED,
    SETTINGS,
    Change,
    Fault,
    Known,
    Maintain,
    Meddle,
    Refresh,
    Restart,
    Sample,
    Timeline,
    known,
    result,
)
from _faults import POINTS_BY_KIND, Faults
from _ledger import Violation
from _world import SETUPS, World, check, quiet

EXAMPLES = int(os.environ.get("SVERIFY_CHAOS_EXAMPLES", "200"))
SEED = int(os.environ.get("SVERIFY_CHAOS_SEED") or secrets.randbelow(2**32))

fault = st.one_of(
    st.none(),
    st.tuples(
        st.sampled_from(sorted({p for ps in POINTS_BY_KIND.values() for p in ps})),
        st.sampled_from(["before", "after"]),
        st.integers(1, 4),
    ),
)
rounds = st.lists(st.tuples(st.integers(0, 2), fault), min_size=1, max_size=4)


@settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(kind=st.sampled_from(sorted(POINTS_BY_KIND)), rounds=rounds)
def test_any_fault_is_recovered(monkeypatch, scenario, kind, rounds):
    scenario["setup"] = {"name": kind, "rounds": rounds}
    root = Path(tempfile.mkdtemp(prefix="chaos-"))
    with monkeypatch.context() as m:
        SETUPS[kind].use(m)
        try:
            run(SETUPS[kind].world(root / "w"), rounds)
        finally:
            shutil.rmtree(root, ignore_errors=True)


def run(world: World, rounds) -> None:
    world.create()
    job = world.job()
    step = 0
    for changes, f in rounds:
        for _ in range(changes):
            step += 1
            world.step(step)
        with Faults() as faults:
            if f is not None and f[0] in POINTS_BY_KIND[world.kind]:
                faults.arm(f[0], when=f[1], nth=f[2])  # type: ignore[arg-type]
            try:
                job.refresh()
                note(f"refresh with {f}: ok")
            except Exception as e:  # noqa: BLE001
                note(f"refresh with {f}: {e!r}")
    job.refresh()
    check(world, job)
    quiet(job)
    fresh = world.job()
    fresh.refresh()
    check(world, fresh)


# -- events in any order (`_events`) --------------------------------------------


def play_in(name: str, script) -> Any:
    """Play `script` in the setting `name`."""
    root = Path(tempfile.mkdtemp(prefix="chaos-"))
    world = SETTINGS[name].world(root / "w").create()
    try:
        world.play(list(script))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        SAVED.clear()
        HELD.clear()
    return world


def explore(scenario, name: str, max_examples: int, number: int) -> None:
    """Play random scripts, the same ones for the same `number`. One with the
    events of an open issue may fail."""
    ends: Counter[str] = Counter()
    scenario["ends"] = ends

    @seed(number)
    @settings(
        max_examples=max_examples, deadline=None, suppress_health_check=[HealthCheck.too_slow]
    )
    @given(script=SETTINGS[name].events())
    def scripts(script):
        scenario["setup"] = {"name": name, "script": script}
        try:
            world = play_in(name, script)
        except Exception as e:
            if (issue := known(script, e)) is None:
                e.add_note(
                    f"SVERIFY_CHAOS_SEED={number} finds it again. This plays it alone:\n\n"
                    f"from _columns import *\nfrom _events import *\n"
                    f"from test_chaos_explore import play_in\n\n\n"
                    f"def test_it():\n    play_in({name!r}, {script!r})\n"
                )
                raise
            ends[f"script failed as #{issue} does"] += 1
        else:
            ends["script left every table right"] += 1
            for (last, end), n in world.ends.items():
                ends[f"refresh after {last}: {end}"] += n

    scripts()


ANY_SETTING = pytest.mark.parametrize(
    "name",
    [pytest.param(n, marks=pytest.mark.backend(s.engine)) for n, s in sorted(SETTINGS.items())],
)


@ANY_SETTING
def test_stored_tables_are_right_after_any_order_of_events(scenario, name):
    explore(scenario, name, EXAMPLES // 4, SEED)


@pytest.mark.in_ci
@pytest.mark.slow
@ANY_SETTING
def test_stored_tables_are_right_after_a_few_orders_of_events(scenario, name):
    """The same scripts in every run, so a pull request fails for its own change only."""
    explore(scenario, name, 8, 0)


def orders(issues: dict[int, Known]):
    """The orders of events of each issue, as test cases."""
    return pytest.mark.parametrize(
        ("issue", "script"),
        [
            pytest.param(issue, list(script), id=f"{issue}-{i}" if i else str(issue))
            for issue, k in sorted(issues.items())
            for i, script in enumerate([k.script, *k.others])
        ],
    )


@pytest.mark.in_ci
@orders(FIXED)
def test_the_events_of_a_fixed_issue_leave_the_tables_right(issue, script):
    for _i in range(FIXED[issue].tries):
        play_in(FIXED[issue].setting, script)


@pytest.mark.in_ci
@orders(OPEN)
def test_the_events_of_an_open_issue_still_fail(issue, script):
    """If this passes no more, #`issue` is fixed: move its entry to `FIXED`."""
    with pytest.raises(Exception) as failed:  # noqa: B017, PT011
        for _i in range(OPEN[issue].tries):
            play_in(OPEN[issue].setting, script)
    assert OPEN[issue].also(script, failed.value)


@pytest.mark.in_ci
def test_a_delete_from_final_buckets_needs_its_warning(monkeypatch):
    """Ruling 621: recorded without a word, it is a wrong table (#5759)."""
    script = FIXED[5759].script
    world = play_in("delta", script)
    assert world.erased and not world.deleted
    monkeypatch.setattr(_events, "DELETED", "a text that no warning has")
    with pytest.raises(Violation, match="hourly"):
        play_in("delta", script)


@pytest.mark.in_ci
def test_a_group_that_stopped_may_have_written_a_changed_table():
    """`kept` is written and sets the bad row aside, and then `hourly` stops at that
    row. The source drops it, and the quarantine table rightly keeps it."""
    play_in("query", [Change("spoil"), Meddle("kept"), Refresh(), Change("arrive", 2)])


@pytest.mark.in_ci
@pytest.mark.parametrize(
    ("before", "final"),
    [
        ([], False),
        ([Change("arrive", 3)], True),
        # The row that made the bucket final is gone; the bucket stays final.
        ([Change("arrive", 3), Refresh(), Change("take_back")], True),
    ],
    ids=["open", "final", "taken-back"],
)
def test_a_new_job_stops_over_final_buckets_when_the_recorded_version_is_vacuumed(before, final):
    """F464: it stops though the source has every row, and goes on without a final bucket."""
    world = play_in("delta", [*before, Refresh(), Restart(), Change("vacuum")])
    assert (("vacuum", "SinkKept") in world.ends) == final
    assert world.final == final


@pytest.mark.in_ci
def test_a_job_that_a_fault_stopped_while_it_resumed_goes_on_at_the_next_refresh():
    """Over final buckets the stop is a `SinkKept`, for that refresh only."""
    fault = Fault("state.put", "after")
    play_in(
        "delta", [Change("arrive", 5), Refresh(), Restart(), Refresh(node="hourly", fault=fault)]
    )


@pytest.mark.in_ci
def test_a_new_job_cannot_see_that_an_unreadable_sink_alone_has_a_bucket():
    """Its record doesn't count rows that expired since the last refresh, so they go
    (ruling 573, amendment A). #5865 is the same with a refresh in between."""
    play_in(
        "own", [Change("arrive", 6), Refresh(), Change("expire"), Restart(), Change("arrive", 1)]
    )


@pytest.mark.in_ci
@pytest.mark.parametrize("before", [[], [Meddle("kept")]], ids=["unchanged", "changed"])
@pytest.mark.parametrize("point", ["quarantine", "cursor"])
def test_the_quarantine_keeps_the_rows_of_a_refresh_that_never_reached_the_sink(point, before):
    """The bad row is set aside, and a fault stops the refresh before `kept` is written
    with the good rows. The source drops the bad row, and the quarantine keeps it."""
    last = Fault("delta.overwrite", "after") if before else Fault("delta.committed", "before", 3)
    fault = last if point == "quarantine" else Fault("cursor.record")
    rows = [Change("arrive", 2), Change("spoil"), Change("arrive", 1)]
    world = play_in("query", [*rows, *before, Refresh(node="kept", fault=fault)])
    assert any(k.cpu < 0 for k in world.built_from["kept"].values())


@pytest.mark.in_ci
@pytest.mark.parametrize("restarted", [False, True])
def test_a_job_keeps_the_rows_it_has_read_from_a_query(restarted):
    """One node's refresh reads the rows for all of the job's nodes: another
    still gets them once the query drops them, but not after a restart."""
    restart = [Restart()] if restarted else []
    play_in("query", [Change("arrive", 5), Refresh(node="hourly"), *restart, Change("expire")])


@pytest.mark.in_ci
@pytest.mark.parametrize(
    "script",
    [
        # Job 0 stores `kept` without rows that only job 1 read before they expired.
        [Change("arrive", 5), Refresh(1, "hourly"), Change("expire")],
        # Job 0 writes `hourly`, so job 1 starts again from the records.
        [
            Change("arrive", 5),
            Refresh(1, "hourly"),
            Refresh(0, "hourly"),
            Change("expire"),
            Change("arrive", 2),
        ],
        # Another writer deletes the expired rows of `kept`.
        [
            Change("arrive", 3),
            Maintain(between="compact"),
            Change("expire"),
            Meddle("kept"),
            Meddle("kept"),
        ],
    ],
    ids=["other-job", "started-again", "deleted"],
)
def test_expired_rows_of_a_query_that_no_table_has_stay_away(script):
    play_in("query", script)


@pytest.mark.in_ci
@pytest.mark.parametrize(
    ("where", "right"),
    [("forgotten", True), ("read", False), ("stored", False), ("source", False)],
)
def test_only_a_row_that_a_job_may_have_forgotten_can_be_missing(monkeypatch, where, right):
    """The model itself: a table without row 0 is right only if the query dropped
    the row, no job stored it there, and another job wrote a table since it was read."""
    old, new = Sample(0, 7), Sample(1, 14)
    world = Timeline(Path(), "query", rows=[new], expired=[old])
    world.read[1] = {"kept": {0: where == "read"}}
    if where == "stored":
        world.built_from["kept"] = {0: old}
    if where == "source":
        world.rows, world.expired = [old, new], []
    monkeypatch.setattr(world, "stored", lambda node: result(node, [new]))
    assert world.settle("kept", 1, True) == right
