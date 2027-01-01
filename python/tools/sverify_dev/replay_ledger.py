"""The ledger core the replays of the engines' own test suites share (#3382).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

The DuckDB (`slt`, `duckdb_replay`), Polars (`polars_tests`), Ibis
(`ibis_replay`) and Spark (`spark_replay`) replays keep what differs by
engine: collecting the cases, translating them, running them and comparing
the values. This module holds what they share: the outcomes and their order,
the gate's rule, the comparison with the stored ledgers, the head of the
README's summary table, and, for the two replays that run a suite under pytest
(Polars's and Ibis's), the pytest command, the plugin's record of each test,
a test's worst outcome and the command line.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def pin_utc() -> None:
    """Run the rest of this process, and the processes and engines it starts, in
    UTC. The ledgers are recorded in UTC, as CI runs: a machine in another zone
    would read `TIMESTAMPTZ` values and `current_timestamp` in its own, and show
    agreements as refusals. A replay calls it first in `main`; the tests that
    cover other zones set their own."""
    os.environ["TZ"] = "UTC"
    time.tzset()


#: Every outcome a replay gives, in the order its summaries list them. Each
#: replay gives a subsequence: all give `agree`, `disagree`, `refused` and
#: `skipped`; Polars's and Ibis's add `unproved`, and Polars's `unattributed`.
OUTCOMES = ("agree", "disagree", "unattributed", "refused", "unproved", "skipped")
#: How bad an outcome is, worst first: a test's outcome is its worst case's.
RANK = {o: i for i, o in enumerate(("disagree", "unattributed", "refused", "unproved", "agree"))}
RANK["skipped"] = len(RANK)


def outcomes(*extra: str) -> tuple[str, ...]:
    """The outcomes of a replay that gives `extra` beside the four every replay
    gives, in `OUTCOMES`' order."""
    return tuple(o for o in OUTCOMES if o in ("agree", "disagree", "refused", "skipped", *extra))


def normalize(text: str, limit: int = 160) -> str:
    """A reason without the expression's own names and numbers."""
    text = (text.strip().splitlines() or [""])[0]
    text = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "…", text)
    text = re.sub(r"https?://\S+", "", text)
    # A Python object's address changes from run to run (#3974).
    text = re.sub(r" at 0x[0-9a-fA-F]+", "", text)
    # Numbers go, but not the issues a refusal names (`#173`).
    text = re.sub(r"(?<!#)\b\d+(\.\d+)?\b", "N", text)
    return text[:limit]


#: What a stored case is now when the replay no longer gives it.
GONE = "gone"
#: An agreement whose engine round trip was refused (the DuckDB replay): the
#: model's rows agree, the engine was never asked. Its own state, so one that
#: used to run on the engine and is now refused is a lost agreement.
ENGINE_REFUSED = "agree (engine refused)"
#: The states of an agreement, best first.
AGREEMENTS = ("agree", ENGINE_REFUSED)


def fails(was: str | None, now: str) -> bool:
    """The gate's rule: a new disagreement, or an agreement that is lost: gone
    (`GONE`), no longer an agreement, or one step down (`agree` to
    `ENGINE_REFUSED`). Any other change only drifted, and the ledgers take it
    when next written."""
    if now == "disagree":
        return True
    return was in AGREEMENTS and (
        now not in AGREEMENTS or AGREEMENTS.index(now) > AGREEMENTS.index(was)
    )


def gained(was: str | None, now: str) -> bool:
    """Whether `now` is an agreement, or a better one, that the stored `was` isn't."""
    return now in AGREEMENTS and was != now and not fails(was, now)


def warn_unstored(found: Sequence[str], store: str) -> None:
    """Say that the agreements `found` aren't in the stored ledgers: the gate compares with
    those, so it stays green if one is lost again (#6949). `store` is the command that
    rewrites the ledgers. On GitHub it is a warning on the run, which blocks nothing."""
    if not found:
        return
    n = len(found)
    text = (
        f"{n} agreement{'s are' if n > 1 else ' is'} not in the stored ledgers, so nothing "
        f"notices if {'they are' if n > 1 else 'it is'} lost. Store with: {store}"
    )
    title = "::warning title=Replay ledgers are behind::"
    print(f"{title if os.environ.get('GITHUB_ACTIONS') else 'warning: '}{text}")
    print("\n".join(f"  {line}" for line in found[:20]))


def regen(task: str) -> str:
    """The command that rewrites the ledgers on a GitHub runner (`regen.yml`)."""
    return f"gh workflow run regen.yml -f branch=<your branch> -f task={task}"


def changes[K: Hashable](
    fresh: Mapping[str, dict[str, Any]],
    ledgers: Path,
    *,
    entries: Callable[[dict[str, Any]], Mapping[K, Mapping[str, Any]]],
    name: Callable[[str, K], str],
    field: str = "outcome",
    finding: Callable[[Mapping[str, Any]], str | None] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """How the `fresh` ledgers (by area) differ from those stored in `ledgers`:
    what fails the gate, what only drifted, and of that the agreements gained.
    `entries` keys a ledger's results, `name` names one in a line, `field` holds its outcome, and
    `finding` says why an entry fails whatever it was before. A stored entry
    the fresh ledger lacks is `GONE`: a lost agreement fails."""
    failed, notes, better = [], [], []
    for area, led in fresh.items():
        path = ledgers / f"{area}.json"
        old = entries(json.loads(path.read_text())) if path.exists() else {}
        now_entries = entries(led)
        for key in old.keys() - now_entries.keys():
            was = old[key].get(field)
            line = f"{name(area, key)}: {was} -> {GONE}"
            (failed if fails(was, GONE) else notes).append(line)
        for key, r in now_entries.items():
            was, now = old.get(key, {}).get(field), r[field]
            why = r.get("reason") or r.get("construct", "")
            line = f"{name(area, key)}: {was} -> {now} ({why})"
            if finding is not None and (f := finding(r)) is not None:
                failed.append(f"{line} [{f}]")
            elif was != now:
                (failed if fails(was, now) else notes).append(line)
                if gained(was, now):
                    better.append(line)
    return failed, notes, better


def counts(
    results: Iterable[Mapping[str, Any]], kinds: Sequence[str], field: str = "outcome"
) -> dict[str, int]:
    """How many of `results` have each outcome of `kinds`."""
    found = collections.Counter(r[field] for r in results)
    return {k: found.get(k, 0) for k in kinds}


def summary(ledger_set: Mapping[str, Mapping[str, Any]], kinds: Sequence[str]) -> dict[str, int]:
    """The ledgers' summaries added up."""
    total: collections.Counter[str] = collections.Counter()
    for led in ledger_set.values():
        total.update(led["summary"])
    return {k: total.get(k, 0) for k in kinds}


def stored(
    ledgers: Path, pattern: str = "*.json", but: Iterable[Path] = ()
) -> dict[str, dict[str, Any]]:
    """The ledgers in `ledgers` by area: the files `pattern` matches but `but`."""
    skip = set(but)
    paths = sorted(p for p in ledgers.glob(pattern) if p not in skip)
    return {p.stem: json.loads(p.read_text()) for p in paths}


def table(kinds: Sequence[str], first: str, extra: Sequence[str] = ()) -> list[str]:
    """A summary table's head: `first`, a column per outcome, then `extra`."""
    head = [first, *(k.capitalize() for k in kinds), *extra]
    rule = ["---", *("---:" for _ in kinds), *("---" for _ in extra)]
    return ["| " + " | ".join(head) + " |", "|" + "|".join(rule) + "|"]


# -- the replays that run a suite under pytest (Polars's, Ibis's) -------------------


def pytest_command(plugin: str, workers: int, *args: str) -> list[str]:
    """The pytest run of a suite's tests with `plugin` loaded: the suite's own
    options, warning filters and strict xfails off, sverify's plugin out."""
    return [
        sys.executable, "-m", "pytest", "-q",
        "-p", "no:sverify", "-p", "no:cacheprovider", "-p", plugin,
        "-o", "addopts=", "-o", "filterwarnings=ignore", "-o", "xfail_strict=false",
        *(["-n", str(workers)] if workers > 1 else []),
        *args,
    ]  # fmt: skip


def run_pytest(
    runs: Iterable[tuple[list[str], str | None]], cwd: Path, env: Mapping[str, str], out: Path
) -> list[dict[str, Any]]:
    """Run each pytest command of `runs` (printing its note, if any, when it
    ends) and read the records the plugin appended to `out`. Pytest's own
    failures (exit 1) are the suite's business; any other exit (an interrupt,
    an internal error, no tests, a signal) leaves records missing, so it ends
    the replay."""
    for cmd, note in runs:
        done = subprocess.run(
            cmd, cwd=cwd, env={**os.environ, **env}, check=False, stdout=subprocess.DEVNULL
        )
        if done.returncode not in (0, 1):
            raise SystemExit(
                f"pytest exited {done.returncode}, so its records are partial: "
                f"run `{' '.join(cmd)}` by hand to see why"
            )
        if note:
            print(note, file=sys.stderr, flush=True)
    if not out.exists():
        raise SystemExit("the replay wrote nothing: run pytest by hand to see why")
    return read_records(out)


def read_records(path: Path) -> list[dict[str, Any]]:
    """The records of a JSON-lines file."""
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


class Recorder(dict[str, Any]):
    """The plugin's record of the test running in this process: its cases
    (`replays`) and anything else the replay keeps (`fresh` gives each test's
    starting values); one JSON line per test, to the file `env` names."""

    def __init__(self, env: str, **fresh: Callable[[], Any]) -> None:
        super().__init__(test=None, replays=[], **{k: f() for k, f in fresh.items()})
        self.env, self.fresh = env, fresh

    def start(self, test: str, **values: Any) -> None:
        self.update({k: f() for k, f in self.fresh.items()}, **values, test=test, replays=[])

    def logreport(self, report: Any, **extra: Any) -> None:
        # Under xdist the controller sees the workers' reports too: only the
        # process that ran the test writes it.
        if self["test"] != report.nodeid:
            return
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            passed = report.outcome == "passed" and not hasattr(report, "wasxfail")
            rec = {
                "test": report.nodeid,
                "passed": passed,
                **extra,
                "replays": list(self["replays"]),
            }
            with open(os.environ[self.env], "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            self["test"] = None


def worst(replays: Sequence[Mapping[str, Any]], nothing: str) -> dict[str, Any]:
    """A test's outcome: its worst case's, or `skipped` with the first reason
    of its skipped cases (`nothing` when it has none). A case the harness
    itself failed on (a skip whose reason starts `harness:`) holds an
    otherwise agreeing test back, as the case went unchecked; between equal
    cases, one a triage has not explained is worse than one it has."""
    decided = [r for r in replays if r["outcome"] != "skipped"]
    broken = next(
        (
            r
            for r in replays
            if r["outcome"] == "skipped" and r.get("reason", "").startswith("harness:")
        ),
        None,
    )
    if broken is not None and all(r["outcome"] == "agree" for r in decided):
        return dict(broken)
    if not decided:
        reasons = sorted({r.get("reason", "") for r in replays})
        return {"outcome": "skipped", "reason": reasons[0] if reasons else nothing}
    return dict(min(decided, key=lambda r: (RANK[r["outcome"]], "triaged" in r)))


def by_module(
    records: Iterable[dict[str, Any]],
    module: Callable[[str], str],
    classify: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Each test's outcome (`classify`) by ledger (`module` of its node id) and
    test, the ledgers in order."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for rec in records:
        out.setdefault(module(rec["test"]), {})[rec["test"].split("::", 1)[1]] = classify(rec)
    return dict(sorted(out.items()))


@dataclass(frozen=True)
class Suite:
    """A replay that runs a suite's tests under pytest: where its ledgers are,
    what it gives, and how it replays, judges and summarises them."""

    ledgers: Path
    modules: Sequence[str]
    kinds: Sequence[str]
    replay: Callable[[Sequence[str], int, Path | None], list[dict[str, Any]]]
    judge: Callable[[Iterable[dict[str, Any]]], dict[str, dict[str, Any]]]
    changes: Callable[[dict[str, dict[str, Any]]], tuple[list[str], list[str], list[str]]]
    stored: Callable[[], dict[str, dict[str, Any]]]
    #: The command that rewrites the ledgers.
    store: str
    write_summary: Callable[[dict[str, dict[str, Any]]], None] | None = None

    def write(self, fresh: Mapping[str, Mapping[str, Any]]) -> None:
        self.ledgers.mkdir(parents=True, exist_ok=True)
        for module, led in fresh.items():
            text = json.dumps(led, indent=2, ensure_ascii=False) + "\n"
            (self.ledgers / f"{module}.json").write_text(text)

    def main(self, argv: Sequence[str] | None, description: str) -> int:
        ap = argparse.ArgumentParser(description=description)
        ap.add_argument("modules", nargs="*", default=list(self.modules))
        ap.add_argument("--write", action="store_true", help="rewrite the ledgers")
        ap.add_argument("--check", action="store_true", help="compare with the ledgers")
        ap.add_argument("--summary", action="store_true", help="the stored ledgers' totals")
        if self.write_summary is not None:
            ap.add_argument(
                "--write-summary",
                action="store_true",
                help="rewrite the facts README's block from the stored ledgers, not replaying",
            )
        ap.add_argument("-n", "--workers", type=int, default=2)
        ap.add_argument("--save", type=Path, help="append the replay's records (JSONL) here")
        ap.add_argument("--load", type=Path, help="read the records a --save wrote, not replaying")
        args = ap.parse_args(argv)
        if args.save:
            # The child runs elsewhere, so it must not read this path relative.
            args.save = args.save.resolve()
        if args.summary or getattr(args, "write_summary", False):
            led = self.stored()
            if getattr(args, "write_summary", False) and self.write_summary is not None:
                self.write_summary(led)
            print(json.dumps(summary(led, self.kinds)))
            return 0
        if args.load:
            records = read_records(args.load)
        else:
            records = self.replay(args.modules, args.workers, args.save)
        fresh = self.judge(records)
        print(json.dumps(summary(fresh, self.kinds)))
        for module, led in fresh.items():
            print(f"{module}: {json.dumps(led['summary'])}")
        failed, notes, better = self.changes(fresh)
        if args.write:
            self.write(fresh)
            if self.write_summary is not None:
                self.write_summary(self.stored())
        if notes:
            print(f"{len(notes)} change(s) the ledgers take when rewritten:")
            print("\n".join(f"  {n}" for n in notes[:20]))
        if args.check:
            warn_unstored(better, self.store)
        if failed:
            print(f"{len(failed)} finding(s):", file=sys.stderr)
            print("\n".join(failed[:50]), file=sys.stderr)
            if args.check:
                return 1
        return 0
