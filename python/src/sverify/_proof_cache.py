"""The checker's answers on disk, so that an unchanged transform is not
proved again by the next `verify`, `check` or `refresh` (#825).

`substrait-check` is a pure function of its request, the mode and the
JSON it reads, which holds the plans, the conditions and the profile, and of
the engine manifests it loaded (`sverify._manifests`). An entry is keyed by a
SHA-256 of that request, the manifests' contents, the checker's protocol,
sverify's version and a SHA-256 of the checker binary itself, so a change
to any of them misses. Each entry is a file, written to a temporary name
and renamed into place, so processes that share the cache read whole
entries or none; one that does not parse is a miss.

The cache lives in `SVERIFY_CACHE_DIR`, else `$XDG_CACHE_HOME/sverify`,
else `~/.cache/sverify`. `SVERIFY_CACHE=off` (or `0`, `false`, `no`)
turns it off. Each checker build gets a directory of its own; the
directories of builds unused for `KEEP_DAYS` are removed.

An entry is taken as the checker's answer, so whoever can write the cache
decides the verdict (#3689). The cache therefore trusts only what this
user alone can write: its directories are created `0700`, one the user owns
that others may write is made writable by the user alone, and a directory
another user owns, or an entry another user owns or others may write, is a
miss and is never written to (`_private`; on Windows, where the user's
profile's permissions decide, every one passes). An entry also records its
key, so one copied to another request's name is a miss. A cache restored
from, or shared with, a less trusted writer is still trusted: that is the
user's to avoid (`docs/trusted-base.md`).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import platform
import shutil
import stat
import tempfile
import time
import warnings
from pathlib import Path

from sverify import _proof_env
from sverify._meta import PROTOCOL, VERSION

#: The checker's modes whose answers are kept: those that prove or write a
#: plan. The modes that evaluate a plan on data (`--eval-spec`,
#: `--eval-choices`, `--outcomes`) are many small requests, each asked once.
CACHED_MODES = frozenset({"-", "--contract", "--delta", "--shard", "--dependencies", "--write"})
#: Days a checker build's directory stays after its last write.
KEEP_DAYS = 30

_OFF = {"0", "off", "false", "no"}


def cache_dir() -> Path | None:
    """The cache's directory, or None when `SVERIFY_CACHE` turns it off."""
    if (_proof_env.getenv("SVERIFY_CACHE") or "").strip().lower() in _OFF:
        return None
    if env := (_proof_env.getenv("SVERIFY_CACHE_DIR") or "").strip():
        return Path(env).expanduser()
    base = (_proof_env.getenv("XDG_CACHE_HOME") or "").strip()
    return (Path(base) if base else Path.home() / ".cache") / "sverify"


Build = tuple[str, int, int, int]
"""A checker binary as the file system sees it (`build`)."""


def build(path: str) -> Build:
    """The build of the checker binary at `path` as the file system sees it:
    the path, and the size, modification time and inode of the file it
    names (through symlinks). A rebuild, also in place, changes it. One
    `stat`, so cheaper than `binary_hash`, which it keys."""
    st = os.stat(path)
    return path, st.st_size, st.st_mtime_ns, st.st_ino


@functools.cache
def binary_hash(binary: Build) -> str:
    """A SHA-256 of the checker `binary` (`build`), once per process.

    Raises:
        OSError: Its file is gone, or holds another build by now, whose hash
            must not stand for this one's (#6854).
    """
    with open(binary[0], "rb") as f:
        found = hashlib.file_digest(f, "sha256").hexdigest()
    if build(binary[0]) != binary:
        raise OSError(f"the checker at {binary[0]} was replaced")
    return found


def _version() -> str:
    return VERSION


def _build_dir(root: Path, binary: str) -> Path:
    return root / "checker" / f"{binary[:32]}-p{PROTOCOL}-{_version()}"


@functools.cache
def host_record() -> dict[str, str | None]:
    """The host the checker runs on, which is this process's (#3794): its
    `platform`, the system and machine such as `"Linux-x86_64"`, and its
    `libm`, the C library the checker's elementary functions come from, such
    as `"glibc 2.39"` or `"libSystem 15.2"` (macOS's, by its OS version), or
    None where Python can't tell. A zero error bound from `sameLibm` holds on
    this host only (`docs/trusted-base.md`), so the host is part of each
    entry's `key`: a proof cached before an OS update changed the libm is
    not read back under the new one."""
    system = platform.system()
    libm: str | None = None
    if system == "Darwin":
        libm = f"libSystem {platform.mac_ver()[0]}" if platform.mac_ver()[0] else None
    else:
        lib, version = platform.libc_ver()
        libm = f"{lib} {version}" if lib and version else None
    return {"platform": f"{system}-{platform.machine()}", "libm": libm}


def key(binary: str, flags: tuple[str, ...], stdin: str, manifests: str = "") -> str:
    """The entry's key: a SHA-256 of the request and everything its answer
    depends on (`binary`: the checker's `binary_hash`; the host's platform
    and libm, `host_record`; `manifests`: the hashes of the files the checker
    loaded, by engine, empty without an engine that names one)."""
    h = hashlib.sha256()
    host = host_record()
    on = (host["platform"] or "-", host["libm"] or "-")
    for part in (str(PROTOCOL), _version(), binary, *on, manifests, " ".join(flags) or "-"):
        h.update(part.encode())
        h.update(b"\0")
    h.update(stdin.encode())
    return h.hexdigest()


def _private(st: os.stat_result) -> bool:
    """Only this user can write the file or directory `st` describes: they
    own it, and neither its group nor others may write it. Windows has no
    user ids here; the user's profile's permissions decide there."""
    if not hasattr(os, "getuid"):
        return True
    return st.st_uid == os.getuid() and not st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


_OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH


@functools.cache
def _private_dir(d: Path) -> bool:
    """`_private` of the directory `d`, once per process: only its owner
    can change it after. One the user owns that its group or others may
    write (an earlier sverify's, under a umask of 002) loses those bits and
    passes: what others may have put in it before is checked entry by entry
    (`get`). A missing directory raises, and is asked again."""
    st = os.stat(d)
    if _private(st):
        return True
    if hasattr(os, "getuid") and st.st_uid == os.getuid():
        with contextlib.suppress(OSError):
            os.chmod(d, stat.S_IMODE(st.st_mode) & ~_OTHERS_WRITE)
            return True
    warnings.warn(
        f"sverify's proof cache skips {d}: another user owns it, or it can't be "
        "made writable by its owner alone, and whoever writes the cache decides "
        "verdicts. Set SVERIFY_CACHE_DIR to a directory of yours.",
        stacklevel=2,
    )
    return False


def _entry(
    binary: Build, flags: tuple[str, ...], stdin: str, manifests: str = ""
) -> tuple[Path, str] | None:
    """The entry's file and key; None where the request isn't kept."""
    if (" ".join(flags) or "-") not in CACHED_MODES:
        return None
    root = cache_dir()
    if root is None:
        return None
    sha256 = binary_hash(binary)
    k = key(sha256, flags, stdin, manifests)
    return _build_dir(root, sha256) / k[:2] / f"{k}.json", k


def _dirs(entry: Path) -> list[Path]:
    """The cache's directories down to `entry`'s: the root, `checker/`, the
    build's and the shard's."""
    return list(reversed(entry.parents[:4]))


def get(
    binary: Build, flags: tuple[str, ...], stdin: str, manifests: str = ""
) -> tuple[int, str, str] | None:
    """The answer to the request that the checker `binary` gave, if the cache
    has it in files only this user can write."""
    try:
        found = _entry(binary, flags, stdin, manifests)
        if found is None:
            return None
        entry, k = found
        if not all(_private_dir(d) for d in _dirs(entry)):
            return None
        with open(entry, encoding="utf-8") as f:
            if not _private(os.fstat(f.fileno())):
                return None
            data = json.load(f)
        code, out, err = data["answer"]
        if data["key"] != k or not (
            isinstance(code, int) and isinstance(out, str) and isinstance(err, str)
        ):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return code, out, err


def put(
    binary: Build,
    flags: tuple[str, ...],
    stdin: str,
    answer: tuple[int, str, str],
    manifests: str = "",
) -> None:
    """Keep the answer to the request that the checker `binary` gave. Failing to write (a
    read-only or full disk) leaves the cache as it was."""
    try:
        found = _entry(binary, flags, stdin, manifests)
        if found is None:
            return
        entry, k = found
        _dirs(entry)[0].parent.mkdir(parents=True, exist_ok=True)
        for d in _dirs(entry):
            d.mkdir(mode=0o700, exist_ok=True)
            if not _private_dir(d):
                return
        fd, tmp = tempfile.mkstemp(dir=entry.parent, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"key": k, "answer": list(answer)}, f)
            os.replace(tmp, entry)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        _prune_once(entry.parents[1])
    except OSError:
        return


@functools.cache
def _prune_once(build: Path) -> None:
    """Remove the directories of other checker builds unused for
    `KEEP_DAYS`, once per process; touch this build's."""
    os.utime(build)
    cutoff = time.time() - KEEP_DAYS * 86400
    for d in build.parent.iterdir():
        try:
            if d != build and d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def clear() -> None:
    """Remove every entry."""
    root = cache_dir()
    if root is not None:
        shutil.rmtree(root / "checker", ignore_errors=True)
