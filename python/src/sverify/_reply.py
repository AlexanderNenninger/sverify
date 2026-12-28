"""The checker's answers, read in one place: a missing, mistyped or
contradictory answer is an error, never a yes.

Every reader of a proof goes through here before it builds a verdict, so a
checker that answers in another shape than this sverify reads stops the call
(`CheckerVersionError`) in place of proving something. A field the checker may
leave out keeps the meaning of its absence: `allowed` absent is not allowed.

Internal: not part of sverify's public API.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sverify._checker import _REBUILD, CheckerVersionError


def malformed(mode: str, what: str) -> CheckerVersionError:
    """The error for an answer to `mode` that sverify can't read."""
    return CheckerVersionError(
        f"the checker's answer to {mode} is malformed: {what}, so it proves nothing; {_REBUILD}"
    )


def is_yes(answer: Any, key: str) -> bool:
    """Whether `answer` is an object that says `true` at `key`: the one yes
    of evidence that a run may do without a check. No answer is a no."""
    return isinstance(answer, Mapping) and answer.get(key) is True


def _rows(mode: str, out: Mapping[str, Any], key: str, count: int, at: str = "") -> None:
    """Refuse `out` unless `key` holds `count` results, each with its boolean."""
    rows = out.get(key)
    if not isinstance(rows, list):
        raise malformed(mode, f"{at}{key} is {_shown(rows)}, not a list")
    if len(rows) != count:
        raise malformed(mode, f"{at}{key} has {len(rows)} result(s) for {count} asked")
    for i, r in enumerate(rows):
        where = f"{at}{key}[{i}]"
        if not isinstance(r, Mapping):
            raise malformed(mode, f"{where} is {_shown(r)}, not an object")
        if not isinstance(r.get("proved"), bool):
            raise malformed(mode, f"{where}.proved is {_shown(r.get('proved'))}, not a boolean")
        for flag in ("allowed", "without_assumed"):
            if not isinstance(r.get(flag, False), bool):
                raise malformed(mode, f"{where}.{flag} is {_shown(r[flag])}, not a boolean")


def _shown(x: Any) -> str:
    return json.dumps(x, default=str)[:60]


def contract(request: Mapping[str, Any], out: Any) -> dict[str, Any]:
    """`out`, the checker's parsed answer to the `--contract` `request`, once
    it has one result per postcondition and per key asked for, each saying
    `true` or `false`, under an engine's own profile (`meaning`) too.

    Raises:
        CheckerVersionError: It doesn't.
    """
    mode = "--contract"
    if not isinstance(out, dict):
        raise malformed(mode, f"it is {_shown(out)}, not an object")
    asked = {
        "ensures": len(request.get("ensures") or ()),
        "keys": len(request.get("ensures_keys") or ()),
    }
    for key, count in asked.items():
        _rows(mode, out, key, count)
    if (meaning := out.get("meaning")) is not None:
        if not isinstance(meaning, Mapping):
            raise malformed(mode, f"meaning is {_shown(meaning)}, not an object")
        if not isinstance(meaning.get("ok"), bool):
            raise malformed(mode, f"meaning.ok is {_shown(meaning.get('ok'))}, not a boolean")
        for key, count in asked.items():
            _rows(mode, meaning, key, count, "meaning.")
    for i, r in enumerate(out.get("robust") or ()):
        if isinstance(r, Mapping) and not isinstance(r.get("robust", False), bool):
            raise malformed(mode, f"robust[{i}].robust is {_shown(r['robust'])}, not a boolean")
    return out


def entries(request: Mapping[str, Any], out: Any, key: str, count: int) -> list[int]:
    """The positions `out`, the answer to the `--contract` `request`, gives at
    `key`, each one of the `count` entries asked about.

    Raises:
        CheckerVersionError: It gives none, or another value.
    """
    found = contract(request, out).get(key)
    if not isinstance(found, list) or not all(type(i) is int and 0 <= i < count for i in found):
        raise malformed("--contract", f"{key} is {_shown(found)}, not positions below {count}")
    return found


def transfer(text: str) -> dict[str, Any]:
    """The checker's answer to `--transfer`, as `{"ok": bool, "failures":
    [...]}`; an earlier checker names one `failure`.

    Raises:
        CheckerVersionError: `ok` is no boolean, or it contradicts the
            failures: a no names at least one, and a yes none.
    """
    mode = "--transfer"
    try:
        found = json.loads(text)
    except json.JSONDecodeError:
        raise malformed(mode, "it is not JSON") from None
    if not isinstance(found, dict) or not isinstance(ok := found.get("ok"), bool):
        raise malformed(mode, f"it is {_shown(found)}, whose ok is not a boolean")
    failures = found.get("failures")
    if failures is None:
        failures = [found["failure"]] if found.get("failure") else []
    if not isinstance(failures, list) or not all(isinstance(f, dict) for f in failures):
        raise malformed(mode, f"failures is {_shown(failures)}, not a list of objects")
    if ok != (not failures):
        raise malformed(mode, f"ok is {_shown(ok)} with {len(failures)} failure(s)")
    return {"ok": ok, "failures": failures}


def saved_verdict(doc: Mapping[str, Any], fmt: int) -> dict[str, Any]:
    """What a report's JSON of format `fmt` says of its plan, once it holds
    the findings that say why: `proved`, and from format 3 on `verdict`, which
    also says whether the run checks an assumption. Format 2's `verdict` is
    the report's first line.

    Raises:
        ValueError: `proved`, `verdict` or `ensures` is missing or of another
            type.
    """
    if not isinstance(doc.get("proved"), bool):
        raise ValueError(
            f"the report's JSON says proved: {_shown(doc.get('proved'))}, not true or false"
        )
    rows = doc.get("ensures")
    if not isinstance(rows, Sequence) or isinstance(rows, str):
        raise ValueError(f"the report's JSON has ensures: {_shown(rows)}, not a list")
    if fmt < 3:
        return {"proved": doc["proved"]}
    if not isinstance(doc.get("verdict"), str):
        raise ValueError(f"the report's JSON says verdict: {_shown(doc.get('verdict'))}, not text")
    return {"proved": doc["proved"], "verdict": doc["verdict"]}
