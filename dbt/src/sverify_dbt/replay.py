"""Replay dbt test projects others wrote through sverify-dbt (#859).

Maintainers' tooling, not part of sverify-dbt's API and not in its wheel
(`pyproject.toml` excludes it): `python -m sverify_dbt.replay` from this
repository.

dbt packages ship integration projects: seeds, models that call each macro
and the tests that check them, run by the package's own CI on each adapter.
For each source (`SOURCES`, at a pinned release tag) this module copies the
project, points it at a DuckDB file, runs `dbt deps`, `dbt build` and `dbt
docs generate --no-compile` (for the column types), then `sverify_dbt.check`,
and records every test of the project:

* `proved`, `not proved` or `not checked`: what `check` says, with its
  reason;
* `refused`: `check` does not read the model the test is on; `construct`
  is its reason;
* `input`: a test on a seed or a source, which `check` takes as a
  precondition of the models downstream;

beside `dbt`, the test's status in dbt's own run (`pass`, `fail`, `error`,
`skipped`, `warn`). A test sverify-dbt proves that fails, warns or errors in dbt's run is
`unsound`: a soundness bug, fixed first. So is a proof beside a test dbt did not
run (`skipped`, or no result): the ledger holds no evidence for it. An enforced
contract's constraints are recorded too (`kind: constraint`), beside dbt's build of the model. A record
whose dbt status is `error` carries dbt's message as `dbt_error`. A failed build ends in
`error` whether or not it broke a contract, so a proved constraint on one is `unsound`
until the message is read (ruling 486).

`--write` rewrites the ledgers `dbt/replay/<source>.json`, keeping each
entry's `issue`; `--check` exits 1 on an outcome that changed or an entry
waiting on a closed issue (asked of `gh`, skipped without it), which CI
turns into a warning. Either exits 2 on an `unsound` entry, read from the
fresh run, never from a ledger, so re-recording cannot hide it: CI fails on
it, since a wrong proof is a correctness bug. Either exits 3 when a project
crashed (`unextracted` reads `crashed: …`), whose proofs went unchecked; CI
fails on that too.

`--jobs N` builds and checks N projects at once, each in a process of its
own, the suites' projects and the packages' alike; CI runs four.
"""

from __future__ import annotations

import argparse
import collections
import json
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import Executor, Future, ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
LEDGERS = ROOT / "dbt" / "replay"
CACHE = Path(os.environ.get("SVERIFY_DBT_REPLAY", Path.home() / ".cache/sverify/dbt-replay"))
OUTCOMES = ("proved", "not proved", "not checked", "refused", "input")
_READ = ("proved", "not proved")


@dataclass(frozen=True)
class Source:
    name: str
    repo: str
    tag: str
    commit: str
    """The tag's commit: the replay fetches it, so a moved tag changes nothing."""
    project: str
    """The integration project's directory in the repository."""
    license: str
    kind: str = "package"
    """`package`: a hub package's integration project, cloned at `commit`.
    `suite`: the pytest classes of an installed test suite (`project` is its
    import package), whose release `tag` must be the one installed.
    `repo-suite`: the pytest classes of a test suite that ships in no wheel,
    cloned at `commit` (`project` is its directory, `folders` the ones read)."""
    folders: tuple[str, ...] = ()
    """For a `repo-suite`, the directories under `project` whose classes are
    replayed: those whose projects carry tests or contracts."""
    env: tuple[tuple[str, str], ...] = ()
    """Environment variables the suite's fixtures set before dbt runs."""
    vars: tuple[tuple[str, str], ...] = ()
    """`--vars` the suite's tests pass to dbt, for the replay's DuckDB file."""


SOURCES = {
    s.name: s
    for s in (
        Source(
            "dbt-utils",
            "https://github.com/dbt-labs/dbt-utils",
            "1.4.1",
            "49b932cb1f6fd0f7dfbf9048512db6415f570b20",
            "integration_tests",
            "Apache-2.0",
        ),
        Source(
            "dbt-expectations",
            "https://github.com/metaplane/dbt-expectations",
            "0.10.10",
            "f93478ca00b48347073f6a39217ac18bf6685820",
            "integration_tests",
            "Apache-2.0",
        ),
        Source(
            "dbt-core",
            "https://github.com/dbt-labs/dbt-core",
            "v1.12.6",
            "78d8367e143e753fe53c553af478708d23ccf5cc",
            "tests/functional",
            "Apache-2.0",
            kind="repo-suite",
            folders=(
                "constraints",
                "contracts",
                "data_tests",
                "incremental_schema_tests",
                "primary_keys",
                "schema_tests",
                "sources",
            ),
            # `sources/common_source_setup.py`: `BaseSourcesTest.setEnvVars`
            # and `_extend_cmd_with_vars`, with the replay's schema.
            env=(("DBT_TEST_SCHEMA_NAME_VARIABLE", "test_run_schema"),),
            vars=(("test_run_schema", "main"), ("test_loaded_at", '"updated_at"')),
        ),
        Source(
            "dbt-tests-adapter",
            "https://github.com/dbt-labs/dbt-adapters",
            "1.20.0",
            # The release commit, "Bump version from 1.19.7 to 1.20.0": the
            # suite is read from the wheel uv.lock pins, not from a clone.
            "61af28c2427601b60da3ce5c786615c17c8c4d9c",
            "dbt.tests.adapter",
            "Apache-2.0",
            kind="suite",
        ),
    )
}


def _clone(source: Source) -> Path:
    """The source's repository at its commit, cloned once into the cache."""
    clone = CACHE / f"{source.name}-{source.commit[:12]}"
    git = ["git", "-C", str(clone)]
    if not (clone / ".git").exists():
        clone.mkdir(parents=True, exist_ok=True)
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run(
            [*git, "fetch", "-q", "--depth", "1", source.repo, source.commit], check=True
        )
        subprocess.run(
            [*git, "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"], check=True
        )
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    if head.stdout.strip() != source.commit:
        raise ReplayError(
            f"{source.name}: {clone} is at {head.stdout.strip()}, not {source.commit}"
        )
    return clone


def extract(source: Source, dest: Path) -> Path:
    """The source's repository at its commit, copied to `dest`, with a DuckDB
    profile; the integration project's directory."""
    clone = _clone(source)
    shutil.copytree(clone, dest, ignore=shutil.ignore_patterns(".git"))
    project = dest / source.project
    name = re.search(
        r"^profile:\s*['\"]?([\w-]+)",
        (project / "dbt_project.yml").read_text(encoding="utf-8"),
        re.M,
    )
    assert name, f"{source.name}: no profile in dbt_project.yml"
    (project / "profiles.yml").write_text(
        f"{name[1]}:\n  target: duckdb\n  outputs:\n"
        f'    duckdb: {{type: duckdb, path: "{project / "replay.duckdb"}", threads: 4}}\n',
        encoding="utf-8",
    )
    return project


class DbtRefused(ValueError):
    """dbt writes no manifest, or no run results, for the project: it does not
    parse or compile, or its build stops before it runs a node."""


class ReplayError(RuntimeError):
    """The replay itself cannot run (a source at the wrong commit or version).
    An ordinary exception, so its traceback fails CI's crash gate: a
    `SystemExit` with a message ends the process with exit 1, which CI reads as
    drift."""


def _dbt(project: Path, *args: str, source: Source | None = None, quiet: bool = False) -> str:
    """A dbt command in `project`, under the source's environment and vars;
    its output. A failing build is part of the record, and its last lines are
    printed, for CI's log."""
    exe = Path(sys.executable).with_name("dbt")
    extra = ["--vars", json.dumps(dict(source.vars))] if source and source.vars else []
    done = subprocess.run(
        [
            str(exe),
            "--no-use-colors",
            *args,
            *extra,
            "--profiles-dir",
            str(project),
            "--project-dir",
            str(project),
        ],
        cwd=project,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, **dict(source.env)} if source else None,
    )
    out = done.stdout + done.stderr
    if done.returncode != 0 and not quiet:
        tail = out.strip().splitlines()[-15:]
        print(
            f"dbt {' '.join(args)} exited {done.returncode} in {project.name}:", *tail, sep="\n  "
        )
    return out


def dbt_error(output: str, project: Path) -> str:
    """dbt's first error in `output`, with its message where dbt prints it on
    the next line (`Parsing Error`, then `Error reading …: … - Runtime Error`,
    then the cause), without colours, timestamps or the project's own path,
    which changes from run to run."""
    text = re.sub(r"\x1b\[[\d;]*m", "", output).replace(str(project), "<project>")
    lines = [re.sub(r"^\d\d:\d\d:\d\d\s+", "", ln.strip()) for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    at = next((i for i, ln in enumerate(lines) if re.search(r"\bError\b", ln)), None)
    if at is None:
        return "no manifest written"
    first = lines[at]
    # The kind of error alone, or a wrapper ending in one: the next line says why.
    while re.search(r"\bError$", first) and at + 1 < len(lines):
        at += 1
        first = f"{first}: {lines[at]}"
    return normalize(first, limit=240)


def run(source: Source, pool: Executor | None = None) -> dict[str, Any]:
    """Build the source's project with dbt, check it with sverify-dbt, and
    the record of each test. `pool` runs the projects (the suites have
    dozens), side by side when it has several workers."""
    pool = pool or _Serial()
    if source.kind in ("suite", "repo-suite"):
        return _run_suite(source, pool)
    return pool.submit(_run_package, source).result()


def _run_package(source: Source) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        project = extract(source, Path(tmp) / source.name)
        _dbt(project, "deps")
        packages = _packages(project / "package-lock.yml")
        results = _replay(project)
    return {"packages": packages, "results": results}


class _Serial(Executor):
    """Runs each task as it is submitted, in this process."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        done: Future[Any] = Future()
        try:
            done.set_result(fn(*args, **kwargs))
        except BaseException as e:  # noqa: BLE001 - handed to the caller through the future
            done.set_exception(e)
        return done


def _replay(project: Path, source: Source | None = None, quiet: bool = False) -> dict[str, Any]:
    """`dbt build` and `docs generate` in `project`, then the record of its tests.

    Raises:
        DbtRefused: dbt writes no manifest, with its first error.
    """
    from sverify_dbt import check
    from sverify_dbt.manifest import load

    out = _dbt(project, "build", source=source, quiet=quiet)
    if not (project / "target" / "manifest.json").exists():
        raise DbtRefused(f"dbt refuses the project: {dbt_error(out, project)}")
    run_results = project / "target" / "run_results.json"
    if not run_results.exists():
        # A build that stopped before it ran a node: every test would read
        # "not run", and no proof could be checked against dbt.
        raise DbtRefused(f"dbt build wrote no run results: {dbt_error(out, project)}")
    statuses = _statuses(run_results)
    errors = _errors(run_results)
    _dbt(project, "docs", "generate", "--no-compile", source=source, quiet=quiet)
    proj = load(project)
    result = check(proj, counterexamples=0)
    return _records(proj, result, statuses, errors)


def _run_suite(source: Source, pool: Executor) -> dict[str, Any]:
    """Every distinct project of an installed pytest suite, built and checked
    on `pool`; the classes it cannot read are listed beside."""
    import importlib
    import importlib.metadata

    from sverify_dbt import replay_suites

    if source.kind == "suite":
        installed = importlib.metadata.version(source.name)
        if installed != source.tag:
            raise ReplayError(f"{source.name} {installed} is installed, not {source.tag}")
        package = source.project
        roots = [(Path(importlib.import_module(package).__path__[0]), package)]
    else:
        clone = _clone(source)
        sys.path.insert(0, str(clone))  # `tests.functional...` imports from the clone
        package = source.project.replace("/", ".")
        roots = [(clone / source.project / f, f"{package}.{f}") for f in source.folders]
    cases, unextracted = [], {}
    for root, pkg in roots:
        found, missed = replay_suites.projects(root, pkg)
        cases += found
        unextracted |= missed
    results: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp:
        futures = []
        for case in cases:
            if not case.has_tests:
                continue  # nothing to check: no build, no `docs generate`
            project = Path(tmp) / re.sub(r"\W", "_", case.name)
            replay_suites.write(case, project)
            futures.append((case.name, pool.submit(_case, project, source, tmp)))
        for name, future in futures:
            records, why = future.result()
            if why is not None:
                unextracted[name] = why
            label = name.removeprefix(package + ".")
            for key, rec in records.items():
                results[f"{label}::{key}"] = rec
    return {"packages": [], "results": results, "unextracted": dict(sorted(unextracted.items()))}


def _case(project: Path, source: Source, tmp: str) -> tuple[dict[str, Any], str | None]:
    """A suite project's records, or why it has none."""
    from sverify_dbt.manifest import ProjectError

    try:
        if (project / "packages.yml").exists():
            _dbt(project, "deps", source=source, quiet=True)
        return _replay(project, source, quiet=True), None
    except DbtRefused as e:
        return {}, str(e)
    except (ProjectError, ValueError) as e:
        return {}, f"not replayed: {_unpathed(e, tmp)}"
    except Exception as e:  # noqa: BLE001 - one project's crash must not end the replay
        # A sverify-dbt bug: listed, to be fixed.
        return {}, f"crashed: {type(e).__name__}: {_unpathed(e, tmp)}"


def _unpathed(error: Exception, tmp: str) -> str:
    """The error's reason, without the replay's temporary directory."""
    return normalize(str(error).replace(tmp, "<tmp>"))


def _packages(lock: Path) -> list[str]:
    """The hub packages `dbt deps` resolved (`package-lock.yml`), as
    `package@version`: the projects state ranges, so a new release changes
    what the replay runs."""
    import yaml

    if not lock.exists():
        return []
    entries = yaml.safe_load(lock.read_text(encoding="utf-8")).get("packages") or []
    return sorted(f"{e['package']}@{e['version']}" for e in entries if "package" in e)


def _statuses(path: Path) -> dict[str, str]:
    """The status of each node in dbt's `run_results.json`; none without the file."""
    if not path.exists():
        return {}
    results = json.loads(path.read_text(encoding="utf-8"))["results"]
    return {r["unique_id"]: r["status"] for r in results}


def _errors(path: Path) -> dict[str, str]:
    """What dbt said of each node it ended in `error`, as `normalize` words a reason."""
    if not path.exists():
        return {}
    return {
        r["unique_id"]: _said(r.get("message") or "")
        for r in json.loads(path.read_text(encoding="utf-8"))["results"]
        if r["status"] == "error"
    }


def _said(message: str) -> str:
    """dbt's message as one normalized line: its heading and the cause under it."""
    lines = [line.strip() for line in message.splitlines() if line.strip()]
    return normalize(": ".join(lines[:2]), 240)


#: What dbt's run says of a test or a model it ran and found no fault with. A proof
#: beside any other status (`fail`, `warn`, `error`, or `skipped` and "not run", which
#: give no evidence that dbt checked it) is `unsound` (#4360, V18).
_HELD = ("pass", "success")


def _records(
    proj: Any, result: Any, statuses: dict[str, str], errors: dict[str, str] | None = None
) -> dict[str, Any]:
    """The ledger's records. `errors` is dbt's message for each node it ended in
    `error` (`_errors`): a record with that status carries it as `dbt_error`."""
    errors = errors or {}
    checked = {t.test: (t, m) for m in result.models for t in m.tests if t.test}
    refused = {m.unique_id: m.refused for m in result.models if m.refused}
    out = {}
    for uid, test in sorted(proj.tests.items()):
        rec: dict[str, Any] = {"test": test.short}
        if uid in checked and checked[uid][1].refused:
            t, m = checked[uid]
            rec.update(model=m.name, outcome="refused", construct=normalize(m.refused))
        elif uid in checked:
            t, m = checked[uid]
            # The ledgers keep the words: `not_proved` is recorded as "not proved".
            rec.update(model=m.name, outcome=t.status.replace("_", " "))
            if t.why:
                rec["why"] = normalize(t.why)
        elif test.on in refused:
            rec.update(
                model=proj.relations[test.on].name,
                outcome="refused",
                construct=normalize(refused[test.on] or ""),
            )
        elif test.kind is None:
            rec.update(
                outcome="not checked", why="a singular test: sverify-dbt reads generic tests"
            )
        elif test.on in proj.relations and not proj.relations[test.on].is_model:
            rec.update(outcome="input")
        else:
            rec.update(outcome="not checked", why="not on a model sverify-dbt reports")
        rec["dbt"] = statuses.get(uid, "not run")
        if rec["dbt"] == "error":
            rec["dbt_error"] = errors.get(uid, "")
        if rec["outcome"] == "proved" and rec["dbt"] not in _HELD:
            rec["unsound"] = True
        out[uid.split(".", 2)[-1]] = rec
    # An enforced contract's constraints, beside dbt's own build of the model,
    # which enforces them: a model dbt fails is a contract its data breaks.
    for m in result.models:
        if not m.enforced:
            continue
        for c in m.constraints:
            rec = {"test": c.label, "model": m.name, "kind": "constraint"}
            if m.refused:
                rec.update(outcome="refused", construct=normalize(m.refused))
            else:
                rec.update(outcome=c.status.replace("_", " "))
                if c.why:
                    rec["why"] = normalize(c.why)
            rec["dbt"] = statuses.get(m.unique_id, "not run")
            if rec["dbt"] == "error":
                rec["dbt_error"] = errors.get(m.unique_id, "")
            if rec["outcome"] == "proved" and rec["dbt"] not in _HELD:
                # dbt's build of a model enforces its contract, and a failed
                # build ends in `error` however it failed: a broken contract or
                # not, the status does not tell. The replay stops, and the
                # message (`dbt_error`) is read (ruling 486).
                rec["unsound"] = True
            key = f"{m.unique_id.split('.', 2)[-1]}::{c.label}"
            # Two constraints of one label on a model (two checks on a column) each keep
            # their record (Q65).
            n = 2
            while key in out:
                key = f"{m.unique_id.split('.', 2)[-1]}::{c.label}#{n}"
                n += 1
            out[key] = rec
    return out


def normalize(text: str, limit: int = 160) -> str:
    """A reason without the project's own names and numbers; issue numbers
    (`#177`) stay."""
    text = (text.strip().splitlines() or [""])[0]
    text = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "…", text)
    text = re.sub(r"(?<!#)\b\d+(\.\d+)?\b", "N", text)
    return text[:limit]


# -- the ledgers -------------------------------------------------------------------

CONSTRUCTS = LEDGERS / "constructs.json"


def waits_on(reason: str) -> dict[str, Any]:
    """The issue a refusal or a test not checked waits on: the one it names,
    or the one `constructs.json` gives, or its design reason."""
    if m := re.search(r"#(\d+)", reason):
        return {"issue": int(m[1])}
    if CONSTRUCTS.exists():
        for c in json.loads(CONSTRUCTS.read_text(encoding="utf-8"))["constructs"]:
            if c["match"] in reason:
                return {k: c[k] for k in ("issue", "design") if k in c}
    return {}


def ledger(source: Source, run: dict[str, Any]) -> dict[str, Any]:
    results = run["results"]
    for r in results.values():
        reason = r.get("construct") or (r.get("why") if r["outcome"] == "not checked" else None)
        if reason:
            r.update(waits_on(reason))
    counts = collections.Counter(r["outcome"] for r in results.values())
    return {
        "source": source.name,
        "repo": source.repo,
        "tag": source.tag,
        "commit": source.commit,
        "packages": run["packages"],
        "project": source.project,
        "license": source.license,
        "summary": {k: counts.get(k, 0) for k in OUTCOMES},
        "unsound": sum(1 for r in results.values() if r.get("unsound")),
        # What dbt made of the proofs: any figure quoted from the replay is the
        # confirmed count (ruling 486).
        "proved_confirmed_by_dbt": sum(
            r["outcome"] == "proved" and r["dbt"] in ("pass", "success") for r in results.values()
        ),
        "results": results,
        **({"unextracted": run["unextracted"]} if run.get("unextracted") else {}),
    }


def _unsound(key: str, record: dict[str, Any]) -> str:
    """The line for an unsound entry: dbt's message when its run ended in `error`, or
    the status of a test it did not run."""
    if record.get("dbt_error"):
        said = f" (dbt said: {record['dbt_error']})"
    elif record["dbt"] in ("fail", "warn", "error"):
        said = ""
    else:
        said = f" (dbt status: {record['dbt']}, so no evidence it ran)"
    return f"{key}: {record['test']}{said}"


def changes(fresh: dict[str, Any], stored: dict[str, Any]) -> list[str]:
    out = [f"unsound: {_unsound(k, r)}" for k, r in fresh["results"].items() if r.get("unsound")]
    if fresh["packages"] != stored.get("packages"):
        # Another release of a dependency: the outcomes below are of other code.
        out.append(f"packages: {stored.get('packages')} -> {fresh['packages']}")
    old = stored.get("results", {})

    def key(r: dict[str, Any]) -> tuple:
        # dbt's own status counts where sverify-dbt reads the test: tests on
        # models sverify refuses include some over random() data, whose
        # status changes between runs.
        return r.get("outcome"), r.get("dbt") if r.get("outcome") in _READ else None

    for k in sorted(fresh["results"].keys() | old.keys()):
        a, b = old.get(k, {}), fresh["results"].get(k, {})
        if key(a) != key(b):
            out.append(
                f"{k}: {a.get('outcome')}/{a.get('dbt')} -> {b.get('outcome')}/{b.get('dbt')}"
            )
    return out


def _gh_state(number: int) -> str | None:
    """The state of issue `number` (`OPEN`, `CLOSED`), or None without `gh`."""
    try:
        out = subprocess.run(
            ["gh", "issue", "view", str(number), "--json", "state", "--jq", ".state"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def closed_issues(
    ledgers: dict[str, dict[str, Any]], state: Callable[[int], str | None] = _gh_state
) -> list[str]:
    """The entries that wait on an issue that is closed: the refusal has
    another reason now, or the issue's fix has landed."""
    waiting: dict[int, list[str]] = {}
    for name, led in ledgers.items():
        for key, r in led["results"].items():
            if "issue" in r:
                waiting.setdefault(r["issue"], []).append(f"{name}: {key}")
    out = []
    for number, entries in sorted(waiting.items()):
        found = state(number)
        if found is None:
            print("closed-issue check skipped: gh unavailable", file=sys.stderr)
            break
        if found == "CLOSED":
            out.append(
                f"#{number} is closed; {len(entries)} entries wait on it, such as {entries[0]}"
            )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sources", nargs="*", default=list(SOURCES))
    ap.add_argument("--write", action="store_true", help="rewrite the ledgers")
    ap.add_argument("--check", action="store_true", help="compare with the ledgers")
    ap.add_argument(
        "-j", "--jobs", type=int, default=1, help="projects built and checked side by side"
    )
    args = ap.parse_args(argv)
    if args.jobs > 1:
        # Each source in a thread that waits on the pool, so the suites'
        # projects and the packages share the workers.
        with (
            ProcessPoolExecutor(args.jobs, mp_context=multiprocessing.get_context("spawn")) as pool,
            ThreadPoolExecutor(max(1, len(args.sources))) as threads,
        ):
            runs = list(threads.map(lambda name: run(SOURCES[name], pool), args.sources))
    else:
        runs = [run(SOURCES[name]) for name in args.sources]
    found = []
    unsound = []
    crashed = []
    for name, ran in zip(args.sources, runs, strict=True):
        source = SOURCES[name]
        fresh = ledger(source, ran)
        print(f"{name} {source.tag}: {json.dumps(fresh['summary'])}, unsound {fresh['unsound']}")
        path = LEDGERS / f"{name}.json"
        stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        found += [f"{name}: {c}" for c in changes(fresh, stored)]
        unsound += [
            f"{name}: {_unsound(k, r)}" for k, r in fresh["results"].items() if r.get("unsound")
        ]
        crashed += [
            f"{name}: {k}: {why}"
            for k, why in fresh.get("unextracted", {}).items()
            if why.startswith("crashed:")
        ]
        if args.write:
            LEDGERS.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(fresh, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
    if args.check:
        found += closed_issues(
            {
                n: json.loads((LEDGERS / f"{n}.json").read_text(encoding="utf-8"))
                for n in args.sources
            }
        )
    if unsound:
        print("unsound, a proof dbt's own run contradicts:", *unsound, sep="\n  ", file=sys.stderr)
        return 2
    if crashed:
        # A sverify-dbt bug: the project's proofs went unchecked, and its
        # records are gone from the ledger.
        print(
            "crashed, a project the replay could not check:", *crashed, sep="\n  ", file=sys.stderr
        )
        return 3
    if args.check and found:
        print("\n".join(found), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
