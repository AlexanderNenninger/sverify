"""The axioms of every theorem `SubstraitLean/Examples.lean` prints, and the
axioms columns of `docs/trusted-base.md` (#1088) and `docs/review-guide.md`
(#1090).

`SubstraitLean/Examples.lean` prints `#print axioms` of the main theorems,
and of every theorem `SubstraitLean/Statements.lean` declares. `--check`
fails where a printed theorem rests on an axiom beyond Lean's three and those
of the page's trusted table (`sorryAx` among them, #3551), and where a row of
a page's theorem table (between `<!-- axioms:start -->` and
`<!-- axioms:end -->`) differs from what Lean prints for its theorem.
`--write` rewrites those rows. Both read a build that checks the generated
proofs (`lake -R -Kcheck_generated=true build`): with them unchecked, the
theorems over the generated entries show `sorryAx`.

    python -m sverify_dev.trusted_base --write   # rewrite the columns
    python -m sverify_dev.trusted_base --check   # fail where one drifted, naming its rows

Lean's output comes from `lake build SubstraitLean.Examples`, which replays
the messages of the build without elaborating the module again, or with
`--from FILE`, from a file.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from sverify_dev import generated

ROOT = Path(__file__).resolve().parents[3]
#: The pages whose theorem tables carry Lean's axioms.
PAGES = (ROOT / "docs" / "trusted-base.md", ROOT / "docs" / "review-guide.md")
EXAMPLES = "SubstraitLean/Examples.lean"
#: Lean's output for one theorem: its name and its axioms, over several lines.
PRINTED = re.compile(r"'([^']+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)")
#: The theorems `Examples.lean` prints one by one.
PRINT = re.compile(r"^#print axioms (\S+)$", re.M)
#: Lean's own axioms, which every theorem may rest on.
STANDARD = ("propext", "Classical.choice", "Quot.sound")
#: A row of the table: its theorem, between backticks, in the first cell.
ROW = re.compile(r"^\| `([^`]+)` \|(.*)\| ([^|]*) \|$")


def printed(text: str) -> dict[str, str]:
    """Each theorem Lean printed, with its axioms as the page writes them."""
    return {
        m[1]: ", ".join((m[2] or "").split()).replace(",,", ",") for m in PRINTED.finditer(text)
    }


def lean_output() -> str:
    cmd = ["lake", "build", "SubstraitLean.Examples"]
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        sys.exit(f"{' '.join(cmd)} failed:\n{out.stderr or out.stdout}")
    return out.stdout


def trusted_axioms() -> set[str]:
    """Lean's axioms and the `axiom` rows of `docs/trusted-base.md`'s trusted table."""
    section = PAGES[0].read_text().split("\n## Trusted\n", 1)[1].split("\n## ", 1)[0]
    rows = (r.split(" | ") for r in section.splitlines() if r.startswith("| axiom | "))
    return {*STANDARD, *(f"Substrait.{n}" for r in rows for n in re.findall(r"`([^`]+)`", r[1]))}


def untrusted(axioms: dict[str, str]) -> list[str]:
    """Each theorem `Examples.lean` prints whose axioms are not all trusted,
    or that Lean's output lacks."""
    trusted = trusted_axioms()
    wanted = PRINT.findall((ROOT / EXAMPLES).read_text())
    out = [f"{n}: not in Lean's output" for n in wanted if n not in axioms]
    for name, axs in sorted(axioms.items()):
        extra = [a for a in axs.split(", ") if a and a not in trusted]
        if extra:
            out.append(f"{name}: {', '.join(extra)}")
    return out


def filled(page: str, axioms: dict[str, str]) -> str:
    """`page` with each table row's axioms cell from `axioms`."""
    table = generated.block(page, "axioms")
    if table is None:
        sys.exit("no <!-- axioms:start --> … <!-- axioms:end --> block")
    rows = []
    for line in table.split("\n"):
        m = ROW.match(line)
        if m and m[1] != "Theorem":
            name = f"Substrait.{m[1]}"
            if name not in axioms:
                sys.exit(f"{EXAMPLES} prints no `#print axioms {name}`")
            line = f"| `{m[1]}` |{m[2]}| {axioms[name]} |"
        rows.append(line)
    return generated.splice(page, "axioms", "\n".join(rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    ap.add_argument("--from", dest="source", type=Path)
    args = ap.parse_args(argv)
    text = args.source.read_text() if args.source else lean_output()
    axioms = printed(text)
    drifted = 0
    if args.check and (bad := untrusted(axioms)):
        drifted = 1
        print(
            f"Theorems {EXAMPLES} prints rest on axioms docs/trusted-base.md does not "
            "trust (sorryAx: a build without -Kcheck_generated=true, or a sorry):\n"
            + "\n".join(bad),
            file=sys.stderr,
        )
    for path in PAGES:
        page = path.read_text()
        new = filled(page, axioms)
        if args.write:
            path.write_text(new)
            continue
        rows = [line for line in new.split("\n") if line not in page.split("\n")]
        if rows:
            drifted = 1
            print(
                f"{path.relative_to(ROOT)}'s axioms column differs from what Lean prints: "
                "run `poe regen-trusted-base` after `lake -R -Kcheck_generated=true build`. "
                "Lean's rows:\n" + "\n".join(rows),
                file=sys.stderr,
            )
    return drifted


if __name__ == "__main__":
    sys.exit(main())
