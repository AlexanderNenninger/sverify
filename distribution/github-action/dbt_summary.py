"""The proved dbt tests that dbt may skip, from the selector sverify-dbt writes: `dbt_summary.py SELECTORS...`
prints a Markdown list for the job summary, and `dbt_summary.py --count SELECTORS...` their
number. A file that is missing (a check that stopped before writing it) counts none."""

import sys
from pathlib import Path

import yaml


def proved(path: str) -> list[str]:
    """The test names of the selector `sverify_proved` in a dbt selectors file."""
    p = Path(path)
    if not p.is_file():
        return []
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    for selector in data.get("selectors", []):
        if selector.get("name") == "sverify_proved":
            definition = selector["definition"]
            return [fqn(d) for d in definition.get("union", [])]
    return []


def fqn(term: dict) -> str:
    """A union term's test: `{intersection: [{resource_type: test}, {fqn: NAME}]}`,
    or `{fqn: NAME}` as sverify-dbt 0.10 writes it (the action runs older releases)."""
    terms = term.get("intersection", [term])
    return next(d["value"] for d in terms if d["method"] == "fqn")


def main(argv: list[str]) -> int:
    count = argv[1:2] == ["--count"]
    files = argv[2:] if count else argv[1:]
    names = {path: proved(path) for path in files}
    total = sum(len(n) for n in names.values())
    if count:
        print(total)
        return 0
    print(f"### sverify-dbt: {total} proved dbt test(s) that dbt may skip\n")
    print("`dbt build --exclude selector:sverify_proved` skips them.\n")
    for path, tests in names.items():
        print(f"- `{path}`: {len(tests)}")
        for name in tests:
            print(f"  - `{name}`")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
