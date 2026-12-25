"""The manifests of the installed engines from outside sverify, as Python hands
them to the checker (#5012, docs/design/4928-manifest-schema.md).

A package names its engine's manifest file (`Profile.manifest`). sverify reads
the files' text and one name in it (`misnamed`): the checker decodes each one, checks its
schema, its seal and the model its theorems are about, and answers with the
seal or with why it refuses it (`--load-manifests`). `sverify._checker` sends
the request and keeps the answers.

Internal: not part of sverify's public API.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

#: The checker's tables that hold a row or more for each engine, so that the
#: process that loaded the manifests answers them, not the snapshot.
TABLES = frozenset({"options", "realizability", "lowering-table", "lift-table"})


class Handed(NamedTuple):
    """An engine's manifest file, by its contents: what an answer of the
    checker depends on beside the request. It is not the seal the file states,
    which an edit leaves as it was."""

    engine: str
    sha256: str
    path: str


class Answer(NamedTuple):
    """What became of an engine's manifest: its seal as the checker computed
    it, or why it is refused."""

    seal: str | None = None
    refused: str | None = None
    preview: str | None = None
    """`"schema 0"` while the format isn't complete: the checker counts the
    manifest's proofs as tests. None for a manifest of a complete format."""


@functools.cache
def _read(path: str, size: int, mtime_ns: int, inode: int) -> tuple[str, str]:
    data = Path(path).read_bytes()
    return hashlib.sha256(data).hexdigest(), data.decode()


#: The texts handed over, by their hash: a file changed since is another one.
_TEXTS: dict[str, str] = {}


def _hand(engine: str, path: str | Path) -> Handed:
    st = os.stat(path)
    sha256, text = _read(str(path), st.st_size, st.st_mtime_ns, st.st_ino)
    _TEXTS[sha256] = text
    return Handed(engine, sha256, str(path))


def installed() -> tuple[Handed, ...]:
    """The manifests of the installed engines, by the engine's name; empty
    where only sverify's own engines are installed. A file that can't be read is
    left out, and `unreadable` says so where its engine is used."""
    from sverify import _plugins

    out = []
    for engine, path in _plugins.manifests().items():
        try:
            out.append(_hand(engine, path))
        except (OSError, UnicodeDecodeError):
            continue
    return tuple(out)


def unreadable(engine: str, path: str | Path) -> str | None:
    """Why an engine's manifest file can't be read, or None."""
    try:
        _hand(engine, path)
    except OSError as e:
        return f"cannot read {path}: {e.strerror or e}"
    except UnicodeDecodeError:
        return f"cannot read {path}: it is not UTF-8"
    return None


def misnamed(engine: str, path: str | Path) -> str | None:
    """Why the record of `engine` doesn't fit the manifest at `path`, which the checker
    has taken, or None: its guard-free theorem is the one the manifest states (#5011)."""
    from sverify import _plugins

    plugin = dict.get(_plugins._registry(), engine)
    named = plugin.profile.guard_free_theorem if plugin is not None and plugin.profile else ""
    if not named or named == (stated := _guard_free(_hand(engine, path).sha256)):
        return None
    return (
        f"theorems.guardFree: {stated or 'none'}, and the package's record names {named} "
        "(`Profile.guard_free_theorem`)"
    )


@functools.cache
def _guard_free(sha256: str) -> str | None:
    return (json.loads(_TEXTS[sha256]).get("theorems") or {}).get("guardFree")


def request(manifests: Sequence[Handed]) -> str:
    """The input of `--load-manifests`: the files' texts, unparsed, so that a
    malformed one fails alone."""
    return json.dumps([_TEXTS[m.sha256] for m in manifests])


def answers(
    manifests: Sequence[Handed], code: int, out: str, err: str
) -> tuple[dict[str, Answer], dict[str, Answer]]:
    """The checker's answer to `request`, by the engine whose record names the
    file, and apart from it the files that are another engine's than their
    record says. The second must not stay loaded: under the name in the file,
    one would block or stand in for an engine it isn't of.

    Raises:
        RuntimeError: The answer isn't one to this request, a fault in sverify.
    """
    entries = json.loads(out).get("manifests") if code == 0 else None
    if not isinstance(entries, list) or len(entries) != len(manifests):
        raise RuntimeError(
            f"substrait-check --load-manifests gave no answer for each manifest: {err.strip()}"
        )
    found: dict[str, Answer] = {}
    misnamed: dict[str, Answer] = {}
    for m, e in zip(manifests, entries, strict=True):
        seal, refused, engine = e.get("seal"), e.get("refused"), e.get("engine")
        if (seal is None) == (refused is None) or (seal is not None and engine is None):
            raise RuntimeError(f"substrait-check --load-manifests gave {e} for {m.path}")
        if engine is not None and engine != m.engine:
            misnamed[m.engine] = Answer(refused=f"the file is the engine {engine!r}'s: {m.path}")
        else:
            found[m.engine] = Answer(seal, refused, e.get("preview"))
    return found, misnamed
