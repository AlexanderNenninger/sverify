"""What the workflows run, so that they stay a few lines each and the tests
run the same steps.

    python scripts/lake.py check   [--require-proved] [--out check.json] [--comment comment.md] [--plans DIR]
                                   [--annotate]
    python scripts/lake.py refresh [--out refresh.json] [--alert alert.md] [--check check.json]
    python scripts/lake.py catalog --out site [--check check.json] [--refresh refresh.json]
                                   [--data auto|snapshot|none|link:<url>] [--stage production]
                                   [--title …] [--banner …]
    python scripts/lake.py preview --refresh refresh.json --pr <n>
    python scripts/lake.py drop

`check` runs `sverify check --format json` on every pipeline file (`pipelines/*.py`
but helpers starting with `_`) and writes the plain-language contract as
Markdown for the PR comment. With `--annotate` it prints each finding as a
GitHub annotation, for a run whose findings do not go to code scanning
(`check.yml`).
With `--plans`, each proved node is also exported to Substrait in that folder
and proved again from the export, for a consumer that runs the plan itself.
`refresh` runs `sverify refresh --format json` on each node `pipelines.toml` lists
and, when one fails, writes the text of the alert issue. `catalog` writes a
static site: an index and one page per stored table with its proved facts,
description, lineage, freshness, a chart and a query box (DuckDB-WASM).
`preview` prints a pull request's preview comment, and `drop` deletes the
current stage's tables (a closed pull request's).

Each command exits with the worst exit code of the `sverify` runs, their
maximum (`sverify.cli.ExitCode` runs from the best to the worst): 0 proved, 1
not proved, 2 usage error, 3 unsupported, 4 refused (no route), 5 budget
exceeded, 6 rows quarantined, 7 a node held, 8 error.

Only sverify's CLI (`sverify.cli.main`, in this process), its public
`sverify.io` and delta-rs are used.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sverify.cli import ExitCode

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
EXPLAIN = "`sverify explain <code>` says what a [code] means."


def config() -> dict[str, Any]:
    with (ROOT / "pipelines.toml").open("rb") as f:
        return tomllib.load(f)


def sverify(*args: str) -> tuple[int, dict[str, Any]]:
    """Run the `sverify` CLI with `--format json` in this process (`sverify.cli.main`):
    its exit code and document.

    One process for every step: sverify, Ibis and DuckDB load once, and the
    checker's answers are memoized, so a refresh after a check reuses the
    check's proofs."""
    from sverify.cli import main

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = main([*args, "--format", "json"])
    except SystemExit as e:  # argparse
        code = e.code if isinstance(e.code, int) else 2
    text = out.getvalue()
    # The document is the last line that is a JSON object: one line per target,
    # and a pipeline may print before it, JSON too.
    for line in reversed(text.splitlines()):
        with contextlib.suppress(json.JSONDecodeError):
            if isinstance(doc := json.loads(line), dict):
                return code, doc
    code = code or ExitCode.ERROR  # no document: not a success
    return code, {
        "exit": code,
        "error": {"code": "error", "type": "CLI", "message": text},
    }


def worst(codes: list[int]) -> int:
    """The worst of the runs' exit codes: their maximum, as `ExitCode` orders them."""
    return max(codes, default=ExitCode.PROVED)


def lake() -> str:
    return os.environ.get("SVERIFY_LAKE", str(ROOT / "lake")).rstrip("/")


def summary(text: str) -> None:
    """Append Markdown to the job's summary page, where there is one."""
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as f:
            f.write(text + "\n")


# check


def pipeline_files() -> list[str]:
    return sorted(
        str(p.relative_to(ROOT))
        for p in (ROOT / "pipelines").glob("*.py")
        if not p.name.startswith("_")
    )


def def_line(file: str, name: str) -> int:
    """The line of `def name(` in `file`, for annotations; 1 if not found."""
    pattern = re.compile(rf"^\s*def {re.escape(name)}\(")
    for i, line in enumerate((ROOT / file).read_text().splitlines(), 1):
        if pattern.match(line):
            return i
    return 1


def annotate(level: str, file: str, line: int, title: str, message: str) -> None:
    message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level} file={file},line={line},title={title}::{message}")


#: The exit codes in words.
STATUS = {c.value: c.status.replace("_", " ") for c in ExitCode}


def comment(docs: list[dict[str, Any]], code: int) -> str:
    """The PR comment: the contract of every file in plain words."""
    lines = ["<!-- sverify-check -->", f"## Contract: {STATUS.get(code, 'error')}", ""]
    for doc in docs:
        items = doc.get("items", [])
        lines.append(f"### `{doc.get('file')}`: {doc.get('status', 'error').replace('_', ' ')}")
        lines.append("")
        for item in items:
            label = item["name"]
            s = item.get("summary") or {}
            lines.append(f"**{label}** ({item['status'].replace('_', ' ')})")
            lines.append("")
            if s.get("guarantees"):
                lines.append("The output guarantees:")
                lines += [f"- {g}" for g in s["guarantees"]]
                lines.append("")
            if s.get("checks"):
                lines.append("Each refresh checks on the data:")
                lines += [f"- {c}" for c in s["checks"]]
                lines.append("")
            found = [f for f in doc.get("findings", []) if f["item"] == label]
            found = [f for f in found if f["code"] != "unchecked"]
            if found:
                lines.append("Not proved:")
                for p in found:
                    extra = (
                        f" Counterexample: `{p['counterexample']}`."
                        if "counterexample" in p
                        else ""
                    )
                    lines.append(f"- {p['message']} `[{p['code']}]`{extra}")
                lines.append("")
        for t in doc.get("unchecked", []):
            lines.append(f"- {t}: the file never applies it `[unchecked]`")
        if err := doc.get("error"):
            lines.append(f"Error `[{err['code']}]`: {err['message']}")
            lines.append("")
    if code:
        lines.append(
            f"{EXPLAIN} `sverify check <file> --fix` adds the preconditions a proof needs; "
            "they narrow the input the node accepts, so the source must meet them."
        )
    return "\n".join(lines).rstrip() + "\n"


def export_plans(file: str, out: Path) -> list[str]:
    """Write each node of `file` that has a contract as a Substrait plan
    (`Node.to_substrait`) and prove the export again (`Report.from_substrait`).
    Returns the problems, one line each; a pipeline that failed its check
    has none to export."""
    import importlib.util

    import sverify as sv

    path = ROOT / file
    spec = importlib.util.spec_from_file_location(f"_plans_{path.stem}", path)
    if spec is None or spec.loader is None:
        return [f"{file}: not a Python file"]
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    problems = []
    for name, node in vars(module).items():
        if not isinstance(node, sv.Node) or node.report is None:
            continue
        try:
            # "annotate": a float comparison's NaN order is no Substrait
            # option, so the plan ships it as an assumption the manifest names.
            plan = node.to_substrait(shims="annotate")
            verdict = sv.Report.from_substrait(plan).verdict
        except Exception as e:  # noqa: BLE001 - reported, with the node's name
            problems.append(f"{file}:{name}: {type(e).__name__}: {e}")
            continue
        if str(verdict) != str(node.report.verdict):
            problems.append(f"{file}:{name}: the export reads back as {verdict}")
            continue  # not written: the workflow uploads the folder even so
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{path.stem}.{name}.substrait.json").write_text(plan)
    return problems


def cmd_check(args: argparse.Namespace) -> int:
    return run_check(args)[0]


def run_check(args: argparse.Namespace) -> tuple[int, list[dict[str, Any]]]:
    """The check's exit code and the document of each pipeline file."""
    docs, codes = [], []
    for file in pipeline_files():
        code, doc = sverify("check", file, *(["--require-proved"] if args.require_proved else []))
        doc.setdefault("file", file)
        doc.setdefault("exit", code)
        docs.append(doc)
        codes.append(code)
        if not args.annotate:
            continue
        for p in doc.get("findings", []):
            line = p.get("line") or def_line(file, p["item"])
            level = {"note": "notice"}.get(p["level"], p["level"])
            annotate(level, file, line, f"sverify [{p['code']}]", p["message"])
        if err := doc.get("error"):
            annotate("error", file, 1, f"sverify [{err['code']}]", err["message"])
    code = worst(codes)
    if args.plans:
        # A file that failed its check exports nothing; the others do (#5949).
        for file, own in zip(pipeline_files(), codes, strict=True):
            if own:
                continue
            for problem in export_plans(file, Path(args.plans)):
                annotate("error", file, 1, "sverify export", problem)
                code = worst([code, ExitCode.ERROR])
    text = comment(docs, code)
    if args.out:
        Path(args.out).write_text(json.dumps({"exit": code, "files": docs}, indent=2))
    if args.comment:
        Path(args.comment).write_text(text)
    summary(text)
    print(text)
    return code, docs


# refresh


def run_url() -> str:
    """The link to this workflow run, on GitHub Actions; empty elsewhere."""
    if not os.environ.get("GITHUB_RUN_ID"):
        return ""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return (
        f"{server}/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    )


def alert(runs: list[dict[str, Any]]) -> str:
    """The text of the issue a failed refresh opens."""
    run = run_url()
    lines = ["<!-- sverify-alert -->", "The scheduled refresh failed.", ""]
    for r in runs:
        if r["exit"] == 0:
            continue
        doc, err = r["result"], r["result"].get("error") or {}
        lines.append(f"### `{r['target']}`: {doc.get('status', 'error').replace('_', ' ')}")
        lines.append("")
        if err:
            lines.append(f"`[{err.get('code')}]` {err.get('type', '')}: {err.get('message', '')}")
            lines.append("")
        if doc.get("alert"):  # what a quarantine or a hold set aside, and where
            lines += [doc["alert"], ""]
        for p in doc.get("findings", []):
            lines.append(f"- {p['item']}: {p['message']} `[{p['code']}]`")
        lines.append("")
    if any((r["result"].get("error") or {}).get("type") == "PreconditionError" for r in runs):
        lines += [
            "The data broke a precondition that the proof rests on, so the node stopped "
            "before it wrote. Look at the rows the message names: if the source changed "
            "for good, change the pipeline's `requires=` and its transform in a pull request.",
            "",
        ]
    lines += [
        "What to do:",
        f"- exit {ExitCode.NOT_PROVED.value} (not proved), {ExitCode.UNSUPPORTED.value} "
        f"(unsupported) or {ExitCode.REFUSED.value} (refused): the data or the pipeline "
        "changed. Run `sverify check` on the file, or comment `@claude fix this` here.",
        f"- exit {ExitCode.BUDGET.value} (budget): raise `SVERIFY_MEMORY_LIMIT` or the timeout.",
        f"- exit {ExitCode.QUARANTINED.value} (quarantined): rows broke a precondition and "
        "were set aside; the alert above names them.",
        f"- exit {ExitCode.HELD.value} (held): the batch was held back, and its rows may "
        "not be named; fix the source or the promise, and the next refresh retries it.",
        f"- exit {ExitCode.USAGE.value} (usage) or {ExitCode.ERROR.value} (error): "
        "read the log of the run.",
        "",
        f"{EXPLAIN} This issue closes on the next refresh that succeeds.",
    ]
    if run:
        lines.append(f"\nRun: {run}")
    return "\n".join(lines) + "\n"


def cmd_refresh(args: argparse.Namespace) -> int:
    runs, codes = [], []
    if args.check:
        # The check first, in this process: the refresh reuses its proofs. A
        # failing check stops the refresh before any target writes (#5962). A
        # node with `on_unproved="check"` passes: its rows are checked as it
        # runs. A node with `"warn"` whose condition is not proved fails the
        # check, and stops the refresh too.
        check, docs = run_check(
            argparse.Namespace(
                out=args.check, comment=None, plans=None, require_proved=False, annotate=True
            )
        )
        if check:
            error = {
                "code": STATUS.get(check, "error"),
                "type": "check",
                "message": f"`sverify check` of the pipelines exited {check}; its "
                f"annotations and {args.check} name the failures",
            }
            findings = [f for d in docs for f in d.get("findings", [])]
            failed = [d["file"] for d in docs if d.get("exit")]
            result = {
                "status": "check failed",
                "error": error,
                "findings": findings,
                "files": failed,
            }
            runs.append({"target": "check", "exit": check, "result": result})
            codes.append(check)
        elif unchecked := sorted(
            {p["file"] for p in config().get("pipeline", []) if p.get("refresh")}
            - set(pipeline_files())
        ):
            # A file the check doesn't read would refresh unproved.
            error = {
                "code": STATUS.get(ExitCode.USAGE.value, "error"),
                "type": "check",
                "message": f"{', '.join(unchecked)} in pipelines.toml is not a "
                "`pipelines/<name>.py` file the check reads (not `_`-prefixed)",
            }
            result = {"status": "check failed", "error": error, "findings": [], "files": []}
            runs.append({"target": "check", "exit": ExitCode.USAGE.value, "result": result})
            codes.append(ExitCode.USAGE.value)
    cfg = config()
    engine = ["--engine", cfg["engine"]] if "engine" in cfg else []
    for p in [] if codes else cfg.get("pipeline", []):
        for node in p.get("refresh", []):
            target = f"{p['file']}:{node}"
            code, doc = sverify("refresh", target, *engine)
            runs.append({"target": target, "exit": code, "result": doc})
            codes.append(code)
            for n in doc.get("nodes", []):
                print(n["summary"])
            if code:
                err = doc.get("error") or {}
                annotate(
                    "error", p["file"], 1, f"sverify [{err.get('code')}]", str(err.get("message"))
                )
    code = worst(codes)
    out = {
        "exit": code,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": run_url(),
        "runs": runs,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=2))
    lines = [f"## Refresh: {'ok' if code == 0 else f'failed (exit {code})'}", ""]
    for r in runs:
        for n in r["result"].get("nodes", []):
            w = n.get("write") or {}
            lines.append(
                f"- `{n['node']}`: {n.get('started')}; "
                + (
                    f"v{w.get('version')}, +{w.get('inserts')} −{w.get('deletes')}"
                    if w
                    else "no write"
                )
            )
    summary("\n".join(lines))
    if code and args.alert:
        Path(args.alert).write_text(alert(runs))
    return code


# catalog


def tables(root: str) -> list[str]:
    """The Delta tables directly under `root`."""
    from deltalake import DeltaTable

    names: list[str] = []
    if "://" not in root:
        if Path(root).is_dir():
            names = sorted(p.parent.name for p in Path(root).glob("*/_delta_log"))
    else:
        import pyarrow.fs as pafs

        fs, path = pafs.FileSystem.from_uri(root)
        infos = fs.get_file_info(pafs.FileSelector(path, allow_not_found=True))
        names = sorted(i.base_name for i in infos if i.type == pafs.FileType.Directory)
    return [n for n in names if DeltaTable.is_deltatable(f"{root}/{n}")]


PALETTE = [
    "#2563eb",
    "#dc2626",
    "#16a34a",
    "#9333ea",
    "#ea580c",
    "#0891b2",
    "#ca8a04",
    "#db2777",
    "#4b5563",
    "#65a30d",
    "#7c3aed",
    "#0d9488",
]


def compact(v: float) -> str:
    """1234567 as 1.2M: axis labels short enough for a phone."""
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(v) >= div:
            return f"{v / div:.3g}{suffix}"
    return f"{v:.3g}"


def chart_svg(arrow: Any, spec: dict[str, str]) -> str:
    """A line chart of `y` over `x`, one line per `series`, as inline SVG."""
    import duckdb

    con = duckdb.connect()
    con.register("t", arrow)
    where = f"WHERE {spec['where']}" if spec.get("where") else ""
    series = spec.get("series")
    s = f"COALESCE(CAST({series} AS VARCHAR), '')" if series else "''"
    # `x` keeps its type, so that numbers and dates sort as such.
    rows = con.execute(
        f"SELECT {s} AS s, {spec['x']} AS x, CAST({spec['y']} AS DOUBLE) AS y "
        f"FROM t {where} ORDER BY 1, 2"
    ).fetchall()
    rows = [r for r in rows if r[1] is not None and r[2] is not None]
    if not rows:
        return ""
    xs = sorted({r[1] for r in rows})
    every = list(dict.fromkeys(r[0] for r in rows))
    names = every[: len(PALETTE)]
    lo, hi = min(0.0, min(r[2] for r in rows)), max(r[2] for r in rows)
    hi = hi if hi > lo else lo + 1
    w, h, left, bottom, top = 480, 260, 44, 26, 10
    px = lambda i: left + (w - left - 8) * (i / max(len(xs) - 1, 1))  # noqa: E731
    py = lambda v: top + (h - top - bottom) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(spec.get("label", ""))}">'
    ]
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        y = py(v)
        out.append(f'<line x1="{left}" x2="{w - 8}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>')
        out.append(f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{compact(v)}</text>')
    step = max(1, len(xs) // 6)
    for i, x in enumerate(xs):
        if i % step == 0 or i == len(xs) - 1:
            out.append(
                f'<text x="{px(i):.1f}" y="{h - 8}" text-anchor="middle">{html.escape(str(x))}</text>'
            )
    for j, name in enumerate(names):
        pts = " ".join(f"{px(xs.index(r[1])):.1f},{py(r[2]):.1f}" for r in rows if r[0] == name)
        out.append(f'<polyline points="{pts}" fill="none" stroke="{PALETTE[j]}" stroke-width="2"/>')
    out.append("</svg>")
    legend = "".join(
        f'<span><i style="background:{PALETTE[j]}"></i>{html.escape(n)}</span>'
        for j, n in enumerate(names)
        if n
    )
    if len(every) > len(names):
        legend += f"<span>{len(every) - len(names)} more series not drawn</span>"
    return "".join(out) + (f'<p class="legend">{legend}</p>' if legend else "")


def rows_html(arrow: Any, limit: int = 20) -> str:
    head = arrow.slice(0, limit).to_pylist()
    if not head:
        return "<p>No rows.</p>"
    cols = arrow.column_names
    th = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    body = "".join(
        "<tr>"
        + "".join(f"<td>{html.escape('' if r[c] is None else str(r[c]))}</td>" for c in cols)
        + "</tr>"
        for r in head
    )
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def page(title: str, body: str, banner: str | None, depth: str = "") -> str:
    b = f'<p class="banner">{html.escape(banner)}</p>' if banner else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="{depth}style.css">
</head><body><main>{b}{body}</main></body></html>
"""


def contract_words(view: str, checks: list[dict[str, Any]]) -> dict[str, list[str]] | None:
    """The plain-language contract of the node `view`; None where two files
    have a node of that name, since the stored record names no file."""
    found = [
        item["summary"]
        for doc in checks
        for item in doc.get("items", [])
        if item["name"] == view and item.get("summary")
    ]
    return found[0] if len(found) == 1 else None


#: Delta commits that rewrite files without changing rows.
MAINTENANCE = {"OPTIMIZE", "VACUUM START", "VACUUM END"}


def last_change(history: list[dict[str, Any]]) -> int | None:
    """The time of the newest commit that is not maintenance (newest first)."""
    return next(
        (h.get("timestamp") for h in history if h.get("operation") not in MAINTENANCE), None
    )


def freshness(ms: int | None) -> str:
    if not ms:
        return "unknown"
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M UTC")


def data_mode(mode: str, stage: str | None) -> str:
    """`SVERIFY_CATALOG_DATA` overrides `mode`. `auto`: with everything in your repository, a public repository's
    pages read the `data` branch's files (raw.githubusercontent.com), a
    private one's a snapshot in the site; for enterprise, no data in the
    site (GitHub Pages may be public)."""
    mode = os.environ.get("SVERIFY_CATALOG_DATA") or mode
    if mode != "auto":
        if mode not in ("snapshot", "none") and not mode.startswith("link:"):
            raise SystemExit(f"catalog data: auto, snapshot, none or link:<url>, not {mode!r}")
        return mode
    if (os.environ.get("SVERIFY_STORE") or "repository") != "repository":
        return "none"
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo and stage and os.environ.get("REPOSITORY_PUBLIC") == "true":
        return f"link:https://raw.githubusercontent.com/{repo}/data/{stage}"
    return "snapshot"


def cmd_preview(args: argparse.Namespace) -> int:
    """The pull request's preview comment: what the refresh wrote, and the
    link to the preview catalog."""
    doc = json.loads(Path(args.refresh).read_text())
    pages: str | None = ""
    if repo := os.environ.get("GITHUB_REPOSITORY"):
        done = subprocess.run(
            ["gh", "api", f"repos/{repo}/pages", "--jq", ".html_url"],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode == 0:
            pages = done.stdout.strip()
        elif "Not Found" not in done.stdout + done.stderr:
            pages = None  # the lookup failed: Pages may well be on
    stage = os.environ.get("STAGE", f"staging/pr-{args.pr}")
    lines = ["<!-- sverify-preview -->", "## Preview", ""]
    if doc["exit"] == 0:
        lines.append(f"The pipelines ran against the real sources into `{stage}/`.")
    else:
        lines.append(f"The preview refresh failed (exit {doc['exit']}): see the run's summary.")
    lines.append("")
    if pages is None:
        lines.append("The GitHub Pages lookup failed, so the catalog link is missing: see the run.")
    elif pages:
        lines.append(
            f"Catalog: {pages.rstrip('/')}/pr/{args.pr}/ (live once the pages workflow finishes)"
        )
    else:
        lines.append(
            "Turn on GitHub Pages (Settings, Pages, Source: GitHub Actions) for a preview catalog."
        )
    lines.append("")
    for r in doc["runs"]:
        for n in r["result"].get("nodes", []):
            w = n.get("write") or {}
            lines.append(
                f"- `{n['node']}`: {w.get('inserts', 0)} rows written, {w.get('deletes', 0)} deleted"
            )
        if r["exit"]:
            e = r["result"].get("error") or {}
            lines.append(f"- `{r['target']}`: `[{e.get('code')}]` {e.get('message')}")
    print("\n".join(lines))
    return 0


def cmd_drop(args: argparse.Namespace) -> int:
    """Delete a closed pull request's tables (`SVERIFY_LAKE`). The stage
    (`STAGE`) must be `staging/pr-<n>` and the lake must lie inside it: a
    misconfigured lake root never reaches the production tables (#5919)."""
    root, stage = lake(), os.environ.get("STAGE", "")
    # Compared as written, so `staging/pr-7/../../production` is not inside the stage.
    inside = ".." not in root.replace("\\", "/").split("/") and f"/{stage}/" in f"{root}/"
    if not re.fullmatch(r"staging/pr-\d+", stage) or not inside:
        raise SystemExit(f"drop: {root} is not inside a preview stage (STAGE={stage!r})")
    if "://" not in root:
        if Path(root).exists():
            shutil.rmtree(root)
    else:
        import pyarrow.fs as pafs

        fs, path = pafs.FileSystem.from_uri(root)
        fs.delete_dir_contents(path, missing_dir_ok=True)
    print(f"dropped {root}")
    return 0


SITE_MARK = ".sverify-catalog"
"""The file that marks a folder as a catalog this script generated."""

RESUME_ONLY = ("cursors", "table_ids", "digests")
"""Keys of the sink's contract record that only a resume reads: a source's
cursor may be a data value or a continuation token, so the catalog leaves
them out (#887)."""


def published(contract: Any) -> dict[str, Any]:
    """The sink's contract record as the catalog publishes it."""
    record = json.loads(contract.to_json())
    return {k: v for k, v in record.items() if k not in RESUME_ONLY}


def cmd_catalog(args: argparse.Namespace) -> int:
    import pyarrow.parquet as pq
    from deltalake import DeltaTable
    from sverify.io import DeltaSource

    out = Path(args.out)
    # A site generated before may hold files this run no longer writes (a table's
    # data after `--data none`, a removed table's pages), and the pages workflow
    # publishes the whole folder: start from an empty one. Only a folder that is
    # empty or marked as an earlier site is cleared; any other, and this
    # template's own `catalog/` folder, is not the catalog's to delete (#5919).
    if out.exists() and any(out.iterdir()):
        if out.resolve() == CATALOG.resolve() or not (out / SITE_MARK).exists():
            raise SystemExit(
                f"{out} holds files that are not a catalog: name an empty folder, "
                "or the folder of an earlier catalog, in --out"
            )
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / SITE_MARK).write_text("generated by scripts/lake.py catalog\n")
    shutil.copy(CATALOG / "style.css", out / "style.css")
    shutil.copy(CATALOG / "query.js", out / "query.js")
    cfg = config().get("table", {})
    checks = (
        json.loads(Path(args.check).read_text())["files"]
        if args.check and Path(args.check).exists()
        else []
    )
    refreshed = (
        json.loads(Path(args.refresh).read_text())
        if args.refresh and Path(args.refresh).exists()
        else None
    )
    # The check describes today's pipelines. A node whose refresh failed has
    # stored rows from an earlier plan, which those words don't describe (#5947).
    # A target names a variable, not the node's name, so any failed run
    # (a failed check too) leaves every table without the check's words.
    failed = any(r["exit"] for r in (refreshed or {}).get("runs", []))
    root = lake()
    args.data = data_mode(args.data, args.stage)
    print(f"catalog: data {args.data}")
    names = tables(root)
    entries = []
    for name in names:
        uri = f"{root}/{name}"
        dt = DeltaTable(uri)
        contract = DeltaSource(uri).contract()
        arrow = dt.to_pyarrow_table()
        changed = last_change(dt.history()) if dt.version() >= 0 else None
        meta = cfg.get(name, {})
        files: list[str] = []
        if args.data == "snapshot":
            (out / "data").mkdir(exist_ok=True)
            pq.write_table(arrow, out / "data" / f"{name}.parquet")
            files = [f"data/{name}.parquet"]
        elif args.data.startswith("link:"):
            base = args.data.removeprefix("link:").rstrip("/")
            files = [
                f"{base}/{name}/{a}"
                for a in dt.get_add_actions(flatten=True).column("path").to_pylist()
            ]
        entries.append(
            {
                "name": name,
                "title": meta.get("title", name),
                "description": meta.get("description", "").strip(),
                "source": meta.get("source"),
                "source_url": meta.get("source_url"),
                "rows": arrow.num_rows,
                "version": dt.version(),
                "updated": freshness(changed),
                "schema": [(f.name, str(f.type)) for f in arrow.schema],
                "contract": None if contract is None else published(contract),
                "words": None
                if contract is None or failed
                else contract_words(contract.node, checks),
                "files": files,
                "chart": chart_svg(arrow, meta["chart"]) if meta.get("chart") else "",
                "chart_label": (meta.get("chart") or {}).get("label", ""),
                "preview": rows_html(arrow) if files else "",
            }
        )
    pipelines = config().get("pipeline", [])
    # Each page has one file: a table named `index` or `status-gdp`, or two
    # pipeline files with one stem, would overwrite another page (#5958).
    pages = ["index.html", *(f"{e['name']}.html" for e in entries), *map(status_name, pipelines)]
    if dupes := sorted({p for p in pages if pages.count(p) > 1}):
        raise SystemExit(f"catalog: more than one page would be written to {', '.join(dupes)}")
    for e in entries:
        (out / f"{e['name']}.html").write_text(table_page(e, names, args))
        # The words of the check, less what it proves: the code's, not the rows'.
        words = {k: v for k, v in (e["words"] or {}).items() if k != "guarantees"} or None
        (out / f"{e['name']}.json").write_text(
            json.dumps(
                {
                    **{
                        k: e[k]
                        for k in (
                            "name",
                            "title",
                            "rows",
                            "version",
                            "updated",
                            "schema",
                            "contract",
                            "files",
                        )
                    },
                    "words": words,
                },
                indent=2,
            )
        )
    now = datetime.now(UTC)
    for p in pipelines:
        (out / status_name(p)).write_text(status_page(p, entries, refreshed, checks, now, args))
    (out / "index.html").write_text(index_page(entries, pipelines, refreshed, args))
    print(f"catalog: {len(entries)} table(s), {len(pipelines)} status page(s) in {out}")
    return 0


def table_page(e: dict[str, Any], names: list[str], args: argparse.Namespace) -> str:
    c = e["contract"] or {}
    # What the stored rows meet is what their commit recorded. The check's
    # words describe the code, which a refresh that failed never committed (#4317).
    facts = [f"no two rows share ({html.escape(', '.join(u))})" for u in c.get("unique", [])]
    facts += [f"{html.escape(n)} is never NULL" for n in c.get("not_null", [])]
    facts += [html.escape(s) for s in c.get("checks", {}).values()]
    checks = [html.escape(x) for x in (e["words"] or {}).get("checks", [])]
    lineage = []
    for src, v in (c.get("sources") or {}).items():
        label = (
            f'<a href="{html.escape(src)}.html">{html.escape(src)}</a>'
            if src in names
            else html.escape(src)
        )
        lineage.append(f"<li>{label} at version {v}</li>")
    source = ""
    if e["source"]:
        s = html.escape(e["source"])
        source = f'<p class="muted">Source: {f"<a href={html.escape(e['source_url'])!r}>{s}</a>" if e["source_url"] else s}</p>'
    schema = "".join(
        f"<tr><td>{html.escape(n)}</td><td>{html.escape(t)}</td></tr>" for n, t in e["schema"]
    )
    query = ""
    if e["files"]:
        query = f"""
<h2>Query</h2>
<p class="muted">Runs in your browser with DuckDB-WASM, on the table's Parquet files.</p>
<textarea id="sql" rows="3" spellcheck="false">SELECT * FROM {html.escape('"' + e["name"].replace('"', '""') + '"')} LIMIT 50</textarea>
<button id="run">Run</button>
<div id="result" class="scroll"></div>
<script type="module">
import {{ attach }} from "./query.js";
attach({json.dumps(e["name"])}, {json.dumps(e["files"])});
</script>"""
    body = f"""
<p><a href="index.html">All tables</a></p>
<h1>{html.escape(e["title"])}</h1>
<p class="muted"><code>{html.escape(e["name"])}</code> · {e["rows"]:,} rows · version {e["version"]} · updated {e["updated"]}</p>
{"".join(f"<p>{html.escape(p)}</p>" for p in e["description"].split(chr(10) + chr(10)) if p.strip())}
{source}
{f"<h2>{html.escape(e['chart_label'] or 'Chart')}</h2><figure>{e['chart']}</figure>" if e["chart"] else ""}
<h2>Proved about every row</h2>
<ul>{"".join(f"<li>{f}</li>" for f in facts) or "<li>Nothing recorded.</li>"}</ul>
{f"<h2>Checked on the data at each refresh</h2><ul>{''.join(f'<li>{x}</li>' for x in checks)}</ul>" if checks else ""}
<h2>Lineage</h2>
<ul>{"".join(lineage) or "<li>No sources recorded.</li>"}</ul>
<h2>Columns</h2>
<div class="scroll"><table><thead><tr><th>column</th><th>type</th></tr></thead><tbody>{schema}</tbody></table></div>
{f"<h2>First rows</h2>{e['preview']}" if e["preview"] else ""}
{query}
<p class="muted">Plan <code>{html.escape(str(c.get("plan", ""))[:12])}</code>, contract record format {c.get("format", "?")}.</p>
"""
    return page(e["title"], body, args.banner)


def index_page(
    entries: list[dict[str, Any]],
    pipelines: list[dict[str, Any]],
    refreshed: dict[str, Any] | None,
    args: argparse.Namespace,
) -> str:
    status_links = "".join(
        f'<li><a href="{status_name(p)}">{html.escape(p["file"])}</a></li>' for p in pipelines
    )
    rows = "".join(
        f'<li><a href="{html.escape(e["name"])}.html">{html.escape(e["title"])}</a>'
        f'<span class="muted"> · {e["rows"]:,} rows · updated {e["updated"]}</span></li>'
        for e in entries
    )
    status = ""
    if refreshed is not None:
        ok = refreshed.get("exit") == 0
        status = f'<p class="{"ok" if ok else "bad"}">Last refresh {html.escape(refreshed.get("at", ""))}: {"ok" if ok else "failed"}</p>'
    body = f"""<h1>{html.escape(args.title)}</h1>{status}
<ul class="tables">{rows or "<li>No tables yet: run the refresh workflow.</li>"}</ul>
{f'<h2>Pipeline status</h2><ul class="tables">{status_links}</ul>' if status_links else ""}
<p class="muted">Built by sverify at {datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")}.</p>"""
    return page(args.title, body, args.banner)


# status

#: The schedules of the refresh workflow (`on.schedule`), read without a YAML parser.
CRON = re.compile(
    r"""^\s*-\s*cron:\s*(?:"([^"]+)"|'([^']+)'|([^\s#"'][^#\n]*?))\s*(?:#.*)?$""", re.M
)


def cron_values(field: str, lo: int, hi: int) -> set[int]:
    """One cron field's values: `*`, `a`, `a-b`, each with an optional `/step`,
    and lists of them."""
    out: set[int] = set()
    for part in field.split(","):
        base, _, step = part.partition("/")
        start, _, end = base.partition("-")
        first, last = (lo, hi) if base == "*" else (int(start), int(end or (hi if step else start)))
        out |= set(range(first, last + 1, int(step or 1)))
    return out


def next_run(cron: str, now: datetime) -> datetime | None:
    """The first time after `now` that `cron` names, in UTC as GitHub reads it;
    None when it isn't a five-field expression of numbers."""
    fields = cron.split()
    if len(fields) != 5:
        return None
    try:
        minutes, hours, days, months, weekdays = (
            cron_values(f, lo, hi)
            for f, (lo, hi) in zip(
                fields, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7)), strict=True
            )
        )
    except ValueError:
        return None
    weekdays = {d % 7 for d in weekdays}  # 7 is Sunday too
    day = now.date()
    for _ in range(366 * 8):  # a 29 February is up to eight years away
        on_day, on_weekday = day.day in days, (day.weekday() + 1) % 7 in weekdays
        # Cron: with both day fields restricted, either one matches.
        both = fields[2] != "*" and fields[4] != "*"
        if day.month in months and ((on_day or on_weekday) if both else (on_day and on_weekday)):
            for h in sorted(hours):
                for m in sorted(minutes):
                    t = datetime(day.year, day.month, day.day, h, m, tzinfo=UTC)
                    if t > now:
                        return t
        day += timedelta(days=1)
    return None


def schedules() -> list[str]:
    path = ROOT / ".github" / "workflows" / "refresh.yml"
    found = CRON.findall(path.read_text()) if path.exists() else []
    return ["".join(g) for g in found]


def status_name(p: dict[str, Any]) -> str:
    """A pipeline's status page: `status-<file stem>.html`, apart from the
    tables' pages, which may share the stem."""
    return f"status-{Path(p['file']).stem}.html"


def status_page(
    p: dict[str, Any],
    entries: list[dict[str, Any]],
    refreshed: dict[str, Any] | None,
    checks: list[dict[str, Any]],
    now: datetime,
    args: argparse.Namespace,
) -> str:
    """One pipeline at a glance, for a phone: the last run, the rows each node
    wrote and stores, the contract, and the next scheduled run. Everything
    comes from the files the refresh and the check already write."""
    file, refreshed = p["file"], refreshed or {}
    # A failed check names the files it failed on, and counts for each of them.
    runs = [
        r
        for r in refreshed.get("runs", [])
        if r["target"].split(":")[0] == file
        or (r["target"] == "check" and file in r["result"].get("files", []))
    ]
    if not runs:
        last = '<p class="muted">No refresh recorded yet.</p>'
    else:
        code = worst([r["exit"] for r in runs])
        link = (
            f' · <a href="{html.escape(refreshed["run"])}">run</a>' if refreshed.get("run") else ""
        )
        word = "ok" if code == 0 else f"failed: {STATUS.get(code, 'error')} (exit {code})"
        last = f'<p class="{"ok" if code == 0 else "bad"}">{word}</p>'
        at = datetime.fromisoformat(refreshed["at"]).strftime("%Y-%m-%d %H:%M UTC")
        last += f'<p class="muted">{at}{link}</p>'
        for r in runs:
            if err := r["result"].get("error"):
                # An error's message may quote the data: it stays out of a site without data.
                say = f" {html.escape(str(err.get('message')))}" if args.data != "none" else ""
                last += f"<p><code>[{html.escape(str(err.get('code')))}]</code>{say}</p>"
    # A node name two tables share is no key: their records name no file.
    nodes = [(e["contract"] or {}).get("node") for e in entries]
    stored = {n: e for n, e in zip(nodes, entries, strict=True) if nodes.count(n) == 1}
    rows = []
    for r in runs:
        for n in r["result"].get("nodes", []):
            w, e = n.get("write") or {}, stored.get(n["node"])
            wrote = f"+{w.get('inserts', 0):,} −{w.get('deletes', 0):,}" if w else "no write"
            table = f'<a href="{html.escape(e["name"])}.html">{e["rows"]:,}</a>' if e else ""
            rows.append(
                f"<tr><td>{html.escape(n['node'])}</td><td>{wrote}</td><td>{table}</td></tr>"
            )
    rows_table = (
        '<div class="scroll"><table><thead><tr><th>node</th><th>last run</th>'
        f"<th>rows stored</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        if rows
        else '<p class="muted">No rows recorded yet.</p>'
    )
    doc = next((d for d in checks if d.get("file") == file), None)
    if doc is None:
        contract = '<p class="muted">No check recorded.</p>'
    else:
        items = []
        for item in doc.get("items", []):
            proved = item["status"] == "proved"
            guarantees = "".join(
                f"<li>{html.escape(g)}</li>"
                for g in (item.get("summary") or {}).get("guarantees", [])
            )
            items.append(
                f'<li><b>{html.escape(item["name"])}</b>: <span class="{"ok" if proved else "bad"}">'
                f"{html.escape(item['status'].replace('_', ' '))}</span>"
                f"{f'<ul>{guarantees}</ul>' if guarantees else ''}</li>"
            )
        contract = f"<ul>{''.join(items)}</ul>" if items else '<p class="muted">No nodes.</p>'
    times = sorted((t, c) for c in schedules() if (t := next_run(c, now)))
    nxt = (
        f"<p>{times[0][0].strftime('%Y-%m-%d %H:%M UTC')}</p>"
        f'<p class="muted">Schedule <code>{html.escape(times[0][1])}</code>; '
        "GitHub may start a scheduled run some minutes late.</p>"
        if times
        else '<p class="muted">No schedule: the refresh runs by hand.</p>'
    )
    body = f"""
<p><a href="index.html">All tables</a></p>
<h1>{html.escape(file)}</h1>
<h2>Last run</h2>{last}
<h2>Rows</h2>{rows_table}
<h2>Contract</h2>{contract}
<h2>Next run</h2>{nxt}
<p class="muted">Built at {now.strftime("%Y-%m-%d %H:%M UTC")}.</p>
"""
    return page(f"{file}: status", body, args.banner)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lake.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check")
    c.add_argument("--out")
    c.add_argument(
        "--require-proved",
        action="store_true",
        help="fail a node whose postconditions are only checked on the data",
    )
    c.add_argument("--comment")
    c.add_argument("--annotate", action="store_true")
    c.add_argument("--plans", help="write each proved node's Substrait plan here and read it back")
    c.set_defaults(run=cmd_check)
    r = sub.add_parser("refresh")
    r.add_argument("--out")
    r.add_argument("--alert")
    r.add_argument("--check", help="run check first and write its document here")
    r.set_defaults(run=cmd_refresh)
    g = sub.add_parser("catalog")
    g.add_argument("--out", required=True)
    g.add_argument("--check")
    g.add_argument("--refresh")
    g.add_argument(
        "--data", default="auto", help="auto, snapshot, none or link:<base url of the lake>"
    )
    g.add_argument("--stage", help="the stage's folder on the data branch, for --data auto")
    g.add_argument("--title", default="Data catalog")
    g.add_argument("--banner")
    g.set_defaults(run=cmd_catalog)
    v = sub.add_parser("preview")
    v.add_argument("--refresh", required=True)
    v.add_argument("--pr", required=True)
    v.set_defaults(run=cmd_preview)
    d = sub.add_parser("drop")
    d.set_defaults(run=cmd_drop)
    args = p.parse_args(argv)
    os.chdir(ROOT)  # the pipelines' paths are relative to the repository
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
