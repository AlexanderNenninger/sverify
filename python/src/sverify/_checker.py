"""Running `substrait-check`: where it is, the protocol it speaks, one
long-lived `--serve` process for every request, and the integer codes its
answers write doubles in.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import functools
import importlib.util
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from importlib import resources
from pathlib import Path
from typing import Any, NamedTuple

from sverify import (
    _lean_tables,
    _manifests,
    _plugins,
    _proof_cache,
    _proof_env,
    _stages,
    black_box,
)
from sverify._manifests import Answer, Handed
from sverify._meta import PROTOCOL
from sverify._plugins import Setting
from sverify._threads import holding, locked
from sverify._unsupported import (
    COVERAGE_ISSUES,
    GUARDS,
    EngineMissingError,
    MemoryLimitError,
    PluginConflictError,
    SverifyError,
    UnsupportedError,
)


def checker_refusal(mode: str, err: str) -> UnsupportedError:
    """A plan the checker refuses (`mode`, its message `err`), with its exit
    (`sverify.engine.checker_failed` adds the stale-build check)."""
    msg = err.strip().removeprefix("error: ") or "(no message)"
    if "by design" in msg:
        # A refusal by design (an opaque column's use) waits on no issue.
        return UnsupportedError(f"substrait-check {mode} refuses the plan: {msg}")
    return UnsupportedError(
        f"substrait-check {mode} refuses the plan: {msg}. Lean's model does not cover it "
        f"yet: rewrite the step, or find its issue among the open coverage issues "
        f"({COVERAGE_ISSUES})"
    )


class CheckerVersionError(SverifyError, RuntimeError):
    """The `substrait-check` binary speaks another protocol than this sverify:
    a stale build of the checker, or a checker newer than the package."""

    code = "checker_version"


_REBUILD = (
    "rebuild it with `uv sync` (an editable install) or `lake build substrait-check`, "
    "or reinstall sverify"
)


#: A checker binary's build (`sverify._proof_cache.build`), or None when it
#: can't be read; running it then says why.
_Build = _proof_cache.Build | None


def _build(path: str) -> _Build:
    try:
        return _proof_cache.build(path)
    except OSError:
        return None


@functools.cache
def _check_protocol(path: str, build: _Build) -> None:
    """Ask the checker at `path` for its protocol, once per process and
    build."""
    try:
        out = subprocess.run(
            [path, "--version"], capture_output=True, text=True, timeout=60
        ).stdout.split()
    except OSError as e:
        raise FileNotFoundError(f"cannot run the checker at {path}: {e}") from e
    if out[:2] != ["substrait-check", "protocol"] or len(out) != 3 or not out[2].isdigit():
        raise CheckerVersionError(
            f"the checker at {path} is older than this sverify "
            f"(it does not report its protocol); {_REBUILD}"
        )
    found = int(out[2])
    if found < PROTOCOL:
        raise CheckerVersionError(
            f"the checker at {path} is older than this sverify (protocol {found}, "
            f"sverify needs {PROTOCOL}); {_REBUILD}"
        )
    if found > PROTOCOL:
        raise CheckerVersionError(
            f"the checker at {path} is newer than this sverify (protocol {found}, "
            f"sverify speaks {PROTOCOL}); upgrade sverify, or build the checker "
            "from the same commit"
        )


@functools.cache
def _generated_proofs(path: str, build: _Build) -> bool | None:
    try:
        out = subprocess.run(
            [path, "--build"], capture_output=True, text=True, timeout=60
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return {"generated proofs checked": True, "generated proofs unchecked": False}.get(out)


def generated_proofs() -> bool | None:
    """Were the generated lift and lowering proofs checked in the build of the
    checker in use (`substrait-check --build`)? An unchecked build (every plain
    `lake build`, so an editable install, `SVERIFY_CHECKER` or a borrowed
    sibling binary) holds them as `sorry`. Asked once per checker build;
    None if the checker does not say."""
    path = str(_checker_file())
    return _generated_proofs(path, _build(path))


def checker_record() -> dict[str, Any]:
    """Which checker gives this process's verdicts, as a report records it
    (#3705): the `sverify` version that runs it (#4961), `generated_proofs`,
    the binary's `sha256`, and its `source`:
    `"env"` (`SVERIFY_CHECKER`) or `"bundled"` (which also says that Lean's tables were
    read from the snapshot in the package, `lean_table`); and the host it runs on (#3794): its
    `platform` and `libm` (`_proof_cache.host_record`). Where the checker loaded
    engines from their manifests, `manifests` holds each one's `package` (None for
    an engine registered in code) and its `seal` as the checker computed it (#5018).
    No path: a report reads the same on every machine that ran the same checker on
    the same platform and libm."""
    path, source = _checker_source()
    try:
        sha256: str | None = _proof_cache.binary_hash(_proof_cache.build(str(path)))
    except OSError:
        sha256 = None
    from sverify._meta import VERSION

    return {
        "sverify": VERSION,
        "generated_proofs": generated_proofs(),
        "sha256": sha256,
        "source": source,
        **_proof_cache.host_record(),
        **({"manifests": loaded} if (loaded := _loaded_manifests()) else {}),
    }


def _loaded_manifests() -> dict[str, dict[str, str | None]]:
    """The engines the checker in use answers for from their manifests, each with
    its package and seal; not the ones it refused."""
    if not _manifests.installed():
        return {}
    return {
        engine: {"package": _plugins._package(engine), "seal": answer.seal}
        for engine, answer in _manifest_answers().items()
        if answer.seal is not None
    }


def checker_path() -> Path:
    """`$SVERIFY_CHECKER` if set, else the
    `substrait-check` the wheel ships with (a symlink to the lake build in
    an editable install). The first call for a build checks that the checker
    speaks this sverify's protocol
    (`CheckerVersionError` if not)."""
    return Path(_checked()[0])


def _checked() -> tuple[str, _Build]:
    """The checker's path and build, its protocol checked."""
    path = str(_checker_file())
    build = _build(path)
    _check_protocol(path, build)
    _check_sources(path, build, _REPO_ROOT)
    return path, build


#: The repository's root when sverify runs from a checkout of it, else None.
_REPO = Path(__file__).resolve().parents[3]
_REPO_ROOT = _REPO if (_REPO / "lakefile.lean").is_file() else None


@functools.cache
def _check_sources(path: str, build: _Build, root: Path | None) -> None:
    """In a repository checkout, warn once when the checker at `path` was built
    from other Lean sources than the checkout's (#3843): `--sources` lists the
    git blob id of each, which this compares with the files in `root`. A
    development aid only: without git, a checkout or an answer, it says
    nothing, and it never fails a run."""
    if root is None:
        return
    try:
        out = subprocess.run([path, "--sources"], capture_output=True, text=True, timeout=60)
        lines = (line.partition(" ") for line in out.stdout.splitlines())
        built = {f: blob for blob, _, f in lines if f}
        if out.returncode != 0 or not built:
            return
        files = [f for f in built if (root / f).is_file()]
        here = subprocess.run(
            ["git", "-C", str(root), "hash-object", "--", *files],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if here.returncode != 0:
            return
        now = dict(zip(files, here.stdout.split(), strict=False))
        differs = next((f for f in built if now.get(f) != built[f]), None)
    except Exception:  # noqa: BLE001 - a development aid never fails a run
        return
    if differs is not None:
        warnings.warn(
            f"the checker at {path} was built from other Lean sources than this "
            f"checkout's ({differs} differs, of {len(built)}); rebuild it with "
            "`lake build substrait-check`",
            stacklevel=4,
        )


def _checker_file() -> Path:
    """`checker_path` without the protocol check: the cache's answers were
    given by a checker of this protocol (`sverify._proof_cache`), so a hit
    needs no process."""
    return _checker_source()[0]


def checker_build() -> Hashable:
    """What the checker's answers depend on beside the request, for a memo's
    key: the build of the checker in use, and the manifests it loads where an
    engine from outside names one. By a `stat` of each file and no process; None
    where there is no checker."""
    try:
        build = _build(str(_checker_file()))
    except FileNotFoundError:
        return None
    manifests = _manifests.installed()
    return (build, manifests) if manifests else build


def installed_at() -> Hashable:
    """What an answer that sverify derives from the installed engines depends on beside
    the question, for a memo's key: the records registered now (`_Registry.at`, another
    object after each change, so also for a record equal to one that left), the
    checker and the contents of the manifests (`checker_build`)."""
    return _plugins._registry().at, checker_build()  # noqa: SLF001


def per_install[**P, R](maxsize: int) -> Callable[[Callable[P, R]], _PerInstall[P, R]]:
    """`functools.lru_cache(maxsize)` for a function that reads an engine's record, its
    SQL front-end, or one of the checker's tables: it is asked again once an engine, a
    manifest or the checker has changed (`installed_at`). A plain cache there keeps an answer
    of an engine that is gone, and a lifted plan kept that way was called proved.

    Don't call the function while the engine's own module loads: it looks up the installed
    engines, which loads that module again. It is for functions, not for methods: `self`
    isn't bound, and the call raises `TypeError`.

    Args:
        maxsize: How many calls to keep, as `functools.lru_cache` takes it.

    Returns:
        A decorator. The function it gives has `cache_clear`.
    """
    return lambda f: _PerInstall(f, maxsize)


class _PerInstall[**P, R]:
    def __init__(self, f: Callable[P, R], maxsize: int) -> None:
        functools.update_wrapper(self, f)

        @functools.lru_cache(maxsize)
        def kept(at: Hashable, *args: P.args, **kwargs: P.kwargs) -> R:
            return f(*args, **kwargs)

        self._kept = kept
        self.cache_clear = kept.cache_clear

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R:
        return self._kept(installed_at(), *args, **kwargs)


def _checker_source() -> tuple[Path, str]:
    """The checker in use and where it comes from: `"env"` or `"bundled"`."""
    if env := _proof_env.getenv("SVERIFY_CHECKER"):
        return Path(env), "env"
    return bundled_checker(), "bundled"


def bundled_checker() -> Path:
    """The checker that sverify ships, whichever is in use."""
    name = "substrait-check.exe" if os.name == "nt" else "substrait-check"
    path = Path(__file__).parent / "_bin" / name
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; reinstall sverify or set SVERIFY_CHECKER")
    return path


class CheckerMemoryError(MemoryLimitError):
    """A checker request went over the checker's memory cap
    (`SVERIFY_CHECKER_MEMORY_MB`) and the checker was stopped (#1074): a
    `MemoryLimitError` of stage `"proof"`."""

    def __init__(self, message: str, cap_mb: int | None = None):
        cap = memory_cap_mb() if cap_mb is None else cap_mb
        super().__init__(
            message, stage="proof", limit=f"{cap} MB", setting="SVERIFY_CHECKER_MEMORY_MB"
        )


def memory_cap_mb() -> int:
    """The checker's memory cap in MB: `$SVERIFY_CHECKER_MEMORY_MB`, else
    4096. 0 turns the cap off."""
    cap = _proof_env.getenv("SVERIFY_CHECKER_MEMORY_MB")
    return int("4096" if cap is None else cap)


def _rss_linux(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/statm", "rb") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def _rss_macos() -> Callable[[int], int | None] | None:
    """The physical footprint (what jetsam counts) of a process, through
    libproc's `proc_pid_rusage` (`rusage_info_v0`)."""
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    except OSError:
        return None
    usage = (ctypes.c_uint64 * 12)()  # 16 bytes of UUID, then 10 counters

    def rss(pid: int) -> int | None:
        if lib.proc_pid_rusage(pid, 0, ctypes.byref(usage)) != 0:
            return None
        return int(usage[2 + 7])  # ri_phys_footprint

    return rss


#: The memory a process uses, in bytes, where this platform tells (Linux,
#: macOS); None elsewhere, and the cap is off.
_RSS: Callable[[int], int | None] | None = (
    _rss_linux if sys.platform.startswith("linux")
    else _rss_macos() if sys.platform == "darwin"
    else None
)  # fmt: skip


class _ExitedError(RuntimeError):
    """The checker's process ended without an answer."""


class _Checker:
    """One `substrait-check --serve` process, started on first use and
    reused by every request of the Python process (#182).

    A request interrupted before its answer is read (the CLI's time budget
    raises `BudgetExceeded`, a notebook's interrupt raises
    `KeyboardInterrupt`) kills the process: its answer would otherwise be
    read as the next request's. The next request starts a new one.

    A watchdog thread samples the process's memory while a request runs
    longer than a tenth of a second, and kills it past `memory_cap_mb`: the
    request raises `CheckerMemoryError`, and the next one starts a new
    process (#1074). A runaway evaluation fails its one request and leaves
    the machine alone.

    The process belongs to one checker build and one set of manifests, which
    it loads before any other request (`_start`): a request after a rebuild,
    also in place, or under other installed engines starts a new one. A
    forked child leaves its parent's process alone (`forget`) and starts its
    own."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen[bytes] | None = None
        self.build: _Build = None
        self.manifests: tuple[Handed, ...] = ()
        # What became of `manifests`, and of the files that ended a process.
        self.loaded: dict[str, Answer] = {}
        self.fatal: dict[tuple[_Build, Handed], Answer] = {}
        self.running = False  # a request
        # The process may hold an answer that nobody read. It is never asked again: the next
        # request would take that answer for its own, and each later one the one before it.
        self.unread = False
        # Wakes the watchdog. Not an `Event`: a Ctrl-C can leave its lock held
        # (`_threads`), and the clean-up would wait for it (#6184).
        self.wake: queue.SimpleQueue[None] = queue.SimpleQueue()
        # Held over a memory sample and its kill, and to end a request: a
        # sample then never outlives the request it was taken in.
        self.sample = threading.Lock()
        self.over: int | None = None
        self.cap = 0  # the running request's memory cap in MB: the watchdog reads it here
        self.watchdog: threading.Thread | None = None

    def ask(
        self, flags: tuple[str, ...], stdin: str, manifests: tuple[Handed, ...] = ()
    ) -> tuple[int, str, str]:
        path, build = _checked()

        def request() -> tuple[int, str, str]:
            self._running(path, build, manifests)
            return self._request(" ".join(flags) or "-", stdin)

        return locked(self.lock, request)

    def load(self, manifests: tuple[Handed, ...]) -> Mapping[str, Answer]:
        """What became of each manifest, by engine, in a process that loaded
        them."""
        path, build = _checked()

        def load() -> Mapping[str, Answer]:
            self._running(path, build, manifests)
            return dict(self.loaded)

        return locked(self.lock, load)

    def _running(self, path: str, build: _Build, manifests: tuple[Handed, ...]) -> None:
        """Have a process of this build that loaded `manifests`."""
        here = self.proc is not None and self.proc.poll() is None and not self.unread
        if not here or self.build != build or self.manifests != manifests:
            self._start(path, build, manifests)

    def _spawn(self, path: str) -> None:
        self.close()
        self.build = None  # not `_running` for any request until it has loaded
        self.proc = subprocess.Popen(
            [path, "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        self.unread = False

    def _start(self, path: str, build: _Build, manifests: tuple[Handed, ...]) -> None:
        """Start a process and load `manifests` into it. Where one of them ends
        the process, each is tried in a process of its own, and the ones that
        end it are refused, so that no package's file stops the other engines
        (#5012). A file of another engine than its record's is left out too:
        the process starts again without it, since the checker takes no
        manifest back."""
        refused = {m.engine: a for m in manifests if (a := self.fatal.get((build, m)))}
        while True:
            self._spawn(path)
            left = [m for m in manifests if m.engine not in refused]
            found: dict[str, Answer] = {}
            out: dict[str, Answer] = {}
            try:
                if left:
                    found, out = self._load(left)
            except (_ExitedError, CheckerMemoryError):
                out = self._ending(path, left)
                if not out:  # none alone, all together
                    raise
                self.fatal |= {(build, m): out[m.engine] for m in left if m.engine in out}
            if not out:
                self.build, self.manifests, self.loaded = build, manifests, refused | found
                return
            refused |= out

    def _load(self, manifests: Sequence[Handed]) -> tuple[dict[str, Answer], dict[str, Answer]]:
        answer = self._request("--load-manifests", _manifests.request(manifests))
        if self.proc is None:  # over its memory cap as it answered
            raise _ExitedError("substrait-check --serve went over its memory cap")
        return _manifests.answers(manifests, *answer)

    def _ending(self, path: str, manifests: Sequence[Handed]) -> dict[str, Answer]:
        """The manifests that end the checker's process on their own."""
        out = {}
        for m in manifests:
            self._spawn(path)
            try:
                self._load([m])
            except (_ExitedError, CheckerMemoryError) as e:
                out[m.engine] = Answer(refused=f"the checker stopped while it read {m.path}: {e}")
        return out

    def _request(self, flag: str, stdin: str) -> tuple[int, str, str]:
        """One request to the running process, and its answer."""
        assert self.proc is not None
        assert self.proc.stdin is not None and self.proc.stdout is not None
        data = stdin.encode()
        cap = self.cap = memory_cap_mb()
        if cap > 0 and _RSS is not None and self.watchdog is None:
            watchdog = threading.Thread(target=self._watch, daemon=True)
            watchdog.start()
            self.watchdog = watchdog
        self.over = None
        try:
            self.running = True
            self.wake.put(None)
            self.unread = True
            try:
                self.proc.stdin.write(f"{flag} {len(data)}\n".encode() + data)
                self.proc.stdin.flush()
            except OSError as e:  # a broken pipe
                raise _ExitedError("substrait-check --serve exited") from e
            header = self.proc.stdout.readline()
            if not header:
                raise _ExitedError("substrait-check --serve exited")
            code, m, k = map(int, header.split())
            out, err = self.proc.stdout.read(m), self.proc.stdout.read(k)
            if len(out) != m or len(err) != k:
                raise _ExitedError("substrait-check --serve exited mid-answer")
            self.unread = False
        except BaseException as e:
            self._done()
            self.close()
            if self.over is not None and not isinstance(e, CheckerMemoryError):
                raise CheckerMemoryError(
                    f"substrait-check used {self.over >> 20} MB on one request, over its "
                    f"cap of {cap} MB, and was stopped (#1074). Set SVERIFY_CHECKER_MEMORY_MB "
                    "to raise the cap (0 turns it off)",
                    cap,
                ) from e
            raise
        self._done()
        if self.over is not None:  # stopped after it had answered
            self.close()
        return code, out.decode(), err.decode()

    @holding(lambda self: self.sample)
    def _done(self) -> None:
        """The request is over: the watchdog acts on it no more."""
        self.running = False

    def _watch(self) -> None:
        """Kill the process when a running request takes it past the cap."""
        assert _RSS is not None
        while True:
            self.wake.get()
            while self.running:
                time.sleep(0.1)
                with self.sample:  # not the main thread, which alone gets interrupts
                    proc, cap = self.proc, self.cap << 20
                    if not self.running or proc is None or cap <= 0:
                        continue
                    rss = _RSS(proc.pid)
                    if rss is not None and rss > cap:
                        self.over = rss
                        proc.kill()

    def close(self) -> None:
        """Stop the process. It is let go first: an interrupt in here can leave the lock of
        its `Popen` held, which nobody may wait for then. If it isn't killed, it ends as its
        input does."""
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.kill()
            proc.wait()
            # Close the pipes too, or the interpreter warns at exit
            # (ResourceWarning: unclosed file).
            for pipe in (proc.stdin, proc.stdout):
                if pipe is not None:
                    with contextlib.suppress(OSError):  # unsent bytes of a stopped request
                        pipe.close()

    def forget(self) -> None:
        """In a forked child, start over without the parent's process. Its
        pipes are the parent's too: the child writes to, closes or kills
        none of them (`_INHERITED` keeps them from being finalized). A fork
        copies a lock another thread holds but no thread, so the lock and
        the watchdog start over too."""
        if self.proc is not None:
            _INHERITED.append(self.proc)
        self.__init__()


_CHECKER = _Checker()
atexit.register(_CHECKER.close)
#: In a forked child, the processes of its parent's checker.
_INHERITED: list[subprocess.Popen[bytes]] = []


def _forked() -> None:
    _CHECKER.forget()
    _run_checker.cache_clear()


if hasattr(os, "register_at_fork"):  # not on Windows
    os.register_at_fork(after_in_child=_forked)


@functools.lru_cache(maxsize=8192)
def _run_checker(
    path: str, build: _Build, flags: tuple[str, ...], stdin: str, manifests: tuple[Handed, ...]
) -> tuple[int, str, str]:
    key = "".join(f"{m.engine} {m.sha256}\n" for m in manifests)
    if build and (answer := _proof_cache.get(build, flags, stdin, key)) is not None:
        _stages.hit("disk")
        return answer
    with _stages.stage("checker", within=("counterexamples",)):
        answer = _CHECKER.ask(flags, stdin, manifests)
    if build and _build(path) == build:  # else another build may have answered (#6854)
        _proof_cache.put(build, flags, stdin, answer, key)
    return answer


def run_checker(flags: tuple[str, ...], stdin: str) -> tuple[int, str, str]:
    """`substrait-check <flags>` on `stdin`: exit code, stdout, stderr.

    Requests go to one long-lived `substrait-check --serve` process (a process
    start costs ~20 ms, most of it Lean's module initialization; a request
    ~0.04 ms) and are memoized: the checker is a pure function of its input
    and the manifests it loaded, which are part of the memo's key.
    The answers that prove or write a plan are also kept on disk
    (`sverify._proof_cache`), so the next process does not prove an
    unchanged transform again. The memo is per checker build, so a checker
    rebuilt in place answers afresh."""
    path = str(_checker_file())
    hits = _run_checker.cache_info().hits
    answer = _run_checker(path, _build(path), flags, stdin, _manifests.installed())
    if _run_checker.cache_info().hits > hits:
        _stages.hit("memo")
    return answer


@functools.lru_cache(maxsize=32)
def _answers(path: str, build: _Build, manifests: tuple[Handed, ...]) -> Mapping[str, Answer]:
    with _stages.stage("checker"):
        return _CHECKER.load(manifests)


def _manifest_answers() -> Mapping[str, Answer]:
    """What became of each installed manifest in the checker in use."""
    at = str(_checker_file())
    return _answers(at, _build(at), _manifests.installed())


def _manifest_refused(engine: str, path: str | Path) -> str | None:
    """Why `engine` can't be used with its manifest at `path`, or None once the
    checker in use has answered with the manifest's seal. Asked in each process,
    whatever answers of the checker the disk keeps: they are no word on the file."""
    if reason := _manifests.unreadable(engine, path):
        return reason
    return _manifest_answers()[engine].refused


_plugins._MANIFEST_REFUSED += [_manifest_refused, _manifests.misfit]


# Doubles, timestamps and dates are integer codes in the Lean model
# (core/Sverify/Core/Float.lean). A double with magnitude m = |x| * 2^1074 has
# code ±(2m + 1), and zero has code 0, which orders codes like SQL engines
# order doubles (-inf < ... < 0.0 < ... < +inf < NaN). -0.0 and the negative
# NaN have codes of their own below -inf, which comparisons read as 0.0 and
# the NaN (`FloatCode.canon`, D31). Timestamps are microseconds, dates days.
MAX_MAG = (2**53 - 1) * 2**2045
INF_MAG, NAN_MAG = MAX_MAG + 1, MAX_MAG + 2
NEG_ZERO = -(2 * NAN_MAG + 2)


#: The keys of the checker's `--options` answer that sverify reads. An answer
#: without one comes from a checker older than this sverify (#3843);
#: `test_checker_version.py` checks them against what the checker prints.
OPTIONS_KEYS = ("choices", "functions", "observations", "options", "profiles")


def tables_at() -> Hashable:
    """Where Lean's tables are read from, for a memo's key: the checker, by its
    path and build, or None for the snapshot this sverify was released with
    (`_own_tables_at`); with the manifests of the engines from outside, whose
    rows the checker adds."""
    own, manifests = _own_tables_at(), _manifests.installed()
    return (own, manifests) if manifests else own


def _own_tables_at() -> tuple[str, _Build] | None:
    """The checker Lean's tables are read from, by its path and build; None
    for the snapshot this sverify was released with (`_lean_tables`), which is
    what the checker it ships prints, and what there is without a checker."""
    try:
        path, source = _checker_source()
    except FileNotFoundError:
        return None
    return None if source == "bundled" else (str(path), _build(str(path)))


def lean_table(flag: str) -> Any:
    """The checker's `--<flag>` export, one of `_lean_tables.EXPORTS`: of the
    checker in use, so a table and the proofs over it are of one build. The
    snapshot holds it for the checker sverify ships; another checker
    (`SVERIFY_CHECKER`, an engine's own) is asked once per build (#3595).
    In a checkout the shipped checker is a link to the lake build, so after a
    change to one of Lean's tables the two are of one build again only once
    `poe regen-lean-tables` has rewritten the snapshot, which CI checks.
    Where an engine from outside names a manifest, the process that loaded it
    answers the tables with rows by engine (`_manifests.TABLES`).

    Raises:
        CheckerVersionError: That checker gives no such table.
    """
    if flag in _manifests.TABLES and (manifests := _manifests.installed()):
        path = str(_checker_file())
        return _loaded_table(path, _build(path), flag, manifests)
    at = _own_tables_at()
    return _lean_tables.export(flag) if at is None else _live_table(*at, flag)


@functools.lru_cache(maxsize=32)
def _live_table(path: str, build: _Build, flag: str) -> Any:
    checker = str(checker_path())  # its own error where there is none to run
    try:
        out = subprocess.run(
            [checker, f"--{flag}"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise CheckerVersionError(
            f"the checker at {path} gave no table for --{flag} ({type(e).__name__}); {_REBUILD}"
        ) from e


@functools.lru_cache(maxsize=32)
def _loaded_table(path: str, build: _Build, flag: str, manifests: tuple[Handed, ...]) -> Any:
    code, out, err = _CHECKER.ask((f"--{flag}",), "", manifests)
    if code != 0:
        raise CheckerVersionError(
            f"the checker at {path} gave no table for --{flag} ({err.strip()}); {_REBUILD}"
        )
    return json.loads(out)


def _options() -> dict:
    """The checker's choices tables (`--options`). An answer without one of
    `OPTIONS_KEYS` is refused."""
    return _checked_options(tables_at())


@functools.lru_cache(maxsize=8)
def _checked_options(at: Hashable) -> dict:
    found = lean_table("options")
    missing = [k for k in OPTIONS_KEYS if not isinstance(found, dict) or k not in found]
    if missing:
        raise CheckerVersionError(
            f"the checker at {checker_path()} is older than this sverify "
            f"(its --options answer has no {', '.join(missing)}); {_REBUILD}"
        )
    if unversioned := _unversioned(found["profiles"]):
        # An engine profile without versions would switch D70's check off (#4993).
        raise CheckerVersionError(
            f"the checker at {checker_path()} gives the engine profiles "
            f"{', '.join(unversioned)} no versions their facts were probed at; {_REBUILD}"
        )
    return found


def _unversioned(profiles: Any) -> list[str]:
    """The engine profiles of an `--options` answer whose `versions` is not a
    nonempty list of version strings. A profile of no engine (`engine` null:
    the reference, the core, Substrait's) has none, and needs none."""
    if not isinstance(profiles, dict):
        return ["(all: `profiles` is not an object)"]
    return [
        name
        for name, p in profiles.items()
        if not isinstance(p, dict)
        or (
            p.get("engine") is not None
            and not (
                isinstance(vs := p.get("versions"), list)
                and vs
                and all(isinstance(v, str) and v for v in vs)
            )
        )
    ]


def observations() -> dict[str, list[dict]]:
    """Each engine profile's observation rows (`--options`, "observations"):
    `{"group", "option", "row": {"shim", "evidence", ...}}`."""
    found = _options().get("observations")
    return found if isinstance(found, dict) else {}


class RefusedFunction(NamedTuple):
    """A function an engine refuses (Lean's `RefusedFunction`). Refused for good where
    nothing tracks it: no fact and no issue."""

    name: str
    reason: str
    ids: tuple[str, ...] = ()
    """The engine's facts that show it."""
    issue: int | None = None
    """The issue of sverify's that tracks it."""


@dataclass(frozen=True)
class EngineEntry:
    """What the checker states of an engine beside its choices (`--options`,
    "functions" and "profiles"). The defaults are an engine's without a profile."""

    functions: frozenset[str] = frozenset()
    """The functions it runs that not every engine runs, by plan name: one of
    `_support.EXTRAS` runs only on the engines that list it."""
    window_functions: frozenset[str] = frozenset()
    """The same over a window (`_support.WINDOW_EXTRAS`)."""
    refused: Mapping[str, RefusedFunction] = field(default_factory=dict)
    """The functions it refuses, by plan name. Its plugin's record may refuse
    others over some window frames (`EnginePlugin.refuses`)."""
    guards: tuple[str, ...] = ()
    """The guards that raise (`sverify_raise`) it runs, by the start of their
    message, beside the ones it runs as functions."""
    settings: tuple[Setting, ...] = ()
    """The settings its facts hold under, checked before a routed run."""
    context_fact: str = ""
    """The engine fact that gives `CURRENT_TIMESTAMP` and `CURRENT_DATE` one
    value per statement (ruling 386, K4): its plans read them from the context
    source (D80, `sverify._context`). Empty: they are refused."""
    context_refused: str = ""
    """The engine fact that says its Ibis backend gives each `ibis.now()` and
    `ibis.today()` a value of its own (#3239)."""


def engine_entry(plugin: _plugins.EnginePlugin) -> EngineEntry:
    """What the checker in use states of `plugin`'s engine; nothing of an engine whose
    record names nothing that states it (`_plugins.unstated`). Where that checker
    doesn't know the engine, the snapshot its package was released with answers
    (`_released_entry`). The entry says what the engine runs and assumes. A verdict, a
    route (`Report.route`), a report's run and a refresh need the checker itself
    (`need_profile`); a direct `sverify.engines.run`, which claims nothing about the
    plan, does not ask.

    Raises:
        EngineMissingError: The record has a profile that the checker in use
            doesn't know, and no snapshot.
        PluginConflictError: The checker states a function or a guard that
            sverify does not know.
    """
    if knows(plugin.engine):
        return _entry(plugin.engine, tables_at())
    if _plugins.unstated(plugin):
        return EngineEntry()
    if (released := _released_entry(plugin.engine)) is not None:
        return released
    raise _no_profile(plugin.engine)


def need_profile(engine: str) -> None:
    """Raise `EngineMissingError` where `engine` has a profile that the checker
    in use doesn't know: before a report's route or run, and before a refresh. A record
    that names nothing to state it has none, and `routes.choose` refuses it."""
    plugin = _plugins.find(engine)
    if plugin is not None and not _plugins.unstated(plugin) and not knows(plugin.engine):
        raise _no_profile(plugin.engine)


def has_profile(engine: str, plugin: _plugins.EnginePlugin) -> bool:
    """Whether `engine`'s record brings a profile: with a manifest, one that has a `table`;
    a record that names nothing to state it (`_plugins.unstated`), one only where the checker
    in use knows its engine."""
    if plugin.profile is None or plugin.profile.manifest is None:
        return plugin.profile is not None and (not _plugins.unstated(plugin) or knows(engine))
    return engine in _options()["profiles"]


def floors(engine: str) -> bool:
    """Whether the integer `//` and `%` of `engine` floor, by its choice table: `FLOOR` is
    the only behaviour of both. Then the Ibis producer writes them as the engine computes
    them."""
    rows = {
        r["group"]: r["choice"].get("behaviours")
        for r in _options()["choices"].get(engine, ())
        if r["option"] == "division_type"
    }
    return all(rows.get(g, rows.get(None)) == ["FLOOR"] for g in ("int.div", "int.mod"))


def knows(engine: str) -> bool:
    """Whether the checker in use states anything of `engine`."""
    found = _options()
    return engine in found["functions"] or engine in found["profiles"]


def _no_profile(engine: str) -> EngineMissingError:
    return EngineMissingError(
        f"the checker in use has no profile of the engine {engine!r}, so nothing states "
        "which functions it runs and which settings it needs; install its package with its "
        "manifest, or set SVERIFY_CHECKER to a checker built with it. If you write the "
        "package and its engine runs on duckdb, polars or spark, write its manifest with `sverify "
        f"manifest derive BASE {engine}` and name the file in the plugin's `Profile.manifest`"
    )


@functools.cache
def _released_entry(engine: str) -> EngineEntry | None:
    """The entry of an engine whose package is released with sverify, at its
    version, and ships a manifest: what the checker answers from it, in the
    package's `_lean_table.json`. As `_lean_tables` for the engines sverify's own
    checker knows, it is what there is without the manifest (a checkout that hasn't
    built it). Only a package that sverify's extras name is asked: no part of the
    plugin API. `python -m sverify_dev.lean_tables` writes the file, and CI's
    `test (snowflake)` compares it with the checker's answer."""
    module = _plugins._engine_extras().get(engine)  # noqa: SLF001
    if module is None or importlib.util.find_spec(module) is None:
        return None
    file = resources.files(module).joinpath("_lean_table.json")
    if not file.is_file():
        return None
    found = json.loads(file.read_text("utf-8"))
    return _read_entry(engine, found["functions"], found["profile"])


@functools.lru_cache(maxsize=32)
def _entry(engine: str, at: Hashable) -> EngineEntry:
    found = _checked_options(at)
    return _read_entry(
        engine, found["functions"].get(engine) or {}, found["profiles"].get(engine) or {}
    )


def _read_entry(engine: str, functions: dict, profile: dict) -> EngineEntry:
    context = profile.get("context") or {}
    extra, window = (frozenset(functions.get(k, ())) for k in ("extra", "window"))
    refused = {
        r["name"]: RefusedFunction(r["name"], r["reason"], tuple(r["ids"] or ()), r["issue"])
        for r in functions.get("refused", ())
    }
    guards = tuple(functions.get("guards", ()))
    known = black_box.standard_names() | black_box.NAMES
    named = extra | window | set(refused)
    unknown = [f"the function {n!r}" for n in sorted(named - known)]
    unknown += [f"the guard {g!r}" for g in guards if not any(m.startswith(g) for m in GUARDS)]
    if unknown:
        raise PluginConflictError(
            f"the profile of the engine {engine!r} lists {', '.join(unknown)}, which sverify "
            "does not know; state each by the name this sverify has for it"
        )
    for s in profile.get("settings") or ():
        if s["action"] not in ("refuse", "warn"):
            raise PluginConflictError(
                f"the profile of the engine {engine!r} gives the setting {s['name']!r} the action "
                f"{s['action']!r}, which sverify doesn't know; state it as `refuse` or `warn`"
            )
    settings = tuple(
        Setting(
            s["name"],
            tuple(s["expected"]),
            s["action"],
            affects=s["affects"],
            options=tuple(s["options"]),
        )
        for s in profile.get("settings") or ()
    )
    return EngineEntry(
        extra,
        window,
        refused,
        guards,
        settings,
        context.get("perStatement", ""),
        context.get("refused", ""),
    )


#: The function group of each function whose `agg_nulls` row a writer reads.
_NULLS_GROUPS = {"first": "agg.first", "last": "agg.first", "collect": "agg.list"}


def keeps_nulls(engine: str, fn: str) -> bool:
    """Does `engine`'s own `fn` (`first`, `last`, `collect`) keep a NULL value,
    as its `agg_nulls` row in the checker's choices tables (`--options`) states?
    A writer then writes a measure's filter as the aggregate's `FILTER`, since a
    NULL mask would be kept (ruling 347). False for an engine the tables
    don't have and for a function without such a row: the mask, which a
    function that skips NULLs reads as the filter. Every engine's table has an
    `agg_nulls` row, so a table without one is refused: it comes from a checker
    older than this sverify (#3843)."""
    group = _NULLS_GROUPS.get(fn)
    rows = (_options().get("choices") or {}).get(engine)
    if rows is None:
        return False
    nulls = [r for r in rows if r.get("option") == "agg_nulls"]
    if not nulls:
        raise CheckerVersionError(
            f"the checker at {checker_path()} is older than this sverify "
            f"(its {engine} table has no agg_nulls row); {_REBUILD}"
        )
    return any(
        r.get("group") == group and "KEEP" in ((r.get("choice") or {}).get("behaviours") or [])
        for r in nulls
    )


def asof_sites(plan_json: str) -> list[dict]:
    """The as-of joins of a plan in its written form that a writer writes as
    its engine's own (`substrait-check --asof-sites`: `Rel.asofSites`,
    `AsofSite.written`; #3824, ruling 424), each with the path to its node in
    the plan's JSON. A writer asks for the plan it takes, so
    every run of a plan gets the engine's join. A plan without a join under a
    window function has none, and takes no checker call.

    Raises:
        UnsupportedError: The checker cannot read the plan.
    """
    if '"join"' not in plan_json or '"windowFunction"' not in plan_json:
        return []
    code, out, err = run_checker(("--asof-sites",), plan_json)
    if code != 0:
        raise UnsupportedError(
            f"the checker cannot read the plan's as-of joins: {(err or out).strip()}; pass a "
            "plan in sverify's written form (`sverify.engines.plan.written_plan`)"
        )
    return json.loads(out)


def decode_double(code: int) -> float:
    """The double of a code (`FloatCode.toFloat`): `0` and `NEG_ZERO` are the
    zeros, NaN of either sign the one NaN."""
    if code == 0:
        return 0.0
    if code == NEG_ZERO:
        return -0.0
    sign = -1.0 if code < 0 else 1.0
    mag = (abs(code) - 1) // 2
    if mag >= NAN_MAG:
        return math.nan
    if mag == INF_MAG:
        return sign * math.inf
    return sign * float(Fraction(mag, 2**1074))
