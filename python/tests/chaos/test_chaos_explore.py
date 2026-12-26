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
other. CI runs the tests marked `in_ci`: a few fixed orders, and those of the
issues that `_events` lists.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, event, given, note, settings
from hypothesis import strategies as st

from _events import FIXED, OPEN, SAVED, SETTINGS, events, known, play
from _faults import POINTS_BY_KIND, Faults
from _world import SETUPS, World, check, quiet

EXAMPLES = int(os.environ.get("SVERIFY_CHAOS_EXAMPLES", "200"))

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


def play_in(setting, script) -> None:
    root = Path(tempfile.mkdtemp(prefix="chaos-"))
    try:
        play(setting.world(root / "w").create(), list(script))
    finally:
        shutil.rmtree(root, ignore_errors=True)
        SAVED.clear()


def explore(scenario, name: str, max_examples: int, derandomize: bool = False) -> None:
    """Play random scripts. One with the events of an open issue may fail."""

    @settings(
        max_examples=max_examples,
        derandomize=derandomize,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(script=events(SETTINGS[name]))
    def scripts(script):
        scenario["setup"] = {"name": name, "script": script}
        try:
            play_in(SETTINGS[name], script)
        except Exception as e:
            if (issue := known(script, e)) is None:
                raise
            event(f"known: #{issue}")

    scripts()


ANY_SETTING = pytest.mark.parametrize(
    "name",
    [pytest.param(n, marks=pytest.mark.backend(s.engine)) for n, s in sorted(SETTINGS.items())],
)


@ANY_SETTING
def test_stored_tables_are_right_after_any_order_of_events(scenario, name):
    explore(scenario, name, EXAMPLES // 4)


@pytest.mark.in_ci
@pytest.mark.slow
@ANY_SETTING
def test_stored_tables_are_right_after_a_few_orders_of_events(scenario, name):
    """The same scripts in every run, so a pull request fails for its own change only."""
    explore(scenario, name, 8, derandomize=True)


def fails_as_known(issue: int) -> bool:
    """Whether the events of an open issue still fail, in the way it says."""
    script = list(OPEN[issue].script)
    try:
        play_in(SETTINGS[OPEN[issue].setting], script)
    except Exception as e:
        if not OPEN[issue].also(script, e):
            raise
        return True
    return False


@pytest.mark.in_ci
@pytest.mark.parametrize("issue", sorted(FIXED))
def test_the_events_of_a_fixed_issue_leave_the_tables_right(issue):
    play_in(SETTINGS[FIXED[issue].setting], FIXED[issue].script)


@pytest.mark.in_ci
@pytest.mark.parametrize("issue", sorted(OPEN))
def test_the_events_of_an_open_issue_fail_only_as_it_says(issue):
    """Passes once the issue is fixed, so that its fix can merge."""
    if fails_as_known(issue):
        pytest.xfail(f"#{issue}")


@pytest.mark.parametrize("issue", sorted(OPEN))
def test_the_open_issues_are_still_open(issue):
    assert fails_as_known(issue), f"#{issue} is fixed: move its entry from OPEN to FIXED"
