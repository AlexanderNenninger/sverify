# Spec gaps

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style> <style>
/* The ledger pages (`scripts/ci/docs_pages.py` writes this file into each of them): status and
   evidence chips, the entries table, the facts pages' overview and the coverage matrix. Ink &
   Cobalt, as brand.css; amber stays for counterexamples, so no chip is amber. Each status group
   has a mark of its own shape beside its word, so colour is never the only signal. */

body {
  --lg-text: #16181D;
  --lg-muted: #4B5563;
  --lg-line: #E3E5E8;
  --lg-line-strong: #C9CCD2;
  --lg-head: #F6F6F2;
  --lg-hover: #EEF3FD;
  --lg-panel: #FFFFFF;
  --lg-soft: #EEF0F3;
  --lg-accent: #1D4ED8;
  --lg-accent-soft: #DBEAFE;
  --lg-accent-text: #1E3A8A;
  --lg-pressed: #DBEAFE;
  --lg-handled: #93C5FD;
  --lg-open: #6B7280;
  --lg-closed: #C9CCD2;
  --lg-top: 0px;
}
body.quarto-dark {
  --lg-text: #F1F1EC;
  --lg-muted: #B4B7BF;
  --lg-line: #2A2D35;
  --lg-line-strong: #3A3E47;
  --lg-head: #1C1F26;
  --lg-hover: #1C2030;
  --lg-panel: #1C1F26;
  --lg-soft: #262A33;
  --lg-accent: #60A5FA;
  --lg-accent-soft: #1E2C47;
  --lg-accent-text: #BFDBFE;
  --lg-pressed: #23324D;
  --lg-handled: #2F5C9E;
  --lg-open: #9CA3AF;
  --lg-closed: #4B5060;
}

/* -- chips ----------------------------------------------------------------------------------- */

.lg-chip {
  display: inline-flex; align-items: center; gap: 0.4em;
  font-family: "Inter", system-ui, sans-serif; font-size: 0.8rem; font-weight: 500;
  line-height: 1.3; padding: 0.15em 0.6em; border-radius: 999px; white-space: nowrap;
  border: 1px solid transparent; vertical-align: baseline;
}
.lg-dot {
  display: inline-block; flex: none; width: 0.55em; height: 0.55em; border-radius: 50%;
  box-sizing: border-box; vertical-align: 0.05em;
}
.lg-dot-settled { background: var(--lg-accent); }
.lg-dot-handled {
  border: 1.5px solid var(--lg-accent);
  background: linear-gradient(90deg, var(--lg-accent) 50%, transparent 50%);
}
.lg-dot-open { border: 1.5px solid var(--lg-text); }
.lg-dot-closed { height: 2px; border-radius: 0; background: var(--lg-muted); vertical-align: 0.2em; }
.lg-settled { background: var(--lg-accent-soft); color: var(--lg-accent-text); border-color: var(--lg-accent); }
.lg-handled { color: var(--lg-accent-text); border: 1px dashed var(--lg-accent); }
.lg-open { color: var(--lg-text); border-color: var(--lg-open); }
.lg-closed { background: var(--lg-soft); color: var(--lg-muted); }

.lg-ev, .lg-tag, .lg-opt {
  display: inline-block; font-size: 0.75rem; line-height: 1.4; border-radius: 6px;
  padding: 0.1em 0.5em; white-space: nowrap; vertical-align: baseline;
}
.lg-ev {
  font-family: "JetBrains Mono", ui-monospace, monospace;
  color: var(--lg-text); border: 1px solid var(--lg-line-strong);
}
.lg-ev-fuzz, .lg-ev-proof { background: var(--lg-accent-soft); color: var(--lg-accent-text); border-color: var(--lg-accent-soft); }
.lg-ev-probe { color: var(--lg-accent-text); border-color: var(--lg-accent); }
.lg-ev-missing { color: var(--lg-muted); border-style: dashed; }
.lg-tag { font-size: 0.8rem; color: var(--lg-muted); background: var(--lg-soft); }
.lg-opt {
  font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 0.72rem;
  color: var(--lg-muted); background: var(--lg-soft); white-space: normal; overflow-wrap: anywhere;
}
.lg-id {
  text-decoration: none;
  font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 0.875rem; font-weight: 500;
  overflow-wrap: anywhere; color: var(--gd-link-color, var(--lg-accent));
}

/* -- shared page parts ------------------------------------------------------------------------- */

.lg { color: var(--lg-text); }
.lg .lg-sub, .lg-sub { color: var(--lg-muted); font-size: 0.9rem; }
.lg-tabs { display: flex; flex-wrap: wrap; gap: 0.35rem; margin: 0 0 1.25rem; font-size: 0.9rem; }
.lg-tabs a {
  padding: 0.35rem 0.75rem; border-radius: 8px; color: var(--lg-muted); text-decoration: none;
}
.lg-id:hover { text-decoration: underline; }
.lg-tabs a:hover { color: var(--lg-text); background: var(--lg-soft); }
.lg-tabs a[aria-current="page"] { background: var(--lg-pressed); color: var(--lg-accent-text); font-weight: 600; }

.lg-headline { display: flex; flex-direction: column; gap: 0.5rem; max-width: 34rem; margin: 0.5rem 0 1.5rem; }
.lg-bar { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--lg-soft); }
.lg-bar > span { display: block; height: 100%; }
.lg-bar .lg-g-settled { background: var(--lg-accent); }
.lg-bar .lg-g-handled { background: var(--lg-handled); }
.lg-bar .lg-g-open { background: var(--lg-open); }
.lg-bar .lg-g-closed { background: var(--lg-closed); }
.lg-legend { display: flex; flex-wrap: wrap; gap: 0.4rem 1rem; font-size: 0.85rem; color: var(--lg-muted); margin: 0; padding: 0; list-style: none; }
.lg-legend b { color: var(--lg-text); font-weight: 600; }

.lg button { font: inherit; cursor: pointer; }
.lg button:focus-visible, .lg input:focus-visible, .lg select:focus-visible, .lg a:focus-visible,
.lg summary:focus-visible {
  outline: 2px solid var(--lg-accent); outline-offset: 2px;
}
.lg-pill {
  display: inline-flex; align-items: center; gap: 0.4rem; min-height: 2.25rem; padding: 0 0.8rem;
  border-radius: 999px; font-size: 0.85rem; color: var(--lg-text); background: transparent;
  border: 1px solid var(--lg-line-strong); text-decoration: none;
}
.lg-pill:hover { background: var(--lg-soft); color: var(--lg-text); }
.lg-pill[aria-pressed="true"], .lg-pill[aria-selected="true"] {
  background: var(--lg-pressed); color: var(--lg-accent-text); border-color: var(--lg-accent);
}
.lg-pill .lg-n { color: var(--lg-muted); }
.lg-pill[aria-pressed="true"] .lg-n, .lg-pill[aria-selected="true"] .lg-n { color: inherit; }

/* -- the entries table ------------------------------------------------------------------------- */

.lg-filters {
  background: var(--lg-head); border: 1px solid var(--lg-line); border-radius: 12px;
  padding: 1rem; display: flex; flex-direction: column; gap: 0.85rem; margin-bottom: 1rem;
}
.lg-filters[hidden] { display: none; }
.lg-row { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; }
.lg-search { flex: 1 1 20rem; }
.lg-search input, .lg-filters select {
  width: 100%; min-height: 2.75rem; padding: 0 0.75rem; border-radius: 8px; font: inherit;
  font-size: 0.95rem; color: var(--lg-text); background: var(--lg-panel);
  border: 1px solid var(--lg-line-strong);
}
.lg-filters select { width: auto; }
.lg-filters label { display: flex; align-items: center; gap: 0.5rem; font-size: 0.85rem; color: var(--lg-muted); margin: 0; }
.lg-facet { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; border: 0; margin: 0; padding: 0; }
.lg-facet legend {
  float: left; width: auto; margin: 0 0.25rem 0 0; padding: 0; font-size: 0.75rem;
  letter-spacing: 0.08em; text-transform: uppercase; color: var(--lg-muted);
}
.lg-status-line { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.5rem; font-size: 0.85rem; color: var(--lg-muted); margin: 0 0 0.5rem; }

.lg-wrap { border: 1px solid var(--lg-line); border-radius: 12px; }
main .lg-wrap .gd-table-responsive, main .lg-wrap .gd-table-scroll { overflow: visible !important; }
main table.lg-table, main .gd-table-scroll > table.lg-table {
  width: 100% !important; min-width: 0; table-layout: fixed; border-collapse: separate;
  border-spacing: 0; margin: 0; font-size: 0.875rem; line-height: 1.5; color: var(--lg-text);
  background: transparent !important;
}
.lg-table th, .lg-table td {
  padding: 0.7rem 0.85rem; vertical-align: top; text-align: left; white-space: normal;
  overflow-wrap: break-word; border: 0; border-bottom: 1px solid var(--lg-line); background: transparent;
  color: var(--lg-text);
}
.lg-table thead th {
  position: sticky; top: var(--lg-top); z-index: 2; background: var(--lg-head);
  border-bottom: 1px solid var(--lg-line-strong); font-size: 0.75rem; font-weight: 600;
  letter-spacing: 0.06em; text-transform: uppercase; color: var(--lg-muted); overflow-wrap: normal;
}
.lg-table thead th:first-child { border-top-left-radius: 12px; }
.lg-table thead th:last-child { border-top-right-radius: 12px; }
.lg-table thead th > button {
  all: unset; box-sizing: border-box; display: flex; gap: 0.35rem; width: 100%; cursor: pointer;
  margin: -0.7rem -0.85rem; padding: 0.7rem 0.85rem; min-height: 2.75rem; align-items: center;
  width: calc(100% + 1.7rem);
}
.lg-table thead th > button:hover { color: var(--lg-text); }
.lg-table thead th > button:focus-visible { outline: 2px solid var(--lg-accent); outline-offset: -2px; }
.lg-table thead th > button::after { content: "\2195"; opacity: 0.45; }
.lg-table thead th[aria-sort="ascending"] > button::after { content: "\2191"; opacity: 1; }
.lg-table thead th[aria-sort="descending"] > button::after { content: "\2193"; opacity: 1; }
.lg-table tbody tr:hover > * { background: var(--lg-hover); }
.lg-table tbody tr:last-child > * { border-bottom: 0; }
.lg-table tbody th { font-weight: 400; }
.lg-two { display: flex; flex-direction: column; gap: 0.1rem; }
.lg-two > :last-child { font-size: 0.8rem; color: var(--lg-muted); }
.lg-summary { display: flex; flex-direction: column; gap: 0.35rem; }
.lg-opts { display: flex; flex-wrap: wrap; gap: 0.25rem; }
.lg #ledger-entries thead th:nth-child(1) { width: 16%; }
.lg #ledger-entries thead th:nth-child(2) { width: 10%; }
.lg #ledger-entries thead th:nth-child(3) { width: 10%; }
.lg #ledger-entries thead th:nth-child(4) { width: 12%; }
.lg #ledger-entries thead th:nth-child(5) { width: 9%; }

.lg-pages { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 0.75rem; margin: 1rem 0 2rem; font-size: 0.9rem; color: var(--lg-muted); }
.lg-pages[hidden] { display: none; }
.lg-pages ul { display: flex; flex-wrap: wrap; gap: 0.35rem; margin: 0; padding: 0; list-style: none; }
.lg-pages button {
  min-width: 2.75rem; min-height: 2.5rem; border-radius: 8px; color: var(--lg-text);
  background: transparent; border: 1px solid var(--lg-line-strong);
}
.lg-pages button[aria-current="page"] { background: var(--lg-pressed); color: var(--lg-accent-text); border-color: var(--lg-accent); font-weight: 600; }
.lg-pages button:disabled { color: var(--lg-muted); opacity: 0.6; cursor: default; }

/* Narrow screens: each row is a card. */
@media (max-width: 760px) {
  .lg-wrap { border: 0; }
  .lg-table, .lg-table thead, .lg-table tbody, .lg-table tr { display: block; }
  .lg-table thead tr { display: flex; flex-wrap: wrap; gap: 0.35rem; margin-bottom: 0.75rem; }
  .lg-table thead th {
    position: static; display: block; width: auto !important; padding: 0;
    border: 1px solid var(--lg-line-strong);
    border-radius: 999px !important; background: transparent;
  }
  .lg-table thead th > button { margin: 0; width: auto; min-height: 2.25rem; padding: 0 0.75rem; }
  .lg-table thead th:not(:has(button)) { display: none; }
  .lg-table tbody tr {
    display: flex; flex-wrap: wrap; gap: 0.35rem 0.6rem; align-items: center;
    border: 1px solid var(--lg-line); border-radius: 10px; padding: 0.75rem; margin-bottom: 0.6rem;
  }
  .lg-table tbody tr > * { display: block; padding: 0; border: 0; min-width: 0; overflow-wrap: anywhere; }
  .lg-table tbody tr > .lg-cell-first { flex: 1 0 100%; }
  .lg-table tbody tr > .lg-cell-wide { flex: 1 0 100%; }
  .lg-table .lg-two { flex-direction: row; gap: 0.35rem; align-items: baseline; }
  .lg-table tbody tr:hover > * { background: transparent; }
}

/* -- the facts pages ------------------------------------------------------------------------- */

.lg-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; margin: 0 0 1.5rem; }
.lg-label { font-size: 0.75rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--lg-muted); margin-right: 0.25rem; }
.lg-split { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1.5rem; align-items: start; }
.lg-split.lg-has-panel { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
.lg-area h2 { font-size: 1.35rem; margin: 1.5rem 0 0.75rem; border: 0; padding: 0; }
.lg-area:first-child h2 { margin-top: 0; }
.lg-area h2 .lg-sub { font-family: "Inter", system-ui, sans-serif; font-size: 0.95rem; font-weight: 500; }
.lg-area .lg-table thead th:nth-child(1) { width: 25%; }
.lg-area .lg-table thead th:nth-child(3) { width: 19%; }
.lg-area .lg-table thead th:nth-child(4) { width: 16%; }
.lg-more { margin-top: 0.6rem; }
.lg-more button {
  background: none; border: 0; padding: 0.4rem 0; min-height: 2.5rem;
  color: var(--gd-link-color, var(--lg-accent)); font-size: 0.9rem;
}
.lg-more button:hover { text-decoration: underline; }
.lg-panel {
  position: sticky; top: calc(var(--lg-top) + 1rem); max-height: calc(100vh - var(--lg-top) - 2rem);
  overflow: auto; background: var(--lg-panel); border: 1px solid var(--lg-line);
  border-radius: 12px; padding: 1.25rem 1.4rem;
}
.lg-panel[hidden] { display: none; }
.lg-panel section { border: 0 !important; margin: 0 !important; padding: 0 !important; }
.lg-panel h2 { font-size: 1.35rem; margin: 0.25rem 0 0.75rem; }
.lg-panel-bar { display: flex; justify-content: space-between; align-items: center; gap: 1rem; font-size: 0.85rem; }
.lg-panel-bar button {
  min-width: 2.5rem; min-height: 2.5rem; border-radius: 8px; background: transparent;
  border: 1px solid var(--lg-line-strong); color: var(--lg-text);
}
@media (max-width: 1199px) { .lg-split.lg-has-panel { grid-template-columns: minmax(0, 1fr); } .lg-panel { display: none; } }

/* A fact's or bug's detail: its chips, then its fields as a two-column list. */
main .lg-meta p { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; margin: 0.25rem 0 0.9rem; }
main .lg-fields dl, main dl.lg-fields {
  display: grid; grid-template-columns: minmax(6rem, max-content) minmax(0, 1fr); gap: 0.5rem 1.25rem;
  margin: 0.75rem 0 1rem; font-size: 0.925rem;
}
main .lg-fields dt { font-weight: 400; color: var(--lg-muted); margin: 0; }
main .lg-fields dd { margin: 0; overflow-wrap: anywhere; }
main .lg-fields dd p { margin: 0 0 0.35rem; }
main .lg-fields dd p:last-child { margin-bottom: 0; }
main details.lg-prov { border-top: 1px solid var(--lg-line); padding-top: 0.6rem; margin: 0.5rem 0 1rem; }
main details.lg-prov > summary { cursor: pointer; color: var(--lg-muted); min-height: 2rem; }
@media (max-width: 760px) {
  main .lg-fields dl, main dl.lg-fields { grid-template-columns: minmax(0, 1fr); gap: 0.15rem; }
  main .lg-fields dd { margin-bottom: 0.5rem; }
}

/* -- coverage ------------------------------------------------------------------------------- */

.lg-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr)); gap: 0.75rem; margin: 0 0 1.5rem; padding: 0; list-style: none; }
.lg-card {
  background: var(--lg-head); border: 1px solid var(--lg-line); border-radius: 12px; padding: 1rem 1.1rem;
  display: flex; flex-direction: column; gap: 0.6rem;
}
.lg-card-head { display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; }
.lg-card-head b { font-family: "Space Grotesk", "Inter", sans-serif; font-size: 1.2rem; }
.lg-card .lg-bar { height: 8px; }
.lg-card-count { font-size: 0.875rem; color: var(--lg-muted); }
.lg-card-count b { color: var(--lg-text); }
.lg-cov-legend { display: flex; flex-wrap: wrap; gap: 0.5rem 1rem; font-size: 0.85rem; color: var(--lg-muted); margin: 0 0 1rem; padding: 0; list-style: none; }
.lg-cov-legend li { display: inline-flex; gap: 0.4rem; align-items: center; }
.lg-areatabs { display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0 0 1rem; }
.lg-areatabs[hidden] { display: none; }
.lg-cov h2 { font-size: 1.35rem; margin: 1.75rem 0 0.75rem; }
.lg-cov h2 .lg-sub { font-family: "Inter", system-ui, sans-serif; font-size: 0.95rem; font-weight: 500; }
.lg-cov .lg-table thead th:nth-child(1) { width: 15%; }
.lg-cov .lg-table thead th:nth-child(2) { width: 29%; }
.lg-cov tbody th code { font-size: 0.8rem !important; color: var(--lg-text); background: none; padding: 0; overflow-wrap: anywhere; }
.lg-cov details summary { cursor: pointer; display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; min-height: 2rem; }
.lg-cov details summary .lg-sub { font-size: 0.8rem; }
.lg-cov details p { margin: 0.35rem 0 0; font-size: 0.78rem; }
.lg-cov details ul { list-style: none; margin: 0.4rem 0 0; padding: 0; font-size: 0.78rem; line-height: 1.6; }
.lg-cov details a { font-family: "JetBrains Mono", ui-monospace, monospace; overflow-wrap: anywhere; }
.lg-cov .lg-cell-head { display: none; }
@media (max-width: 760px) {
  .lg-cov .lg-cell-head { display: inline; font-size: 0.8rem; color: var(--lg-muted); margin-right: 0.35rem; }
  .lg-cov tbody tr > td.lg-cell { flex: 1 0 45%; }
}
</style>

[All entries](index.md)[Upstream bugs](upstream-bugs.md)[Spec gaps](spec-gaps.md)[DuckDB facts](duckdb-facts.md)[Polars facts](polars-facts.md)[Spark facts](spark-facts.md)[Other engines](other-facts.md)[Coverage](coverage.md)[Realizability](realizability.md)

Behaviour Substrait's extension YAMLs leave unspecified, though Substrait could express it with an option, an option's value or a default, where engines differ ([core-semantics.md](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md)).


# Substrait


## ST-1: `shift_left` and `shift_right` (`functions_arithmetic.yaml`) do not say what a shift count below 0 or at …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`shift_left` and `shift_right` (`functions_arithmetic.yaml`) do not say what a shift count below 0 or at least the base's width gives, nor whether `shift_left` may shift bits out. They have no option for it. A negative base is allowed by the test cases (`shift_left(-3::i64, 1::i32) = -6::i64`).

Reproduction:

- `shift_left(1::i64, 64)`, `shift_right(-5::i64, 64)`, `shift_left(-1::i64, 1)`, `shift_left(2^62::i64, 2)`: the YAML's descriptions define none of them.
- DuckDB 2.0: `1 << 64` raises, `-1 << 1` raises, `(2^62) << 2` raises (a bit shifted out), `-5 >> 64` is `0`.

How sverify handles it:

- The core allows each engine's recorded behaviour (raise, `0`, drop the bits) as the option `shift_range` (docs/core-semantics.md, D3). The reference drops the bits shifted out and raises for a count outside `[0, 63]`; DuckDB's written plan guards both shifts.
- Could be expressed as: An option such as `on_shift_overflow: [ERROR, ZERO, WRAP]` for the count, and the existing `overflow` for bits shifted out of `shift_left`.

Status: Still open on main (b1fb698a3e4e, = v0.110.0): [`functions_arithmetic.yaml` L982-L1046](https://github.com/substrait-io/substrait/blob/b1fb698a3e4e/extensions/functions_arithmetic.yaml#L982-L1046) define the shifts by description only, with no option and nothing on a count outside `[0, width)` or bits shifted out of `shift_left`. The test cases allow a negative base (`shift_left.test` L9-L12: `shift_left(-3::i64, 1::i32) = -6::i64`). No existing issue; the shifts came in [\#799](https://github.com/substrait-io/substrait/pull/799); options in general: [\#254](https://github.com/substrait-io/substrait/issues/254). Drafted for \#1093 as a new issue.

See: facts [duckdb-R15-shift-left](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-shift-left), [duckdb-R15-shift-right](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-shift-right), [polars-int-shift](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-int-shift); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/pull/799>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml shift\_\* and tests/cases/arithmetic/shift\_\*.test on main; the gap is there, except a negative base, which the test cases allow
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_arithmetic.yaml shift\_\* and tests/cases/arithmetic/shift\_\*.test; the gap is there. Drafted as a new issue linking \#799 (substrait-proposals.md)


## ST-2: `atan2` takes `on_domain_error: [NAN, ERROR]`, but the YAML does not say what its domain is, so whether …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`atan2` takes `on_domain_error: [NAN, ERROR]`, but the YAML does not say what its domain is, so whether `atan2(0, 0)` is a domain error is open. IEEE 754 and C's `atan2` give `±0` (or `±π`) there.

Reproduction:

- `atan2(0.0::fp64, 0.0::fp64)` with `on_domain_error: ERROR`: raise, or `0`?
- DuckDB 2.0: `atan2(0, 0)` is `0` under every setting.

How sverify handles it:

- The reference raises (`Issue.domain`); the core allows `0` as well. DuckDB's written plan raises at `(0, 0)`.
- Could be expressed as: State the domain of `atan2` in its description (all pairs, following IEEE 754, or all but `(0, 0)`).

Status: Narrower than first recorded, on main (b1fb698a3e4e, = v0.110.0): [`functions_arithmetic.yaml` L701-L725](https://github.com/substrait-io/substrait/blob/b1fb698a3e4e/extensions/functions_arithmetic.yaml#L701-L725) gives `atan2` `on_domain_error: [NAN, ERROR]` without saying what its domain is, and [`atan2.test` L5](https://github.com/substrait-io/substrait/blob/b1fb698a3e4e/tests/cases/arithmetic/atan2.test#L5) has `atan2(0.0::fp32, 0.0::fp32) = 0.0::fp32` with no option (since \#738, 2024), so `(0, 0)` gives 0 by default and only whether `on_domain_error: ERROR` raises there is open. The description ("x/y pairs") does not say which argument is the numerator; the test cases make it the first. No existing issue; options undocumented in general: [\#254](https://github.com/substrait-io/substrait/issues/254). Drafted for \#1093 as a new issue.

See: facts [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-atan2), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-atan2); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/254>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml atan2 and tests/cases/arithmetic/atan2.test on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_arithmetic.yaml atan2 and tests/cases/arithmetic/atan2.test; atan2.test L5 has a (0, 0) case with no option, which the earlier entries missed; the domain and the argument order are open. Drafted as a new issue (substrait-proposals.md)


## ST-3: `corr` says what no input gives (null); `variance` and `std_dev` say nothing about it, though they return …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`corr` says what no input gives (null); `variance` and `std_dev` say nothing about it, though they return nullable types. None of them says anything about the degenerate cases: `corr` of one pair or of a side whose values are all equal, and any of them over a group with `±inf` or NaN. Engines give NULL or NaN there.

Reproduction:

- `corr(x, y)` over `(1, 2)` alone, or over `(1, 1), (1, 2)`.
- DuckDB 2.0 and Polars 2.1: NaN for both; Spark 4.3: NULL for both. DuckDB: `var_samp` over `[inf, 1]` is NaN.

How sverify handles it:

- The core allows NULL, NaN or a raise (`stat_degenerate`); the reference gives NULL for `corr`, as the SQL standard does, and raises for an infinite value. `semantics="duckdb"` gives NaN.
- Could be expressed as: An option, such as `on_degenerate: [NULL, NAN]` and the existing `on_domain_error` for non-finite input, or a sentence in each description.

Status: Still open on main (a4d8e00342d0): [`functions_arithmetic.yaml` L1492-L1516](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L1492-L1516) says only that `corr` of no input is null, and [`functions_arithmetic.yaml` L1394-L1491](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L1394-L1491) (`std_dev`, `variance`) say nothing beyond their names; no option or sentence covers one pair, a constant side, or `±inf`/NaN input. No existing issue.

See: facts [duckdb-corr](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-corr), [spark-corr](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/spark-facts.md#spark-corr), [polars-corr](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-corr), [duckdb-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-nonfinite-aggregates), [duckdb-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-var-stddev), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-nonfinite-aggregates); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml corr, std_dev, variance on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_arithmetic.yaml corr, variance and std_dev; the gap is there, no existing issue. Drafted as a new issue (substrait-proposals.md)


## ST-4: `fp32` and `fp64` have IEEE 754's range and precision (`type_classes.md`), and [equal](../reference/types.Lenses.md#sverify.types.Lenses.equal) is `x == y`, but …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`fp32` and `fp64` have IEEE 754's range and precision (`type_classes.md`), and [equal](../reference/types.Lenses.md#sverify.types.Lenses.equal) is `x == y`, but nothing says how NaN and `-0.0` compare, group, sort or deduplicate. `index_in` alone has an option for it (`nan_equality`). Sorting follows the type's "quality function", which is not defined for NaN or `-0.0`.

Reproduction:

- `GROUP BY x`, `DISTINCT`, a join on `x`, `ORDER BY x` and `equal(x, x)` with `x` in `{NaN, -0.0, 0.0}`.
- DuckDB 2.0: one NaN, equal to itself and above `+inf`; `-0.0` sorts before `0.0`; `signbit` sees a NaN's sign.

How sverify handles it:

- The core leaves `nan_equality`, `nan_order`, `zero_sign` and `nan_kind` open; the reference has one NaN, equal to itself and greatest, and one zero (#89).
- Could be expressed as: Extend `nan_equality` to [equal](../reference/types.Lenses.md#sverify.types.Lenses.equal), the comparisons and the relations that compare keys, and add an option or a stated rule for NaN's place in a sort and for `-0.0`.

Status: Still open on main (a4d8e00342d0): [`type_classes.md` L20-L21](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/types/type_classes.md#L20-L21) gives `fp32`/`fp64` IEEE 754's range and precision, [`functions_comparison.yaml` L23-L27](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_comparison.yaml#L23-L27) defines [equal](../reference/types.Lenses.md#sverify.types.Lenses.equal) as `x == y`, only `index_in` has `nan_equality` ([`functions_set.yaml` L8-L28](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_set.yaml#L8-L28)), and the sort's "quality function" ([`basics.md` L64-L71](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/relations/basics.md#L64-L71)) is defined nowhere. No existing issue; the open draft [\#1322](https://github.com/substrait-io/substrait/pull/1322) leaves NaN in RANGE frames implementation-defined.

See: facts [duckdb-R14](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R14), [duckdb-signbit](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-signbit), [duckdb-arg-min-nulls](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-arg-min-nulls), [duckdb-quantile-disc](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-quantile-disc), [polars-zero-sign-streaming](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-zero-sign-streaming), [polars-nan-sign](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-nan-sign), [polars-nan-equality](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-nan-equality), [polars-nan-order](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-nan-order), [polars-min-max-nan](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-min-max-nan), [polars-zero-order](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-zero-order), [duckdb-nan-equality](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-nan-equality); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/pull/1322>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: type_classes.md, functions_comparison.yaml, functions_set.yaml, relations/basics.md on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: type_classes.md, functions_comparison.yaml equal, functions_set.yaml index_in, relations/basics.md sort directions; the gap is there; \#1322 is still a draft on RANGE frames. Drafted as a new issue linking \#1322 (substrait-proposals.md)


## ST-5: `add`, `subtract` and `multiply` on `fp32`/`fp64` have only `rounding`


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`add`, `subtract` and `multiply` on `fp32`/`fp64` have only `rounding`. `inf - inf`, `inf + (-inf)` and `0 * inf` have no IEEE value, and the YAML neither says they give NaN nor offers `on_domain_error`, as `divide` and `sqrt` do.

Reproduction:

- `subtract(inf::fp64, inf::fp64)`, `multiply(0.0::fp64, inf::fp64)`.
- DuckDB 2.0: NaN under every setting.

How sverify handles it:

- The core allows NaN or a raise (`nan_creation`); the reference raises (#257), and DuckDB's written plan guards these cases.
- Could be expressed as: `on_domain_error: [NAN, NULL, ERROR]` on the floating-point `add`, `subtract`, `multiply` and `sum`, as `divide` has.

Status: Still open on main (a4d8e00342d0): the fp impls of `add`, `subtract` and `multiply` ([`functions_arithmetic.yaml` L45-L62](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L45-L62), [`functions_arithmetic.yaml` L103-L120](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L103-L120), [`functions_arithmetic.yaml` L161-L178](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L161-L178)) take `rounding` only, while `divide` ([`functions_arithmetic.yaml` L180-L187](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L180-L187)) has `on_domain_error`; nothing says `inf - inf` or `0 * inf` gives NaN. Closest issue [\#1275](https://github.com/substrait-io/substrait/issues/1275) (IEEE divide); see also [\#996](https://github.com/substrait-io/substrait/issues/996) (options inconsistent across functions). Proposal drafted, not posted (the maintainer is discussing it with the Substrait community first): [substrait-proposals.md](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/substrait-proposals.md#st-5-infinities-with-no-ieee-number).

See: facts [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-double-arith), [duckdb-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-nonfinite-aggregates), [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-double-arith), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-nonfinite-aggregates); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1275>, <https://github.com/substrait-io/substrait/issues/996>, <https://github.com/substrait-io/substrait/issues/254>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml fp add/subtract/multiply/divide and their test cases on main; the gap is there
- Checked 2026-11-22 against substrait main@c7b8e0383eab, substrait-extensions v0.109.0: functions_arithmetic.yaml on main (= v0.109.0): fp add/subtract/multiply take rounding only, divide takes on_domain_error \[NAN, NULL, ERROR\]; no test case for inf - inf or 0 \* inf; proposal drafted as a new issue (#1093)


## ST-6: The cast expression (`specialized_record_expressions.md`, `Cast` in `algebra.proto`) does not say how a …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


The cast expression (`specialized_record_expressions.md`, `Cast` in `algebra.proto`) does not say how a cast from `fp32`/`fp64` or a decimal to an integer rounds, and `FAILURE_BEHAVIOR_UNSPECIFIED` is not described.

Reproduction:

- `CAST(0.55::fp64 AS i32)` and `CAST(-0.55::fp64 AS i64)`: `0`, or `1` and `-1`?
- DuckDB 2.0: rounds half away from zero (`1`, `-1`); DataFusion truncates (`0`, `0`).

How sverify handles it:

- The core leaves [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) open and reads an unspecified failure behaviour as either; the reference truncates toward zero (#209) and throws. DuckDB's written plan casts `trunc(x)`.
- Could be expressed as: A rounding field on the cast (the `rounding` option's values), and a sentence on what `FAILURE_BEHAVIOR_UNSPECIFIED` means.

Status: Still open on main (a4d8e00342d0): [`specialized_record_expressions.md` L14-L17](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/expressions/specialized_record_expressions.md#L14-L17) describes the cast's failure behaviour and nothing on how fp or decimal to integer rounds; [`algebra.proto` L1502-L1512](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/proto/substrait/algebra.proto#L1502-L1512) leaves `FAILURE_BEHAVIOR_UNSPECIFIED` undescribed. No existing issue on rounding; [\#1069](https://github.com/substrait-io/substrait/issues/1069) (semantically meaningful `*_UNSPECIFIED`) does not list the cast.

See: facts [duckdb-R9](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R9), [duckdb-R8](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R8), [polars-cast-double-to-int](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-cast-double-to-int); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1069>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: specialized_record_expressions.md and algebra.proto Cast on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: specialized_record_expressions.md Cast and algebra.proto Cast.FailureBehavior (now L1519-L1528); the gap is there; \#1069 still open with no comments. Drafted as a new issue on the rounding and a comment on \#1069 (substrait-proposals.md)


## ST-7: A sort field's direction is required (`relations/basics.md`), and the directions it lists are the four of …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


A sort field's direction is required (`relations/basics.md`), and the directions it lists are the four of NULL placement, a custom function and clustered. `SORT_DIRECTION_UNSPECIFIED`, the enum's default value, is not described: an error, or a direction the consumer picks?

Reproduction:

- A `SortRel` whose field has `direction: SORT_DIRECTION_UNSPECIFIED` over a column with NULLs.

How sverify handles it:

- The core reads it as ascending with the NULL placement left open (docs/core-semantics.md, D6); the reference and each engine fix one (the reference and DuckDB: NULLs last, D8). The parser reads it in a `SortRel` (frontend/Sverify/Frontend/Parse.lean, `parseSortKey`; \#444 step 1c) and refuses it in a window's or a measure's order.
- Could be expressed as: Say whether `SORT_DIRECTION_UNSPECIFIED` is invalid or means a consumer-chosen direction and NULL placement.

Status: Still open on main (a4d8e00342d0): [`basics.md` L58-L73](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/relations/basics.md#L58-L73) requires a direction and lists none for `SORT_DIRECTION_UNSPECIFIED` ([`algebra.proto` L1842-L1857](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/proto/substrait/algebra.proto#L1842-L1857)). Existing issue: [\#213](https://github.com/substrait-io/substrait/issues/213) asks exactly this (question 5, 2022; comments lean to "reject the plan"), unresolved; [\#1069](https://github.com/substrait-io/substrait/issues/1069) covers `*_UNSPECIFIED` defaults but does not list `SortDirection`. Proposal drafted, not posted (the maintainer is discussing it with the Substrait community first): [substrait-proposals.md](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/substrait-proposals.md#st-7-the-unspecified-sort-direction).

See: facts [duckdb-F2](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-F2), [polars-null-order](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-null-order); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/213>, <https://github.com/substrait-io/substrait/issues/1069>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md), [`frontend/Sverify/Frontend/Parse.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/frontend/Sverify/Frontend/Parse.lean).

Found by the design pass of the loose core (#444), docs/core-semantics.md.

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the extension YAMLs and site/docs on main; the gap is there
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: relations/basics.md orderedness and algebra.proto SortField on main; the gap is there
- Checked 2026-11-22 against substrait main@c7b8e0383eab, substrait-extensions v0.109.0: relations/basics.md L52-L73 and algebra.proto SortDirection L1893-L1900 on main (= v0.109.0): unchanged, the gap is there; proposal drafted as a comment on \#213 (#1093)


## ST-8: `functions_arithmetic_decimal.yaml` gives each function's result type, and nothing about how a result with …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`functions_arithmetic_decimal.yaml` gives each function's result type, and nothing about how a result with more digits than the result's scale is rounded: always for `divide`, and for `add`, `subtract`, `multiply` when the precision passes 38 and the scale is borrowed. Casts between decimal scales (`specialized_record_expressions.md`) leave it open too. A cast of a double to a decimal leaves open both which value is rounded and how: DuckDB and Polars round the double product `x · 10^s`, Spark the double's shortest decimal text (`1.005` to `DECIMAL(3,2)` is 1.00 on DuckDB and Polars, 1.01 on Spark). Engines round half to even (Polars) or half away from zero (DuckDB, Spark).

Reproduction:

- `multiply(DECIMAL<10,2> 0.05, DECIMAL<10,1> 0.5)` at a result scale of 2 (an engine's own result type, or a cast to `DECIMAL<10,2>`): Polars 2.1.0 gives 0.02, half away from zero gives 0.03. `divide(DECIMAL<10,2> 1.00, DECIMAL<10,0> 8)` at scale 2: 0.12 or 0.13.

How sverify handles it:

- The core's `decimal_rescale` option allows `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` and `TRUNCATE` (docs/core-semantics.md); the reference rounds half away from zero. Decimal division is refused in every profile until \#27.
- Could be expressed as: a `rounding` option on the decimal functions and casts, with the values of `round`'s.

Status: Still open on main (a4d8e00342d0): [`functions_arithmetic_decimal.yaml` L49-L87](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic_decimal.yaml#L49-L87) (and `add`/`subtract` L8-L47) give result types and `overflow` only, with no rounding. Existing issue: [\#1224](https://github.com/substrait-io/substrait/issues/1224) asks exactly this for the precision-38 borrow; divide's always-inexact result and casts between scales are not in it. Related: [\#1318](https://github.com/substrait-io/substrait/issues/1318) (decimal handling, vbarua), [\#1223](https://github.com/substrait-io/substrait/pull/1223), [\#1274](https://github.com/substrait-io/substrait/pull/1274). Proposal drafted, not posted (the maintainer is discussing it with the Substrait community first): [substrait-proposals.md](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/substrait-proposals.md#st-8-decimal-rounding).

See: facts [polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-decimal-arith), [duckdb-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-decimal-arith), [polars-decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-decimal-casts), [spark-double-to-decimal](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/spark-facts.md#spark-double-to-decimal); issues [\#27](https://github.com/AlexanderNenninger/sverify/issues/27), [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1224>, <https://github.com/substrait-io/substrait/issues/1318>, <https://github.com/substrait-io/substrait/pull/1223>, <https://github.com/substrait-io/substrait/pull/1274>, <https://github.com/substrait-io/substrait/pull/1213>, <https://github.com/substrait-io/substrait/issues/1216>; files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md), [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/engines/polars/probes/probes.json).

Found by the Polars characterization (sverify_dev.probe_polars, engines/polars/probes/probes.json).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: functions_arithmetic_decimal.yaml on main: result types only, no rounding and no options
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic_decimal.yaml and the cast docs on main; the gap is there
- Checked 2026-11-22 against substrait main@c7b8e0383eab, substrait-extensions v0.109.0: functions_arithmetic_decimal.yaml L8-L87 on main (= v0.109.0): result types and overflow only, no decimal add/subtract/multiply/divide test cases; proposal drafted as a comment on \#1224 (#1093)


## ST-9: The `fp32` and `fp64` implementations of `add`, `subtract`, `multiply`, `divide`, `power`, `exp` and the …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 spec gap


The `fp32` and `fp64` implementations of `add`, `subtract`, `multiply`, `divide`, `power`, `exp` and the other elementary functions have no option for a result too large for the type: only `rounding` (and `on_domain_error`, `on_division_by_zero` where they apply). The test cases expect IEEE 754's `±inf` with the default options (`multiply.test`, since substrait#738), but nothing lets a plan ask for an error instead. `sum` and `avg` of `fp64` take `overflow: SILENT | SATURATE | ERROR`, which the YAML defines for integers only.

Reproduction:

- `multiply(fp64 1e308, fp64 10)`, `exp(fp64 1000)`, `power(fp64 10, fp64 400)`, and `sum` of `1e308` and `1e308`.
- DuckDB 2.0 gives `inf` for all of them (fact duckdb-double-overflow); Polars gives `inf` (fact polars-double-arith); sverify's reference raises (#575).

How sverify handles it:

- The reference raises when an operation on finite doubles gives `±inf` (`Issue.infinite`): an inferred precondition the written plan checks on the data, as for a `SUM` that leaves 64 bits. The core allows both behaviours.
- Could be expressed as: an `overflow` option on the floating-point implementations, with `IEEE` (`±inf`) and [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), and the meaning of `sum`'s existing `overflow` values stated for `fp32` and `fp64` (`SATURATE` to the largest finite value).

Status: Narrower than recorded, still open on main (a4d8e00342d0): the test cases expect IEEE `±inf` on overflow with the default options (`multiply.test` L19-L21, likewise `add`, `subtract`, `divide`, `sum`, `exp`, since [\#738](https://github.com/substrait-io/substrait/pull/738)), but no fp implementation offers raising instead ([`functions_arithmetic.yaml` L45-L62](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L45-L62), [`functions_arithmetic.yaml` L401-L412](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L401-L412), [`functions_arithmetic.yaml` L445-L468](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L445-L468)), and `sum`'s `overflow` values ([`functions_arithmetic.yaml` L1092-L1111](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L1092-L1111)) are undefined for floats. No existing issue; [\#254](https://github.com/substrait-io/substrait/issues/254) (options undocumented). Proposal drafted, not posted (the maintainer is discussing it with the Substrait community first): [substrait-proposals.md](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/substrait-proposals.md#st-9-floating-point-overflow).

See: facts [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-double-overflow), [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-double-arith); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444), [\#575](https://github.com/AlexanderNenninger/sverify/issues/575); upstream <https://github.com/substrait-io/substrait/issues/254>, <https://github.com/substrait-io/substrait/issues/996>; files [`analysis/Sverify/Analysis/Safety.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/Safety.lean), [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md), [`docs/portable-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/portable-semantics.md).

Found by the terminology of the loose core (#574), docs/core-semantics.md.

- Checked 2026-11-04 against substrait-extensions 0.106.0: functions_arithmetic.yaml: the fp implementations of add, subtract, multiply, divide, power and exp have `rounding` only; sum and avg of fp64 have `overflow`
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml fp impls and tests/cases/arithmetic/{add,subtract,multiply,divide,sum,exp}.test on main; the tests answer the default (±inf), the ERROR option and sum's overflow on floats are open
- Checked 2026-11-22 against substrait main@c7b8e0383eab, substrait-extensions v0.109.0: functions_arithmetic.yaml and tests/cases/arithmetic on main (= v0.109.0): fp impls have no overflow option, tests expect +/-inf by default, sum's fp overflow values undefined for floats; proposal drafted as a new issue (#1093)


## ST-10: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) with `char_set: UTF8` say the implementation "should follow the utf8_unicode_ci …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


[upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) with `char_set: UTF8` say the implementation "should follow the utf8_unicode_ci collations" of the Unicode Collation Algorithm (UTR \#10), which is a collation, not a case mapping. Nothing says whether the mapping is Unicode's simple one (one code point to one, the length kept) or the full one of SpecialCasing.txt (`ß` to `SS`, `ﬁ` to `FI`, `İ` to `i̇`, a final sigma). Engines differ: DuckDB maps code point by code point, Rust's `str::to_uppercase` (Polars, DataFusion) maps in full. The `varchar<L1>` and `fixedchar<L1>` signatures return the input's length, which a full mapping can exceed.

Reproduction:

- `upper('ß')`: DuckDB 2.0.0 gives `ẞ` (U+1E9E), Polars 2.1.0 gives `SS`. `lower('ΣΑΣ')`: DuckDB `σασ`, Polars `σας`. `upper('ﬁ')`: DuckDB `ﬁ`, Polars `FI`. `lower('İ')`: DuckDB `i` (one character), Polars `i̇` (two).

How sverify handles it:

- The reference maps a character as DuckDB, Polars and Spark all map it and raises on one they map differently (`Issue.caseDiffers` under the option `case_mapping`, D51, which replaced D43's raise on every non-ASCII character).
- Could be expressed as: a `case_mapping` option (`SIMPLE`, `FULL`) beside `char_set`, or `UTF8` defined as one of the two, with the length rule for the `varchar<L1>` and `fixedchar<L1>` signatures.

Status: Still open on main (a4d8e00342d0): [`functions_string.yaml` L985-L1037](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_string.yaml#L985-L1037) point [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)/[upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) at the utf8_unicode_ci collation and return `varchar<L1>` for `varchar<L1>`, with nothing on simple or full case mapping; the test cases are ASCII only. No existing issue.

See: facts [duckdb-case-mapping](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-case-mapping), [polars-case](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-case); issues [\#70](https://github.com/AlexanderNenninger/sverify/issues/70), [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); files [`python/src/sverify/sql/core/strings.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/sql/core/strings.py), [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/engines/duckdb/replay/probes.json).

Found by the DuckDB characterization (sverify_dev.probe observations, engines/duckdb/replay/probes.json).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: functions_string.yaml on main: upper, lower with char_set \[UTF8, ASCII_ONLY\] and the utf8_unicode_ci sentence, nothing on simple or full mappings
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_string.yaml lower/upper and their test cases on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_string.yaml lower and upper (L984-L1037), tests/cases/string/upper.test and lower.test, which set an undefined full_unicode option (#1354); the gap is there. Drafted as a new issue proposing case_mapping: \[SIMPLE, FULL\] (substrait-proposals.md)


## ST-11: `power` of `i64` (`functions_arithmetic.yaml`) returns `i64` and takes only `overflow`


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 spec gap


`power` of `i64` (`functions_arithmetic.yaml`) returns `i64` and takes only `overflow`. Nothing says what a negative exponent gives, whose result is not an integer: `power(2, -1)` could be `0` (truncated), an error, or a domain error, and the integer implementation has no `on_domain_error`.

Reproduction:

- `power(2::i64, -1::i64)` and `power(-2::i64, -3::i64)`: the YAML's description, "Take the power with x as the base and y as exponent", defines neither.
- Polars 2.1: a negative integer exponent raises (`InvalidOperationError`, fact polars-int-arith); sverify's reference raises (`Issue.negExponent`).

How sverify handles it:

- The reference raises on a negative exponent (`Issue.negExponent`, `analysis/Sverify/Analysis/Safety.lean`), an inferred precondition. The core allows raising anywhere (D2), so no option of the catalogue names it; `Profile.substrait` accepts any `on_domain_error` preference for integer `power`, which the YAML does not give it.
- Could be expressed as: `on_domain_error: [NULL, ERROR]` on the integer implementations of `power`, as integer `divide` has, with a negative exponent as its domain error, or a sentence in the description.

Status: Still open on main (a4d8e00342d0): [`functions_arithmetic.yaml` L389-L412](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_arithmetic.yaml#L389-L412) gives `power(i64, i64) -> i64` with `overflow` only and nothing on a negative exponent; `power.test` has positive integer exponents only. No existing issue; [\#1001](https://github.com/substrait-io/substrait/pull/1001) (closed) proposed `fp64` results and was declined to keep `int, int -> int`.

See: facts [polars-int-arith](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-int-arith); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/pull/1001>; files [`engines/substrait/Sverify/Substrait/Profile.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/engines/substrait/Sverify/Substrait/Profile.lean), [`analysis/Sverify/Analysis/Safety.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/Safety.lean).

Found by writing Profile.substrait (#444 step 2), engines/substrait/Sverify/Substrait/Profile.lean.

- Checked 2026-11-04 against substrait-extensions 0.106.0: functions_arithmetic.yaml: power(i64, i64) has `overflow` only; the fp implementations have no options
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: functions_arithmetic.yaml power and tests/cases/arithmetic/power.test on main; the gap is there
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_arithmetic.yaml power and tests/cases/arithmetic/power.test; the gap is there. Drafted as a new issue linking \#1001 (substrait-proposals.md)


## ST-12: `IfThen` and `Switch` short-circuit and `coalesce` stops at the first non-null argument, so the spec makes …


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`IfThen` and `Switch` short-circuit and `coalesce` stops at the first non-null argument, so the spec makes those lazy. It does not say whether `and` and `or` evaluate an operand that does not decide the result (it gives Kleene truth tables only), or whether a filter or join condition may be evaluated on rows that a relation below it removes. Both decide whether a function that raises (an integer division by zero, a failing cast, an overflow) raises for a plan. DuckDB's `AND`/`OR` are lazy as conditions and eager as values; Polars's `&` and `|` evaluate every operand (#604). Polars's eager `when/then/otherwise` (under `group_by().agg` and `over()`) and `coalesce` depart from the spec's lazy `IfThen` and `coalesce`.

Reproduction:

- `and(x <> 0, 10 / x > 1)` over `x = 0` with `on_division_by_zero: ERROR`, as a projected value: DuckDB 2.0.0's `SELECT (x <> 0) AND (10 // x > 1)` raises at `x = 0`, and Polars 2.1.0's `(pl.col('x') != 0) & (10 // pl.col('x') > 1)` with a strict cast in place of the division raises too; a reference that evaluates `and` lazily returns `false` (#604).

How sverify handles it:

- sverify's guards look for raises on the rows of `Rel.loose`, the plan without the filters an engine may reorder (`Rel.HasIssue`, `analysis/Sverify/Analysis/Guards.lean`), so a filter pushed below a join is covered; whether a raise inside an `IfThen` branch counts on rows its condition excludes is for the round-2 source check. The `execution` area's `evaluation_order` item records what each engine does (duckdb-exec-short-circuit, duckdb-exec-filter-pushdown, polars-exec-when-eager, polars-exec-predicate-pushdown).
- Could be expressed as: a statement in the expression semantics that a function's raise counts only on rows where its value is needed (lazy `IfThen`, `coalesce`, `and`, `or`), and that a filter is evaluated only on the rows of its input; or an option on those functions (`evaluation: LAZY | EAGER`) for producers to ask for.

Status: Partly specified on main (a4d8e00342d0): `IfThen` and `Switch` short-circuit, so a branch not taken cannot raise ([`specialized_record_expressions.md` L30-L53](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/expressions/specialized_record_expressions.md#L30-L53)), and `coalesce` does not evaluate the arguments after the first non-null ([`functions_comparison.yaml` L262-L267](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_comparison.yaml#L262-L267)). Still open: `and`/`or` give Kleene truth tables only ([`functions_boolean.yaml` L8-L66](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/extensions/functions_boolean.yaml#L8-L66)), and nothing says whether a filter or join condition may be evaluated on rows a relation below removes ([`logical_relations.md` L124-L142](https://github.com/substrait-io/substrait/blob/a4d8e00342d0/site/docs/relations/logical_relations.md#L124-L142)). No existing issue.

See: facts [duckdb-exec-short-circuit](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-short-circuit), [duckdb-exec-filter-pushdown](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-filter-pushdown), [polars-exec-when-eager](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-exec-when-eager), [polars-exec-predicate-pushdown](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-exec-predicate-pushdown); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444), [\#604](https://github.com/AlexanderNenninger/sverify/issues/604); files [`engines/areas.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/engines/areas.json), [`analysis/Sverify/Analysis/Guards.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/Guards.lean).

Found by the characterization pipeline, round 1 (execution area).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: Not checked against the spec text yet; to confirm in round 2 (expressions/conditionals, functions_boolean.yaml).
- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions v0.108.0: specialized_record_expressions.md (IfThen, Switch), functions_comparison.yaml (coalesce), functions_boolean.yaml, relations/logical_relations.md (Filter, Join) on main; IfThen/Switch/coalesce are specified lazy, and/or and relation evaluation order are open
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: specialized_record_expressions.md IfThen and Switch, functions_comparison.yaml coalesce, functions_boolean.yaml and/or, logical_relations.md; the gap is there, as recorded. Drafted as a new issue (substrait-proposals.md)


## ST-16: `on_log_zero` lists `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) and `MINUS_INFINITY`


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 to main@a4d8e00342d0 spec gap


`on_log_zero` lists `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) and `MINUS_INFINITY`. Spark (and Hive before it) returns NULL for the logarithm of zero, as it does for a negative argument, which `on_domain_error: NULL` covers. Substrait cannot express Spark's `ln(0)`.

Reproduction:

- `ln(0.0::fp64)` on Spark 4.3.0: NULL, under ANSI and without it (probe double-math-domain).
- DuckDB 2.0 and Polars 2.1.0: `-inf` (duckdb-R15-math-domain, polars-math-domain).

How sverify handles it:

- The reference raises (`on_log_zero: ERROR`); Spark's profile states Spark's NULL at `x ≤ 0`, `-0.0` included (`FMath.sparkNull`); a plan verified under the reference raises before it reaches one.
- Could be expressed as: add `NULL` to `on_log_zero`'s values, as `on_domain_error` has it.

Status: Open on main (ecb826b53abd, 2026-11-05): `functions_logarithmic.yaml` gives `ln`, `log10`, `log2`, `logb` and `log1p` `on_log_zero: [NAN, ERROR, MINUS_INFINITY]`, while their `on_domain_error` lists `NULL`. No existing issue or PR (searched `on_log_zero`, "log of zero null"). On main b1fb698a3e4e (= v0.110.0) still open; `ln.test` L17 expects `null` under `on_log_zero: NAN`, which [\#1354](https://github.com/substrait-io/substrait/issues/1354) (ST-15) reports. Drafted for \#1093 as a new issue.

See: facts [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/spark-facts.md#spark-math-domain), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-math-domain), [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-math-domain); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738), [\#215](https://github.com/AlexanderNenninger/sverify/issues/215); files [`docs/core-semantics.md`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/core-semantics.md), [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/engines/spark/probes/probes.json).

Found by the Spark characterization (#738): sverify_dev.probe_spark, probe double-math-domain.

- Checked 2026-11-05 against substrait main@a4d8e00342d0: extensions/functions_logarithmic.yaml on main: on_log_zero values \[NAN, ERROR, MINUS_INFINITY\] for every logarithm
- Checked 2026-11-07 against substrait main ecb826b53abd: triage: main compared; substrait-io/substrait searched
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_logarithmic.yaml on_log_zero still \[NAN, ERROR, MINUS_INFINITY\]; tests/cases/logarithmic/ln.test L17 expects null under on_log_zero:NAN, which \#1354 reports. Drafted as a new issue proposing a NULL value (substrait-proposals.md)


## ST-17: `replace(input, substring, replacement)` does not say what an empty [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) matches


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 spec gap


`replace(input, substring, replacement)` does not say what an empty [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) matches. DuckDB returns the input unchanged (a NULL for a NULL replacement), and Polars and Rust's `str::replace` insert the replacement before every character and at the end.

Reproduction:

- `replace('ab', '', 'x')`: DuckDB 2.0.0 gives `'ab'` (fact duckdb-replace-empty-pattern); Polars gives `'xaxbx'` (fact polars-string-natives).

How sverify handles it:

- The reference's `replace(s, '', r)` is `s` (D44), as DuckDB's. The writers fold the empty pattern to `s`; Polars's insertion at every character is never run (#1508).
- Could be expressed as: one sentence in the description (an empty substring matches nowhere, or at every character boundary), or an option.

Status: Open on main (b1fb698a3e4e, = v0.110.0): [`functions_string.yaml` L854-L888](https://github.com/substrait-io/substrait/blob/b1fb698a3e4e/extensions/functions_string.yaml#L854-L888): [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) is "Replace all occurrences of the substring with the replacement string" and says nothing of an empty substring; `replace.test` has no such case. No existing issue (searched "replace empty"). Drafted for \#1093 as a new issue.

See: facts [duckdb-replace-empty-pattern](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-replace-empty-pattern), [polars-string-natives](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-string-natives); issues [\#1508](https://github.com/AlexanderNenninger/sverify/issues/1508); files [`python/src/sverify/sql_lift/strings.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/sql_lift/strings.py), [`python/src/sverify/ibis_substrait/strings.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/ibis_substrait/strings.py), [`python/src/sverify/sql/core/strings.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/sql/core/strings.py).

Found by the text semantics of the reference (#1508).

- Checked 2026-11-17 against substrait-extensions 0.106.0: functions_string.yaml: replace's description and its two impls (string and varchar) say nothing of an empty substring; the options are case_sensitivity only
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_string.yaml replace and tests/cases/string/replace.test; the gap is there, no existing issue. Drafted as a new issue (substrait-proposals.md)


## ST-18: Decimal `add` and `subtract` do not say whether each operand is brought to the result type first


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 spec gap


Decimal `add` and `subtract` do not say whether each operand is brought to the result type first. DuckDB casts both operands to it and raises on an operand that does not fit, also where the exact sum does; an engine that adds the exact values returns the sum.

Reproduction:

- `a DECIMAL(38,0) = 10^28`, `b DECIMAL(38,10) = -0.0000000001`: `a + b` raises `Conversion Error: Casting value "10000000000000000000000000000" to type DECIMAL(38,10) failed` in DuckDB 2.0.0 (fact duckdb-decimal-addsub-operand-cast); the exact sum, 9999999999999999999999999999.9999999999, has 38 digits.

How sverify handles it:

- The reference's decimal `+` and `-` check each operand that can exceed 38 digits at the result's scale, and raise as DuckDB does (D56); the inferred precondition is `|a| < 10^(38 - s)`.
- Could be expressed as: one sentence in the description (operands are cast to the result type first, or the sum is exact and only the result is checked).

Status: Open on main (b1fb698a3e4e, = v0.110.0): [`functions_arithmetic_decimal.yaml` L7-L47](https://github.com/substrait-io/substrait/blob/b1fb698a3e4e/extensions/functions_arithmetic_decimal.yaml#L7-L47): `add` and `subtract` give the result type, which borrows scale past precision 38, and say nothing of how the operands reach it; there is no decimal `add.test`. Related: [\#1224](https://github.com/substrait-io/substrait/issues/1224), the borrow's rounding (ST-8). Drafted for \#1093 as a comment there.

See: facts [duckdb-decimal-addsub-operand-cast](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-decimal-addsub-operand-cast); issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484); upstream <https://github.com/substrait-io/substrait/issues/1224>; files [`frontend/Sverify/Frontend/Parse.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/frontend/Sverify/Frontend/Parse.lean), [`python/tests/test_decimal_operand_cast.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_decimal_operand_cast.py).

Found by the DuckDB coercion census (#1484).

- Checked 2026-11-19 against substrait-extensions 0.106.0: functions_arithmetic_decimal.yaml: add and subtract's description and result type say nothing of how operands reach the result type
- Checked 2026-12-11 against substrait main@b1fb698a3e4e, substrait-extensions v0.110.0: functions_arithmetic_decimal.yaml add and subtract; the gap is there. Under the YAML's own borrowed types it shows as a double rounding (dec\<38,10\> + dec\<38,10\> -\> dec\<38,9\>). Drafted as a comment on \#1224 (substrait-proposals.md)


## ST-20: The overflow of a RANGE frame's bound is not set


<span class="lg-dot lg-dot-open">confirmed</span> Substrait 0.106.0 spec gap


The overflow of a RANGE frame's bound is not set. [`window_functions.md`](https://github.com/substrait-io/substrait/blob/v0.106.0/site/docs/expressions/window_functions.md) computes the bound with `subtract` or `add` of the current row's ordering value and the offset, in the ordering expression's type. The integer implementations of both ([`functions_arithmetic.yaml`](https://github.com/substrait-io/substrait/blob/v0.106.0/extensions/functions_arithmetic.yaml)) have the option `overflow: SILENT | SATURATE | ERROR`, and nothing in a window's bound can set it. A row whose key is within the offset of the end of its type has a frame that depends on the choice.

Reproduction:

- `COUNT(*) OVER (ORDER BY k RANGE BETWEEN 1 PRECEDING AND CURRENT ROW)` over an `i64` key with a row at the least `i64`.
- DuckDB 2.0 raises an out-of-range error (fact duckdb-range-offset-widens). Polars 2.2, through sverify's translation, computes the bound in 128 bits and gives the frame of the key's peers (fact polars-range-frame-bound).

How sverify handles it:

- Inside sverify each such frame has a guard that raises where a row's bound leaves the key's type. [to_substrait](../reference/Node.to_substrait.md#sverify.Node.to_substrait) leaves the guard out only where the checker finds that no row raises, so SILENT, SATURATE and ERROR give the same bound, and records the frame under `unexercised`. [Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait) puts the guard back.
- Could be expressed as: an `overflow` option on `WindowFunction.Bound`'s `Preceding` and `Following`, or a stated default for the bound's `add` and `subtract`.

Status: Read in 0.106.0 only; main is not checked, and no search for an existing issue was made. Not posted.

See: facts [duckdb-range-offset-widens](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/duckdb-facts.md#duckdb-range-offset-widens), [polars-range-frame-bound](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/upstream/bugs/polars-facts.md#polars-range-frame-bound); issues [\#5721](https://github.com/AlexanderNenninger/sverify/issues/5721), [\#6165](https://github.com/AlexanderNenninger/sverify/issues/6165); files [`python/src/sverify/_substrait_ranges.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/_substrait_ranges.py), [`python/src/sverify/plan_json.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/plan_json.py), [`python/src/sverify/substrait_export.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/src/sverify/substrait_export.py).

Found by the export of guarded RANGE frames (#6165).

- Checked 2026-12-27 against substrait v0.106.0, substrait-extensions 0.106.0: site/docs/expressions/window_functions.md and the integer add and subtract of functions_arithmetic.yaml, by text
