"""Set sverify's version in every place that carries it (#1606).

    python scripts/release/set_version.py 0.9.0.dev0
    python scripts/release/set_version.py --check [VERSION]

One release is one version, in several strings: the `version` of `python/`,
`dbt/` and each `engines/<engine>/pyproject.toml`, and the `==` pins that tie
them together (`sverify==` in `dbt/` and the engines, `sverify-<engine>[run]==`
in `python/` for the engines it has an extra of). A release's version (no
`.dev` or local part) also moves the check action's tag, `@v<version>`, in
each file of `ACTION` (#3707), and writes the release as the default of the
action's `version` input, which main keeps empty (#4960). The release bump and the step that reopens
main (a `.dev0` of the next minor, so a build from main is never taken for a
release) both run this, and the reopening leaves the action at the release;
`SubstraitLean/Version.lean` carries the version into the checker (#5010).
`uv.lock` and the READMEs' links follow as the release skill says. The Wheels
workflow sets a nightly's version (`0.10.0.dev42+gabc1234`) with it, and
`--check` is its check that every place carries one version (`VERSION`, else
`python/`'s), the action's tag included for a release. An outside plugin is
built for one `PLUGIN_API`, so the files of `MINOR` pin sverify to the
version's minor release (`>=0.12.0.dev0,<0.13`) instead.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
#: The engine packages sverify has an extra of.
ENGINES = ("duckdb", "polars", "spark", "snowflake")
#: The files, and the pins each holds besides its own `version`, each as the
#: start of a requirement string, which TOML may quote with `"` or `'` (#5281).
#: The Fabric Warehouse's package (#3016) has no extra of sverify's yet.
PINS = {
    "python/pyproject.toml": [rf"sverify-{e}(\[[a-z]+\])?==" for e in ENGINES],
    "dbt/pyproject.toml": [r"sverify\[duckdb\]=="],
    # Every engine package but DuckDB's brings `sverify-duckdb`, which reads SQL
    # (#3396). Polars's and Spark's stores take DuckDB's operations that group
    # rows (ruling 403, C-3), so their `run` extras pin `sverify-duckdb[run]`.
    **{
        f"engines/{e}/pyproject.toml": [
            "sverify==",
            *([r"sverify-duckdb(\[[a-z]+\])?=="] if e != "duckdb" else []),
        ]
        for e in (*ENGINES, "fabric")
    },
}
#: The checker's own version, which a manifest's header names (#5010).
LEAN = "SubstraitLean/Version.lean"
_LEAN = re.compile(r'(def sverifyVersion : String := )"([^"]*)"')
#: The files that name the check action at a release tag: the guides, the
#: contributing guide, the pipeline template and the dbt example.
ACTION = (
    "CONTRIBUTING.md",
    "dbt/examples/jaffle_shop_ci/check.yml",
    "docs/action-check.md",
    "docs/how-to-command-line.md",
    "docs/templates/pipelines/.github/workflows/check.yml",
)
#: The action's own file, whose `version` input defaults to the release at a
#: release tag and to empty (the latest release) on main (#4960).
ACTION_YML = "distribution/github-action/action.yml"
_ACTION_DEFAULT = re.compile(r'(?m)(^  version:\n(?:    .*\n)*?    default: )"([^"]*)"')
#: The files that pin sverify to the version's minor release: the outside
#: engine's template, which copies take as their start.
MINOR = ("docs/templates/engine/toysql/pyproject.toml",)
_MINOR_PIN = re.compile(r'("sverify(?:\[[a-z,]+\])?>=)([^"]*)"')
_ACTION_TAG = re.compile(r"(AlexanderNenninger/sverify/distribution/github-action@v)([^\s]+)")
_RELEASE = re.compile(r"[0-9]+(\.[0-9]+)*((a|b|rc)[0-9]+)?")
_VERSION = re.compile(
    r"[0-9]+(\.[0-9]+)*((a|b|rc)[0-9]+)?(\.dev[0-9]+)?(\+[a-z0-9]+(\.[a-z0-9]+)*)?"
)
_OWN = re.compile(r"""(?m)^version = (["'])([^"']*)\1""")


def rewrite(text: str, version: str, pins: list[str]) -> str:
    """`text` with its own version and `pins` at `version`."""
    text, n = _OWN.subn(rf"version = \g<1>{version}\g<1>", text, count=1)
    if n != 1:
        raise ValueError("no version line")
    for pin in pins:
        text, n = re.subn(
            rf"""(?P<head>["']{pin})[^"']*(?P<q>["'])""", rf"\g<head>{version}\g<q>", text
        )
        if not n:
            raise ValueError(f"no pin {pin}")
    return text


def versions(root: Path = ROOT) -> dict[str, set[str]]:
    """Each file's own version and the versions of its pins."""
    found = {}
    for name, pins in PINS.items():
        text = (root / name).read_text(encoding="utf-8")
        own = _OWN.search(text)
        found[name] = {own[2]} if own else {"no version"}
        for pin in pins:
            pinned = {m["v"] for m in re.finditer(rf"""["']{pin}(?P<v>[^"']*)["']""", text)}
            found[name] |= pinned or {f"no {pin}"}
    lean = _LEAN.search((root / LEAN).read_text(encoding="utf-8"))
    found[LEAN] = {lean[2]} if lean else {"no version"}
    return found


def minor_range(version: str) -> str:
    """The range of `MINOR`'s pins for `version`: its minor release, dev
    releases included (`0.12.0.dev3` → `0.12.0.dev0,<0.13`)."""
    parts = re.match(r"([0-9]+)\.([0-9]+)", version)
    if parts is None:
        raise ValueError(f"no minor release in {version!r}")
    major, minor = int(parts[1]), int(parts[2])
    return f"{major}.{minor}.0.dev0,<{major}.{minor + 1}"


def minor_pins(root: Path = ROOT) -> dict[str, set[str]]:
    """The ranges each file of `MINOR` pins sverify to."""
    return {
        name: {m[2] for m in _MINOR_PIN.finditer((root / name).read_text(encoding="utf-8"))}
        or {"no minor pin"}
        for name in MINOR
    }


def action_tags(root: Path = ROOT) -> dict[str, set[str]]:
    """The versions each file of `ACTION` names the check action at."""
    return {
        name: {m[2] for m in _ACTION_TAG.finditer((root / name).read_text(encoding="utf-8"))}
        or {"no action tag"}
        for name in ACTION
    }


def action_default(version: str) -> str:
    """The action's `version` default for `version`: the release itself, and
    empty for a development version."""
    return version if _RELEASE.fullmatch(version) else ""


def action_defaults(root: Path = ROOT) -> dict[str, set[str]]:
    """The default of the action's `version` input."""
    text = (root / ACTION_YML).read_text(encoding="utf-8")
    return {ACTION_YML: {m[2] for m in _ACTION_DEFAULT.finditer(text)} or {"no default"}}


def check(version: str | None = None, root: Path = ROOT) -> list[str]:
    """The files whose version or pins are not `version` (default: `python/`'s),
    and for a release the files that name the action at another tag."""
    if version is None:
        own = _OWN.search((root / "python" / "pyproject.toml").read_text(encoding="utf-8"))
        version = own[2] if own else "(none)"
    found = versions(root)
    if _RELEASE.fullmatch(version):
        found |= action_tags(root)
    expected = dict.fromkeys(found, version)
    found |= minor_pins(root)
    expected |= dict.fromkeys(MINOR, minor_range(version))
    found |= action_defaults(root)
    expected[ACTION_YML] = action_default(version)
    return [
        f"{name}: {', '.join(sorted(seen - {expected[name]}))} where {expected[name]} was expected"
        for name, seen in found.items()
        if seen != {expected[name]}
    ]


def set_version(version: str, root: Path = ROOT) -> None:
    """Move every place to `version`. Every new text is computed before any file
    is written, so a place that fails leaves the checkout as it was."""
    if not _VERSION.fullmatch(version):
        sys.exit(f"not a version: {version!r}")
    new: dict[Path, str] = {}
    for name, pins in PINS.items():
        path = root / name
        new[path] = rewrite(path.read_text(encoding="utf-8"), version, pins)
    lean, n = _LEAN.subn(rf'\g<1>"{version}"', (root / LEAN).read_text(encoding="utf-8"))
    if n != 1:
        raise ValueError(f"{LEAN}: no version line")
    new[root / LEAN] = lean
    for name in MINOR:
        path = root / name
        text, n = _MINOR_PIN.subn(
            rf'\g<1>{minor_range(version)}"', path.read_text(encoding="utf-8")
        )
        if not n:
            raise ValueError(f"{name}: no minor pin")
        new[path] = text
    if _RELEASE.fullmatch(version):
        for name in ACTION:
            path = root / name
            text, n = _ACTION_TAG.subn(rf"\g<1>{version}", path.read_text(encoding="utf-8"))
            if not n:
                raise ValueError(f"{name}: no action tag")
            new[path] = text
    yml = root / ACTION_YML
    text, n = _ACTION_DEFAULT.subn(rf'\g<1>"{action_default(version)}"', yml.read_text("utf-8"))
    if n != 1:
        raise ValueError(f"{ACTION_YML}: no version default")
    new[yml] = text
    for path, text in new.items():
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) in (2, 3) and sys.argv[1] == "--check":
        problems = check(sys.argv[2] if len(sys.argv) == 3 else None)
        sys.exit("\n".join(problems) if problems else None)
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    set_version(sys.argv[1])
