# `Refresh.monotone`

For a node over one source, the commits under one plan only move forward: no
state is committed twice in a row, and none goes back.

Lean: `Substrait.Refresh.monotone`, in
[`analysis/Sverify/Analysis/Refresh.lean`](../../analysis/Sverify/Analysis/Refresh.lean).
Twin for a source that cannot restore: `RefreshSnap.monotone`, in
[`RefreshSnapshot.lean`](../../analysis/Sverify/Analysis/RefreshSnapshot.lean).
Layer: the refresh protocol as a transition system. Axioms: `propext`,
`Quot.sound` ([the trusted base](../trusted-base.md)).

## What it says

Look at two adjacent commits of the node in a sink's log, of one plan. The
later one is of a later version of the source (durable source), or of a version
not below the earlier one and of other contents (a source that cannot restore,
which numbers its reads per process). So no two adjacent commits of the node
under one plan are of the same state. A commit right after another
application's rows may write the same state again: it repairs the table, so
only adjacent commits of the node count.

## The statement, line by line

```lean
theorem Refresh.monotone {s : World} (h : Reachable s) : AdjOK s.log
```

- `s`, `h`: a reachable state.
- `AdjOK s.log`: for every two adjacent commits `c'` (later) and `c` (earlier)
  of the node under one plan, `c.key.ver < c'.key.ver`. If another application
  committed in between, the later one is still not below the node's earlier
  one (a durable source).

## What it rules out

- The same state committed twice in a row by the node under one plan.
- An earlier state committed over a later one, also after another application's
  rows (a durable source).

## Several sources

The theorem's version is one number, so it is about one source. For a node over
several, states are ordered source by source. `Refresh.Sources.forward` says that
under one plan, with no other plan's commit in between, no commit takes any of
the sources back. It assumes that each commit was decided against the record it
replaces, and that the sources' versions can be ordered between two jobs, as those
of a Delta or Iceberg table can. `Refresh.Sources.order_one` says that
its decision with one source is `Refresh.next`'s. A writer that is ahead in one
source and behind in another writes nothing and reads again
([#5867](https://github.com/AlexanderNenninger/sverify/issues/5867)).

## What it does not cover

- Liveness. A refresh may never happen; the theorem orders the commits that do.
- A plan change: it starts a new run of commits, and the theorem says nothing
  across plans.
- That a refresh whose source has not changed commits nothing
  (`Refresh.next_unchanged`), and that a restarted process that resumed from
  the record doesn't replace the table in full while that record is still the
  node's newest, of the same plan, and no other application has written since
  (`Refresh.no_needless_rewrite_reachable`,
  [#889](https://github.com/AlexanderNenninger/sverify/issues/889)):
  these are theorems of their own.
- A node that reads the clock. Each refresh computes it again and replaces its
  table, also at a source version that is already stored.
- Two plans running at once (a rolling deploy) replace each other's state on
  every refresh until the old one stops; the states are right and the log grows
  by one full copy per refresh meanwhile.

## Its side conditions

Reachability only.
