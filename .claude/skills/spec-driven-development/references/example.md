# A worked example

A consumer that keeps a running total, in the three forms: the spec, the
state machine and the targeted tests. The code under test comes first, so
that the rest can be read against it.

## consumer.py

```python
class Store:
    """What survives a crash."""

    def __init__(self):
        self.total, self.offset = 0, 0

    def put_if(self, held_offset, total, offset):
        if self.offset != held_offset:
            return False
        self.write(total=total, offset=offset)
        return True

    def write(self, **fields):
        self.__dict__.update(fields)


class Stale(Exception):
    """Another process has moved the offset on, and this one stops."""


class Consumer:
    def __init__(self, log, store):
        self.log, self.store = log, store
        self.total, self.offset = store.total, store.offset

    def apply(self):
        total, offset = self.total + self.log[self.offset], self.offset + 1
        if not self.store.put_if(self.offset, total, offset):
            raise Stale
        self.total, self.offset = total, offset
```

## spec.md

````markdown
# A consumer that keeps a running total

Status: draft, until the user has read it.

A consumer reads amounts from a log and keeps their total, so that a reader
never adds up the log. It is broken when the total counts an amount twice or
not at all.

## Promises

- P1, counts once: the saved total is the sum of the first amounts of the log,
  as many as the saved offset says.
- P2, no way back: the saved offset never goes down.

## State

- `log`: the amounts, oldest first. Survives a crash.
- `saved`: the total, and the offset (how many amounts it counts). Survives.
- `held`: a running process's copy of `saved`. Lost in a crash.

At the start the log is empty, `saved` is total 0 at offset 0, and no process
runs. There are two processes, a and b.

## Steps

- append (outside): a producer appends an amount to the log, at any time.
- start: a process that is down starts and holds what is saved.
- apply: a running process with an amount past its held offset adds the next
  amount and saves the new total and offset in one write. The store refuses
  the write if the saved offset isn't the held one, and the process stops.
- crash (outside): a process stops at any time, also inside apply. What it
  held is lost, and a write has happened whole or not at all.

## What can go wrong

- F1, stop inside apply: the process stops after part of the save. Threatens
  P1: with the total and the offset in two writes, the next process counts an
  amount twice.
- F2, two at once: a process that is behind saves after another has moved the
  offset on, as in a deploy. Threatens P2: without the store's check, the
  offset goes back.

The questions about the outside gave these: a process can be lost in the
middle of a step (F1) and be two at once (F2). An amount that is lost, changed
or moved is excluded (A2).

## Assumptions

- A1: the store compares and writes in one step. On a store that can't, F2 is
  open again.
- A2: the log only grows. An amount is never changed, moved or removed.

## Questions

- Q1: may a stopped process start again by itself? Taken as: yes, through
  start, so it holds what is saved by then.
````

## test_consumer.py

```python
"""Tests of consumer.py from spec.md. P and F are the spec's ids."""

import contextlib
from collections import Counter
from unittest import mock

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

import consumer

WHO = st.sampled_from("ab")
REACHED = Counter()  # how often the schedules met each F


class Crash(BaseException):
    """The process stops. Not an Exception, so no handler in the code eats it."""


class Machine(RuleBasedStateMachine):
    code = consumer.Consumer

    def __init__(self):
        super().__init__()
        self.log = []  # the truth: every amount ever appended
        self.store = consumer.Store()
        self.process = {"a": None, "b": None}  # None while it is down
        self.highest = 0  # the highest offset saved so far, for P2

    def waiting(self, who):
        process = self.process[who]
        return process is not None and process.offset < len(self.log)

    @rule(amount=st.integers(1, 2))
    def append(self, amount):
        self.log.append(amount)

    @rule(who=WHO)
    def start(self, who):
        if self.process[who] is None:
            self.process[who] = self.code(self.log, self.store)

    @rule(who=WHO)
    def apply(self, who):
        if self.waiting(who):
            try:
                self.process[who].apply()
            except consumer.Stale:  # the stop the spec describes, and nothing else
                self.process[who] = None
                REACHED["F2"] += 1

    @rule(who=WHO, writes=st.sampled_from([None, 0, 1]))
    def crash(self, who, writes):
        """`writes` is how many writes of an apply happen before the process
        stops (F1). None stops it between two steps."""
        if writes is not None and self.waiting(who):
            left, write = [writes], consumer.Store.write

            def stops(store, **fields):
                if not left[0]:
                    raise Crash
                left[0] -= 1
                write(store, **fields)

            patched = mock.patch.object(consumer.Store, "write", stops)
            with patched, contextlib.suppress(Crash, consumer.Stale):
                self.process[who].apply()
            REACHED["F1"] += 1
        self.process[who] = None

    @invariant()
    def p1_counts_once(self):
        total, offset = self.store.total, self.store.offset
        assert total == sum(self.log[:offset]), f"P1: {total} saved for {self.log[:offset]}"

    @invariant()
    def p2_no_way_back(self):
        assert self.store.offset >= self.highest, f"P2: {self.highest} to {self.store.offset}"
        self.highest = self.store.offset


def test_random_schedules():
    REACHED.clear()
    config = settings(max_examples=200, stateful_step_count=30, deadline=None)
    run_state_machine_as_test(Machine, settings=config)
    assert REACHED["F1"] and REACHED["F2"], REACHED


def run(schedule, code=consumer.Consumer):
    """One fixed schedule of the machine's rules, with the promises checked
    after each step."""
    machine = Machine()
    machine.code = code
    for step, arguments in schedule:
        getattr(machine, step)(**arguments)
        machine.p1_counts_once()
        machine.p2_no_way_back()


STOP_INSIDE_APPLY = [
    ("append", {"amount": 1}),
    ("start", {"who": "a"}),
    ("crash", {"who": "a", "writes": 1}),
    ("start", {"who": "a"}),
]
TWO_AT_ONCE = [
    ("append", {"amount": 1}),
    ("append", {"amount": 2}),
    ("start", {"who": "a"}),
    ("start", {"who": "b"}),
    ("apply", {"who": "b"}),
    ("apply", {"who": "b"}),
    ("apply", {"who": "a"}),
]


class TwoWrites(consumer.Consumer):
    """F1 put back: the total and the offset go in two writes."""

    def apply(self):
        total, offset = self.total + self.log[self.offset], self.offset + 1
        self.store.write(total=total)
        self.store.write(offset=offset)
        self.total, self.offset = total, offset


class NoCheck(consumer.Consumer):
    """F2 put back: the save doesn't look at the saved offset."""

    def apply(self):
        total, offset = self.total + self.log[self.offset], self.offset + 1
        self.store.write(total=total, offset=offset)
        self.total, self.offset = total, offset


def test_f1_stop_inside_apply():
    run(STOP_INSIDE_APPLY)


def test_f1_fails_with_two_writes():
    with pytest.raises(AssertionError, match="P1:"):
        run(STOP_INSIDE_APPLY, code=TwoWrites)


def test_f2_two_at_once():
    run(TWO_AT_ONCE)


def test_f2_fails_without_the_check():
    with pytest.raises(AssertionError, match="P2:"):
        run(TWO_AT_ONCE, code=NoCheck)
```

## What to take from it

- The machine keeps the truth itself (`log`, `highest`) and reads the saved
  state as a reader would. No promise asks the consumer what it believes.
- A crash is a rule with a place: it stops the process before or after a
  chosen write. A crash that only comes between calls would never meet F1.
- The two processes are driven one step at a time by the rules, so every
  order is a schedule that Hypothesis can replay and shrink. Threads would
  make neither possible.
- Each targeted test has a partner that puts the fault back and expects the
  named promise to break. The partner is the reason to believe the first one:
  a schedule that never reached the fault would pass with the faulty code too.
- `REACHED` fails the random run when no schedule met a fault the spec names,
  so the machine can't pass by doing nothing interesting. It counts no more
  than that: `REACHED["F1"]` includes a stop after the only write, and the
  correct consumer never stops between two writes. That a stop there would
  be caught is shown by the partner test alone.
