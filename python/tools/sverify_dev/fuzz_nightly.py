"""The nightly fuzz run on the AWS spot runners (#747): batches, a ledger of
distinct mismatches, a report and a repro per mismatch.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API. `.github/workflows/fuzz.yml` runs it; it works the same on homelab.

A batch is one fuzzer for a time budget with one seed, in a process of its
own (`batch`):

- `core`: `sverify_dev.fuzz`, random queries against Lean on DuckDB and the
  engines of `sverify.engine.ENGINES`; `core:spark` runs the written plans
  on a local Spark session instead;
- `decisions`: `sverify_dev.decision_fuzz`, plans that decide on a rounded
  double `SUM` or `AVG`, against their exact rows on DuckDB and Polars;
- `sql`: `sverify_dev.sql_fuzz`, random DuckDB SQL text over tables of odd types, values
  and names (`sverify_dev.untidy`), against DuckDB running it as written. The report says
  how many queries it compared, and too few is a finding;
- `duckdb:<target>`: `sverify_dev.duckdb_fuzz`, DuckDB's own SQL against
  `Rel.eval`, one of its targets;
- `hypothesis:<i>/<n>`: the Hypothesis tests of `python/tests` (the
  `hypothesis` marker, no Spark, no chaos), shard `i` of `n`, with
  `SVERIFY_EXAMPLES` times their examples and the seed as `--hypothesis-seed`.

Every batch runs under a wall-time limit and a memory watchdog over its
process tree; the checker keeps its own cap (`SVERIFY_CHECKER_MEMORY_MB`,
4096 by default, #1074). A batch over either limit is stopped and recorded,
and the others go on, so a spot reclaim or a runaway loses one batch.

`merge` folds the batches' findings into the ledger: one entry per
signature (the fuzzer and oracle, the query's shape with its literals
blanked, and the class of the differing values), with the first and last
night it was seen, a count, its seeds and one example. `report` prints the
night's findings, new ones first, for triage; nothing is filed anywhere.
`repro` prints the one command that reproduces a ledger entry.

The gate of #747: every mismatch has an explanation. `fuzz_explained.json`
beside this file holds the rules, each matching signatures (`kind`, a regular
expression over the `shape`, optionally the value `class` and one over the
finding's `detail`) to an open issue,
an engine fact (`engines/<engine>/facts/<id>.json`) or an upstream record
(`docs/upstream/bugs/<id>.json`). `merge` records each entry's explanation, and the
report lists the night's unexplained signatures, and the rules whose issue is
closed, as warnings. It reports; it never fails the run.

`merge`, `report` and `repro` use the standard library only, so they run on
any Python 3.12 without installing sverify.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

PYTHON_DIR = Path(__file__).resolve().parents[2]
"""`python/`: where the batches run."""
REPO = PYTHON_DIR.parent
EXPLAINED = Path(__file__).with_name("fuzz_explained.json")
"""The rules that explain mismatches (#747)."""

#: Examples per Hypothesis test, as a multiple of each test's own count.
EXAMPLES = "3"


# --- batches ------------------------------------------------------------------------


def command(suite: str, seed: int, seconds: float, out: Path) -> tuple[list[str], dict[str, str]]:
    """The process a batch runs, and the environment it adds."""
    py = sys.executable
    if suite in ("core", "core:spark", "decisions", "sql"):
        modules = {"decisions": "decision_fuzz", "sql": "sql_fuzz"}
        return [
            py,
            "-m",
            f"sverify_dev.{modules.get(suite, 'fuzz')}",
            "--budget",
            str(seconds),
            "--seed",
            str(seed),
            "--json",
            str(out / "core.json"),
            *(["--engine", "spark"] if suite == "core:spark" else []),
            "--counts",
            str(out / "counts.json"),
        ], {}
    if suite.startswith("duckdb:"):
        target = suite.split(":", 1)[1]
        return [
            py,
            "-m",
            "sverify_dev.duckdb_fuzz",
            target,
            "--budget",
            str(seconds),
            "--seed",
            str(seed),
            "--out",
            str(out / "duckdb"),
            "--counts",
            str(out / "counts.json"),
        ], {}
    if suite.startswith("hypothesis:"):
        shard = suite.split(":", 1)[1]
        return [
            py,
            "-m",
            "pytest",
            "-m",
            "hypothesis and not spark and not chaos",
            "-p",
            "no:cacheprovider",
            "-q",
            "-n",
            "2",
            f"--hypothesis-seed={seed}",
            f"--junitxml={out / 'junit.xml'}",
            "tests",
        ], {"SVERIFY_SHARD": shard, "SVERIFY_EXAMPLES": EXAMPLES, "SVERIFY_PROFILE": "ci"}
    raise SystemExit(f"unknown suite {suite!r}")


def _tree_rss_mb(root: int) -> int:
    """The resident memory of `root` and its descendants, in MB (Linux)."""
    children: dict[int, list[int]] = {}
    rss: dict[int, int] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        pid = int(stat.parent.name)
        children.setdefault(int(fields[1]), []).append(pid)
        rss[pid] = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
    total, todo = 0, [root]
    while todo:
        pid = todo.pop()
        total += rss.get(pid, 0)
        todo.extend(children.get(pid, []))
    return total // 2**20


def _junit_failures(path: Path) -> list[ET.Element]:
    """The failed or errored test cases of a junit file; none if it is
    missing or unreadable."""
    try:
        cases = ET.parse(path).getroot().iter("testcase")
    except (OSError, ET.ParseError):
        return []
    return [c for c in cases if c.find("failure") is not None or c.find("error") is not None]


def batch(suite: str, seed: int, seconds: float, out: Path, timeout: float, rss_mb: int) -> dict:
    """Run one batch; record and return how it ended."""
    # Absolute: the batch runs in `python/`, the caller anywhere.
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    # A directory used before must not lend its findings to this batch.
    excused, counts = out / "excused.json", out / "counts.json"
    olds = (out / "core.json", excused, counts, out / "junit.xml")
    for old in (*out.glob("progress.json*"), *olds):
        old.unlink(missing_ok=True)
    shutil.rmtree(out / "duckdb", ignore_errors=True)
    argv, env = command(suite, seed, seconds, out)
    # The fuzzers and the test plugin write the case or test about to run
    # here, so a batch stopped below still names what it was on.
    env = {**env, "SVERIFY_FUZZ_PROGRESS": str((out / "progress.json").resolve())}
    start = time.monotonic()
    peak, status = 0, "ok"
    with open(out / "log.txt", "w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            argv,
            cwd=PYTHON_DIR,
            env={**os.environ, **env},
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        while proc.poll() is None:
            if sys.platform.startswith("linux"):
                peak = max(peak, _tree_rss_mb(proc.pid))
            if peak > rss_mb:
                status = "memory"
            elif time.monotonic() - start > timeout:
                status = "timeout"
            if status != "ok":
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                break
            time.sleep(2)
    # pytest exits 1 when a test fails: findings, not a crash.
    if status == "ok" and proc.returncode not in (
        (0, 1) if suite.startswith("hypothesis:") else (0,)
    ):
        status = f"exit {proc.returncode}"
    # Exit 1 is a failed test, and a failed test is in the junit file: without
    # one the run was over before it said what failed, which is a crash.
    if status == "ok" and proc.returncode == 1 and not _junit_failures(out / "junit.xml"):
        status = "exit 1"
    record = {
        "suite": suite,
        "seed": seed,
        "seconds": seconds,
        "status": status,
        "elapsed": round(time.monotonic() - start),
        "peak_rss_mb": peak,
        "date": dt.date.today().isoformat(),
        # The raises the fuzz's own rules excused (`fuzz.EXCUSED`).
        "excused": json.loads(excused.read_text()) if excused.exists() else {},
        # What the suite did (`fuzz.Counts`); none from pytest, which fails its own tests.
        "counts": json.loads(counts.read_text()) if counts.exists() else {},
    }
    (out / "batch.json").write_text(json.dumps(record, indent=1))
    return record


#: The share of its cases a suite may fail on by itself. Above it the suite is broken, not
#: the code it tests: #5003 once left `decisions` without a comparison, in a green run.
BROKEN = 0.05


def broken(record: dict[str, Any]) -> str | None:
    """Why a batch says too little to be trusted, if it does. A finding is no reason, nor a
    batch stopped at its memory or its time, which the report lists with the case it was on."""
    if record["status"].startswith("exit"):
        return f"the suite ended by itself ({record['status']}); its `log.txt` says why"
    counts = record.get("counts")
    if not counts:
        return None
    if empty := counts.get("without_rows"):
        return f"the suite compared no case of {', '.join(empty)}"
    if not counts["compared"]:
        return f"the suite compared nothing in {counts['cases']} cases"
    if counts["broken"] > BROKEN * counts["cases"]:
        return f"the suite itself failed on {counts['broken']} of {counts['cases']} cases"
    return None


# --- findings and signatures ----------------------------------------------------------

_LITERAL = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b", re.IGNORECASE)


def shape(sql: str) -> str:
    """A query with its literals blanked and its spacing normalised."""
    return " ".join(_LITERAL.sub("?", sql).split())


def value_class(text: str) -> str:
    """The class of the values a mismatch shows: the checker over its memory
    cap, an error, NaN, an infinity, NULL, a negative zero, or plain values."""
    t = text.lower()
    for cls, marks in (
        ("memory", ("memory cap", "checkermemoryerror", "over its cap")),
        ("error", ("raises", "error", "exception")),
        ("nan", ("nan",)),
        ("inf", ("inf",)),
        ("null", ("none", "null")),
        ("negzero", ("-0.0",)),
    ):
        if any(m in t for m in marks):
            return cls
    return "value"


def signature(kind: str, sql_or_node: str, values: str) -> list[str]:
    return [kind, sql_or_node, value_class(values)]


def sig_id(sig: Sequence[str]) -> str:
    return hashlib.sha256("\x1f".join(sig).encode()).hexdigest()[:12]


CORE_REPLAY = "cd python && uv run python -m sverify_dev.fuzz --replay {file}"
DECISIONS_REPLAY = "cd python && uv run python -m sverify_dev.decision_fuzz --replay {file}"
SQL_REPLAY = "cd python && uv run python -m sverify_dev.sql_fuzz --replay {file}"
DUCKDB_REPLAY = "cd python && uv run python -m sverify_dev.duckdb_fuzz --replay {file}"


def stopped(batch_dir: Path, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """A batch that did not end well (the watchdog's `memory` or `timeout`, or
    a crash: an unexpected exit code) as findings: the case or test each of
    its processes was on (`SVERIFY_FUZZ_PROGRESS`)."""
    suite = meta["suite"]
    status = meta["status"] if meta["status"] in ("memory", "timeout") else "crash"
    kind = suite.split(":")[0] if suite.startswith("hypothesis:") else suite
    found: list[dict[str, Any]] = []
    for path in sorted(batch_dir.glob("progress.json*")):
        if path.suffix == ".tmp":
            continue
        try:
            last = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if "node" in last:
            found.append(
                {
                    "sig": [f"{kind}:{status}", last["node"], status],
                    "example": last,
                    "repro": f"cd python && SVERIFY_EXAMPLES={EXAMPLES} SVERIFY_PROFILE=ci "
                    f"uv run pytest '{last['node']}' --hypothesis-seed={meta['seed']} "
                    "-p no:cacheprovider",
                }
            )
        else:
            found.append(
                {
                    "sig": [f"{kind}:{status}", shape(last["sql"]), status],
                    "example": last,
                    "repro": DUCKDB_REPLAY if suite.startswith("duckdb:") else CORE_REPLAY,
                }
            )
    return found


def test_node(classname: str, name: str) -> str:
    """The pytest node id of a junit test case: `tests.test_a.TestK` and
    `test_m[x]` are `tests/test_a.py::TestK::test_m[x]`. The classes are the
    capitalised parts of the classname, after the module's."""
    parts = classname.split(".")
    cut = next((i for i, p in enumerate(parts) if p[:1].isupper()), len(parts))
    return "::".join(["/".join(parts[:cut]) + ".py", *parts[cut:], name])


def findings(batch_dir: Path) -> list[dict[str, Any]]:
    """The findings of one batch's directory, each with its signature and
    the command that reproduces it."""
    meta = json.loads((batch_dir / "batch.json").read_text())
    suite, seed, seconds = meta["suite"], meta["seed"], meta["seconds"]
    found: list[dict[str, Any]] = stopped(batch_dir, meta) if meta["status"] != "ok" else []
    if (path := batch_dir / "core.json").exists():
        kind = suite.split(":", 1)[0]
        for f in json.loads(path.read_text()):
            found.append(
                {
                    "sig": signature(f"{kind}:{f['oracle']}", shape(f["sql"]), f["detail"]),
                    "example": f,
                    "repro": {"decisions": DECISIONS_REPLAY, "sql": SQL_REPLAY}.get(
                        suite, CORE_REPLAY
                    ),
                }
            )
    for ledger in sorted((batch_dir / "duckdb").rglob("*.json")):
        target = suite.split(":", 1)[1]
        for r in json.loads(ledger.read_text()).get("results", []):
            if r.get("cls") == "checker_memory":
                found.append(
                    {
                        "sig": [f"duckdb:{target}:checker", shape(r["sql"]), "memory"],
                        "example": r,
                        "repro": DUCKDB_REPLAY,
                    }
                )
            if r.get("cls") != "disagree" or covered_by_verify(r):
                continue
            found.append(
                {
                    "sig": signature(
                        f"duckdb:{target}", shape(r["sql"]), f"{r.get('lean')} {r.get('duckdb')}"
                    ),
                    "example": r,
                    "repro": f"cd python && uv run python -m sverify_dev.duckdb_fuzz {target} "
                    f"--seed {seed} --budget {seconds:g} --out /tmp/fuzz",
                }
            )
    for case in _junit_failures(batch_dir / "junit.xml"):
        if (fail := case.find("failure")) is None:
            fail = case.find("error")
        if fail is not None:
            node = test_node(case.get("classname", ""), case.get("name", ""))
            message = fail.get("message") or ""
            found.append(
                {
                    "sig": [
                        f"hypothesis:{fail.get('type') or fail.tag}",
                        re.sub(r"\[.*\]$", "", node),
                        value_class(message),
                    ],
                    "example": {"node": node, "message": message[:2000]},
                    "repro": f"cd python && SVERIFY_EXAMPLES={EXAMPLES} SVERIFY_PROFILE=ci "
                    f"uv run pytest {shlex.quote(node)} --hypothesis-seed={seed} "
                    "-p no:cacheprovider",
                }
            )
    for f in found:
        f.update(suite=suite, seed=seed, date=meta["date"])
    return found


# --- the ledger ----------------------------------------------------------------------


# --- explanations (#747) --------------------------------------------------------------


def covered_by_verify(r: dict[str, Any]) -> bool:
    """A `duckdb_fuzz` disagreement on a query `verify` flags (its `reason`
    lists the issues) where one side raises an error of a kind the issues
    list (`raises`, the kinds the raise stands for): the reference raises or
    is open there, and `verify` says so, as the checker's own `--raises` does
    for the `runtime` oracle (#2101). The query's issues alone cover nothing,
    and nor does a raise of another kind."""
    reason = r.get("reason") or ""
    if not reason.startswith("verify:"):
        return False
    listed = {i.split(":", 1)[0].strip() for i in reason.removeprefix("verify:").split("; ")}
    return bool(listed & set(r.get("raises") or ()))


def load_rules(path: Path = EXPLAINED) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["rules"] if path.exists() else []


def _problems(rules: list[dict[str, Any]], repo: Path) -> dict[int, list[str]]:
    """What is wrong with each rule, by index: a missing field, a bad pattern,
    an explanation that names no existing fact or upstream record."""
    out: dict[int, list[str]] = {}
    for i, r in enumerate(rules):
        what = [k for k in ("issue", "fact", "upstream") if k in r]
        if len(what) != 1 or "kind" not in r or "shape" not in r:
            out[i] = [f"rule {i}: needs `kind`, `shape` and one of issue, fact or upstream"]
            continue
        for pattern in ("shape", "detail"):
            try:
                re.compile(r.get(pattern, ""))
            except re.error as e:
                out.setdefault(i, []).append(f"rule {i}: {pattern}: {e}")
        if "fact" in r and not list(repo.glob(f"engines/*/facts/{r['fact']}.json")):
            out.setdefault(i, []).append(f"rule {i}: no fact {r['fact']} in engines/*/facts/")
        if (
            "upstream" in r
            and not (repo / "docs" / "upstream" / "bugs" / f"{r['upstream']}.json").exists()
        ):
            out.setdefault(i, []).append(
                f"rule {i}: no upstream record docs/upstream/bugs/{r['upstream']}.json"
            )
    return out


def rule_problems(rules: list[dict[str, Any]], repo: Path = REPO) -> list[str]:
    """What is wrong with the rules, one line each."""
    return [p for ps in _problems(rules, repo).values() for p in ps]


def usable_rules(rules: list[dict[str, Any]], repo: Path = REPO) -> list[dict[str, Any]]:
    """The rules without a problem: one that names no fact or record explains
    nothing."""
    bad = _problems(rules, repo)
    return [r for i, r in enumerate(rules) if i not in bad]


def explanation(sig: Sequence[str], rules: list[dict[str, Any]], detail: str = "") -> str | None:
    """`#123`, `fact DD-4` or `upstream DUCK-7` for the first rule matching the
    signature `[kind, shape, class]` and the finding's `detail`, or None."""
    kind, shape_, cls = sig
    for r in rules:
        if (
            r["kind"] == kind
            and re.search(r["shape"], shape_)
            and r.get("class", cls) == cls
            and re.search(r.get("detail", ""), detail)
        ):
            if "issue" in r:
                return f"#{r['issue']}"
            return f"fact {r['fact']}" if "fact" in r else f"upstream {r['upstream']}"
    return None


def merge(
    ledger: dict[str, Any], batch_dirs: Iterable[Path], rules: list[dict[str, Any]] | None = None
) -> tuple[dict[str, Any], list[dict]]:
    """The ledger with the batches' findings folded in, and the night's
    findings (each marked `new` when its signature is not in the ledger yet,
    and with its explanation under `rules`, or None)."""
    rules = usable_rules(load_rules() if rules is None else rules)
    entries: dict[str, Any] = dict(ledger.get("entries", {}))
    night: list[dict] = []
    tonight: dict[str, str | None] = {}
    batches: list[dict] = []
    for d in batch_dirs:
        if not (d / "batch.json").exists():
            continue
        batches.append(json.loads((d / "batch.json").read_text()))
        for f in findings(d):
            key = sig_id(f["sig"])
            new = key not in ledger.get("entries", {})
            e = entries.setdefault(
                key,
                {
                    "signature": f["sig"],
                    "first_seen": f["date"],
                    "count": 0,
                    "seeds": [],
                    "example": f["example"],
                    "repro": f["repro"],
                    "suite": f["suite"],
                },
            )
            e["last_seen"] = f["date"]
            e["count"] += 1
            if f["seed"] not in e["seeds"]:
                e["seeds"] = (e["seeds"] + [f["seed"]])[-5:]
            why = explanation(f["sig"], rules, f["example"].get("detail", ""))
            night.append({**f, "id": key, "new": new, "explained": why})
            # Of two findings with one signature, the unexplained one counts, and is
            # the one to reproduce.
            if why is None and e.get("explained"):
                e.update(example=f["example"], repro=f["repro"], suite=f["suite"])
            if key in tonight and tonight[key] is None:
                why = None
            e["explained"] = tonight[key] = why
    return {"version": 1, "entries": dict(sorted(entries.items())), "last_batches": batches}, night


def by_signature(night: list[dict], closed: Iterable[int] = ()) -> dict[str, dict]:
    """The night's findings by id, one for each: the first without an explanation, if
    there is one. A rule naming one of the `closed` issues explains nothing."""
    closed_refs = {f"#{n}" for n in closed}
    out: dict[str, dict] = {}
    for f in night:
        g: dict[str, Any] = {"explained": None, **f}
        if g["explained"] in closed_refs:
            g.update(explained=None, stale=g["explained"])
        if g["id"] not in out or (out[g["id"]]["explained"] and not g["explained"]):
            out[g["id"]] = g
    return out


def report(
    night: list[dict],
    batches: list[dict],
    closed: Iterable[int] = (),
    caveats: Sequence[str] = (),
) -> str:
    """The night's findings for triage, unexplained first, then new, then the
    rest, in Markdown. `closed`: issues no longer open, so a rule naming one
    explains nothing. `caveats`: what makes the night incomplete (batches
    that left no record, a missing history), each a line under `incomplete`."""
    closed_refs = {f"#{n}" for n in closed}
    by_id = by_signature(night, closed)
    lost = [b for b in batches if b["status"] != "ok"]
    new = [f for f in by_id.values() if f["new"]]
    unexplained = [f for f in by_id.values() if not f["explained"]]
    excused = [b.get("excused") or {} for b in batches]
    groups = ("tagged", "on the data", "guard")
    tagged, on_data, guard = (sum(e.get(g, 0) for e in excused) for g in groups)
    held = [r for e in excused for r in e.get("held", [])]
    blind = [f"{r['engine']}: {r['sql']}" for r in held if r["blind"]]
    kinds = Counter(c for r in held if r["rule"] == "order" for c in r["columns"])
    overflow = [f"{r['engine']}: {r['sql']}" for r in held if r["rule"] == "overflow"]
    report_only = sorted(
        {f"{r['engine']}: {r['sql']}" for e in excused for r in e.get("report only", [])}
    )
    said = [(b["suite"], b.get("counts") or {}) for b in batches]
    covered = {suite: counts["covers"] for suite, counts in said if "covers" in counts}
    lines = [
        "# Nightly fuzz",
        "",
        f"{len(batches)} batches ({len(lost)} stopped), {len(by_id)} distinct signatures, "
        f"{len(new)} new, {len(unexplained)} without an explanation (#747).",
        "",
        # The release gate reads these two lines (#747, release-sverify).
        f"unexplained: {len(unexplained)}",
        f"closed-issue rules: {len(closed_refs)}"
        + (f" ({', '.join(sorted(closed_refs))})" if closed_refs else ""),
        f"incomplete: {len(caveats)}",
        "",
        "Cases compared with an oracle, of those drawn:",
        "",
        *(
            f"- `{b['suite']}` seed {b['seed']}: {c['compared']} of {c['cases']}"
            for b in batches
            if (c := b.get("counts"))
        ),
        *(f"- `{suite}` covers {covers}." for suite, covers in sorted(covered.items())),
        "",
        "Excused by the fuzz's own rules (ruling 236). Raises:",
        "",
        f"- a written check's, of a kind the data breaks: {tagged}",
        f"- an engine's own, predicted, and found on the data: {on_data}",
        "- an engine's own, which only the report predicts (each batch's `excused.json` has "
        f"their data): {len(report_only)}",
        *(f"  - `{q}`" for q in report_only),
        f"- a guard's in Lean, which a precondition the data breaks rules out: {guard}",
        "",
        f"Comparisons with sums of doubles in an open order: "
        f"{sum(e.get('added', 0) for e in excused)}. Those that held only by a rule (each batch's "
        "`excused.json` has their data):",
        "",
        f"- up to the order of addition: {sum(r['rule'] == 'order' for r in held)}"
        + (f" ({', '.join(f'{k} {n}' for k, n in sorted(kinds.items()))})" if kinds else ""),
        f"- of those blind, the bound being no smaller than the values: {len(blind)}",
        *(f"  - `{q}`" for q in sorted(set(blind))),
        f"- DuckDB's own SQL, overflowing part-way: {len(overflow)}",
        *(f"  - `{q}`" for q in sorted(set(overflow))),
        "",
    ]
    if caveats:
        lines += ["Incomplete night:", "", *(f"- {c}" for c in caveats), ""]
    if lost:
        lines += ["Stopped batches:", ""]
        lines += [
            f"- `{b['suite']}` seed {b['seed']}: {b['status']} after {b['elapsed']} s, "
            f"peak {b['peak_rss_mb']} MB"
            for b in lost
        ]
        lines.append("")
    for title, group in (
        ("Unexplained", unexplained),
        ("New", [f for f in new if f["explained"]]),
        ("Seen before", [f for f in by_id.values() if not f["new"] and f["explained"]]),
    ):
        if not group:
            continue
        lines += [f"## {title}", ""]
        if title == "Unexplained":
            lines += [
                "Each needs an open issue, an engine fact or an upstream record, and a rule in "
                "`python/tools/sverify_dev/fuzz_explained.json` that names it. A confirmed wrong "
                "result gets the label `escaped-wrong-result` on its issue.",
                "",
            ]
        for f in sorted(group, key=lambda f: f["sig"]):
            why = f" → {f['explained']}" if f["explained"] else ""
            stale = f" (its rule names {f['stale']}, which is closed)" if f.get("stale") else ""
            lines += [
                f"- `{f['id']}` {' | '.join(f['sig'])} (seed {f['seed']}){why}{stale}",
                f"  repro: `python3 python/tools/sverify_dev/fuzz_nightly.py repro "
                f"fuzz-ledger.json {f['id']}`",
            ]
        lines.append("")
    return "\n".join(lines)


def warnings(night: list[dict], closed: Iterable[int] = ()) -> list[str]:
    """One GitHub annotation per unexplained signature of the night."""
    return [
        f"::warning title=Fuzz mismatch without an issue (#747)::{f['id']} "
        f"{' | '.join(f['sig'])[:200]}"
        for f in by_signature(night, closed).values()
        if not f["explained"]
    ]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("batch", help="run one batch")
    b.add_argument("suite")
    b.add_argument("--seed", type=int, required=True)
    b.add_argument("--seconds", type=float, default=1200)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--timeout", type=float, help="wall-time limit (default seconds * 1.5 + 300)")
    b.add_argument("--rss-mb", type=int, default=7168, help="memory limit of the batch's tree")
    m = sub.add_parser("merge", help="fold batch directories into the ledger; print the report")
    m.add_argument("--ledger", type=Path, required=True, help="read if it exists, then written")
    m.add_argument("--report", type=Path, required=True)
    m.add_argument(
        "--open-issues",
        type=Path,
        help="JSON list of the open issue numbers; a rule naming another explains nothing",
    )
    m.add_argument(
        "--fuzz-result",
        default="success",
        help="the fuzz jobs' result (`needs.fuzz.result`); one that is not `success` lost a batch",
    )
    m.add_argument(
        "--no-history",
        action="store_true",
        help="the earlier nights' ledger could not be fetched: every finding reads new",
    )
    m.add_argument("dirs", type=Path, nargs="*")
    r = sub.add_parser("repro", help="the command that reproduces a ledger entry")
    r.add_argument("ledger", type=Path)
    r.add_argument("id")
    args = parser.parse_args(argv)

    if args.cmd == "batch":
        timeout = args.timeout or args.seconds * 1.5 + 300
        record = batch(args.suite, args.seed, args.seconds, args.out, timeout, args.rss_mb)
        print(json.dumps(record))
        if why := broken(record):
            print(f"::error title=fuzz ({args.suite})::{why}")
            raise SystemExit(1)
    elif args.cmd == "merge":
        old = json.loads(args.ledger.read_text()) if args.ledger.exists() else {}
        dirs = sorted({p.parent for d in args.dirs for p in d.rglob("batch.json")})
        rules = load_rules()
        for problem in rule_problems(rules):
            print(f"::warning title=fuzz_explained.json::{problem}")
        new, night = merge(old, dirs, rules)
        closed: set[int] = set()
        if args.open_issues:
            open_ = set(json.loads(args.open_issues.read_text()))
            closed = {r["issue"] for r in rules if "issue" in r and r["issue"] not in open_}
        args.ledger.write_text(json.dumps(new, indent=1) + "\n")
        caveats = []
        if args.fuzz_result != "success":
            caveats.append(
                f"the fuzz jobs ended {args.fuzz_result}: a batch may have left no record"
            )
        caveats += [f"`{b['suite']}`: {why}" for b in new["last_batches"] if (why := broken(b))]
        if args.no_history:
            caveats.append("no earlier ledger could be fetched: first_seen and counts restart")
        args.report.write_text(report(night, new["last_batches"], closed, caveats) + "\n")
        print(args.report.read_text())
        if os.environ.get("GITHUB_ACTIONS"):
            print("\n".join(warnings(night, closed)))
    else:
        entry = json.loads(args.ledger.read_text())["entries"][args.id]
        if "{file}" in entry["repro"]:
            # Outside the checkout, where it can't be committed by accident.
            path = Path(tempfile.gettempdir()) / f"fuzz-{args.id}.json"
            path.write_text(json.dumps(entry["example"], indent=1))
            print(entry["repro"].format(file=path))
        else:
            print(entry["repro"])


if __name__ == "__main__":
    main()
